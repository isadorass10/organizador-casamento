BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE public.retencao_avisos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id integer NOT NULL REFERENCES public.usuarios (id),
    assinatura_recente_id integer NOT NULL REFERENCES public.assinaturas (id),
    ultimo_vencimento_em timestamptz NOT NULL,
    retencao_minima_em timestamptz NOT NULL,
    criado_em timestamptz NOT NULL DEFAULT statement_timestamp(),
    UNIQUE (usuario_id, assinatura_recente_id)
);

CREATE TABLE public.retencao_aviso_tentativas (
    aviso_id bigint NOT NULL REFERENCES public.retencao_avisos (id),
    numero smallint NOT NULL CHECK (numero BETWEEN 1 AND 3),
    tentado_em timestamptz NOT NULL,
    exclusao_prevista_em timestamptz NOT NULL,
    resultado text NOT NULL CHECK (resultado IN ('preparado', 'falhou')),
    motivo_falha text,
    fuso_trial text,
    fuso_pago text,
    PRIMARY KEY (aviso_id, numero),
    CHECK ((resultado = 'falhou') = (motivo_falha IS NOT NULL))
);

-- Os vencimentos legados são interpretados apenas para o cálculo. NULL indica
-- que a origem ainda não teve seu fuso validado. A função não altera o legado.
CREATE FUNCTION public.classificar_retencao(
    p_agora timestamptz, p_fuso_trial text, p_fuso_pago text,
    p_usuario_id integer DEFAULT NULL
)
RETURNS TABLE (
    usuario_id integer, situacao text, assinatura_recente_id integer,
    ultimo_vencimento_em timestamptz, retencao_minima_em timestamptz,
    aviso_desde_em timestamptz, exclusao_prevista_em timestamptz
)
LANGUAGE sql STABLE
SET search_path = pg_catalog, public
AS $funcao$
    WITH historico AS (
        SELECT a.usuario_id, a.id, a.plano, a.status, a.inicio_em, a.fim_em,
               a.fim_em AT TIME ZONE f.fuso AS vencimento,
               (a.inicio_em AT TIME ZONE f.fuso) > p_agora AS futura,
               CASE
                   WHEN a.plano = 'trial' AND a.status = 'trial'
                        AND a.pagamento_id IS NULL THEN 90
                   WHEN a.plano IN ('6_meses', '12_meses', '24_meses')
                        AND a.status = 'ativo' AND p.status IN ('CONFIRMED', 'RECEIVED') THEN 180
               END AS dias
        FROM public.assinaturas a
        LEFT JOIN public.pagamentos p ON (p.id, p.usuario_id, p.plano) =
                                        (a.pagamento_id, a.usuario_id, a.plano)
        CROSS JOIN LATERAL (
            SELECT CASE WHEN a.plano = 'trial' THEN p_fuso_trial
                        WHEN a.plano IN ('6_meses', '12_meses', '24_meses') THEN p_fuso_pago END
        ) f(fuso)
        WHERE p_usuario_id IS NULL OR a.usuario_id = p_usuario_id
    ), resumo AS (
        SELECT h.usuario_id,
               bool_or(h.plano = 'interno' AND h.status = 'ativo') AS interno,
               bool_or(h.status IN ('ativo', 'trial') AND (h.vencimento > p_agora OR h.futura)) AS vigente,
               bool_or(h.dias IS NULL OR h.inicio_em >= h.fim_em
                       OR NOT isfinite(h.inicio_em) OR NOT isfinite(h.fim_em)) AS inconsistente,
               bool_or(h.dias IS NOT NULL AND h.vencimento IS NULL) AS sem_fuso,
               (array_agg(h.id ORDER BY h.vencimento DESC NULLS LAST, h.id DESC))[1] AS assinatura_recente_id,
               max(h.vencimento) AS ultimo_vencimento_em,
               max(((h.vencimento AT TIME ZONE 'America/Sao_Paulo')
                     + make_interval(days => h.dias)) AT TIME ZONE 'America/Sao_Paulo') AS retencao_minima_em
        FROM historico h
        GROUP BY h.usuario_id
    ), classificacao AS (
        SELECT u.id AS usuario_id, r.assinatura_recente_id, r.ultimo_vencimento_em, r.retencao_minima_em,
               CASE
                   WHEN r.interno THEN 'interno_ativo'
                   WHEN EXISTS (
                       SELECT 1 FROM public.solicitacoes_exclusao_conta s
                       WHERE s.usuario_id = u.id AND s.encerrado_em IS NULL
                   ) THEN 'exclusao_manual_pendente'
                   WHEN r.vigente THEN 'vigente_ou_futura'
                   WHEN u.plano IS NOT NULL OR u.status_pagamento IS NOT NULL THEN 'revisao_legado'
                   WHEN EXISTS (
                       SELECT 1 FROM public.pagamentos p
                       WHERE p.usuario_id = u.id AND NOT EXISTS (
                           SELECT 1 FROM public.assinaturas a
                           WHERE (a.pagamento_id, a.usuario_id, a.plano) = (p.id, p.usuario_id, p.plano)
                             AND a.status = 'ativo' AND p.status IN ('CONFIRMED', 'RECEIVED')
                       )
                   ) THEN 'revisao_pagamento'
                   WHEN r.usuario_id IS NULL THEN 'sem_assinatura'
                   WHEN r.inconsistente THEN 'revisao_assinatura'
                   WHEN r.sem_fuso THEN 'fuso_nao_validado'
                   ELSE 'elegivel'
               END AS situacao
        FROM public.usuarios u LEFT JOIN resumo r ON r.usuario_id = u.id
        WHERE p_usuario_id IS NULL OR u.id = p_usuario_id
    )
    SELECT c.usuario_id, c.situacao,
           CASE WHEN c.situacao = 'elegivel' THEN c.assinatura_recente_id END,
           CASE WHEN c.situacao = 'elegivel' THEN c.ultimo_vencimento_em END,
           CASE WHEN c.situacao = 'elegivel' THEN c.retencao_minima_em END,
           CASE WHEN c.situacao = 'elegivel' THEN
               ((c.retencao_minima_em AT TIME ZONE 'America/Sao_Paulo')
                   - interval '30 days') AT TIME ZONE 'America/Sao_Paulo' END,
           CASE WHEN c.situacao = 'elegivel' THEN GREATEST(
               c.retencao_minima_em,
               ((p_agora AT TIME ZONE 'America/Sao_Paulo')
                   + interval '30 days') AT TIME ZONE 'America/Sao_Paulo'
           ) END
    FROM classificacao c;
$funcao$;

COMMIT;
