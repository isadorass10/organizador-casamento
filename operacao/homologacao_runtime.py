"""Supervisor e sonda HTTP do contêiner exclusivo de homologação."""

import http.client
import hashlib
import os
import signal
import socket
import ssl
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep


HOST = "homologacao.usepreparai.com.br"
ENVIRONMENT = "9d982f42-698e-4b51-8f38-cc2d112b907e"
SERVICE = "e77210f2-03cb-46f7-98a9-54ebe3c3f0d2"
ORIGIN_PORT = 8081
METRICS_PORT = 20241
DATABASE_CA_SHA256 = "5ebbb2b49e0b8f9bf86487c393b6c8275b8bf7016d7677b48f0c00ddafa7d351"


def database_ca(pem):
    try:
        if not pem or pem.count("-----BEGIN CERTIFICATE-----") != 1:
            raise ValueError
        pem = pem.strip() + "\n"
        der = ssl.PEM_cert_to_DER_cert(pem)
        if hashlib.sha256(der).hexdigest() != DATABASE_CA_SHA256:
            raise ValueError
        trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        trust.load_verify_locations(cadata=pem)
        if len(trust.get_ca_certs()) != 1:
            raise ValueError
    except (ValueError, ssl.SSLError) as exc:
        raise ValueError("CA de homologação ausente, inválida ou com SHA-256 divergente.") from exc
    return pem


def http_ok(port, path, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", path, headers=headers or {})
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def ready():
    return http_ok(ORIGIN_PORT, "/", {
        "Host": HOST,
        "CF-Connecting-IP": "127.0.0.1",
    }) and http_ok(METRICS_PORT, "/ready")


class Readiness(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/_railway/ready":
            status = 404
        else:
            status = 200 if ready() else 503
        self.send_response_only(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format, *args):
        pass

    def setup(self):
        self.request.settimeout(2)
        super().setup()


class ReadinessServer(HTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def main():
    if (os.getenv("RAILWAY_ENVIRONMENT_ID"), os.getenv("RAILWAY_SERVICE_ID")) != (
        ENVIRONMENT, SERVICE,
    ):
        raise SystemExit("Ambiente ou serviço fora do escopo de homologação.")
    token = os.environ.get("TUNNEL_TOKEN")
    if not token:
        raise SystemExit("TUNNEL_TOKEN ausente.")
    port = int(os.environ["PORT"])
    if not 1 <= port <= 65535 or port in (ORIGIN_PORT, METRICS_PORT):
        raise SystemExit("PORT conflita com uma porta interna.")
    try:
        pem = database_ca(os.getenv("HOMOLOGACAO_DB_CA_PEM"))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None

    app_env = os.environ.copy()
    app_env.pop("TUNNEL_TOKEN")
    app_env.pop("HOMOLOGACAO_DB_CA_PEM")
    app_env["DB_SSLMODE"] = "verify-full"
    tunnel_env = {
        name: os.environ[name]
        for name in ("PATH", "HOME", "SystemRoot")
        if name in os.environ
    }
    tunnel_env["TUNNEL_TOKEN"] = token
    commands = [
        ([sys.executable, "-m", "operacao.homologacao_wsgi"], app_env),
        (["cloudflared", "tunnel", "--no-autoupdate",
          "--disable-path-normalization=false", "--metrics", f"127.0.0.1:{METRICS_PORT}",
          "run"], tunnel_env),
    ]

    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    children = []
    with TemporaryDirectory(prefix="preparai-ca-") as workdir, ReadinessServer(("::", port), Readiness) as server:
        ca_path = Path(workdir) / "postgres-ca.pem"
        ca_path.write_text(pem, encoding="ascii")
        app_env["DB_SSLROOTCERT"] = str(ca_path)
        server.timeout = 0.25
        try:
            for command, env in commands:
                children.append(subprocess.Popen(command, env=env))
            while not stopping.is_set():
                if any(child.poll() is not None for child in children):
                    return 1
                server.handle_request()
            return 0
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
            deadline = monotonic() + 5
            while any(child.poll() is None for child in children) and monotonic() < deadline:
                sleep(0.05)
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
