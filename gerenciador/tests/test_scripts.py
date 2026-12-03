"""Scripts de linha de comando: backup, criar_admin e limpar_registros."""
import os
import runpy
import sqlite3
from types import SimpleNamespace

import pytest
from werkzeug.security import check_password_hash

from app.db import BASE, conectar, criar_banco


def rodar(monkeypatch, script, *args):
    monkeypatch.setattr('sys.argv', [script, *args])
    runpy.run_path(os.path.join(BASE, script), run_name='__main__')


@pytest.fixture
def banco(monkeypatch, tmp_path):
    caminho = str(tmp_path / 'biblioteca.db')
    criar_banco(caminho)
    monkeypatch.setenv('DATABASE', caminho)
    return caminho


# --- backup.py ---

def test_backup_copia_o_banco(monkeypatch, tmp_path, banco):
    con = conectar(banco)
    con.execute("INSERT INTO usuarios (prontuario, nome, curso) VALUES ('JC1', 'Ana', 'Info')")
    con.commit()
    destino = tmp_path / 'backups'
    try:
        rodar(monkeypatch, 'backup.py', str(destino))
    finally:
        con.close()

    copias = list(destino.glob('biblioteca_*.db'))
    assert len(copias) == 1
    copia = sqlite3.connect(copias[0])
    try:
        assert copia.execute('SELECT nome FROM usuarios').fetchall() == [('Ana',)]
    finally:
        copia.close()


def test_backup_mantem_so_os_mais_recentes(monkeypatch, tmp_path, banco):
    destino = tmp_path / 'backups'
    destino.mkdir()
    antigos = ['biblioteca_20200101_000000.db', 'biblioteca_20200102_000000.db',
               'biblioteca_20200103_000000.db']
    for nome in antigos:
        (destino / nome).write_bytes(b'')
    (destino / 'outro_arquivo.db').write_bytes(b'')

    rodar(monkeypatch, 'backup.py', str(destino), '2')

    restantes = sorted(p.name for p in destino.iterdir())
    assert not set(antigos[:2]) & set(restantes)
    assert antigos[2] in restantes
    assert 'outro_arquivo.db' in restantes
    assert len([n for n in restantes if n.startswith('biblioteca_')]) == 2


# --- criar_admin.py ---

def digitar(monkeypatch, *senhas):
    respostas = iter(senhas)
    monkeypatch.setattr('getpass.getpass', lambda prompt='': next(respostas))


def senha_hash(banco, usuario):
    con = conectar(banco)
    try:
        linha = con.execute('SELECT senha_hash FROM administradores WHERE usuario = ?', (usuario,)).fetchone()
    finally:
        con.close()
    return linha and linha[0]


def test_criar_admin_e_trocar_senha(monkeypatch, banco, capsys):
    digitar(monkeypatch, 'senha-boa-1', 'senha-boa-1')
    rodar(monkeypatch, 'criar_admin.py', ' maria ')
    assert check_password_hash(senha_hash(banco, 'maria'), 'senha-boa-1')
    assert 'Administrador "maria" salvo.' in capsys.readouterr().out

    digitar(monkeypatch, 'senha-nova-2', 'senha-nova-2')
    rodar(monkeypatch, 'criar_admin.py', 'maria')
    assert check_password_hash(senha_hash(banco, 'maria'), 'senha-nova-2')


def test_criar_admin_cria_o_banco_se_nao_existir(monkeypatch, tmp_path):
    caminho = str(tmp_path / 'nova_pasta' / 'biblioteca.db')
    monkeypatch.setenv('DATABASE', caminho)
    digitar(monkeypatch, 'senha-boa-1', 'senha-boa-1')
    rodar(monkeypatch, 'criar_admin.py', 'maria')
    assert senha_hash(caminho, 'maria')


@pytest.mark.parametrize('senhas, mensagem', [
    (('curta', 'curta'), 'pelo menos 8'),
    (('senha-boa-1', 'outra-senha'), 'não conferem'),
])
def test_criar_admin_recusa_senha_invalida(monkeypatch, banco, senhas, mensagem):
    digitar(monkeypatch, *senhas)
    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, 'criar_admin.py', 'maria')
    assert mensagem in str(saida.value.code)
    assert senha_hash(banco, 'maria') is None


