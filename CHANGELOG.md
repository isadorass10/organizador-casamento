# Changelog - Preparaí

Todas as alterações relevantes do Preparaí serão registradas neste documento.
## [0.9.2.1] - 2026-12-02

### Segurança
- Bloqueio temporário de novas contratações.
- Controle do checkout por variável de ambiente CHECKOUT_HABILITADO.
- Controle independente do webhook por variável ASAAS_WEBHOOK_HABILITADO.
- Bloqueio padrão quando as variáveis não estiverem configuradas.

### Interface
- Desabilitação temporária dos botões de contratação.
- Exibição da mensagem "Em breve" nos três planos.

### Validações
- Testes de bloqueio do checkout e webhook aprovados.
- Renderização dos botões desabilitados validada.
- Validação visual no navegador pendente.

## [0.9.2] - 2026-12-02

### Adicionado
- Página institucional Sobre o Preparaí.
- Página geral de funcionalidades.
- Páginas individuais de Convidados, Financeiro, Fornecedores e Checklist.
- Blog do Preparaí com cinco artigos iniciais sobre planejamento de casamento.
- Template reutilizável para publicação de novos artigos.
- Menu responsivo para dispositivos móveis.
- Metadados individuais para todas as páginas públicas.
- Dados estruturados específicos para páginas institucionais, funcionalidades e artigos.

### Melhorado
- Geração dinâmica do sitemap XML.
- Estratégia técnica de SEO e GEO.
- Navegação entre páginas públicas.
- Links internos entre artigos e funcionalidades.
- Acessibilidade do menu mobile.
- Controle de indexação das rotas públicas e privadas.
- Preservação da marca Preparaí na tradução automática do navegador.

### Validado
- Disponibilidade das 13 páginas públicas.
- Títulos e descrições individuais.
- URLs canônicas.
- Sintaxe JSON dos dados estruturados.
- Sitemap dinâmico.
- Tratamento de páginas inexistentes.
- Navegação responsiva.

### Impacto técnico
- Nenhuma alteração no banco de dados.
- Nenhuma alteração na integração com o Asaas.
- Nenhuma nova dependência externa.
- Nenhum custo adicional de infraestrutura.

## [0.9.1] - SEO e posicionamento digital

### Melhorias
- Otimização do título e da meta description.
- Configuração de URL canonical.
- Inclusão de Open Graph e Twitter Cards.
- Implementação de dados estruturados JSON-LD.
- Criação do robots.txt e sitemap.xml.
- Configuração de diretivas de indexação.
- Otimização dos títulos e conteúdos da Landing Page.
- Ampliação e atualização das perguntas frequentes.
- Padronização do posicionamento do Preparaí como plataforma online de planejamento de casamento.

### Correções
- Correção das informações sobre os períodos de acesso.
- Adequação das informações comerciais aos planos vigentes.
- Correção da hierarquia semântica dos títulos da Landing Page.


## [0.9.0] - Pré-lançamento

### Funcionalidades
- Dashboard de acompanhamento do casamento.
- Gestão de convidados.
- Gestão de fornecedores.
- Planejamento financeiro.
- Histórico de pagamentos.
- Checklist de tarefas.
- Perfil do casamento.
- Cadastro e autenticação de usuários.
- Período de teste gratuito de 7 dias.
- Planos de acesso de 6, 12 e 24 meses.
- Integração com Asaas em ambiente Sandbox.

### Melhorias
- Domínio próprio usepreparai.com.br.
- Banco de dados PostgreSQL no Railway.
- Atualização dos planos e FAQ da Landing Page.
- Inclusão do favicon em todas as páginas.
- Implantação do versionamento semântico.

### Pendências para a versão 1.0.0
- Aprovação da conta de produção do Asaas.
- Configuração dos pagamentos reais.
- Validação final do fluxo de contratação.
- Lançamento comercial.
