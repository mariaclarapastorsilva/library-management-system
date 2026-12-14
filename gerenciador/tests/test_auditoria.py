"""Auditoria do painel: o que cada administrador fez (LGPD, art. 37)."""
import os
import runpy
from datetime import datetime, timedelta

import pytest

from apagar_aluno import apagar
from app.db import BASE
from conftest import SENHA_ADMIN, api_login
from limpar_registros import limpar


def registros(db):
    return [(r['administrador'], r['acao'], r['detalhe'])
            for r in db.execute('SELECT * FROM auditoria ORDER BY id')]


def test_entrada_no_painel_e_registrada(admin, db):
    assert registros(db) == [('admin', 'entrou no painel', 'computador 127.0.0.1')]


def test_senha_errada_nao_e_registrada(client, criar_admin, db):
    # Só o que um administrador fez; tentativas erradas já têm o bloqueio por computador.
    criar_admin()
    client.post('/painel/login', data={'usuario': 'admin', 'senha': 'errada'})
    assert registros(db) == []


def test_exportacoes_sao_registradas_com_os_filtros(admin, db):
    api_login(admin)
    admin.get('/painel/relatorios/historico.pdf')
    admin.get('/painel/relatorios/historico.csv', query_string={'inicio': '2026-03-01', 'curso': 'Informática',
                                                                 'maquina': 'PC-01'})
    assert registros(db)[1:] == [
        ('admin', 'exportou relatório', 'PDF; sem filtros (histórico inteiro)'),
        ('admin', 'exportou relatório', 'CSV; período 2026-03-01 a hoje; curso Informática; máquina PC-01'),
    ]


def test_consulta_a_um_aluno_e_registrada_e_lista_geral_nao(admin, db):
    api_login(admin)
    admin.get('/painel/historico')
    admin.get('/painel/historico', query_string={'curso': 'Informática', 'inicio': '2026-03-01'})
    assert len(registros(db)) == 1  # só a entrada no painel
    admin.get('/painel/historico', query_string={'busca': 'Ana'})
    admin.get('/painel/historico', query_string={'prontuario': 'JC123', 'maquina': 'PC-01'})
    assert registros(db)[1:] == [
        ('admin', 'consultou aluno no histórico', 'com busca por nome/prontuário'),
        ('admin', 'consultou aluno no histórico', 'máquina PC-01; só um aluno (prontuário exato)'),
    ]


def test_formato_invalido_nao_e_registrado(admin, db):
    assert admin.get('/painel/relatorios/historico.doc').status_code == 404
    assert len(registros(db)) == 1  # só a entrada no painel


def test_acoes_do_painel_sao_registradas(admin, db):
    api_login(admin)
    sessao = db.execute('SELECT id FROM sessoes').fetchone()[0]
    admin.post(f'/painel/sessoes/{sessao}/encerrar')
    admin.post(f'/painel/sessoes/{sessao}/encerrar')  # já encerrada: nada a registrar
    admin.post('/painel/maquinas', data={'identificador': 'PC-02', 'descricao': 'Bancada 2'})
    maquina = db.execute("SELECT id FROM maquinas WHERE identificador = 'PC-02'").fetchone()[0]
    admin.post(f'/painel/maquinas/{maquina}/alternar')
    admin.post(f'/painel/maquinas/{maquina}/alternar')
    admin.post('/painel/senha', data={'atual': SENHA_ADMIN, 'nova': 'nova-senha-123',
                                      'confirmacao': 'nova-senha-123'})
    assert [(acao, detalhe) for _, acao, detalhe in registros(db)[1:]] == [
        ('encerrou uma sessão', f'sessão {sessao}, máquina PC-01'),
        ('salvou máquina', 'PC-02'),
        ('desativou máquina', 'PC-02'),
        ('ativou máquina', 'PC-02'),
        ('trocou a própria senha', ''),
    ]


def test_auditoria_nunca_guarda_nome_nem_prontuario(admin, db):
    # Assim, apagar os dados de um aluno (apagar_aluno.py) não precisa mexer na auditoria.
    api_login(admin, prontuario='SP777', nome='Carla Auditada', curso='Info')
    sessao = db.execute('SELECT id FROM sessoes').fetchone()[0]
    for formato in ('csv', 'xlsx', 'pdf'):
        admin.get(f'/painel/relatorios/historico.{formato}', query_string={'busca': 'Carla Auditada'})
        admin.get(f'/painel/relatorios/historico.{formato}', query_string={'busca': 'SP777'})
        admin.get(f'/painel/relatorios/historico.{formato}', query_string={'prontuario': 'SP777'})
    for filtro in ({'busca': 'Carla Auditada'}, {'busca': 'SP777'}, {'prontuario': 'SP777'}):
        admin.get('/painel/historico', query_string=filtro)
    admin.post(f'/painel/sessoes/{sessao}/encerrar')
    texto = str(registros(db))
    assert 'com busca por nome/prontuário' in texto and 'só um aluno (prontuário exato)' in texto
    assert 'Carla' not in texto and 'SP777' not in texto


def test_pagina_da_auditoria(admin):
    admin.get('/painel/relatorios/historico.csv')
    html = admin.get('/painel/auditoria').get_data(as_text=True)
    assert 'entrou no painel' in html and 'exportou relatório' in html