def test_criar_admin_exige_o_usuario(monkeypatch, banco):
    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, 'criar_admin.py')
    assert 'Uso:' in str(saida.value.code)


# --- limpar_registros.py (linha de comando; a lógica está em test_limpeza.py) ---

def test_limpar_registros_pela_linha_de_comando(monkeypatch, banco, capsys):
    rodar(monkeypatch, 'limpar_registros.py', '--meses', '12')
    assert 'Prazo: 12 meses.' in capsys.readouterr().out


@pytest.mark.parametrize('args', [[], ['--meses', '0']])
def test_limpar_registros_exige_prazo_valido(monkeypatch, banco, args):
    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, 'limpar_registros.py', *args)
    assert saida.value.code == 2


@pytest.fixture
def backups_bons(tmp_path):
    destino = tmp_path / 'backups'
    destino.mkdir()
    for dia in (1, 2, 3):
        (destino / f'biblioteca_2026010{dia}_000000.db').write_text('bom')
    return destino


def nomes_em(pasta):
    return sorted(p.name for p in pasta.iterdir())


@pytest.mark.parametrize('arquivo', ['nao_existe.db', 'vazio.db'])
def test_backup_com_banco_errado_nao_apaga_backups_bons(monkeypatch, tmp_path, backups_bons, arquivo):
    # Antes, um caminho errado criava um banco vazio, "fazia backup" dele e apagava um backup bom.
    caminho = tmp_path / arquivo
    if arquivo == 'vazio.db':
        sqlite3.connect(caminho).close()
    monkeypatch.setenv('DATABASE', str(caminho))
    antes = nomes_em(backups_bons)

    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, 'backup.py', str(backups_bons), '3')

    assert str(caminho) in str(saida.value.code)
    assert nomes_em(backups_bons) == antes
    assert caminho.exists() == (arquivo == 'vazio.db')  # não cria arquivo novo


class DiscoCheio(sqlite3.Connection):
    def backup(self, *_a, **_k):
        raise sqlite3.OperationalError('database or disk is full')


class CopiaCorrompida(sqlite3.Connection):
    def execute(self, sql, *args):
        if sql == 'PRAGMA quick_check':
            return SimpleNamespace(fetchone=lambda: ('*** in database main ***',))
        return super().execute(sql, *args)


@pytest.mark.parametrize('falha, na_copia', [(DiscoCheio, False), (CopiaCorrompida, True)])
def test_backup_com_erro_descarta_a_copia_e_mantem_os_antigos(monkeypatch, banco, backups_bons, falha, na_copia):
    conectar_de_verdade = sqlite3.connect

    def conectar_com_falha(caminho, *args, **kwargs):
        e_copia = os.path.dirname(caminho) == str(backups_bons)
        if e_copia == na_copia:
            kwargs['factory'] = falha
        return conectar_de_verdade(caminho, *args, **kwargs)

    monkeypatch.setattr(sqlite3, 'connect', conectar_com_falha)
    antes = nomes_em(backups_bons)
    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, 'backup.py', str(backups_bons), '3')
    assert 'descartada' in saida.value.code
    assert nomes_em(backups_bons) == antes  # nem cópia pela metade, nem backup antigo apagado


@pytest.mark.parametrize('quantidade', ['0', '-1', 'trinta'])
def test_backup_recusa_quantidade_invalida(monkeypatch, banco, backups_bons, quantidade):
    antes = nomes_em(backups_bons)
    with pytest.raises(SystemExit):
        rodar(monkeypatch, 'backup.py', str(backups_bons), quantidade)
    assert nomes_em(backups_bons) == antes


def test_limpar_registros_com_banco_inexistente(monkeypatch, tmp_path, capsys):
    caminho = tmp_path / 'nao_existe.db'
    monkeypatch.setenv('DATABASE', str(caminho))
    with pytest.raises(SystemExit) as saida:
        rodar(monkeypatch, 'limpar_registros.py', '--meses', '12')
    assert saida.value.code == 1
    assert 'Banco não encontrado' in capsys.readouterr().err
    assert not caminho.exists()


# --- servir.py ---

