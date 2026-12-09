BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE public.usuarios ADD COLUMN email_verificado_em timestamptz;

CREATE UNIQUE INDEX IF NOT EXISTS idx_usuarios_email_unico
    ON public.usuarios (lower(email));

CREATE TABLE public.sessoes_auth (
    segredo_hash text PRIMARY KEY,
    usuario_id integer NOT NULL REFERENCES public.usuarios (id) ON DELETE CASCADE,
    criada_em timestamptz NOT NULL DEFAULT statement_timestamp(),
    expira_em timestamptz NOT NULL DEFAULT (statement_timestamp() + interval '8 hours'),
    revogada_em timestamptz
);

CREATE INDEX sessoes_auth_usuario_ativas_idx
    ON public.sessoes_auth (usuario_id) WHERE revogada_em IS NULL;

CREATE TABLE public.tokens_auth (
    segredo_hash text PRIMARY KEY,
    usuario_id integer NOT NULL REFERENCES public.usuarios (id) ON DELETE CASCADE,
    finalidade text NOT NULL CHECK (finalidade IN ('redefinir_senha', 'verificar_email', 'alterar_email')),
    versao_credencial integer NOT NULL,
    email_destino text,
    criado_em timestamptz NOT NULL DEFAULT statement_timestamp(),
    expira_em timestamptz NOT NULL,
    usado_em timestamptz,
    invalidado_em timestamptz,
    notificacao_anterior_destino text,
    notificacao_anterior_enviada_em timestamptz,
    CHECK ((finalidade = 'redefinir_senha') = (email_destino IS NULL))
);

CREATE INDEX tokens_auth_usuario_ativos_idx
    ON public.tokens_auth (usuario_id) WHERE usado_em IS NULL AND invalidado_em IS NULL;

CREATE UNIQUE INDEX tokens_auth_alteracao_pendente_uk
    ON public.tokens_auth (usuario_id)
    WHERE finalidade = 'alterar_email' AND usado_em IS NULL AND invalidado_em IS NULL;

COMMIT;
