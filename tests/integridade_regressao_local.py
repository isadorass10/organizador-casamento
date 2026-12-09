"""Pacote 04: integridade da 013 e regressão HTTP com titulares fictícios."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from xml.etree import ElementTree

import psycopg
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

from tests.aceites_termos_local import DSN, SENHA, app_connection, csrf, formulario, redireciona, web
from tests.seguranca_auth_local import criar, entrar, post, ultimo_link


MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION = (MIGRATIONS / "013_retencao_titularidade.sql").read_text(encoding="utf-8")
PREFLIGHT = (MIGRATIONS / "preflight-013-readonly.sql").read_text(encoding="utf-8")
INSERIR_AVISO = """
    INSERT INTO retencao_avisos
        (usuario_id, assinatura_recente_id, ultimo_vencimento_em, retencao_minima_em)
    VALUES (%s, %s, '2026-01-10 12:00+00', '2026-04-10 12:00+00')
"""


def conectar():
    return psycopg.connect(DSN, autocommit=True, row_factory=dict_row)


def validar_migracao():
    incompatibilidade = """
        WITH usuarios_fixture AS (
            INSERT INTO usuarios (nome, email, senha)
            VALUES ('Divergente', 'divergente013@example.test', 'fixture'),
                   ('Titular', 'titular013@example.test', 'fixture')
            RETURNING id, nome
        ), assinatura_fixture AS (
            INSERT INTO assinaturas (usuario_id, plano, status, inicio_em, fim_em)
            SELECT id, 'trial', 'trial', timestamp '2026-01-03', timestamp '2026-01-10'
            FROM usuarios_fixture WHERE nome = 'Titular' RETURNING id
        )
        INSERT INTO retencao_avisos
            (usuario_id, assinatura_recente_id, ultimo_vencimento_em, retencao_minima_em)
        SELECT u.id, s.id, '2026-01-10 12:00+00', '2026-04-10 12:00+00'
        FROM usuarios_fixture u CROSS JOIN assinatura_fixture s WHERE u.nome = 'Divergente';
    """
    with conectar() as db:
        with TestCase().assertRaisesRegex(psycopg.errors.RaiseException, "mesmo titular"):
            db.execute(MIGRATION.replace("DO $validacao$", incompatibilidade + "\nDO $validacao$", 1))
        db.rollback()
        assert db.execute("SELECT count(*) AS n FROM retencao_avisos").fetchone()["n"] == 0
        with TestCase().assertRaises(psycopg.errors.DivisionByZero):
            db.execute(MIGRATION.replace("COMMIT;", "SELECT 1 / 0; COMMIT;"))
        db.rollback()
        assert db.execute("""
            SELECT conname FROM pg_constraint
            WHERE conrelid = 'public.retencao_avisos'::regclass
              AND contype = 'f'
              AND conname LIKE 'retencao_avisos_assinatura%'
        """).fetchall() == [{"conname": "retencao_avisos_assinatura_recente_id_fkey"}]
        assert db.execute("""
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'public.assinaturas'::regclass AND conname = 'assinaturas_id_usuario_uk'
        """).fetchone() is None
        db.execute(MIGRATION)
        with TestCase().assertRaisesRegex(psycopg.errors.RaiseException, "baseline"):
            db.execute(PREFLIGHT)
        db.rollback()
        assert db.execute("""
            SELECT count(*) AS n FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'assinaturas'
              AND column_name IN ('inicio_em', 'fim_em') AND data_type = 'timestamp without time zone'
        """).fetchone()["n"] == 2
    print("013: divergência recusada, rollback integral de DDL e preflight pós-aplicação: OK")


def assinatura(db, uid, plano, status, *, antiga):
    valores = ("2025-11-17", "2025-11-24") if antiga else ("2025-11-17", "2099-11-24")
    linha = db.execute("""
        INSERT INTO assinaturas (usuario_id, plano, status, inicio_em, fim_em)
        VALUES (%s, %s, %s, %s, %s) RETURNING id
    """, (uid, plano, status, *valores)).fetchone()
    return linha["id"]


def verificar_fk_concorrente(db, titular, outro, assinatura_id):
    barreira = Barrier(2)

    def inserir(uid):
        with conectar() as conn:
            barreira.wait(timeout=10)
            try:
                conn.execute(INSERIR_AVISO, (uid, assinatura_id))
            except psycopg.errors.ForeignKeyViolation as erro:
                return erro.diag.constraint_name
            return "ok"

    with ThreadPoolExecutor(max_workers=2) as pool:
        resultados = list(pool.map(inserir, (titular, outro)))
    assert resultados == ["ok", "retencao_avisos_assinatura_titular_fk"]
    with TestCase().assertRaises(psycopg.errors.UniqueViolation):
        db.execute(INSERIR_AVISO, (titular, assinatura_id))
    with TestCase().assertRaises(psycopg.errors.ForeignKeyViolation):
        db.execute("UPDATE assinaturas SET usuario_id = %s WHERE id = %s", (outro, assinatura_id))
    linha = db.execute("""
        SELECT usuario_id, ultimo_vencimento_em::date AS dia FROM retencao_avisos
        WHERE assinatura_recente_id = %s
    """, (assinatura_id,)).fetchone()
    assert linha["usuario_id"] == titular and linha["dia"].isoformat() == "2026-01-10"
    print("013: FK composta em inserções concorrentes, unicidade e alteração de titular: OK")


def criar_casamento(db, uid, marcador):
    return db.execute("""
        INSERT INTO casamentos (usuario_id, nome_pessoa_1, cidade)
        VALUES (%s, %s, %s) RETURNING id
    """, (uid, f"Par-{marcador}", f"Cidade-{marcador}")).fetchone()["id"]


def postar(cliente, caminho, **dados):
    return cliente.post(caminho, data={"csrf_token": csrf(cliente.get("/minha-conta")), **dados})


def dados_planejamento(db, uid, cliente, marcador):
    cat = f"Categoria-{marcador}"
    redireciona(postar(cliente, "/adicionar-categoria-fornecedor", nome=cat), "/fornecedores", 302)
    categoria = db.execute("SELECT id FROM categorias_fornecedor WHERE usuario_id = %s AND nome = %s",
                           (uid, cat)).fetchone()["id"]
    fornecedor_nome = f"Fornecedor-{marcador}"
    postar(cliente, "/add-fornecedor", nome=fornecedor_nome, categoria_id=categoria, valor="1000", valor_pago="12")
    fornecedor = db.execute("SELECT id FROM fornecedores WHERE usuario_id = %s AND nome = %s",
                            (uid, fornecedor_nome)).fetchone()["id"]
    postar(cliente, "/adicionar-pagamento-planejado/" + str(fornecedor),
           descricao=f"Planejado-{marcador}", valor="70", data_prevista="2099-12-02")
    planejado = db.execute("SELECT id FROM pagamentos_planejados WHERE fornecedor_id = %s",
                           (fornecedor,)).fetchone()["id"]
    postar(cliente, "/add-tarefa", titulo=f"Tarefa-{marcador}", categoria="Geral")
    tarefa = db.execute("SELECT id FROM tarefas WHERE usuario_id = %s AND titulo = %s",
                       (uid, f"Tarefa-{marcador}")).fetchone()["id"]
    postar(cliente, "/add-convidado", nome=f"Convidado-{marcador}", acompanhantes="1")
    convidado = db.execute("SELECT id FROM convidados WHERE usuario_id = %s AND nome = %s",
                           (uid, f"Convidado-{marcador}")).fetchone()["id"]
    redireciona(postar(cliente, "/solicitar-exclusao-conta", senha_atual=SENHA),
                "/solicitar-exclusao-conta", 303)
    protocolo = db.execute("SELECT protocolo FROM solicitacoes_exclusao_conta WHERE usuario_id = %s",
                           (uid,)).fetchone()["protocolo"]
    return categoria, fornecedor, planejado, tarefa, convidado, protocolo


def snapshot(db, uid):
    tabelas = ("usuarios", "casamentos", "tarefas", "convidados", "categorias_fornecedor",
               "fornecedores", "assinaturas", "solicitacoes_exclusao_conta", "pagamentos")
    registros = {
        tabela: db.execute(
            f"SELECT * FROM {tabela} WHERE {'id' if tabela == 'usuarios' else 'usuario_id'} = %s",
            (uid,),
        ).fetchall() for tabela in tabelas
    }
    for tabela in ("historico_pagamento", "pagamentos_planejados"):
        registros[tabela] = db.execute(f"""
            SELECT p.* FROM {tabela} p JOIN fornecedores f ON p.fornecedor_id = f.id
            WHERE f.usuario_id = %s
        """, (uid,)).fetchall()
    return registros


def tentativas_cruzadas(db, a, b, titular_b, casamento_b, ids):
    categoria, fornecedor, planejado, tarefa, convidado, protocolo = ids
    antes = snapshot(db, titular_b)
    for rota in ("/dashboard", "/onboarding", "/perfil-casamento", "/checklist", "/convidados",
                 "/fornecedores", "/financeiro", "/minha-conta", "/planos", "/solicitar-exclusao-conta"):
        ra, rb = a.get(rota), b.get(rota)
        assert (ra.status_code, rb.status_code) == (200, 200), rota
        assert b"exclusivob013" not in ra.data.lower(), rota
    assert str(protocolo).encode() in b.get("/solicitar-exclusao-conta").data
    assert str(protocolo).encode() not in a.get(
        f"/solicitar-exclusao-conta?usuario_id={titular_b}&protocolo={protocolo}"
    ).data
    for recurso in ("assinaturas", "historico_pagamento", "solicitacoes_exclusao_conta", "casamentos"):
        assert a.get(f"/{recurso}/{titular_b}").status_code == 404
    redireciona(a.get(f"/historico-pagamentos/{fornecedor}"), "/fornecedores", 302)
    assert b.get(f"/historico-pagamentos/{fornecedor}").status_code == 200

    for rota, campos in (
        (f"/update-convidado/{convidado}", {"nome": "Indevido", "acompanhantes": "2"}),
        (f"/delete-convidado/{convidado}", {}),
        (f"/toggle-tarefa/{tarefa}", {}),
        (f"/excluir-tarefa/{tarefa}", {}),
        (f"/editar-categoria-fornecedor/{categoria}", {"nome": "Indevido"}),
        (f"/excluir-categoria-fornecedor/{categoria}", {}),
        ("/add-fornecedor", {"nome": "Vinculo indevido", "categoria_id": categoria, "valor": "1000"}),
        (f"/editar-fornecedor/{fornecedor}", {"nome": "Indevido", "categoria_id": categoria, "valor": "1000"}),
        (f"/delete-fornecedor/{fornecedor}", {}),
        (f"/acrescentar-pagamento/{fornecedor}", {"valor_adicional": "20"}),
        (f"/adicionar-pagamento-planejado/{fornecedor}", {"descricao": "Indevido", "valor": "20"}),
        (f"/editar-pagamento-planejado/{planejado}", {"descricao": "Indevido", "valor": "20"}),
        (f"/excluir-pagamento-planejado/{planejado}", {}),
        (f"/registrar-planejado-como-pago/{planejado}", {"data_pagamento": "2026-12-04"}),
        ("/salvar-perfil-casamento", {"nome_pessoa_1": "Titular A", "cidade": "Cidade atualizada de A"}),
        ("/salvar-data-casamento", {"data_casamento": "2099-11-24"}),
        ("/solicitar-exclusao-conta", {"senha_atual": SENHA}),
    ):
        resposta = postar(a, rota, usuario_id=titular_b, casamento_id=casamento_b,
                         protocolo=protocolo, **campos)
        assert resposta.status_code in (302, 303), rota
        assert snapshot(db, titular_b) == antes, rota
    assert db.execute("SELECT 1 FROM fornecedores WHERE nome = 'Vinculo indevido'").fetchone() is None
    print("Duas sessões reais: leitura, destinos diretos e mutações cruzadas isoladas: OK")


def operacoes_proprias(db, cliente, uid, ids):
    categoria, fornecedor, planejado, tarefa, convidado, _ = ids
    redireciona(postar(cliente, "/salvar-onboarding", nome_pessoa_2="Novo par",
                      data_casamento="2099-11-24", cidade="Cidade onboarding"), "/dashboard", 302)
    assert db.execute("SELECT nome_pessoa_2 FROM casamentos WHERE usuario_id = %s",
                      (uid,)).fetchone()["nome_pessoa_2"] == "Novo par"
    assert cliente.get("/dashboard").status_code == 200
    postar(cliente, f"/toggle-tarefa/{tarefa}")
    assert db.execute("SELECT concluido FROM tarefas WHERE id = %s", (tarefa,)).fetchone()["concluido"] == 1
    postar(cliente, f"/update-convidado/{convidado}", nome="Novo convidado", acompanhantes="2")
    assert db.execute("SELECT nome FROM convidados WHERE id = %s", (convidado,)).fetchone()["nome"] == "Novo convidado"
    postar(cliente, f"/editar-categoria-fornecedor/{categoria}", nome="Nova categoria")
    assert db.execute("SELECT nome FROM categorias_fornecedor WHERE id = %s", (categoria,)).fetchone()["nome"] == "Nova categoria"
    postar(cliente, f"/editar-fornecedor/{fornecedor}", nome="Novo fornecedor", categoria_id=categoria, valor="1200")
    assert db.execute("SELECT nome FROM fornecedores WHERE id = %s", (fornecedor,)).fetchone()["nome"] == "Novo fornecedor"
    postar(cliente, f"/editar-pagamento-planejado/{planejado}", descricao="Nova taxa", valor="74")
    postar(cliente, f"/registrar-planejado-como-pago/{planejado}", data_pagamento="2026-12-04")
    assert db.execute("SELECT descricao, status FROM pagamentos_planejados WHERE id = %s",
                      (planejado,)).fetchone() == {"descricao": "Nova taxa", "status": "Pago"}
    assert db.execute("SELECT count(*) AS n FROM historico_pagamento WHERE fornecedor_id = %s",
                      (fornecedor,)).fetchone()["n"] == 2
    listar = cliente.get(f"/historico-pagamentos/{fornecedor}")
    assert listar.status_code == 200 and b"Novo fornecedor" in listar.data
    postar(cliente, f"/adicionar-pagamento-planejado/{fornecedor}", descricao="Remover pendente", valor="30")
    pendente = db.execute("""
        SELECT id FROM pagamentos_planejados WHERE fornecedor_id = %s AND descricao = 'Remover pendente'
    """, (fornecedor,)).fetchone()["id"]
    postar(cliente, f"/excluir-pagamento-planejado/{pendente}")
    assert db.execute("SELECT 1 FROM pagamentos_planejados WHERE id = %s", (pendente,)).fetchone() is None
    postar(cliente, f"/excluir-tarefa/{tarefa}")
    postar(cliente, f"/delete-convidado/{convidado}")
    assert db.execute("SELECT 1 FROM tarefas WHERE id = %s", (tarefa,)).fetchone() is None
    assert db.execute("SELECT 1 FROM convidados WHERE id = %s", (convidado,)).fetchone() is None
    postar(cliente, f"/delete-fornecedor/{fornecedor}")
    postar(cliente, f"/excluir-categoria-fornecedor/{categoria}")
    assert db.execute("SELECT 1 FROM fornecedores WHERE id = %s", (fornecedor,)).fetchone() is None
    assert db.execute("SELECT 1 FROM historico_pagamento WHERE fornecedor_id = %s", (fornecedor,)).fetchone() is None
    assert db.execute("SELECT 1 FROM categorias_fornecedor WHERE id = %s", (categoria,)).fetchone() is None
    print("Onboarding e operações próprias de tarefas, convidados, fornecedores, categorias e financeiro: OK")


def verificar_expiracao_e_pagamentos(db, a, b, uid_a, uid_b):
    assert web.obter_acesso_usuario(uid_a)["tem_acesso"]
    acesso_interno = web.obter_acesso_usuario(uid_b)
    assert acesso_interno["tem_acesso"] and acesso_interno["motivo"] == "interno"
    assert db.execute("SELECT count(*) AS n FROM pagamentos WHERE usuario_id = %s",
                      (uid_b,)).fetchone()["n"] == 0

    assinatura_expirada = db.execute("""
        UPDATE assinaturas SET inicio_em = timestamp '2025-11-17', fim_em = timestamp '2025-11-24'
        WHERE usuario_id = %s AND plano = 'trial' RETURNING id
    """, (uid_a,)).fetchone()
    assert assinatura_expirada and not web.obter_acesso_usuario(uid_a)["tem_acesso"]
    redireciona(a.get("/dashboard"), "/planos", 302)
    interno = "Você já tem acesso completo ao Preparaí.".encode()
    assert interno not in a.get(f"/planos?usuario_id={uid_b}").data
    assert interno in b.get(f"/planos?usuario_id={uid_a}").data
    redireciona(postar(a, "/add-tarefa", titulo="Bloquear apos vencimento"), "/planos", 302)
    assert not db.execute("SELECT 1 FROM tarefas WHERE titulo = 'Bloquear apos vencimento'").fetchone()
    assert a.get("/minha-conta").status_code == 200
    assert a.get("/solicitar-exclusao-conta").status_code == 200
    assert b.get("/dashboard").status_code == 200
    with patch.object(web, "criar_cobranca_asaas", side_effect=AssertionError("Checkout bloqueado")) as checkout:
        redireciona(postar(b, "/iniciar-checkout/6_meses"), "/planos", 302)
        checkout.assert_not_called()
    assert b.post("/webhooks/asaas", json={}).status_code == 503
    print("Trial, expiração, interno ativo sem pagamento, checkout e webhook bloqueados: OK")


def verificar_publicas():
    client = web.app.test_client()
    for rota in ("/", "/sobre", "/funcionalidades", "/funcionalidades/convidados", "/blog",
                 "/blog/como-organizar-um-casamento", "/termos-de-uso", "/politica-de-privacidade",
                 "/politica-de-cancelamento-e-reembolso", "/sitemap.xml", "/robots.txt"):
        assert client.get(rota).status_code == 200, rota
    sitemap = ElementTree.fromstring(client.get("/sitemap.xml").data)
    urls = [no.text for no in sitemap.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    assert any(url.endswith("/blog/como-organizar-um-casamento") for url in urls)
    assert b"Sitemap:" in client.get("/robots.txt").data
    print("Páginas públicas, blog, sitemap e robots.txt: OK")


def main():
    web.app.config["TESTING"] = True
    web.limiter.enabled = False
    with (
        conectar() as db,
        patch.object(web, "get_db_connection", app_connection),
        patch("requests.sessions.Session.request", side_effect=AssertionError("HTTP externo")),
        patch.object(web.resend.Emails, "send", return_value={"id": str(uuid4())}) as envio,
    ):
        email_a, email_b = "titular-a013@example.test", "exclusivoB013@example.test".lower()
        uid_a = criar(db, email_a)
        uid_b = db.execute("""
            INSERT INTO usuarios (nome, email, senha)
            VALUES ('Interno fictício', %s, %s) RETURNING id
        """, (email_b, generate_password_hash(SENHA))).fetchone()["id"]
        assinatura_a = assinatura(db, uid_a, "trial", "trial", antiga=False)
        assinatura(db, uid_b, "trial", "trial", antiga=True)
        assinatura(db, uid_b, "interno", "ativo", antiga=True)
        criar_casamento(db, uid_a, "titularA013")
        casamento_b = criar_casamento(db, uid_b, "exclusivoB013")
        a, b = entrar(email_a), entrar(email_b)
        redireciona(b.get("/dashboard"), "/verificar-email", 303)
        redireciona(post(b, "/verificar-email", {}), "/verificar-email", 303)
        confirmacao = ultimo_link(envio, "/confirmar-email", email_b)
        redireciona(post(b, "/confirmar-email", {"token": confirmacao}), "/onboarding", 303)
        redireciona(b.get("/dashboard"), "/aceitar-termos", 303)
        aceite = formulario(b, "/aceitar-termos")
        redireciona(b.post("/aceitar-termos", data=aceite), "/dashboard", 303)
        assert b.get("/dashboard").status_code == 200
        ids_a = dados_planejamento(db, uid_a, a, "titularA013")
        ids_b = dados_planejamento(db, uid_b, b, "exclusivoB013")
        tentativas_cruzadas(db, a, b, uid_b, casamento_b, ids_b)
        operacoes_proprias(db, a, uid_a, ids_a)
        verificar_fk_concorrente(db, uid_a, uid_b, assinatura_a)
        verificar_publicas()
        verificar_expiracao_e_pagamentos(db, a, b, uid_a, uid_b)


if __name__ == "__main__":
    if sys.argv[1:] == ["--migrar"]:
        validar_migracao()
    else:
        main()
