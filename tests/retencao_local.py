"""Validação da 011 no cluster descartável do runner."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

import retencao
from tests.aceites_termos_local import DSN


def usuario(db, nome, email=None, plano_legado=None):
    return db.execute("""
        INSERT INTO usuarios (nome, email, senha, plano)
        VALUES (%s, %s, 'fixture', %s) RETURNING id
    """, (nome, email if email is not None else f"{nome}@example.test", plano_legado)).fetchone()["id"]


def pagamento(db, uid, plano="6_meses", status="RECEIVED"):
    referencia = uuid4().hex
    return db.execute("""
        INSERT INTO pagamentos (usuario_id, plano, valor, asaas_payment_id, external_reference, status)
        VALUES (%s, %s, 59.90, %s, %s, %s) RETURNING id
    """, (uid, plano, f"pay_{referencia}", referencia, status)).fetchone()["id"]


def assinatura(db, uid, fim, plano="trial", status="trial", pgto=None, inicio=None):
    return db.execute("""
        INSERT INTO assinaturas (usuario_id, plano, status, inicio_em, fim_em, pagamento_id)
        VALUES (%s, %s, %s, %s::timestamptz AT TIME ZONE 'UTC',
            %s::timestamptz AT TIME ZONE 'UTC', %s) RETURNING id
    """, (uid, plano, status, inicio or fim - timedelta(days=7), fim, pgto)).fetchone()["id"]


def previsao(db, uid, agora, trial="UTC", pago="UTC"):
    return db.execute(
        "SELECT * FROM classificar_retencao(%s, %s, %s, %s)", (agora, trial, pago, uid)
    ).fetchone()


def checar_prazos(db, agora):
    trial = usuario(db, "trial011")
    fim_trial = agora - timedelta(days=60)
    assinatura(db, trial, fim_trial)
    p = previsao(db, trial, agora)
    assert p["situacao"] == "elegivel"
    assert p["retencao_minima_em"] == fim_trial + timedelta(days=90)
    assert p["aviso_desde_em"] == agora
    assert previsao(db, trial, agora - timedelta(microseconds=1))["aviso_desde_em"] == agora
    assert previsao(db, trial, agora, trial=None)["situacao"] == "fuso_nao_validado"
    assert previsao(db, trial, agora, trial="America/Sao_Paulo")["ultimo_vencimento_em"] == (
        fim_trial + timedelta(hours=3)
    )
    db.execute("SET TIME ZONE 'Pacific/Auckland'")
    assert previsao(db, trial, agora) == p
    db.execute("SET TIME ZONE 'UTC'")

    pago = usuario(db, "pago011")
    fim_pago = agora - timedelta(days=200)
    assinatura(db, pago, fim_pago, "6_meses", "ativo", pagamento(db, pago))
    assinatura(db, pago, agora - timedelta(days=130))
    p = previsao(db, pago, agora)
    assert p["retencao_minima_em"] == fim_pago + timedelta(days=180)
    assert p["aviso_desde_em"] == fim_pago + timedelta(days=150)
    assert p["exclusao_prevista_em"] == agora + timedelta(days=30)
    assert previsao(db, pago, agora, pago=None)["situacao"] == "fuso_nao_validado"
    cedo = usuario(db, "cedo011")
    assinatura(db, cedo, agora - timedelta(days=59))
    assert retencao.preparar_aviso(db, cedo, "UTC") == {"situacao": "fora_da_janela"}
    print("Prazos de 90/180 dias, janela de 30 dias, atraso e fusos: OK")


def checar_protecoes(db, agora):
    def bloqueado(uid, situacao):
        assert previsao(db, uid, agora)["situacao"] == situacao
        assert retencao.preparar_aviso(db, uid, "UTC", "UTC") == {"situacao": situacao}

    fim = agora - timedelta(days=80)
    interno = usuario(db, "interno011")
    assinatura(db, interno, fim)
    assinatura(db, interno, fim, "interno", "ativo")
    bloqueado(interno, "interno_ativo")

    manual = usuario(db, "manual011")
    assinatura(db, manual, fim)
    assert previsao(db, manual, agora)["situacao"] == "elegivel"
    db.execute("""
        INSERT INTO solicitacoes_exclusao_conta (protocolo, usuario_id) VALUES (%s, %s)
    """, (uuid4(), manual))
    bloqueado(manual, "exclusao_manual_pendente")

    legado = usuario(db, "legado011", plano_legado="plano antigo")
    assinatura(db, legado, fim)
    bloqueado(legado, "revisao_legado")

    sem = usuario(db, "sem011")
    bloqueado(sem, "sem_assinatura")
    assinatura(db, sem, fim, "trial", "cancelado")
    bloqueado(sem, "revisao_assinatura")

    estorno = usuario(db, "estorno011")
    assinatura(db, estorno, fim, "6_meses", "cancelado", pagamento(db, estorno, status="REFUNDED"))
    bloqueado(estorno, "revisao_pagamento")

    renovado = usuario(db, "renovado011")
    assinatura(db, renovado, fim)
    assert previsao(db, renovado, agora)["situacao"] == "elegivel"
    pgto = pagamento(db, renovado, status="PENDING")
    bloqueado(renovado, "revisao_pagamento")
    db.execute("UPDATE pagamentos SET status = 'CONFIRMED' WHERE id = %s", (pgto,))
    assinatura(db, renovado, agora + timedelta(days=180), "6_meses", "ativo", pgto,
               inicio=agora + timedelta(days=1))
    bloqueado(renovado, "vigente_ou_futura")

    ativo = usuario(db, "ativo011")
    assinatura(db, ativo, agora + timedelta(days=1))
    bloqueado(ativo, "vigente_ou_futura")
    assert db.execute("SELECT count(*) AS n FROM retencao_avisos").fetchone()["n"] == 0
    print("Revalidação, planos ativos/futuros, internos, renovação, cobrança ambígua e exclusão manual: OK")


def checar_tentativas(db, agora):
    uid = usuario(db, "aviso011", email="endereco invalido")
    assinatura(db, uid, agora - timedelta(days=110))
    falha = retencao.preparar_aviso(db, uid, "UTC")
    assert (falha["situacao"], falha["motivo"], falha["tentativa"]) == (
        "falhou", "destinatario_invalido", 1
    )
    db.execute("UPDATE usuarios SET email = 'aviso011@example.test' WHERE id = %s", (uid,))

    barreira = Barrier(2)

    def concorrer():
        with psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as conn:
            barreira.wait(timeout=10)
            return retencao.preparar_aviso(conn, uid, "UTC")

    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = [pool.submit(concorrer) for _ in range(2)]
        resultados = [futuro.result(timeout=15) for futuro in resultados]
    assert sorted(r["situacao"] for r in resultados) == ["ja_preparado", "preparado"]
    preparado, = [r for r in resultados if r["situacao"] == "preparado"]
    assert preparado["mensagem"]["destinatario"] == "aviso011@example.test"
    tentativas = db.execute("""
        SELECT * FROM retencao_aviso_tentativas WHERE aviso_id = %s ORDER BY numero
    """, (falha["aviso_id"],)).fetchall()
    assert [(t["numero"], t["resultado"]) for t in tentativas] == [(1, "falhou"), (2, "preparado")]
    assert tentativas[1]["exclusao_prevista_em"] == tentativas[1]["tentado_em"] + timedelta(days=30)
    assert tentativas[1]["fuso_trial"] == "UTC"
    assert retencao.preparar_aviso(db, uid, "America/Sao_Paulo")["situacao"] == "revisao_ciclo"

    # Uma renovação posterior invalida a preparação anterior para fins operacionais
    # e o próximo vencimento pode abrir um novo ciclo.
    pgto = pagamento(db, uid)
    renovacao = assinatura(db, uid, agora + timedelta(days=180), "6_meses", "ativo", pgto)
    assert retencao.preparar_aviso(db, uid, "UTC", "UTC") == {"situacao": "vigente_ou_futura"}
    assert previsao(db, uid, agora + timedelta(days=330))["assinatura_recente_id"] == renovacao

    teto = usuario(db, "teto011")
    assinatura(db, teto, agora - timedelta(days=75))
    with patch.object(retencao, "montar_aviso", side_effect=ValueError("falha simulada")):
        for numero in range(1, 4):
            r = retencao.preparar_aviso(db, teto, "UTC")
            assert (r["situacao"], r["motivo"], r["tentativa"]) == ("falhou", "erro_preparacao", numero)
    assert retencao.preparar_aviso(db, teto, "UTC")["situacao"] == "limite_de_tentativas"
    print("Falhas, correção de destinatário, concorrência, teto e novo ciclo de retenção: OK")


def main():
    with psycopg.connect(DSN, autocommit=True, row_factory=dict_row) as db:
        db.execute("SET TIME ZONE 'UTC'")
        agora = db.execute("SELECT clock_timestamp() AS agora").fetchone()["agora"]
        checar_prazos(db, agora)
        checar_protecoes(db, agora)
        checar_tentativas(db, agora)


if __name__ == "__main__":
    main()
