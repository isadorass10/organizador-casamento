"""Integration checks against the fresh, loopback-only fixture database."""

import os
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row

# Never load the application's local configuration or credentials.
os.environ.update(
    SECRET_KEY="fixture-secret",
    RESEND_API_KEY="fixture-resend",
    REDIS_URL="",
    FLASK_ENV="development",
    ASAAS_WEBHOOK_HABILITADO="true",
    ASAAS_WEBHOOK_TOKEN="fixture-token",
)
with patch("dotenv.load_dotenv"):
    import app as web

from database import DatabaseConnection


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (ROOT / "migrations/008_integridade_pagamentos_categorias.sql").read_text(
    encoding="utf-8"
)
DSN = "host=127.0.0.1 port=56483 dbname=preparai_fixture user=preparai_fixture sslmode=disable"


def connect(**kwargs):
    return psycopg.connect(DSN, row_factory=dict_row, **kwargs)


def app_connection():
    db = DatabaseConnection.__new__(DatabaseConnection)
    db.conn = connect()
    return db


def expect_error(db, error, sql, message=None):
    try:
        db.execute(sql)
    except error as exc:
        db.rollback()
        if message is not None:
            assert message in str(exc), str(exc)
    else:
        raise AssertionError(f"Expected {error.__name__}: {sql[:100]}")


