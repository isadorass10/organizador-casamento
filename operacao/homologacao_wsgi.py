"""Origem loopback do túnel, com integrações externas desabilitadas."""

import os
from ipaddress import ip_address

from operacao.homologacao_runtime import HOST, ORIGIN_PORT


def behind_tunnel(app):
    def handle(environ, start_response):
        try:
            client = ip_address(environ.get("HTTP_CF_CONNECTING_IP", ""))
            peer = ip_address(environ["REMOTE_ADDR"])
        except (ValueError, KeyError):
            peer = None

        def private_headers(status, headers, exc_info=None):
            filtered = [
                (name, value) for name, value in headers
                if name.lower() not in {"cache-control", "x-robots-tag"}
            ]
            filtered.extend([("Cache-Control", "no-store"), ("X-Robots-Tag", "noindex, nofollow")])
            return start_response(status, filtered, exc_info)

        if peer is None or not peer.is_loopback or environ.get("HTTP_HOST") != HOST:
            private_headers("403 Forbidden", [("Content-Length", "0")])
            return []

        # O ingress do cloudflared deve validar o Access antes de chegar a esta porta.
        # A borda sobrescreve CF-Connecting-IP. Não usar a cadeia X-Forwarded-*.
        for key in list(environ):
            if key == "HTTP_FORWARDED" or key.startswith("HTTP_X_FORWARDED_"):
                del environ[key]
        environ["REMOTE_ADDR"] = str(client)
        environ["wsgi.url_scheme"] = "https"
        if environ["PATH_INFO"] == "/sitemap.xml":
            private_headers("404 Not Found", [("Content-Length", "0")])
            return []
        if environ["PATH_INFO"] == "/robots.txt":
            body = b"User-agent: *\nDisallow: /\n"
            private_headers("200 OK", [
                ("Content-Type", "text/plain; charset=utf-8"),
                ("Content-Length", str(len(body))),
            ])
            return [body]
        return app(environ, private_headers)

    return handle


def main():
    from waitress import serve
    import resend

    os.environ.update(
        AUTH_CANONICAL_ORIGIN=f"https://{HOST}", AUTH_TRUSTED_HOSTS=HOST,
        TRUSTED_PROXY_CIDRS="", TRUSTED_PROXY_HOPS="", FLASK_ENV="production",
        FLASK_DEBUG="0", CHECKOUT_HABILITADO="false", ASAAS_WEBHOOK_HABILITADO="false",
        ASAAS_API_KEY="", RESEND_API_KEY="homologacao-sem-envio",
    )

    def blocked_send(*args, **kwargs):
        raise RuntimeError("Envio de e-mail desabilitado em homologação.")

    resend.Emails.send = blocked_send
    from app import app

    serve(behind_tunnel(app), host="127.0.0.1", port=ORIGIN_PORT, threads=4)


if __name__ == "__main__":
    main()
