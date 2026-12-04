"""Criação do app e detalhes do painel não cobertos em test_painel.py."""
import re

import pytest

from app import create_app, db as modulo_db
from conftest import api_login, api_logout


def test_chave_secreta_e_gerada_uma_vez_e_reaproveitada(monkeypatch, tmp_path):
    monkeypatch.delenv('SECRET_KEY', raising=False)
    monkeypatch.setattr(modulo_db, 'BASE', str(tmp_path))
    config = {'TESTING': True, 'DATABASE': str(tmp_path / 'teste.db')}

    primeira = create_app(config).config['SECRET_KEY']
    assert len(primeira) == 64
    assert (tmp_path / 'instance' / 'secret.key').read_text().strip() == primeira
    assert create_app(config).config['SECRET_KEY'] == primeira


def test_raiz_leva_ao_painel(client):
    r = client.get('/')
    assert r.status_code == 302
    assert r.headers['Location'] == '/painel/'


def test_filtro_duracao(app):
    duracao = app.jinja_env.filters['duracao']
    assert duracao(None) == '—'
    assert duracao(5) == '0h 05min'
    assert duracao(125) == '2h 05min'


def test_maquina_sem_identificador_e_recusada(admin, db):
    r = admin.post('/painel/maquinas', data={'identificador': '  ', 'descricao': 'x'}, follow_redirects=True)
    assert 'Informe o identificador' in r.get_data(as_text=True)
    assert db.execute('SELECT COUNT(*) FROM maquinas').fetchone()[0] == 0


def test_cadastrar_maquina_existente_atualiza_descricao(admin, db):
    admin.post('/painel/maquinas', data={'identificador': 'PC-10', 'descricao': 'Antiga'})
    admin.post('/painel/maquinas', data={'identificador': 'PC-10', 'descricao': 'Nova'})
    linhas = db.execute("SELECT descricao FROM maquinas WHERE identificador = 'PC-10'").fetchall()
    assert [tuple(r) for r in linhas] == [('Nova',)]


def test_encerrar_sessao_ja_encerrada_nao_muda_a_saida(admin, db):
    api_login(admin, horario='2026-03-01 08:00:00')
    api_logout(admin, horario='2026-03-01 09:00:00')
    sessao_id = db.execute('SELECT id FROM sessoes').fetchone()[0]
    admin.post(f'/painel/sessoes/{sessao_id}/encerrar')
    assert db.execute('SELECT saida FROM sessoes').fetchone()[0] == '2026-03-01 09:00:00'


def test_sair_do_painel(admin):
    r = admin.post('/painel/sair')
    assert r.headers['Location'] == '/painel/login'
    assert admin.get('/painel/').status_code == 302


def test_cabecalhos_de_seguranca(client):
    r = client.get('/painel/login')
    assert r.headers['X-Frame-Options'] == 'DENY'
    politica = r.headers['Content-Security-Policy']
    for regra in ("frame-ancestors 'none'", "script-src 'none'", "object-src 'none'", "form-action 'self'"):
        assert regra in politica
    assert r.headers['X-Content-Type-Options'] == 'nosniff'
    assert r.headers['Referrer-Policy'] == 'same-origin'


@pytest.mark.parametrize('pagina', ['/painel/', '/painel/historico', '/painel/estatisticas/',
                                    '/painel/relatorios/historico.csv', '/painel/relatorios/historico.xlsx',
                                    '/painel/relatorios/historico.pdf'])
def test_dados_dos_alunos_nao_ficam_no_cache_do_navegador(admin, pagina):
    api_login(admin)
    r = admin.get(pagina)
    assert r.status_code == 200
    assert r.headers['Cache-Control'] == 'no-store'


# As únicas rotas abertas sem login no painel. A API usa o token, que fica no config.ini das
# máquinas (os alunos conseguem lê-lo); por isso ela só registra eventos e nunca devolve dados.
ROTAS_PUBLICAS = {'api.login', 'api.logout', 'painel.login', 'painel.sair', 'inicio', 'static'}


def test_toda_rota_com_dados_exige_login_no_painel(app, client):
    argumentos = {'sessao_id': 1, 'maquina_id': 1, 'formato': 'csv'}
    verificadas = 0
    with app.test_request_context():
        from flask import url_for
        for regra in app.url_map.iter_rules():
            if regra.endpoint in ROTAS_PUBLICAS:
                continue
            url = url_for(regra.endpoint, **{a: argumentos[a] for a in regra.arguments})
            for metodo in regra.methods - {'HEAD', 'OPTIONS'}:
                r = client.open(url, method=metodo)
                assert r.status_code == 302 and r.headers['Location'].startswith('/painel/login'), \
                    f'{metodo} {url} ({regra.endpoint}) respondeu {r.status_code} sem login'
                verificadas += 1
    assert verificadas >= 10  # o teste realmente percorreu as rotas


def test_respostas_da_api_nao_trazem_dados_de_outros_alunos(client):
    api_login(client, prontuario='SP111', nome='Ana Primeira', curso='Info')
    # Outro aluno entra na mesma máquina: a sessão da Ana é fechada, mas nada dela volta.
    r = api_login(client, prontuario='SP222', nome='Bruno Segundo', curso='Info')
    assert r.status_code == 201 and set(r.get_json()) == {'sessao_id', 'entrada'}
    r = api_logout(client)
    assert r.status_code == 200 and set(r.get_json()) == {'saida', 'encerradas'}
    for metodo in ('GET', 'PUT', 'DELETE'):
        assert client.open('/api/login', method=metodo).status_code == 405


def test_nenhuma_pagina_do_painel_depende_de_javascript(admin):
    # O cabeçalho acima bloqueia scripts; uma página que precisasse de JS ficaria quebrada.
    api_login(admin)
    for pagina in ('/painel/', '/painel/historico', '/painel/maquinas', '/painel/senha', '/painel/estatisticas/',
                   '/painel/auditoria'):
        r = admin.get(pagina)
        assert r.status_code == 200, pagina
        html = r.get_data(as_text=True).lower()
        assert '<script' not in html and 'javascript:' not in html, pagina
        # onclick, onsubmit, onchange...: o navegador também ignora esses com a política acima.
        assert not re.search(r'\son[a-z]+\s*=', html), pagina


def test_formulario_vindo_de_outro_site_e_recusado(admin, db):
    r = admin.post('/painel/maquinas', data={'identificador': 'PC-FALSO'},
                   headers={'Origin': 'http://site-malicioso.example'})
    assert r.status_code == 403
    assert db.execute('SELECT COUNT(*) FROM maquinas').fetchone()[0] == 0


def test_formulario_do_proprio_painel_e_aceito(admin, db):
    r = admin.post('/painel/maquinas', data={'identificador': 'PC-01'}, headers={'Origin': 'http://localhost'})
    assert r.status_code == 302
    assert db.execute('SELECT COUNT(*) FROM maquinas').fetchone()[0] == 1


def test_api_nao_depende_da_origem(client):
    # Os clientes das máquinas não são navegadores; a API tem o token como proteção.
    r = client.post('/api/login', json={'prontuario': 'JC1', 'nome': 'A', 'curso': 'B', 'maquina': 'C'},
                    headers={'Origin': 'http://outro.example'})
    assert r.status_code == 201
