-- Baseline auditada das tabelas em public. Aplicar com psql -v ON_ERROR_STOP=1.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, pg_catalog;

LOCK TABLE public.pagamentos, public.assinaturas,
    public.categorias_fornecedor, public.fornecedores IN ACCESS EXCLUSIVE MODE;

DO $preflight$
BEGIN
    IF current_setting('server_version_num')::integer < 150000 THEN
        RAISE EXCEPTION '008 requer PostgreSQL 15+ (SET NULL por coluna)';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'pagamentos'
          AND column_name IN ('criado_em', 'confirmado_em')
    ) THEN
        RAISE EXCEPTION '008: timestamps já existem; conferir histórico e schema antes de prosseguir';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.assinaturas'::regclass
          AND conname = 'assinaturas_pagamento_id_fkey'
          AND convalidated
          AND pg_get_constraintdef(oid) = 'FOREIGN KEY (pagamento_id) REFERENCES pagamentos(id)'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.fornecedores'::regclass
          AND conname = 'fornecedores_categoria_id_fkey'
          AND convalidated
          AND pg_get_constraintdef(oid) =
              'FOREIGN KEY (categoria_id) REFERENCES categorias_fornecedor(id) ON DELETE SET NULL'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_index
        WHERE indexrelid = to_regclass('public.idx_assinaturas_pagamento_id')
          AND indrelid = 'public.assinaturas'::regclass
          AND indisvalid
          AND pg_get_indexdef(indexrelid) =
              'CREATE UNIQUE INDEX idx_assinaturas_pagamento_id ON public.assinaturas USING btree (pagamento_id) WHERE (pagamento_id IS NOT NULL)'
    ) THEN
        RAISE EXCEPTION '008: FKs ou índice parcial divergem da baseline auditada';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.pagamentos
        WHERE usuario_id IS NULL OR plano IS NULL OR valor IS NULL
           OR NULLIF(btrim(asaas_payment_id), '') IS NULL
           OR NULLIF(btrim(external_reference), '') IS NULL
           OR NULLIF(btrim(status), '') IS NULL
    ) THEN
        RAISE EXCEPTION '008: pagamento com campos obrigatórios ausentes ou vazios';
    END IF;

    IF EXISTS (
        SELECT 1 FROM public.pagamentos GROUP BY asaas_payment_id HAVING count(*) > 1
    ) OR EXISTS (
        SELECT 1 FROM public.pagamentos GROUP BY external_reference HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION '008: IDs Asaas ou referências externas duplicados';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.assinaturas a
        LEFT JOIN public.pagamentos p ON p.id = a.pagamento_id
        WHERE a.pagamento_id IS NOT NULL
          AND (p.id IS NULL OR a.usuario_id IS DISTINCT FROM p.usuario_id
               OR a.plano IS DISTINCT FROM p.plano)
    ) THEN
        RAISE EXCEPTION '008: assinatura vinculada a pagamento de outro usuário ou plano';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.fornecedores f
        LEFT JOIN public.categorias_fornecedor c ON c.id = f.categoria_id
        WHERE f.categoria_id IS NOT NULL
          AND (c.id IS NULL OR f.usuario_id IS DISTINCT FROM c.usuario_id)
    ) THEN
        RAISE EXCEPTION '008: fornecedor vinculado a categoria de outro usuário';
    END IF;
END
$preflight$;

ALTER TABLE public.pagamentos
    ALTER COLUMN asaas_payment_id SET NOT NULL,
    ALTER COLUMN external_reference SET NOT NULL,
    ALTER COLUMN status SET NOT NULL,
    ADD CONSTRAINT pagamentos_asaas_payment_id_uk UNIQUE (asaas_payment_id),
    ADD CONSTRAINT pagamentos_external_reference_uk UNIQUE (external_reference),
    ADD CONSTRAINT pagamentos_id_usuario_plano_uk UNIQUE (id, usuario_id, plano),
    ADD COLUMN criado_em timestamptz,
    ADD COLUMN confirmado_em timestamptz;

-- Definir o default depois de adicionar a coluna preserva NULL no legado.
ALTER TABLE public.pagamentos
    ALTER COLUMN criado_em SET DEFAULT CURRENT_TIMESTAMP;

ALTER TABLE public.assinaturas
    DROP CONSTRAINT assinaturas_pagamento_id_fkey,
    ADD CONSTRAINT assinaturas_pagamento_usuario_plano_fk
        FOREIGN KEY (pagamento_id, usuario_id, plano)
        REFERENCES public.pagamentos (id, usuario_id, plano);

ALTER TABLE public.categorias_fornecedor
    ADD CONSTRAINT categorias_fornecedor_id_usuario_uk UNIQUE (id, usuario_id);

ALTER TABLE public.fornecedores
    DROP CONSTRAINT fornecedores_categoria_id_fkey,
    ADD CONSTRAINT fornecedores_categoria_usuario_fk
        FOREIGN KEY (categoria_id, usuario_id)
        REFERENCES public.categorias_fornecedor (id, usuario_id)
        ON DELETE SET NULL (categoria_id);

COMMIT;
