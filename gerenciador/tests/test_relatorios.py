import io

from openpyxl import load_workbook

from conftest import api_login, api_logout


def preparar(admin):
    api_login(admin, horario='2026-01-10 08:00:00')
    api_logout(admin, horario='2026-01-10 09:30:00')
    api_login(admin, prontuario='JC2', nome='Bruno', curso='Mecânica', maquina='PC-02',
              horario='2026-02-20 08:00:00')


def test_csv(admin):
    preparar(admin)
    r = admin.get('/painel/relatorios/historico.csv')
    assert r.data.startswith('﻿'.encode())  # BOM: o Excel abre com acentos
    linhas = r.data.decode('utf-8-sig').splitlines()
    assert linhas[0].startswith('Prontuário;Nome;Curso')
    assert 'JC123;Ana;Informática;PC-01;2026-01-10 08:00:00;2026-01-10 09:30:00;90' in linhas
    assert len(linhas) == 3


def test_csv_respeita_filtros(admin):
    preparar(admin)
    r = admin.get('/painel/relatorios/historico.csv', query_string={'curso': 'Mecânica'})
    linhas = r.data.decode('utf-8-sig').splitlines()
    assert len(linhas) == 2 and 'Bruno' in linhas[1]


def test_pedido_de_acesso_exporta_so_o_aluno_certo(admin):
    # A busca acharia JC12 e JC123 ao procurar "JC12"; o prontuário exato, só o aluno que pediu.
    preparar(admin)
    api_login(admin, prontuario='JC12', nome='Caio', curso='Info', maquina='PC-03',
              horario='2026-03-01 08:00:00')
    busca = admin.get('/painel/relatorios/historico.csv', query_string={'busca': 'JC12'})
    assert len(busca.data.decode('utf-8-sig').splitlines()) == 3
    exato = admin.get('/painel/relatorios/historico.csv', query_string={'prontuario': ' jc12 '})
    linhas = exato.data.decode('utf-8-sig').splitlines()
    assert len(linhas) == 2 and linhas[1].startswith('JC12;Caio;')


def test_xlsx(admin):
    preparar(admin)
    planilha = load_workbook(io.BytesIO(admin.get('/painel/relatorios/historico.xlsx').data)).active
    linhas = list(planilha.values)
    assert linhas[0][0] == 'Prontuário'
    assert ('JC123', 'Ana', 'Informática', 'PC-01', '2026-01-10 08:00:00', '2026-01-10 09:30:00', 90) in linhas


def test_pdf(admin):
    preparar(admin)
    r = admin.get('/painel/relatorios/historico.pdf')
    assert r.mimetype == 'application/pdf'
    assert r.data.startswith(b'%PDF')


def test_formato_desconhecido(admin):
    assert admin.get('/painel/relatorios/historico.doc').status_code == 404


FORMULA = '=HYPERLINK("http://exemplo.com","Clique")'


def preparar_com_formula(admin):
    api_login(admin, nome=FORMULA, curso='+1+1', prontuario='@jc1')


def test_csv_nao_deixa_texto_do_aluno_virar_formula(admin):
    preparar_com_formula(admin)
    linha = admin.get('/painel/relatorios/historico.csv').data.decode('utf-8-sig').splitlines()[1]
    prontuario, nome, curso = linha.split(';')[:3]
    assert prontuario == "'@JC1"
    assert nome == '"\'' + FORMULA.replace('"', '""') + '"'
    assert curso == "'+1+1"


def test_xlsx_grava_texto_do_aluno_como_texto(admin):
    preparar_com_formula(admin)
    planilha = load_workbook(io.BytesIO(admin.get('/painel/relatorios/historico.xlsx').data)).active
    nome = planilha['B2']
    assert nome.value == FORMULA  # texto exatamente como digitado...
    assert nome.data_type == 's'  # ...mas guardado como texto, não como fórmula


def test_pdf_do_pedido_de_acesso_explica_os_dados(admin):
    from app.relatorios import explicacao_para_o_aluno
    texto = ' '.join(explicacao_para_o_aluno({'prontuario': ' jc12 '}, 3))
    assert 'tudo o que o sistema' in texto and 'JC12' in texto
    assert 'nome, curso e prontuário' in texto and 'Para quê' in texto and 'exclusão' in texto
    assert explicacao_para_o_aluno({'prontuario': 'JC12'}, 0) == \
        ['O sistema não guarda nenhum dado sobre o prontuário JC12.']
    # Com outro filtro o arquivo não tem tudo sobre o aluno: não diz que tem.
    assert explicacao_para_o_aluno({'prontuario': 'JC12', 'inicio': '2026-01-01'}, 3) == []
    assert explicacao_para_o_aluno({'busca': 'JC12'}, 3) == []
    assert explicacao_para_o_aluno({}, 3) == []
    # E o PDF sai normalmente nos dois casos.
    preparar(admin)
    for filtros in ({'prontuario': 'JC123'}, {'prontuario': 'NINGUEM'}):
        r = admin.get('/painel/relatorios/historico.pdf', query_string=filtros)
        assert r.status_code == 200 and r.data.startswith(b'%PDF')
