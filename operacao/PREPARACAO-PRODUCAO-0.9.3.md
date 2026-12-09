# Configuração e encerramento de produção da v0.9.3

## Resultado da janela de 04/12/2026

- A primeira regra de borda e as primeiras tentativas de pausa foram revertidas quando a confirmação ficou inconclusiva. A pausa efetiva foi confirmada pelo `deploymentStopped` de cada implantação listada e por HTTP 502 nos três ingressos. O PostgreSQL estava sem outros clientes e com contadores de escrita estáveis. O novo checkpoint criptografado foi restaurado em ambiente isolado antes da 009.
- As migrations 009 a 013 foram aplicadas e validadas. A comparação protegida após a 013 confirmou conta interna, assinatura e casamento preservados. A revogação pontual de `EXECUTE` de `PUBLIC` na 011 passou. Após a auditoria de consumidores, `TEMPORARY` foi revogado de `PUBLIC` e o papel `preparai_producao` foi criado na mesma transação. O login dedicado passou em `verify-full` com TLS 1.3 e sem privilégios administrativos, `TEMPORARY` ou execução da função de retenção.
- A implantação `babce6be-c95a-43b1-bf2d-26e735429e0b` foi enviada por upload a partir do contexto aprovado e ficou saudável. A configuração foi aplicada antes do upload com `skipDeploys`, para evitar iniciar a revisão anterior com o novo conjunto de variáveis. A nova chave Resend teve acesso de envio restrito ao domínio. As chaves anteriores foram preservadas.
- O CNAME do domínio principal passou para o túnel de produção em modo proxy. Durante a manutenção, a origem direta respondeu 404 nas rotas da aplicação. A validação de fechamento reportada pela responsável confirmou dois clientes distintos no Redis, `REQUISICOES=[2,2,0]` e HTTP 403 para cabeçalho forjado. O Protect with Access foi desabilitado exclusivamente na rota de produção, e o aplicativo Access temporário foi removido. O acesso público voltou pelo túnel. O registro disponível comprova o bloqueio de conteúdo pelo caminho direto no teste, sem confirmar a exclusão administrativa de todos os domínios Railway.
- Checkout, webhook Asaas e retenção automática seguiram desabilitados. O uso temporário de Redis privado sem TLS foi aceito com autenticação verificada e ausência de exposição pública. Redis com TLS permanece no backlog.

## Gerar o railway.json do upload isolado

O `railway.json` foi gerado a partir do manifesto versionado e existe apenas na pasta isolada usada no upload. Para reproduzir o arquivo localmente, defina `$contexto` como uma pasta de upload já preparada, separada da raiz do Git, e rode o trecho a partir da raiz do repositório. O trecho apenas gera o arquivo e não chama o Railway.

```powershell
$manifesto = Get-Content -Raw -LiteralPath 'operacao/railway-producao.json' | ConvertFrom-Json
$ajustes = $manifesto.serviceInstanceUpdate
$config = [ordered]@{
    build = @{ builder = 'DOCKERFILE'; dockerfilePath = $ajustes.dockerfilePath }
    deploy = [ordered]@{
        startCommand = $ajustes.startCommand
        healthcheckPath = $ajustes.healthcheckPath
        healthcheckTimeout = $ajustes.healthcheckTimeout
    }
}
$config | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $contexto 'railway.json') -Encoding utf8
```

Confira o Dockerfile, o comando de início e a sonda contra o manifesto antes de usar o contexto. Segredos e certificados continuam fora do contexto e do Git. As instruções restantes documentam a preparação e a recuperação da janela, sem autorizar nova execução.

Aplicar em uma única mudança aprovada, no serviço de aplicação do ambiente de produção identificado pelo inventário. Revisar o diff das variáveis e a estratégia de início da nova revisão antes de aplicar. Se a plataforma vincular a alteração a uma implantação, manter a proposta local até a janela autorizada.

