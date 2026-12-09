"""Testes do Pacote 01 em PostgreSQL local, sem serviços externos."""
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash, generate_password_hash

from tests.aceites_termos_local import (
    DSN, SENHA, app_connection, csrf, formulario, redireciona, web,
)


ORIGEM = "https://conta.example.test"
NOVA = "Senha-nova-fixture-123"
RESET = "/redefinir-senha"
VERIFICAR = "/confirmar-email"
TROCAR = "/confirmar-alteracao-email"


def dados(db, email):
    return db.execute("SELECT * FROM usuarios WHERE email = %s", (email,)).fetchone()


def criar(db, email, verificado=True):
    uid = db.execute("""
        INSERT INTO usuarios (nome, email, senha, email_verificado_em)
        VALUES ('<fixture>', %s, %s, CASE WHEN %s THEN statement_timestamp() END)
        RETURNING id
    """, (email, generate_password_hash(SENHA), verificado)).fetchone()["id"]
    db.execute("""
        INSERT INTO aceites_termos (usuario_id, versao_termos, versao_privacidade)
        VALUES (%s, %s, %s)
    """, (uid, web.VERSAO_TERMOS, web.VERSAO_PRIVACIDADE))
    return uid


def entrar(email, senha=SENHA):
    client = web.app.test_client()
    redireciona(client.post("/login", data={
        "email": email, "senha": senha, "csrf_token": csrf(client.get("/login")),
    }), "/dashboard", 302)
    return client


def ultimo_link(envio, caminho, destino):
    dados_email = envio.call_args.args[0]
    assert dados_email["to"] == [destino]
    assert "html" not in dados_email
    assert "<fixture>" not in dados_email["text"]
    link, = re.findall(r"https://[^\s]+", dados_email["text"])
    partes = urlsplit(link)
    assert f"{partes.scheme}://{partes.netloc}" == ORIGEM
    assert partes.path == caminho and not partes.query
    assert partes.fragment.startswith("token=")
    return partes.fragment.removeprefix("token=")


def post(client, caminho, campos, *, formulario_em=None, origem="http://localhost"):
    pagina = client.get(formulario_em or caminho, base_url=origem)
    return client.post(
        caminho, base_url=origem, headers={"Referer": origem + (formulario_em or caminho)},
        data={"csrf_token": csrf(pagina), **campos},
    )


def solicitar_reset(envio, email, origem="http://127.0.0.1"):
    client = web.app.test_client()
    redireciona(post(client, "/esqueci-senha", {"email": email}, origem=origem), "/esqueci-senha", 303)
    return ultimo_link(envio, RESET, email)


def conferir_cadastro(db, envio):
    email = "cadastro012@example.test"
    client = web.app.test_client()
    campos = formulario(client, "/cadastro")
    campos.update(nome="<fixture>", email=email, senha=SENHA)
    redireciona(client.post("/cadastro", data=campos), "/login", 302)
    token = ultimo_link(envio, VERIFICAR, email)
    cliente_duplicado = web.app.test_client()
    duplicado = formulario(cliente_duplicado, "/cadastro")
    duplicado.update(nome=campos["nome"], email=email, senha=SENHA)
    envios = envio.call_count
    redireciona(cliente_duplicado.post("/cadastro", data=duplicado), "/login", 302)
    assert envio.call_count == envios
    mensagem = "Se o cadastro puder ser concluído".encode()
    assert mensagem in client.get("/login").data and mensagem in cliente_duplicado.get("/login").data
    client = entrar(email)
    conta = dados(db, email)
    assert conta["email_verificado_em"] is None
    trial = db.execute("""
        SELECT inicio_em, fim_em FROM assinaturas WHERE usuario_id = %s
    """, (conta["id"],)).fetchone()
    assert (trial["fim_em"] - trial["inicio_em"]).days == 7
    redireciona(client.get("/dashboard"), "/verificar-email", 303)
    assert client.get("/solicitar-exclusao-conta").status_code == 200
    assert post(web.app.test_client(), VERIFICAR, {"token": token}).status_code == 401
    assert client.post(VERIFICAR, data={"token": token}).status_code == 400
    redireciona(post(client, VERIFICAR, {"token": token}), "/onboarding", 303)
    assert dados(db, email)["email_verificado_em"].utcoffset() is not None
    assert post(client, VERIFICAR, {"token": token}).status_code == 400
    assert db.execute("""
        SELECT inicio_em, fim_em FROM assinaturas WHERE usuario_id = %s
    """, (conta["id"],)).fetchone() == trial
    print("Cadastro, posse do e-mail, CSRF, direitos e trial preservado: OK")


