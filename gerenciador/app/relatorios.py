"""Exportação do histórico (mesmos filtros da tela de histórico)."""
import csv
import io
from datetime import datetime

from flask import Blueprint, Response, abort, request

from .db import get_db
from .painel import auditar, consultar_historico, login_obrigatorio

bp = Blueprint('relatorios', __name__, url_prefix='/painel/relatorios')

CABECALHO = ['Prontuário', 'Nome', 'Curso', 'Máquina', 'Entrada', 'Saída', 'Duração (min)']

# O Excel trata como fórmula a célula que começa com um destes caracteres. Nome, curso e
# prontuário são digitados pelo aluno, então não podem chegar à planilha como fórmula.
INICIO_DE_FORMULA = ('=', '+', '-', '@', '\t', '\r')


def _sem_formula(valor):
    if isinstance(valor, str) and valor.startswith(INICIO_DE_FORMULA):
        return "'" + valor
    return valor


def _linhas():
    for s in consultar_historico(request.args):
        yield [s['prontuario'], s['nome'], s['curso'], s['maquina'],
               s['entrada'], s['saida'] or '', s['minutos'] if s['minutos'] is not None else '']


def _download(conteudo, mimetype, extensao):
    nome = f'historico_{datetime.now():%Y%m%d_%H%M}.{extensao}'
    return Response(conteudo, mimetype=mimetype,
                    headers={'Content-Disposition': f'attachment; filename={nome}'})


def gerar_csv():
    saida = io.StringIO()
    # ';' e BOM UTF-8 para o Excel em português abrir direto, com acentos.
    escritor = csv.writer(saida, delimiter=';')
    escritor.writerow(CABECALHO)
    escritor.writerows([_sem_formula(v) for v in linha] for linha in _linhas())
    return _download('﻿' + saida.getvalue(), 'text/csv; charset=utf-8', 'csv')


def gerar_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = 'Histórico'
    ws.append(CABECALHO)
    for celula in ws[1]:
        celula.font = Font(bold=True)
    for linha in _linhas():
        ws.append(linha)
        for celula in ws[ws.max_row]:
            if celula.data_type == 'f':  # o openpyxl transforma em fórmula todo texto que começa com '='
                celula.data_type = 's'
    for coluna, largura in zip('ABCDEFG', (14, 32, 24, 16, 20, 20, 14)):
        ws.column_dimensions[coluna].width = largura
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions

    saida = io.BytesIO()
    wb.save(saida)
    return _download(saida.getvalue(),
                     'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'xlsx')


def gerar_pdf():
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    linhas = list(_linhas())
    saida = io.BytesIO()
    doc = SimpleDocTemplate(saida, pagesize=landscape(A4), title='Histórico de uso',
                            leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    estilos = getSampleStyleSheet()
    filtros = ', '.join(f'{k}: {v}' for k, v in request.args.items() if v) or 'nenhum'
    tabela = Table([CABECALHO] + linhas, repeatRows=1)
    tabela.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#dfe6ee')),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.grey),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f7fa')]),
    ]))
    doc.build([
        Paragraph('Histórico de uso das máquinas', estilos['Title']),
        Paragraph(escape(f'Gerado em {datetime.now():%d/%m/%Y %H:%M} · Filtros: {filtros} · '
                         f'{len(linhas)} sessões'), estilos['Normal']),
        Spacer(1, 12),
        tabela,
    ])
    return _download(saida.getvalue(), 'application/pdf', 'pdf')


FORMATOS = {'csv': gerar_csv, 'xlsx': gerar_xlsx, 'pdf': gerar_pdf}


@bp.route('/historico.<formato>')
@login_obrigatorio
def historico(formato):
    if formato not in FORMATOS:
        abort(404)
    resposta = FORMATOS[formato]()
    auditar('exportou relatório', f'{formato.upper()}; {_descrever_filtros(request.args)}')
    get_db().commit()
    return resposta


def _descrever_filtros(args):
    """Filtros usados, sem o texto buscado (que seria nome ou prontuário de um aluno)."""
    partes = []
    if args.get('inicio') or args.get('fim'):
        partes.append(f'período {args.get("inicio") or "início"} a {args.get("fim") or "hoje"}')
    if args.get('curso'):
        partes.append(f'curso {args["curso"]}')
    if args.get('maquina'):
        partes.append(f'máquina {args["maquina"]}')
    if args.get('busca'):
        partes.append('com busca por nome/prontuário')
    if args.get('prontuario'):
        partes.append('só um aluno (prontuário exato)')
    return '; '.join(partes) or 'sem filtros (histórico inteiro)'
