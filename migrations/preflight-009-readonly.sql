BEGIN READ ONLY;

DO $preflight$
BEGIN
    IF to_regclass('public.aceites_termos') IS NOT NULL THEN
        RAISE EXCEPTION '009: aceites_termos já existe; conferir o histórico de migrations';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint AS chave
        JOIN pg_attribute AS coluna
          ON coluna.attrelid = chave.conrelid AND chave.conkey = ARRAY[coluna.attnum]
        WHERE chave.conrelid = to_regclass('public.usuarios')
          AND chave.contype = 'p' AND chave.convalidated
          AND coluna.attname = 'id' AND coluna.atttypid = 'integer'::regtype
    ) THEN
        RAISE EXCEPTION '009: chave primária public.usuarios(id integer) ausente';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('public.assinaturas')
          AND conname = 'assinaturas_pagamento_usuario_plano_fk' AND convalidated
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('public.fornecedores')
          AND conname = 'fornecedores_categoria_usuario_fk' AND convalidated
    ) THEN
        RAISE EXCEPTION '009: conferir a aplicação integral da 008 pela documentação e pelo histórico';
    END IF;
END
$preflight$;

SELECT 'Baseline compatível com a 009' AS resultado;
ROLLBACK;