| Configuração | Valor proposto ou critério de aceite |
| --- | --- |
| `AUTH_CANONICAL_ORIGIN` | `https://usepreparai.com.br` |
| `AUTH_TRUSTED_HOSTS` | `usepreparai.com.br`. O `www` redireciona para o canônico na borda e só entra na lista se a configuração real encaminhar esse Host à aplicação. |
| `TRUSTED_PROXY_CIDRS` e `TRUSTED_PROXY_HOPS` | Preencher apenas após identificar o proxy imediatamente à frente do WSGI e a cadeia real. Confirmar sobrescrita de cabeçalhos, separação de IPs de clientes e rejeição de cabeçalhos injetados. Se uma camada anterior já normalizar os valores, confirmar esse contrato e manter as opções do Flask vazias. |
| `FLASK_ENV` e `FLASK_DEBUG` | `production` e `0`. |
| `CHECKOUT_HABILITADO` e `ASAAS_WEBHOOK_HABILITADO` | `false` nas duas variáveis. |
| `REDIS_URL` | Referência ao Redis exclusivo de produção. Da rede do serviço, usar a referência sem imprimir seu valor. Exigir `PONG` autenticado e confirmar que o serviço e o ambiente são os esperados. |
| PostgreSQL | Uma configuração de conexão efetiva com o hostname privado coberto pelo certificado e `sslmode=verify-full`. Disponibilizar somente a CA pública de produção, autenticada por canal administrativo, e apontar `DB_SSLROOTCERT` para o caminho lido pela imagem quando a CA privada for exigida. Validar a conexão com o papel efetivo da aplicação em transação somente leitura e confirmar TLS em `pg_stat_ssl`. |
| Papel PostgreSQL | Conferir o papel efetivo da conexão, proprietário dos objetos, atributos administrativos, memberships e privilégios efetivos de tabelas, colunas, sequências e rotinas. Comparar com os fluxos ativos. Separar DDL do runtime. As concessões para objetos novos e a verificação de `EXECUTE` efetivo de `classificar_retencao` entram na janela, na ordem das migrations. |
| Resend | A candidata usa `noreply@usepreparai.com.br`. Confirmar domínio verificado no painel e que a chave efetivamente vinculada à aplicação permite envio por esse domínio. Para chave com escopo somente de envio, usar o painel administrativo para a verificação em leitura. |

## Imagem da versão publicada

Registrar o digest e a referência OCI da imagem ativa da 0.9.2.1. Quando houver referência acessível e permissão de leitura, usar `docker pull <referência>@sha256:<digest>` no executor Linux isolado, conferir `RepoDigests` e apontar a imagem apenas para PostgreSQL descartável com fixtures. Usar somente os ensaios necessários à verificação do digest.

Se a implantação disponibilizar somente o digest, solicitar uma referência de pull autenticada ou exportação OCI suportada pelo provedor. Um digest sem acesso às camadas serve como identificador, sem permitir a execução da imagem. Caso a exportação seja inviável, submeter à aprovação expressa a alternativa de reconstruir a partir do commit já confirmado, reproduzir as versões e metadados de build disponíveis e cruzar a reconstrução com o ensaio aprovado. Registrar que a alternativa comprova compatibilidade do código e do ambiente reproduzido, com risco residual quanto à imagem exata.

## Evidências da preparação e escopo da aprovação

As sondas anteriores à janela confirmaram `PING` autenticado no Redis privado, sem TLS nessa conexão, e PostgreSQL `verify-full` com a CA de produção, hostname `postgres.railway.internal`, TLS 1.3 e transação somente leitura. A sondagem inicial usou uma CA temporária e a credencial da 0.9.2.1 tinha privilégios de superusuário. A janela configurou a CA no supervisor e substituiu a credencial da aplicação pelo papel dedicado.

O domínio `usepreparai.com.br` está verificado para envio no Resend. A consulta `GET /usage` retornou HTTP 200 usando a chave já vinculada à aplicação, confirmando acesso total. Entre as duas chaves informadas no painel, esse escopo corresponde a `casamento-local`. Incluir na aprovação única a criação de uma chave exclusiva de produção com `Sending access` restrito ao domínio verificado e a substituição de `RESEND_API_KEY` como segredo selado. Preservar as chaves atuais até concluir o inventário dos consumidores. A sondagem não enviou e-mail.

