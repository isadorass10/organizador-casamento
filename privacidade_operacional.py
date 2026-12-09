"""Entrega estática e diagnóstico sem dados pessoais."""
import logging
from pathlib import Path
import re
from urllib.parse import unquote
from uuid import uuid4

from flask import Flask, abort, g, has_request_context
from psycopg import Error as ErroBanco
from werkzeug.serving import WSGIRequestHandler


class ErroAsaas(RuntimeError):
    def __init__(self, codigo, status=None):
        super().__init__(codigo)
        self.codigo = codigo
        self.status = status


def registrar_evento(logger, evento, *, nivel=logging.ERROR, erro=None):
    """Os nomes de evento são constantes internas. Nunca registra o texto da exceção."""
    codigo = "operacao"
    status = "-"
    sqlstate = "-"
    if isinstance(erro, ErroAsaas):
        codigo = erro.codigo
        if type(erro.status) is int and 100 <= erro.status <= 599:
            status = erro.status
    elif isinstance(erro, ErroBanco):
        codigo = "banco"
        if re.fullmatch(r"[A-Z0-9]{5}", erro.sqlstate or ""):
            sqlstate = erro.sqlstate
    elif erro is not None:
        codigo = "falha_interna"
    if has_request_context():
        if "correlacao_privacidade" not in g:
            g.correlacao_privacidade = uuid4().hex
        correlacao = g.correlacao_privacidade
    else:
        correlacao = uuid4().hex
    logger.log(nivel, "evento=%s codigo=%s status_externo=%s sqlstate=%s correlacao=%s",
               evento, codigo, status, sqlstate, correlacao)


def segmentos_url(caminho):
    # Esta decodificação adicional serve apenas para negar aliases; a entrega
    # continua usando o caminho original e as verificações do Flask.
    for _ in range(8):
        decodificado = unquote(caminho)
        if decodificado == caminho:
            return [p.split(":", 1)[0].rstrip(" .").casefold()
                    for p in caminho.replace("\\", "/").split("/") if p]
        caminho = decodificado
    return None


class FlaskPreparaI(Flask):
    def send_static_file(self, filename):
        segmentos = segmentos_url(filename)
        if segmentos is None or "uploads" in segmentos:
            abort(404)
        try:
            raiz = Path(self.static_folder).resolve()
            arquivo = (raiz / filename).resolve()
            uploads = (raiz / "uploads").resolve()
            if not arquivo.is_relative_to(raiz) or arquivo.is_relative_to(uploads):
                abort(404)
        except (OSError, RuntimeError, ValueError):
            abort(404)
        return super().send_static_file(filename)

    def log_exception(self, exc_info):
        registrar_evento(self.logger, "requisicao_falhou", erro=exc_info[1])


class AcessoLocalSemDados(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        codigo = str(code)
        if not re.fullmatch(r"[1-5][0-9]{2}", codigo):
            codigo = "-"
        logging.getLogger("werkzeug").info("evento=http_local status=%s", codigo)

    def log_error(self, format, *args):
        logging.getLogger("werkzeug").warning("evento=erro_http_local")

    def log_message(self, format, *args):
        logging.getLogger("werkzeug").info("evento=mensagem_http_local")
