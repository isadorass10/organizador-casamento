BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE public.solicitacoes_exclusao_conta (
    protocolo uuid PRIMARY KEY,
    usuario_id integer REFERENCES public.usuarios (id) ON DELETE SET NULL,
    solicitado_em timestamptz NOT NULL DEFAULT statement_timestamp(),
    prazo_em date GENERATED ALWAYS AS (
        (solicitado_em AT TIME ZONE 'America/Sao_Paulo')::date + 15
    ) STORED,
    confirmacao_enviada_em timestamptz,
    encerrado_em timestamptz,
    CHECK (encerrado_em >= solicitado_em)
);

CREATE UNIQUE INDEX solicitacoes_exclusao_conta_pendente_uk
ON public.solicitacoes_exclusao_conta (usuario_id)
WHERE encerrado_em IS NULL;

COMMIT;
