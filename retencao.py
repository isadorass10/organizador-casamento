"""Prepara avisos localmente, sem integração de e-mail ou exclusão."""
import argparse
import json
import logging
import os

from database import conectar_postgres
from privacidade_operacional import registrar_evento


LIMITE_TENTATIVAS = 3


class ArgumentosRetencao(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Argumentos inválidos. Consulte --help.\n")


def montar_aviso(email, data_prevista):
    email = email.strip()
    local, separador, dominio = email.partition("@")
    if not separador or not local or not dominio or "@" in dominio or any(c.isspace() for c in email):
        return None

    return {
        "destinatario": email,
        "assunto": "Preparaí — Aviso de retenção dos dados da conta",
        "texto": (
            "Seu acesso ao Preparaí expirou. A exclusão dos dados da conta "
            f"está prevista para ocorrer a partir de {data_prevista:%d/%m/%Y às %H:%M} "
            "(horário de Brasília), "
            "sujeita à revisão e à conservação de dados exigida pela legislação aplicável. "
            "Se você renovar o plano, o processo de retenção por vencimento será interrompido. "
            "Para exercer seus direitos ou esclarecer dúvidas, escreva para contato@usepreparai.com.br."
        ),
    }


def preparar_aviso(conn, usuario_id, fuso_trial=None, fuso_pago=None):
    """Revalida uma conta e registra a tentativa, sem enviar o conteúdo."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(11001, %s)", (usuario_id,))
        conn.execute("SELECT id FROM public.usuarios WHERE id = %s FOR UPDATE", (usuario_id,))
        agora = conn.execute("SELECT clock_timestamp() AS agora").fetchone()["agora"]
        return _preparar(conn, usuario_id, fuso_trial, fuso_pago, agora)


def _preparar(conn, usuario_id, fuso_trial, fuso_pago, agora):
    conta = conn.execute("""
        SELECT r.*, u.email
        FROM public.classificar_retencao(%s, %s, %s, %s) r
        JOIN public.usuarios u ON u.id = r.usuario_id
    """, (agora, fuso_trial, fuso_pago, usuario_id)).fetchone()
    if conta is None:
        return {"situacao": "conta_inexistente"}
    if conta["situacao"] != "elegivel":
        return {"situacao": conta["situacao"]}
    if agora < conta["aviso_desde_em"]:
        return {"situacao": "fora_da_janela"}

    ciclo = (
        usuario_id, conta["assinatura_recente_id"], conta["ultimo_vencimento_em"],
        conta["retencao_minima_em"],
    )
    aviso = conn.execute("""
        INSERT INTO public.retencao_avisos (
            usuario_id, assinatura_recente_id, ultimo_vencimento_em, retencao_minima_em
        )
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (usuario_id, assinatura_recente_id)
        DO NOTHING
        RETURNING id
    """, ciclo).fetchone()
    if aviso is None:
        aviso = conn.execute("""
            SELECT id, ultimo_vencimento_em, retencao_minima_em
            FROM public.retencao_avisos
            WHERE usuario_id = %s AND assinatura_recente_id = %s
        """, ciclo[:2]).fetchone()
        if (
            aviso["ultimo_vencimento_em"], aviso["retencao_minima_em"]
        ) != ciclo[2:]:
            return {"situacao": "revisao_ciclo", "aviso_id": aviso["id"]}

    aviso_id = aviso["id"]
    ultima = conn.execute("""
        SELECT numero, resultado
        FROM public.retencao_aviso_tentativas
        WHERE aviso_id = %s ORDER BY numero DESC LIMIT 1
    """, (aviso_id,)).fetchone()
    if ultima and ultima["resultado"] == "preparado":
        return {"situacao": "ja_preparado", "aviso_id": aviso_id}
    if ultima and ultima["numero"] >= LIMITE_TENTATIVAS:
        return {"situacao": "limite_de_tentativas", "aviso_id": aviso_id}

    numero = ultima["numero"] + 1 if ultima else 1
    previsao = conta["exclusao_prevista_em"]
    data_prevista = conn.execute("""
        SELECT %s::timestamptz AT TIME ZONE 'America/Sao_Paulo' AS data
    """, (previsao,)).fetchone()["data"]
    try:
        mensagem = montar_aviso(conta["email"], data_prevista)
    except Exception:
        mensagem = None
        motivo = "erro_preparacao"
    else:
        motivo = None if mensagem else "destinatario_invalido"

    resultado = "preparado" if mensagem else "falhou"
    conn.execute("""
        INSERT INTO public.retencao_aviso_tentativas (
            aviso_id, numero, tentado_em, exclusao_prevista_em, resultado, motivo_falha,
            fuso_trial, fuso_pago
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    """, (aviso_id, numero, agora, previsao, resultado, motivo, fuso_trial, fuso_pago))
    resposta = {"situacao": resultado, "aviso_id": aviso_id, "tentativa": numero}
    if mensagem:
        resposta["mensagem"] = mensagem
    else:
        resposta["motivo"] = motivo
    return resposta


def main():
    parser = ArgumentosRetencao(description=__doc__)
    parser.add_argument("usuario_id", type=int, help="Conta a revalidar e preparar")
    parser.add_argument("--fuso-trial", help="Fuso IANA histórico validado para trials")
    parser.add_argument("--fuso-pago", help="Fuso IANA histórico validado para planos pagos")
    args = parser.parse_args()
    dsn = os.environ.get("PREPARAI_RETENCAO_DSN")
    if not dsn:
        parser.exit(2, "Defina PREPARAI_RETENCAO_DSN para um banco autorizado.\n")
    try:
        with conectar_postgres(dsn) as conn:
            resultado = preparar_aviso(conn, args.usuario_id, args.fuso_trial, args.fuso_pago)
    except Exception as erro:
        registrar_evento(logging.getLogger(__name__), "retencao_preparacao_falhou", erro=erro)
        raise SystemExit(1) from None
    # A mensagem permanece disponível apenas ao chamador em memória.
    campos = ("situacao", "aviso_id", "tentativa", "motivo")
    print(json.dumps({campo: resultado[campo] for campo in campos if campo in resultado},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
