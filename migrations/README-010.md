# Migration 010 · Solicitações de exclusão de conta

A funcionalidade recebe solicitações, mostra um protocolo e encaminha a confirmação por e-mail. A rota exige uma sessão autenticada, a senha atual e CSRF no envio. O link fica em **Minha Conta**, na tela **Planos** e na tela de aceite para quem está com os Termos pendentes. O formulário independe da vigência do plano. O canal oficial continua disponível na Política de Privacidade.

## Preflight e publicação

1. Confirme no histórico que a 008 e a 009 já foram aplicadas. Em uma janela autorizada, execute `preflight-010-readonly.sql` com `psql -X -v ON_ERROR_STOP=1`. A transação é somente leitura e verifica a chave de usuários, os marcadores estruturais das migrations anteriores e a ausência da tabela e do índice da 010. Se houver divergência, investigue o schema e o histórico.
2. Em uma publicação futura, aplique `010_solicitacoes_exclusao_conta.sql` com `psql -X -v ON_ERROR_STOP=1` antes de disponibilizar a aplicação atualizada. Confirme que o usuário de execução já tem as permissões de leitura, inserção e atualização na nova tabela e que o remetente do Resend está configurado. Em caso de reversão da aplicação, preserve os pedidos já recebidos.
3. A suíte local roda com `pwsh -File tests/validar_aceites_local.ps1 -IncluirExclusao`. O runner usa PostgreSQL 18 em loopback, carrega somente o schema de teste e aplica a 008 e a 009 na cópia descartável antes do preflight e da 010. Os envios da 010 são simulados, e chamadas HTTP externas são bloqueadas durante os testes.

## Fila manual

Uma solicitação fica pendente enquanto `encerrado_em` estiver vazio. O prazo operacional é a data local de recebimento mais 15 dias corridos, com atendimento até o fim dessa data no fuso de São Paulo. O prazo continua correndo se o e-mail falhar. Use acesso operacional restrito para acompanhar a fila em ordem de vencimento:

```sql
SELECT protocolo, usuario_id, solicitado_em, prazo_em, confirmacao_enviada_em
FROM public.solicitacoes_exclusao_conta
WHERE encerrado_em IS NULL
ORDER BY prazo_em, solicitado_em;
```

- Use o protocolo para localizar o caso. Confirme a identidade antes de fornecer informações ou executar ações e mantenha os detalhes do atendimento em canal de acesso restrito.
- O e-mail é submetido depois do commit e só pelo envio que criou a solicitação. `confirmacao_enviada_em` registra a aceitação pelo serviço de e-mail, sem comprovar entrega. Se estiver vazio, reconcilie o protocolo com o provedor antes de enviar uma confirmação manual, pois o provedor pode ter aceitado o envio antes de uma queda ou timeout. O protocolo e o prazo continuam visíveis para o titular.
- Antes de concluir, verifique o plano contratado, trate separadamente cancelamento e eventual reembolso pelos canais autorizados e informe o titular sobre a perda de acesso, os efeitos no período de acesso remanescente e a decisão sobre retenção. A abertura do pedido não altera a conta, o plano nem os pagamentos.
- Identifique os dados cuja conservação tenha obrigação legal ou outra finalidade autorizada pela política aplicável. Documente a finalidade, a categoria, o prazo e o acesso permitido em registro restrito. A 010 não executa expurgo, anonimização ou cancelamento. O tratamento manual deve seguir um procedimento aprovado que considere também o histórico de aceites da 009 e demais vínculos da conta.
- Registre o desfecho no atendimento e preencha `encerrado_em` somente após a conclusão do caso. Uma futura exclusão física, se autorizada e executada por procedimento próprio, remove o vínculo de usuário desta tabela via chave estrangeira, preservando o protocolo para a retenção aplicável. Revise também a retenção dos próprios protocolos conforme a política.
