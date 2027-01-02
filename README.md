# FinTrack API

[![CI](https://github.com/oliveiraalucaas/fintrack-api/actions/workflows/ci.yml/badge.svg)](https://github.com/oliveiraalucaas/fintrack-api/actions/workflows/ci.yml)
[![CodeQL](https://github.com/oliveiraalucaas/fintrack-api/actions/workflows/codeql.yml/badge.svg)](https://github.com/oliveiraalucaas/fintrack-api/actions/workflows/codeql.yml)
![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
[![Cobertura](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/oliveiraalucaas/fintrack-api/badges/coverage.json)](https://github.com/oliveiraalucaas/fintrack-api/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue)](LICENSE)

API REST de finanças pessoais em **Python + FastAPI**. Você importa o extrato do banco (CSV ou OFX), a API categoriza os gastos sozinha e devolve relatórios e o acompanhamento de metas de orçamento.

**🔗 API no ar:** https://fintrack-api-psi.vercel.app/docs

**🖥️ Interface web:** https://lom-fintrack-api.streamlit.app (botão "Entrar com a conta demo")

> **Teste agora:** no Swagger, clique em **Authorize** e entre com `demo@fintrack.dev` / `demo1234`. O usuário demo tem 6 meses de dados fictícios, participa como editor do workspace **Casa**, dividido com uma segunda pessoa fictícia, e é recriado a cada deploy. Para agir na Casa, mande o `id` dela (veja `GET /workspaces`) no cabeçalho `X-Workspace-Id`.

![Swagger da FinTrack API](docs/screenshots/swagger-overview.png)

## Funcionalidades

- **Autenticação JWT**: cadastro e login (fluxo OAuth2 password, que funciona no botão Authorize do Swagger), senhas com hash Argon2id
- **Login com o Google** (`POST /auth/google`): a API valida o ID token do Google (assinatura RS256 com as chaves públicas do Google, `aud`, `iss`, validade e e-mail verificado), cria a conta no primeiro acesso e continua com **uma conta por e-mail**
- **Workspaces** (`/workspaces`): os dados ficam em ambientes separados. Todo cadastro ganha o workspace "Pessoal", e dá para criar outros (ex.: "Casa") com contas, categorias, regras, metas e planejamento próprios
  - Cada membro tem um papel: **dono**, **admin**, **editor** ou **leitor** (leitor só consulta; editor para cima lança e edita)
  - O cabeçalho `X-Workspace-Id` escolhe o workspace de cada requisição; sem ele, vale o padrão da pessoa
  - **Planejamento a dois**: transações, lançamentos e importações mostram quem lançou (`created_by_name`, com filtro `created_by` nos lançamentos), e o salário fixo é de cada membro: o resumo do mês soma o de todos e mostra o de cada um (`salary_by_member`). Quem sai do workspace leva o salário junto
  - **Convites por link** (`POST /workspaces/{id}/invites`): valem 7 dias, uma vez só e só para o e-mail convidado. O link vai por e-mail pelo Resend (respeitando a lista de permitidos); se o e-mail não sair, a tela mostra o link e o motivo, e o convite vale do mesmo jeito. Quem entra com o Google vê o convite sem o link (`GET /invites/mine`), já que o login do Google volta ao app sem o endereço original. Também dá para mudar papéis, remover membros, sair, transferir a posse e excluir o workspace
  - **Demo compartilhado**: a conta demo é editora da "Casa", com conta conjunta, gastos lançados pelas duas pessoas e o salário de cada uma. Como ela é pública, não cria, altera nem sai de workspaces e não participa de convites (403), para um visitante não estragar o demo dos outros
- **Exclusão de conta** (`DELETE /users/me`): apaga a conta e os workspaces de que ela é dona, com todos os dados em cascata, além do contador de login por e-mail. Quem é dono de um workspace com outros membros precisa transferir a posse antes (409), e a conta demo é protegida. [Política de privacidade](https://fintrack-api-psi.vercel.app/privacidade) e [termos de uso](https://fintrack-api-psi.vercel.app/termos) servidos pela própria API
- **Painel da administração do sistema** (`GET /admin/stats`): totais gerais (contas, contas novas, workspaces, compartilhados, lançamentos, transações e importações), sem a demo pública e sem nenhum nome, e-mail ou valor. Liberado para quem entra com o **Google** usando um e-mail de `ADMIN_EMAILS`; na interface, aparece a página **Admin**
- **Painel personalizável** (`/users/me/dashboard`): cada pessoa escolhe quais quadros e números aparecem no Painel e em que ordem. O layout fica na conta (vale no computador e no celular); quem nunca mexeu vê o padrão, `DELETE` volta a ele e um quadro que deixar de existir é ignorado sem quebrar nada. Na conta demo, que é pública, a escolha vale só na visita
- **Resumo diário por e-mail** (`/users/me/notifications`): quem liga os avisos recebe, por volta das 8h, as contas que vencem nos próximos dias (1 a 7, padrão 3), as atrasadas e as metas estouradas, de todos os seus workspaces. A **Vercel Cron** chama `GET /cron/notifications` uma vez por dia com `CRON_SECRET`; cada aviso fica registrado, então nada se repete, e um envio que falhou volta no dia seguinte. O envio é pelo **Resend**, com link de "parar de receber" (pede confirmação, e o descadastro de um clique do Gmail funciona) e um botão de e-mail de teste. O envio pelo **WhatsApp** está **pausado**: o código (CallMeBot e Cloud API da Meta) fica pronto e testado em `app/services/whatsapp.py`, desligado da tela e da Cron, com o passo a passo para religar. Como o projeto é de portfólio e não tem domínio próprio, o envio fica restrito às contas de `EMAIL_ALLOWLIST`
- **Rate limiting**: login (10/min por IP e 30 a cada 15 min por e-mail), cadastro (5/h por IP) e importação (30/h por usuário), com resposta 429 e `Retry-After`
- **Contas e transações**: CRUD com saldo calculado, filtros (período, conta, categoria, receita/despesa, busca) e paginação
- **Transferência entre contas** (`GET /transactions/transfers/suggestions`, `POST /transactions/transfers`, `is_transfer` no `PATCH`): a fatura do cartão paga pela conta corrente, com os dois extratos importados, aparece como gasto na corrente e crédito no cartão, e as compras já estão no cartão. A API sugere os pares (mesmo valor, contas diferentes, até 5 dias entre as datas, cada transação em um par só) e marca os dois lados de uma vez, tudo ou nada. Uma transferência continua no saldo de cada conta, mas sai das receitas, despesas, metas, relatórios e do resumo do mês, e não pode pagar uma conta do mês. Na demo, as faturas pagas já vêm marcadas
- **Aviso da fatura contando duas vezes** (`GET /transactions/transfers/bill-warnings`, `POST /transactions/{id}/bill-as-transfer`): se o pagamento da fatura foi ligado a uma conta do mês e as compras do cartão já estão no sistema, o mesmo gasto conta duas vezes. A API reconhece a fatura (gasto fora do cartão, compras no cartão no ciclo e o texto falando em fatura/cartão ou o mesmo valor creditado num cartão em até 5 dias) e corrige em um passo: exclui a conta só daquele mês e marca o pagamento, e o crédito no cartão se já veio, como transferência. As sugestões de ligação em Meu mês também marcam esses casos (`card_bill`) e vêm desmarcadas
- **Importação de extratos**:
  - CSV da conta e da fatura do Nubank, OFX e CSV genérico, com o formato detectado sozinho
  - Aceita UTF-8 ou Latin-1, separador `,` ou `;` e valores como `1.234,56`
  - Reimportar o mesmo arquivo **não duplica** transações
  - Linhas com erro são relatadas uma a uma, sem derrubar o arquivo inteiro
  - Toda importação pode ser desfeita
- **Categorização automática**:
  - 80 regras padrão em PT-BR (iFood, Uber, Netflix, farmácia...) e regras editáveis pelo usuário
  - A comparação ignora acentos e o sinal do valor é respeitado
  - Categorizações manuais nunca são sobrescritas
  - **Sugestão de regras**: estabelecimentos que você categorizou à mão 2+ vezes viram regras sugeridas (`GET /rules/suggestions`)
- **Relatórios com pandas**: resumo do período com taxa de poupança, gastos por categoria, evolução mês a mês e maiores despesas
- **Metas de orçamento**: limite mensal por categoria, com status `ok`, `warning` (a partir de 80%) ou `exceeded`
- **Planejamento mensal** (`/planning`): contas a pagar, entradas previstas e valores **a receber de outras pessoas**, com valor previsto, valor real e status (pendente/pago)
  - Compras parceladas viram uma linha por parcela, uma por mês (da parcela atual até a última); só a atual leva o valor real e o status informados
  - **Salário fixo** editável (`PUT /planning/salary`): o valor salvo vale no mês escolhido e nos seguintes, até a próxima mudança; os meses anteriores não mudam (um aumento em março não altera janeiro). Entra sozinho nas entradas de cada mês
  - Resumo do mês: entradas, renda total (entradas + a receber), despesas, saldo atual, previsão de sobra, % da renda comprometida, a receber por pessoa e evolução do saldo
  - **O mês soma o extrato**: as transações que não pagaram nenhum lançamento entram no resumo como gasto ou receita avulsa (`statement_income`, `statement_expenses`). Ligar uma transação ao lançamento que ela pagou (`PATCH /transactions/{id}` com `planned_entry_id`) marca o lançamento como pago com o valor dela, e ela não soma de novo. `GET /planning/matches` sugere esses pares (descrição parecida com valor próximo, ou mesmo valor perto do vencimento) e `POST /planning/matches` liga vários de uma vez, tudo ou nada. O depósito na categoria Salário não soma nos meses que já têm salário fixo
  - Veio de uma planilha Google Sheets + Apps Script que eu usava: mesmas fórmulas, com correções (31/01 + 1 mês cai em 28/02, não em 03/03; o resumo abre no mês atual, não no último mês com parcelas)
  - **Importação da planilha** (`POST /planning/import`): o .xlsx baixado do Google Sheets, com as abas Lançamentos e A_Receber, vira lançamentos (uma linha por parcela, e as parcelas da mesma compra numa série). Tem prévia (`dry_run`), recusa a planilha inteira se alguma linha tiver erro (com aba, linha e motivo) e pula o que já está no workspace, então dá para reenviar sem duplicar. Cada importação fica no histórico (`GET /planning/imports`) e pode ser desfeita (`DELETE /planning/imports/{id}`), o que apaga só os lançamentos que ela criou
  - **Modelo de planilha** (`GET /planning/import/template`, sem login): .xlsx com as abas Lançamentos e A_Receber já com os cabeçalhos certos, listas de opções em Tipo e Status e uma aba "Como preencher" com exemplos. É gerado a partir das colunas que o importador aceita, e um teste preenche o modelo com os próprios exemplos e passa pelo importador, para os dois não se desencontrarem
- **Exportação**: relatório do período em **Excel** (resumo, categorias, mensal e todas as transações) ou **PDF** (tabelas e gráfico mensal) em `GET /reports/export`

![Relatório de gastos por categoria no Swagger](docs/screenshots/swagger-report-by-category.png)

## Interface web (Streamlit)

A pasta [`frontend/`](frontend/) tem uma interface em **Streamlit 1.69** que consome a API, no ar em **https://lom-fintrack-api.streamlit.app** (Streamlit Community Cloud). Dá para entrar com a conta demo (botão principal da tela de entrar), com e-mail e senha ou com o Google. O menu tem cinco itens (os endereços antigos, como `/planejamento` e `/transacoes`, continuam abrindo a página nova):

- **Hoje** (página inicial): o que pede ação agora, cada item com o botão ao lado. Contas atrasadas ou que vencem em 7 dias (**Paguei**), transações do mês sem categoria (**Categorizar**), metas perto do limite (**Ver**) e o resumo do mês (os mesmos números de Meu mês). Quem acabou de criar a conta vê os primeiros passos que faltam.
- **Painel:** receitas, despesas, saldo e taxa de poupança comparados com os mesmos dias do mês anterior (com minigráfico dos últimos 6 meses), despesas por categoria, receitas e despesas por mês, metas do mês (criadas e ajustadas no próprio card) e maiores despesas. Clicar numa barra ou numa meta abre as transações daquela categoria. O relatório em Excel ou PDF sai do botão **Baixar relatório**. O botão **Personalizar** escolhe os números do topo (até 6, incluindo Renda do mês, Sobra prevista, A receber e Receitas extras, que vêm do Meu mês) e quais quadros aparecem (também Contas a pagar, Saldo por conta, Receitas extras do mês e Evolução do saldo), com setas para mudar a ordem e **Restaurar padrão**; a escolha fica na conta.
- **Meu mês** (antes Planejamento): tudo do mês num lugar só. Salário fixo, contas e parcelas, receitas extras, valores a receber de outras pessoas e os gastos avulsos do extrato, com previsto e real, em abas (Despesas, Receitas extras, A receber, Evolução do saldo). As **receitas extras** (freelas, bicos, vendas) contam só no mês em que entram, diferente do salário fixo, e a aba tem um botão que já abre o Adicionar em Receita. Os cartões do topo mostram de onde vem a renda (salário fixo + extras + extrato) e quanto das despesas veio do extrato. O status pago/pendente muda direto na tabela; em "Corrigir ou excluir um lançamento" dá para mudar qualquer campo, desfazer um pagamento lançado por engano e excluir só a parcela ou a compra toda (a confirmação diz o nome do que vai sumir). A planilha do Google Sheets pode ser importada com prévia, histórico e desfazer. Quando o extrato parece ter pago uma conta do mês (mesma descrição ou mesmo valor perto do vencimento), um quadro em Meu mês sugere ligar os dois: a conta fica paga com o valor do extrato e o gasto não conta duas vezes. No Extrato, "Pagou qual conta do mês?" liga ou solta uma transação à mão, e logo depois de importar um extrato aparece o atalho para revisar as ligações.
- **Extrato** (antes Transações): o que passou pelas contas, com filtros (texto, categoria, tipo, só sem categoria) e paginação, categoria editada direto na tabela, e conta, data, descrição, valor e observações corrigidos (ou a transação excluída) em "Corrigir ou excluir uma transação"; importação de extratos CSV/OFX que termina mostrando o que ficou sem categoria e as regras sugeridas, com histórico e desfazer; regras de categorização e teste de uma descrição. Um quadro no topo da lista mostra os pares que parecem transferência entre as suas contas, para marcar de uma vez; em "Corrigir" dá para marcar ou desmarcar uma transação só (guardar na poupança, por exemplo), e a lista mostra quais são transferências.
- **Configurações:** membros e convites por link, contas e categorias, e a sua conta (sair e excluir).

O botão **Adicionar**, no topo de cada página, abre uma janela com duas opções: **Despesa ou receita** (paga ou a pagar, parcelada ou não, com a categoria, que pode ser criada ali mesmo) e **A receber**. O que já foi pago de uma conta vira também a transação dessa conta, ligada ao lançamento: aparece no Painel e conta uma vez só no mês (`account_id` em `POST /planning/entries`). A barra lateral tem o **workspace**, o **mês** (vale para todas as páginas e fica no endereço, `?mes=`, com a opção de um período personalizado) e o **Como usar**, um guia de oito passos com um botão "Ir para lá" em cada um; ele abre sozinho na primeira entrada da demo e de quem ainda não cadastrou nada.

Quem é leitor vê tudo sem os botões de edição. Com a conta demo, troque para o workspace **Casa** para ver o planejamento a dois: quem lançou cada gasto e a renda somando o salário das duas pessoas. O tema (azul, fonte IBM Plex Sans) segue o modo claro ou escuro do aparelho, e as telas foram conferidas no computador e no celular.

![Demonstração da interface: entrar com a demo, guia Como usar, Hoje, Painel, Transações e planejamento a dois](docs/screenshots/demo.gif)

![Hoje: contas a pagar com Paguei, transações sem categoria, metas perto do limite e resumo do mês](docs/screenshots/streamlit-hoje.png)

![Como usar: oito passos, cada um com o botão Ir para lá](docs/screenshots/streamlit-como-usar.png)

![Painel: indicadores com comparação e gráficos clicáveis](docs/screenshots/streamlit-painel.png)

![Transações: filtros por texto, categoria e tipo, com a categoria editável na tabela](docs/screenshots/streamlit-transacoes.png)

![Planejamento a dois na Casa: quem lançou cada gasto](docs/screenshots/streamlit-planejamento-casa.png)

![Configurações: contas e categorias](docs/screenshots/streamlit-contas.png)

![Workspace Casa da conta demo: membros e papéis](docs/screenshots/streamlit-membros.png)

```bash
make frontend     # interface em http://localhost:8501 apontando para a API local
# ou, para usar a API de produção:
cd frontend && pip install -r requirements.txt && streamlit run app.py
```

A URL da API vem de `FINTRACK_API_URL` (padrão: a API de produção), e a da própria interface, usada nos links de convite (`/?convite=...`), de `FINTRACK_APP_URL` (padrão: a interface de produção). O login continua ao recarregar a página: o Streamlit guarda a sessão só na memória da aba, então o token da API vai para um cookie (`fintrack_session`, `SameSite=Lax`, que vence junto com o token) gravado e lido no navegador por um componente v2 sem nada na tela (na tela de login, ele devolve o token para o Python, que o confere na API); ao sair, ele é apagado. Não dá para ler com `st.context.cookies`: no Streamlit Community Cloud o cookie não chega ao app. A interface tem os próprios testes (`frontend/tests`, com o `AppTest` do Streamlit e uma API falsa em memória), que rodam num job separado do CI.

**Login com o Google na interface:** o Streamlit faz o fluxo OpenID Connect (`st.login`) e entrega o ID token para a API, que devolve o JWT dela. A configuração fica em `.streamlit/secrets.toml` (veja [`secrets.toml.example`](frontend/.streamlit/secrets.toml.example)); sem ela o botão não aparece. No Google Cloud, a tela de consentimento usa como página inicial a interface e, como política e termos, `/privacidade` e `/termos` da API (domínios autorizados: `lom-fintrack-api.streamlit.app` e `fintrack-api-psi.vercel.app`).

**Deploy no Streamlit Community Cloud:** em [share.streamlit.io](https://share.streamlit.io), *Create app*, escolha este repositório, branch `main` e *Main file path* `frontend/app.py`. As dependências vêm de `frontend/requirements.txt`.

## Exemplo rápido

```bash
API=https://fintrack-api-psi.vercel.app

# login (devolve um JWT)
TOKEN=$(curl -s -X POST $API/auth/login -d 'username=demo@fintrack.dev&password=demo1234' | jq -r .access_token)

# importar um extrato OFX para a conta 1
curl -X POST $API/imports -H "Authorization: Bearer $TOKEN" \
  -F account_id=1 -F file=@extrato.ofx

# gastos do mês por categoria
curl "$API/reports/by-category" -H "Authorization: Bearer $TOKEN"
```

## Arquitetura

```mermaid
flowchart LR
    C[Cliente / Swagger] -->|HTTP + JWT| R[Rotas FastAPI<br/>app/api/routes]
    R -->|valida com| S[Schemas Pydantic<br/>app/schemas]
    R --> SV[Serviços<br/>app/services]
    SV --> IMP[Importadores CSV/OFX<br/>app/services/importers]
    SV --> CAT[Motor de regras<br/>categorization.py]
    SV --> REP[Relatórios pandas<br/>reports.py]
    SV --> M[Models SQLAlchemy 2<br/>app/models]
    M --> DB[(PostgreSQL)]
    A[Alembic] -->|migrações| DB
```

```
app/
├── api/routes/       # endpoints: só HTTP (entrada, saída, status)
├── api/deps.py       # injeção de dependências: sessão, usuário e workspace atuais, papel, data
├── core/             # configuração, segurança (JWT, hash), utilitários numéricos
├── db/               # engine, sessão e base declarativa
├── models/           # tabelas (SQLAlchemy 2, tipado)
├── schemas/          # contratos da API (Pydantic v2)
├── services/         # regras de negócio, sem depender de HTTP
│   └── importers/    # parsers de extrato (biblioteca padrão)
└── scripts/          # seed de demonstração e build de produção
migrations/           # Alembic
tests/                # pytest num Postgres real
```

## Decisões técnicas

| Decisão | Por quê |
|---|---|
| Dinheiro em `Numeric(14,2)` no banco e string decimal no JSON (`"-42.90"`) | `float` não representa centavos com exatidão |
| Relatórios calculados em **centavos inteiros** no pandas | Os totais sempre fecham, sem erro de arredondamento |
| Percentuais com `Decimal` e `ROUND_HALF_UP` | O `round()` de float transforma 110,05% em 110,0% |
| Deduplicação por **fingerprint** + índice único parcial no Postgres | O FITID do banco quando existe; senão data, valor, descrição e nº da ocorrência (duas compras iguais no mesmo dia continuam sendo duas) |
| `categorized_by = manual \| rule` | Reaplicar regras nunca desfaz uma escolha do usuário |
| Regra de despesa só vale para valor negativo (e de receita, para positivo) | Evita que "PIX recebido" vire despesa |
| CHECK constraints e FKs com `CASCADE`, `RESTRICT` e `SET NULL` | Integridade garantida também no banco, não só na API |
| Erros de domínio (`NotFoundError`, `ConflictError`...) com um handler central | Os serviços não conhecem HTTP; as rotas ficam finas |
| Recurso de outro usuário: 404 na URL, 422 no corpo | Não revela se o recurso existe |
| Login com tempo constante para e-mail inexistente | Não revela quais e-mails estão cadastrados |
| `NullPool` em ambiente serverless | Na Vercel quem faz o pool é o PgBouncer do Neon |
| Rate limiting com contador no **Postgres** (`INSERT ... ON CONFLICT` atômico) | Na Vercel cada requisição pode cair numa instância diferente: um contador em memória não limitaria nada |
| A tentativa de login é gravada (commit) **antes** de checar a senha | Senão o rollback de um 401 apagaria a tentativa e o limite nunca seria atingido |
| `X-Forwarded-For` só é lido atrás de um proxy confiável | Fora da Vercel o cabeçalho pode ser forjado para escapar do limite |
| Login com o Google: a conta é achada pelo `sub` do Google, não pelo e-mail | O `sub` não muda; o e-mail pode mudar no Google |
| Administração do sistema: e-mail em `ADMIN_EMAILS` **e** conta ligada ao Google; só contagens | O cadastro com senha não confirma o e-mail, então alguém poderia criar a conta com o e-mail da administração antes dela; e um painel de totais não precisa ver o conteúdo de ninguém |
| Ao ligar uma conta com senha ao Google, a senha e os tokens antigos deixam de valer | O cadastro com senha não confirma o e-mail: quem criou a conta antes pode não ser o dono do e-mail (ataque de *pre-account hijacking*) |
| `CHECK` no banco: toda conta tem senha ou Google | Nenhuma conta fica sem jeito de entrar |
| Resumo diário com registro do que já foi avisado (`notification_logs`, único por pessoa, item e vencimento) | A Cron pode rodar de novo sem repetir e-mail, e uma conta adiada volta a ser avisada |
| Registro de avisos separado por canal | Preparado para um segundo canal (o WhatsApp, pausado): um canal que falhou volta no dia seguinte sem repetir o que o outro já mandou |
| WhatsApp pausado | O jeito simples (CallMeBot) é um serviço não oficial que veria o texto dos avisos, e o oficial (Meta) pede app, portfólio empresarial e modelo aprovado |
| O link de descadastro pede confirmação; só o `POST` desliga | Leitores de e-mail abrem os links para checar segurança e descadastrariam a pessoa sem querer |
| Os dados pertencem ao **workspace**, não ao usuário; quem lançou fica em `created_by_id` com `SET NULL` | Um casal divide o mesmo ambiente, e se uma pessoa excluir a conta o que ela lançou no workspace do outro continua lá |
| Papel checado numa dependência do FastAPI (`EditorWorkspace`), e um teste percorre **todas** as rotas de escrita do OpenAPI como leitor | Uma rota nova que esquecer a checagem quebra o CI |
| Workspace de outra pessoa: 404, não 403 | Quem não é membro nem fica sabendo que o workspace existe |
| Índices únicos parciais: um dono por workspace e um workspace padrão por pessoa | A regra vale também no banco, mesmo numa corrida entre requisições |
| Papéis em hierarquia: só se convida, promove ou remove quem fica **abaixo** de você | Um admin não cria outro admin nem tira o dono; a posse só muda por transferência |
| Toda conta sempre tem um workspace: quem fica sem nenhum (excluiu o último, saiu ou foi removido) ganha um "Pessoal" novo, vazio | As rotas sem `X-Workspace-Id` e a interface sempre têm um workspace padrão para abrir |
| A conta demo lança dados, mas não mexe em workspaces nem em convites; um teste compara a lista bloqueada com **todas** as rotas de escrita de `/workspaces` do OpenAPI | Todos os visitantes usam a mesma conta: ninguém consegue apagar, renomear ou tirar o demo do workspace compartilhado para os outros |
| A segunda pessoa do demo tem senha aleatória, que não fica guardada, e e-mail em `example.com` | Ninguém entra como ela, nem pelo Google |
| Convite: token aleatório no link, só o **hash SHA-256** no banco, enviado no corpo do `POST` (não na URL) | Quem lê o banco ou os logs de acesso não consegue usar o convite |
| Convite preso ao e-mail, de uso único (apagado com `DELETE ... RETURNING`) e com validade de 7 dias | Um link vazado não serve para outra conta, e dois aceites ao mesmo tempo não passam os dois |
| Convite achado pelo e-mail (sem o link) só para contas ligadas ao Google | No cadastro com senha o e-mail não é confirmado: alguém poderia se cadastrar com o e-mail de outra pessoa e entrar no workspace dela sem o link |
| Planilha: o .xlsx é lido em modo *read-only*, com limite de 2 MB, de 30 MB descompactado (o .xlsx é um zip), de linhas por aba e com o `defusedxml` | Um upload público não pode travar a função com uma *zip bomb*, linhas fantasmas ou XML com entidades |
| Importação da planilha: ou entra tudo, ou nada | Uma série de parcelas pela metade confundiria mais do que ajudaria; o erro vem com aba e linha para corrigir e reenviar |
| Linha da planilha igual a um lançamento que já existe é pulada, contando **cada** lançamento uma vez só | Reenviar não duplica, e duas compras iguais no mesmo dia continuam sendo duas |
| Lançamento guarda a importação que o criou (`import_id`, `SET NULL`); desfazer apaga os lançamentos e depois o registro | Apagar um registro nunca leva lançamentos junto sem querer, e o que foi lançado à mão nunca é tocado |

## Qualidade

- **500+ testes** com pytest num **PostgreSQL real** (cada teste roda numa transação desfeita no fim), com **99% de cobertura**
- Os relatórios são conferidos contra valores calculados à mão
- **Testes de mutação manuais** em cada fase: cada regra importante foi removida de propósito para confirmar que algum teste falha
- **mypy strict**, **ruff** (lint e formatação) e pre-commit
- CI no GitHub Actions: lint, tipos, migrações (`upgrade`, `downgrade` e `alembic check`), testes com cobertura mínima de 80% (o badge é atualizado a cada push na `main`) e build da imagem Docker
- **CodeQL** (consultas `security-extended`) em cada PR e semanalmente; **Dependabot** para pip, GitHub Actions e Docker, com alertas e correções automáticas de segurança
- `main` protegida: só entra código por PR com o CI e o CodeQL verdes

## Como rodar localmente

Requer Python 3.12+ e Docker.

### Tudo no Docker (API, banco e interface)

```bash
docker compose up --build
docker compose exec api python -m app.scripts.seed   # opcional: usuário demo
```

API em http://localhost:8000/docs e interface em http://localhost:8501

### Ambiente de desenvolvimento

```bash
make install      # cria .venv, instala dependências e hooks do pre-commit
cp .env.example .env
make db           # sobe só o Postgres (porta 5434)
make migrate      # aplica as migrações
make seed         # opcional: usuário demo com 6 meses de dados fictícios
make run          # API com reload em http://localhost:8000
```

```bash
make lint         # ruff
make typecheck    # mypy (strict)
make test         # pytest + cobertura
```

## Deploy

A produção roda na **Vercel** (função Python em `gru1`, São Paulo) com **Neon Postgres**. Cada merge na `main` dispara um deploy, cujo build (`app/scripts/vercel_build.py`):

1. aplica as migrações do Alembic na conexão direta do Neon (`DATABASE_URL_UNPOOLED`)
2. recria o usuário demo (dá para desligar com `SEED_DEMO_ON_DEPLOY=false`)

Os previews estão desativados (`ignoreCommand` em `vercel.json`): a validação de cada PR acontece no CI.

| Variável | Descrição |
|---|---|
| `DATABASE_URL` | Conexão do Postgres (aceita `postgres://`, `postgresql://` ou `postgresql+psycopg://`) |
| `DATABASE_URL_UNPOOLED` | Opcional: conexão direta para as migrações |
| `SECRET_KEY` | Chave do JWT; obrigatória, com 32+ caracteres, quando `ENVIRONMENT=production` |
| `ENVIRONMENT` | `development` ou `production` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Validade do token (padrão: 60) |
| `RATE_LIMIT_ENABLED` | Liga ou desliga o rate limiting (padrão: true) |
| `TRUST_PROXY_HEADERS` | Lê o IP do `X-Forwarded-For` (já ligado na Vercel) |
| `GOOGLE_CLIENT_ID` | Client ID do OAuth do Google, o mesmo da interface. Sem ele, `POST /auth/google` responde 503 |
| `DEMO_EMAIL` | E-mail da conta demo, criada pelo seed e protegida contra exclusão (padrão: demo@fintrack.dev) |
| `ADMIN_EMAILS` | E-mails da administração do sistema, separados por vírgula: quem entra com o Google usando um deles vê os totais em `GET /admin/stats` e a página Admin (padrão: vazio, ninguém) |
| `RESEND_API_KEY` | Chave do Resend para o resumo diário. Sem ela, nada é enviado e o botão de teste fica desligado |
| `EMAIL_FROM` | Remetente (padrão: `FinTrack <onboarding@resend.dev>`, o de testes do Resend, que só entrega para o e-mail da conta Resend) |
| `EMAIL_ALLOWLIST` | Se tiver e-mails (separados por vírgula), só eles recebem (padrão: vazio, todos que ligarem os avisos) |
| `CRON_SECRET` | Segredo que a Vercel Cron manda em `Authorization: Bearer`; sem ele, `GET /cron/notifications` fica fechado |
| `PUBLIC_API_URL` / `PUBLIC_APP_URL` | Endereços usados nos links do e-mail (padrão: os de produção) |

## Roadmap

- [x] **Fase 0:** fundação (estrutura, Docker, Alembic, CI)
- [x] **Fase 1:** autenticação com JWT
- [x] **Fase 2:** contas e transações (CRUD)
- [x] **Fase 3:** importação de extratos CSV/OFX
- [x] **Fase 4:** categorização automática
- [x] **Fase 5:** relatórios e metas de orçamento
- [x] **Fase 6:** deploy e documentação final
- [x] Rate limiting no login, no cadastro e na importação
- [x] Interface em Streamlit consumindo a API
- [x] Exportar relatórios em PDF ou Excel
- [x] Sugestão de regras a partir das correções manuais
- [x] Dependabot e CodeQL
- [x] GIF de demonstração e badge de cobertura gerado pelo CI
- [x] Login com o Google (API e interface)
- [x] Planejamento mensal: contas, parcelas e valores a receber (migrado da planilha)
- [x] Salário fixo com histórico de valores
- [x] Exclusão de conta, política de privacidade e termos de uso
- [x] Workspaces compartilhados (ex.: um casal controlando os gastos juntos)
  - [x] Dados por workspace, papéis (dono, admin, editor, leitor) e salário por membro
  - [x] Membros e convites por link
  - [x] Planejamento a dois: renda por pessoa e "lançado por" na API
  - [x] Interface: seletor de workspace, página de membros, aceite do convite e "lançado por"
  - [x] Regras de exclusão de conta com workspace compartilhado e demo compartilhado
- [x] Importar a planilha do Google Sheets (abas Lançamentos e A_Receber) no planejamento, com histórico e desfazer
- [x] Painel da administração do sistema, só com totais
- [x] Repaginação da interface (tema próprio, gráficos ECharts, edição na própria tela e primeiros passos)
- [x] Fluxo com menos idas e vindas: tela Hoje, botão Adicionar único, mês global, importação que termina o trabalho, Painel clicável e guia Como usar
- [x] Resumo diário por e-mail (contas a vencer, atrasadas e metas estouradas)
- [ ] Resumo também pelo WhatsApp (pausado: código pronto em `app/services/whatsapp.py`; antes de abrir para todos, confirmar o número por código)

## Licença

[MIT](LICENSE)
