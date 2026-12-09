# Pacote 03 · Infraestrutura e dependências

## HTTP, cookies e cache

- Em produção, a sessão usa `Secure`, `HttpOnly` e `SameSite=Lax`, com o prazo absoluto de oito horas do Pacote 01. A autenticação e as requisições com sessão exigem HTTPS. O ambiente de desenvolvimento conserva o uso de HTTP local.
- HSTS é emitido somente em respostas HTTPS de produção, por um ano e para o host atual. Valide o funcionamento dos domínios antes de considerar `includeSubDomains` ou preload. Use Waitress ou outro servidor WSGI de produção e mantenha o depurador e o recarregador desligados.
- Páginas privadas e de autenticação, inclusive redirecionamentos anônimos de rotas privadas, usam `Cache-Control: no-store`. Páginas públicas anônimas e assets estáticos mantêm sua política normal. Recuperação e confirmações usam `Referrer-Policy: same-origin` para evitar encaminhar a origem a terceiros e manter a verificação de Referer dos POSTs HTTPS protegidos por CSRF.

## Proxies e limites

Os POSTs sensíveis passam por duas janelas móveis independentes, uma por origem e outra por conta. IPv6 é agrupado por prefixo /64. Os identificadores usados pelo Redis são HMACs e os limites mais amplos por IP reduzem a penalização de redes compartilhadas. Em esgotamento, a aplicação responde com `429` e `Retry-After`; se o Redis estiver indisponível, responde com `503` e mantém acessíveis as páginas GET. A memória só é usada quando o ambiente local não configura Redis.

A aplicação ignora `X-Forwarded-For` e `X-Forwarded-Proto` de pares TCP fora da lista confiável. Para um par autorizado, lê o salto configurado da direita para a esquerda e valida IP e protocolo. O host encaminhado nunca substitui o host HTTP validado. Use somente redes restritas aos proxies que realmente entregam a requisição. Se o servidor WSGI já valida e normaliza os cabeçalhos, configure essa cadeia em uma única camada.

A resposta pública do cadastro é igual para endereços novos e já cadastrados. O titular faz login antes de confirmar a posse do e-mail. O trial e o aceite continuam sendo gravados no cadastro, como antes. O login verifica um hash de custo equivalente quando não há conta. O custo de envio de mensagens ainda pode produzir diferenças de tempo observáveis, e os limites por conta deliberadamente têm duração finita para reduzir bloqueios prolongados.

## Variáveis e validação antes de publicar

