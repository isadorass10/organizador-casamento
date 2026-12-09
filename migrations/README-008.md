# Correção 008 no Preparaí

A 008 parte da estrutura auditada em produção e testes. Ela valida os vínculos existentes, torna obrigatórios os três campos de cobrança que ainda aceitam NULL, cria unicidade para o ID Asaas e a referência externa e instala as chaves compostas de assinatura e fornecedor. A exclusão de uma categoria pelo banco limpa somente `categoria_id` dos fornecedores vinculados. A rota existente continua bloqueando a exclusão de categorias em uso.

`criado_em` usa a hora da inserção para cobranças novas. As duas datas permanecem NULL em registros anteriores até que haja uma confirmação observada pelo webhook, quando aplicável. `confirmado_em` registra o instante em que o Preparaí processa pela primeira vez o evento que libera a assinatura, na confirmação do cartão ou no recebimento. Um estorno conserva esse instante. As colunas são `timestamptz` e a migration não muda a configuração das sessões.

## Reconciliação do histórico

- **001–003.** A estrutura efetiva de assinaturas é a baseline auditada. A 001 descreve outra estrutura, inclusive `pagamento_id` textual. As 002 e 003 contêm concessões de acesso e trial. Arquive os arquivos como referência do histórico e não os execute como parte da 008.
- **004–006.** Preserve os arquivos e qualquer registro de execução. A auditoria desta entrega não certifica os índices legados de e-mail normalizado e de cliente Asaas. Se forem necessários, compare o catálogo, valide os dados e trate as diferenças em revisão própria.
- **007.** A tabela já existe na baseline, porém `CREATE TABLE IF NOT EXISTS` não ajusta colunas de uma tabela existente. Aplique apenas a 008 para esta correção. Instalações com a 007 integralmente aplicada ou timestamps pré-existentes precisam de comparação de schema e histórico antes de adotar a 008.
- **Registro de aplicação.** Para bancos já existentes, registre a baseline real e o resultado da 008 no mecanismo de controle adotado. Preserve as entradas antigas que já existirem e não marque 001–007 como executadas com base apenas na presença das tabelas. Um novo ambiente pode ser provisionado a partir de um snapshot versionado de schema validado e seguir com migrations incrementais a partir dessa baseline. Os dados de demonstração e concessões de acesso ficam fora do provisionamento do schema.

## Aplicação futura

1. Com aprovação para o ambiente escolhido, confirme o banco e o schema `public`, PostgreSQL 15 ou superior e um backup restaurável. Compare a estrutura com a baseline auditada. Reproduza primeiro em um clone descartável.
2. Reserve uma janela para a migração. A 008 usa locks exclusivos nas quatro tabelas, incluindo bloqueio de leituras, com espera de até cinco segundos por lock. A construção dos índices e a validação das FKs podem aumentar a duração da janela conforme o volume.
3. Aplique apenas a 008 com `psql -X -v ON_ERROR_STOP=1 -f migrations/008_integridade_pagamentos_categorias.sql` na conexão já verificada. Se houver erro, a transação é revertida. Corrija a causa identificada antes de tentar de novo. Depois de um commit bem-sucedido, o mesmo arquivo é intencionalmente recusado pelo preflight, sem alterações. Em caso de perda de conexão, confira a presença das duas colunas e das novas constraints no catálogo antes de registrar a execução ou tentar novamente.
4. Publique o código após a 008. Coordene a janela para reduzir o intervalo em que o webhook antigo pode processar confirmações sem registrar o timestamp. Para reverter apenas a aplicação, volte o código e mantenha a 008 aplicada. Para desfazer também o schema depois do commit, planeje uma reversão revisada ou recuperação de backup, preservando os timestamps e as escritas ocorridas após a aplicação.

A unicidade protege IDs e referências persistidos. Duas solicitações concorrentes que criem cobranças distintas no Asaas ainda podem produzir dois IDs válidos. A entrega preserva as regras atuais de ordenação de eventos do webhook.

## Validação local

Em PowerShell, execute `./tests/validar_integridade_local.ps1` a partir da raiz, com PostgreSQL 18 e o ambiente Python em `venv` instalado. O script inicia um cluster novo em `127.0.0.1:56483`, carrega apenas o schema de `preparai_schema.sql` e usa fixtures sintéticas. O teste intercepta as chamadas ao Asaas e o carregamento de `.env`. O servidor é encerrado ao final e o diretório temporário fica disponível para inspeção.
