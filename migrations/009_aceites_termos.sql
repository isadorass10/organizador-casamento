BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE public.aceites_termos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id integer NOT NULL REFERENCES public.usuarios (id),
    versao_termos text NOT NULL CHECK (btrim(versao_termos) <> ''),
    versao_privacidade text NOT NULL CHECK (btrim(versao_privacidade) <> ''),
    aceito_em timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT aceites_termos_usuario_versao_uk UNIQUE (usuario_id, versao_termos)
);

COMMIT;
