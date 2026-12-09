"""Fronteira WSGI para origem acessível somente pelo cloudflared local."""

from ipaddress import ip_address


def ingresso_producao(app):
    def handle(environ, start_response):
        try:
            peer = ip_address(environ.get("REMOTE_ADDR", ""))
            client = ip_address(environ.get("HTTP_CF_CONNECTING_IP", ""))
        except ValueError:
            peer = None

        if peer is None or not peer.is_loopback or environ.get("HTTP_HOST") != "usepreparai.com.br":
            start_response("403 Forbidden", [("Content-Length", "0"), ("Cache-Control", "no-store")])
            return []

        for key in list(environ):
            if key.startswith("HTTP_X_FORWARDED_") or key in {
                "HTTP_FORWARDED", "HTTP_X_REAL_IP", "HTTP_TRUE_CLIENT_IP",
                "HTTP_CF_CONNECTING_IP", "HTTP_CF_CONNECTING_IPV6", "HTTP_CF_PSEUDO_IPV4",
            }:
                del environ[key]

        environ["REMOTE_ADDR"] = str(getattr(client, "ipv4_mapped", None) or client)
        environ["wsgi.url_scheme"] = "https"
        return app(environ, start_response)

    return handle
