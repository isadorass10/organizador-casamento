"""Validação do Pacote 03 com dados fictícios e sem serviços externos."""
import os
import re
import socket
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

import psycopg
from flask import Flask, request
from limits import parse
from psycopg.rows import dict_row

import database
from infra_seguranca import LIMITES, LimitadorAutenticacao, configurar_proxies
from tests.aceites_termos_local import DSN, app_connection, csrf, web
from tests.seguranca_auth_local import criar


def autenticacao_e_headers(db):
    email = "infra03@example.test"
    criar(db, email, verificado=False)
    client = web.app.test_client()
    for caminho in ("/login", "/cadastro", "/esqueci-senha", "/redefinir-senha",
                    "/confirmar-email", "/confirmar-alteracao-email"):
        pagina = client.get(caminho)
        assert pagina.status_code == 200
        assert pagina.headers["Cache-Control"] == "no-store"
        assert "script-src 'self'" in pagina.headers["Content-Security-Policy"]
        assert "unsafe-" not in pagina.headers["Content-Security-Policy"]
        html = pagina.get_data(as_text=True)
        assert 'src="/static/auth/auth.js"' in html
        assert 'href="/static/auth/auth.css"' in html
        assert not re.search(r"<script(?![^>]*src=)|<style|\sonclick=", html)
        assert "https://" not in html

    for asset in ("auth.css", "auth.js", "lucide.svg", "dm-sans-latin-400-normal.woff2"):
        assert client.get(f"/static/auth/{asset}").status_code == 200
    assert client.get("/dashboard").headers["Cache-Control"] == "no-store"
    assert "no-store" not in client.get("/").headers.get("Cache-Control", "")
    assert client.get("/redefinir-senha").headers["Referrer-Policy"] == "same-origin"

    with patch.object(web, "EM_PRODUCAO", True), patch.dict(web.app.config, SESSION_COOKIE_SECURE=True):
        assert client.get("/login").status_code == 400
        assert "Strict-Transport-Security" not in client.get("/").headers
        origem = "https://conta.example.test"
        tela = client.get("/login", base_url=origem)
        assert tela.headers["Strict-Transport-Security"] == "max-age=31536000"
        resposta = client.post("/login", base_url=origem, headers={"Referer": origem + "/login"},
                                data={"email": email, "senha": "Senha-fixture-123", "csrf_token": csrf(tela)})
        assert resposta.status_code == 302
        cookie = resposta.headers["Set-Cookie"]
        assert all(flag in cookie for flag in ("Secure", "HttpOnly", "SameSite=Lax"))
        pendente = client.get("/verificar-email", base_url=origem)
        assert pendente.status_code == 200 and "script-src 'self'" in pendente.headers["Content-Security-Policy"]
        assert b"/solicitar-exclusao-conta" in pendente.data
    print("Páginas de autenticação, assets locais, CSP, sessão HTTPS, HSTS e cache: OK")


def proxy_confiavel():
    app = Flask(__name__)

    @app.get("/")
    def origem():
        return {"esquema": request.scheme, "ip": request.remote_addr, "host": request.host}

    with patch.dict(os.environ, TRUSTED_PROXY_CIDRS="192.0.2.0/24", TRUSTED_PROXY_HOPS="2"):
        configurar_proxies(app)
    client = app.test_client()
    headers = {
        "X-Forwarded-For": "198.51.100.100, 198.51.100.10, 192.0.2.5",
        "X-Forwarded-Proto": "https, http", "X-Forwarded-Host": "falso.example.test",
    }
    conhecido = client.get("/", headers=headers, environ_overrides={"REMOTE_ADDR": "192.0.2.4"})
    assert conhecido.json == {"esquema": "https", "ip": "198.51.100.10", "host": "localhost"}
    outro = client.get("/", headers=headers, environ_overrides={"REMOTE_ADDR": "203.0.113.4"})
    assert outro.json == {"esquema": "http", "ip": "203.0.113.4", "host": "localhost"}
    headers["X-Forwarded-For"] = "invalido, 192.0.2.5"
    invalido = client.get("/", headers=headers, environ_overrides={"REMOTE_ADDR": "192.0.2.4"})
    assert invalido.json["ip"] == "192.0.2.4" and invalido.json["esquema"] == "http"
    with patch.dict(os.environ, TRUSTED_PROXY_CIDRS="0.0.0.0/0", TRUSTED_PROXY_HOPS="1"):
        with TestCase().assertRaises(RuntimeError):
            configurar_proxies(Flask(__name__))
    print("Proxy confiável, múltiplos saltos e rejeição de cabeçalhos não confiáveis: OK")


