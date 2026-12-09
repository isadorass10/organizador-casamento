"""Credenciais descartáveis e sessões de autenticação do Preparaí."""
import hashlib
import os
import re
import secrets
from urllib.parse import urlsplit

from werkzeug.security import check_password_hash


def configurar_origem(app, producao):
    origem = os.getenv("AUTH_CANONICAL_ORIGIN") or (
        "" if producao else "https://localhost:5000"
    )
    partes = urlsplit(origem)
    if (
        partes.scheme != "https" or not partes.hostname or partes.username is not None
        or partes.path not in ("", "/") or partes.query or partes.fragment
    ):
        raise RuntimeError("AUTH_CANONICAL_ORIGIN deve ser uma origem HTTPS.")
    # Valida também a sintaxe da porta, quando informada.
    partes.port
    host = partes.hostname
    if ":" in host:
        host = f"[{host}]"
    hosts = os.getenv("AUTH_TRUSTED_HOSTS") or (
        host if producao else f"{host},localhost,127.0.0.1,[::1]"
    )
    permitidos = list(dict.fromkeys(h.strip().lower() for h in hosts.split(",")))
    if host not in permitidos or any(
        not re.fullmatch(r"[a-z0-9][a-z0-9.-]*|\[[a-f0-9:]+\]", h)
        for h in permitidos
    ):
        raise RuntimeError("AUTH_TRUSTED_HOSTS deve listar hosts exatos, incluindo o canônico.")
    app.config.update(AUTH_CANONICAL_ORIGIN=f"https://{partes.netloc}", TRUSTED_HOSTS=permitidos)


def normalizar_email(valor):
    email = valor.strip().lower()
    if len(email) > 254 or not re.fullmatch(
        r'[^\x00-\x20\x7f\s@<>,;"]{1,64}@[a-z0-9.-]+\.[a-z0-9-]+', email
    ):
        return None
    return email


def senha_confere(hash_salvo, senha):
    try:
        return bool(senha) and check_password_hash(hash_salvo, senha)
    except ValueError:
        return False


def hash_segredo(segredo):
    if isinstance(segredo, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", segredo):
        return hashlib.sha256(segredo.encode("ascii")).hexdigest()
    return None


def criar_sessao(conn, usuario_id):
    segredo = secrets.token_urlsafe(32)
    conn.execute("""
        INSERT INTO public.sessoes_auth (segredo_hash, usuario_id) VALUES (?, ?)
    """, (hash_segredo(segredo), usuario_id))
    return segredo


def gerar_token(conn, usuario, finalidade, minutos, destino=None):
    segredo = secrets.token_urlsafe(32)
    conn.execute("""
        INSERT INTO public.tokens_auth (
            segredo_hash, usuario_id, finalidade, versao_credencial, email_destino, expira_em
        )
        VALUES (?, ?, ?, ?, ?, statement_timestamp() + make_interval(mins => ?))
    """, (hash_segredo(segredo), usuario["id"], finalidade, usuario["senha_versao"], destino, minutos))
    return segredo


def usuario_bloqueado(conn, usuario_id):
    return conn.execute("""
        SELECT id, nome, email, senha, senha_versao, email_verificado_em
        FROM public.usuarios WHERE id = ? FOR UPDATE
    """, (usuario_id,)).fetchone()


def sessao_ativa(conn, usuario_id, segredo):
    return conn.execute("""
        SELECT 1 FROM public.sessoes_auth
        WHERE segredo_hash = ? AND usuario_id = ? AND revogada_em IS NULL
          AND expira_em > statement_timestamp()
    """, (hash_segredo(segredo), usuario_id)).fetchone() is not None


def consumir_token(conn, segredo, finalidade, usuario_id=None, segredo_sessao=None):
    digest = hash_segredo(segredo)
    if not digest:
        return None, None

    # Toda mutação de credenciais adquire primeiro a trava do usuário.
    vinculo = conn.execute("""
        SELECT usuario_id FROM public.tokens_auth
        WHERE segredo_hash = ? AND finalidade = ?
    """, (digest, finalidade)).fetchone()
    if not vinculo or (usuario_id is not None and vinculo["usuario_id"] != usuario_id):
        return None, None
    usuario = usuario_bloqueado(conn, vinculo["usuario_id"])
    if usuario is None or (
        usuario_id is not None and not sessao_ativa(conn, usuario_id, segredo_sessao)
    ):
        return None, None
    token = conn.execute("""
        UPDATE public.tokens_auth SET usado_em = statement_timestamp()
        WHERE segredo_hash = ? AND finalidade = ? AND usuario_id = ?
          AND versao_credencial = ? AND usado_em IS NULL AND invalidado_em IS NULL
          AND expira_em > statement_timestamp()
        RETURNING email_destino
    """, (digest, finalidade, usuario["id"], usuario["senha_versao"])).fetchone()
    return (usuario, token) if token else (None, None)


def revogar_credenciais(conn, usuario_id):
    conn.execute("""
        UPDATE public.tokens_auth SET invalidado_em = statement_timestamp()
        WHERE usuario_id = ? AND usado_em IS NULL AND invalidado_em IS NULL
    """, (usuario_id,))
    conn.execute("""
        UPDATE public.sessoes_auth SET revogada_em = statement_timestamp()
        WHERE usuario_id = ? AND revogada_em IS NULL
    """, (usuario_id,))
