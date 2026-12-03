import pytest

from conftest import api_login, api_logout


def test_login_cria_usuario_maquina_e_sessao(client, db):
    r = api_login(client)
    assert r.status_code == 201
    assert tuple(db.execute('SELECT prontuario, nome, curso FROM usuarios').fetchone()) == \
        ('JC123', 'Ana', 'Informática')
    assert db.execute('SELECT identificador FROM maquinas').fetchone()[0] == 'PC-01'
    assert db.execute('SELECT saida FROM sessoes').fetchone()[0] is None


def test_login_exige_todos_os_campos(client):
    r = client.post('/api/login', json={})
    assert r.status_code == 400
    for campo in ('prontuario', 'nome', 'curso', 'maquina'):
        assert campo in r.get_json()['erro']


@pytest.mark.parametrize('campo, maximo', [('prontuario', 30), ('nome', 150), ('curso', 150), ('maquina', 100)])
def test_login_recusa_campo_longo_demais(client, db, campo, maximo):
    assert api_login(client, **{campo: 'x' * maximo}).status_code == 201  # no limite ainda vale
    r = api_login(client, **{campo: 'x' * (maximo + 1)})
    assert r.status_code == 400
    assert r.get_json()['erro'] == f'{campo} muito longo (máximo {maximo} caracteres)'
    assert db.execute('SELECT COUNT(*) FROM sessoes').fetchone()[0] == 1


def test_requisicao_enorme_e_recusada_sem_gravar_nada(client, db):
    r = api_login(client, nome='x' * 100_000)
    assert r.status_code == 413
    assert db.execute('SELECT COUNT(*) FROM usuarios').fetchone()[0] == 0


def test_login_recusa_horario_invalido(client):
    assert api_login(client, horario='ontem').status_code == 400


def test_login_atualiza_nome_e_curso(client, db):
    api_login(client)
    api_login(client, nome='Ana Souza', curso='Mecânica', maquina='PC-02')
    assert db.execute('SELECT COUNT(*) FROM usuarios').fetchone()[0] == 1
    assert tuple(db.execute('SELECT nome, curso FROM usuarios').fetchone()) == ('Ana Souza', 'Mecânica')


def test_novo_login_fecha_sessao_aberta_na_mesma_maquina(client, db):
    api_login(client, horario='2026-01-10 08:00:00')
    api_login(client, prontuario='JC999', nome='Bruno', horario='2026-01-10 09:00:00')
    sessoes = db.execute('SELECT entrada, saida FROM sessoes ORDER BY id').fetchall()
    assert tuple(sessoes[0]) == ('2026-01-10 08:00:00', '2026-01-10 09:00:00')
    assert sessoes[1]['saida'] is None


def test_maquina_desativada_recusa_login(client, db):
    api_login(client)
    db.execute('UPDATE maquinas SET ativa = 0')
    db.commit()
    assert api_login(client).status_code == 403


def test_logout_fecha_a_sessao(client, db):
    api_login(client)
    assert api_logout(client).status_code == 200
    assert db.execute('SELECT saida FROM sessoes').fetchone()[0] is not None


def test_logout_sem_sessao_aberta(client):
    assert api_logout(client).status_code == 404


def test_logout_exige_maquina(client):
    assert client.post('/api/logout', json={}).status_code == 400


def test_eventos_da_fila_offline_guardam_o_horario_real(client, db):
    api_login(client, horario='2026-01-10 08:00:00')
    api_logout(client, horario='2026-01-10 09:30:00')
    assert tuple(db.execute('SELECT entrada, saida FROM sessoes').fetchone()) == \
        ('2026-01-10 08:00:00', '2026-01-10 09:30:00')


def test_logout_anterior_a_entrada_nao_fecha_a_sessao(client):
    api_login(client, horario='2026-01-10 08:00:00')
    assert api_logout(client, horario='2026-01-10 07:00:00').status_code == 404


def test_token_da_api(criar):
    client = criar(API_TOKEN='segredo').test_client()
    assert api_login(client).status_code == 401
    assert client.post('/api/login', json={}, headers={'X-Token': 'errado'}).status_code == 401
    r = client.post('/api/login', json={'prontuario': 'JC1', 'nome': 'A', 'curso': 'B', 'maquina': 'C'},
                    headers={'X-Token': 'segredo'})
    assert r.status_code == 201


def test_corpo_que_nao_e_objeto_json_e_recusado(client):
    # Um 500 aqui faria o cliente guardar o evento na fila e reenviar para sempre.
    for corpo in ('[1, 2]', '"texto"', '123'):
        for rota in ('/api/login', '/api/logout'):
            r = client.post(rota, data=corpo, content_type='application/json')
            assert r.status_code == 400, (rota, corpo)


def test_logout_recusa_horario_invalido(client):
    api_login(client)
    assert api_logout(client, horario='ontem').status_code == 400


@pytest.fixture
def relogio_do_servidor(monkeypatch):
    monkeypatch.setattr('app.api.agora', lambda: '2026-03-10 14:00:00')


def entrada_registrada(db):
    return db.execute('SELECT entrada FROM sessoes ORDER BY id DESC').fetchone()[0]


def test_relogio_atrasado_do_cliente_e_corrigido(client, db, relogio_do_servidor):
    # Bateria da placa-mãe fraca: a máquina acha que está em 2000.
    api_login(client, horario='2000-01-01 08:00:00', enviado_em='2000-01-01 08:00:00')
    assert entrada_registrada(db) == '2026-03-10 14:00:00'


def test_evento_da_fila_com_relogio_errado_mantem_o_intervalo(client, db, relogio_do_servidor):
    # Login feito offline 3 horas antes do envio, numa máquina com o relógio 1 dia adiantado.
    api_login(client, horario='2026-03-11 11:00:00', enviado_em='2026-03-11 14:00:00')
    api_logout(client, horario='2026-03-11 12:30:00', enviado_em='2026-03-11 14:00:00')
    sessao = db.execute('SELECT entrada, saida FROM sessoes').fetchone()
    assert tuple(sessao) == ('2026-03-10 11:00:00', '2026-03-10 12:30:00')


def test_pequena_diferenca_de_relogio_e_ignorada(client, db, relogio_do_servidor):
    api_login(client, horario='2026-03-10 13:59:00', enviado_em='2026-03-10 14:01:00')
    assert entrada_registrada(db) == '2026-03-10 13:59:00'


def test_horario_no_futuro_vira_o_horario_do_servidor(client, db, relogio_do_servidor):
    # Cliente antigo, que não manda enviado_em, com o relógio adiantado.
    api_login(client, horario='2030-06-01 08:00:00')
    assert entrada_registrada(db) == '2026-03-10 14:00:00'


def test_correcao_que_sairia_do_calendario_e_recusada(client, relogio_do_servidor):
    assert api_login(client, horario='0001-01-01 00:00:00', enviado_em='9999-12-31 00:00:00').status_code == 400
