import pytest

from conftest import SENHA_ADMIN, api_login


@pytest.mark.parametrize('url', ['/painel/', '/painel/historico', '/painel/maquinas', '/painel/senha',
                                 '/painel/relatorios/historico.csv'])
def test_paginas_exigem_login(client, url):
    r = client.get(url)
    assert r.status_code == 302
    assert r.headers['Location'].startswith('/painel/login')


def test_login_do_admin(client, criar_admin):
    criar_admin()
    r = client.post('/painel/login', data={'usuario': 'admin', 'senha': 'errada'})
    assert 'inválidos' in r.get_data(as_text=True)
    r = client.post('/painel/login', data={'usuario': 'admin', 'senha': SENHA_ADMIN})
    assert r.headers['Location'] == '/painel/'


def test_login_so_redireciona_para_dentro_do_painel(client, criar_admin):
    criar_admin()
    r = client.post('/painel/login?proximo=https://site-externo.com/',
                    data={'usuario': 'admin', 'senha': SENHA_ADMIN})
    assert r.headers['Location'] == '/painel/'


def test_sessoes_ativas_e_encerrar(admin, db):
    api_login(admin)
    assert 'Sessões ativas (1)' in admin.get('/painel/').get_data(as_text=True)
    sessao_id = db.execute('SELECT id FROM sessoes').fetchone()[0]
    admin.post(f'/painel/sessoes/{sessao_id}/encerrar')
    assert 'Sessões ativas (0)' in admin.get('/painel/').get_data(as_text=True)


def test_filtros_do_historico(admin):
    api_login(admin, nome='Ana', curso='Informática', maquina='PC-01', horario='2026-01-10 08:00:00')
    api_login(admin, prontuario='JC2', nome='Bruno', curso='Mecânica', maquina='PC-02',
              horario='2026-02-20 08:00:00')

    def nomes(filtros):
        html = admin.get('/painel/historico', query_string=filtros).get_data(as_text=True)
        return {n for n in ('Ana', 'Bruno') if f'<td>{n}</td>' in html}

    assert nomes({}) == {'Ana', 'Bruno'}
    assert nomes({'inicio': '2026-02-01'}) == {'Bruno'}
    assert nomes({'fim': '2026-01-31'}) == {'Ana'}
    assert nomes({'busca': 'bru'}) == {'Bruno'}
    assert nomes({'curso': 'Informática'}) == {'Ana'}
    assert nomes({'maquina': 'PC-02'}) == {'Bruno'}
    assert nomes({'prontuario': 'jc2'}) == {'Bruno'}
    assert nomes({'prontuario': 'JC'}) == set()  # exato, não "contém"


def test_prontuario_leva_ao_historico_so_daquele_aluno(admin):
    api_login(admin, prontuario='JC2', nome='Bruno')
    html = admin.get('/painel/historico').get_data(as_text=True)
    assert 'href="/painel/historico?prontuario=JC2"' in html
    html = admin.get('/painel/historico?prontuario=JC2').get_data(as_text=True)
    assert 'Só o aluno de prontuário <strong>JC2</strong>' in html
    assert '<input type="hidden" name="prontuario" value="JC2">' in html  # mantido ao mudar outro filtro
    assert '/painel/relatorios/historico.pdf?prontuario=JC2' in html


def test_texto_dos_alunos_e_escapado(admin):
    api_login(admin, nome='<script>alert(1)</script>')
    html = admin.get('/painel/historico').get_data(as_text=True)
    assert '<script>alert(1)</script>' not in html
    assert '&lt;script&gt;' in html


def test_cadastro_e_desativacao_de_maquina(admin, db):
    admin.post('/painel/maquinas', data={'identificador': 'PC-10', 'descricao': 'Bancada 1'})
    maquina = db.execute("SELECT id, descricao, ativa FROM maquinas WHERE identificador = 'PC-10'").fetchone()
    assert (maquina['descricao'], maquina['ativa']) == ('Bancada 1', 1)
    admin.post(f'/painel/maquinas/{maquina["id"]}/alternar')
    assert db.execute('SELECT ativa FROM maquinas WHERE id = ?', (maquina['id'],)).fetchone()[0] == 0


def test_trocar_senha(admin, criar_admin, app):
    criar_admin('outro')

    def trocar(atual, nova, confirmacao):
        return admin.post('/painel/senha', data={'atual': atual, 'nova': nova, 'confirmacao': confirmacao},
                          follow_redirects=True).get_data(as_text=True)

    assert 'incorreta' in trocar('errada', 'nova-senha-1', 'nova-senha-1')
    assert 'pelo menos 8' in trocar(SENHA_ADMIN, 'curta', 'curta')
    assert 'não confere' in trocar(SENHA_ADMIN, 'nova-senha-1', 'outra-senha-1')
    assert 'Senha alterada' in trocar(SENHA_ADMIN, 'nova-senha-1', 'nova-senha-1')

    def entra(usuario, senha):
        r = app.test_client().post('/painel/login', data={'usuario': usuario, 'senha': senha})
        return r.status_code == 302

    assert not entra('admin', SENHA_ADMIN)
    assert entra('admin', 'nova-senha-1')
    assert entra('outro', SENHA_ADMIN)