| Variável | Uso |
| --- | --- |
| `FLASK_ENV=production` | Ativa a política de produção. Deixe o depurador desabilitado no comando do servidor. |
| `SECRET_KEY` | Mantém assinatura de sessões e a consistência das chaves HMAC dos limites. Use a mesma chave secreta em todas as instâncias. |
| `AUTH_CANONICAL_ORIGIN`, `AUTH_TRUSTED_HOSTS` | Configure a origem HTTPS do Pacote 01 e os hosts autorizados. |
| `REDIS_URL` | Obrigatória em produção e compartilhada por todas as instâncias. Prefira `rediss://` ou restrinja `redis://` a um segmento privado controlado. Use um namespace lógico de Redis dedicado ao ambiente. |
| `TRUSTED_PROXY_CIDRS`, `TRUSTED_PROXY_HOPS` | Lista separada por vírgulas e número de saltos, padrão 1 quando a lista é informada. Sem a lista a aplicação não interpreta cabeçalhos encaminhados. |
| `DATABASE_URL` ou `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Dados da conexão, fornecidos como segredos quando aplicável. Variáveis já presentes têm precedência sobre o arquivo `.env`. |
| `DB_SSLMODE`, `DB_SSLROOTCERT` | Para conexões de produção e conexões remotas, use `verify-full` e uma CA confiável. O modo sem TLS é reservado ao desenvolvimento em loopback. A opção `sslmode` explícita na DSN tem precedência, mas opções fracas são rejeitadas nas conexões protegidas. |
| `RESEND_API_KEY` | Configuração existente do remetente, preservada. |

Antes de uma publicação autorizada, valide a topologia real Cloudflare → ingresso do Railway → WSGI. Confirme HTTPS na primeira conexão, TLS com verificação da origem no proxy, preservação de host e protocolo e sobrescrita dos cabeçalhos entregues pelo cliente. Restrinja o acesso direto à origem quando a proteção depender da borda. Verifique que regras de cache não substituem `no-store` e que os testes por IP usam os endereços reais de clientes distintos.

No Railway, valide se o endpoint PostgreSQL apresenta certificado confiável e com o hostname utilizado no certificado. Forneça o arquivo de CA em `DB_SSLROOTCERT` quando necessário, ou configure um trust store compatível com o libpq. Um endpoint que não oferece TLS verificável precisa ser substituído ou corrigido antes da publicação. Não reduza para `require`, `prefer` ou `disable` para contornar erros de certificado. Verifique acesso e compartilhamento do Redis, inclusive comportamento durante indisponibilidade. Nenhuma dessas verificações foi executada nos serviços remotos. [Documentação de TLS no PostgreSQL](https://www.postgresql.org/docs/18/libpq-ssl.html)

## Scripts, identidade visual e dependências

Login, cadastro e recuperação carregavam Tailwind Play CDN, Lucide `@latest` e Google Fonts. A verificação de e-mail herdava esses recursos do layout público. As páginas de autenticação agora servem CSS compilado com Tailwind **3.4.19**, os ícones usados de Lucide **0.468.0**, DM Sans **5.2.6** e JavaScript local. A CSP dessas páginas restringe scripts, estilos, fontes e imagens à própria origem, sem scripts ou estilos inline. As demais páginas usam uma CSP base para formulários, enquadramento, URL-base e objetos. A retirada das dependências externas de outras telas fica fora deste pacote.

A fonte, o sprite e o CSS compilado ficam em `static/auth`, com suas licenças. Para recompilar o CSS, use Tailwind CLI `3.4.19` com entrada `assets/auth.css`, saída `static/auth/auth.css`, minificação e conteúdo nos templates `login`, `cadastro`, `esqueci_senha`, `redefinir_senha`, `verificar_email`, `_campo_aceite_termos` e em `static/auth/auth.js`. O runtime Python não precisa de Node ou CDN para essas telas.

| Dependência | Alteração |
| --- | --- |
| Flask | `3.1.2 → 3.1.3`, correção de `Vary: Cookie`. [Advisory](https://github.com/pallets/flask/security/advisories/GHSA-68rp-wp8r-4726) |
| Werkzeug | `3.1.5 → 3.1.9`, correções de caminhos Windows. [Advisory](https://github.com/pallets/werkzeug/security/advisories/GHSA-g6x2-hccm-hh4m) |
| Requests | `2.32.5 → 2.33.1`, inclui a correção de extração em arquivo temporário a partir da 2.33.0. [Advisory](https://github.com/psf/requests/security/advisories/GHSA-gc5v-m9x4-r6x2) |
| limits | `5.8.0` passou de transitiva a direta. Substitui o Flask-Limiter na aplicação, permitindo decidir a ordem da verificação por IP e por conta e controlar o tratamento da indisponibilidade. |

O `pip-audit --strict -r requirements.txt` resolveu e verificou as dependências diretas e transitivas no ambiente Windows/Python 3.14 e não encontrou vulnerabilidades conhecidas. O `npm audit` também reportou zero vulnerabilidades na árvore temporária de geração dos assets. Repita a auditoria na imagem final de publicação, incluindo sistema operacional e bibliotecas nativas. Execute `pwsh -File tests/validar_aceites_local.ps1 -IncluirInfra` para as suítes de autenticação, privacidade e regressões 009–012. Rode `tests/validar_integridade_local.ps1` para a regressão 008 isolada.
