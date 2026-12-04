"""Auditoria do painel: o que cada administrador fez (LGPD, art. 37)."""
from datetime import datetime, timedelta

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
    admin.post(f'/painel/sessoes/{sessao}/encerrar')
    texto = str(registros(db))
    assert 'com busca por nome/prontuário' in texto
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
    assert [r[0] for r in db.execute('SELECT quando FROM auditoria')] == [recente]
    assert '1 registros da auditoria apagados' in capsys.readouterr().out


def test_limpeza_funciona_em_banco_ainda_sem_a_auditoria(db, capsys):
    # Código atualizado, mas o servidor ainda não reiniciou para criar a tabela nova.
    db.execute('DROP TABLE auditoria')
    db.commit()
    limpar(db, 12, confirmar=True)
    assert 'Prazo: 12 meses' in capsys.readouterr().out