def test_trocar_senha_expulsa_as_outras_sessoes(admin, app):
    # Se a senha vazou, quem entrou com ela não pode continuar logado depois da troca.
    intruso = app.test_client()
    intruso.post('/painel/login', data={'usuario': 'admin', 'senha': SENHA_ADMIN})
    assert intruso.get('/painel/').status_code == 200

    admin.post('/painel/senha', data={'atual': SENHA_ADMIN, 'nova': 'nova-senha-1', 'confirmacao': 'nova-senha-1'})

    assert intruso.get('/painel/').status_code == 302
    assert admin.get('/painel/').status_code == 200  # quem trocou continua dentro


def test_senha_trocada_fora_do_painel_expulsa_as_sessoes(admin, db):
    # Ex.: a CTI redefine a senha com criar_admin.py.
    db.execute("UPDATE administradores SET senha_hash = 'outro-hash' WHERE usuario = 'admin'")
    db.commit()
    assert admin.get('/painel/').status_code == 302


@pytest.fixture
def relogio_de_parede(monkeypatch):
    import app.painel as painel
    agora = {'t': 1_800_000_000.0}
    monkeypatch.setattr(painel, '_relogio_de_parede', lambda: agora['t'])
    return agora


def test_login_no_painel_expira_depois_de_um_dia_de_trabalho(client, criar_admin, relogio_de_parede):
    # Um painel esquecido aberto no balcão não pode mostrar os dados dos alunos para sempre,
    # mesmo com a página de sessões ativas se recarregando sozinha.
    criar_admin()
    client.post('/painel/login', data={'usuario': 'admin', 'senha': SENHA_ADMIN})
    relogio_de_parede['t'] += 10 * 60 * 60 - 1
    assert client.get('/painel/').status_code == 200
    relogio_de_parede['t'] += 2
    r = client.get('/painel/', follow_redirects=True)
    assert 'Sua sessão no painel expirou' in r.get_data(as_text=True)
    relogio_de_parede['t'] -= 2  # voltar o relógio não ressuscita o login
    assert client.get('/painel/').status_code == 302


def test_login_com_horario_no_futuro_nao_vale(client, criar_admin, relogio_de_parede):
    # Ex.: cookie de um servidor com o relógio errado; não pode valer "para sempre".
    criar_admin()
    client.post('/painel/login', data={'usuario': 'admin', 'senha': SENHA_ADMIN})
    relogio_de_parede['t'] -= 60  # pequeno ajuste automático do relógio do servidor: continua valendo
    assert client.get('/painel/').status_code == 200
    relogio_de_parede['t'] -= 10 * 60
    assert client.get('/painel/').status_code == 302


@pytest.fixture
def relogio(monkeypatch):
    """Relógio controlado pelo teste para o bloqueio de tentativas."""
    import app.painel as painel
    agora = {'t': 1000.0}
    monkeypatch.setattr(painel, '_relogio', lambda: agora['t'])
    return agora


def tentar(client, senha, ip='10.0.0.7'):
    return client.post('/painel/login', data={'usuario': 'admin', 'senha': senha},
                       environ_base={'REMOTE_ADDR': ip})


def test_muitas_senhas_erradas_bloqueiam_o_computador(client, criar_admin, relogio):
    criar_admin()
    for i in range(5):
        assert tentar(client, f'chute{i}').status_code == 200
    r = tentar(client, SENHA_ADMIN)  # bloqueado mesmo com a senha certa
    assert r.status_code == 429
    assert 'Muitas tentativas' in r.get_data(as_text=True)
    assert tentar(client, SENHA_ADMIN, ip='10.0.0.8').status_code == 302  # outro computador entra

    relogio['t'] += 15 * 60 + 1
    assert tentar(client, SENHA_ADMIN).status_code == 302


def test_acerto_zera_a_contagem_de_erros(app, criar_admin, relogio):
    criar_admin()
    client = app.test_client()
    for i in range(4):
        tentar(client, f'chute{i}')
    assert tentar(client, SENHA_ADMIN).status_code == 302
    for i in range(4):
        tentar(app.test_client(), f'chute{i}')
    assert tentar(app.test_client(), SENHA_ADMIN).status_code == 302


def test_usuario_inexistente_gasta_o_mesmo_trabalho_que_senha_errada(client, criar_admin, monkeypatch):
    # Pelo tempo de resposta não dá para descobrir quais usuários existem.
    from werkzeug.security import check_password_hash
    conferidos = []

    def conferir(guardado, senha):
        conferidos.append(guardado.split('$')[0])
        return check_password_hash(guardado, senha)
    monkeypatch.setattr('app.painel.check_password_hash', conferir)
    criar_admin()
    for usuario in ('admin', 'nao.existe'):
        resposta = client.post('/painel/login', data={'usuario': usuario, 'senha': 'errada'})
        assert 'Usuário ou senha inválidos' in resposta.get_data(as_text=True)
    assert len(conferidos) == 2 and conferidos[0] == conferidos[1]  # mesmo algoritmo e custo
