BEGIN READ ONLY;

DO $preflight$
BEGIN
    IF to_regclass('public.sessoes_auth') IS NOT NULL
       OR to_regclass('public.tokens_auth') IS NOT NULL
       OR EXISTS (
           SELECT 1 FROM information_schema.columns
           WHERE table_schema = 'public' AND table_name = 'usuarios'
             AND column_name = 'email_verificado_em'
       ) THEN
        RAISE EXCEPTION '012: objetos de autenticação já presentes; confira o histórico';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'usuarios'
          AND column_name = 'senha_versao' AND data_type = 'integer' AND is_nullable = 'NO'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass('public.assinaturas')
          AND conname = 'assinaturas_pagamento_usuario_plano_fk' AND convalidated
    ) OR to_regclass('public.aceites_termos') IS NULL
       OR to_regclass('public.solicitacoes_exclusao_conta') IS NULL
       OR to_regclass('public.retencao_aviso_tentativas') IS NULL THEN
        RAISE EXCEPTION '012: confira a baseline histórica e as migrations 008 a 011';
    END IF;

    IF EXISTS (SELECT 1 FROM public.usuarios GROUP BY lower(email) HAVING count(*) > 1) THEN
        RAISE EXCEPTION '012: existem endereços duplicados sem distinção de maiúsculas; tratar manualmente';
    END IF;

    IF to_regclass('public.idx_usuarios_email_unico') IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM pg_index
        WHERE indexrelid = to_regclass('public.idx_usuarios_email_unico')
          AND indrelid = 'public.usuarios'::regclass AND indisunique AND indisvalid
          AND indpred IS NULL AND indnatts = 1 AND pg_get_expr(indexprs, indrelid) = 'lower(email)'
    ) THEN
        RAISE EXCEPTION '012: índice de e-mail existente diverge da definição esperada';
    END IF;
END
$preflight$;

SELECT 'Baseline compatível com a 012' AS resultado;
ROLLBACK;
