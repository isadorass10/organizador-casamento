param([switch]$IncluirExclusao, [switch]$IncluirRetencao, [switch]$IncluirSeguranca,
      [switch]$IncluirPrivacidade, [switch]$IncluirInfra, [switch]$IncluirIntegridade)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$pg = 'C:/Program Files/PostgreSQL/18/bin'
$cluster = Join-Path $env:TEMP ('preparai-aceites-' + [guid]::NewGuid())
$started = $false
Push-Location (Join-Path $PSScriptRoot '..')
try {
    & "$pg/initdb.exe" -D $cluster -U preparai_aceites -A trust --locale=C --encoding=UTF8 --no-sync
    Set-Content (Join-Path $cluster 'pg_hba.conf') 'host all all 127.0.0.1/32 trust'
    Add-Content (Join-Path $cluster 'postgresql.conf') @("listen_addresses = '127.0.0.1'", 'port = 56489')
    & "$pg/pg_ctl.exe" -D $cluster -l (Join-Path $cluster 'server.log') -w start
    $started = $true
    & "$pg/createdb.exe" -w -h 127.0.0.1 -p 56489 -U preparai_aceites preparai_aceites
    & "$pg/psql.exe" -X -w -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -p 56489 -U preparai_aceites -d preparai_aceites -f preparai_schema.sql
    $psqlArgs = @('-X', '-w', '-q', '-v', 'ON_ERROR_STOP=1', '-h', '127.0.0.1',
        '-p', '56489', '-U', 'preparai_aceites', '-d', 'preparai_aceites')
    & "$pg/psql.exe" @psqlArgs -f migrations/008_integridade_pagamentos_categorias.sql
    & "$pg/psql.exe" @psqlArgs -f migrations/preflight-009-readonly.sql
    $env:PREPARAI_ACEITES_FIXTURE = '56489'
    & .venv/Scripts/python.exe -B -m tests.aceites_termos_local --preparar-baseline
    & "$pg/psql.exe" @psqlArgs -f migrations/preflight-010-readonly.sql
    & "$pg/psql.exe" @psqlArgs -f migrations/010_solicitacoes_exclusao_conta.sql
    & "$pg/psql.exe" @psqlArgs -f migrations/preflight-011-readonly.sql
    & "$pg/psql.exe" @psqlArgs -f migrations/011_controle_retencao.sql
    & "$pg/psql.exe" @psqlArgs -f migrations/preflight-012-readonly.sql
    & "$pg/psql.exe" @psqlArgs -f migrations/012_seguranca_autenticacao.sql
    if ($IncluirIntegridade) {
        & "$pg/psql.exe" @psqlArgs -f migrations/preflight-013-readonly.sql
        & .venv/Scripts/python.exe -B -m tests.integridade_regressao_local --migrar
    }
    & .venv/Scripts/python.exe -B -m tests.aceites_termos_local
    $validarInfra = $IncluirInfra -or $IncluirIntegridade
    $validarPrivacidade = $IncluirPrivacidade -or $validarInfra
    if ($IncluirExclusao -or $IncluirRetencao -or $IncluirSeguranca -or $validarPrivacidade) {
        & .venv/Scripts/python.exe -B -m tests.solicitacoes_exclusao_local
    }
    if ($IncluirRetencao -or $IncluirSeguranca -or $validarPrivacidade) {
        & "$pg/psql.exe" @psqlArgs -f retencao_dry_run.sql
        & .venv/Scripts/python.exe -B -m tests.retencao_local
    }
    if ($IncluirSeguranca -or $validarPrivacidade) {
        & .venv/Scripts/python.exe -B -m tests.seguranca_auth_local
    }
    if ($validarPrivacidade) {
        & .venv/Scripts/python.exe -B -m tests.privacidade_arquivos_local
    }
    if ($validarInfra) {
        & .venv/Scripts/python.exe -B -m tests.infra_seguranca_local
    }
    if ($IncluirIntegridade) {
        & .venv/Scripts/python.exe -B -m tests.integridade_regressao_local
    }
} finally {
    if ($started) {
        & "$pg/pg_ctl.exe" -D $cluster -m fast -w stop
    }
    Pop-Location
    if (Test-Path -LiteralPath $cluster) {
        $resolvedCluster = (Resolve-Path -LiteralPath $cluster).Path
        $resolvedTemp = (Resolve-Path -LiteralPath $env:TEMP).Path
        if ((Split-Path -Parent $resolvedCluster) -eq $resolvedTemp -and
            (Split-Path -Leaf $resolvedCluster) -match '^preparai-aceites-[0-9a-f-]{36}$') {
            Remove-Item -LiteralPath $resolvedCluster -Recurse -Force
        }
    }
}
