\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path = public, pg_catalog;
SET LOCAL row_security = off;
SET LOCAL lock_timeout = '5s';

WITH catalogo AS (
    SELECT
        current_setting('server_version_num')::integer >= 150000 AS versao_ok,
        has_schema_privilege('public', 'USAGE') AS acesso_public,
        NOT EXISTS (
            SELECT 1 FROM pg_attribute
            WHERE attrelid = 'public.pagamentos'::regclass
              AND attnum > 0 AND NOT attisdropped
              AND attname IN ('criado_em', 'confirmado_em')
        ) AS timestamps_ausentes,
        EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'public.assinaturas'::regclass
              AND conname = 'assinaturas_pagamento_id_fkey' AND convalidated
              AND pg_get_constraintdef(oid) =
                  'FOREIGN KEY (pagamento_id) REFERENCES pagamentos(id)'
        ) AS fk_assinaturas_ok,
        EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'public.fornecedores'::regclass
              AND conname = 'fornecedores_categoria_id_fkey' AND convalidated
              AND pg_get_constraintdef(oid) =
                  'FOREIGN KEY (categoria_id) REFERENCES categorias_fornecedor(id) ON DELETE SET NULL'
        ) AS fk_fornecedores_ok,
        EXISTS (
            SELECT 1 FROM pg_index
            WHERE indexrelid = to_regclass('public.idx_assinaturas_pagamento_id')
              AND indrelid = 'public.assinaturas'::regclass AND indisvalid
              AND pg_get_indexdef(indexrelid) =
                  'CREATE UNIQUE INDEX idx_assinaturas_pagamento_id ON public.assinaturas USING btree (pagamento_id) WHERE (pagamento_id IS NOT NULL)'
        ) AS indice_parcial_ok,
        NOT EXISTS (
            SELECT 1 FROM pg_class
            WHERE relnamespace = 'public'::regnamespace
              AND relname IN (
                  'pagamentos_asaas_payment_id_uk', 'pagamentos_external_reference_uk',
                  'pagamentos_id_usuario_plano_uk', 'categorias_fornecedor_id_usuario_uk'
              )
        ) AND NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE (conrelid, conname) IN (
                ('public.pagamentos'::regclass, 'pagamentos_asaas_payment_id_uk'),
                ('public.pagamentos'::regclass, 'pagamentos_external_reference_uk'),
                ('public.pagamentos'::regclass, 'pagamentos_id_usuario_plano_uk'),
                ('public.categorias_fornecedor'::regclass, 'categorias_fornecedor_id_usuario_uk'),
                ('public.assinaturas'::regclass, 'assinaturas_pagamento_usuario_plano_fk'),
                ('public.fornecedores'::regclass, 'fornecedores_categoria_usuario_fk')
            )
        ) AS nomes_novos_livres
), permissoes AS (
    SELECT bool_and(pg_has_role(c.relowner, 'USAGE') OR r.rolsuper) AS alter_ok,
           bool_and(has_table_privilege(c.oid, 'SELECT')) AS select_integral
    FROM pg_class c
    JOIN pg_roles r ON r.rolname = current_user
    WHERE c.oid IN (
        'public.pagamentos'::regclass, 'public.assinaturas'::regclass,
        'public.categorias_fornecedor'::regclass, 'public.fornecedores'::regclass
    )
), pagamentos AS (
    SELECT count(*) FILTER (WHERE usuario_id IS NULL) AS usuario_nulo,
           count(*) FILTER (WHERE plano IS NULL) AS plano_nulo,
           count(*) FILTER (WHERE valor IS NULL) AS valor_nulo,
           count(*) FILTER (WHERE NULLIF(btrim(asaas_payment_id), '') IS NULL) AS asaas_ausente,
           count(*) FILTER (WHERE NULLIF(btrim(external_reference), '') IS NULL) AS referencia_ausente,
           count(*) FILTER (WHERE NULLIF(btrim(status), '') IS NULL) AS status_ausente
    FROM public.pagamentos
), duplicatas AS (
    SELECT count(*) FILTER (WHERE grupo_asaas) AS grupos_asaas,
           count(*) FILTER (WHERE grupo_referencia) AS grupos_referencia
    FROM (
        SELECT GROUPING(asaas_payment_id) = 0 AS grupo_asaas,
               GROUPING(external_reference) = 0 AS grupo_referencia
        FROM public.pagamentos
        GROUP BY GROUPING SETS ((asaas_payment_id), (external_reference))
        HAVING count(*) > 1
    ) grupos
), vinculos AS (
    SELECT (
        SELECT count(*) FROM public.assinaturas a
        LEFT JOIN public.pagamentos p ON p.id = a.pagamento_id
        WHERE a.pagamento_id IS NOT NULL
          AND (p.id IS NULL OR a.usuario_id IS DISTINCT FROM p.usuario_id
               OR a.plano IS DISTINCT FROM p.plano)
    ) AS assinaturas_invalidas, (
        SELECT count(*) FROM public.fornecedores f
        LEFT JOIN public.categorias_fornecedor c ON c.id = f.categoria_id
        WHERE f.categoria_id IS NOT NULL
          AND (c.id IS NULL OR f.usuario_id IS DISTINCT FROM c.usuario_id)
    ) AS fornecedores_invalidos
)
SELECT jsonb_pretty(jsonb_build_object(
           'catalogo', to_jsonb(catalogo), 'permissoes', to_jsonb(permissoes),
           'pagamentos', to_jsonb(pagamentos), 'duplicatas', to_jsonb(duplicatas),
           'vinculos', to_jsonb(vinculos)
       )) AS relatorio,
       versao_ok AND acesso_public AND timestamps_ausentes AND fk_assinaturas_ok
       AND fk_fornecedores_ok AND indice_parcial_ok AND nomes_novos_livres
       AND alter_ok AND select_integral
       AND usuario_nulo = 0 AND plano_nulo = 0 AND valor_nulo = 0
       AND asaas_ausente = 0 AND referencia_ausente = 0 AND status_ausente = 0
       AND grupos_asaas = 0 AND grupos_referencia = 0
       AND assinaturas_invalidas = 0 AND fornecedores_invalidos = 0 AS aprovado
FROM catalogo, permissoes, pagamentos, duplicatas, vinculos
\gset
\echo :relatorio
\if :aprovado
ROLLBACK;
\else
DO $$ BEGIN RAISE EXCEPTION 'Preflight 008 reprovado. Consulte o relatório acima.'; END $$;
\endif
