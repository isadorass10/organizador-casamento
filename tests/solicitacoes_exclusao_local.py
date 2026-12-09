"""Validação HTTP e SQL da solicitação de exclusão, com e-mail simulado."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

from tests.aceites_termos_local import (
    DSN, SENHA, app_connection, autenticar_fixture, csrf, redireciona, web,
)


ROTA = "/solicitar-exclusao-conta"


def criar_usuario(db, nome, aceitou):
    usuario = db.execute("""
        INSERT INTO usuarios (nome, email, senha, email_verificado_em)
        VALUES (%s, %s, %s, statement_timestamp()) RETURNING id, email
    """, (nome, f"{nome}@example.test", generate_password_hash(SENHA))).fetchone()
    db.execute("""
        INSERT INTO assinaturas (usuario_id, plano, status, inicio_em, fim_em)
        VALUES (%s, '6_meses', 'ativo', now() - interval '7 months', now() - interval '1 day')
    """, (usuario["id"],))
    if aceitou:
        db.execute("""
            INSERT INTO aceites_termos (usuario_id, versao_termos, versao_privacidade)
            VALUES (%s, %s, %s)
        """, (usuario["id"], web.VERSAO_TERMOS, web.VERSAO_PRIVACIDADE))
    return usuario


def cliente_autenticado(usuario):
    client = web.app.test_client()
    autenticar_fixture(client, usuario["id"])
    return client


def solicitacoes(db, usuario):
    return db.execute("""
        SELECT *, (solicitado_em AT TIME ZONE 'America/Sao_Paulo')::date AS data_local
        FROM solicitacoes_exclusao_conta
        WHERE usuario_id = %s ORDER BY solicitado_em
    """, (usuario["id"],)).fetchall()


def enviar(client, **campos):
    dados = {"csrf_token": csrf(client.get(ROTA)), "senha_atual": SENHA, **campos}
    return client.post(ROTA, data=dados)


def verificar_acesso_e_validacao(db, legado, outro):
    client = cliente_autenticado(legado)
    visitante = web.app.test_client()
    redireciona(visitante.get(ROTA), "/login", 302)
    redireciona(client.get("/minha-conta"), "/aceitar-termos", 303)
    assert f'href="{ROTA}"'.encode() in client.get("/aceitar-termos").data
    resposta = client.get(ROTA)
    assert resposta.status_code == 200
    for href in (
        "mailto:contato@usepreparai.com.br", "/politica-de-cancelamento-e-reembolso",
        "/politica-de-privacidade",
    ):
        assert f'href="{href}"'.encode() in resposta.data

    expirado = cliente_autenticado(outro)
    redireciona(expirado.get("/dashboard"), "/planos", 302)
    tela_planos = expirado.get("/planos")
    assert tela_planos.status_code == 200
    assert f'href="{ROTA}"'.encode() in tela_planos.data
    tela_conta = expirado.get("/minha-conta")
    assert tela_conta.status_code == 200
    assert f'href="{ROTA}"'.encode() in tela_conta.data

    assert visitante.post(ROTA, data={"senha_atual": SENHA}).status_code == 400
    redireciona(visitante.post(ROTA, data={
        "csrf_token": csrf(visitante.get("/login")), "senha_atual": SENHA,
    }), "/login", 302)
    assert client.post(ROTA, data={"senha_atual": SENHA}).status_code == 400
    token_outra_sessao = csrf(cliente_autenticado(outro).get(ROTA))
    assert enviar(client, csrf_token=token_outra_sessao).status_code == 400

    for senha in ("errada", "", [SENHA, "outra"]):
        redireciona(enviar(client, senha_atual=senha), ROTA, 303)
    assert solicitacoes(db, legado) == []
    assert solicitacoes(db, outro) == []
    print("Minha Conta, canal com plano expirado ou termos pendentes, senha e CSRF: OK")


def verificar_concorrencia(db, legado, outro):
    barreira = Barrier(2)
    verificar_senha = web.check_password_hash

    def validar_em_paralelo(hash_salvo, senha):
        valida = verificar_senha(hash_salvo, senha)
        barreira.wait(timeout=10)
        return valida

    def solicitar():
        return enviar(cliente_autenticado(legado), usuario_id=outro["id"])

    def enviar_email(dados):
        registrado, = solicitacoes(db, legado)
        assert dados["to"] == [legado["email"]]
        assert str(registrado["protocolo"]) in dados["text"]
        assert registrado["prazo_em"].strftime("%d/%m/%Y") in dados["text"]
        return {"id": "email-ficticio"}

    with patch.object(web.resend.Emails, "send", side_effect=enviar_email) as email:
        with patch.object(web, "check_password_hash", validar_em_paralelo):
            with ThreadPoolExecutor(max_workers=2) as executor:
                envios = [executor.submit(solicitar) for _ in range(2)]
                for envio in envios:
                    redireciona(envio.result(), ROTA, 303)

        registro, = solicitacoes(db, legado)
        assert registro["prazo_em"] == registro["data_local"] + timedelta(days=15)
        assert registro["confirmacao_enviada_em"] >= registro["solicitado_em"]
        assert registro["encerrado_em"] is None
        assert solicitacoes(db, outro) == []
        email.assert_called_once()

        client = cliente_autenticado(legado)
        resposta = client.get(ROTA)
        protocolo = str(registro["protocolo"]).encode()
        assert protocolo in resposta.data
        assert b'name="senha_atual"' not in resposta.data
        # O formulário desaparece depois do primeiro envio. Um POST anterior
        # ainda pode chegar com um token válido da mesma sessão.
        token = csrf(client.get("/aceitar-termos"))
        redireciona(client.post(ROTA, data={"csrf_token": token, "senha_atual": SENHA}), ROTA, 303)
        assert solicitacoes(db, legado) == [registro]
        email.assert_called_once()
        outra_tela = cliente_autenticado(outro).get(ROTA)
        assert protocolo not in outra_tela.data

    print("Concorrência, duplicidade, isolamento, prazo e confirmação única após commit: OK")


def verificar_falha_email(db, usuario):
    client = cliente_autenticado(usuario)
    with patch.object(web.resend.Emails, "send", side_effect=TimeoutError("falha simulada")) as email:
        token = csrf(client.get(ROTA))
        dados = {"csrf_token": token, "senha_atual": SENHA}
        redireciona(client.post(ROTA, data=dados), ROTA, 303)
        registro, = solicitacoes(db, usuario)
        assert registro["confirmacao_enviada_em"] is None
        resposta = client.get(ROTA)
        assert str(registro["protocolo"]).encode() in resposta.data
        assert b"Solicita\xc3\xa7\xc3\xa3o registrada." in resposta.data
        redireciona(client.post(ROTA, data=dados), ROTA, 303)
        email.assert_called_once()
        assert solicitacoes(db, usuario) == [registro]

    db.execute("""
        UPDATE solicitacoes_exclusao_conta SET encerrado_em = statement_timestamp()
        WHERE protocolo = %s
    """, (registro["protocolo"],))
    with patch.object(web.resend.Emails, "send", return_value={"id": "segundo-email"}) as email:
        redireciona(enviar(client), ROTA, 303)
        email.assert_called_once()
    anterior, nova = solicitacoes(db, usuario)
    assert anterior["encerrado_em"] is not None
    assert nova["encerrado_em"] is None and nova["protocolo"] != anterior["protocolo"]
    print("Falha de e-mail preserva protocolo; encerramento manual permite novo pedido: OK")


def main():
    web.app.config.update(TESTING=True, RATELIMIT_ENABLED=False)
    web.limiter.enabled = False
    with psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as db:
        legado = criar_usuario(db, "legado010", aceitou=False)
        outro = criar_usuario(db, "outro010", aceitou=True)
        assert db.execute("SELECT count(*) AS total FROM solicitacoes_exclusao_conta").fetchone()["total"] == 0
        tabelas = ("usuarios", "assinaturas", "pagamentos", "aceites_termos", "casamentos")

        def dados_existentes():
            return [db.execute(f"SELECT * FROM {tabela} ORDER BY id").fetchall() for tabela in tabelas]

        antes = dados_existentes()
        with (
            patch.object(web, "get_db_connection", app_connection),
            patch("requests.sessions.Session.request", side_effect=AssertionError("HTTP externo")),
            patch.object(web.resend.Emails, "send", side_effect=AssertionError("Envio real bloqueado")),
        ):
            verificar_acesso_e_validacao(db, legado, outro)
            verificar_concorrencia(db, legado, outro)
            verificar_falha_email(db, outro)
        assert dados_existentes() == antes
        print("Contas, assinaturas, pagamentos, aceites e casamentos preservados: OK")


if __name__ == "__main__":
    main()
