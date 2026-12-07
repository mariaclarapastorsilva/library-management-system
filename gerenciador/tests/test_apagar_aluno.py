"""apagar_aluno.py: exclusão dos dados de um aluno a pedido dele (LGPD)."""
import os
import runpy

import pytest

from app.db import BASE, conectar, criar_banco
from apagar_aluno import apagar


@pytest.fixture
def caminho(tmp_path, monkeypatch):
    caminho = str(tmp_path / 'biblioteca.db')
    criar_banco(caminho)
    con = conectar(caminho)
    maquina = con.execute("INSERT INTO maquinas (identificador) VALUES ('PC-01')").lastrowid
    for prontuario, nome in [('SP111', 'Ana Pedeexclusao'), ('SP222', 'Bruno Fica')]:
        usuario = con.execute("INSERT INTO usuarios (prontuario, nome, curso) VALUES (?, ?, 'Info')",
                              (prontuario, nome)).lastrowid
        for dia in (1, 2, 3):
            con.execute('INSERT INTO sessoes (usuario_id, maquina_id, entrada, saida) VALUES (?, ?, ?, ?)',
                        (usuario, maquina, f'2026-03-0{dia} 10:00:00', f'2026-03-0{dia} 11:00:00'))
    con.commit()
    con.close()
    monkeypatch.setenv('DATABASE', caminho)
    return caminho


def contar(caminho):
    con = conectar(caminho)
    try:
        return {p: n for p, n in con.execute('SELECT u.prontuario, COUNT(s.id) FROM usuarios u '
                                             'LEFT JOIN sessoes s ON s.usuario_id = u.id GROUP BY u.id')}
    finally:
        con.close()


def com_conexao(caminho, *args):
    con = conectar(caminho)
    try:
        return apagar(con, *args)
    finally:
        con.close()


def test_sem_confirmar_so_mostra(caminho, capsys):
    assert com_conexao(caminho, 'SP111', False) is True
    saida = capsys.readouterr().out
    assert 'Ana Pedeexclusao' in saida and '3 sessões' in saida and 'Nada foi alterado' in saida
    assert contar(caminho) == {'SP111': 3, 'SP222': 3}


def test_apaga_cadastro_e_sessoes_so_do_aluno(caminho):
    assert com_conexao(caminho, ' sp111 ', True) is True  # como digitado: minúsculas e espaços
    assert contar(caminho) == {'SP222': 3}


def test_dados_apagados_nao_ficam_no_arquivo_do_banco(caminho):
    # Sem reescrever o arquivo, o nome continuaria nas páginas livres do SQLite.
    com_conexao(caminho, 'SP111', True)
    for arquivo in (caminho, caminho + '-wal'):
        if os.path.exists(arquivo):
            with open(arquivo, 'rb') as f:
                assert b'Pedeexclusao' not in f.read()


def test_sessao_em_andamento_tambem_e_apagada(caminho, capsys):
    con = conectar(caminho)
    con.execute("INSERT INTO sessoes (usuario_id, maquina_id, entrada) "
                "SELECT id, 1, '2026-03-10 09:00:00' FROM usuarios WHERE prontuario = 'SP111'")
    con.commit()
    con.close()
    com_conexao(caminho, 'SP111', True)
    assert 'usando um computador agora' in capsys.readouterr().out
    assert contar(caminho) == {'SP222': 3}


def rodar(monkeypatch, *args):
    monkeypatch.setattr('sys.argv', ['apagar_aluno.py', *args])
    runpy.run_path(os.path.join(BASE, 'apagar_aluno.py'), run_name='__main__')


def test_linha_de_comando(caminho, monkeypatch, capsys):
    rodar(monkeypatch, 'SP111', '--confirmar')
    assert 'Feito' in capsys.readouterr().out
    assert contar(caminho) == {'SP222': 3}


def test_prontuario_inexistente_sai_com_erro(caminho, monkeypatch, capsys):
    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, 'SP999', '--confirmar')
    assert saida.value.code == 1
    assert 'Nenhum aluno' in capsys.readouterr().out
    assert contar(caminho) == {'SP111': 3, 'SP222': 3}


def test_banco_inexistente_nao_e_criado(tmp_path, monkeypatch):
    caminho = tmp_path / 'nao_existe.db'
    monkeypatch.setenv('DATABASE', str(caminho))
    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, 'SP111', '--confirmar')
    assert saida.value.code == 1
    assert not caminho.exists()


def test_prontuario_em_branco_nao_apaga_nada(caminho, monkeypatch, capsys):
    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, '  ', '--confirmar')
    assert saida.value.code == 2  # erro de uso do argparse
    assert 'informe o prontuário' in capsys.readouterr().err
    assert contar(caminho) == {'SP111': 3, 'SP222': 3}


def test_apaga_mesmo_em_banco_ainda_sem_a_auditoria(caminho):
    # Código atualizado, mas o servidor ainda não reiniciou para criar a tabela nova:
    # o pedido do aluno é atendido mesmo assim, só não fica registrado.
    con = conectar(caminho)
    con.execute('DROP TABLE auditoria')
    con.commit()
    con.close()
    com_conexao(caminho, 'SP111', True)
    assert contar(caminho) == {'SP222': 3}
