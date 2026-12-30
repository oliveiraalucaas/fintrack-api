"""Política de privacidade e termos de uso (páginas HTML, fora da documentação da API).

O Google pede os dois links na tela de consentimento do login com Google.
"""

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(include_in_schema=False)

UPDATED_AT = "28 de dezembro de 2026"
APP_URL = "https://lom-fintrack-api.streamlit.app"
REPO_URL = "https://github.com/oliveiraalucaas/fintrack-api"

STYLE = """
body { font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; color: #1f2937;
       max-width: 46rem; margin: 0 auto; padding: 2rem 1.25rem 4rem; line-height: 1.6; }
h1 { color: #0f766e; margin-bottom: 0.25rem; }
h2 { margin-top: 2rem; font-size: 1.2rem; }
a { color: #0f766e; }
.updated { color: #6b7280; margin-top: 0; }
nav { margin-bottom: 2rem; font-size: 0.95rem; }
"""


def _page(title: str, body: str) -> HTMLResponse:
    html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | FinTrack</title>
<style>{STYLE}</style>
</head>
<body>
<nav><a href="{APP_URL}">FinTrack</a> · <a href="/privacidade">Privacidade</a>
 · <a href="/termos">Termos de uso</a></nav>
<h1>{title}</h1>
<p class="updated">Atualizado em {UPDATED_AT}</p>
{body}
</body>
</html>"""
    return HTMLResponse(html)


PRIVACY = f"""
<p>A FinTrack é um projeto de portfólio: um app de finanças pessoais em que você importa
extratos, categoriza gastos e planeja o mês. Não é um banco nem uma instituição financeira,
não se conecta à sua conta bancária e não movimenta dinheiro.</p>

<h2>Dados que coletamos</h2>
<p>Para criar a sua conta guardamos o seu <strong>nome</strong> e o seu
<strong>e-mail</strong>. Se você se cadastrar com senha, guardamos só um hash dela, nunca a
senha em si. Se entrar com o Google, recebemos o seu nome, o seu e-mail e o identificador
da sua conta Google; não recebemos a sua senha do Google, a sua foto nem nenhum outro dado
da conta.</p>
<p>Também guardamos o que você coloca no app: o nome dos seus workspaces, contas, transações
e o nome dos arquivos de
extrato importados (o arquivo em si não é guardado, só as transações lidas dele), categorias,
regras de categorização, orçamentos, lançamentos do planejamento (incluindo o nome das pessoas
que você anota como devedoras) e o salário fixo. Da planilha importada no planejamento também
só ficam os lançamentos lidos dela: o arquivo não é guardado, nem o nome dele. Fica um registro
de cada importação (quando, por quem, quantos lançamentos e de que período), para que ela possa
ser desfeita.</p>
<p>Em cada <strong>workspace</strong> guardamos quem participa e com que papel (dono, admin,
editor ou leitor) e quem lançou cada transação, lançamento do planejamento e importação. Ao
convidar alguém, guardamos o e-mail convidado e o papel do convite até ele ser aceito,
cancelado ou expirar (7 dias). O link do convite vai por e-mail para a pessoa convidada e não
fica guardado, só uma impressão digital (hash) dele.</p>
<p>Se você ligar os <strong>avisos por e-mail</strong> (em Configurações &gt; Minha conta,
começam desligados), guardamos essa escolha, com quantos dias de antecedência avisar, e um
registro de quais contas e metas já foram avisadas, para não repetir o aviso. Excluir a
conta apaga tudo isso.</p>

<h2>Como usamos os dados</h2>
<ul>
<li>para identificar você e manter a sua sessão;</li>
<li>para mostrar os seus relatórios, orçamentos e o planejamento do mês;</li>
<li>para mandar o resumo diário por e-mail, se você ligar os avisos;</li>
<li>para mandar por e-mail os convites que alguém fizer para você;</li>
<li>para limitar tentativas de login e evitar abuso (veja abaixo).</li>
</ul>
<p>Os dados não são vendidos, não são compartilhados com terceiros para outros fins e não
são usados para publicidade.</p>
<p>Os dados de um workspace são vistos só por quem participa dele: você e as pessoas que você
(ou um admin do workspace) convidar. Quem participa vê o nome e o e-mail dos outros membros
e quem lançou cada item. O seu workspace pessoal fica só com você, a menos que você convide
alguém para ele.</p>
<p>A administração do sistema vê só totais gerais: quantas contas, workspaces, lançamentos e
importações existem. Esses números não mostram nomes, e-mails, descrições nem valores de
ninguém.</p>
<p>O uso das informações recebidas das APIs do Google segue a
<a href="https://developers.google.com/terms/api-services-user-data-policy">Política de
dados do usuário dos serviços de API do Google</a>, incluindo os requisitos de uso
limitado: usamos esses dados só para fazer o seu login.</p>

<h2>Proteção contra abuso</h2>
<p>Para barrar ataques de senha, contamos as tentativas de login por endereço IP e por
e-mail. Esses contadores guardam só a chave (IP ou e-mail), o número de tentativas e o
início da janela, e são apagados automaticamente depois que a janela expira.</p>

