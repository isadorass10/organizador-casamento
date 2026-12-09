# Pacote 02 · Privacidade e arquivos

## Arquivos legados

A aplicação retirou a rota de upload e responde com 404 para a árvore `static/uploads`, inclusive para grafias alternativas e segmentos codificados. Os demais assets continuam sob a rota estática do Flask. Nenhum arquivo ou registro histórico foi removido.

Antes de uma publicação autorizada, confirme que proxy, CDN e servidor estático aplicam o mesmo bloqueio, inclusive se entregarem arquivos diretamente sem passar pelo Flask. Invalide caches compartilhados dos endereços antigos e valide o bloqueio externo com arquivos fictícios. O bloqueio da aplicação não alcança cópias que tenham sido baixadas anteriormente.

### Inventário futuro, somente leitura na primeira etapa

1. Liste os volumes, diretórios, backups e eventuais cópias na CDN. Registre localização, contagem, tamanho e datas em inventário restrito. Evite abrir o conteúdo dos arquivos e imprimir caminhos completos em logs compartilhados.
2. Compare os nomes do armazenamento com `casamentos.foto_capa` e o campo legado `usuarios.foto_casal`. Use o prefixo do usuário e o sufixo aleatório como indícios. Confirme o vínculo, sensibilidade e origem antes de agir. Separe os arquivos referenciados, os órfãos e os que não puderem ser atribuídos.
3. Verifique links simbólicos, aliases do servidor estático, cópias fora de `static/uploads` e restaurações de backup. Decida a retenção e o destino com o responsável por privacidade. Execute qualquer movimentação, exclusão de arquivo ou limpeza de campo do banco em mudança autorizada separadamente.

## Proposta de minimização do CPF

O [cadastro de cliente do Asaas](https://docs.asaas.com/reference/criar-novo-cliente) exige `cpfCnpj` para o pagador nacional no fluxo adotado. [Cobranças posteriores](https://docs.asaas.com/reference/criar-nova-cobranca) usam o identificador do cliente no campo `customer`. O [guia de cadastro](https://docs.asaas.com/docs/criando-um-cliente) recomenda persistir o identificador retornado e reutilizá-lo.

No Preparaí, o checkout atual solicita e grava o CPF antes da cobrança. O helper também valida e reenvia o CPF em uma atualização do cliente existente. Isso é uma dependência do fluxo local. A API documentada não exige CPF novamente para criar a cobrança de um cliente já identificado.

Depois de aprovação específica, a proposta é:

1. Para uma conta com `asaas_customer_id` válido no mesmo ambiente, reutilize o ID e dispense a recolha de CPF no checkout. Trate atualização cadastral separadamente e envie somente os campos necessários.
2. Para uma conta sem vínculo, solicite o CPF no primeiro cadastro no Asaas, valide no servidor e use o valor apenas na chamada. Persista o ID do cliente. Em resposta inconclusiva, reconcilie pelo identificador interno enviado em `externalReference` antes de repetir a criação. Valide duplicatas, IDs inválidos, reprocessamento e atualização cadastral em ambiente autorizado e com dados de teste.
3. Inventarie os pontos que ainda leem a coluna, as exportações, os backups e os requisitos fiscais. Avalie a necessidade de conservar os CPFs já existentes antes de propor uma migration ou procedimento específico. Este pacote preserva o esquema, os CPFs existentes e o comportamento de faturamento.

## Logs e respostas

Os eventos da aplicação usam um nome interno, código de erro, status externo quando aplicável, SQLSTATE quando disponível e uma correlação aleatória gerada no servidor. A correlação da requisição aparece em `X-Request-ID`. Os eventos não incluem o texto das exceções, corpos do Asaas, identificadores externos de pagamento, endereços de e-mail, protocolos de exclusão, senhas ou tokens. O diagnóstico local do servidor registra o status HTTP sem caminhos nem endereços de cliente. O endpoint de webhook preserva o status HTTP e o indicador de recebimento ou duplicidade e deixa de ecoar os identificadores recebidos.

Revise separadamente os logs de proxy, CDN, servidor WSGI externo, banco e APM. Desative captura de corpos, cabeçalhos de autenticação, cookies e caminhos sensíveis, e trate logs históricos conforme a política aprovada. O pacote não altera logs já produzidos. Mantenha as informações de conta disponíveis apenas nos fluxos autenticados que precisam delas.

O comando `python -m retencao` retorna apenas situação, ID interno do aviso, tentativa e motivo. Seu uso programático ainda pode gerar a mensagem em memória. Trate esse resultado como dado pessoal e mantenha a massa de teste separada de filas ou provedores. A suíte do pacote pode ser repetida com `pwsh -File tests/validar_aceites_local.ps1 -IncluirPrivacidade`. A suíte 008 usa o runner de integridade separado e simula o Asaas.
