BEGIN READ ONLY;

DO $preflight$
BEGIN
    IF to_regclass('public.retencao_avisos') IS NOT NULL
       OR to_regclass('public.retencao_aviso_tentativas') IS NOT NULL
       OR to_regprocedure('public.classificar_retencao(timestamptz,text,text,integer)') IS NOT NULL THEN
        RAISE EXCEPTION '011: objetos de retenção já existem; confira o histórico';
    END IF;

    IF (
        SELECT count(*) FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'assinaturas'
          AND column_name IN ('inicio_em', 'fim_em')
          AND data_type = 'timestamp without time zone'
    ) <> 2 OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('public.assinaturas')
          AND conname = 'assinaturas_pagamento_usuario_plano_fk' AND convalidated
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('public.aceites_termos')
          AND conname = 'aceites_termos_usuario_versao_uk' AND convalidated
    ) OR to_regclass('public.solicitacoes_exclusao_conta') IS NULL
       OR NOT EXISTS (
        SELECT 1 FROM pg_index
        WHERE indexrelid = to_regclass('public.solicitacoes_exclusao_conta_pendente_uk')
          AND indrelid = to_regclass('public.solicitacoes_exclusao_conta')
          AND indisunique AND indisvalid AND indpred IS NOT NULL
    ) THEN
        RAISE EXCEPTION '011: confira a baseline das migrations 008, 009 e 010 e os tipos históricos';
    END IF;
END
$preflight$;

SELECT 'Baseline compatível com a 011; a origem dos fusos ainda exige validação operacional' AS resultado;
ROLLBACK;