def tentativa(email, ip):
    client = web.app.test_client()
    pagina = client.get("/login", environ_overrides={"REMOTE_ADDR": ip})
    return client.post("/login", environ_overrides={"REMOTE_ADDR": ip}, data={
        "email": email, "senha": "Senha-ficticia-errada", "csrf_token": csrf(pagina),
    })


def limites_e_indisponibilidade():
    with patch.dict(os.environ, REDIS_URL=""):
        local = LimitadorAutenticacao(False)
        with TestCase().assertRaises(RuntimeError):
            LimitadorAutenticacao(True)
    politica = (parse("5 per minute"), parse("2 per minute"))
    with patch.object(web, "limiter", local), patch.dict(LIMITES, login=politica):
        assert tentativa("limite@example.test", "192.0.2.10").status_code == 302
        assert tentativa("LIMITE@example.test", "192.0.2.11").status_code == 302
        resposta = tentativa("limite@example.test", "192.0.2.12")
        assert resposta.status_code == 429 and int(resposta.headers["Retry-After"]) > 0
        for i in range(5):
            assert tentativa(f"usuario{i}@example.test", "192.0.2.12").status_code == (302 if i < 4 else 429)
        assert tentativa("outro@example.test", "192.0.2.13").status_code == 302

    # A porta fica reservada sem aceitar conexão. Nenhum Redis real é contatado.
    with socket.socket() as porta:
        porta.bind(("127.0.0.1", 0))
        with patch.dict(os.environ, REDIS_URL=f"redis://127.0.0.1:{porta.getsockname()[1]}/0"):
            remoto = LimitadorAutenticacao(True)
        with patch.object(web, "limiter", remoto):
            resposta = tentativa("redis@example.test", "192.0.2.14")
            assert resposta.status_code == 503 and resposta.headers["Retry-After"] == "30"
            assert web.app.test_client().get("/login").status_code == 200
    print("Limites separados por conta/IP e falha fechada com Redis indisponível: OK")


def tls_banco():
    with patch.dict(os.environ, {}, clear=True), patch.object(database.psycopg, "connect") as conectar:
        database.conectar_postgres("host=127.0.0.1 dbname=fixture")
        assert conectar.call_args.kwargs["sslmode"] == "disable"
        database.conectar_postgres("host=pg.example.test dbname=fixture")
        assert conectar.call_args.kwargs["sslmode"] == "verify-full"
        assert conectar.call_args.kwargs["gssencmode"] == "disable"
        for dsn in ("host=pg.example.test sslmode=disable",
                    "host=localhost hostaddr=203.0.113.20 sslmode=disable", "host=/tmp"):
            with TestCase().assertRaises(RuntimeError):
                database.conectar_postgres(dsn)
        with patch.dict(os.environ, FLASK_ENV="production", DB_SSLROOTCERT="ca-fixture.pem"):
            database.conectar_postgres("host=127.0.0.1 dbname=fixture")
            assert conectar.call_args.kwargs["sslmode"] == "verify-full"
            assert conectar.call_args.kwargs["sslrootcert"] == "ca-fixture.pem"
    print("Conexão PostgreSQL local e exigência de verify-full fora do desenvolvimento: OK")


def producao_sem_debug():
    ambiente = {
        **os.environ, "FLASK_ENV": "production", "FLASK_DEBUG": "1",
        "AUTH_CANONICAL_ORIGIN": "https://conta.example.test",
        "AUTH_TRUSTED_HOSTS": "conta.example.test", "REDIS_URL": "redis://127.0.0.1:1",
        "TRUSTED_PROXY_CIDRS": "", "TRUSTED_PROXY_HOPS": "",
    }
    subprocess.run([sys.executable, "-B", "-c", (
        "from unittest.mock import patch\n"
        "with patch('dotenv.load_dotenv'):\n"
        " import app\n"
        " assert app.EM_PRODUCAO and not app.app.debug\n"
        " assert app.app.config['SESSION_COOKIE_SECURE']\n"
    )], env=ambiente, check=True, timeout=15)
    print("Inicialização em produção conserva debug desabilitado: OK")


def main():
    web.app.config["TESTING"] = True
    with (
        psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as db,
        patch.object(web, "get_db_connection", app_connection),
        patch("requests.sessions.Session.request", side_effect=AssertionError("HTTP externo")),
        patch.object(web.resend.Emails, "send", side_effect=AssertionError("Envio externo")),
    ):
        autenticacao_e_headers(db)
        proxy_confiavel()
        limites_e_indisponibilidade()
    tls_banco()
    producao_sem_debug()


if __name__ == "__main__":
    main()