def check_migration(db):
    db.execute("""
        INSERT INTO usuarios (id, nome, email, senha) VALUES
            (101, 'A', 'a@example.test', 'fixture'), (202, 'B', 'b@example.test', 'fixture');
        INSERT INTO pagamentos
            (id, usuario_id, plano, valor, asaas_payment_id, external_reference, status)
        VALUES
            (101, 101, '6_meses', 59.90, 'pay_card', 'ref_card', 'PENDING'),
            (102, 101, '6_meses', 59.90, 'pay_pix', 'ref_pix', 'PENDING'),
            (103, 202, '6_meses', 59.90, 'pay_other', 'ref_other', 'CONFIRMED'),
            (104, 101, 'desconhecido', 59.90, 'pay_retry', 'ref_retry', 'PENDING');
        INSERT INTO assinaturas (usuario_id, plano, status, inicio_em, fim_em, pagamento_id)
        VALUES
            (101, 'trial', 'trial', now(), now() + interval '7 days', NULL),
            (101, 'interno', 'ativo', now(), now() + interval '1 year', NULL),
            (202, '6_meses', 'ativo', now(), now() + interval '6 months', 103);
        INSERT INTO categorias_fornecedor (id, usuario_id, nome)
        VALUES (101, 101, 'A'), (202, 202, 'B');
        INSERT INTO fornecedores (id, usuario_id, nome, categoria_id)
        VALUES (101, 101, 'A', 101), (102, 101, 'Livre', NULL), (202, 202, 'B', 202);
    """)

    cases = [
        ("UPDATE pagamentos SET status = NULL WHERE id = 101", "campos obrigatórios"),
        ("UPDATE pagamentos SET external_reference = ' ' WHERE id = 101", "campos obrigatórios"),
        ("UPDATE pagamentos SET asaas_payment_id = 'pay_pix' WHERE id = 101", "duplicados"),
        ("UPDATE pagamentos SET external_reference = 'ref_pix' WHERE id = 101", "duplicados"),
        ("UPDATE assinaturas SET plano = '12_meses' WHERE pagamento_id = 103", "assinatura"),
        ("UPDATE assinaturas SET usuario_id = 101 WHERE pagamento_id = 103", "assinatura"),
        ("UPDATE fornecedores SET categoria_id = 202 WHERE id = 101", "fornecedor"),
    ]
    for mutation, message in cases:
        # A migration COMMIT ends the transaction, so each failed case
        # runs the same DDL with the invalid fixture inside its BEGIN.
        sql = MIGRATION.replace("DO $preflight$", f"{mutation};\nDO $preflight$", 1)
        expect_error(db, psycopg.errors.RaiseException, sql, message)

    expect_error(
        db, psycopg.errors.DivisionByZero,
        MIGRATION.replace("COMMIT;", "SELECT 1 / 0;\nCOMMIT;"),
    )
    columns = db.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'pagamentos'
          AND column_name IN ('criado_em', 'confirmado_em')
    """).fetchall()
    assert columns == []
    assert db.execute("SELECT status FROM pagamentos WHERE id = 101").fetchone()["status"] == "PENDING"

    db.execute(MIGRATION)
    expect_error(db, psycopg.errors.RaiseException, MIGRATION, "timestamps já existem")
    assert all(
        row["criado_em"] is None and row["confirmado_em"] is None
        for row in db.execute("SELECT criado_em, confirmado_em FROM pagamentos").fetchall()
    )

    for field, value in [("asaas_payment_id", "'pay_pix'"), ("external_reference", "'ref_pix'")]:
        expect_error(
            db, psycopg.errors.UniqueViolation, f"UPDATE pagamentos SET {field} = {value} WHERE id = 101"
        )
    for field in ("asaas_payment_id", "external_reference", "status"):
        expect_error(
            db, psycopg.errors.NotNullViolation, f"UPDATE pagamentos SET {field} = NULL WHERE id = 101"
        )
    for sql in (
        "UPDATE assinaturas SET usuario_id = 101 WHERE pagamento_id = 103",
        "UPDATE assinaturas SET plano = '12_meses' WHERE pagamento_id = 103",
        "UPDATE pagamentos SET plano = '12_meses' WHERE id = 103",
        "UPDATE fornecedores SET categoria_id = 202 WHERE id = 101",
        "UPDATE categorias_fornecedor SET usuario_id = 202 WHERE id = 101",
    ):
        expect_error(db, psycopg.errors.ForeignKeyViolation, sql)

    db.execute("DELETE FROM categorias_fornecedor WHERE id = 101")
    assert db.execute("""
        SELECT usuario_id, categoria_id FROM fornecedores ORDER BY id
    """).fetchall() == [
        {"usuario_id": 101, "categoria_id": None},
        {"usuario_id": 101, "categoria_id": None},
        {"usuario_id": 202, "categoria_id": 202},
    ]
    print("Migration: preflight, rollback de DDL, reexecução recusada e integridade OK")


def check_webhook(db):
    client = web.app.test_client()

    def event(key, kind, payment, billing="CREDIT_CARD"):
        return client.post(
            "/webhooks/asaas",
            headers={"asaas-access-token": "fixture-token"},
            json={"id": key, "event": kind, "payment": {"id": payment, "billingType": billing}},
        )

    def confirmation(payment_id):
        return db.execute(
            "SELECT confirmado_em FROM pagamentos WHERE id = %s", (payment_id,)
        ).fetchone()["confirmado_em"]

    with patch.object(web, "get_db_connection", app_connection):
        with (
            patch.object(web, "obter_ou_criar_cliente_asaas", return_value="fixture_customer"),
            patch.object(
                web, "requisicao_asaas",
                side_effect=[
                    {"status": "OVERDUE"},
                    {"id": "pay_new", "invoiceUrl": "https://example.test/charge", "status": None},
                ],
            ) as gateway,
        ):
            assert web.criar_cobranca_asaas(101, "6_meses")["id"] == "pay_new"
            reference = gateway.call_args.args[2]["externalReference"]
        created = db.execute("""
            SELECT status, criado_em, confirmado_em, external_reference
            FROM pagamentos WHERE asaas_payment_id = 'pay_new'
        """).fetchone()
        assert created["external_reference"] == reference
        assert created["status"] == "PENDING" and created["criado_em"] is not None
        assert created["confirmado_em"] is None

        assert event("card-1", "PAYMENT_CONFIRMED", "pay_card").status_code == 200
        first = confirmation(101)
        assert first is not None
        duplicate = event("card-1", "PAYMENT_CONFIRMED", "pay_card")
        assert duplicate.status_code == 200 and duplicate.json["duplicado"]
        assert event("card-2", "PAYMENT_RECEIVED", "pay_card").status_code == 200
        assert confirmation(101) == first
        assert db.execute("SELECT count(*) AS n FROM assinaturas WHERE pagamento_id = 101").fetchone()["n"] == 1

        assert event("pix-1", "PAYMENT_CONFIRMED", "pay_pix", "PIX").status_code == 200
        assert confirmation(102) is None
        assert event("pix-2", "PAYMENT_RECEIVED", "pay_pix", "PIX").status_code == 200
        assert confirmation(102) is not None

        assert event("refund-1", "PAYMENT_REFUNDED", "pay_card").status_code == 200
        duplicate = event("refund-1", "PAYMENT_REFUNDED", "pay_card")
        assert duplicate.status_code == 200 and duplicate.json["duplicado"]
        assert confirmation(101) == first and confirmation(103) is None
        assert db.execute("""
            SELECT p.status AS pagamento, a.status AS assinatura
            FROM pagamentos p JOIN assinaturas a ON a.pagamento_id = p.id
            WHERE p.id = 101
        """).fetchone() == {"pagamento": "REFUNDED", "assinatura": "cancelado"}
        assert db.execute("""
            SELECT plano, status FROM assinaturas WHERE pagamento_id IS DISTINCT FROM 101
            ORDER BY id
        """).fetchall() == [
            {"plano": "trial", "status": "trial"},
            {"plano": "interno", "status": "ativo"},
            {"plano": "6_meses", "status": "ativo"},
            {"plano": "6_meses", "status": "ativo"},
        ]

        assert event("retry-1", "PAYMENT_RECEIVED", "pay_retry").status_code == 500
        assert confirmation(104) is None
        assert db.execute("SELECT status FROM pagamentos WHERE id = 104").fetchone()["status"] == "PENDING"
        assert db.execute(
            "SELECT 1 FROM asaas_webhook_eventos WHERE evento_id = 'retry-1'"
        ).fetchone() is None
        db.execute("UPDATE pagamentos SET plano = '6_meses' WHERE id = 104")
        assert event("retry-1", "PAYMENT_RECEIVED", "pay_retry").status_code == 200
        assert confirmation(104) is not None
    print("Aplicação: cobrança, cartão, Pix, idempotência, estorno, trial/interno e retry OK")


if __name__ == "__main__":
    with connect(autocommit=True) as db:
        check_migration(db)
        check_webhook(db)
