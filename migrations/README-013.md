# Migration 013 · Titularidade dos avisos de retenção

A 013 garante que a assinatura indicada no aviso pertence ao usuário indicado no mesmo registro. Ela cria uma chave única em `assinaturas(id, usuario_id)`, instala a FK composta em `retencao_avisos(assinatura_recente_id, usuario_id)` e substitui a FK simples da assinatura. A FK direta ao usuário e a unicidade por ciclo continuam em vigor.

Execute o preflight `preflight-013-readonly.sql` com `psql -X -v ON_ERROR_STOP=1` apenas em uma conexão autorizada e após conferir o histórico 008 a 012. O preflight roda em transação somente leitura e interrompe com mensagem genérica se houver incompatibilidade de titularidade. Investigue as linhas divergentes com acesso restrito e obtenha aprovação para reconciliar o histórico. Nenhum aviso é corrigido automaticamente.

A migration roda em transação, adquire travas exclusivas nas duas tabelas e revalida a titularidade sob trava. Reserve uma janela para evitar concorrência com assinaturas e preparação de avisos. Em caso de timeout, confira transações ativas e repita o preflight antes de nova tentativa. Datas históricas de assinatura, previsões e histórico de tentativas são preservados, e os novos envios e a exclusão de dados continuam fora do escopo.

Para reproduzir a validação local, use `pwsh -File tests/validar_aceites_local.ps1 -IncluirIntegridade`. A suíte simula divergência anterior, falha de DDL e rollback, aplica a 013, exercita inserções concorrentes e testa a aplicação sobre o esquema final. A regressão independente da 008 roda com `pwsh -File tests/validar_integridade_local.ps1`.
