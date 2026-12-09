# Pacote 04 · Integridade e regressão

A [migration 013](migrations/README-013.md) impõe a titularidade da assinatura referenciada em cada aviso de retenção. A suíte usa contas fictícias autenticadas por rotas normais. Confere os registros do titular antes e depois de requisições de outra sessão e cobre leitores, IDs nas rotas, dados enviados no corpo e vínculos de categoria e fornecedor. A conta interna fictícia tem trial expirado, nenhuma cobrança e uma assinatura interna ativa cuja data de término também está no passado. A verificação de e-mail e o aceite são exigidos antes de testar o acesso integral.

A rota de inclusão de tarefa passa pelo mesmo controle de acesso por assinatura que a leitura, a conclusão e a exclusão de tarefas. Minha Conta e o canal de direitos permanecem disponíveis quando um trial expira.

## Situação dos achados originais

A classificação se refere ao código e aos testes locais. Os pontos que dependem de implantação constam como parciais quando ainda podem expor o risco em produção.

| Achado | Situação | Evidência ou pendência |
| --- | --- | --- |
| Origem do link de recuperação | Corrigido | Origem HTTPS canônica e hosts autorizados; validar a cadeia de ingressos antes de publicar. |
| Sobrevivência de cookies e sessões após alterações | Corrigido | Sessões revogáveis usam estado no banco; regressão de revogação dos Pacotes 01 e 03. |
| Troca de e-mail sem reautenticação ou prova de posse e cadastro sem verificação | Corrigido | Senha atual, prova de posse, alerta ao endereço anterior e nova verificação após cadastro. Revalidar entrega e reconciliação do alerta. |
| Retorno prematuro na alteração de senha | Corrigido | POST de Minha Conta validado nas regressões. |
| Consumo não atômico do token de recuperação | Corrigido | Consumo transacional e teste concorrente. |
| Limitação apenas por IP e memória local | Corrigido | Janelas por IP e conta, Redis obrigatório em produção e falha fechada. Validar compartilhamento e endereços da topologia real. |
| Cookies, HTTPS, cache e depurador | Parcialmente corrigido | Controles implementados e testados no Flask. Terminação TLS, cache e configuração do servidor ainda exigem validação externa. |
| Enumeração de contas | Parcialmente corrigido | Respostas uniformes e hash fictício no login. O envio do e-mail ainda pode produzir diferenças de tempo. |
| Rotas privadas, IDOR, CSRF e SQL | Corrigido | Controles preexistentes preservados. Testes de dois titulares e correção da autorização de escrita do checklist após expiração. |
| Arquivos legados servidos publicamente | Parcialmente corrigido | A aplicação bloqueia a árvore de uploads. Confirmar bloqueio e invalidação do cache na borda e inventariar cópias. |
| Validação e consumo de armazenamento pelo upload | Corrigido | A rota residual foi retirada no Pacote 02. |
| CPF armazenado em texto | Pendente | Minimização, justificativas de guarda, exportações e backups precisam de validação antes de habilitar pagamentos. |
| Dados em logs e URLs de recuperação | Parcialmente corrigido | Logs da aplicação sanitizados e tokens fora do caminho HTTP. Falta validar proxy, CDN, WSGI, banco e APM. |
| Injeção de HTML em e-mail | Corrigido | As mensagens de autenticação usam texto simples. |
| Scripts externos e ausência de CSP | Parcialmente corrigido | CSP estrita e assets locais na autenticação. As demais páginas conservam CSP base e podem carregar scripts externos. |
| Precedência de ambiente e TLS do PostgreSQL | Parcialmente corrigido | Configuração injetada tem precedência e conexão externa exige `verify-full`. Confirmar certificado e hostname na infraestrutura final. |
| Werkzeug vulnerável em Windows | Corrigido | Dependência atualizada para 3.1.9 no Pacote 03. |
| Flask e Requests com advisories | Corrigido | Dependências atualizadas para 3.1.3 e 2.33.1; repetir a auditoria na imagem de publicação. |
| Ordem de eventos financeiros após a 008 | Pendente | As constraints relacionais não controlam transições de estado nem ordenação do provedor. |
| Ordem de implantação da 009 e 010 | Parcialmente corrigido | Preflights e regressões locais cobrem a sequência. Aplicar as migrations antes da troca de código em publicação autorizada. |
| FK de titularidade dos avisos da 011 | Corrigido | FK composta 013 recusou divergências, inclusive sob concorrência, e preservou a unicidade do ciclo. |
| Saídas operacionais da 010 e da 011 | Parcialmente corrigido | A 011 emite só resumo técnico. A confirmação da 010 ainda exige reconciliação manual após falhas entre commit e entrega. |
| Restrições de unicidade e titularidade das migrations 008 a 011 | Corrigido | Controles preexistentes preservados e revalidados no esquema final. |

## Bloqueios comerciais da v1.0.0

A habilitação do checkout e do webhook Asaas fica condicionada ao fechamento destes quatro pontos. O Pacote 04 preserva o fluxo financeiro e os flags que estão desabilitados por padrão.

1. **Ordem dos eventos.** Definir regras de precedência e transições permitidas. Eventos diferentes do mesmo pagamento podem chegar fora de ordem, apesar da deduplicação por ID do evento. Validar convergência de estado em sequência normal, invertida e concorrente.
2. **Estornos.** Definir o tratamento para estorno total e parcial, eventos tardios e renovação simultânea. Garantir que um evento antigo não reative uma assinatura estornada nem afete outra assinatura ou o acesso interno. Testar com valores e eventos fictícios.
3. **Idempotência de cobranças.** Garantir uma operação estável para reenvio, concorrência e timeout ambíguo. A unicidade de IDs e referências no banco não impede duas criações remotas antes da gravação local. Validar conciliação pelo identificador interno e recuperação segura antes de retentar.
4. **CPF.** Confirmar a proposta de reutilizar o ID de cliente do Asaas e usar CPF apenas quando necessário. Decidir proteção e conservação de CPFs existentes, backups e exportações com validação jurídica e operacional. Consulte [a proposta do Pacote 02](SEGURANCA-PACOTE-02.md).

## Antes da publicação

Valide o preflight 013 no ambiente autorizado com um plano de rollback e janela de locks. Verifique também os itens de proxy, Redis, TLS do banco, cache, entrega de e-mail e inventário de arquivos dos Pacotes 01–03. Mantenha o acesso interno sem dependência de pagamento e valide o processo de autenticação e aceite para esses titulares usando ambiente e dados autorizados. O procedimento local não usa a assinatura nem o casamento de nenhuma conta real.
