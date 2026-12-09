BEGIN READ ONLY;

DO $preflight$
BEGIN
    IF to_regclass('public.sessoes_auth') IS NULL
       OR to_regclass('public.tokens_auth') IS NULL
       OR to_regclass('public.retencao_aviso_tentativas') IS NULL
       OR NOT EXISTS (
           SELECT 1 FROM pg_constraint
           WHERE conrelid = to_regclass('public.retencao_avisos')
             AND confrelid = to_regclass('public.assinaturas') AND convalidated
             AND conname = 'retencao_avisos_assinatura_recente_id_fkey'
       ) OR EXISTS (
           SELECT 1 FROM pg_constraint
           WHERE (conrelid = to_regclass('public.retencao_avisos')
                  AND conname = 'retencao_avisos_assinatura_titular_fk')
              OR (conrelid = to_regclass('public.assinaturas')
                  AND conname = 'assinaturas_id_usuario_uk')
       ) THEN
        RAISE EXCEPTION '013: confira a baseline 008 a 012 e o histórico de migrations';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.retencao_avisos a
        LEFT JOIN public.assinaturas s
          ON s.id = a.assinatura_recente_id AND s.usuario_id = a.usuario_id
        WHERE s.id IS NULL
    ) THEN
        RAISE EXCEPTION '013: há avisos sem assinatura do mesmo titular; faça a reconciliação manual';
    END IF;
END
$preflight$;

SELECT 'Baseline compatível com a 013' AS resultado;
ROLLBACK;