def test_limpeza_apaga_a_auditoria_antiga(db, capsys):
    antigo = (datetime.now() - timedelta(days=500)).strftime('%Y-%m-%d %H:%M:%S')
    recente = (datetime.now() - timedelta(days=10)).strftime('%Y-%m-%d %H:%M:%S')
    for quando in (antigo, recente):
        db.execute("INSERT INTO auditoria (quando, administrador, acao) VALUES (?, 'admin', 'exportou relatório')",
                   (quando,))
    db.commit()
    limpar(db, 12, confirmar=False)
    assert db.execute('SELECT COUNT(*) FROM auditoria').fetchone()[0] == 2
    limpar(db, 12, confirmar=True)
    restantes = db.execute('SELECT quando, acao FROM auditoria ORDER BY id').fetchall()
    assert restantes[0]['quando'] == recente  # o antigo saiu
    assert [r['acao'] for r in restantes] == ['exportou relatório', 'limpeza de registros antigos']
    assert '1 registros da auditoria apagados' in capsys.readouterr().out


# --- scripts rodados no servidor ---

@pytest.fixture
def conta_do_windows(monkeypatch):
    monkeypatch.setattr('getpass.getuser', lambda: 'cti.joao')


def test_limpeza_fica_na_auditoria(db, conta_do_windows):
    antigo = (datetime.now() - timedelta(days=500)).strftime('%Y-%m-%d %H:%M:%S')
    db.execute("INSERT INTO usuarios (prontuario, nome, curso) VALUES ('SP1', 'Ana', 'Info')")
    db.execute("INSERT INTO maquinas (identificador) VALUES ('PC-01')")
    db.execute('INSERT INTO sessoes (usuario_id, maquina_id, entrada, saida) VALUES (1, 1, ?, ?)', (antigo, antigo))
    db.commit()
    limpar(db, 12, confirmar=False)
    assert registros(db) == []  # só mostrar não é registrado
    limpar(db, 12, confirmar=True)
    [(quem, acao, detalhe)] = registros(db)
    assert (quem, acao) == ('linha de comando (cti.joao)', 'limpeza de registros antigos')
    assert detalhe.startswith('prazo 12 meses') and '1 sessões, 1 alunos' in detalhe


def test_exclusao_a_pedido_fica_na_auditoria_sem_identificar_o_aluno(db, conta_do_windows):
    db.execute("INSERT INTO usuarios (prontuario, nome, curso) VALUES ('SP888', 'Davi Pediu', 'Info')")
    db.commit()
    apagar(db, 'SP888', confirmar=True)
    assert registros(db) == [('linha de comando (cti.joao)', 'apagou os dados de um aluno a pedido',
                              'cadastro e 0 sessões')]


def test_criar_admin_e_redefinir_senha_ficam_na_auditoria(monkeypatch, caminho_db, db, conta_do_windows):
    monkeypatch.setenv('DATABASE', caminho_db)
    for _ in range(2):
        senhas = iter(['senha-boa-1'] * 2)
        monkeypatch.setattr('getpass.getpass', lambda _prompt='': next(senhas))
        monkeypatch.setattr('sys.argv', ['criar_admin.py', 'maria'])
        runpy.run_path(os.path.join(BASE, 'criar_admin.py'), run_name='__main__')
    assert registros(db) == [('linha de comando (cti.joao)', 'criou administrador', 'maria'),
                             ('linha de comando (cti.joao)', 'redefiniu a senha de administrador', 'maria')]


def test_conta_do_windows_desconhecida_nao_impede_o_registro(db, monkeypatch):
    def sem_conta():
        raise OSError('sem USERNAME')
    monkeypatch.setattr('getpass.getuser', sem_conta)
    apagar(db, 'SP000', confirmar=True)  # não existe: nada a registrar
    db.execute("INSERT INTO usuarios (prontuario, nome, curso) VALUES ('SP1', 'Ana', 'Info')")
    apagar(db, 'SP1', confirmar=True)
    assert registros(db)[0][0] == 'linha de comando (desconhecida)'


def test_limpeza_funciona_em_banco_ainda_sem_a_auditoria(db, capsys):
    # Código atualizado, mas o servidor ainda não reiniciou para criar a tabela nova.
    db.execute('DROP TABLE auditoria')
    db.commit()
    limpar(db, 12, confirmar=True)
    assert 'Prazo: 12 meses' in capsys.readouterr().out
    apagar(db, 'SP000', confirmar=True)  # os outros scripts também não falham


def _limpeza_em(db, dias_atras):
    quando = (datetime.now() - timedelta(days=dias_atras)).strftime('%Y-%m-%d %H:%M:%S')
    db.execute("INSERT INTO auditoria (quando, administrador, acao, detalhe) "
               "VALUES (?, 'linha de comando (SYSTEM)', 'limpeza de registros antigos', 'prazo 12 meses: nada a apagar')",
               (quando,))
    db.commit()
    return quando


def test_avisa_quando_a_limpeza_nunca_rodou(admin):
    html = admin.get('/painel/auditoria').get_data(as_text=True)
    assert 'A limpeza de registros antigos nunca rodou' in html


def test_mostra_a_ultima_limpeza(admin, db):
    _limpeza_em(db, 90)
    quando = _limpeza_em(db, 5)
    html = admin.get('/painel/auditoria').get_data(as_text=True)
    assert f'Última limpeza de registros antigos: {quando[:16]}' in html
    assert 'class="msg erro"' not in html


def test_avisa_quando_a_limpeza_parou(admin, db):
    quando = _limpeza_em(db, 41)
    html = admin.get('/painel/auditoria').get_data(as_text=True)
    assert f'não roda desde {quando[:10]}' in html


def test_limpeza_de_verdade_tira_o_aviso(admin, db):
    limpar(db, 12, confirmar=True)  # nada a apagar, mas rodou
    html = admin.get('/painel/auditoria').get_data(as_text=True)
    assert 'Última limpeza' in html and 'nada a apagar' in html
