# Preparaí v0.9.3 · Plano operacional de publicação

**Estado:** v0.9.3 publicada em produção em 04/12/2026. A formalização no Git segue em preparação. As etapas operacionais abaixo registram o procedimento da janela e servem de referência para futuras intervenções autorizadas. Os exemplos usam PowerShell 7 e clientes PostgreSQL 18. Use `$PSNativeCommandUseErrorActionPreference = $true` e `$ErrorActionPreference = 'Stop'`. Use aliases de conexão controlados e mantenha credenciais fora do código, da linha de comando e dos registros.

## Registro do encerramento em produção

- O [build Linux aprovado](https://github.com/isadorass10/preparai-validacao-linux/actions/runs/47455404188) corresponde ao commit `c887edc51356a3cf3169af2bd73f362bb2c0dc59` do repositório privado de validação. O upload continha 60 arquivos correspondentes ao contexto aprovado e um `railway.json` gerado na pasta isolada. O Railway registrou a implantação `babce6be-c95a-43b1-bf2d-26e735429e0b` em `SUCCESS`, com digest `sha256:918640350b0243256014256207fba8f8eced7c0a67891458f92fe6d10d388dc6`. O upload ficou sem SHA Git associado no Railway.
- O checkpoint lógico da janela foi restaurado em PostgreSQL 18 isolado antes das mudanças. A 008 já estava aplicada. Os preflights e as migrations 009 a 013 passaram em produção. A comparação protegida após a 013 confirmou a preservação da conta interna, da assinatura e dos dados do casamento.
- A validação final informada pela responsável confirmou login na conta interna e os dados do casamento, duas redes distintas, Redis com `IDENTIDADES_DISTINTAS=True` e `REQUISICOES=[2,2,0]`, e HTTP 403 com `CF-Connecting-IP` forjado. O Access temporário foi removido depois da validação, e o site voltou a receber tráfego público pelo túnel de produção.
- Checkout e webhook Asaas permaneceram com flags `false`. A retenção automática continuou desabilitada. Os Termos 1.0, a Política de Privacidade 1.2 e a Política de Cancelamento e Reembolso 1.0 foram publicados com `DOCUMENTOS_VIGENCIA=2026-12-04`. A revisão jurídica profissional continua pendente para a v1.0.0.

## 0. Fechar a candidata e registrar a aprovação documental

- Rode `git status --short --branch --untracked-files=all`, `git diff --stat` e `git diff --check`. Revise nominalmente o manifesto abaixo. `VERSION` deve declarar `0.9.3` e `CHANGELOG.md` deve registrar a publicação de 04/12/2026. Prepare o índice por lista explícita de caminhos.
- Em ambiente descartável, rode `python -m pip check`, `pip-audit --strict -r requirements.txt`, `pwsh -File tests/validar_integridade_local.ps1` e `pwsh -File tests/validar_aceites_local.ps1 -IncluirIntegridade`. A primeira suíte reproduz a 008 exclusivamente em sua fixture. A segunda cobre o esquema até a 013 e Pacotes 01–04. Na imagem candidata, revise também sistema, bibliotecas nativas e assets. **Pare** se houver falha, mudança no manifesto ou artefato contendo segredos ou dados reais.

### Registro de aprovação

Em 04/12/2026, foi registrada a aprovação **funcional e editorial**, pela responsável pelo Preparaí, dos ajustes aos Termos de Uso **1.0**, à Política de Privacidade **1.2** e à Política de Cancelamento e Reembolso **1.0**. O registro se aplica à candidata v0.9.3 e não constitui parecer jurídico profissional nem autorização de publicação. A **revisão jurídica profissional permanece pendente antes do lançamento comercial da v1.0.0**, incluindo as regras de cancelamento, reembolso e estorno, assim como as bases e prazos de retenção de dados.

### Fechamento dos cabeçalhos para a publicação efetiva

1. Confirme com a responsável, pelo histórico autorizado de publicação e de aceites, se houve publicação anterior ou aceite real de alguma dessas versões. **Pare** se houver registro anterior ou se a confirmação estiver indisponível. Preserve os documentos e registros anteriores e submeta o versionamento do texto revisado à decisão antes de publicar. Se não houver publicação ou aceite anterior, mantenha **1.0 / 1.2 / 1.0**. O histórico local do Git, sozinho, não fecha esse controle.
2. Na publicação autorizada, configure `DOCUMENTOS_VIGENCIA` com a data efetiva no formato AAAA-MM-DD. Os três documentos passam a mostrar a data em DD/MM/AAAA e a versão, e a identificação de minuta deixa de ser exibida. Sem a variável, permanecem como minutas. Registre data, revisão do texto, versões documentais e responsável pela autorização.
3. Valide no artefato final que os três documentos exigidos exibem a versão e a data aprovadas, que os links continuam funcionando e que os números dos Termos e da Privacidade coincidem com `VERSAO_TERMOS` e `VERSAO_PRIVACIDADE`. Confirme que a redação descreve as contratações desabilitadas, a retenção sem envio ou exclusão automáticos e a análise manual de solicitações em até 15 dias corridos. **Pare** diante de divergência de versão, vigência ou comportamento.

### Manifesto de inclusão

| Grupo | Incluir na candidata |
| --- | --- |
| Execução | `VERSION`, `CHANGELOG.md`, `requirements.txt`, `app.py`, `database.py`, `infra_seguranca.py`, `seguranca_auth.py`, `privacidade_operacional.py`, `retencao.py`, `conteudo_blog.py`, `conteudo_funcionalidades.py`. |
| Templates e assets | Alterações rastreadas em `templates/` e `static/robots.txt`. Novos templates `_assets_auth.html`, `_campo_aceite_termos.html`, `aceitar_termos.html`, `cancelamento.html`, `privacidade.html`, `solicitar_exclusao_conta.html`, `termos.html`, `verificar_email.html`. Inclua `assets/auth.css` e os arquivos atuais de `static/auth/`, com licenças, fonte, CSS, JS e sprite. |
| Banco e operação | SQL, preflights e READMEs correspondentes exclusivamente a 008–013, `retencao_dry_run.sql`, os documentos `SEGURANCA-PACOTE-02.md` a `SEGURANCA-PACOTE-04.md`, este plano e `operacao/verificar-conta-interna.psql`. A 008 entra como histórico e fixture, sem reexecução nos dois ambientes. |
| Testes | Os suites `*_local.py` e runners `validar_*.ps1` em `tests/`. Inclua `preparai_schema.sql` somente após conferir que é schema sem dados, credenciais ou informações internas desnecessárias, pois os runners dependem dele. Se necessário, prepare uma fixture estrutural saneada separadamente antes de versionar. |

**Fora da candidata:** `.env` e variações com segredos, chaves e configurações locais; `.vscode/`, `.venv/`, `venv/`, caches, dumps `dados_producao*.sql`, bancos `*.db`, backups, `static/uploads/`, `static/comprovantes/`, `rotas.txt`, `schema_testes_asaas.sql`, `encerrar_trial_teste.py`, `teste_estorno.py`, `teste_renovacao.py`, o arquivo local de nome iniciado por `especiais na exibicao` e migrations legadas 001–007 fora da sequência aprovada. A 002 contém operação direcionada a uma conta específica e fica fora do artefato e de qualquer execução. `database_sqlite_backup.py` já está rastreado como código histórico. Exclua-o do empacotamento de runtime, sem alterar o histórico Git nesta etapa. Use também exclusões no contexto de build, porque arquivos ignorados pelo Git podem existir no workspace.

## 1. Confirmar infraestrutura e congelar alterações

### Primeira etapa da homologação · ambiente de testes

Execute somente após autorização específica para **testes**. Identifique URL, serviço de aplicação, banco, Redis e digest em execução pelo inventário autorizado. Confirme que os recursos e credenciais pertencem a testes. Registre o responsável pela validação e os resultados sem copiar segredos, identificadores de usuários ou dados do casamento.

| Verificação | Evidência esperada |
| --- | --- |
| Separação e flags | Aplicação, banco e Redis identificados como testes. `CHECKOUT_HABILITADO=false` e `ASAAS_WEBHOOK_HABILITADO=false`. Nenhuma conta real participa dos testes. |
| HTTPS, domínio e proxy | A origem HTTPS canônica de testes corresponde ao host autorizado. Certificado válido, HTTP redirecionado na borda, IP e protocolo aceitos somente da cadeia confiável. Debug desligado. |
| PostgreSQL | Conexão de testes com `verify-full`, identidade e CA verificadas. Confirme TLS com `SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid();` usando a conexão autorizada, sem consultar tabelas de negócio. Esperado `ssl = true`. |
| Redis | Mesmo Redis de testes para todas as réplicas e acesso segregado de produção. Um `PING` a partir de cada réplica, pelo mecanismo de credenciais aprovado, retorna `PONG`. O ensaio de indisponibilidade fica para a homologação posterior. |
| Borda e cache | Inspecione os headers públicos com `curl.exe -sS -I https://<host-de-testes>/`. Revise regras que impedem cache de autenticação e de páginas privadas. Confirme a regra de bloqueio das URLs antigas de fotos; a prova com arquivo fictício e os headers da candidata serão repetidos após sua ativação. |
| E-mail | Identifique remetente e caixas controladas. Confirme no inventário autorizado os estados de SPF, DKIM e DMARC. A entrega e o conteúdo serão testados em etapa posterior autorizada. |

**Critério de aprovação:** todos os endpoints e recursos pertencem a testes, ambas as flags continuam desabilitadas e a evidência acima foi registrada. **Ponto de parada:** se houver roteamento para produção, identidade incerta, TLS ou proxy inadequado, Redis indisponível ou qualquer flag habilitada, interrompa e registre o desvio. A aprovação desta etapa não autoriza backups, migrations, publicação ou uso da conta interna principal. A verificação dessa conta e dos dados do casamento permanece sob o procedimento somente leitura da etapa 3, em autorização própria.

No ambiente autorizado, registre versão/digest da aplicação publicada, a candidata, estado do esquema, flags, janela e responsáveis por banco, aplicação, privacidade e interrupção. Mantenha `CHECKOUT_HABILITADO=false` e `ASAAS_WEBHOOK_HABILITADO=false` nos dois releases. Configure:

- `FLASK_ENV=production`, `FLASK_DEBUG=0`, `SECRET_KEY` compartilhada entre réplicas e WSGI de produção sem recarregador.
- `AUTH_CANONICAL_ORIGIN=https://<dominio-autorizado>` e `AUTH_TRUSTED_HOSTS` com hosts exatos. No ingresso, valide HTTPS do cliente à borda, TLS com verificação até a origem, restrição de acesso direto e cabeçalhos encaminhados sobrescritos. Configure `TRUSTED_PROXY_CIDRS` e `TRUSTED_PROXY_HOPS` somente se o aplicativo for a camada responsável por essa interpretação.
- `REDIS_URL` compartilhada e isolada por ambiente. Verifique conectividade das réplicas, limites por IP e conta e falha fechada antes de abrir tráfego. Prefira `rediss://`.
- `DATABASE_URL` ou `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`. Em conexões remotas, valide `sslmode=verify-full`, hostname do certificado e CA confiável. Configure `DB_SSLROOTCERT` quando necessário. Conceda ao papel de runtime apenas os privilégios necessários sobre as novas tabelas, sequências e funções. Use papel separado para DDL.
- `RESEND_API_KEY` e domínio remetente verificado. Pré-planeje teste autorizado com caixas controladas para contato institucional, verificação, recuperação, troca de e-mail, aviso ao endereço anterior e confirmação da 010. Confira entrega, SPF/DKIM/DMARC, original HTTPS e preservação do fragmento. Revise rastreamento de links e captura de corpos, URLs e cabeçalhos nos logs. Nenhum disparo está autorizado nesta etapa.
- `PREPARAI_RETENCAO_DSN` somente se o operador autorizado for fazer dry run. Mantenha o envio e a exclusão de retenção fora da janela. Use fusos históricos apenas após confirmar a origem.

Prepare uma regra de borda que respeite `no-store` para páginas privadas e de autenticação. Planeje bloquear `/static/uploads/*` antes de qualquer entrega direta, inclusive em variantes normalizadas, verificar `GET` e `HEAD` com arquivos fictícios e invalidar caches antigos. Preserve assets institucionais. **Pare** se houver risco de escrita concorrente, ausência de privilégios mínimos ou falha nas validações de TLS, proxy, Redis ou segregação dos ambientes.

## 2. Backup e restauração, em cada ambiente

Após autorização, mantenha tráfego de escrita congelado até o checkpoint final. Confirme espaço, versão do servidor, versão do cliente e ponto de recuperação. Crie arquivos em volume restrito e cifrado fora do repositório. Faça a cópia lógica e registre também o snapshot/PITR disponível, com timestamp e retenção. Custodie separadamente roles, grants e extensões necessários para restauração completa.

```powershell
pg_dump --dbname 'service=<origem-autorizada>' --format=custom --file "$backup"
pg_restore --list "$backup" | Out-Null
Get-FileHash -Algorithm SHA256 -LiteralPath "$backup"
pg_restore --dbname 'service=<restore-isolado-vazio>' --exit-on-error --single-transaction --no-owner --no-acl "$backup"
```

Use destino restaurado vazio, segregado, com egress desabilitado, sem integração com app público e com acesso equivalente ao dado original. O teste em produção usa cópia de produção apenas mediante autorização específica. Compare esquema, constraints, contagens agregadas e capacidades do papel da aplicação sem exportar linhas. Registre checksum, término, janela, tempo de restauração, RPO e RTO medidos. **Pare** se o backup for incompleto, o artefato não puder ser restaurado, o destino estiver incorreto ou a comparação divergir. Nunca use um restore de testes como fonte de produção.

## 3. Preservação da conta interna e compatibilidade intermediária

Mantenha uma sessão administrativa `psql -X -v ON_ERROR_STOP=1 'service=<alvo-autorizado>'` aberta para a comparação. Injete previamente `PREPARAI_CONTA_ALVO` pelo canal privado e `PREPARAI_COMPARACAO_CHAVE` com 32 bytes aleatórios em hexadecimal. Evite eco de variáveis e garanta que logs/telemetria SQL não registrem parâmetros ou consultas. Não copie para tickets texto de erro, impressão ou dados da conta. Execute antes e depois dos passos 4 e 5, antes de reabrir escritas ou iniciar login da titular:

```text
\i operacao/verificar-conta-interna.psql
```

Esperado inicialmente **referência privada registrada nesta sessão** e depois **conta interna e dados comparados preservados**. O script gera apenas indicadores, verifica que há uma única conta, assinatura interna ativa e vínculo único de casamento. Compara os registros de planejamento, assinaturas e financeiros em memória no cliente, sob snapshot de leitura; a coluna nova de verificação de e-mail fica fora da comparação. As referências de arquivos são comparadas pelos campos do banco. Use inventário somente leitura separado para os arquivos físicos. **Pare** diante de divergência, perda da sessão de comparação, erro SQL ou atividade concorrente da conta. Não estabeleça uma nova referência depois da ocorrência. Ao terminar, encerre o cliente e descarte as variáveis temporárias.

Antes de qualquer produção, restaure testes e ensaie o **mesmo digest publicado** contra cada estágio do esquema. A 009–011 acrescentam objetos. A 012 acrescenta uma coluna nullable e um índice único de e-mail sem distinção de maiúsculas, além das tabelas de autenticação. A 013 acrescenta constraints em assinaturas e avisos. A compatibilidade esperada é aditiva, mas o ensaio deve confirmar leitura, login, cadastro e direitos/rotas existentes do release antigo com dados fictícios, especialmente colisões de caixa de e-mail na 012. Confirme também que a versão antiga não usa inserções posicionais incompatíveis. No ensaio, use contas fictícias em ambiente separado de qualquer restore com dados reais. Em produção, preserve o congelamento de escritas até o switch para evitar cadastros antigos sem aceite ou verificação. **Pare** se o digest publicado ou a compatibilidade intermediária não puder ser verificada.

## 4. Aplicar uma migration por autorização

Valide que a **008 já existe** via histórico do ambiente e catálogo: FKs compostas `assinaturas_pagamento_usuario_plano_fk`, `fornecedores_categoria_usuario_fk` e colunas de timestamps de pagamentos. Se divergir ou se uma versão seguinte já estiver aplicada, reconcilie o histórico manualmente. Não aplique a 008 nem os scripts 001–007.

```sql
BEGIN READ ONLY;
SELECT
    (SELECT count(*) = 2 FROM pg_constraint
     WHERE convalidated AND contype = 'f'
       AND ((conrelid = to_regclass('public.assinaturas') AND conname = 'assinaturas_pagamento_usuario_plano_fk')
         OR (conrelid = to_regclass('public.fornecedores') AND conname = 'fornecedores_categoria_usuario_fk')))
    AND
    (SELECT count(*) = 2 FROM information_schema.columns
     WHERE table_schema = 'public' AND table_name = 'pagamentos'
       AND column_name IN ('criado_em', 'confirmado_em') AND data_type = 'timestamp with time zone')
    AS marcadores_008_ok;
ROLLBACK;
```

Esperado `marcadores_008_ok = true`, acompanhado do registro de implantação da 008.

Em cada linha, rode primeiro `psql -X -v ON_ERROR_STOP=1 'service=<ddl-autorizado>' -f <preflight>`. Só após aprovação explícita rode o mesmo comando com o arquivo de migration. Registre saída zero, identidade do artefato, duração e validação estrutural. Não encadeie a próxima linha automaticamente.

| Ordem | Preflight | Migration | Resultado esperado e risco de trava |
| --- | --- | --- | --- |
| 009 | `migrations/preflight-009-readonly.sql` | `migrations/009_aceites_termos.sql` | Tabela de aceites vazia e unicidade por titular/versão. FK pode conflitar com DDL ou escrita de usuários. |
| 010 | `migrations/preflight-010-readonly.sql` | `migrations/010_solicitacoes_exclusao_conta.sql` | Fila vazia, protocolo e índice único de pendência. FK sobre usuários. |
| 011 | `migrations/preflight-011-readonly.sql` | `migrations/011_controle_retencao.sql` | Tabelas e função de retenção, sem aviso enviado ou alteração dos timestamps legados. FKs sobre usuários e assinaturas. |
| 012 | `migrations/preflight-012-readonly.sql` | `migrations/012_seguranca_autenticacao.sql` | Coluna de verificação começa nula, índice e tabelas novas. ALTER e criação de índice exigem janela sobre usuários. |
| 013 | `migrations/preflight-013-readonly.sql` | `migrations/013_retencao_titularidade.sql` | FK composta validada, FK antiga substituída, sem remapeamento. Travas exclusivas em assinaturas e avisos. |

**Pare** em timeout, divergência, erro, conexões bloqueadas além da janela, indicação de dados sendo alterados ou mudança na conta interna. DDL de cada arquivo é transacional; falha interrompe aquela migration, mas as anteriores bem-sucedidas permanecem. Confirme estado em catálogo antes de retentar. Evite matar sessões sem aprovação. A estratégia preferida é corrigir e seguir em nova janela. Antes de tráfego novo, só recue para o release anterior se compatibilidade foi ensaiada e riscos de segurança foram aceitos. Depois que a 0.9.3 recebe escritas, não recue cegamente para o código que aceitava cookies e links legados. Mantenha manutenção, preserve o banco e decida um plano de recuperação autorizado. Restore/PITR requer aprovação separada e reconciliação de escritas posteriores ao backup.

## 5. Homologar em testes e validar depois da publicação

No ambiente de testes, após autorização para ativar a candidata, valide:

- Cadastro e confirmação, login/logout, cookies revogados, recuperação única e expirada, alteração de senha/e-mail, aviso ao endereço anterior e aceite versionado. Use contas fictícias e caixas controladas.
- Onboarding, dashboard, checklist, convidados, fornecedores/categorias, pagamentos planejados e histórico do casamento, Minha Conta e protocolo de exclusão. Teste duas sessões e IDs de outro titular. Trial expirado bloqueia escrita; interno ativo conserva acesso sem pagamentos.
- Páginas institucionais, blog, sitemap e robots, política e links. Valide em desktop e mobile a aparência e a CSP das telas auth.
- Em HTTPS compare flags de cookies, HSTS, CSP, Referrer-Policy e `no-store`; confirme IPs distintos, Redis compartilhado e indisponibilidade planejada somente em testes. Com URL de foto fictícia, variantes codificadas e `HEAD`, espere `404`; espere `200` em logo/favicon e assets normais.
- Execute POST autenticado de checkout com CSRF na conta fictícia e espere redirecionamento a Planos sem cobrança. No webhook, espere HTTP 503 com flag desabilitada. Confirme que nenhum e-mail operacional de retenção ou tarefa de exclusão automática está agendado.

Depois da publicação autorizada em produção, mantenha a janela até confirmar identidade/digest da versão, conta interna preservada, saúde das réplicas, headers e cache na borda, assets, bloqueio das fotos, flags de pagamentos e ausência de picos de erro. Use caixa e conta sintéticas autorizadas para smoke de autenticação e e-mail; a titular real não participa do teste. Monitore 5xx, 429/503, conexões e logs sanitizados. **Pare** em qualquer divergência da 013, entrega comprometida, exposição de cache/foto, mudança na conta interna, cobrança possível ou falha no canal de direitos. Reabra escritas somente após aprovação e registre responsáveis, horários, evidência e decisão final.

## 6. Critérios de encerramento da auditoria

Use a [matriz dos 23 achados](SEGURANCA-PACOTE-04.md#situação-dos-achados-originais) como inventário. Para cada linha registre evidência, responsável e aceite. Esta é a consolidação dos critérios de fechamento:

| Achados da matriz | Evidência necessária |
| --- | --- |
| Origem de recuperação, sessões, troca de e-mail, alteração de senha, consumo único | Rejeição de host estranho e testes HTTPS com cookie revogado, senha atual, verificação concorrente, tokens expirados e confirmação/alerta entregues em caixas controladas. |
| Limites, cookies/cache/debug, enumeração | Redis compartilhado, IP real separado, limites uniformes com perda do Redis, headers observados na borda, servidor sem debug. Para tempos de resposta, medir e registrar o risco residual aprovado. |
| Rotas privadas/IDOR/CSRF/SQL, arquivos públicos, upload residual | Suíte de dois titulares e CSRF aprovada, acesso direto e codificado às fotos bloqueado na borda, assets normais disponíveis e inventário de cópias encaminhado. |
| CPF, logs e URLs, HTML de e-mail, scripts/CSP, ambiente/TLS | Aprovar fluxo de CPF antes da v1.0.0. Confirmar logs sem dados em todas as camadas, mensagens seguras, CSP de autenticação funcionando, risco dos scripts remanescentes aceito ou tratado, TLS e precedência efetivos. |
| Werkzeug, Flask/Requests | Conferir versões corrigidas e auditoria das dependências e da imagem efetivamente publicada. |
| Ordem Asaas, ordem 009/010, FK 011, saídas 010/011, unicidade 008–011 | Asaas depende da validação comercial. Para os demais, registre ensaio do esquema intermediário, 013 validada, reconciliação da confirmação 010 e resumo 011 sem destinatário, e regressões de constraints aprovadas. |

**Bloqueios da v1.0.0:** ordem e transições dos eventos Asaas, estornos totais/parciais, idempotência de cobranças e minimização/retenção do CPF. Mantenha checkout e webhook desabilitados até aprovação específica desses quatro pontos. [Riscos comerciais](SEGURANCA-PACOTE-04.md#bloqueios-comerciais-da-v100)
