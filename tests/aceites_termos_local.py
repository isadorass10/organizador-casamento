"""Testes HTTP e SQL executados pelo runner de PostgreSQL descartável."""
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

if os.environ.get("PREPARAI_ACEITES_FIXTURE") != "56489":
    raise SystemExit("Execute tests/validar_aceites_local.ps1.")

os.environ.update(
    SECRET_KEY="fixture-secret",
    RESEND_API_KEY="fixture-resend",
    REDIS_URL="",
    FLASK_ENV="development",
    CHECKOUT_HABILITADO="false",
    ASAAS_WEBHOOK_HABILITADO="false",
    AUTH_CANONICAL_ORIGIN="https://conta.example.test",
    AUTH_TRUSTED_HOSTS="conta.example.test,localhost,127.0.0.1",
)
with patch("dotenv.load_dotenv"):
    import app as web
    from database import DatabaseConnection


DSN = "host=127.0.0.1 port=56489 dbname=preparai_aceites user=preparai_aceites sslmode=disable"
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
SENHA = "Senha-fixture-123"
CADASTRO = "/cadastro"
ACEITE = "/aceitar-termos"


def app_connection():
    db = DatabaseConnection.__new__(DatabaseConnection)
    db.conn = psycopg.connect(DSN, row_factory=dict_row)
    return db


def autenticar_fixture(client, usuario_id):
    conn = app_connection()
    try:
        segredo = web.criar_sessao(conn, usuario_id)
        conn.commit()
    finally:
        conn.close()
    with client.session_transaction() as sessao:
        sessao["segredo_sessao"] = segredo


def csrf(response):
    match = re.search(rb'name="csrf_token"\s+value="([^"]+)"', response.data)
    assert match, response.status_code
    return match[1].decode()


