-- Requer a 011. Execute com psql -X -v ON_ERROR_STOP=1 na conexão autorizada.
-- Opcional: -v fuso_trial=... -v fuso_pago=... com fusos IANA validados.
\if :{?fuso_trial}
\else
\set fuso_trial ''
\endif
\if :{?fuso_pago}
\else
\set fuso_pago ''
\endif

BEGIN TRANSACTION READ ONLY;
SET LOCAL TIME ZONE 'UTC';

WITH referencia AS (
    SELECT statement_timestamp() AS agora
)
SELECT r.usuario_id, r.situacao, r.ultimo_vencimento_em, r.retencao_minima_em,
       r.aviso_desde_em, r.exclusao_prevista_em AS previsao_se_preparado_agora,
       COALESCE(r.aviso_desde_em <= ref.agora, false) AS janela_de_aviso_aberta,
       CASE WHEN a.id IS NOT NULL AND (
           a.ultimo_vencimento_em <> r.ultimo_vencimento_em
           OR a.retencao_minima_em <> r.retencao_minima_em
       ) THEN 'revisao_ciclo' ELSE tentativa.resultado END AS ultima_preparacao_do_ciclo,
       tentativa.numero AS numero_da_tentativa,
       tentativa.exclusao_prevista_em AS previsao_na_ultima_tentativa
FROM referencia ref
CROSS JOIN LATERAL public.classificar_retencao(
    ref.agora, nullif(:'fuso_trial', ''), nullif(:'fuso_pago', '')
) r
LEFT JOIN public.retencao_avisos a ON a.usuario_id = r.usuario_id
    AND a.assinatura_recente_id = r.assinatura_recente_id
LEFT JOIN LATERAL (
    SELECT t.resultado, t.numero, t.exclusao_prevista_em
    FROM public.retencao_aviso_tentativas t
    WHERE t.aviso_id = a.id ORDER BY t.numero DESC LIMIT 1
) tentativa ON true
ORDER BY r.usuario_id;

ROLLBACK;