def conferir_reset_e_sessoes(db, envio):
    email = "reset012@example.test"
    uid = criar(db, email)
    primeiro, segundo = entrar(email), entrar(email)
    cookie = primeiro.get_cookie("session").value
    redireciona(post(primeiro, "/logout", {}, formulario_em="/minha-conta"), "/login", 302)
    primeiro.set_cookie("session", cookie)
    redireciona(primeiro.get("/minha-conta"), "/login", 302)
    assert segundo.get("/minha-conta").status_code == 200

    before = envio.call_count
    fora = web.app.test_client()
    assert fora.get("/esqueci-senha", base_url="https://fora.example.test").status_code == 400
    rejeitado = fora.post(
        "/esqueci-senha", base_url="https://fora.example.test", data={"email": email}
    )
    assert rejeitado.status_code == 400 and envio.call_count == before
    expirado = solicitar_reset(envio, email)
    db.execute("""
        UPDATE tokens_auth SET expira_em = now() - interval '1 second'
        WHERE segredo_hash = %s
    """, (web.hash_segredo(expirado),))
    payload = {"token": expirado, "nova_senha": NOVA, "confirmar_senha": NOVA}
    assert post(web.app.test_client(), RESET, payload, origem=ORIGEM).status_code == 400

    token_antigo = solicitar_reset(envio, email)
    token = solicitar_reset(envio, email)
    payload["token"] = token
    assert db.execute("""
        SELECT segredo_hash FROM tokens_auth WHERE segredo_hash = %s
    """, (web.hash_segredo(token),)).fetchone()["segredo_hash"] != token
    assert web.app.test_client().post(RESET, data=payload).status_code == 400

    barreira = Barrier(2)

    def redefinir():
        client = web.app.test_client()
        pagina = client.get(RESET, base_url=ORIGEM)
        assert pagina.headers["Cache-Control"] == "no-store"
        assert b"https://" not in pagina.data
        barreira.wait(timeout=10)
        return client.post(
            RESET, base_url=ORIGEM, headers={"Referer": ORIGEM + RESET},
            data={"csrf_token": csrf(pagina), **payload},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        respostas = [pool.submit(redefinir) for _ in range(2)]
        assert sorted(r.result(timeout=15) for r in respostas) == [303, 400]
    assert check_password_hash(dados(db, email)["senha"], NOVA)
    assert dados(db, email)["senha_versao"] == 2
    assert post(web.app.test_client(), RESET, {**payload, "token": token_antigo}).status_code == 400
    redireciona(segundo.get("/minha-conta"), "/login", 302)
    assert db.execute("""
        SELECT count(*) AS total FROM sessoes_auth
        WHERE usuario_id = %s AND revogada_em IS NULL
    """, (uid,)).fetchone()["total"] == 0
    sessao_expirada = entrar(email, NOVA)
    db.execute("UPDATE sessoes_auth SET expira_em = now() - interval '1 second' WHERE usuario_id = %s", (uid,))
    redireciona(sessao_expirada.get("/minha-conta"), "/login", 302)
    print("Origem canônica, hosts, expiração, reset concorrente, logout e revogação: OK")


def conferir_troca_email(db, envio):
    antigo = "original012@example.test"
    outro_email = "outro012@example.test"
    novo = "destino012@example.test"
    uid = criar(db, antigo, verificado=False)
    criar(db, outro_email)
    cliente, outro = entrar(antigo), entrar(outro_email)
    assert cliente.get("/solicitar-exclusao-conta").status_code == 200
    campos = {"nome": "Nome", "email": novo}
    anterior = envio.call_count
    assert cliente.post("/atualizar-conta", data=campos).status_code == 400
    for alteracao in ({}, {"senha_email": "errada"}, {"senha_email": SENHA, "email": outro_email}):
        redireciona(post(cliente, "/atualizar-conta", {**campos, **alteracao},
                         formulario_em="/minha-conta"), "/minha-conta", 303)
    assert envio.call_count == anterior

    def pedir(cliente, destino):
        return post(cliente, "/atualizar-conta",
                    {"nome": "Nome", "email": destino, "senha_email": SENHA},
                    formulario_em="/minha-conta")

    barreira = Barrier(2)

    def pedir_mesmo_destino():
        concorrente = entrar(antigo)
        barreira.wait(timeout=10)
        return pedir(concorrente, novo)

    with ThreadPoolExecutor(max_workers=2) as pool:
        pedidos = [pool.submit(pedir_mesmo_destino) for _ in range(2)]
        for pedido in pedidos:
            redireciona(pedido.result(timeout=15), "/minha-conta", 303)
    assert envio.call_count == anterior + 1
    token = ultimo_link(envio, TROCAR, novo)
    assert dados(db, antigo)["email_verificado_em"] is None
    assert dados(db, novo) is None
    assert post(outro, TROCAR, {"token": token}).status_code == 400

    pedir(outro, novo)
    token_outro = ultimo_link(envio, TROCAR, novo)
    concorrentes = ((cliente, token), (outro, token_outro))
    confirmacoes = Barrier(2)

    def confirmar_em_paralelo(alvo):
        navegador, codigo = alvo
        confirmacoes.wait(timeout=10)
        return post(navegador, TROCAR, {"token": codigo})

    with ThreadPoolExecutor(max_workers=2) as pool:
        respostas = list(pool.map(confirmar_em_paralelo, concorrentes))
    assert sorted(r.status_code for r in respostas) == [303, 409]
    vencedor = respostas.index(next(r for r in respostas if r.status_code == 303))
    uid_vencedor = dados(db, novo)["id"]
    assert (uid_vencedor == uid) == (vencedor == 0)
    assert dados(db, novo)["email_verificado_em"] is not None
    assert envio.call_args.args[0]["to"] == [[antigo, outro_email][vencedor]]
    assert db.execute("""
        SELECT notificacao_anterior_enviada_em FROM tokens_auth
        WHERE usuario_id = %s AND finalidade = 'alterar_email' AND usado_em IS NOT NULL
    """, (uid_vencedor,)).fetchone()["notificacao_anterior_enviada_em"] is not None
    token_vencedor = [token, token_outro][vencedor]
    verificado = entrar(novo)
    assert post(verificado, TROCAR, {"token": token_vencedor}).status_code == 400
    print("Senha para trocar e-mail, isolamento, duplicidade, disputa concorrente e aviso anterior: OK")


def conferir_troca_senha(db, envio):
    email = "senha012@example.test"
    criar(db, email)
    cliente, outra_sessao = entrar(email), entrar(email)
    token = solicitar_reset(envio, email)
    campos = {"senha_atual": SENHA, "nova_senha": NOVA, "confirmar_senha": NOVA}
    for alteracao in ({"senha_atual": "errada"}, {"confirmar_senha": "diferente"}, {"nova_senha": "curta"}):
        redireciona(post(cliente, "/alterar-senha", {**campos, **alteracao},
                         formulario_em="/minha-conta"), "/minha-conta", 303)
    assert check_password_hash(dados(db, email)["senha"], SENHA)
    redireciona(post(cliente, "/alterar-senha", campos, formulario_em="/minha-conta"), "/login", 303)
    redireciona(outra_sessao.get("/minha-conta"), "/login", 302)
    assert post(web.app.test_client(), RESET, {
        "token": token, "nova_senha": SENHA, "confirmar_senha": SENHA,
    }).status_code == 400
    assert entrar(email, NOVA).get("/minha-conta").status_code == 200
    print("Troca voluntária, credenciais inválidas e revogação de sessões e tokens: OK")


def conferir_falhas_de_envio(db, envio):
    antigo = "falha012@example.test"
    novo = "falha-novo012@example.test"
    uid = criar(db, antigo)
    cliente = entrar(antigo)
    campos = {"nome": "Nome", "email": novo, "senha_email": SENHA}
    rascunho = []

    def falhar(dados_email):
        rascunho.append(dados_email["text"])
        raise RuntimeError(dados_email["text"])

    with (
        patch.object(web.resend.Emails, "send", side_effect=falhar),
        TestCase().assertLogs("app", level="WARNING") as logs,
    ):
        redireciona(post(cliente, "/atualizar-conta", campos, formulario_em="/minha-conta"),
                     "/minha-conta", 303)
    token_falha = rascunho[0].split("#token=", 1)[1].splitlines()[0]
    assert token_falha not in "\n".join(logs.output)
    assert post(cliente, TROCAR, {"token": token_falha}).status_code == 400
    assert dados(db, antigo)["id"] == uid and dados(db, novo) is None

    redireciona(post(cliente, "/atualizar-conta", campos, formulario_em="/minha-conta"),
                 "/minha-conta", 303)
    token = ultimo_link(envio, TROCAR, novo)
    db.execute("""
        UPDATE tokens_auth SET expira_em = now() - interval '1 second'
        WHERE segredo_hash = %s
    """, (web.hash_segredo(token),))
    assert post(cliente, TROCAR, {"token": token}).status_code == 400
    redireciona(post(cliente, "/atualizar-conta", campos, formulario_em="/minha-conta"),
                 "/minha-conta", 303)
    token = ultimo_link(envio, TROCAR, novo)
    with patch.object(web.resend.Emails, "send", side_effect=TimeoutError("falha simulada")):
        redireciona(post(cliente, TROCAR, {"token": token}), "/login", 303)
    assert dados(db, novo)["id"] == uid
    pendente = db.execute("""
        SELECT notificacao_anterior_destino, notificacao_anterior_enviada_em
        FROM tokens_auth WHERE segredo_hash = %s
    """, (web.hash_segredo(token),)).fetchone()
    assert pendente == {
        "notificacao_anterior_destino": antigo,
        "notificacao_anterior_enviada_em": None,
    }
    print("Falhas de envio, prazo da troca e logs sem segredos: OK")


def main():
    web.app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
    web.limiter.enabled = False
    with (
        psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as db,
        patch.object(web, "get_db_connection", app_connection),
        patch("requests.sessions.Session.request", side_effect=AssertionError("HTTP externo")),
        patch.object(web.resend.Emails, "send", return_value={"id": "fixture"}) as envio,
    ):
        conferir_cadastro(db, envio)
        conferir_reset_e_sessoes(db, envio)
        conferir_troca_email(db, envio)
        conferir_troca_senha(db, envio)
        conferir_falhas_de_envio(db, envio)


if __name__ == "__main__":
    main()