def formulario(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.status_code
    campo = re.search(rb'<input[^>]+name="aceite_termos"[^>]+>', response.data)[0]
    assert b'required' in campo and b'checked' not in campo
    assert b'href="/termos-de-uso"' in response.data
    assert b'href="/politica-de-privacidade"' in response.data
    return {
        "csrf_token": csrf(response),
        "aceite_termos": "sim",
        "versao_termos": web.VERSAO_TERMOS,
        "versao_privacidade": web.VERSAO_PRIVACIDADE,
    }


def redireciona(response, path, status):
    assert (response.status_code, response.location) == (status, path), (
        response.status_code, response.location
    )


def historico(db, usuario_id):
    return db.execute("""
        SELECT versao_termos, versao_privacidade, aceito_em
        FROM public.aceites_termos WHERE usuario_id = %s ORDER BY id
    """, (usuario_id,)).fetchall()


def cadastro(db):
    client = web.app.test_client()
    data = formulario(client, CADASTRO)
    data.update(nome="Cadastro", email="cadastro@example.test", senha=SENHA)
    sem_aceite = {k: v for k, v in data.items() if k != "aceite_termos"}
    assert client.post(CADASTRO, data={**data, "csrf_token": "inválido"}).status_code == 400
    redireciona(client.post(CADASTRO, data=sem_aceite), CADASTRO, 302)
    assert db.execute("SELECT id FROM usuarios WHERE email = %s", (data["email"],)).fetchone() is None
    with patch.object(web.resend.Emails, "send", return_value={"id": "fixture"}) as envio:
        redireciona(client.post(CADASTRO, data=data), "/login", 302)
        token = envio.call_args.args[0]["text"].split("#token=", 1)[1].splitlines()[0]
    redireciona(client.post("/login", data={
        "csrf_token": csrf(client.get("/login")), "email": data["email"], "senha": data["senha"],
    }), "/dashboard", 302)
    usuario = db.execute("SELECT id FROM usuarios WHERE email = %s", (data["email"],)).fetchone()
    registros = historico(db, usuario["id"])
    assert len(registros) == 1 and registros[0]["aceito_em"].utcoffset() is not None
    assert registros[0]["versao_termos"] == data["versao_termos"]
    assert registros[0]["versao_privacidade"] == data["versao_privacidade"]
    redireciona(client.get("/onboarding"), "/verificar-email", 303)
    confirmar = "/confirmar-email"
    redireciona(client.post(confirmar, data={
        "csrf_token": csrf(client.get(confirmar)), "token": token,
    }), "/onboarding", 303)
    assert client.get("/onboarding").status_code == 200

    db.execute("""
        ALTER TABLE assinaturas ADD CONSTRAINT fixture_sem_trial
        CHECK (plano <> 'trial') NOT VALID
    """)
    try:
        novo = web.app.test_client()
        dados = formulario(novo, CADASTRO)
        dados.update(nome="Rollback", email="rollback@example.test", senha=SENHA)
        contagens = ("usuarios", "aceites_termos", "casamentos", "categorias_fornecedor", "assinaturas")
        antes = [db.execute(f"SELECT count(*) AS n FROM {tabela}").fetchone() for tabela in contagens]
        redireciona(novo.post(CADASTRO, data=dados), CADASTRO, 302)
        assert antes == [db.execute(f"SELECT count(*) AS n FROM {tabela}").fetchone() for tabela in contagens]
        with novo.session_transaction() as sessao:
            assert "usuario_id" not in sessao
    finally:
        db.execute("ALTER TABLE assinaturas DROP CONSTRAINT fixture_sem_trial")
    print("Cadastro, CSRF e rollback após gravação do aceite: OK")


def legado(db, usuario_id):
    client = web.app.test_client()
    redireciona(client.get(ACEITE), "/login", 302)
    redireciona(client.post("/login", data={
        "csrf_token": csrf(client.get("/login")),
        "email": "interno@example.test", "senha": SENHA,
    }), "/dashboard", 302)
    redireciona(client.get("/dashboard"), ACEITE, 303)
    redireciona(client.get("/minha-conta"), ACEITE, 303)
    redireciona(client.get("/onboarding"), ACEITE, 303)
    for path in ("/", "/termos-de-uso", "/politica-de-privacidade",
                 "/politica-de-cancelamento-e-reembolso", "/esqueci-senha", "/sitemap.xml", "/robots.txt"):
        assert client.get(path).status_code == 200, path
    assert client.get("/redefinir-senha/token-invalido").status_code == 404
    assert client.get("/redefinir-senha").status_code == 200
    resposta = client.post("/webhooks/asaas")
    assert resposta.status_code == 503
    assert resposta.location is None
    assert b"contato@usepreparai.com.br" in client.get(ACEITE).data
    assert historico(db, usuario_id) == []

    data = formulario(client, ACEITE)
    assert client.post(ACEITE, data={**data, "csrf_token": "inválido"}).status_code == 400
    assert client.post("/toggle-tarefa/999999", data={}).status_code == 400
    redireciona(client.post("/toggle-tarefa/999999", data=data), ACEITE, 303)
    redireciona(client.post(ACEITE, data={**data, "aceite_termos": ""}), ACEITE, 303)
    assert historico(db, usuario_id) == []
    redireciona(client.post("/logout", data=data), "/login", 302)
    redireciona(client.get(ACEITE), "/login", 302)

    autenticar_fixture(client, usuario_id)
    data = formulario(client, ACEITE)
    redireciona(client.post(ACEITE, data=data), "/dashboard", 303)
    redireciona(client.post(ACEITE, data=data), "/dashboard", 303)
    assert client.get("/minha-conta").status_code == 200
    anterior, = historico(db, usuario_id)

    with patch.object(web, "VERSAO_PRIVACIDADE", "nova-privacidade-fixture"):
        assert client.get("/minha-conta").status_code == 200
        assert historico(db, usuario_id) == [anterior]
        with patch.object(web, "VERSAO_TERMOS", "2.0"):
            redireciona(client.get("/minha-conta"), ACEITE, 303)
            redireciona(client.post(ACEITE, data=data), ACEITE, 303)
            assert historico(db, usuario_id) == [anterior]
            concorrencia(usuario_id)
            antiga, nova = historico(db, usuario_id)
            assert antiga == anterior
            assert (nova["versao_termos"], nova["versao_privacidade"]) == (
                "2.0", "nova-privacidade-fixture"
            )
            assert nova["aceito_em"] > antiga["aceito_em"]
            assert client.get("/minha-conta").status_code == 200
    print("Legado interno, rotas livres, versões, histórico e POSTs concorrentes: OK")


def concorrencia(usuario_id):
    sincronizar = Barrier(2)
    registrar = web.registrar_aceite

    def registrar_em_paralelo(conn, uid):
        sincronizar.wait(timeout=10)
        registrar(conn, uid)

    def enviar():
        client = web.app.test_client()
        autenticar_fixture(client, usuario_id)
        return client.post(ACEITE, data=formulario(client, ACEITE))

    with patch.object(web, "registrar_aceite", registrar_em_paralelo):
        with ThreadPoolExecutor(max_workers=2) as pool:
            envios = [pool.submit(enviar) for _ in range(2)]
            for envio in envios:
                redireciona(envio.result(), "/dashboard", 303)


def preparar_baseline():
    with psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as db:
        usuario = db.execute("""
            INSERT INTO usuarios (nome, email, senha)
            VALUES ('Interno', 'interno@example.test', %s) RETURNING id
        """, (generate_password_hash(SENHA),)).fetchone()
        usuario_id = usuario["id"]
        db.execute("""
            INSERT INTO assinaturas (usuario_id, plano, status, inicio_em, fim_em)
            VALUES (%s, 'interno', 'ativo', now(), now() + interval '1 year')
        """, (usuario_id,))
        db.execute((MIGRATIONS / "009_aceites_termos.sql").read_text(encoding="utf-8"))
        assert db.execute("SELECT * FROM aceites_termos").fetchall() == []


def main():
    web.app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
    web.limiter.enabled = False
    with psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as db:
        assert db.execute("""
            SELECT email_verificado_em FROM usuarios WHERE email = 'interno@example.test'
        """).fetchone()["email_verificado_em"] is None
        usuario_id = db.execute("""
            UPDATE usuarios SET email_verificado_em = statement_timestamp()
            WHERE email = 'interno@example.test' RETURNING id
        """).fetchone()["id"]
        with (
            patch.object(web, "get_db_connection", app_connection),
            patch("requests.sessions.Session.request", side_effect=AssertionError("HTTP externo")),
            patch.object(web.resend.Emails, "send", side_effect=AssertionError("Envio de e-mail")),
        ):
            cadastro(db)
            legado(db, usuario_id)


if __name__ == "__main__":
    if sys.argv[1:] == ["--preparar-baseline"]:
        preparar_baseline()
    else:
        main()
