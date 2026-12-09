"""Pacote 02: arquivos fictícios, logs em memória e serviços simulados."""
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import retencao
from privacidade_operacional import ErroAsaas, registrar_evento
from tests.aceites_termos_local import csrf, web


SINAIS = (
    "email-fixture@example.test", "cpf-fixture-00011122233",
    "senha-fixture-privacidade", "token-fixture-privacidade",
    "pagamento-fixture-privacidade", "protocolo-fixture-privacidade",
)
CONTEUDO = " ".join(SINAIS)


def sem_dados(texto):
    for sinal in SINAIS:
        assert sinal not in texto


def verificar_estaticos():
    web.app.config["TESTING"] = True
    client = web.app.test_client()
    for nome in ("logo-horizontal.png", "favicon.png", "icone.png"):
        resposta = client.get(f"/static/brand/{nome}")
        assert resposta.status_code == 200 and resposta.mimetype == "image/png"

    with tempfile.TemporaryDirectory(prefix="preparai-assets-fixture-") as pasta:
        raiz = Path(pasta)
        uploads = raiz / "uploads"
        uploads.mkdir()
        arquivo = uploads / "foto-fixture.png"
        dado_ficticio = b"foto ficticia que nao pode ser servida"
        arquivo.write_bytes(dado_ficticio)
        (raiz / "asset-publico.css").write_bytes(b"body { color: black; }")
        anterior = web.app.static_folder
        web.app.static_folder = str(raiz)
        try:
            assert client.get("/static/asset-publico.css").status_code == 200
            for caminho in (
                "/static/uploads/foto-fixture.png",
                "/static//uploads/foto-fixture.png",
                "/static/uPloAds/foto-fixture.png",
                "/static/%75ploads/foto-fixture.png",
                "/static/%2575ploads/foto-fixture.png",
                "/static/uploads%2Ffoto-fixture.png",
                "/static/uploads%252Ffoto-fixture.png",
                "/static/uploads%5Cfoto-fixture.png",
                "/static/uploads%255Cfoto-fixture.png",
                "/static/uploads.%20/foto-fixture.png",
                "/static/uploads%3A%3A%24DATA/foto-fixture.png",
                "/static/brand/%2e%2e/uploads/foto-fixture.png",
                "/static/./uploads/foto-fixture.png",
                "/static%5Cuploads%5Cfoto-fixture.png",
            ):
                for metodo in ("GET", "HEAD"):
                    resposta = client.open(caminho, method=metodo)
                    assert resposta.status_code == 404, (metodo, caminho, resposta.status_code)
                    assert dado_ficticio not in resposta.data
            assert client.post("/upload-foto-casal").status_code == 404
        finally:
            web.app.static_folder = anterior
        assert arquivo.read_bytes() == dado_ficticio
    print("Upload removido, URLs antigas e aliases bloqueados, assets públicos preservados: OK")


def verificar_asaas():
    for status, ok in ((422, False), (200, True)):
        resposta = Mock(status_code=status, ok=ok, content=CONTEUDO.encode())
        resposta.json.side_effect = ValueError(CONTEUDO)
        with (
            patch.object(web, "ASAAS_API_KEY", "chave-fixture"),
            patch.object(web.requests, "request", return_value=resposta),
            unittest.TestCase().assertRaises(ErroAsaas) as falha,
        ):
            web.requisicao_asaas("POST", "customers", {"cpfCnpj": SINAIS[1]})
        assert falha.exception.status == status
        assert falha.exception.codigo == ("asaas_resposta_invalida" if ok else "asaas_http")
        sem_dados(str(falha.exception))
        if not ok:
            resposta.json.assert_not_called()
        with unittest.TestCase().assertLogs("app", level="ERROR") as logs:
            registrar_evento(web.logger, "asaas_fixture", erro=falha.exception)
        saida = "\n".join(logs.output)
        sem_dados(saida)
        assert f"status_externo={status}" in saida
        assert re.search(r"correlacao=[0-9a-f]{32}", saida)

    with (
        patch.object(web, "ASAAS_API_KEY", "chave-fixture"),
        patch.object(web.requests, "request", side_effect=web.requests.Timeout(CONTEUDO)),
        unittest.TestCase().assertRaises(ErroAsaas) as falha,
    ):
        web.requisicao_asaas("GET", SINAIS[4])
    assert str(falha.exception) == "asaas_timeout"
    print("Asaas: corpo, URL e exceções do transporte fora dos logs: OK")