Reunir o diff das variáveis, os resultados de TLS e Redis, a matriz de privilégios, a evidência do Resend e a decisão sobre o digest. Preservar credenciais em referências ou variáveis seladas. Registrar o estado anterior para rollback. Qualquer valor de proxy, CA ou referência ainda sem evidência continua pendente. Aplicação das mudanças, migrations e deploy exigem autorização da janela.

## Especificação do papel dedicado de produção

Criar `preparai_producao` inicialmente com `NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`, sem memberships ou propriedade de objetos. Verificar os privilégios de `PUBLIC` antes da criação, inclusive `TEMPORARY`, `CREATE` e `EXECUTE` efetivos. Se houver concessão incompatível com isolamento, parar e registrar o alcance antes de propor sua revogação. Definir a senha exclusiva com `SET password_encryption = 'scram-sha-256'` e `\password preparai_producao` em sessão interativa, validar os grants e só então habilitar o login.

| Escopo | Privilégio de runtime proposto |
| --- | --- |
| Banco e schema | `CONNECT` no banco de produção e `USAGE` em `public` |
| `usuarios`, `casamentos` | `SELECT, INSERT, UPDATE` |
| `assinaturas` | `SELECT, INSERT` e `USAGE` em `assinaturas_id_seq` |
| `categorias_fornecedor`, `convidados`, `fornecedores`, `pagamentos_planejados`, `tarefas` | `SELECT, INSERT, UPDATE, DELETE` |
| `historico_pagamento` | `SELECT, INSERT, DELETE` |
| 009 e 010 | `SELECT, INSERT` sobre `aceites_termos` e `solicitacoes_exclusao_conta`. `UPDATE (confirmacao_enviada_em)` em `solicitacoes_exclusao_conta` para registrar o envio confirmado. |
| 012 | `SELECT, INSERT, UPDATE` sobre `sessoes_auth` e `tokens_auth` |
| 011 e 013 | Sem grants sobre tabelas de retenção e sem `EXECUTE` de `classificar_retencao` |
| Integração Asaas | Sem grants em `pagamentos` e `asaas_webhook_eventos`, com checkout e webhook desabilitados |

Aplique concessões por objeto, sem `WITH GRANT OPTION`, grants em massa ou default privileges. Confirme no catálogo as colunas identity e os defaults explícitos de sequência antes de acrescentar qualquer `USAGE`. Depois da 011, remova `EXECUTE` de `PUBLIC` apenas na assinatura exata de `classificar_retencao` e valide o acesso administrativo autorizado e a ausência de acesso efetivo do runtime.

Armazene a credencial e a conexão no serviço como segredo selado. Como `DATABASE_URL` tem precedência, substitua a URL efetiva pelo DSN do novo papel com `verify-full`, ou retire a URL na mesma mudança se usar as variáveis individuais. Valide conexão por TCP, TLS e identidade a partir da rede privada, catálogo de privilégios efetivos e smoke dos fluxos ativos. Preserve a configuração anterior para o rollback da janela, sem revogar automaticamente a credencial administrativa. Se o novo papel ainda não estiver em uso, o rollback do provisionamento pode começar por `NOLOGIN` e revogar apenas as concessões aplicadas a ele.

## Verificações de rede e alternativa de imagem

