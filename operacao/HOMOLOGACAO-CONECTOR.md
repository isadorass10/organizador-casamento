# Conector de homologação

Esta imagem é exclusiva do serviço `preparai-homologacao` em `testes-asaas`. O supervisor valida os IDs do Railway antes de iniciar qualquer processo. O Dockerfile usa a raiz do repositório como contexto. O arquivo de exclusões específico impede o envio de `.env`, dumps, bases locais, certificado local e fotos legadas ao build. O processo roda sem privilégios de root.

```powershell
pwsh -NoProfile -File operacao/validar-imagem-homologacao.ps1
```

O build é local. Um primeiro deploy, a ativação de uma rota e a publicação DNS têm autorizações próprias.

| Componente | Endereço | Finalidade |
|---|---|---|
| Waitress | `127.0.0.1:8081` | Origem privada no namespace do contêiner. |
| Métricas do cloudflared | `127.0.0.1:20241` | O supervisor consulta `/ready`. |
| Sonda do Railway | `[::]:$PORT`, com IPv4 e IPv6 | Somente `GET /_railway/ready`. Resposta vazia 200 ou 503, sem proxy para o WSGI. |

Antes do primeiro deploy, usar `operacao/railway-homologacao.json` como manifesto para atualizar o serviço por API, após reconfirmar os IDs e que o serviço está sem implantação. O manifesto contém a localização do Dockerfile, o comando do supervisor, o healthcheck `/_railway/ready` com 180 segundos e os limites aprovados. A sonda verifica o WSGI e a conexão do conector com o Cloudflare. Ela não consulta PostgreSQL ou Redis. O supervisor termina os dois processos se um deles sair.

O conector lê `TUNNEL_TOKEN` selado do ambiente. Esse valor não é repassado ao WSGI. O ambiente do conector não recebe a credencial do banco. Configure a rota futura para `http://127.0.0.1:8081`, preservando o hostname exato, com **Protect with Access** e o AUD da aplicação de homologação. A origem aceita somente esse host e conexões loopback. Ela usa o endereço canônico da borda em `CF-Connecting-IP` e descarta `Forwarded` e `X-Forwarded-*`. O requisito de HTTPS no edge e a validação do token pelo conector precisam ser verificados antes de abrir a rota.

O wrapper desabilita o envio pelo SDK Resend e força as flags do Asaas para desligado na imagem de homologação. Ele aplica `no-store` e `noindex, nofollow` a todo o hostname, entrega `Disallow: /` em `/robots.txt` e responde 404 para `/sitemap.xml`. Ainda é necessário configurar o bypass de cache no Cloudflare para o hostname inteiro quando autorizado.

## Critérios do primeiro deploy autorizado

1. Configurar `HOMOLOGACAO_DB_CA_PEM` exclusivamente com o certificado público já validado de `Postgres-KfbE`. O supervisor confere o SHA-256, cria um arquivo temporário no contêiner e entrega seu caminho ao WSGI por `DB_SSLROOTCERT`, com `verify-full`. Conferir Redis, identidade, esquema e permissões em verificações separadas.
2. Manter uma réplica e aplicar os limites aprovados de **0,384 GB de RAM e 0,25 vCPU**. Validar folga durante inicialização, recarga do conector e carga representativa. Conferir reinícios, memória e latência.
3. Sem rota publicada, confirmar que o Railway recebe 200 da sonda e que outro serviço de testes não alcança as portas 8081 e 20241. Confirmar que a porta da sonda não encaminha requisições.
4. Com autorização para a rota e o DNS, validar negação anônima, MFA, ausência de origem pública alternativa, rejeição de cabeçalhos encaminhados forjados, cache e indexação. Diante de falha, desativar apenas a rota de homologação.

## Banco antes da publicação

A baseline de homologação foi conferida até a 008. As migrations 009 a 013 fazem parte do esquema exigido pela candidata. Não repetir a 008. Antes de rodar as migrations no Railway, confirmar a procedência autorizada dos dados, obter um backup atualizado e ensaiar a restauração em destino isolado, sem substituir o volume original. A listagem de backups do volume Railway, conferida em 04/12/2026, estava vazia. Verificar se existe outro backup administrado e exigir evidência de restauração antes de considerar esse requisito aprovado.

Em uma única janela autorizada, seguir a ordem e os pontos de parada de [PUBLICACAO-0.9.3.md](../PUBLICACAO-0.9.3.md). Executar cada preflight somente leitura na posição indicada e aplicar 009 → 010 → 011 → 012 → 013 com papel administrativo. Conferir os fusos históricos necessários para a retenção e as colisões de e-mail da 012 sem exportar valores. Após cada etapa, validar o catálogo e aplicar apenas as concessões previstas para o papel dedicado nas migrations 009, 010 e 012. O papel da aplicação permanece sem permissões de DDL e sem concessões de retenção. Rever `EXECUTE` efetivo de `PUBLIC` após a 011 antes de aprovar os privilégios finais.

Teste local com as dependências da candidata:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_homologacao_runtime.py -v
```
