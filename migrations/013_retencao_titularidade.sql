BEGIN;
SET LOCAL lock_timeout = '5s';

LOCK TABLE public.assinaturas, public.retencao_avisos IN ACCESS EXCLUSIVE MODE;

DO $validacao$
BEGIN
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
$validacao$;

ALTER TABLE public.assinaturas
    ADD CONSTRAINT assinaturas_id_usuario_uk UNIQUE (id, usuario_id);

ALTER TABLE public.retencao_avisos
    ADD CONSTRAINT retencao_avisos_assinatura_titular_fk
    FOREIGN KEY (assinatura_recente_id, usuario_id)
    REFERENCES public.assinaturas (id, usuario_id);

ALTER TABLE public.retencao_avisos
    DROP CONSTRAINT retencao_avisos_assinatura_recente_id_fkey;

COMMIT;
