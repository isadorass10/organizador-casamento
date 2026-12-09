"""Planner de casamento — aplicação Flask consolidada.

Substitua o app.py do projeto por este arquivo. Mantenha o database.py,
database.db, .env (SECRET_KEY) e os templates existentes, incluindo
templates/onboarding.html. Dependências: Flask e python-dotenv.
As tabelas são as já utilizadas no projeto; este arquivo não recria o banco.
Fluxo: cadastro -> confirmação de e-mail -> onboarding -> dashboard.
"""

import os
import sys
import math
import resend
import logging
import requests
import secrets
import calendar
import hmac
from functools import wraps
from datetime import datetime, date, timedelta
from conteudo_funcionalidades import FUNCIONALIDADES
from conteudo_blog import ARTIGOS
from flask import abort
from pathlib import Path
from uuid import uuid4
from flask_wtf.csrf import CSRFProtect
from psycopg.errors import UniqueViolation

from flask import (
    g,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from database import get_db_connection, producao
from infra_seguranca import LIMITES, ROTAS_AUTH, LimitadorAutenticacao, cabecalhos_http, configurar_proxies
from privacidade_operacional import (
    AcessoLocalSemDados, ErroAsaas, FlaskPreparaI, registrar_evento, segmentos_url,
)
from seguranca_auth import (
    configurar_origem, consumir_token, criar_sessao, gerar_token, hash_segredo,
    normalizar_email, revogar_credenciais, senha_confere, sessao_ativa, usuario_bloqueado,
)
# ==========================================================
# CONFIGURAÇÕES
# ==========================================================

BASE_DIR = Path(__file__).resolve().parent

EM_PRODUCAO = producao()


# ==========================================================
# PLANOS PREPARAÍ
# ==========================================================

PLANOS = {
    "6_meses": {
        "nome": "6 meses",
        "meses": 6,
        "valor": 59.90,
    },
    "12_meses": {
        "nome": "12 meses",
        "meses": 12,
        "valor": 89.90,
    },
    "24_meses": {
        "nome": "24 meses",
        "meses": 24,
        "valor": 129.90,
    },
}

# ==========================================================
# ASAAS
# ==========================================================

ASAAS_API_URL = os.getenv(
    "ASAAS_API_URL",
    "https://api-sandbox.asaas.com/v3",
).rstrip("/")

ASAAS_API_KEY = os.getenv("ASAAS_API_KEY")
ASAAS_WEBHOOK_TOKEN = os.getenv("ASAAS_WEBHOOK_TOKEN", "")


def requisicao_asaas(metodo, endpoint, dados=None):
    if not ASAAS_API_KEY:
        raise ErroAsaas("asaas_sem_credencial")

    url = f"{ASAAS_API_URL}/{endpoint.lstrip('/')}"

    headers = {
        "access_token": ASAAS_API_KEY,
        "Content-Type": "application/json",
        "User-Agent": "Preparaí",
    }

    try:
        resposta = requests.request(
            method=metodo, url=url, headers=headers, json=dados, timeout=20,
        )
    except requests.Timeout:
        raise ErroAsaas("asaas_timeout") from None
    except requests.RequestException:
        raise ErroAsaas("asaas_transporte") from None

    if not resposta.ok:
        raise ErroAsaas("asaas_http", resposta.status_code)

    if not resposta.content:
        return None

    try:
        dados = resposta.json()
    except ValueError:
        raise ErroAsaas("asaas_resposta_invalida", resposta.status_code) from None
    if not isinstance(dados, dict):
        raise ErroAsaas("asaas_resposta_invalida", resposta.status_code)
    return dados


def obter_ou_criar_cliente_asaas(usuario_id):
    conn = get_db_connection()

    try:
        usuario = conn.execute("""
            SELECT
                id,
                nome,
                email,
                cpf,
                asaas_customer_id
            FROM usuarios
            WHERE id = ?
        """, (
            usuario_id,
        )).fetchone()

        if not usuario:
            raise ValueError(
                "Usuário não encontrado."
            )

        cpf = limpar_cpf(
            usuario["cpf"]
        )

        if not cpf_valido(cpf):
            raise ValueError(
                "CPF não informado ou inválido."
            )

        dados_cliente = {
            "name": usuario["nome"],
            "email": usuario["email"],
            "cpfCnpj": cpf,
            "externalReference": str(usuario["id"]),
        }

        # ==================================================
        # CLIENTE JÁ EXISTE NO ASAAS
        # ==================================================

        if usuario["asaas_customer_id"]:
            asaas_customer_id = usuario[
                "asaas_customer_id"
            ]

            requisicao_asaas(
                "PUT",
                f"customers/{asaas_customer_id}",
                dados_cliente,
            )

            return asaas_customer_id

        # ==================================================
        # CRIA CLIENTE NO ASAAS
        # ==================================================

        cliente = requisicao_asaas(
            "POST",
            "customers",
            dados_cliente,
        )

        asaas_customer_id = cliente.get("id")

        if not asaas_customer_id:
            raise RuntimeError(
                "O Asaas não retornou o ID do cliente."
            )

        conn.execute("""
            UPDATE usuarios
            SET asaas_customer_id = ?
            WHERE id = ?
        """, (
            asaas_customer_id,
            usuario_id,
        ))

        conn.commit()

        return asaas_customer_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def criar_cobranca_asaas(usuario_id, codigo_plano):
    plano = PLANOS.get(codigo_plano)

    if not plano:
        raise ValueError("Plano inválido.")

    conn = get_db_connection()

    try:
        pagamento_pendente = conn.execute("""
            SELECT asaas_payment_id
            FROM pagamentos
            WHERE usuario_id = ?
              AND plano = ?
              AND status = 'PENDING'
            ORDER BY id DESC
            LIMIT 1
        """, (usuario_id, codigo_plano)).fetchone()

    finally:
        conn.close()

    # Reaproveita cobrança pendente, se ainda estiver válida no Asaas.
    if pagamento_pendente and pagamento_pendente["asaas_payment_id"]:
        cobranca_existente = requisicao_asaas(
            "GET",
            f"payments/{pagamento_pendente['asaas_payment_id']}"
        )

        if cobranca_existente.get("status") == "PENDING":
            if cobranca_existente.get("invoiceUrl"):
                return {
                    "id": cobranca_existente["id"],
                    "invoice_url": cobranca_existente["invoiceUrl"],
                    "status": cobranca_existente.get("status"),
                    "plano": codigo_plano,
                    "valor": plano["valor"],
                }

    cliente_id = obter_ou_criar_cliente_asaas(usuario_id)

    referencia = (
        f"preparai-{usuario_id}-"
        f"{codigo_plano}-{uuid4().hex}"
    )

    cobranca = requisicao_asaas(
        "POST",
        "payments",
        {
            "customer": cliente_id,
            "billingType": "UNDEFINED",
            "value": plano["valor"],
            "dueDate": (
                date.today() + timedelta(days=1)
            ).isoformat(),
            "description": f"Preparaí - Plano {plano['nome']}",
            "externalReference": referencia,
        },
    )

    if not cobranca.get("id"):
        raise RuntimeError("O Asaas não retornou o ID da cobrança.")

    if not cobranca.get("invoiceUrl"):
        raise RuntimeError("O Asaas não retornou a URL de pagamento.")

    conn = get_db_connection()

    try:
        conn.execute("""
            INSERT INTO pagamentos (
                usuario_id,
                plano,
                valor,
                asaas_payment_id,
                external_reference,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            usuario_id,
            codigo_plano,
            plano["valor"],
            cobranca["id"],
            referencia,
            cobranca.get("status") or "PENDING",
        ))

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

    return {
        "id": cobranca["id"],
        "invoice_url": cobranca["invoiceUrl"],
        "status": cobranca.get("status"),
        "external_reference": referencia,
        "plano": codigo_plano,
        "valor": plano["valor"],
    }

# ==========================================================
# FLASK
# ==========================================================

app = FlaskPreparaI(__name__)


@app.before_request
def bloquear_uploads_antigos():
    segmentos = segmentos_url(request.path)
    if segmentos is None or (segmentos[:1] == ["static"] and "uploads" in segmentos[1:]):
        abort(404)


@app.before_request
def exigir_https_autenticacao():
    if EM_PRODUCAO and not request.is_secure and (
        request.endpoint in ROTAS_AUTH or request.endpoint in LIMITES
        or session.get("segredo_sessao")
    ):
        return {"erro": "Esta operação exige HTTPS."}, 400

# =========================================================
# LOGS
# =========================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)

limiter = LimitadorAutenticacao(EM_PRODUCAO)
app.secret_key = os.getenv("SECRET_KEY")

if not app.secret_key:
    raise RuntimeError(
        "SECRET_KEY não configurada no arquivo .env."
    )
csrf = CSRFProtect(app)
# =========================================================
# SEGURANÇA DA SESSÃO
# =========================================================

# =========================================================
# SEGURANÇA DA SESSÃO
# =========================================================

app.config.update(
    DEBUG=False,
    PROPAGATE_EXCEPTIONS=False,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",

    # Enquanto estivermos rodando localmente em HTTP,
    # precisa permanecer False.
    # Em produção com HTTPS será alterado para True.
    SESSION_COOKIE_SECURE=EM_PRODUCAO,

    # Tempo máximo da sessão autenticada.
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)
configurar_origem(app, EM_PRODUCAO)
configurar_proxies(app)

# =========================================================
# HEADERS DE SEGURANÇA
# =========================================================
VERSAO_TERMOS = "1.0"
VERSAO_PRIVACIDADE = "1.2"

PAGINAS_PUBLICAS = (
    "/",
    "/sobre",
    "/funcionalidades",
    "/blog",
    "/politica-de-privacidade",
    "/termos-de-uso",
    "/politica-de-cancelamento-e-reembolso",

    *(
        f"/funcionalidades/{slug}"
        for slug in FUNCIONALIDADES
    ),

    *(
        f"/blog/{slug}"
        for slug in ARTIGOS
    ),
)

@app.after_request
def adicionar_headers_seguranca(response):

        # SEO - Indexacao apenas de conteudo publico
    if (
    request.path not in PAGINAS_PUBLICAS
    and request.path not in ("/robots.txt", "/sitemap.xml")
    and not request.path.startswith("/static/brand/")
):
        response.headers["X-Robots-Tag"] = "noindex, nofollow"

    # Impede que o navegador tente interpretar um arquivo
    # como um tipo de conteúdo diferente do informado.
    response.headers["X-Content-Type-Options"] = "nosniff"

    # Impede que o Preparaí seja carregado dentro de iframe
    # de outro site, reduzindo risco de clickjacking.
    response.headers["X-Frame-Options"] = "DENY"

    # Controla o envio de informações de origem para outros sites.
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

    # Desativa APIs do navegador que o Preparaí não utiliza.
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=()"
    )

    if "correlacao_privacidade" in g:
        response.headers["X-Request-ID"] = g.correlacao_privacidade
    return cabecalhos_http(
        response, EM_PRODUCAO, (*PAGINAS_PUBLICAS, "/robots.txt", "/sitemap.xml"),
    )
# ==========================================================
# RESEND
# ==========================================================

RESEND_API_KEY = os.getenv("RESEND_API_KEY")

if not RESEND_API_KEY:
    raise RuntimeError(
        "RESEND_API_KEY não configurada no arquivo .env."
    )

resend.api_key = RESEND_API_KEY

# Limite global para corpos de requisições.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

CATEGORIAS_PADRAO_FORNECEDOR = [
    "Espaço",
    "Buffet",
    "Decoração",
    "Fotografia e Vídeo",
    "Cerimonial",
    "Música / DJ",
    "Vestido / Traje",
    "Beleza",
    "Convites / Papelaria",
    "Bolo / Doces",
    "Lembrancinhas",
    "Transporte",
    "Lua de Mel",
    "Outros",
]

# ==========================================================
# HELPERS
# ==========================================================
def obter_acesso_usuario(usuario_id):
    conn = get_db_connection()

    try:
        acesso_interno = conn.execute("""
            SELECT
                id,
                plano,
                status,
                inicio_em,
                fim_em
            FROM assinaturas
            WHERE usuario_id = ?
              AND plano = 'interno'
              AND status = 'ativo'
            ORDER BY id DESC
            LIMIT 1
        """, (
            usuario_id,
        )).fetchone()

        if acesso_interno:
            return {
                "tem_acesso": True,
                "motivo": "interno",
                "assinatura": acesso_interno
            }

        assinatura = conn.execute("""
            SELECT
                id,
                plano,
                status,
                inicio_em,
                fim_em
            FROM assinaturas
            WHERE usuario_id = ?
              AND status IN ('trial', 'ativo')
              AND inicio_em <= CURRENT_TIMESTAMP
              AND fim_em > CURRENT_TIMESTAMP
            ORDER BY fim_em DESC
            LIMIT 1
        """, (
            usuario_id,
        )).fetchone()

        if assinatura:
            return {
                "tem_acesso": True,
                "motivo": "ativo",
                "assinatura": assinatura
            }

        ultima_assinatura = conn.execute("""
            SELECT
                id,
                plano,
                status,
                inicio_em,
                fim_em
            FROM assinaturas
            WHERE usuario_id = ?
            ORDER BY fim_em DESC
            LIMIT 1
        """, (
            usuario_id,
        )).fetchone()

        if not ultima_assinatura:
            return {
                "tem_acesso": False,
                "motivo": "sem_assinatura",
                "assinatura": None
            }

        if ultima_assinatura["fim_em"] <= datetime.now():
            return {
                "tem_acesso": False,
                "motivo": "expirado",
                "assinatura": ultima_assinatura
            }

        return {
            "tem_acesso": False,
            "motivo": "inativo",
            "assinatura": ultima_assinatura
        }

    finally:
        conn.close()

def acesso_necessario(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not usuario_logado():
            return redirect(url_for("login"))
        acesso = obter_acesso_usuario(
            session["usuario_id"]
        )

        if not acesso["tem_acesso"]:
            return redirect(
                url_for("planos")
            )

        return f(*args, **kwargs)

    return decorated_function

def moeda_brl(valor):

    try:
        valor = float(
            valor or 0
        )

    except (
        ValueError,
        TypeError
    ):
        valor = 0

    valor_formatado = (
        f"{valor:,.2f}"
    )

    return (
        valor_formatado
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )

app.jinja_env.filters[
    "moeda_brl"
] = moeda_brl

def converter_valor_brl(valor):

    if valor is None:
        return 0.0

    valor = (
        str(valor)
        .strip()
        .replace("R$", "")
        .replace(" ", "")
    )

    if not valor:
        return 0.0

    if (
        "." in valor
        and
        "," in valor
    ):
        valor = (
            valor
            .replace(".", "")
            .replace(",", ".")
        )

    elif "," in valor:
        valor = (
            valor
            .replace(",", ".")
        )

    numero = float(valor)
    if not math.isfinite(numero):
        raise ValueError("Informe um valor finito.")
    return round(numero, 2)

def usuario_logado():
    return g.get("usuario_auth") is not None


def iniciar_sessao(usuario, segredo, *, onboarding=False):
    session.clear()
    session.permanent = True
    session["segredo_sessao"] = segredo
    session["usuario_id"] = usuario["id"]
    session["usuario_nome"] = usuario["nome"]
    if onboarding:
        session["onboarding_apos_verificacao"] = True


@app.before_request
def carregar_sessao_auth():
    if request.endpoint in (None, "static"):
        return
    segredo = hash_segredo(session.get("segredo_sessao"))
    if segredo is None:
        if "usuario_id" in session or "segredo_sessao" in session:
            session.clear()
        return

    conn = get_db_connection()
    try:
        usuario = conn.execute("""
            SELECT u.id, u.nome, u.email_verificado_em
            FROM public.sessoes_auth s JOIN public.usuarios u ON u.id = s.usuario_id
            WHERE s.segredo_hash = ? AND s.revogada_em IS NULL
              AND s.expira_em > statement_timestamp()
        """, (segredo,)).fetchone()
    finally:
        conn.close()
    if not usuario:
        session.clear()
        return
    g.usuario_auth = usuario
    if session.get("usuario_id") != usuario["id"] or session.get("usuario_nome") != usuario["nome"]:
        session["usuario_id"] = usuario["id"]
        session["usuario_nome"] = usuario["nome"]

def formulario_aceite_valido():
    return (
        request.form.getlist("aceite_termos") == ["sim"]
        and request.form.getlist("versao_termos") == [VERSAO_TERMOS]
        and request.form.getlist("versao_privacidade") == [VERSAO_PRIVACIDADE]
    )


def registrar_aceite(conn, usuario_id):
    conn.execute("""
        INSERT INTO public.aceites_termos (usuario_id, versao_termos, versao_privacidade)
        VALUES (?, ?, ?)
        ON CONFLICT (usuario_id, versao_termos) DO NOTHING
    """, (usuario_id, VERSAO_TERMOS, VERSAO_PRIVACIDADE))


ENDPOINTS_LIVRES_DO_ACEITE = {
    "aceitar_termos", "logout", "esqueci_senha", "redefinir_senha",
    "robots_txt", "sitemap_xml", "static", "webhook_asaas", "solicitar_exclusao_conta",
    "verificar_email", "confirmar_email", "confirmar_alteracao_email",
}

ENDPOINTS_DE_CONTA_NAO_VERIFICADA = {"minha_conta", "atualizar_conta", "alterar_senha"}


def conta_para_limite():
    if request.endpoint in {"cadastro", "login", "esqueci_senha"}:
        email = request.form.get("email", "").strip().lower()
        return f"email:{email}" if email else None
    if request.endpoint == "redefinir_senha":
        segredo = hash_segredo(request.form.get("token"))
        if not segredo:
            return None
        conn = get_db_connection()
        try:
            token = conn.execute("""
                SELECT usuario_id FROM public.tokens_auth
                WHERE segredo_hash = ? AND finalidade = 'redefinir_senha'
            """, (segredo,)).fetchone()
        finally:
            conn.close()
        return f"id:{token['usuario_id']}" if token else None
    usuario = g.get("usuario_auth")
    return f"id:{usuario['id']}" if usuario else None


@app.before_request
def limitar_autenticacao():
    return limiter.verificar(conta_para_limite)


@app.before_request
def exigir_aceite_dos_termos():
    if (
        not usuario_logado()
        or request.endpoint is None
        or request.path in PAGINAS_PUBLICAS
        or request.endpoint in ENDPOINTS_LIVRES_DO_ACEITE
    ):
        return

    if g.usuario_auth["email_verificado_em"] is None:
        if request.endpoint in ENDPOINTS_DE_CONTA_NAO_VERIFICADA:
            return
        return redirect(url_for("verificar_email"), code=303)

    conn = get_db_connection()
    try:
        aceite = conn.execute("""
            SELECT 1 FROM public.aceites_termos
            WHERE usuario_id = ? AND versao_termos = ?
        """, (session["usuario_id"], VERSAO_TERMOS)).fetchone()
    finally:
        conn.close()

    if aceite is None:
        return redirect(url_for("aceitar_termos"), code=303)


@app.route("/aceitar-termos", methods=["GET", "POST"])
def aceitar_termos():
    if not usuario_logado():
        return redirect(url_for("login"))

    conn = get_db_connection()
    try:
        usuario = conn.execute("""
            SELECT EXISTS (
                SELECT 1 FROM public.aceites_termos
                WHERE usuario_id = usuarios.id AND versao_termos = ?
            ) AS aceitou
            FROM public.usuarios
            WHERE id = ?
        """, (VERSAO_TERMOS, session["usuario_id"])).fetchone()

        if usuario is None:
            session.clear()
            return redirect(url_for("login"))
        if usuario["aceitou"]:
            return redirect(url_for("dashboard"), code=303)
        if request.method == "POST":
            if not formulario_aceite_valido():
                flash("Confira as versões atuais e marque o campo de aceite.", "erro")
                return redirect(url_for("aceitar_termos"), code=303)

            registrar_aceite(conn, session["usuario_id"])
            conn.commit()
            return redirect(url_for("dashboard"), code=303)
    finally:
        conn.close()

    return render_template("aceitar_termos.html")


# ==========================================================
# INÍCIO
# ==========================================================

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/sobre")
def sobre():
    return render_template("sobre.html")

@app.route("/politica-de-privacidade")
def privacidade():
    return render_template("privacidade.html")

@app.route("/termos-de-uso")
def termos():
    return render_template("termos.html")


@app.route("/politica-de-cancelamento-e-reembolso")
def cancelamento():
    return render_template("cancelamento.html")

@app.route("/funcionalidades")
def funcionalidades():
    return render_template("funcionalidades.html")


@app.route("/funcionalidades/<slug>")
def funcionalidade(slug):

    dados = FUNCIONALIDADES.get(slug)

    if dados is None:
        abort(404)

    outras_funcionalidades = [
        item
        for chave, item in FUNCIONALIDADES.items()
        if chave != slug
    ]

    return render_template(
        "funcionalidade.html",
        funcionalidade=dados,
        outras_funcionalidades=outras_funcionalidades
    )

@app.route("/blog")
def blog():

    artigos = sorted(
        ARTIGOS.values(),
        key=lambda item: item["data_publicacao"],
        reverse=True
    )

    return render_template(
        "blog.html",
        artigos=artigos
    )


@app.route("/blog/<slug>")
def artigo(slug):

    dados = ARTIGOS.get(slug)

    if dados is None:
        abort(404)

    artigos_relacionados = [
        item
        for chave, item in ARTIGOS.items()
        if chave != slug
    ][:3]

    return render_template(
        "artigo.html",
        artigo=dados,
        artigos_relacionados=artigos_relacionados
    )

@app.route("/robots.txt")
def robots_txt():
    return app.send_static_file("robots.txt")

@app.route("/sitemap.xml")
def sitemap_xml():
    from flask import Response
    from xml.etree.ElementTree import Element, SubElement, tostring

    dominio = "https://usepreparai.com.br"

    urlset = Element(
        "urlset",
        xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
    )

    for pagina in PAGINAS_PUBLICAS:
        url = SubElement(urlset, "url")
        SubElement(url, "loc").text = dominio + pagina

    xml = tostring(
        urlset,
        encoding="utf-8",
        xml_declaration=True
    )

    return Response(xml, mimetype="application/xml")

def enviar_email_auth(destino, assunto, texto):
    try:
        resposta = resend.Emails.send({
            "from": "Preparaí <noreply@usepreparai.com.br>",
            "reply_to": "contato@usepreparai.com.br",
            "to": [destino],
            "subject": assunto,
            "text": texto,
        })
        if resposta.get("id"):
            return True
    except Exception:
        # Exceções do provedor podem conter o conteúdo da mensagem.
        pass
    registrar_evento(logger, "email_de_seguranca_falhou", nivel=logging.WARNING)
    return False


def enviar_link_auth(destino, assunto, endpoint, segredo, minutos):
    origem = app.config["AUTH_CANONICAL_ORIGIN"]
    link = f"{origem}{url_for(endpoint, _external=False)}#token={segredo}"
    return enviar_email_auth(
        destino, assunto,
        f"Abra o link para continuar. Ele expira em {minutos} minutos.\n\n{link}\n\n"
        "Se você não fez essa solicitação, ignore esta mensagem.",
    )


def renderizar_token(titulo, *, senha=False, erro=None, token=""):
    return render_template(
        "redefinir_senha.html", titulo=titulo, pedir_senha=senha, erro=erro, token=token,
    )


@app.route("/redefinir-senha", methods=["GET", "POST"])
def redefinir_senha():
    titulo = "Redefinir senha"
    if request.method == "GET":
        return renderizar_token(titulo, senha=True)

    token = request.form.get("token", "")
    nova = request.form.get("nova_senha", "")
    valida, erro = validar_senha(nova)
    if not valida or nova != request.form.get("confirmar_senha"):
        return renderizar_token(
            titulo, senha=True, token=token if hash_segredo(token) else "",
            erro=erro or "As senhas informadas não conferem.",
        ), 400

    nova_hash = generate_password_hash(nova)
    conn = get_db_connection()
    try:
        usuario, _ = consumir_token(conn, token, "redefinir_senha")
        if not usuario:
            return renderizar_token(titulo, senha=True, erro="Este link é inválido ou expirou."), 400
        conn.execute("""
            UPDATE public.usuarios SET senha = ?, senha_versao = senha_versao + 1
            WHERE id = ?
        """, (nova_hash, usuario["id"]))
        revogar_credenciais(conn, usuario["id"])
        conn.commit()
    finally:
        conn.close()

    session.clear()
    flash("Senha redefinida. Entre novamente.", "sucesso")
    return redirect(url_for("login"), code=303)


def validar_senha(senha):
    if not senha:
        return False, "Informe uma senha."
    if len(senha) < 8:
        return False, "A senha precisa ter pelo menos 8 caracteres."
    if len(senha) > 128:
        return False, "A senha pode ter até 128 caracteres."
    return True, None


HASH_SENHA_FICTICIA = generate_password_hash(secrets.token_urlsafe(32))


@app.route("/esqueci-senha", methods=["GET", "POST"])
def esqueci_senha():
    if request.method == "GET":
        return render_template("esqueci_senha.html")

    email = normalizar_email(request.form.get("email", ""))
    if email:
        conn = get_db_connection()
        try:
            usuario = conn.execute("""
                SELECT id, email, senha_versao FROM public.usuarios
                WHERE lower(email) = ? FOR UPDATE
            """, (email,)).fetchone()
            if usuario:
                segredo = gerar_token(conn, usuario, "redefinir_senha", 30)
                conn.commit()
        finally:
            conn.close()
        if usuario:
            enviar_link_auth(usuario["email"], "Preparaí — Redefinição de senha",
                             "redefinir_senha", segredo, 30)

    flash("Se o endereço estiver cadastrado, você receberá um link para redefinir a senha.", "sucesso")
    return redirect(url_for("esqueci_senha"), code=303)


def enviar_confirmacao_email(destino, segredo):
    return enviar_link_auth(destino, "Preparaí — Confirme seu e-mail", "confirmar_email", segredo, 60)


@app.route("/verificar-email", methods=["GET", "POST"])
def verificar_email():
    if not usuario_logado():
        return redirect(url_for("login"))
    if g.usuario_auth["email_verificado_em"] is not None:
        return redirect(url_for("dashboard"))
    if request.method == "GET":
        return render_template("verificar_email.html")

    conn = get_db_connection()
    try:
        usuario = usuario_bloqueado(conn, g.usuario_auth["id"])
        if not usuario or not sessao_ativa(conn, usuario["id"], session.get("segredo_sessao")):
            return redirect(url_for("login"), code=303)
        if usuario["email_verificado_em"] is not None:
            return redirect(url_for("dashboard"), code=303)
        segredo = gerar_token(conn, usuario, "verificar_email", 60, usuario["email"])
        conn.commit()
    finally:
        conn.close()
    if enviar_confirmacao_email(usuario["email"], segredo):
        flash("Confira sua caixa de entrada.", "sucesso")
    else:
        flash("Não foi possível enviar o link agora. Tente novamente.", "erro")
    return redirect(url_for("verificar_email"), code=303)


@app.route("/confirmar-email", methods=["GET", "POST"])
def confirmar_email():
    titulo = "Confirmar e-mail"
    if request.method == "GET":
        return renderizar_token(titulo)
    if not usuario_logado():
        return renderizar_token(titulo, erro="Entre na conta e abra novamente o link recebido."), 401

    conn = get_db_connection()
    try:
        usuario, token = consumir_token(
            conn, request.form.get("token", ""), "verificar_email",
            g.usuario_auth["id"], session.get("segredo_sessao"),
        )
        if not usuario or usuario["email"] != token["email_destino"]:
            return renderizar_token(titulo, erro="Este link é inválido ou expirou."), 400
        conn.execute("""
            UPDATE public.usuarios
            SET email_verificado_em = COALESCE(email_verificado_em, statement_timestamp())
            WHERE id = ?
        """, (usuario["id"],))
        conn.execute("""
            UPDATE public.tokens_auth SET invalidado_em = statement_timestamp()
            WHERE usuario_id = ? AND finalidade = 'verificar_email'
              AND usado_em IS NULL AND invalidado_em IS NULL
        """, (usuario["id"],))
        conn.commit()
    finally:
        conn.close()

    destino = "onboarding" if session.pop("onboarding_apos_verificacao", False) else "dashboard"
    return redirect(url_for(destino), code=303)


# ==========================================================
# CADASTRO
# ==========================================================

def resposta_cadastro():
    flash("Se o cadastro puder ser concluído, você receberá um e-mail de confirmação. "
          "Entre na sua conta antes de abrir o link.", "sucesso")
    return redirect(url_for("login"))

@app.route(
    "/cadastro",
    methods=["GET", "POST"]
)
def cadastro():
    if request.method == "GET":
        if usuario_logado():
            return redirect(
                url_for("dashboard")
            )

        return render_template(
            "cadastro.html"
        )

    if not formulario_aceite_valido():
        flash("Confira as versões atuais e marque o campo de aceite.", "erro")
        return redirect(url_for("cadastro"))

    nome = request.form.get(
        "nome",
        ""
    ).strip()

    email = normalizar_email(request.form.get("email", ""))

    senha = request.form.get(
        "senha",
        ""
    )

    if (
        not nome
        or not email
        or not senha
    ):
        flash(
            "Preencha todos os campos obrigatórios.",
            "erro"
        )

        return redirect(
            url_for("cadastro")
        )

    senha_valida, erro_senha = validar_senha(senha)

    if not senha_valida:
        flash(
            erro_senha,
            "erro"
        )

        return redirect(
            url_for("cadastro")
        )

    conn = get_db_connection()

    try:
        # ==================================================
        # CRIA O USUÁRIO E RETORNA O ID
        # ==================================================

        senha_hash = generate_password_hash(
            senha
        )

        resultado = conn.execute("""
            INSERT INTO usuarios (
                nome,
                email,
                senha
            )
            VALUES (?, ?, ?)
            ON CONFLICT DO NOTHING
            RETURNING id, nome, senha_versao
        """, (
            nome,
            email,
            senha_hash
        ))

        usuario = resultado.fetchone()
        if usuario is None:
            return resposta_cadastro()
        usuario_id = usuario["id"]
        registrar_aceite(conn, usuario_id)

        # ==================================================
        # CRIA O PERFIL INICIAL DO CASAMENTO
        # ==================================================

        conn.execute("""
            INSERT INTO casamentos (
                usuario_id,
                nome_pessoa_1
            )
            VALUES (?, ?)
        """, (
            usuario_id,
            nome
        ))

        # ==================================================
        # CRIA AS CATEGORIAS PADRÃO
        # ==================================================

        for categoria in CATEGORIAS_PADRAO_FORNECEDOR:
            conn.execute("""
                INSERT INTO categorias_fornecedor (
                    usuario_id,
                    nome
                )
                VALUES (?, ?)
                ON CONFLICT (usuario_id, nome)
                DO NOTHING
            """, (
                usuario_id,
                categoria
            ))

            # ==================================================
        # CRIA O PERÍODO DE TESTE GRATUITO
        # ==================================================

        conn.execute("""
            INSERT INTO assinaturas (
                usuario_id,
                plano,
                status,
                inicio_em,
                fim_em
            )
            VALUES (
                ?,
                'trial',
                'trial',
                CURRENT_TIMESTAMP,
                CURRENT_TIMESTAMP + INTERVAL '7 days'
            )
        """, (
            usuario_id,
        ))

        segredo_email = gerar_token(conn, usuario, "verificar_email", 60, email)
        conn.commit()

    except Exception as erro:
        conn.rollback()

        registrar_evento(logger, "cadastro_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível criar a conta.",
            "erro"
        )

        return redirect(
            url_for("cadastro")
        )

    finally:
        conn.close()

    enviar_confirmacao_email(email, segredo_email)
    return resposta_cadastro()

# ==========================================================
# LOGIN
# ==========================================================

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if usuario_logado():
            return redirect(url_for("dashboard"))
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    senha = request.form.get("senha", "")
    conn = get_db_connection()
    try:
        usuario = conn.execute("""
            SELECT u.id, u.nome, u.senha,
                   u.email_verificado_em IS NULL AND EXISTS (
                       SELECT 1 FROM public.casamentos c
                       WHERE c.usuario_id = u.id AND NULLIF(c.nome_pessoa_2, '') IS NULL
                   ) AND EXISTS (
                       SELECT 1 FROM public.assinaturas a
                       WHERE a.usuario_id = u.id AND a.plano = 'trial'
                   ) AS onboarding
            FROM public.usuarios u WHERE lower(u.email) = ? FOR UPDATE OF u
        """, (email,)).fetchone()
        senha_valida = senha_confere(usuario["senha"] if usuario else HASH_SENHA_FICTICIA, senha)
        if not usuario or not senha_valida:
            flash("E-mail ou senha inválidos.", "erro")
            return redirect(url_for("login"))
        segredo = criar_sessao(conn, usuario["id"])
        conn.commit()
    finally:
        conn.close()

    iniciar_sessao(usuario, segredo, onboarding=usuario["onboarding"])
    return redirect(url_for("dashboard"))

@app.route("/planos")
def planos():
    if not usuario_logado():
        return redirect(url_for("login"))

    acesso = obter_acesso_usuario(
        session["usuario_id"]
    )
    checkout_habilitado = (
        os.getenv("CHECKOUT_HABILITADO", "false").strip().lower() == "true"
    )

    return render_template(
        "planos.html",
        acesso=acesso,
        checkout_habilitado=checkout_habilitado
    )

def limpar_cpf(cpf):
    if not cpf:
        return ""

    return "".join(
        caractere
        for caractere in cpf
        if caractere.isdigit()
    )


def cpf_valido(cpf):
    cpf = limpar_cpf(cpf)

    if len(cpf) != 11:
        return False

    if cpf == cpf[0] * 11:
        return False

    # Primeiro dígito verificador
    soma = sum(
        int(cpf[i]) * (10 - i)
        for i in range(9)
    )

    resto = (soma * 10) % 11
    primeiro_digito = 0 if resto == 10 else resto

    if primeiro_digito != int(cpf[9]):
        return False

    # Segundo dígito verificador
    soma = sum(
        int(cpf[i]) * (11 - i)
        for i in range(10)
    )

    resto = (soma * 10) % 11
    segundo_digito = 0 if resto == 10 else resto

    return segundo_digito == int(cpf[10])

@app.route(
    "/iniciar-checkout/<codigo_plano>",
    methods=["POST"],
)
def iniciar_checkout(codigo_plano):
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    if os.getenv("CHECKOUT_HABILITADO", "false").strip().lower() != "true":
        flash(
            "As contratações estarão disponíveis em breve.",
            "erro"
        )
        return redirect(url_for("planos"))

    plano = PLANOS.get(codigo_plano)

    if not plano:
        flash(
            "Plano inválido.",
            "erro"
        )

        return redirect(
            url_for("planos")
        )

    cpf = limpar_cpf(
        request.form.get("cpf", "")
    )

    if not cpf_valido(cpf):
        flash(
            "Informe um CPF válido para continuar.",
            "erro"
        )

        return redirect(
            url_for("planos")
        )

    conn = get_db_connection()

    try:
        conn.execute("""
            UPDATE usuarios
            SET cpf = ?
            WHERE id = ?
        """, (
            cpf,
            session["usuario_id"],
        ))

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

    try:
        cobranca = criar_cobranca_asaas(
            session["usuario_id"],
            codigo_plano,
        )

    except Exception as erro:
        registrar_evento(logger, "iniciar_checkout_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível iniciar o pagamento. Tente novamente.",
            "erro"
        )

        return redirect(
            url_for("planos")
        )

    return redirect(
        cobranca["invoice_url"]
    )


@app.route("/webhooks/asaas", methods=["POST"])
@csrf.exempt
def webhook_asaas():
    if os.getenv("ASAAS_WEBHOOK_HABILITADO", "false").strip().lower() != "true":
        return {"erro": "Webhook temporariamente desabilitado."}, 503

    # Valida o token enviado pelo Asaas
    token_recebido = request.headers.get("asaas-access-token", "")

    if not ASAAS_WEBHOOK_TOKEN:
        registrar_evento(logger, "webhook_sem_credencial")
        return {"erro": "Webhook não configurado."}, 503

    if not hmac.compare_digest(
        token_recebido,
        ASAAS_WEBHOOK_TOKEN
    ):
        registrar_evento(logger, "webhook_nao_autorizado", nivel=logging.WARNING)
        return {"erro": "Não autorizado."}, 401

    dados = request.get_json(silent=True)

    if not isinstance(dados, dict) or not isinstance(dados.get("payment"), dict):
        return {"erro": "Payload inválido."}, 400

    evento_id = dados.get("id")
    evento = dados.get("event")
    pagamento = dados.get("payment") or {}
    asaas_payment_id = pagamento.get("id")

    if not all(isinstance(valor, str) and valor for valor in (evento_id, evento, asaas_payment_id)):
        return {"erro": "Evento inválido."}, 400

    conn = get_db_connection()

    try:
        # Localiza o pagamento registrado pelo Preparaí
        pagamento_db = conn.execute("""
            SELECT id, usuario_id, plano
            FROM pagamentos
            WHERE asaas_payment_id = ?
            LIMIT 1
        """, (asaas_payment_id,)).fetchone()

        if not pagamento_db:
            conn.rollback()
            registrar_evento(logger, "webhook_pagamento_nao_encontrado", nivel=logging.WARNING)
            return {"erro": "Pagamento não encontrado."}, 404

        # Registra o evento e impede processamento duplicado
        resultado = conn.execute("""
            INSERT INTO asaas_webhook_eventos (
                evento_id,
                asaas_payment_id,
                tipo_evento
            )
            VALUES (?, ?, ?)
            ON CONFLICT (evento_id) DO NOTHING
        """, (
            evento_id,
            asaas_payment_id,
            evento
        ))

        if resultado.rowcount == 0:
            conn.rollback()
            return {
                "recebido": True,
                "duplicado": True
            }, 200

        # Atualiza o status do pagamento
        status_pagamento = pagamento.get("status")

        if not status_pagamento:
            status_pagamento = {
                "PAYMENT_CONFIRMED": "CONFIRMED",
                "PAYMENT_RECEIVED": "RECEIVED",
                "PAYMENT_OVERDUE": "OVERDUE",
                "PAYMENT_REFUNDED": "REFUNDED",
                "PAYMENT_DELETED": "DELETED",
            }.get(evento, evento)

        # Cartão libera na confirmação. Pix e boleto liberam no recebimento.
        confirma_pagamento = evento == "PAYMENT_RECEIVED" or (
            evento == "PAYMENT_CONFIRMED"
            and pagamento.get("billingType") == "CREDIT_CARD"
        )

        conn.execute("""
            UPDATE pagamentos
            SET status = ?,
                confirmado_em = CASE
                    WHEN ? THEN COALESCE(confirmado_em, CURRENT_TIMESTAMP)
                    ELSE confirmado_em
                END
            WHERE id = ?
        """, (
            status_pagamento,
            confirma_pagamento,
            pagamento_db["id"]
        ))

        # Estorno: cancela somente a assinatura
        # vinculada ao pagamento correspondente.
        if evento == "PAYMENT_REFUNDED":
            conn.execute("""
                UPDATE assinaturas
                SET status = 'cancelado'
                WHERE pagamento_id = ?
                  AND status = 'ativo'
            """, (
                pagamento_db["id"],
            ))

        if confirma_pagamento:
            plano = PLANOS.get(pagamento_db["plano"])

            if not plano:
                raise ValueError(
                    "Plano não encontrado para o pagamento."
                )

            agora = datetime.now()

            # Busca o vencimento mais distante das assinaturas ativas
            ultima_validade = conn.execute("""
                SELECT MAX(fim_em) AS fim_em
                FROM assinaturas
                WHERE usuario_id = ?
                  AND status = 'ativo'
                  AND fim_em > ?
            """, (
                pagamento_db["usuario_id"],
                agora
            )).fetchone()

            inicio_em = agora

            if ultima_validade and ultima_validade["fim_em"]:
                inicio_em = max(agora, ultima_validade["fim_em"])

            meses = plano["meses"]

            # Calcula a validade usando meses de calendário
            mes_calculado = inicio_em.month - 1 + meses
            ano_final = inicio_em.year + mes_calculado // 12
            mes_final = mes_calculado % 12 + 1

            dia_final = min(
                inicio_em.day,
                calendar.monthrange(ano_final, mes_final)[1]
            )

            fim_em = inicio_em.replace(
                year=ano_final,
                month=mes_final,
                day=dia_final
            )

            # O pagamento_id único impede assinaturas duplicadas
            conn.execute("""
                INSERT INTO assinaturas (
                    usuario_id,
                    plano,
                    status,
                    inicio_em,
                    fim_em,
                    pagamento_id
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT DO NOTHING
            """, (
                pagamento_db["usuario_id"],
                pagamento_db["plano"],
                "ativo",
                inicio_em,
                fim_em,
                pagamento_db["id"]
            ))

        conn.commit()

        registrar_evento(logger, "webhook_processado", nivel=logging.INFO)

        return {
            "recebido": True,
        }, 200

    except Exception:
        conn.rollback()
        registrar_evento(logger, "webhook_asaas_falhou", erro=sys.exc_info()[1])
        return {"erro": "Erro ao processar webhook."}, 500

    finally:
        conn.close()

# ==========================================================
# LOGOUT
# ==========================================================

@app.route("/logout", methods=["POST"])
def logout():
    segredo = hash_segredo(session.get("segredo_sessao"))
    if usuario_logado() and segredo:
        conn = get_db_connection()
        try:
            conn.execute("""
                UPDATE public.sessoes_auth SET revogada_em = statement_timestamp()
                WHERE segredo_hash = ? AND usuario_id = ? AND revogada_em IS NULL
            """, (segredo, g.usuario_auth["id"]))
            conn.commit()
        finally:
            conn.close()
    session.clear()
    flash("Você saiu da sua conta com segurança.", "sucesso")
    return redirect(url_for("login"))

# ==========================================================
# DASHBOARD
# ==========================================================

@app.route("/dashboard")
@acesso_necessario
def dashboard():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    usuario_id = (
        session["usuario_id"]
    )

    conn = get_db_connection()

    usuario = conn.execute("""
        SELECT nome
        FROM usuarios
        WHERE id = ?
    """, (
        usuario_id,
    )).fetchone()

    casamento = conn.execute("""
        SELECT *
        FROM casamentos
        WHERE usuario_id = ?
    """, (
        usuario_id,
    )).fetchone()

    fornecedores = conn.execute("""
        SELECT *
        FROM fornecedores
        WHERE usuario_id = ?
        ORDER BY nome
    """, (
        usuario_id,
    )).fetchall()

    tarefas = conn.execute("""
        SELECT *
        FROM tarefas
        WHERE usuario_id = ?
        ORDER BY
            concluido ASC,
            id DESC
    """, (
        usuario_id,
    )).fetchall()

    convidados = conn.execute("""
        SELECT *
        FROM convidados
        WHERE usuario_id = ?
        ORDER BY nome
    """, (
        usuario_id,
    )).fetchall()

    conn.close()

    # --------------------------------------------------
    # CASAMENTO
    # --------------------------------------------------

    data_casamento = (
        casamento["data_casamento"]
        if casamento
        else None
    )

    # --------------------------------------------------
    # DIAS RESTANTES
    # --------------------------------------------------

    dias_restantes = None

    if data_casamento:

        try:

            data_casamento_obj = datetime.strptime(
                data_casamento,
                "%Y-%m-%d"
            ).date()

            dias_restantes = (
                data_casamento_obj
                -
                date.today()
            ).days

        except ValueError:

            dias_restantes = None

    nome_pessoa_1 = (
        casamento["nome_pessoa_1"]
        if casamento
        else usuario["nome"]
    )

    nome_pessoa_2 = (
        casamento["nome_pessoa_2"]
        if casamento
        else ""
    )

    local_casamento = (
        casamento["local_casamento"]
        if casamento
        else ""
    )

    cidade = (
        casamento["cidade"]
        if casamento
        else ""
    )

    estado = (
        casamento["estado"]
        if casamento
        else ""
    )

    orcamento_planejado = (
        float(
            casamento[
                "orcamento_planejado"
            ]
            or 0
        )
        if casamento
        else 0
    )

    convidados_estimados = (
        int(
            casamento[
                "convidados_estimados"
            ]
            or 0
        )
        if casamento
        else 0
    )

    # --------------------------------------------------
    # FINANCEIRO
    # --------------------------------------------------

    orcamento_total = sum(
        float(
            fornecedor["valor"]
            or 0
        )
        for fornecedor
        in fornecedores
    )

    valor_pago = sum(
        float(
            fornecedor["valor_pago"]
            or 0
        )
        for fornecedor
        in fornecedores
    )

    valor_restante = max(
        orcamento_total
        -
        valor_pago,
        0
    )

    saldo_orcamento = (
        orcamento_planejado
        -
        orcamento_total
    )

    # --------------------------------------------------
    # CHECKLIST
    # --------------------------------------------------

    total_tarefas = len(
        tarefas
    )

    tarefas_concluidas = sum(
        1
        for tarefa
        in tarefas
        if tarefa["concluido"]
    )

    percentual_tarefas = (
        round(
            (
                tarefas_concluidas
                /
                total_tarefas
            )
            * 100
        )
        if total_tarefas
        else 0
    )

    # --------------------------------------------------
    # CONVIDADOS
    # --------------------------------------------------

    total_convidados = sum(
        1
        +
        int(
            convidado["acompanhantes"]
            or 0
        )
        for convidado
        in convidados
    )

    convidados_confirmados = sum(
        (
            1
            +
            int(
                convidado["acompanhantes"]
                or 0
            )
        )
        for convidado
        in convidados
        if (
            convidado[
                "status_confirmacao"
            ]
            ==
            "Confirmado"
        )
    )

    convidados_recusados = sum(
        (
            1
            +
            int(
                convidado["acompanhantes"]
                or 0
            )
        )
        for convidado
        in convidados
        if (
            convidado[
                "status_confirmacao"
            ]
            in (
                "Não irá",
                "Recusado"
            )
        )
    )

    convidados_pendentes = (
        total_convidados
        -
        convidados_confirmados
        -
        convidados_recusados
    )

    percentual_confirmados = (
        round(
            (
                convidados_confirmados
                /
                total_convidados
            )
            * 100
        )
        if total_convidados
        else 0
    )

    return render_template(
        "dashboard.html",

        usuario=usuario,

        usuario_nome=session.get(
            "usuario_nome",
            ""
        ),

        casamento=casamento,

        data_casamento=data_casamento,

        dias_restantes=dias_restantes,


        nome_pessoa_1=nome_pessoa_1,
        nome_pessoa_2=nome_pessoa_2,

        local_casamento=local_casamento,
        cidade=cidade,
        estado=estado,

        orcamento_planejado=orcamento_planejado,

        convidados_estimados=convidados_estimados,

        fornecedores=fornecedores,
        total_fornecedores=len(fornecedores),
        orcamento_total=orcamento_total,

        valor_pago=valor_pago,

        valor_restante=valor_restante,

        saldo_orcamento=saldo_orcamento,

        tarefas=tarefas,

        total_tarefas=total_tarefas,

        tarefas_concluidas=tarefas_concluidas,

        percentual_tarefas=percentual_tarefas,

        convidados=convidados,

        total_convidados=total_convidados,

        convidados_confirmados=convidados_confirmados,

        convidados_recusados=convidados_recusados,

        convidados_pendentes=convidados_pendentes,

        percentual_confirmados=percentual_confirmados
    )

# ==========================================================
# PERFIL DO CASAMENTO
# ==========================================================

@app.route("/perfil-casamento")
@acesso_necessario
def perfil_casamento():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    conn = get_db_connection()

    casamento = conn.execute("""
        SELECT *
        FROM casamentos
        WHERE usuario_id = ?
    """, (
        session["usuario_id"],
    )).fetchone()

    conn.close()

    if not casamento:

        flash(
            "Não foi possível localizar o perfil do casamento.",
            "erro"
        )

        return redirect(
            url_for("dashboard")
        )

    return render_template(
        "perfil_casamento.html",

        casamento=casamento,

        usuario_nome=session.get(
            "usuario_nome",
            ""
        )
    )

@app.route(
    "/salvar-perfil-casamento",
    methods=["POST"]
)
@acesso_necessario
def salvar_perfil_casamento():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    nome_pessoa_1 = request.form.get(
        "nome_pessoa_1",
        ""
    ).strip()

    nome_pessoa_2 = request.form.get(
        "nome_pessoa_2",
        ""
    ).strip()

    data_casamento = request.form.get(
        "data_casamento",
        ""
    ).strip()

    local_casamento = request.form.get(
        "local_casamento",
        ""
    ).strip()

    cidade = request.form.get(
        "cidade",
        ""
    ).strip()

    estado = request.form.get(
        "estado",
        ""
    ).strip().upper()

    orcamento = request.form.get(
        "orcamento_planejado",
        "0"
    )

    convidados = request.form.get(
        "convidados_estimados",
        "0"
    )

    try:

        orcamento = converter_valor_brl(
            orcamento
        )

        if orcamento < 0:
            raise ValueError

    except ValueError:

        flash(
            "Informe um orçamento válido.",
            "erro"
        )

        return redirect(
            url_for(
                "perfil_casamento"
            )
        )

    try:

        convidados = int(
            convidados
            or 0
        )

        if convidados < 0:
            convidados = 0

    except ValueError:

        convidados = 0

    if data_casamento:

        try:

            datetime.strptime(
                data_casamento,
                "%Y-%m-%d"
            )

        except ValueError:

            flash(
                "Informe uma data válida.",
                "erro"
            )

            return redirect(
                url_for(
                    "perfil_casamento"
                )
            )

    conn = get_db_connection()

    conn.execute("""
        UPDATE casamentos
        SET
            nome_pessoa_1 = ?,
            nome_pessoa_2 = ?,
            data_casamento = ?,
            local_casamento = ?,
            cidade = ?,
            estado = ?,
            orcamento_planejado = ?,
            convidados_estimados = ?,
            atualizado_em = CURRENT_TIMESTAMP
        WHERE usuario_id = ?
    """, (
        nome_pessoa_1,
        nome_pessoa_2,
        data_casamento or None,
        local_casamento,
        cidade,
        estado,
        orcamento,
        convidados,
        session["usuario_id"]
    ))

    conn.commit()
    conn.close()

    flash(
        "Perfil do casamento atualizado com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for(
            "perfil_casamento"
        )
    )

# ==========================================================
# DATA DO CASAMENTO
# ==========================================================

@app.route(
    "/salvar-data-casamento",
    methods=["POST"]
)
@acesso_necessario
def salvar_data_casamento():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    data_casamento = request.form.get(
        "data_casamento",
        ""
    ).strip()

    if data_casamento:

        try:

            datetime.strptime(
                data_casamento,
                "%Y-%m-%d"
            )

        except ValueError:

            flash(
                "Informe uma data válida.",
                "erro"
            )

            return redirect(
                url_for("dashboard")
            )

    conn = get_db_connection()

    conn.execute("""
        UPDATE casamentos
        SET
            data_casamento = ?,
            atualizado_em = CURRENT_TIMESTAMP
        WHERE usuario_id = ?
    """, (
        data_casamento or None,
        session["usuario_id"]
    ))

    conn.commit()
    conn.close()

    flash(
        "Data do casamento atualizada!",
        "sucesso"
    )

    return redirect(
        url_for("dashboard")
    )

@app.route("/checklist")
@acesso_necessario
def checklist():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    conn = get_db_connection()

    tarefas = conn.execute("""
        SELECT *
        FROM tarefas
        WHERE usuario_id = ?
        ORDER BY
            concluido ASC,
            id DESC
    """, (
        session["usuario_id"],
    )).fetchall()

    conn.close()

    total = len(
        tarefas
    )

    concluidas = sum(
        1
        for tarefa
        in tarefas
        if tarefa["concluido"]
    )

    pendentes = (
        total
        -
        concluidas
    )

    percentual = (
        round(
            (
                concluidas
                /
                total
            )
            * 100
        )
        if total > 0
        else 0
    )

    return render_template(
        "checklist.html",

        tarefas=tarefas,

        total=total,

        concluidas=concluidas,

        pendentes=pendentes,

        percentual=percentual,

        usuario_nome=session.get(
            "usuario_nome",
            ""
        )
    )

@app.route(
    "/add-tarefa",
    methods=["POST"]
)
@acesso_necessario
def add_tarefa():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    titulo = request.form.get(
        "titulo",
        ""
    ).strip()

    categoria = request.form.get(
        "categoria",
        ""
    ).strip()

    if not titulo:

        flash(
            "Informe o título da tarefa.",
            "erro"
        )

        return redirect(
            url_for("checklist")
        )

    conn = get_db_connection()

    try:

        conn.execute("""
            INSERT INTO tarefas (
                usuario_id,
                titulo,
                categoria,
                concluido
            )
            VALUES (?, ?, ?, 0)
        """, (
            session["usuario_id"],
            titulo,
            categoria
        ))

        conn.commit()

    except Exception as erro:

        conn.rollback()

        registrar_evento(logger, "add_tarefa_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível adicionar a tarefa.",
            "erro"
        )

    finally:

        conn.close()

    return redirect(
        url_for("checklist")
    )

@app.route("/toggle-tarefa/<int:id>", methods=["POST"])
@acesso_necessario
def toggle_tarefa(id):
    if "usuario_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()

    tarefa = conn.execute("""
        SELECT *
        FROM tarefas
        WHERE id = ?
          AND usuario_id = ?
    """, (
        id,
        session["usuario_id"]
    )).fetchone()

    if not tarefa:
        conn.close()

        flash("Tarefa não encontrada.", "erro")
        return redirect(url_for("checklist"))

    novo_status = 0 if tarefa["concluido"] == 1 else 1

    conn.execute("""
        UPDATE tarefas
        SET concluido = ?
        WHERE id = ?
          AND usuario_id = ?
    """, (
        novo_status,
        id,
        session["usuario_id"]
    ))

    conn.commit()
    conn.close()

    return redirect(url_for("checklist"))

@app.route("/excluir-tarefa/<int:id>", methods=["POST"])
@acesso_necessario
def excluir_tarefa(id):
    if "usuario_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()

    conn.execute("""
        DELETE FROM tarefas
        WHERE id = ?
          AND usuario_id = ?
    """, (
        id,
        session["usuario_id"]
    ))

    conn.commit()
    conn.close()

    flash("Tarefa excluída.", "sucesso")

    return redirect(url_for("checklist"))

# =========================================================
# CONVIDADOS
# =========================================================

@app.route("/convidados")
@acesso_necessario
def convidados():
    if "usuario_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()

    convidados = conn.execute("""
        SELECT *
        FROM convidados
        WHERE usuario_id = ?
        ORDER BY nome ASC
    """, (session["usuario_id"],)).fetchall()

    conn.close()

    # Quantidade de pessoas
    # Cada convidado principal conta como 1
    # + a quantidade de acompanhantes
    total_convidados = sum(
        1 + (convidado["acompanhantes"] or 0)
        for convidado in convidados
    )

    confirmados = sum(
        1 + (convidado["acompanhantes"] or 0)
        for convidado in convidados
        if convidado["status_confirmacao"] == "Confirmado"
    )

    pendentes = sum(
        1 + (convidado["acompanhantes"] or 0)
        for convidado in convidados
        if convidado["status_confirmacao"] == "Pendente"
    )

    nao_irao = sum(
        1 + (convidado["acompanhantes"] or 0)
        for convidado in convidados
        if convidado["status_confirmacao"] == "Não irá"
    )

    return render_template(
        "convidados.html",
        convidados=convidados,
        total_convidados=total_convidados,
        confirmados=confirmados,
        pendentes=pendentes,
        nao_irao=nao_irao
    )

@app.route("/add-convidado", methods=["POST"])
@acesso_necessario
def add_convidado():
    if "usuario_id" not in session:
        return redirect(url_for("login"))

    nome = request.form.get("nome", "").strip()
    telefone = request.form.get("telefone", "").strip()
    acompanhantes = request.form.get("acompanhantes", "0")
    status = request.form.get("status_confirmacao", "Pendente")
    observacao = request.form.get("observacao", "").strip()

    if not nome:
        flash("Informe o nome do convidado.", "erro")
        return redirect(url_for("convidados"))

    try:
        acompanhantes = int(acompanhantes)

        if acompanhantes < 0:
            acompanhantes = 0

    except (ValueError, TypeError):
        acompanhantes = 0

    status_validos = [
        "Pendente",
        "Confirmado",
        "Não irá"
    ]

    if status not in status_validos:
        status = "Pendente"

    conn = get_db_connection()

    conn.execute("""
        INSERT INTO convidados (
            usuario_id,
            nome,
            telefone,
            acompanhantes,
            status_confirmacao,
            observacao
        )
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        session["usuario_id"],
        nome,
        telefone,
        acompanhantes,
        status,
        observacao
    ))

    conn.commit()
    conn.close()

    flash("Convidado adicionado com sucesso!", "sucesso")

    return redirect(url_for("convidados"))

@app.route("/update-convidado/<int:id>", methods=["POST"])
@acesso_necessario
def update_convidado(id):
    if "usuario_id" not in session:
        return redirect(url_for("login"))

    nome = request.form.get("nome", "").strip()
    telefone = request.form.get("telefone", "").strip()
    acompanhantes = request.form.get("acompanhantes", "0")
    status = request.form.get("status_confirmacao", "Pendente")
    observacao = request.form.get("observacao", "").strip()

    if not nome:
        flash("O nome do convidado é obrigatório.", "erro")
        return redirect(url_for("convidados"))

    try:
        acompanhantes = int(acompanhantes)

        if acompanhantes < 0:
            acompanhantes = 0

    except (ValueError, TypeError):
        acompanhantes = 0

    status_validos = [
        "Pendente",
        "Confirmado",
        "Não irá"
    ]

    if status not in status_validos:
        status = "Pendente"

    conn = get_db_connection()

    convidado = conn.execute("""
        SELECT id
        FROM convidados
        WHERE id = ?
          AND usuario_id = ?
    """, (
        id,
        session["usuario_id"]
    )).fetchone()

    if not convidado:
        conn.close()

        flash("Convidado não encontrado.", "erro")
        return redirect(url_for("convidados"))

    conn.execute("""
        UPDATE convidados
        SET nome = ?,
            telefone = ?,
            acompanhantes = ?,
            status_confirmacao = ?,
            observacao = ?
        WHERE id = ?
          AND usuario_id = ?
    """, (
        nome,
        telefone,
        acompanhantes,
        status,
        observacao,
        id,
        session["usuario_id"]
    ))

    conn.commit()
    conn.close()

    flash("Convidado atualizado com sucesso!", "sucesso")

    return redirect(url_for("convidados"))

@app.route("/delete-convidado/<int:id>", methods=["POST"])
@acesso_necessario
def delete_convidado(id):
    if "usuario_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()

    conn.execute("""
        DELETE FROM convidados
        WHERE id = ?
          AND usuario_id = ?
    """, (
        id,
        session["usuario_id"]
    ))

    conn.commit()
    conn.close()

    flash("Convidado excluído.", "sucesso")

    return redirect(url_for("convidados"))

@app.route("/fornecedores")
@acesso_necessario
def fornecedores():

    if not usuario_logado():
        return redirect(url_for("login"))

    usuario_id = session["usuario_id"]

    conn = get_db_connection()

    categorias = conn.execute("""
        SELECT
            id,
            nome
        FROM categorias_fornecedor
        WHERE usuario_id = ?
        ORDER BY nome
    """, (
        usuario_id,
    )).fetchall()

    lista_fornecedores = conn.execute("""
        SELECT
            f.id,
            f.nome,
            f.whatsapp,
            f.valor,
            f.valor_pago,
            f.categoria_id,
            c.nome AS categoria_nome
        FROM fornecedores f

        LEFT JOIN categorias_fornecedor c
            ON c.id = f.categoria_id

        WHERE f.usuario_id = ?

        ORDER BY f.nome ASC
    """, (
        usuario_id,
    )).fetchall()

    total_contratado = sum(
        float(f["valor"] or 0)
        for f in lista_fornecedores
    )

    total_pago = sum(
        float(f["valor_pago"] or 0)
        for f in lista_fornecedores
    )

    total_pendente = (
        total_contratado
        - total_pago
    )

    total_fornecedores = len(
        lista_fornecedores
    )

    conn.close()

    return render_template(
        "fornecedores.html",
        fornecedores=lista_fornecedores,
        categorias=categorias,
        total_contratado=total_contratado,
        total_pago=total_pago,
        total_pendente=total_pendente,
        total_fornecedores=total_fornecedores,
        usuario_nome=session.get(
            "usuario_nome",
            ""
        )
    )

@app.route(
    "/add-fornecedor",
    methods=["POST"]
)
@acesso_necessario
def add_fornecedor():
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    usuario_id = session["usuario_id"]

    nome = request.form.get(
        "nome",
        ""
    ).strip()

    categoria_id = request.form.get(
        "categoria_id",
        ""
    ).strip()

    whatsapp = request.form.get(
        "whatsapp",
        ""
    ).strip()

    valor = request.form.get(
        "valor",
        "0"
    )

    valor_pago = request.form.get(
        "valor_pago",
        "0"
    )

    # ======================================================
    # VALIDAÇÃO NOME
    # ======================================================

    if not nome:
        flash(
            "Informe o nome do fornecedor.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    # ======================================================
    # VALIDAÇÃO CATEGORIA
    # ======================================================

    if not categoria_id:
        flash(
            "Selecione uma categoria.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    try:
        categoria_id = int(
            categoria_id
        )

    except ValueError:
        flash(
            "Categoria inválida.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    # ======================================================
    # VALIDAÇÃO VALOR CONTRATADO
    # ======================================================

    try:
        valor = converter_valor_brl(
            valor
        )

    except ValueError:
        flash(
            "Informe um valor contratado válido.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    # ======================================================
    # VALIDAÇÃO VALOR PAGO
    # ======================================================

    try:
        valor_pago = converter_valor_brl(
            valor_pago
        )

    except ValueError:
        flash(
            "Informe um valor pago válido.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    if valor < 0:
        flash(
            "O valor contratado não pode ser negativo.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    if valor_pago < 0:
        flash(
            "O valor pago não pode ser negativo.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    if (
        valor > 0
        and valor_pago > valor
    ):
        flash(
            "O valor pago não pode ser maior que o valor contratado.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    conn = get_db_connection()

    try:
        # ==================================================
        # CONFIRMA QUE A CATEGORIA É DO USUÁRIO
        # ==================================================

        categoria = conn.execute("""
            SELECT id
            FROM categorias_fornecedor
            WHERE id = ?
              AND usuario_id = ?
        """, (
            categoria_id,
            usuario_id
        )).fetchone()

        if not categoria:
            flash(
                "A categoria selecionada não foi encontrada.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        # ==================================================
        # CADASTRA FORNECEDOR
        # ==================================================

        resultado = conn.execute("""
            INSERT INTO fornecedores (
                usuario_id,
                nome,
                categoria_id,
                whatsapp,
                valor,
                valor_pago
            )
            VALUES (?, ?, ?, ?, ?, ?)
            RETURNING id
        """, (
            usuario_id,
            nome,
            categoria_id,
            whatsapp,
            valor,
            valor_pago
        ))

        fornecedor_id = resultado.fetchone()["id"]

        # ==================================================
        # CRIA HISTÓRICO DO PAGAMENTO INICIAL
        # ==================================================

        if valor_pago > 0:
            conn.execute("""
                INSERT INTO historico_pagamento (
                    fornecedor_id,
                    valor,
                    data_pagamento
                )
                VALUES (?, ?, ?)
            """, (
                fornecedor_id,
                valor_pago,
                date.today().isoformat()
            ))

        conn.commit()

    except Exception:
        conn.rollback()

        flash(
            "Não foi possível cadastrar o fornecedor.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Fornecedor adicionado com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for("fornecedores")
    )

@app.route(
    "/editar-fornecedor/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def editar_fornecedor(id):
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    nome = request.form.get(
        "nome",
        ""
    ).strip()

    categoria_id = request.form.get(
        "categoria_id",
        ""
    ).strip()

    whatsapp = request.form.get(
        "whatsapp",
        ""
    ).strip()

    valor = request.form.get(
        "valor",
        ""
    ).strip()

    if not nome:
        flash(
            "Informe o nome do fornecedor.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    try:
        categoria_id = int(
            categoria_id
        )

    except ValueError:
        flash(
            "Selecione uma categoria válida.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    try:
        valor = converter_valor_brl(
            valor
        )

    except ValueError:
        flash(
            "Informe um valor contratado válido.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    if valor < 0:
        flash(
            "O valor contratado não pode ser negativo.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    conn = get_db_connection()

    try:
        # ==================================================
        # BUSCA E BLOQUEIA O FORNECEDOR DURANTE A EDIÇÃO
        # ==================================================

        fornecedor = conn.execute("""
            SELECT
                id,
                valor_pago
            FROM fornecedores
            WHERE id = ?
              AND usuario_id = ?
            FOR UPDATE
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not fornecedor:
            conn.rollback()

            flash(
                "Fornecedor não encontrado.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        # ==================================================
        # CONFIRMA QUE A CATEGORIA PERTENCE AO USUÁRIO
        # ==================================================

        categoria = conn.execute("""
            SELECT id
            FROM categorias_fornecedor
            WHERE id = ?
              AND usuario_id = ?
        """, (
            categoria_id,
            session["usuario_id"]
        )).fetchone()

        if not categoria:
            conn.rollback()

            flash(
                "Categoria inválida.",
                "erro"
            )

            return redirect(
                url_for(
                    "historico_pagamentos",
                    id=id
                )
            )

        valor_pago = float(
            fornecedor["valor_pago"]
            or 0
        )

        # ==================================================
        # NÃO PERMITE CONTRATADO MENOR QUE O JÁ PAGO
        # ==================================================

        if valor < valor_pago:
            conn.rollback()

            flash(
                "O valor contratado não pode ser menor "
                "que o valor já pago.",
                "erro"
            )

            return redirect(
                url_for(
                    "historico_pagamentos",
                    id=id
                )
            )

        # ==================================================
        # ATUALIZA FORNECEDOR
        # ==================================================

        conn.execute("""
            UPDATE fornecedores
            SET
                nome = ?,
                categoria_id = ?,
                whatsapp = ?,
                valor = ?
            WHERE id = ?
              AND usuario_id = ?
        """, (
            nome,
            categoria_id,
            whatsapp,
            valor,
            id,
            session["usuario_id"]
        ))

        conn.commit()

    except Exception as erro:
        conn.rollback()

        registrar_evento(logger, "editar_fornecedor_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível editar o fornecedor.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    finally:
        conn.close()

    flash(
        "Fornecedor atualizado com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for(
            "historico_pagamentos",
            id=id
        )
    )

@app.route(
    "/delete-fornecedor/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def delete_fornecedor(id):
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    conn = get_db_connection()

    try:
        # ==================================================
        # VALIDA E BLOQUEIA O FORNECEDOR
        # ==================================================

        fornecedor = conn.execute("""
            SELECT
                id,
                nome
            FROM fornecedores
            WHERE id = ?
              AND usuario_id = ?
            FOR UPDATE
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not fornecedor:
            conn.rollback()

            flash(
                "Fornecedor não encontrado.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        # ==================================================
        # EXCLUI PAGAMENTOS PLANEJADOS
        # ==================================================

        conn.execute("""
        DELETE FROM pagamentos_planejados
        WHERE fornecedor_id = ?
         AND fornecedor_id IN (
          SELECT id
          FROM fornecedores
          WHERE usuario_id = ?
      )
    """, (
    id,
    session["usuario_id"]
))

        # ==================================================
        # EXCLUI HISTÓRICO DE PAGAMENTOS
        # ==================================================

        conn.execute("""
    DELETE FROM historico_pagamento
    WHERE fornecedor_id = ?
      AND fornecedor_id IN (
          SELECT id
          FROM fornecedores
          WHERE usuario_id = ?
      )
""", (
    id,
    session["usuario_id"]
))

        # ==================================================
        # EXCLUI FORNECEDOR
        # ==================================================

        conn.execute("""
            DELETE FROM fornecedores
            WHERE id = ?
              AND usuario_id = ?
        """, (
            id,
            session["usuario_id"]
        ))

        conn.commit()

    except Exception as erro:
        conn.rollback()

        registrar_evento(logger, "delete_fornecedor_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível excluir o fornecedor.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Fornecedor excluído com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for("fornecedores")
    )

@app.route(
    "/acrescentar-pagamento/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def acrescentar_pagamento(id):
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    valor_adicional = request.form.get(
        "valor_adicional",
        ""
    ).strip()

    if not valor_adicional:
        flash(
            "Informe o valor do pagamento.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    try:
        valor_adicional = converter_valor_brl(
            valor_adicional
        )

    except ValueError:
        flash(
            "Digite um valor válido. Ex.: 500,00",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    if valor_adicional <= 0:
        flash(
            "O pagamento precisa ser maior que zero.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    conn = get_db_connection()

    try:
        # ==================================================
        # BUSCA FORNECEDOR
        # ==================================================

        fornecedor = conn.execute("""
            SELECT
                id,
                nome,
                valor,
                valor_pago
            FROM fornecedores
            WHERE id = ?
              AND usuario_id = ?
            FOR UPDATE
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not fornecedor:
            conn.rollback()

            flash(
                "Fornecedor não encontrado.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        valor_total = float(
            fornecedor["valor"] or 0
        )

        valor_pago_atual = float(
            fornecedor["valor_pago"] or 0
        )

        restante = (
            valor_total
            -
            valor_pago_atual
        )

        novo_valor_pago = (
            valor_pago_atual
            +
            valor_adicional
        )

        # ==================================================
        # IMPEDE PAGAMENTO ACIMA DO VALOR CONTRATADO
        # ==================================================

        if (
            valor_total > 0
            and novo_valor_pago > valor_total
        ):
            conn.rollback()

            flash(
                "O pagamento informado ultrapassa "
                "o valor restante. "
                f"Restante atual: "
                f"R$ {moeda_brl(restante)}.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        # ==================================================
        # ATUALIZA TOTAL PAGO
        # ==================================================

        conn.execute("""
            UPDATE fornecedores
            SET valor_pago = ?
            WHERE id = ?
              AND usuario_id = ?
        """, (
            novo_valor_pago,
            id,
            session["usuario_id"]
        ))

        # ==================================================
        # REGISTRA NO HISTÓRICO
        # ==================================================

        conn.execute("""
            INSERT INTO historico_pagamento (
                fornecedor_id,
                valor,
                data_pagamento
            )
            VALUES (?, ?, ?)
        """, (
            id,
            valor_adicional,
            date.today().isoformat()
        ))

        conn.commit()

    except Exception as erro:
        conn.rollback()

        registrar_evento(logger, "acrescentar_pagamento_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível registrar o pagamento.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Pagamento registrado com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for("fornecedores")
    )

@app.route(
    "/historico-pagamentos/<int:id>"
)
@acesso_necessario
def historico_pagamentos(id):

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    conn = get_db_connection()

    fornecedor = conn.execute("""
        SELECT
            f.id,
            f.nome,
            f.whatsapp,
            f.valor,
            f.valor_pago,
            f.categoria_id,
            c.nome AS categoria_nome
        FROM fornecedores f

        LEFT JOIN categorias_fornecedor c
            ON c.id = f.categoria_id

        WHERE f.id = ?
          AND f.usuario_id = ?
    """, (
        id,
        session["usuario_id"]
    )).fetchone()

    if not fornecedor:

        conn.close()

        flash(
            "Fornecedor não encontrado.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    historico = conn.execute("""
        SELECT
            id,
            valor,
            data_pagamento
        FROM historico_pagamento
        WHERE fornecedor_id = ?
        ORDER BY
            data_pagamento DESC,
            id DESC
    """, (
        id,
    )).fetchall()

    categorias = conn.execute("""
        SELECT
            id,
            nome
        FROM categorias_fornecedor
        WHERE usuario_id = ?
        ORDER BY nome
    """, (
        session["usuario_id"],
    )).fetchall()

    pagamentos_planejados = conn.execute("""
        SELECT id, descricao, valor, data_prevista, status
        FROM pagamentos_planejados WHERE fornecedor_id = ?
        ORDER BY (data_prevista IS NULL OR data_prevista = ''), data_prevista, id
    """, (id,)).fetchall()
    conn.close()

    valor_total = float(
        fornecedor["valor"]
        or 0
    )

    valor_pago = float(
        fornecedor["valor_pago"]
        or 0
    )

    valor_restante = (
        valor_total
        -
        valor_pago
    )

    if valor_total > 0:
        percentual_pago = round(
            (valor_pago / valor_total) * 100
        )
    else:
        percentual_pago = 0

    return render_template(
        "historico_pagamentos.html",

        fornecedor=fornecedor,
        historico=historico,
        pagamentos_planejados=pagamentos_planejados,
        categorias=categorias,

        valor_restante=valor_restante,
        percentual_pago=percentual_pago,

        usuario_nome=session.get(
            "usuario_nome",
            ""
        )
    )

@app.route(
    "/adicionar-pagamento-planejado/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def adicionar_pagamento_planejado(id):

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    descricao = request.form.get(
        "descricao",
        ""
    ).strip()

    valor = request.form.get(
        "valor",
        ""
    ).strip()

    data_prevista = request.form.get(
        "data_prevista",
        ""
    ).strip()

    if not descricao:

        flash(
            "Informe uma descrição para o pagamento.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    try:

        valor = converter_valor_brl(
            valor
        )

    except ValueError:

        flash(
            "Informe um valor válido.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    if valor <= 0:

        flash(
            "O valor precisa ser maior que zero.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    if data_prevista:

        try:

            datetime.strptime(
                data_prevista,
                "%Y-%m-%d"
            )

        except ValueError:

            flash(
                "Informe uma data válida.",
                "erro"
            )

            return redirect(
                url_for(
                    "historico_pagamentos",
                    id=id
                )
            )

    conn = get_db_connection()

    try:

        fornecedor = conn.execute("""
            SELECT id
            FROM fornecedores
            WHERE id = ?
              AND usuario_id = ?
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not fornecedor:

            flash(
                "Fornecedor não encontrado.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        conn.execute("""
            INSERT INTO pagamentos_planejados (
                fornecedor_id,
                descricao,
                valor,
                data_prevista,
                status
            )
            VALUES (?, ?, ?, ?, 'Pendente')
        """, (
            id,
            descricao,
            valor,
            data_prevista or None
        ))

        conn.commit()

    except Exception as erro:

        conn.rollback()

        registrar_evento(logger, "adicionar_pagamento_planejado_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível criar o pagamento planejado.",
            "erro"
        )

        return redirect(
            url_for(
                "historico_pagamentos",
                id=id
            )
        )

    finally:

        conn.close()

    flash(
        "Pagamento planejado criado com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for(
            "historico_pagamentos",
            id=id
        )
    )

# ==========================================================
# EDITAR PAGAMENTO PLANEJADO
# ==========================================================

@app.route(
    "/editar-pagamento-planejado/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def editar_pagamento_planejado(id):
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    descricao = request.form.get(
        "descricao",
        ""
    ).strip()

    valor = request.form.get(
        "valor",
        ""
    ).strip()

    data_prevista = request.form.get(
        "data_prevista",
        ""
    ).strip()

    if not descricao:
        flash(
            "Informe uma descrição para o pagamento.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    try:
        valor = converter_valor_brl(
            valor
        )

    except ValueError:
        flash(
            "Informe um valor válido.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    if valor <= 0:
        flash(
            "O valor precisa ser maior que zero.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    if data_prevista:
        try:
            datetime.strptime(
                data_prevista,
                "%Y-%m-%d"
            )

        except ValueError:
            flash(
                "Informe uma data válida.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

    conn = get_db_connection()

    try:
        # ==================================================
        # BUSCA E BLOQUEIA O PAGAMENTO PLANEJADO
        # ==================================================

        pagamento = conn.execute("""
            SELECT
                pp.id,
                pp.fornecedor_id,
                pp.status
            FROM pagamentos_planejados pp

            JOIN fornecedores f
                ON f.id = pp.fornecedor_id

            WHERE pp.id = ?
              AND f.usuario_id = ?

            FOR UPDATE OF pp
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not pagamento:
            conn.rollback()

            flash(
                "Pagamento planejado não encontrado.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        fornecedor_id = (
            pagamento["fornecedor_id"]
        )

        # ==================================================
        # PAGAMENTO JÁ REALIZADO NÃO PODE SER ALTERADO
        # ==================================================

        if pagamento["status"] == "Pago":
            conn.rollback()

            flash(
                "Um pagamento já registrado como pago "
                "não pode ser editado.",
                "erro"
            )

            return redirect(
                url_for(
                    "historico_pagamentos",
                    id=fornecedor_id
                )
            )

        # ==================================================
        # ATUALIZA PAGAMENTO PLANEJADO
        # ==================================================

        conn.execute("""
    UPDATE pagamentos_planejados
    SET
        descricao = ?,
        valor = ?,
        data_prevista = ?
    WHERE id = ?
      AND fornecedor_id IN (
          SELECT id
          FROM fornecedores
          WHERE usuario_id = ?
      )
    """, (
    descricao,
    valor,
    data_prevista or None,
    id,
    session["usuario_id"]
    ))

        conn.commit()

    except Exception as erro:
        conn.rollback()

        registrar_evento(logger, "editar_pagamento_planejado_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível editar o pagamento planejado.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Pagamento planejado atualizado!",
        "sucesso"
    )

    return redirect(
        url_for(
            "historico_pagamentos",
            id=fornecedor_id
        )
    )
# ==========================================================
# EXCLUIR PAGAMENTO PLANEJADO
# ==========================================================

@app.route(
    "/excluir-pagamento-planejado/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def excluir_pagamento_planejado(id):
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    conn = get_db_connection()

    try:
        # ==================================================
        # BUSCA E BLOQUEIA O PAGAMENTO PLANEJADO
        # ==================================================

        pagamento = conn.execute("""
            SELECT
                pp.id,
                pp.fornecedor_id,
                pp.status
            FROM pagamentos_planejados pp

            JOIN fornecedores f
                ON f.id = pp.fornecedor_id

            WHERE pp.id = ?
              AND f.usuario_id = ?

            FOR UPDATE OF pp
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not pagamento:
            conn.rollback()

            flash(
                "Pagamento planejado não encontrado.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        fornecedor_id = (
            pagamento["fornecedor_id"]
        )

        # ==================================================
        # PAGAMENTO JÁ REALIZADO NÃO PODE SER EXCLUÍDO
        # ==================================================

        if pagamento["status"] == "Pago":
            conn.rollback()

            flash(
                "Um pagamento já registrado como pago "
                "não pode ser excluído por aqui.",
                "erro"
            )

            return redirect(
                url_for(
                    "historico_pagamentos",
                    id=fornecedor_id
                )
            )

        # ==================================================
        # EXCLUI PAGAMENTO PLANEJADO
        # ==================================================

        conn.execute("""
        DELETE FROM pagamentos_planejados
        WHERE id = ?
        AND fornecedor_id IN (
          SELECT id
          FROM fornecedores
          WHERE usuario_id = ?
      )
    """, (
    id,
    session["usuario_id"]
))

        conn.commit()

    except Exception as erro:
        conn.rollback()

        registrar_evento(logger, "excluir_pagamento_planejado_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível excluir o pagamento planejado.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Pagamento planejado excluído.",
        "sucesso"
    )

    return redirect(
        url_for(
            "historico_pagamentos",
            id=fornecedor_id
        )
    )
# ==========================================================
# REGISTRAR PAGAMENTO PLANEJADO COMO PAGO
# ==========================================================

@app.route(
    "/registrar-planejado-como-pago/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def registrar_planejado_como_pago(id):
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    data_pagamento = request.form.get(
        "data_pagamento",
        ""
    ).strip()

    if not data_pagamento:
        data_pagamento = date.today().isoformat()

    try:
        datetime.strptime(
            data_pagamento,
            "%Y-%m-%d"
        )

    except ValueError:
        flash(
            "Informe uma data de pagamento válida.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    conn = get_db_connection()

    try:
        # ==================================================
        # BUSCA O PAGAMENTO E BLOQUEIA O PLANEJAMENTO
        # E O FORNECEDOR DURANTE A TRANSAÇÃO
        # ==================================================

        pagamento = conn.execute("""
            SELECT
                pp.id,
                pp.fornecedor_id,
                pp.descricao,
                pp.valor,
                pp.status,

                f.nome AS fornecedor_nome,
                f.valor AS valor_contratado,
                f.valor_pago

            FROM pagamentos_planejados pp

            JOIN fornecedores f
                ON f.id = pp.fornecedor_id

            WHERE pp.id = ?
              AND f.usuario_id = ?

            FOR UPDATE OF pp, f
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not pagamento:
            conn.rollback()

            flash(
                "Pagamento planejado não encontrado.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        fornecedor_id = pagamento["fornecedor_id"]

        # ==================================================
        # IMPEDE DUPLICIDADE
        # ==================================================

        if pagamento["status"] == "Pago":
            conn.rollback()

            flash(
                "Esse pagamento já foi registrado como pago.",
                "erro"
            )

            return redirect(
                url_for(
                    "historico_pagamentos",
                    id=fornecedor_id
                )
            )

        valor_pagamento = float(
            pagamento["valor"] or 0
        )

        valor_contratado = float(
            pagamento["valor_contratado"] or 0
        )

        valor_pago_atual = float(
            pagamento["valor_pago"] or 0
        )

        novo_valor_pago = (
            valor_pago_atual
            +
            valor_pagamento
        )

        # ==================================================
        # NÃO PERMITE PAGAR ACIMA DO CONTRATO
        # ==================================================

        if (
            valor_contratado > 0
            and novo_valor_pago > valor_contratado
        ):
            restante = max(
                valor_contratado - valor_pago_atual,
                0
            )

            conn.rollback()

            flash(
                "Esse pagamento ultrapassa o saldo "
                "restante do fornecedor. "
                f"Saldo atual: R$ {moeda_brl(restante)}.",
                "erro"
            )

            return redirect(
                url_for(
                    "historico_pagamentos",
                    id=fornecedor_id
                )
            )

        # ==================================================
        # 1. ATUALIZA TOTAL PAGO DO FORNECEDOR
        # ==================================================

        conn.execute("""
            UPDATE fornecedores
            SET valor_pago = ?
            WHERE id = ?
              AND usuario_id = ?
        """, (
            novo_valor_pago,
            fornecedor_id,
            session["usuario_id"]
        ))

        # ==================================================
        # 2. REGISTRA NO HISTÓRICO REAL
        # ==================================================

        conn.execute("""
            INSERT INTO historico_pagamento (
                fornecedor_id,
                valor,
                data_pagamento
            )
            VALUES (?, ?, ?)
        """, (
            fornecedor_id,
            valor_pagamento,
            data_pagamento
        ))

        # ==================================================
        # 3. MARCA O PLANEJAMENTO COMO PAGO
        # ==================================================

        conn.execute("""
        UPDATE pagamentos_planejados
        SET status = 'Pago'
        WHERE id = ?
      AND fornecedor_id IN (
          SELECT id
          FROM fornecedores
          WHERE usuario_id = ?
      )
    """, (
    id,
    session["usuario_id"]
))

        conn.commit()

    except Exception as erro:
        conn.rollback()

        registrar_evento(logger, "registrar_planejado_como_pago_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível registrar o pagamento.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Pagamento registrado como pago com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for(
            "historico_pagamentos",
            id=fornecedor_id
        )
    )
# ==========================================================
# CATEGORIAS DE FORNECEDORES
# ==========================================================

@app.route(
    "/adicionar-categoria-fornecedor",
    methods=["POST"]
)
@acesso_necessario
def adicionar_categoria_fornecedor():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    nome = request.form.get(
        "nome",
        ""
    ).strip()

    if not nome:

        flash(
            "Informe o nome da categoria.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    if len(nome) > 60:

        flash(
            "O nome da categoria deve ter no máximo 60 caracteres.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    conn = get_db_connection()

    try:

        categoria_existente = conn.execute("""
            SELECT id

            FROM categorias_fornecedor

            WHERE usuario_id = ?
              AND LOWER(nome) = LOWER(?)
        """, (
            session["usuario_id"],
            nome
        )).fetchone()

        if categoria_existente:

            flash(
                "Você já possui uma categoria com esse nome.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        conn.execute("""
            INSERT INTO categorias_fornecedor (
                usuario_id,
                nome
            )

            VALUES (?, ?)
        """, (
            session["usuario_id"],
            nome
        ))

        conn.commit()

    except Exception as erro:

        conn.rollback()

        registrar_evento(logger, "adicionar_categoria_fornecedor_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível criar a categoria.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Categoria criada com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for("fornecedores")
    )

# ==========================================================
# EDITAR CATEGORIA
# ==========================================================

@app.route(
    "/editar-categoria-fornecedor/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def editar_categoria_fornecedor(id):

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    nome = request.form.get(
        "nome",
        ""
    ).strip()

    if not nome:

        flash(
            "Informe o nome da categoria.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    if len(nome) > 60:

        flash(
            "O nome da categoria deve ter no máximo 60 caracteres.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    conn = get_db_connection()

    try:

        categoria = conn.execute("""
            SELECT id

            FROM categorias_fornecedor

            WHERE id = ?
              AND usuario_id = ?
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not categoria:

            flash(
                "Categoria não encontrada.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        outra_categoria = conn.execute("""
            SELECT id

            FROM categorias_fornecedor

            WHERE usuario_id = ?
              AND LOWER(nome) = LOWER(?)
              AND id != ?
        """, (
            session["usuario_id"],
            nome,
            id
        )).fetchone()

        if outra_categoria:

            flash(
                "Você já possui outra categoria com esse nome.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        conn.execute("""
            UPDATE categorias_fornecedor

            SET nome = ?

            WHERE id = ?
              AND usuario_id = ?
        """, (
            nome,
            id,
            session["usuario_id"]
        ))

        conn.commit()

    except Exception as erro:

        conn.rollback()

        registrar_evento(logger, "editar_categoria_fornecedor_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível editar a categoria.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Categoria atualizada com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for("fornecedores")
    )

# ==========================================================
# EXCLUIR CATEGORIA
# ==========================================================

@app.route(
    "/excluir-categoria-fornecedor/<int:id>",
    methods=["POST"]
)
@acesso_necessario
def excluir_categoria_fornecedor(id):
    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    conn = get_db_connection()

    try:
        # ==================================================
        # BUSCA E BLOQUEIA A CATEGORIA
        # ==================================================

        categoria = conn.execute("""
            SELECT
                id,
                nome
            FROM categorias_fornecedor
            WHERE id = ?
              AND usuario_id = ?
            FOR UPDATE
        """, (
            id,
            session["usuario_id"]
        )).fetchone()

        if not categoria:
            conn.rollback()

            flash(
                "Categoria não encontrada.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        # ==================================================
        # VERIFICA SE EXISTEM FORNECEDORES NA CATEGORIA
        # ==================================================

        total_fornecedores = conn.execute("""
            SELECT COUNT(*) AS total
            FROM fornecedores
            WHERE categoria_id = ?
              AND usuario_id = ?
        """, (
            id,
            session["usuario_id"]
        )).fetchone()["total"]

        if total_fornecedores > 0:
            conn.rollback()

            flash(
                f"A categoria '{categoria['nome']}' "
                f"está sendo utilizada por "
                f"{total_fornecedores} fornecedor"
                f"{'es' if total_fornecedores != 1 else ''}. "
                "Altere a categoria desses fornecedores antes de excluí-la.",
                "erro"
            )

            return redirect(
                url_for("fornecedores")
            )

        # ==================================================
        # EXCLUI A CATEGORIA
        # ==================================================

        conn.execute("""
            DELETE FROM categorias_fornecedor
            WHERE id = ?
              AND usuario_id = ?
        """, (
            id,
            session["usuario_id"]
        ))

        conn.commit()

    except Exception as erro:
        conn.rollback()

        registrar_evento(logger, "excluir_categoria_fornecedor_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível excluir a categoria.",
            "erro"
        )

        return redirect(
            url_for("fornecedores")
        )

    finally:
        conn.close()

    flash(
        "Categoria excluída com sucesso!",
        "sucesso"
    )

    return redirect(
        url_for("fornecedores")
    )

@app.route("/financeiro")
@acesso_necessario
def financeiro():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    usuario_id = session["usuario_id"]

    conn = get_db_connection()

    # --------------------------------------------------
    # PERFIL / ORÇAMENTO DO CASAMENTO
    # --------------------------------------------------

    casamento = conn.execute("""
        SELECT
            orcamento_planejado
        FROM casamentos
        WHERE usuario_id = ?
    """, (
        usuario_id,
    )).fetchone()

    orcamento_planejado = 0

    if casamento:
        orcamento_planejado = float(
            casamento["orcamento_planejado"]
            or 0
        )

    # --------------------------------------------------
    # TOTAIS DOS FORNECEDORES
    # --------------------------------------------------

    totais = conn.execute("""
        SELECT
            COUNT(*) AS total_fornecedores,
            COALESCE(SUM(valor), 0) AS total_contratado,
            COALESCE(SUM(valor_pago), 0) AS total_pago
        FROM fornecedores
        WHERE usuario_id = ?
    """, (
        usuario_id,
    )).fetchone()

    total_fornecedores = int(
        totais["total_fornecedores"]
        or 0
    )

    total_contratado = float(
        totais["total_contratado"]
        or 0
    )

    total_pago = float(
        totais["total_pago"]
        or 0
    )

    total_a_pagar = max(
        total_contratado - total_pago,
        0
    )

    # --------------------------------------------------
    # SALDO DO ORÇAMENTO
    # --------------------------------------------------

    saldo_orcamento = (
        orcamento_planejado
        -
        total_contratado
    )

    # --------------------------------------------------
    # % DO ORÇAMENTO COMPROMETIDO
    # --------------------------------------------------

    if orcamento_planejado > 0:

        percentual_comprometido = round(
            (
                total_contratado
                /
                orcamento_planejado
            )
            * 100
        )

    else:

        percentual_comprometido = 0

    # --------------------------------------------------
    # % DOS CONTRATOS JÁ PAGOS
    # --------------------------------------------------

    if total_contratado > 0:

        percentual_pago = round(
            (
                total_pago
                /
                total_contratado
            )
            * 100
        )

    else:

        percentual_pago = 0

    # --------------------------------------------------
    # GASTOS POR CATEGORIA
    # --------------------------------------------------

    categorias = conn.execute("""
        SELECT
            COALESCE(
                c.nome,
                'Sem categoria'
            ) AS categoria,

            COUNT(f.id) AS quantidade,

            COALESCE(
                SUM(f.valor),
                0
            ) AS total_contratado,

            COALESCE(
                SUM(f.valor_pago),
                0
            ) AS total_pago

        FROM fornecedores f

        LEFT JOIN categorias_fornecedor c
            ON c.id = f.categoria_id

        WHERE f.usuario_id = ?

        GROUP BY
            c.id,
            c.nome

        ORDER BY
            total_contratado DESC
    """, (
        usuario_id,
    )).fetchall()

    # --------------------------------------------------
    # MAIORES CONTRATOS
    # --------------------------------------------------

    maiores_fornecedores = conn.execute("""
        SELECT
            f.id,
            f.nome,
            f.valor,
            f.valor_pago,

            COALESCE(
                c.nome,
                'Sem categoria'
            ) AS categoria_nome

        FROM fornecedores f

        LEFT JOIN categorias_fornecedor c
            ON c.id = f.categoria_id

        WHERE f.usuario_id = ?

        ORDER BY
            f.valor DESC

        LIMIT 5
    """, (
        usuario_id,
    )).fetchall()

    pagamentos_planejados = conn.execute("""
        SELECT pp.id, pp.fornecedor_id, pp.descricao, pp.valor,
               pp.data_prevista, pp.status, f.nome AS fornecedor_nome
        FROM pagamentos_planejados pp
        JOIN fornecedores f ON f.id = pp.fornecedor_id
        WHERE f.usuario_id = ? AND pp.status = 'Pendente'
        ORDER BY (pp.data_prevista IS NULL OR pp.data_prevista = ''),
                 pp.data_prevista ASC, pp.id ASC
    """, (usuario_id,)).fetchall()
    total_planejado = sum(float(p["valor"] or 0) for p in pagamentos_planejados)
    conn.close()

    return render_template(
        "financeiro.html",

        orcamento_planejado=orcamento_planejado,

        total_fornecedores=total_fornecedores,
        total_contratado=total_contratado,
        total_pago=total_pago,
        total_a_pagar=total_a_pagar,

        saldo_orcamento=saldo_orcamento,

        percentual_comprometido=percentual_comprometido,
        percentual_pago=percentual_pago,

        categorias=categorias,
        pagamentos_planejados=pagamentos_planejados,
        total_planejado=total_planejado,
        maiores_fornecedores=maiores_fornecedores,

        usuario_nome=session.get(
            "usuario_nome",
            ""
        )
    )

@app.route("/onboarding")
@acesso_necessario
def onboarding():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    conn = get_db_connection()

    casamento = conn.execute("""
        SELECT *
        FROM casamentos
        WHERE usuario_id = ?
    """, (
        session["usuario_id"],
    )).fetchone()

    conn.close()

    if not casamento:
        flash(
            "Não foi possível localizar os dados do casamento.",
            "erro"
        )

        return redirect(
            url_for("dashboard")
        )

    return render_template(
        "onboarding.html",
        casamento=casamento,
        usuario_nome=session.get(
            "usuario_nome",
            ""
        )
    )

@app.route(
    "/salvar-onboarding",
    methods=["POST"]
)
@acesso_necessario
def salvar_onboarding():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    nome_pessoa_2 = request.form.get(
        "nome_pessoa_2",
        ""
    ).strip()

    data_casamento = request.form.get(
        "data_casamento",
        ""
    ).strip()

    local_casamento = request.form.get(
        "local_casamento",
        ""
    ).strip()

    cidade = request.form.get(
        "cidade",
        ""
    ).strip()

    estado = request.form.get(
        "estado",
        ""
    ).strip().upper()

    orcamento = request.form.get(
        "orcamento_planejado",
        ""
    ).strip()

    convidados = request.form.get(
        "convidados_estimados",
        ""
    ).strip()

    # ======================================================
    # VALIDAÇÕES
    # ======================================================

    if not nome_pessoa_2:

        flash(
            "Informe o nome da outra pessoa.",
            "erro"
        )

        return redirect(
            url_for("onboarding")
        )

    if not data_casamento:

        flash(
            "Informe a data do casamento.",
            "erro"
        )

        return redirect(
            url_for("onboarding")
        )

    try:

        datetime.strptime(
            data_casamento,
            "%Y-%m-%d"
        )

    except ValueError:

        flash(
            "Informe uma data válida.",
            "erro"
        )

        return redirect(
            url_for("onboarding")
        )

    try:

        orcamento = (
            converter_valor_brl(orcamento)
            if orcamento
            else 0
        )

    except ValueError:

        flash(
            "Informe um orçamento válido.",
            "erro"
        )

        return redirect(
            url_for("onboarding")
        )

    try:

        convidados = (
            int(convidados)
            if convidados
            else 0
        )

    except ValueError:

        flash(
            "Informe uma quantidade válida de convidados.",
            "erro"
        )

        return redirect(
            url_for("onboarding")
        )

    if orcamento < 0:

        flash(
            "O orçamento não pode ser negativo.",
            "erro"
        )

        return redirect(
            url_for("onboarding")
        )

    if convidados < 0:

        flash(
            "A quantidade de convidados não pode ser negativa.",
            "erro"
        )

        return redirect(
            url_for("onboarding")
        )

    # ======================================================
    # SALVAR
    # ======================================================

    conn = get_db_connection()

    try:
        casamento = conn.execute(
            "SELECT id FROM casamentos WHERE usuario_id = ?",
            (session["usuario_id"],)
        ).fetchone()
        if not casamento:
            flash("Não foi possível localizar o perfil do casamento.", "erro")
            return redirect(url_for("dashboard"))

        conn.execute("""
            UPDATE casamentos
            SET
                nome_pessoa_2 = ?,
                data_casamento = ?,
                local_casamento = ?,
                cidade = ?,
                estado = ?,
                orcamento_planejado = ?,
                convidados_estimados = ?,
                atualizado_em = CURRENT_TIMESTAMP
            WHERE usuario_id = ?
        """, (
            nome_pessoa_2,
            data_casamento,
            local_casamento or None,
            cidade or None,
            estado or None,
            orcamento,
            convidados,
            session["usuario_id"]
        ))

        conn.commit()

    except Exception as erro:

        conn.rollback()

        registrar_evento(logger, "salvar_onboarding_falhou", erro=sys.exc_info()[1])

        flash(
            "Não foi possível salvar as informações.",
            "erro"
        )

        return redirect(
            url_for("onboarding")
        )

    finally:

        conn.close()

    flash(
        "Seu casamento está configurado! 💕",
        "sucesso"
    )

    return redirect(
        url_for("dashboard")
    )

@app.template_filter("data_br")
def data_br(valor):
    """Formata as datas ISO do SQLite para os templates existentes."""
    if not valor:
        return ""
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%d/%m/%Y")
    try:
        return date.fromisoformat(str(valor)[:10]).strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return str(valor)

APP_VERSION = (
    Path(__file__).resolve().parent / "VERSION"
).read_text(encoding="ascii").strip()

@app.context_processor
def contexto_usuario():
    vigencia = os.getenv("DOCUMENTOS_VIGENCIA", "").strip()
    if vigencia:
        vigencia = date.fromisoformat(vigencia).strftime("%d/%m/%Y")
    return {
        "usuario_nome": session.get("usuario_nome", ""),
        "app_version": APP_VERSION,
        "versao_termos": VERSAO_TERMOS,
        "versao_privacidade": VERSAO_PRIVACIDADE,
        "vigencia_documentos": vigencia,
        "checkout_habilitado": os.getenv("CHECKOUT_HABILITADO", "false").strip().lower() == "true",
    }

@app.route("/minha-conta")
def minha_conta():

    if not usuario_logado():
        return redirect(
            url_for("login")
        )

    conn = get_db_connection()

    usuario = conn.execute("""
        SELECT
            id,
            nome,
            email
        FROM usuarios
        WHERE id = ?
    """, (
        session["usuario_id"],
    )).fetchone()

    conn.close()

    if not usuario:

        session.clear()

        return redirect(
            url_for("login")
        )

    return render_template(
        "minha_conta.html",
        usuario=usuario
    )

@app.route("/solicitar-exclusao-conta", methods=["GET", "POST"])
def solicitar_exclusao_conta():
    if not usuario_logado():
        return redirect(url_for("login"))

    usuario_id = session["usuario_id"]
    conn = get_db_connection()
    try:
        if request.method == "GET":
            pendente = conn.execute("""
                SELECT s.protocolo, s.prazo_em, s.confirmacao_enviada_em
                FROM public.usuarios u
                LEFT JOIN public.solicitacoes_exclusao_conta s
                    ON s.usuario_id = u.id AND s.encerrado_em IS NULL
                WHERE u.id = ?
            """, (usuario_id,)).fetchone()
            if pendente is None:
                session.clear()
                return redirect(url_for("login"))

            return render_template(
                "solicitar_exclusao_conta.html",
                pendente=pendente if pendente["protocolo"] else None,
            )

        usuario = conn.execute("""
            SELECT email, senha FROM public.usuarios WHERE id = ? FOR SHARE
        """, (usuario_id,)).fetchone()
        if usuario is None:
            session.clear()
            return redirect(url_for("login"), code=303)

        senhas = request.form.getlist("senha_atual")
        try:
            senha_valida = (
                len(senhas) == 1 and bool(senhas[0])
                and check_password_hash(usuario["senha"], senhas[0])
            )
        except ValueError:
            senha_valida = False

        if not senha_valida:
            flash("Confira sua senha atual para enviar a solicitação.", "erro")
            return redirect(url_for("solicitar_exclusao_conta"), code=303)

        solicitacao = conn.execute("""
            INSERT INTO public.solicitacoes_exclusao_conta (protocolo, usuario_id)
            VALUES (?, ?)
            ON CONFLICT (usuario_id) WHERE encerrado_em IS NULL DO NOTHING
            RETURNING protocolo, prazo_em
        """, (uuid4(), usuario_id)).fetchone()
        conn.commit()

        if solicitacao is None:
            flash("Sua conta já tem uma solicitação em análise.", "erro")
            return redirect(url_for("solicitar_exclusao_conta"), code=303)

        protocolo = solicitacao["protocolo"]
        prazo = solicitacao["prazo_em"].strftime("%d/%m/%Y")
        try:
            resposta = resend.Emails.send({
                "from": "Preparaí <noreply@usepreparai.com.br>",
                "reply_to": "contato@usepreparai.com.br",
                "to": [usuario["email"]],
                "subject": "Preparaí — Solicitação de exclusão de conta recebida",
                "text": (
                    "Recebemos sua solicitação de exclusão de conta.\n\n"
                    f"Protocolo: {protocolo}\n"
                    f"Prazo operacional para análise: {prazo} (15 dias corridos).\n\n"
                    "A análise é manual. A solicitação não cancela nem reembolsa "
                    "automaticamente um plano contratado. Para acompanhar seu pedido "
                    "ou tratar de cancelamento ou reembolso, escreva para "
                    "contato@usepreparai.com.br e informe o protocolo."
                ),
            })
            if not resposta.get("id"):
                raise RuntimeError("Resposta de envio sem identificador")

            conn.execute("""
                UPDATE public.solicitacoes_exclusao_conta
                SET confirmacao_enviada_em = statement_timestamp()
                WHERE protocolo = ? AND usuario_id = ?
            """, (protocolo, usuario_id))
            conn.commit()
        except Exception:
            registrar_evento(logger, "exclusao_confirmacao_nao_registrada", nivel=logging.WARNING)
            flash("Solicitação registrada. Não foi possível confirmar o envio do e-mail.", "erro")
        else:
            flash("Solicitação registrada e e-mail encaminhado.", "sucesso")
    finally:
        conn.close()

    return redirect(url_for("solicitar_exclusao_conta"), code=303)


@app.route("/atualizar-conta", methods=["POST"])
def atualizar_conta():
    if not usuario_logado():
        return redirect(url_for("login"))

    nome = request.form.get("nome", "").strip()
    email = normalizar_email(request.form.get("email", ""))
    if not nome or not email:
        flash("Informe o nome e um e-mail válido.", "erro")
        return redirect(url_for("minha_conta"), code=303)

    conn = get_db_connection()
    segredo = None
    try:
        usuario = usuario_bloqueado(conn, g.usuario_auth["id"])
        if not usuario or not sessao_ativa(conn, usuario["id"], session.get("segredo_sessao")):
            return redirect(url_for("login"), code=303)
        if email != usuario["email"].lower():
            if not senha_confere(usuario["senha"], request.form.get("senha_email", "")):
                flash("Confirme a senha atual para solicitar a troca de e-mail.", "erro")
                return redirect(url_for("minha_conta"), code=303)
            if conn.execute("""
                SELECT 1 FROM public.usuarios WHERE lower(email) = ? AND id <> ?
            """, (email, usuario["id"])).fetchone():
                flash("Este e-mail não está disponível.", "erro")
                return redirect(url_for("minha_conta"), code=303)
            if conn.execute("""
                SELECT 1 FROM public.tokens_auth
                WHERE usuario_id = ? AND finalidade = 'alterar_email' AND email_destino = ?
                  AND usado_em IS NULL AND invalidado_em IS NULL AND expira_em > statement_timestamp()
            """, (usuario["id"], email)).fetchone():
                flash("Já existe uma confirmação pendente para este endereço.", "sucesso")
                return redirect(url_for("minha_conta"), code=303)
            conn.execute("""
                UPDATE public.tokens_auth SET invalidado_em = statement_timestamp()
                WHERE usuario_id = ? AND finalidade = 'alterar_email'
                  AND usado_em IS NULL AND invalidado_em IS NULL
            """, (usuario["id"],))
            segredo = gerar_token(conn, usuario, "alterar_email", 30, email)

        conn.execute("UPDATE public.usuarios SET nome = ? WHERE id = ?", (nome, usuario["id"]))
        conn.commit()
    finally:
        conn.close()

    session["usuario_nome"] = nome
    if segredo is None:
        flash("Dados atualizados com sucesso!", "sucesso")
    elif enviar_link_auth(email, "Preparaí — Confirme a troca de e-mail",
                          "confirmar_alteracao_email", segredo, 30):
        flash("Confirme a troca pelo link enviado ao novo endereço.", "sucesso")
    else:
        conn = get_db_connection()
        try:
            conn.execute("""
                UPDATE public.tokens_auth SET invalidado_em = statement_timestamp()
                WHERE segredo_hash = ? AND usado_em IS NULL AND invalidado_em IS NULL
            """, (hash_segredo(segredo),))
            conn.commit()
        finally:
            conn.close()
        flash("Não foi possível enviar a confirmação. Tente novamente.", "erro")
    return redirect(url_for("minha_conta"), code=303)


@app.route("/confirmar-alteracao-email", methods=["GET", "POST"])
def confirmar_alteracao_email():
    titulo = "Confirmar troca de e-mail"
    if request.method == "GET":
        return renderizar_token(titulo)
    if not usuario_logado():
        return renderizar_token(titulo, erro="Entre na conta e abra novamente o link recebido."), 401

    segredo = request.form.get("token", "")
    conn = get_db_connection()
    try:
        usuario, token = consumir_token(
            conn, segredo, "alterar_email", g.usuario_auth["id"], session.get("segredo_sessao"),
        )
        if not usuario:
            return renderizar_token(titulo, erro="Este link é inválido ou expirou."), 400
        conn.execute("""
            UPDATE public.usuarios SET email = ?, email_verificado_em = statement_timestamp(),
                senha_versao = senha_versao + 1 WHERE id = ?
        """, (token["email_destino"], usuario["id"]))
        conn.execute("""
            UPDATE public.tokens_auth SET notificacao_anterior_destino = ?
            WHERE segredo_hash = ?
        """, (usuario["email"], hash_segredo(segredo)))
        revogar_credenciais(conn, usuario["id"])
        conn.commit()
    except UniqueViolation:
        conn.rollback()
        return renderizar_token(titulo, erro="O novo e-mail não está mais disponível."), 409
    finally:
        conn.close()

    if enviar_email_auth(
        usuario["email"], "Preparaí — E-mail da conta alterado",
        "O endereço de acesso da sua conta foi alterado. Se você não reconhece esta "
        "mudança, fale com contato@usepreparai.com.br.",
    ):
        try:
            conn = get_db_connection()
            try:
                conn.execute("""
                    UPDATE public.tokens_auth
                    SET notificacao_anterior_enviada_em = statement_timestamp()
                    WHERE segredo_hash = ?
                """, (hash_segredo(segredo),))
                conn.commit()
            finally:
                conn.close()
        except Exception:
            registrar_evento(logger, "alerta_de_seguranca_nao_registrado", nivel=logging.WARNING)
    session.clear()
    flash("E-mail alterado. Entre com o novo endereço.", "sucesso")
    return redirect(url_for("login"), code=303)


@app.route("/alterar-senha", methods=["POST"])
def alterar_senha():
    if not usuario_logado():
        return redirect(url_for("login"))

    atual = request.form.get("senha_atual", "")
    nova = request.form.get("nova_senha", "")
    valida, erro = validar_senha(nova)
    if not atual or not valida or nova != request.form.get("confirmar_senha"):
        flash(erro or "Confira a senha atual e a confirmação da nova senha.", "erro")
        return redirect(url_for("minha_conta"), code=303)

    conn = get_db_connection()
    try:
        usuario = usuario_bloqueado(conn, g.usuario_auth["id"])
        if not usuario or not sessao_ativa(conn, usuario["id"], session.get("segredo_sessao")):
            return redirect(url_for("login"), code=303)
        if not senha_confere(usuario["senha"], atual):
            flash("A senha atual está incorreta.", "erro")
            return redirect(url_for("minha_conta"), code=303)
        conn.execute("""
            UPDATE public.usuarios SET senha = ?, senha_versao = senha_versao + 1
            WHERE id = ?
        """, (generate_password_hash(nova), usuario["id"]))
        revogar_credenciais(conn, usuario["id"])
        conn.commit()
    finally:
        conn.close()

    session.clear()
    flash("Senha alterada. Entre novamente.", "sucesso")
    return redirect(url_for("login"), code=303)

# Todas as rotas e filtros precisam estar registrados ANTES de iniciar o servidor.
# Todas as rotas e filtros precisam estar registrados ANTES de iniciar o servidor.
if __name__ == "__main__":
    debug_ativo = (
        not EM_PRODUCAO
        and os.getenv("FLASK_DEBUG", "0") == "1"
    )

    app.run(
        debug=debug_ativo, use_debugger=False, request_handler=AcessoLocalSemDados,
    )