@pytest.fixture
def servir(monkeypatch, banco):
    """Roda servir.py sem abrir o servidor de verdade; devolve os argumentos do serve()."""
    monkeypatch.setenv('SECRET_KEY', 'teste')
    chamado = {}
    monkeypatch.setattr('waitress.serve', lambda app, **opcoes: chamado.update(app=app, **opcoes))

    def _servir():
        rodar(monkeypatch, 'servir.py')
        return chamado
    return _servir


def test_servir_mostra_o_banco_e_avisa_sem_token(monkeypatch, servir, banco, capsys):
    monkeypatch.delenv('API_TOKEN', raising=False)
    chamado = servir()
    saida = capsys.readouterr().out
    assert (chamado['host'], chamado['port'], chamado['threads']) == ('0.0.0.0', 5000, 8)
    assert f'Banco de dados: {os.path.abspath(banco)}' in saida
    assert 'API_TOKEN não definido' in saida


def test_servir_com_token_e_porta_configurados(monkeypatch, servir, capsys):
    monkeypatch.setenv('API_TOKEN', 'segredo')
    monkeypatch.setenv('HOST', '127.0.0.1')
    monkeypatch.setenv('PORT', '8080')
    chamado = servir()
    assert (chamado['host'], chamado['port']) == ('127.0.0.1', 8080)
    assert chamado['app'].config['API_TOKEN'] == 'segredo'
    assert 'API_TOKEN não definido' not in capsys.readouterr().out


# --- demo.py ---

@pytest.fixture
def pasta_demo(monkeypatch, tmp_path):
    """Faz o demo.py usar uma pasta temporária e não abrir o servidor de verdade."""
    import flask

    import app.db as modulo_db
    monkeypatch.setattr(modulo_db, 'BASE', str(tmp_path))
    monkeypatch.setattr(modulo_db, 'CAMINHO_PADRAO', str(tmp_path / 'database' / 'biblioteca.db'))
    monkeypatch.setenv('SECRET_KEY', 'teste')
    aberto = {}
    monkeypatch.setattr(flask.Flask, 'run', lambda app, **opcoes: aberto.update(app=app, **opcoes))

    real = tmp_path / 'database' / 'biblioteca.db'
    criar_banco(str(real))
    con = conectar(str(real))
    con.execute("INSERT INTO usuarios (prontuario, nome, curso) VALUES ('JC1', 'Aluna Real', 'Info')")
    con.commit()
    con.close()
    return SimpleNamespace(demo=tmp_path / 'database' / 'demo.db', real=real, aberto=aberto)


def conteudo(caminho):
    return caminho.read_bytes()


def total_sessoes(caminho):
    con = conectar(str(caminho))
    try:
        return con.execute('SELECT COUNT(*) FROM sessoes').fetchone()[0]
    finally:
        con.close()


def test_demo_cria_dados_ficticios_sem_tocar_no_banco_real(monkeypatch, pasta_demo, capsys):
    antes = conteudo(pasta_demo.real)
    rodar(monkeypatch, 'demo.py')
    saida = capsys.readouterr().out
    assert 'Gerando dados fictícios' in saida and 'demo1234' in saida
    assert total_sessoes(pasta_demo.demo) > 0
    assert (pasta_demo.aberto['host'], pasta_demo.aberto['port']) == ('127.0.0.1', 5001)
    assert pasta_demo.aberto['app'].config['DATABASE'] == str(pasta_demo.demo)
    assert conteudo(pasta_demo.real) == antes


def test_demo_reaproveita_os_dados_e_recriar_gera_de_novo(monkeypatch, pasta_demo, capsys):
    rodar(monkeypatch, 'demo.py')
    con = conectar(str(pasta_demo.demo))
    con.execute('DELETE FROM sessoes')
    con.commit()
    con.close()
    capsys.readouterr()

    rodar(monkeypatch, 'demo.py')
    assert 'Gerando' not in capsys.readouterr().out
    assert total_sessoes(pasta_demo.demo) == 0  # sem --recriar, mantém o que está lá

    antes = conteudo(pasta_demo.real)
    rodar(monkeypatch, 'demo.py', '--recriar')
    assert total_sessoes(pasta_demo.demo) > 0
    assert conteudo(pasta_demo.real) == antes
