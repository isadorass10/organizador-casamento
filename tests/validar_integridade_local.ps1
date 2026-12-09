$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$pg = 'C:/Program Files/PostgreSQL/18/bin'
$cluster = Join-Path $env:TEMP ('preparai-fixture-' + [guid]::NewGuid())
$started = $false
Push-Location (Join-Path $PSScriptRoot '..')
try {
    & "$pg/initdb.exe" -D $cluster -U preparai_fixture -A trust --locale=C --encoding=UTF8 --no-sync
    Set-Content (Join-Path $cluster 'pg_hba.conf') 'host all all 127.0.0.1/32 trust'
    Add-Content (Join-Path $cluster 'postgresql.conf') @("listen_addresses = '127.0.0.1'", 'port = 56483')
    & "$pg/pg_ctl.exe" -D $cluster -l (Join-Path $cluster 'server.log') -w start
    $started = $true
    & "$pg/createdb.exe" -w -h 127.0.0.1 -p 56483 -U preparai_fixture preparai_fixture
    & "$pg/psql.exe" -X -w -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -p 56483 -U preparai_fixture -d preparai_fixture -f preparai_schema.sql
    & .venv/Scripts/python.exe -B -m tests.integridade_pagamentos_local
} finally {
    if ($started) {
        & "$pg/pg_ctl.exe" -D $cluster -m fast -w stop
    }
    Pop-Location
    if (Test-Path -LiteralPath $cluster) {
        $resolvido = (Resolve-Path -LiteralPath $cluster).Path
        $temporario = (Resolve-Path -LiteralPath $env:TEMP).Path
        if ((Split-Path -Parent $resolvido) -eq $temporario -and
            (Split-Path -Leaf $resolvido) -match '^preparai-fixture-[0-9a-f-]{36}$') {
            Remove-Item -LiteralPath $resolvido -Recurse -Force
        }
    }
}