def verificar_logs_http():
    client = web.app.test_client()
    token = csrf(client.get("/login"))
    with (
        patch.object(web, "get_db_connection", side_effect=RuntimeError(CONTEUDO)),
        unittest.TestCase().assertLogs("app", level="ERROR") as logs,
    ):
        resposta = client.post("/login?valor=" + SINAIS[3], data={
            "email": SINAIS[0], "senha": SINAIS[2], "csrf_token": token,
        })
    assert resposta.status_code == 500
    correlacao = resposta.headers["X-Request-ID"]
    assert re.fullmatch(r"[0-9a-f]{32}", correlacao)
    assert f"correlacao={correlacao}" in "\n".join(logs.output)
    sem_dados("\n".join(logs.output) + resposta.get_data(as_text=True))

    conexao = Mock()
    conexao.execute.return_value.fetchone.return_value = None
    with (
        patch.dict(os.environ, ASAAS_WEBHOOK_HABILITADO="true"),
        patch.object(web, "ASAAS_WEBHOOK_TOKEN", "somente-fixture"),
        patch.object(web, "get_db_connection", return_value=conexao),
        unittest.TestCase().assertLogs("app", level="WARNING") as logs,
    ):
        resposta = client.post("/webhooks/asaas", headers={"asaas-access-token": "somente-fixture"},
                                json={"id": SINAIS[3], "event": SINAIS[0], "payment": {"id": SINAIS[4]}})
    assert resposta.status_code == 404
    sem_dados("\n".join(logs.output) + resposta.get_data(as_text=True))

    with (
        patch.object(web.resend.Emails, "send", side_effect=RuntimeError(CONTEUDO)),
        unittest.TestCase().assertLogs("app", level="WARNING") as logs,
    ):
        assert not web.enviar_email_auth(SINAIS[0], "Assunto fictício", CONTEUDO)
    sem_dados("\n".join(logs.output))
    print("HTTP, autenticação, webhook simulado e falha de e-mail com logs sanitizados: OK")


def verificar_saida_retencao():
    resultado = {
        "situacao": "preparado", "aviso_id": 42, "tentativa": 1,
        "mensagem": {"destinatario": SINAIS[0], "texto": CONTEUDO},
    }
    with (
        patch("sys.argv", ["retencao", "101"]),
        patch.dict(os.environ, PREPARAI_RETENCAO_DSN="dsn-ficticia-sem-conexao"),
        patch.object(retencao, "conectar_postgres"),
        patch.object(retencao, "preparar_aviso", return_value=resultado),
        redirect_stdout(io.StringIO()) as saida,
    ):
        retencao.main()
    assert json.loads(saida.getvalue()) == {"situacao": "preparado", "aviso_id": 42, "tentativa": 1}
    sem_dados(saida.getvalue())

    with (
        patch("sys.argv", ["retencao", "101"]),
        patch.dict(os.environ, PREPARAI_RETENCAO_DSN="dsn-ficticia-sem-conexao"),
        patch.object(retencao, "conectar_postgres", side_effect=RuntimeError(CONTEUDO)),
        unittest.TestCase().assertLogs("retencao", level="ERROR") as logs,
        unittest.TestCase().assertRaises(SystemExit) as falha,
    ):
        retencao.main()
    assert falha.exception.code == 1
    sem_dados("\n".join(logs.output))
    with (
        patch("sys.argv", ["retencao", SINAIS[0]]),
        redirect_stderr(io.StringIO()) as erros,
        unittest.TestCase().assertRaises(SystemExit) as falha,
    ):
        retencao.main()
    assert falha.exception.code == 2
    sem_dados(erros.getvalue())
    print("Resumo de retenção e falhas sem destinatário, conteúdo ou DSN: OK")


if __name__ == "__main__":
    verificar_estaticos()
    verificar_asaas()
    verificar_logs_http()
    verificar_saida_retencao()
