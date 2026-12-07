"""remover_admin.py: tirar o acesso de quem não deve mais ver os dados dos alunos."""
import os
import runpy

import pytest

from app.db import BASE
from conftest import SENHA_ADMIN


@pytest.fixture
def rodar(monkeypatch, caminho_db, db):
    monkeypatch.setenv('DATABASE', caminho_db)
    monkeypatch.setattr('getpass.getuser', lambda: 'cti.joao')

    def _rodar(*args):
        monkeypatch.setattr('sys.argv', ['remover_admin.py', *args])
        with pytest.raises(SystemExit) as saida:
            runpy.run_path(os.path.join(BASE, 'remover_admin.py'), run_name='__main__')
        return saida.value.code
    return _rodar


def usuarios(db):
    return [r[0] for r in db.execute('SELECT usuario FROM administradores ORDER BY usuario')]


def test_lista_os_administradores(rodar, criar_admin, capsys):
    criar_admin('maria')
    criar_admin('joao')
    assert rodar() == 0
    saida = capsys.readouterr().out
    assert saida.index('joao') < saida.index('maria')


def test_remove_e_registra_na_auditoria(rodar, criar_admin, db, capsys):
    criar_admin('maria')
    criar_admin('joao')
    assert rodar('joao') == 0
    assert usuarios(db) == ['maria']
    assert [tuple(r) for r in db.execute('SELECT administrador, acao, detalhe FROM auditoria')] == \
        [('linha de comando (cti.joao)', 'removeu administrador', 'joao')]
    assert 'Não sobrou' not in capsys.readouterr().out


def test_usuario_inexistente_nao_altera_nada(rodar, criar_admin, db, capsys):
    criar_admin('maria')
    assert rodar('ninguem') == 1
    assert usuarios(db) == ['maria']
    assert db.execute('SELECT COUNT(*) FROM auditoria').fetchone()[0] == 0
    assert 'maria' in capsys.readouterr().out  # mostra quem existe, para corrigir o nome


def test_avisa_quando_nao_sobra_ninguem(rodar, criar_admin, capsys):
    criar_admin('maria')
    assert rodar('maria') == 0
    assert 'Não sobrou nenhum administrador' in capsys.readouterr().out


def test_quem_foi_removido_perde_o_painel_aberto(admin, rodar):
    assert admin.get('/painel/historico').status_code == 200
    rodar('admin')
    resposta = admin.get('/painel/historico')
    assert resposta.status_code == 302 and '/painel/login' in resposta.headers['Location']
    resposta = admin.post('/painel/login', data={'usuario': 'admin', 'senha': SENHA_ADMIN})
    assert 'Usuário ou senha inválidos' in resposta.get_data(as_text=True)  # nem entra de novo


def test_banco_inexistente(monkeypatch, tmp_path):
    monkeypatch.setenv('DATABASE', str(tmp_path / 'nao_existe.db'))
    monkeypatch.setattr('sys.argv', ['remover_admin.py'])
    with pytest.raises(SystemExit) as saida:
        runpy.run_path(os.path.join(BASE, 'remover_admin.py'), run_name='__main__')
    assert 'Banco não encontrado' in str(saida.value.code)
    assert not (tmp_path / 'nao_existe.db').exists()


def test_argumentos_demais_mostram_o_uso(rodar):
    assert 'Uso:' in rodar('a', 'b')


def test_lista_vazia_diz_como_criar(rodar, capsys):
    assert rodar() == 0
    assert 'Nenhum administrador' in capsys.readouterr().out