<h2>Onde os dados ficam</h2>
<p>A API roda na Vercel, em São Paulo, e os dados ficam num banco PostgreSQL da Neon,
também em São Paulo. A interface roda no Streamlit Community Cloud, que pode processar os
dados fora do Brasil. Esses serviços tratam os dados só para manter o app funcionando e
podem registrar dados técnicos de acesso (como IP e horário) conforme as próprias
políticas.</p>
<p>Os avisos e os convites por e-mail são enviados pelo <a href="https://resend.com">Resend</a>,
que recebe o e-mail de destino e o conteúdo da mensagem (no aviso, o seu nome e a descrição e o
valor das contas e metas; no convite, o nome de quem convidou e o do workspace) só para fazer
a entrega. Todo resumo diário tem um link para parar de receber.</p>

<h2>Cookies</h2>
<p>Usamos só o necessário para o login funcionar: ao entrar, a interface guarda um cookie de
sessão (<code>fintrack_session</code>) para você continuar logado se recarregar a página. Ele
vence junto com o login, em até 1 hora, e é apagado ao sair. Ao entrar com o Google, o
Streamlit guarda também o cookie de login do Google. Não usamos cookies de rastreamento nem
de publicidade, e as estatísticas de uso do Streamlit estão desligadas.</p>

<h2>Conta demo</h2>
<p>A conta demo é pública e é apagada e recriada a cada nova versão do app. Não coloque
dados reais nela.</p>

<h2>Exclusão dos dados e seus direitos</h2>
<p>Você pode excluir a sua conta a qualquer momento em <strong>Excluir conta</strong>, na barra
lateral do <a href="{APP_URL}">app</a> (ou pela API, em <code>DELETE /users/me</code>).
Isso apaga na hora a conta e os workspaces de que você é dono, com todos os dados deles,
sem volta. Nos workspaces de outras pessoas você sai, e o que você lançou lá continua, sem o
seu nome. Se você for dono de um workspace com outros membros, transfira a posse ou remova
os membros antes de excluir a conta. Cópias de segurança automáticas
do provedor do banco podem guardar os dados por um curto período antes de serem
descartadas. Para tirar o acesso da FinTrack à sua conta Google, use
<a href="https://myaccount.google.com/permissions">myaccount.google.com/permissions</a>.</p>
<p>Pela Lei Geral de Proteção de Dados (LGPD) você pode pedir acesso, correção e exclusão
dos seus dados. Para dúvidas sobre esta política, abra uma issue no
<a href="{REPO_URL}">repositório do projeto</a> (sem colocar dados pessoais nela).</p>
"""

TERMS = f"""
<p>Ao usar a FinTrack você concorda com estes termos.</p>

<h2>O que é o serviço</h2>
<p>A FinTrack é um projeto de portfólio, gratuito, para organizar finanças pessoais. Ela
não é um banco, não se conecta à sua conta bancária, não movimenta dinheiro e não dá
recomendação financeira ou de investimento. Os cálculos servem de apoio: confira os valores
antes de tomar decisões.</p>

<h2>Sua conta</h2>
<ul>
<li>Você é responsável pelos dados que coloca no app e por manter a sua senha segura.</li>
<li>Uma conta por e-mail. Se entrar com o Google usando o e-mail de uma conta com senha,
as duas viram uma só, e a partir daí ela entra só pelo Google.</li>
<li>A conta demo é pública e é recriada a cada nova versão: não coloque dados reais nela.</li>
<li>Ao convidar alguém para um workspace, você decide o que essa pessoa pode fazer pelo
papel que dá a ela; quem participa de um workspace vê os dados dele.</li>
<li>Você pode excluir a sua conta quando quiser, como descrito na
<a href="/privacidade">política de privacidade</a>.</li>
</ul>

<h2>Uso aceitável</h2>
<p>Não use o serviço para atacar, sobrecarregar ou tentar acessar dados de outras pessoas.
Há limites de tentativas de login, cadastro e importação; contas usadas para abuso podem ser
desativadas.</p>

<h2>Disponibilidade e garantias</h2>
<p>O serviço é oferecido "como está", sem garantia de disponibilidade contínua ou de
ausência de erros. Ele pode mudar ou ser encerrado; se for encerrado, os dados serão
apagados. Na medida permitida pela lei, o projeto não responde por perdas decorrentes do uso
do serviço.</p>

<h2>Código aberto</h2>
<p>O código está no <a href="{REPO_URL}">GitHub</a>. Dúvidas e problemas podem ser
informados por uma issue no repositório.</p>

<h2>Mudanças nestes termos</h2>
<p>Se estes termos mudarem, a data no topo da página será atualizada.</p>
"""


@router.get("/privacidade", response_class=HTMLResponse)
def privacy() -> HTMLResponse:
    return _page("Política de privacidade", PRIVACY)


@router.get("/termos", response_class=HTMLResponse)
def terms() -> HTMLResponse:
    return _page("Termos de uso", TERMS)
