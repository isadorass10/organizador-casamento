"""Políticas HTTP e limites de autenticação."""
import hmac
import ipaddress
import math
import os
import time
from urllib.parse import urlsplit

from flask import current_app, g, request
from limits import parse
from limits.errors import ConfigurationError, StorageError
from limits.storage import storage_from_string
from limits.strategies import MovingWindowRateLimiter
from redis.exceptions import RedisError
from werkzeug.middleware.proxy_fix import ProxyFix

from privacidade_operacional import registrar_evento


ROTAS_AUTH = {
    "cadastro", "login", "esqueci_senha", "redefinir_senha", "verificar_email",
    "confirmar_email", "confirmar_alteracao_email",
}

CSP_BASE = "base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
CSP_AUTH = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self'; font-src 'self'; connect-src 'none'; " + CSP_BASE
)

LIMITES = {
    "cadastro": ("30 per 10 minutes", "4 per 30 minutes"),
    "login": ("45 per 5 minutes", "15 per 5 minutes"),
    "esqueci_senha": ("30 per 10 minutes", "4 per 30 minutes"),
    "redefinir_senha": ("30 per 10 minutes", "8 per 10 minutes"),
    "verificar_email": ("30 per 10 minutes", "4 per 10 minutes"),
    "confirmar_email": ("30 per 10 minutes", "8 per 10 minutes"),
    "confirmar_alteracao_email": ("30 per 10 minutes", "8 per 10 minutes"),
    "atualizar_conta": ("45 per 10 minutes", "10 per 10 minutes"),
    "alterar_senha": ("30 per 10 minutes", "8 per 10 minutes"),
    "solicitar_exclusao_conta": ("30 per 10 minutes", "8 per 10 minutes"),
}
LIMITES = {rota: tuple(map(parse, limites)) for rota, limites in LIMITES.items()}


def endereco(valor):
    try:
        ip = ipaddress.ip_address(valor)
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def configurar_proxies(app):
    origens = os.getenv("TRUSTED_PROXY_CIDRS", "").strip()
    saltos = os.getenv("TRUSTED_PROXY_HOPS", "").strip()
    if not origens and not saltos:
        return
    try:
        redes = [ipaddress.ip_network(origem.strip()) for origem in origens.split(",")]
        total = int(saltos or "1")
        if not 1 <= total <= 8 or any(rede.prefixlen == 0 for rede in redes):
            raise ValueError
    except ValueError:
        raise RuntimeError("Configuração de proxies confiáveis inválida.") from None

    wsgi = app.wsgi_app
    proxy = ProxyFix(wsgi, x_for=total, x_proto=total, x_host=0, x_port=0, x_prefix=0)

    def receber(environ, start_response):
        origem = endereco(environ.get("REMOTE_ADDR", ""))
        if origem and any(origem in rede for rede in redes):
            ips = environ.get("HTTP_X_FORWARDED_FOR", "").split(",")
            protocolos = environ.get("HTTP_X_FORWARDED_PROTO", "").split(",")
            if (
                len(ips) >= total and len(protocolos) >= total
                and endereco(ips[-total].strip()) is not None
                and protocolos[-total].strip() in {"http", "https"}
            ):
                return proxy(environ, start_response)
        return wsgi(environ, start_response)

    app.wsgi_app = receber


class LimitadorAutenticacao:
    def __init__(self, producao):
        uri = os.getenv("REDIS_URL", "")
        if producao and not uri:
            raise RuntimeError("REDIS_URL compartilhada é obrigatória em produção.")
        try:
            partes = urlsplit(uri)
            if uri and (partes.scheme not in {"redis", "rediss"} or not partes.hostname):
                raise ValueError
            opcoes = {"socket_connect_timeout": 1, "socket_timeout": 1} if uri else {}
            self.storage = storage_from_string(uri or "memory://", wrap_exceptions=True, **opcoes)
        except (ConfigurationError, ValueError):
            raise RuntimeError("REDIS_URL inválida.") from None
        self.estrategia = MovingWindowRateLimiter(self.storage)
        self.enabled = True

    def verificar(self, obter_conta):
        rota = request.endpoint
        if not self.enabled or request.method != "POST" or rota not in LIMITES:
            return None
        limite_ip, limite_conta = LIMITES[rota]
        ip = endereco(request.remote_addr or "")
        if isinstance(ip, ipaddress.IPv6Address):
            ip = ipaddress.ip_network((ip, 64), strict=False).network_address
        try:
            resposta = self.verificar_chave(limite_ip, rota, "ip", str(ip or "desconhecido"))
            if resposta:
                return resposta
            conta = obter_conta()
            if conta:
                return self.verificar_chave(limite_conta, rota, "conta", conta)
        except (StorageError, RedisError):
            registrar_evento(current_app.logger, "limite_autenticacao_indisponivel")
            return {"erro": "Serviço temporariamente indisponível."}, 503, {"Retry-After": "30"}

    def verificar_chave(self, limite, rota, tipo, valor):
        chave = hmac.digest(
            current_app.secret_key.encode(), f"limite:{tipo}:{valor}".encode(), "sha256"
        ).hex()
        identificadores = ("preparai-auth", rota, tipo, chave)
        if not self.estrategia.hit(limite, *identificadores):
            espera = max(1, math.ceil(self.estrategia.get_window_stats(
                limite, *identificadores
            ).reset_time - time.time()))
            return {"erro": "Muitas tentativas. Tente novamente mais tarde."}, 429, {
                "Retry-After": str(espera),
            }


def cabecalhos_http(response, producao, paginas_publicas):
    rota = request.endpoint
    response.headers["Content-Security-Policy"] = CSP_AUTH if rota in ROTAS_AUTH else CSP_BASE
    if producao and request.is_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if rota in ROTAS_AUTH or (
        rota != "static"
        and (g.get("usuario_auth") is not None or request.path not in paginas_publicas)
    ):
        response.headers["Cache-Control"] = "no-store"
    if rota in {"redefinir_senha", "confirmar_email", "confirmar_alteracao_email"}:
        # O Flask-WTF valida o Referer de origem em POSTs HTTPS legítimos.
        response.headers["Referrer-Policy"] = "same-origin"
    return response
