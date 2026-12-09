# Migration 009 · Aceite dos Termos de Uso

A migration cria `public.aceites_termos` vazia. Cada linha vincula um usuário à versão dos Termos aceita, à versão da Política de Privacidade apresentada e ao instante registrado pelo PostgreSQL. O formulário registra ciência da Política de Privacidade. O registro não é usado como consentimento para tratamento de dados e não armazena IP.

## Preflight

A baseline esperada já inclui a 008. Confira o histórico de migrations e execute `preflight-009-readonly.sql` com `psql -X -v ON_ERROR_STOP=1` na conexão que estiver autorizada para a mudança. O preflight é somente leitura e verifica a ausência da tabela de aceites, o tipo da chave de usuários e as chaves estrangeiras introduzidas pela 008. Em caso de divergência, investigue o histórico e a estrutura. A 008 só é aplicada pelo runner ao banco descartável recém-criado.

Em uma publicação futura, aprove primeiro os textos atualmente marcados como minutas. Aplique a 009 com `psql -X -v ON_ERROR_STOP=1` antes de ativar a aplicação atualizada, em uma janela coordenada para evitar cadastros atendidos pela versão antiga. A migration é transacional e falha se a tabela já existir. Em caso de reversão da aplicação, preserve a tabela e seus registros.

## Versões e fluxo

- `VERSAO_TERMOS` e `VERSAO_PRIVACIDADE` em `app.py` são independentes entre si e do arquivo `VERSION`. Vincule cada versão ao texto publicado e preserve a revisão correspondente no histórico do repositório. Use identificadores inéditos ao publicar novas revisões.
- Para exigir novo aceite, atualize a versão dos Termos. Uma atualização isolada da versão da Política de Privacidade passa a ser registrada nos próximos aceites exigidos pelos Termos. A validação do formulário compara ambas as versões para rejeitar envios de uma página desatualizada.
- O cadastro persiste conta, aceite, casamento, categorias e trial na mesma transação. Contas existentes, inclusive internas, encontram o formulário no próximo acesso autenticado a uma rota restrita. Páginas públicas, redefinição de senha, logout e webhook continuam acessíveis. Após o aceite de uma conta existente, o destino é o painel.
- A restrição única por usuário e versão dos Termos mantém o primeiro registro, inclusive em envios simultâneos. O histórico permanece vinculado ao usuário pela chave estrangeira, sem exclusão em cascata. Qualquer procedimento futuro de exclusão física de contas deverá tratar os registros vinculados segundo a política de retenção aplicável.

## Testes locais

Execute `pwsh -File tests/validar_aceites_local.ps1` com PostgreSQL 18 instalado e as dependências Python do projeto disponíveis em `.venv`. O runner inicializa um cluster temporário exclusivo em loopback na porta 56489, carrega somente `preparai_schema.sql`, aplica a 008 nessa cópia vazia, roda o preflight e aplica a 009 pela suíte. A suíte usa credenciais fictícias e bloqueia chamadas HTTP externas e envio de e-mail. O runner para o cluster e remove o diretório temporário ao terminar.
