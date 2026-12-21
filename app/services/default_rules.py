from app.models.enums import MatchType

# (padrão, tipo de comparação, nome da categoria padrão)
# Padrões curtos ou ambíguos usam WORD para não casar dentro de outras palavras.
DEFAULT_RULES: list[tuple[str, MatchType, str]] = [
    # Alimentação
    ("ifood", MatchType.CONTAINS, "Alimentação"),
    ("rappi", MatchType.CONTAINS, "Alimentação"),
    ("restaurante", MatchType.CONTAINS, "Alimentação"),
    ("lanchonete", MatchType.CONTAINS, "Alimentação"),
    ("padaria", MatchType.CONTAINS, "Alimentação"),
    ("burger", MatchType.CONTAINS, "Alimentação"),
    ("pizzaria", MatchType.CONTAINS, "Alimentação"),
    ("cafe", MatchType.WORD, "Alimentação"),
    # Mercado
    ("mercado", MatchType.WORD, "Mercado"),
    ("supermercado", MatchType.CONTAINS, "Mercado"),
    ("carrefour", MatchType.CONTAINS, "Mercado"),
    ("atacadao", MatchType.CONTAINS, "Mercado"),
    ("assai", MatchType.WORD, "Mercado"),
    ("pao de acucar", MatchType.CONTAINS, "Mercado"),
    ("hortifruti", MatchType.CONTAINS, "Mercado"),
    # Transporte
    ("uber", MatchType.WORD, "Transporte"),
    ("99app", MatchType.CONTAINS, "Transporte"),
    ("99 tecnologia", MatchType.CONTAINS, "Transporte"),
    ("posto", MatchType.WORD, "Transporte"),
    ("shell", MatchType.WORD, "Transporte"),
    ("ipiranga", MatchType.WORD, "Transporte"),
    ("combustivel", MatchType.CONTAINS, "Transporte"),
    ("estacionamento", MatchType.CONTAINS, "Transporte"),
    ("sem parar", MatchType.CONTAINS, "Transporte"),
    ("metro", MatchType.WORD, "Transporte"),
    # Moradia
    ("aluguel", MatchType.CONTAINS, "Moradia"),
    ("condominio", MatchType.CONTAINS, "Moradia"),
    ("imobiliaria", MatchType.CONTAINS, "Moradia"),
    # Contas
    ("energia", MatchType.WORD, "Contas"),
    ("conta de luz", MatchType.CONTAINS, "Contas"),
    ("enel", MatchType.WORD, "Contas"),
    ("sabesp", MatchType.CONTAINS, "Contas"),
    ("internet", MatchType.WORD, "Contas"),
    ("vivo", MatchType.WORD, "Contas"),
    ("claro", MatchType.WORD, "Contas"),
    ("tim", MatchType.WORD, "Contas"),
    # Saúde
    ("farmacia", MatchType.CONTAINS, "Saúde"),
    ("drogaria", MatchType.CONTAINS, "Saúde"),
    ("drogasil", MatchType.CONTAINS, "Saúde"),
    ("raia", MatchType.WORD, "Saúde"),
    ("hospital", MatchType.CONTAINS, "Saúde"),
    ("laboratorio", MatchType.CONTAINS, "Saúde"),
    ("unimed", MatchType.CONTAINS, "Saúde"),
    # Assinaturas
    ("netflix", MatchType.CONTAINS, "Assinaturas"),
    ("spotify", MatchType.CONTAINS, "Assinaturas"),
    ("disney", MatchType.CONTAINS, "Assinaturas"),
    ("hbo", MatchType.WORD, "Assinaturas"),
    ("amazon prime", MatchType.CONTAINS, "Assinaturas"),
    ("youtube premium", MatchType.CONTAINS, "Assinaturas"),
    ("apple.com", MatchType.CONTAINS, "Assinaturas"),
    # Educação
    ("escola", MatchType.CONTAINS, "Educação"),
    ("faculdade", MatchType.CONTAINS, "Educação"),
    ("udemy", MatchType.CONTAINS, "Educação"),
    ("alura", MatchType.CONTAINS, "Educação"),
    ("curso", MatchType.WORD, "Educação"),
    ("livraria", MatchType.CONTAINS, "Educação"),
    # Lazer
    ("cinema", MatchType.CONTAINS, "Lazer"),
    ("ingresso", MatchType.CONTAINS, "Lazer"),
    ("steam", MatchType.WORD, "Lazer"),
    # Compras
    ("amazon", MatchType.WORD, "Compras"),
    ("mercadolivre", MatchType.CONTAINS, "Compras"),
    ("mercado livre", MatchType.CONTAINS, "Compras"),
    ("shopee", MatchType.CONTAINS, "Compras"),
    ("magalu", MatchType.CONTAINS, "Compras"),
    ("aliexpress", MatchType.CONTAINS, "Compras"),
    # Viagem
    ("airbnb", MatchType.CONTAINS, "Viagem"),
    ("hotel", MatchType.WORD, "Viagem"),
    ("latam", MatchType.WORD, "Viagem"),
    ("gol linhas", MatchType.CONTAINS, "Viagem"),
    ("azul linhas", MatchType.CONTAINS, "Viagem"),
    # Impostos e taxas
    ("iof", MatchType.WORD, "Impostos e taxas"),
    ("tarifa", MatchType.CONTAINS, "Impostos e taxas"),
    ("anuidade", MatchType.CONTAINS, "Impostos e taxas"),
    ("juros", MatchType.WORD, "Impostos e taxas"),
    ("ipva", MatchType.WORD, "Impostos e taxas"),
    ("iptu", MatchType.WORD, "Impostos e taxas"),
    # Receitas
    ("salario", MatchType.CONTAINS, "Salário"),
    ("folha de pagamento", MatchType.CONTAINS, "Salário"),
    ("rendimento", MatchType.CONTAINS, "Rendimentos"),
    ("dividendo", MatchType.CONTAINS, "Rendimentos"),
]
