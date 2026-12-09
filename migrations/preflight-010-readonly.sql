BEGIN READ ONLY;

DO $preflight$
BEGIN
    IF to_regclass('public.solicitacoes_exclusao_conta') IS NOT NULL
       OR to_regclass('public.solicitacoes_exclusao_conta_pendente_uk') IS NOT NULL THEN
        RAISE EXCEPTION '010: tabela ou índice já existe; conferir o histórico de migrations';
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
        RAISE EXCEPTION '010: chave primária public.usuarios(id integer) ausente';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('public.assinaturas')
          AND conname = 'assinaturas_pagamento_usuario_plano_fk' AND convalidated
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('public.fornecedores')
          AND conname = 'fornecedores_categoria_usuario_fk' AND convalidated
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('public.aceites_termos')
          AND conname = 'aceites_termos_usuario_versao_uk'
          AND contype = 'u' AND convalidated
    ) THEN
        RAISE EXCEPTION '010: conferir a aplicação integral das migrations 008 e 009';
    END IF;
END
$preflight$;

SELECT 'Baseline compatível com a 010' AS resultado;
ROLLBACK;