- Redis respondeu `PONG` com a credencial configurada e `NOAUTH` ao `PING` sem credencial, a partir da aplicação de produção. A URL efetiva usa hostname privado `*.railway.internal`, e o inventário retornou zero proxies TCP, zero domínios Railway e zero domínios personalizados para o Redis. A condição para o aceite temporário de `redis://` sem TLS foi cumprida. Backlog: habilitar TLS no Redis e validar autenticação e identidade do servidor antes de substituir a URL.
- O HTTPS público e o redirecionamento do `www` foram confirmados. O inventário Railway registra o domínio canônico, o `www` e um domínio gerenciado do serviço. O inventário não identifica o peer imediato do WSGI nem comprova que a borda Cloudflare seja o único ingresso. O Railway documenta `X-Real-IP`, enquanto a candidata usa a cadeia `X-Forwarded-For` quando o proxy confiável está configurado. Mantenha `TRUSTED_PROXY_CIDRS` e `TRUSTED_PROXY_HOPS` sem valores propostos até confirmar os peers estáveis, a sobrescrita dos cabeçalhos e o comportamento também pelo domínio gerenciado. Em tráfego controlado, verifique dois IPs distintos e a rejeição de valores de encaminhamento não confiáveis antes de aprovar qualquer CIDR ou número de saltos.
- A alternativa autorizada passou no [workflow Linux 47452799802](https://github.com/isadorass10/preparai-validacao-linux/actions/runs/47452799802). A reconstrução usou o código de `aacb1742bac6a0867c178e5bba49ade36217f964`, Python 3.14 como base escolhida para o ensaio, os pins do commit, `pip check` e um smoke WSGI com rede externa desabilitada. A imagem permaneceu no executor. Os testes de esquema já aprovados complementam esse resultado. O Railway fornece o digest original sem referência OCI utilizável ou receita completa nos metadados consultados, portanto a equivalência binária com a imagem publicada não foi demonstrada.

## Procedimento de ingresso único

1. Reutilizar a conta e a zona Cloudflare e o serviço Railway de produção. Criar um túnel de produção próprio com token selado, separado do túnel e do Access de homologação. Manter o hostname público da aplicação servido por HTTPS e manter o redirecionamento de `www` no edge. Registrar os registros DNS atuais, domínios Railway, variáveis e comando de inicialização para rollback antes de iniciar.
2. Reaproveitar o padrão de supervisor da homologação com configuração própria de produção. Rodar `cloudflared` e Waitress no mesmo contêiner, com a origem em `127.0.0.1:8081`. A porta Railway de readiness pode responder a sonda, sem encaminhar requisições ao WSGI. Integrar `operacao.producao_ingresso.ingresso_producao` ao ponto de entrada que chama Waitress. Deixar `TRUSTED_PROXY_CIDRS` e `TRUSTED_PROXY_HOPS` vazios. Preservar as políticas e rotas públicas da candidata.
3. Validar em rota temporária autorizada com host preservado ou em ensaio isolado da configuração, sem trocar o DNS público antes de confirmar a prontidão. Na janela, vincular `usepreparai.com.br` ao túnel, desativar a exposição direta dos domínios do Railway para a aplicação e validar que o domínio gerenciado e os caminhos que contornem o DNS público não entregam conteúdo. Durante a transição, a nova revisão só serve a aplicação pelo loopback do túnel. Preservar os demais registros DNS.
4. Confirmar no Cloudflare que `CF-Connecting-IP` chega ao túnel com o IP da conexão de entrada, sem sobrescrita por Pseudo IPv4 ou por Worker nessa rota. A partir de duas redes diferentes, comparar a origem observada no WSGI com o IP esperado de cada cliente, primeiro com uma requisição comum e depois com valores sintéticos em `CF-Connecting-IP`, `Forwarded`, `X-Forwarded-For` e `X-Real-IP`. Usar observação controlada e temporária, sem expor IPs em uma resposta pública ou persisti-los em logs. Esperado: os dois clientes ficam distintos, e cada cliente conserva a mesma identidade antes e depois dos cabeçalhos de teste.
5. Parar se o túnel ou a sonda estiverem indisponíveis, se houver rota pública direta, se o IP não corresponder ou se a aplicação deixar de servir pelo hostname principal. Fazer rollback coordenado da revisão e da rota/DNS para os valores registrados. Revalidar HTTPS e o hostname canônico após rollback.

O adaptador passou em seis casos locais. Dois IPs sintéticos distintos, IPv4 e IPv6, chegaram à aplicação com a identidade esperada apesar dos cabeçalhos encaminhados manipulados. Peer fora de loopback, host alternativo, lista de IPs e identidade ausente foram rejeitados. Falta a validação ponta a ponta da borda real, inclusive a tentativa de sobrescrever `CF-Connecting-IP` a partir dos clientes. Nenhum recurso remoto foi alterado neste preparo.

## Ordem da janela e reversão

**Preparação autorizada nesta etapa.** Túnel Cloudflare gerenciado `preparai-producao`, ID `bbc6dcc9-7bc7-43d7-8eb2-9249e7857fa0`, criado pelo painel e aguardando conexão. Rota, DNS e conector permanecem pendentes. O túnel de homologação segue intacto. O token deverá ser inserido como `TUNNEL_TOKEN` selado no pacote da janela, sem aparecer em chat, arquivos versionados ou logs. O manifesto `operacao/railway-producao.json` aponta para o Dockerfile e o supervisor exclusivos de produção. O supervisor valida o escopo Railway e o SHA-256 da CA pública fornecida em `PRODUCAO_DB_CA_PEM`, entrega somente o caminho da CA ao WSGI e fornece o token apenas ao conector. A imagem de produção ainda precisa de build Linux e validação de prontidão antes do corte. O manifesto mantém os recursos e a quantidade de réplicas atuais.

1. **Antes da mudança.** Confirmar autorização final, revisar manifesto e plano de reversão. Registrar revisão ativa, estado do Cloudflare e Railway, backup restaurável e referência da conta interna. Reservar a manutenção e congelar escritas antes das alterações de esquema. Parar se o backup ou a referência divergirem.
2. **Banco.** Usar o papel administrativo para rodar os preflights e migrations 009–013 em ordem, sem repetir a 008, com validação após cada etapa. Preparar o papel dedicado e conceder somente o necessário na baseline e nos objetos novos nas etapas correspondentes. Na 011, validar a revogação pontual de EXECUTE da função de retenção. Confirmar TLS e privilégios efetivos do papel dedicado antes de liberar a aplicação.
3. **Revisão candidata.** Aplicar o pacote único autorizado com as configurações de origem e host, bloqueio do Asaas, credencial dedicada, CA de produção, Redis privado e nova chave Resend restrita. Manter as chaves anteriores disponíveis para reversão. Iniciar WSGI e conector, confirmando readiness e o acesso ao WSGI somente pelo loopback. Seguir para a troca pública apenas com os dois processos prontos e com a configuração de rota conferida.
4. **Troca pública.** Vincular apenas o hostname público aprovado ao túnel, preservar o redirecionamento de `www` e retirar a exposição direta da aplicação no Railway, ranqueando a não exposição do WSGI como condição de corte. Ainda em manutenção, validar HTTPS, dois clientes de redes diferentes e rejeição de cabeçalhos forjados, além dos bloqueios Asaas, autenticação e referência da conta interna. Reabrir escritas somente após a aprovação dos resultados.
5. **Reversão.** Manter escritas congeladas. Se a falha for de ingresso ou aplicação, restaurar de forma coordenada os domínios Railway necessários à revisão anterior, a revisão e o comando anterior, as variáveis e então o registro ou rota Cloudflare original. Conferir o hostname canônico, HTTPS, acesso interno e integridade do casamento antes de reabrir o tráfego. Se houver falha de migration, parar no ponto da divergência e verificar transação e catálogo. Manter o esquema intermediário apenas quando a compatibilidade aprovada cobrir aquele estado. Qualquer restauração de produção deve ter decisão própria, após avaliar as escritas posteriores ao backup e a perda potencial. Preservar o túnel e as chaves existentes até o encerramento da janela.

**Intervenções manuais na janela, uma por vez.** Autorizar o início e o congelamento das escritas. Se a chave SSH exigir senha, digitá-la somente no terminal local. Definir a senha do papel dedicado com `\password` e guardar o novo DSN como segredo no Railway. Criar a chave de envio de produção no Resend e selá-la no Railway, preservando as chaves existentes. Obter o token do túnel exclusivo no Cloudflare e selá-lo no Railway, sem compartilhar o valor. Se o acesso aos painéis for indispensável, aplicar a troca da rota e a retirada da exposição direta apenas no ponto de corte. Participar, se necessário, com um segundo cliente em rede distinta para verificar a identidade observada pelo WSGI e confirmar a reabertura após as sondas. Preencher `DOCUMENTOS_VIGENCIA` com a data efetiva de publicação na mesma revisão autorizada.

**Build Linux final aprovado.** O [workflow privado 47455404188](https://github.com/isadorass10/preparai-validacao-linux/actions/runs/47455404188) verificou o contexto aprovado da candidata, construiu o Dockerfile de produção e executou o ensaio do novo ingresso dentro do contêiner, com rede externa desabilitada. Passaram a execução sem root, a disponibilidade do binário `cloudflared`, a origem Waitress por loopback, a separação dos dois IPs sintéticos, os testes de cabeçalhos manipulados e os estados simulados da sonda. A imagem ficou no executor. A conexão real do conector, a validação de dois clientes pela borda e a ausência de rota pública direta são critérios da janela.

## Congelamento na origem proposto após a reversão da regra de borda

A regra de borda original foi restaurada e a configuração consultada está habilitada, sem regras em vigor. O teste anterior agregou status e corpo exato em um booleano por domínio, sem preservar as respostas individuais. A falha confirma ausência de evidência suficiente de congelamento, mas não identifica por qual caminho uma requisição teria alcançado a origem. Um timeout também produzia a mesma falha. Não reutilizar essa sondagem como critério de parada.

Proposta para aprovação: parar somente a implantação 0.9.2.1 ativa do serviço de aplicação com `deploymentStop(id)`. Antes da parada, confirmar os IDs de produção, que há exatamente uma implantação ativa e que o Railway oferece rollback da imagem anterior dentro da política de retenção. Manter PostgreSQL e Redis online. O site ficará em manutenção, com indisponibilidade temporária da aplicação. Preservar os domínios, DNS, backup, referência privada e variáveis. A operação ainda não foi executada.

Depois de retornar sucesso, exigir o término das instâncias e zero implantações ativas do serviço. Provar o bloqueio com GETs sem cache em `usepreparai.com.br`, `www.usepreparai.com.br` e no domínio gerenciado, incluindo o destino final do redirecionamento. Registrar status por caminho. Resposta de erro identificada na borda é aceitável, desde que o corpo da aplicação não seja servido. Timeout isolado não aprova o congelamento. Confirmar também o serviço indisponível pelo ingresso privado se ele estiver publicado na rede Railway.

No socket do PostgreSQL, obter duas amostras somente leitura, separadas por pelo menos cinco segundos e com snapshots independentes. Exigir zero outros clientes conectados ao banco, zero transações preparadas e estabilidade dos contadores agregados de inserção, atualização e exclusão em tabelas da aplicação. Conferir eventuais workers ou integrações com escrita e parar diante de presença ou divergência. Não cancelar sessões para forçar o resultado. Antes da 009, confirmar que o backup e a referência previamente aprovados continuam disponíveis e que as condições do checkpoint de recuperação foram atendidas. Se a parada não for comprovada, usar o rollback da implantação anterior e validar o login público, sem tocar no esquema.

Na tentativa anterior, a API aceitou a parada, mas o monitor exigia que a implantação original continuasse como `latestDeployment` enquanto verificava o encerramento. O registro original terminou `REMOVED` e `deploymentStopped=true`. A última atualização observada foi às 21:51:25 de 04/12/2026, após a criação da revisão de rollback às 21:51:14 e sua atualização para `SUCCESS` às 21:51:22 (São Paulo). Os eventos disponíveis não determinam o instante exato da parada nem isolam o efeito da solicitação original do efeito do rollback. Para a próxima tentativa, fixar o ID da implantação **ativa no início da janela**, consultar `deployment(id)` diretamente até `deploymentStopped=true` e consultar `activeDeployments` separadamente até ficar vazio. Registrar status e horário por amostra em ambas as consultas. Em caso de dúvida, conferir o histórico da mesma implantação na aba Deployments do Railway. Só então testar os ingressos e a ausência de escritas. Nenhuma nova pausa foi executada durante o diagnóstico.
