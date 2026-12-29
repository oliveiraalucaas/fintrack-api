"""Modelo de planilha para a importação do planejamento.

Gerado a partir das colunas que o importador aceita, para não ficar desatualizado: as abas
Lançamentos e A_Receber vêm só com o cabeçalho (o que estiver nelas é importado), com listas
de opções em Tipo e Status, e a aba "Como preencher" explica cada coluna com exemplos.
"""

import datetime as dt
import io
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from app.services.planning_import import ENTRIES_SHEET, RECEIVABLES_SHEET

GUIDE_SHEET = "Como preencher"
FILENAME = "modelo-planejamento-fintrack.xlsx"
MAX_FILLED_ROWS = 1000  # até onde valem as listas de opções e os formatos

DATE_FORMAT = "DD/MM/YYYY"
MONEY_FORMAT = "#,##0.00"
REQUIRED_FILL = PatternFill("solid", fgColor="DBEAFE")
OPTIONAL_FILL = PatternFill("solid", fgColor="F3F4F6")
BOLD = Font(bold=True)

# (cabeçalho, obrigatória, formato, como preencher, exemplos)
Column = tuple[str, bool, str | None, str, tuple[object, ...]]

ENTRY_COLUMNS: list[Column] = [
    (
        "Data",
        True,
        DATE_FORMAT,
        "Vencimento, em data (dd/mm/aaaa)",
        (dt.date(2027, 1, 10), dt.date(2027, 1, 5), dt.date(2027, 2, 15)),
    ),
    ("Tipo", True, None, "Despesa ou Entrada", ("Despesa", "Entrada", "Despesa")),
    (
        "Categoria",
        False,
        None,
        "Nome de uma categoria do workspace; se não existir, a linha entra sem categoria",
        ("Moradia", "Salário", "Compras"),
    ),
    ("Descrição", True, None, "O que é", ("Aluguel", "Salário", "Notebook")),
    ("Pessoa", False, None, "De quem é o gasto ou a entrada", ("", "", "Bia")),
    (
        "Parcela",
        False,
        None,
        "Em parcelas: atual/total, como 3/10. Uma linha por parcela",
        ("", "", "2/10"),
    ),
    (
        "Valor Previsto",
        True,
        MONEY_FORMAT,
        "Valor esperado, em reais (1.234,56 ou 1234.56)",
        (Decimal("1800.00"), Decimal("5200.00"), Decimal("350.00")),
    ),
    (
        "Valor Real",
        False,
        MONEY_FORMAT,
        "Quanto foi de fato, depois de pagar ou receber",
        ("", Decimal("5200.00"), ""),
    ),
    (
        "Status",
        False,
        None,
        "Pendente ou Pago (vazio conta como Pendente)",
        ("Pendente", "Pago", "Pendente"),
    ),
    ("Observações", False, None, "Texto livre", ("", "", "Loja X")),
]

RECEIVABLE_COLUMNS: list[Column] = [
    (
        "Data",
        True,
        DATE_FORMAT,
        "Mês da parcela, em data (dd/mm/aaaa)",
        (dt.date(2027, 1, 1), dt.date(2027, 2, 1)),
    ),
    ("Pessoa", True, None, "Quem vai te pagar", ("Bia", "Bia")),
    ("Descrição", True, None, "O que é", ("Celular", "Celular")),
    (
        "Valor Parcela",
        True,
        MONEY_FORMAT,
        "Valor de cada parcela, em reais",
        (Decimal("150.00"), Decimal("150.00")),
    ),
    ("Parcela Atual", False, None, "Número desta parcela (1, 2, 3...)", (1, 2)),
    ("Parcela Total", False, None, "Quantas parcelas no total", (6, 6)),
    (
        "Status",
        False,
        None,
        "Pendente ou Recebido (vazio conta como Pendente)",
        ("Recebido", "Pendente"),
    ),
    (
        "Data Prevista",
        False,
        DATE_FORMAT,
        "Quando você espera receber, se for outro dia",
        ("", dt.date(2027, 2, 10)),
    ),
]

CHOICES = {
    (ENTRIES_SHEET, "Tipo"): "Despesa,Entrada",
    (ENTRIES_SHEET, "Status"): "Pendente,Pago",
    (RECEIVABLES_SHEET, "Status"): "Pendente,Recebido",
}


