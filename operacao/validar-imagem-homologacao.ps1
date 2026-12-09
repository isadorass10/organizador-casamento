$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (!(Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker indisponível. Execute este script em uma máquina com Docker e contêineres Linux.'
}
if ((docker info --format '{{.OSType}}') -ne 'linux') {
    throw 'O daemon do Docker precisa estar em modo Linux.'
}

Push-Location (Join-Path $PSScriptRoot '..')
try {
    $image = 'preparai-homologacao:local'
    docker build -f operacao/Dockerfile.homologacao -t $image .
    docker image inspect --format '{{.Os}} {{.Architecture}} {{.Config.User}} {{json .Config.Cmd}}' $image
    docker run --rm --network none --entrypoint cloudflared $image --version
    docker run --rm --network none --entrypoint python $image -m pip check
    $check = @'
import os
from pathlib import Path
from operacao.homologacao_runtime import ReadinessServer, Readiness
assert os.getuid() != 0
for path in (".env", ".git", "Postgres-KfbE-root.crt", "static/uploads",
             "static/comprovantes", "dados_producao.sql", "database.db"):
    assert not Path(path).exists(), path
with ReadinessServer(("::", 0), Readiness):
    pass
print("Imagem Linux: usuário, exclusões e bind da sonda conferidos.")
'@
    $check | docker run --rm -i --network none --entrypoint python $image -
} finally {
    Pop-Location
}