def _data_sheet(sheet: Worksheet, columns: list[Column]) -> None:
    for index, (title, required, number_format, _, _) in enumerate(columns, start=1):
        cell = sheet.cell(row=1, column=index, value=title)
        cell.font = BOLD
        cell.fill = REQUIRED_FILL if required else OPTIONAL_FILL
        letter = get_column_letter(index)
        sheet.column_dimensions[letter].width = max(14, len(title) + 4)
        if number_format:
            for row in range(2, MAX_FILLED_ROWS + 2):
                sheet.cell(row=row, column=index).number_format = number_format
        if choices := CHOICES.get((sheet.title, title)):
            rule = DataValidation(
                type="list",
                formula1=f'"{choices}"',
                allow_blank=True,
                showErrorMessage=True,
                errorTitle=title,
                error=f"Use uma destas opções: {choices.replace(',', ', ')}",
            )
            rule.add(f"{letter}2:{letter}{MAX_FILLED_ROWS + 1}")
            sheet.add_data_validation(rule)
    sheet.freeze_panes = "A2"


def _guide_table(sheet: Worksheet, start: int, name: str, columns: list[Column]) -> int:
    """Escreve a explicação e os exemplos de uma aba; devolve a próxima linha livre."""
    sheet.cell(row=start, column=1, value=f"Aba {name}").font = Font(bold=True, size=13)
    row = start + 1
    for label, col in (("Coluna", 1), ("Obrigatória", 2), ("Como preencher", 3)):
        sheet.cell(row=row, column=col, value=label).font = BOLD
    for title, required, _, help_text, _ in columns:
        row += 1
        sheet.cell(row=row, column=1, value=title)
        sheet.cell(row=row, column=2, value="sim" if required else "não")
        sheet.cell(row=row, column=3, value=help_text)
    row += 2
    sheet.cell(row=row, column=1, value="Exemplo (copie para a aba, sem esta linha):").font = BOLD
    row += 1
    for index, (title, required, _, _, _) in enumerate(columns, start=1):
        cell = sheet.cell(row=row, column=index, value=title)
        cell.font = BOLD
        cell.fill = REQUIRED_FILL if required else OPTIONAL_FILL
    for example in range(len(columns[0][4])):
        row += 1
        for index, (_, _, number_format, _, values) in enumerate(columns, start=1):
            value = values[example]
            cell = sheet.cell(row=row, column=index, value=value if value != "" else None)
            if number_format:
                cell.number_format = number_format
    return row + 3


def build() -> bytes:
    """O modelo em .xlsx."""
    workbook = Workbook()
    workbook.remove(workbook.worksheets[0])  # a aba padrão "Sheet"
    guide = workbook.create_sheet(GUIDE_SHEET)
    intro = [
        "Modelo de planilha do FinTrack",
        "",
        "1. Preencha a aba Lançamentos (contas e entradas do mês) e/ou a aba A_Receber "
        "(o que outras pessoas te devem). Pode deixar uma delas vazia.",
        "2. Uma linha por lançamento. Em parcelas, uma linha por parcela.",
        "3. Não mude o nome das abas nem dos cabeçalhos. Colunas em azul são obrigatórias; "
        "as cinza podem ficar vazias. Esta aba é ignorada na importação.",
        "4. No FinTrack: Planejamento > Importar planilha. Primeiro aparece uma prévia; só "
        "o clique em Importar grava. Reenviar a mesma planilha não duplica nada.",
        "",
    ]
    for row, text in enumerate(intro, start=1):
        guide.cell(row=row, column=1, value=text)
    guide["A1"].font = Font(bold=True, size=15)
    next_row = _guide_table(guide, len(intro) + 1, ENTRIES_SHEET, ENTRY_COLUMNS)
    _guide_table(guide, next_row, RECEIVABLES_SHEET, RECEIVABLE_COLUMNS)
    guide.column_dimensions["A"].width = 18
    guide.column_dimensions["B"].width = 14
    guide.column_dimensions["C"].width = 70
    for column in "DEFGHIJ":
        guide.column_dimensions[column].width = 16

    _data_sheet(workbook.create_sheet(ENTRIES_SHEET), ENTRY_COLUMNS)
    _data_sheet(workbook.create_sheet(RECEIVABLES_SHEET), RECEIVABLE_COLUMNS)

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
