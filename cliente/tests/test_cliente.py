import json
import os
from datetime import datetime

import pytest

import cliente as C


@pytest.fixture(autouse=True)
def arquivos_temporarios(tmp_path, monkeypatch):
    """Cada teste usa fila, sessão, log e configuração próprios, longe da pasta real."""
    for nome, arquivo in [('ARQ_FILA', 'fila.json'), ('ARQ_SESSAO', 'sessao.json'), ('ARQ_LOG', 'cliente.log'),
                          ('ARQ_CONFIG', 'config.ini'), ('ARQ_CONFIG_EXEMPLO', 'config.example.ini')]:
        monkeypatch.setattr(C, nome, str(tmp_path / arquivo))
    return tmp_path


class ApiFalsa:
    """Responde com os status da lista, em ordem; None simula servidor fora do ar."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.enviados = []

    def enviar(self, caminho, dados):
        status = self.respostas.pop(0)
        if status is None:
            raise C.ErroRede('fora do ar')
        self.enviados.append(caminho)
        return status, {'erro': 'recusado'} if status >= 400 else {}


def fila_com(api, *caminhos):
    fila = C.Fila(api)
    for caminho in caminhos:
        fila.adicionar(caminho, {'maquina': 'PC'})
    return fila


def test_fila_envia_em_ordem_e_esvazia():
    api = ApiFalsa(201, 200)
    fila = fila_com(api, '/api/login', '/api/logout')
    assert fila.enviar() == 0
    assert api.enviados == ['/api/login', '/api/logout']
    assert fila.pendentes() == 0


def test_fila_guarda_tudo_com_servidor_fora_do_ar():
    fila = fila_com(ApiFalsa(None), '/api/login', '/api/logout')
    assert fila.enviar() == 2


def test_fila_para_no_meio_e_continua_depois():
    api = ApiFalsa(201, None, 200)
    fila = fila_com(api, '/api/login', '/api/logout')
    assert fila.enviar() == 1
    assert fila.enviar() == 0
    assert api.enviados == ['/api/login', '/api/logout']


def test_fila_descarta_evento_recusado_e_anota_no_log():
    fila = fila_com(ApiFalsa(404), '/api/logout')
    assert fila.enviar() == 0
    with open(C.ARQ_LOG, encoding='utf-8') as f:
        assert 'evento descartado (404' in f.read()


def test_log_do_evento_descartado_nao_tem_dados_pessoais():
    # O cliente.log fica na máquina dos alunos e não entra na limpeza de registros (LGPD).
    fila = C.Fila(ApiFalsa(400))
    fila.adicionar('/api/login', {'prontuario': 'JC123456', 'nome': 'Ana Souza', 'curso': 'Informática',
                                  'maquina': 'BIB-01', 'horario': '2026-03-01 10:00:00'})
    fila.enviar()
    with open(C.ARQ_LOG, encoding='utf-8') as f:
        conteudo = f.read()
    assert 'BIB-01' in conteudo and '2026-03-01 10:00:00' in conteudo
    for dado_pessoal in ('JC123456', 'Ana Souza', 'Informática'):
        assert dado_pessoal not in conteudo


def test_log_nao_cresce_para_sempre(monkeypatch):
    monkeypatch.setattr(C, 'TAMANHO_MAXIMO_LOG', 100)
    for i in range(20):
        C.log(f'linha {i:02d} ' + 'x' * 20)
    with open(C.ARQ_LOG, encoding='utf-8') as f:
        atual = f.read()
    with open(C.ARQ_LOG + '.1', encoding='utf-8') as f:
        anterior = f.read()
    assert 'linha 19' in atual
    assert len(atual) <= 100 + 50 and len(anterior) <= 100 + 50
    assert 'linha 00' not in atual + anterior  # o mais antigo já saiu


def test_fila_mantem_eventos_quando_o_token_esta_errado():
    fila = fila_com(ApiFalsa(401), '/api/login', '/api/logout')
    assert fila.enviar() == 2


def test_arquivo_da_fila_corrompido_nao_derruba_o_cliente():
    with open(C.ARQ_FILA, 'w') as f:
        f.write('{ meio arquivo')
    assert C.Fila(ApiFalsa()).pendentes() == 0


def test_gravar_json_nao_deixa_arquivo_temporario(arquivos_temporarios):
    C.gravar_json(C.ARQ_FILA, [{'a': 'ç'}])
    with open(C.ARQ_FILA, encoding='utf-8') as f:
        assert json.load(f) == [{'a': 'ç'}]
    assert not list(arquivos_temporarios.glob('*.tmp'))


def test_config_padrao_sem_arquivos(monkeypatch):
    monkeypatch.setattr(C.socket, 'gethostname', lambda: 'MAQUINA-X')
    cfg = C.carregar_config()
    assert cfg['url'] == 'http://127.0.0.1:5000'
    assert cfg['maquina'] == 'MAQUINA-X'
    assert cfg['bloqueio'] is False
    assert cfg['aviso'] == '' and cfg['senha_manutencao'] == ''


def test_config_ini_sobrescreve_o_exemplo():
    with open(C.ARQ_CONFIG_EXEMPLO, 'w', encoding='utf-8') as f:
        f.write('[servidor]\nurl = http://exemplo:5000\ntoken = t1\n[cliente]\nbloqueio = nao\n')
    with open(C.ARQ_CONFIG, 'w', encoding='utf-8') as f:
        f.write('[servidor]\nurl = http://10.0.0.5:5000/\n[maquina]\nid = BIB-01\n'
                '[cliente]\nbloqueio = sim\naviso = 100% registrado\n    segunda linha\n')
    cfg = C.carregar_config()
    assert cfg['url'] == 'http://10.0.0.5:5000'  # barra final removida
    assert cfg['token'] == 't1'                   # veio do exemplo
    assert cfg['maquina'] == 'BIB-01'
    assert cfg['bloqueio'] is True
    assert cfg['aviso'] == '100% registrado\nsegunda linha'


def test_senha_de_manutencao():
    guardado = C.gerar_hash_senha('manutencao123')
    assert 'manutencao123' not in guardado
    assert C.conferir_senha('manutencao123', guardado)
    assert not C.conferir_senha('outra', guardado)
    assert not C.conferir_senha('manutencao123', 'formato-invalido')
    assert C.gerar_hash_senha('manutencao123') != guardado  # sal aleatório


def test_api_sem_servidor_vira_erro_de_rede():
    with pytest.raises(C.ErroRede):
        C.Api('http://127.0.0.1:9', '', 1).enviar('/api/login', {})


@pytest.fixture
def servidor_http():
    """Servidor HTTP local que responde com o status e o corpo definidos pelo teste."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    resposta = {'status': 200, 'corpo': b'{}', 'recebido': None}

    class Tratador(BaseHTTPRequestHandler):
        def do_POST(self):
            tamanho = int(self.headers['Content-Length'])
            resposta['recebido'] = (self.path, self.headers.get('X-Token'), json.loads(self.rfile.read(tamanho)))
            self.send_response(resposta['status'])
            self.end_headers()
            self.wfile.write(resposta['corpo'])

        def log_message(self, *_args):
            pass

    servidor = HTTPServer(('127.0.0.1', 0), Tratador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    resposta['url'] = f'http://127.0.0.1:{servidor.server_port}'
    yield resposta
    servidor.shutdown()
    servidor.server_close()


def test_api_envia_token_e_le_a_resposta(servidor_http):
    servidor_http['status'], servidor_http['corpo'] = 201, b'{"ok": true}'
    api = C.Api(servidor_http['url'], 'segredo', 2)
    assert api.enviar('/api/login', {'nome': 'Ana'}) == (201, {'ok': True})
    caminho, token, corpo = servidor_http['recebido']
    assert (caminho, token, corpo['nome']) == ('/api/login', 'segredo', 'Ana')
    enviado_em = datetime.strptime(corpo['enviado_em'], C.FORMATO_DATA)
    assert abs((datetime.now() - enviado_em).total_seconds()) < 5  # relógio desta máquina no envio


def test_api_sem_token_nao_manda_o_cabecalho(servidor_http):
    C.Api(servidor_http['url'], '', 2).enviar('/api/login', {})
    assert servidor_http['recebido'][1] is None


@pytest.mark.parametrize('corpo, esperado', [
    (b'{"erro": "recusado"}', {'erro': 'recusado'}),
    (b'<html>nao e json</html>', {}),
])
def test_api_devolve_recusa_do_servidor(servidor_http, corpo, esperado):
    servidor_http['status'], servidor_http['corpo'] = 400, corpo
    assert C.Api(servidor_http['url'], '', 2).enviar('/api/login', {}) == (400, esperado)


def test_api_erro_interno_do_servidor_vira_erro_de_rede(servidor_http):
    servidor_http['status'] = 500
    with pytest.raises(C.ErroRede):
        C.Api(servidor_http['url'], '', 2).enviar('/api/login', {})


@pytest.mark.parametrize('codificacao', ['utf-8', 'utf-8-sig', 'cp1252'])
def test_config_salva_pelo_bloco_de_notas_em_qualquer_codificacao(codificacao):
    # O Bloco de Notas salva em UTF-8, "UTF-8 com BOM" ou ANSI, dependendo da versão e da escolha.
    with open(C.ARQ_CONFIG, 'w', encoding=codificacao) as f:
        f.write('[maquina]\nid = BIB-MÁQUINA-01\n')
    cfg = C.carregar_config()
    assert cfg['maquina'] == 'BIB-MÁQUINA-01'
    assert cfg['problemas'] == []


@pytest.mark.parametrize('conteudo', [
    'url = http://10.0.0.5:5000\n',                          # sem [servidor]
    '[servidor]\nesta linha nao tem sinal de igual\n',
])
def test_config_ilegivel_nao_impede_o_cliente_de_abrir(conteudo):
    with open(C.ARQ_CONFIG, 'w', encoding='utf-8') as f:
        f.write(conteudo)
    cfg = C.carregar_config()
    assert cfg['url'].startswith('http://')
    assert cfg['problemas']
    with open(C.ARQ_LOG, encoding='utf-8') as f:
        assert 'config.ini' in f.read()


def test_config_com_chave_ou_secao_repetida_usa_a_ultima():
    with open(C.ARQ_CONFIG, 'w', encoding='utf-8') as f:
        f.write('[servidor]\nurl = http://a:5000\nurl = http://b:5000\n[servidor]\ntoken = t\n')
    cfg = C.carregar_config()
    assert (cfg['url'], cfg['token'], cfg['problemas']) == ('http://b:5000', 't', [])


@pytest.mark.parametrize('valor', ['cinco', '0', '-3'])
def test_timeout_invalido_usa_o_padrao(valor):
    with open(C.ARQ_CONFIG, 'w', encoding='utf-8') as f:
        f.write(f'[servidor]\ntimeout = {valor}\n')
    cfg = C.carregar_config()
    assert cfg['timeout'] == 5
    assert any('timeout' in p for p in cfg['problemas'])


@pytest.fixture
def pasta_sem_gravacao(tmp_path):
    """Um arquivo no lugar da pasta: qualquer gravação 'dentro' dele falha, como sem permissão."""
    caminho = tmp_path / 'sem_permissao'
    caminho.write_text('')
    return str(caminho)


def test_pasta_de_dados_usa_a_do_programa_quando_da_para_gravar(tmp_path):
    reserva = tmp_path / 'reserva'
    assert C.pasta_de_dados(str(tmp_path), str(reserva)) == str(tmp_path)
    assert not list(tmp_path.glob('.teste_gravacao_*'))
    assert not reserva.exists()


def test_pasta_de_dados_usa_a_reserva_quando_nao_da_para_gravar(tmp_path, pasta_sem_gravacao):
    reserva = str(tmp_path / 'AppData' / 'ControleDeUso')
    assert C.pasta_de_dados(pasta_sem_gravacao, reserva) == reserva
    C.usar_pasta_de_dados(reserva)
    C.Fila(ApiFalsa()).adicionar('/api/login', {'maquina': 'PC'})
    C.log('teste')
    assert sorted(p.name for p in (tmp_path / 'AppData' / 'ControleDeUso').iterdir()) == ['cliente.log', 'fila.json']


def test_pasta_de_dados_sem_nenhuma_gravavel_fica_com_a_do_programa(pasta_sem_gravacao):
    # O cliente abre mesmo assim: a fila fica na memória e o log é ignorado (testes abaixo).
    assert C.pasta_de_dados(pasta_sem_gravacao, pasta_sem_gravacao + '/reserva') == pasta_sem_gravacao


def test_fila_sem_poder_gravar_guarda_na_memoria_e_envia(monkeypatch, pasta_sem_gravacao):
    C.usar_pasta_de_dados(pasta_sem_gravacao)
    api = ApiFalsa(None, 201, 200)
    fila = fila_com(api, '/api/login', '/api/logout')
    assert fila.pendentes() == 2
    assert fila.enviar() == 2  # servidor fora do ar: continua tudo na memória
    assert fila.enviar() == 0
    assert api.enviados == ['/api/login', '/api/logout']


def test_fila_volta_para_o_arquivo_quando_a_gravacao_volta_a_funcionar(monkeypatch, tmp_path, pasta_sem_gravacao):
    arquivo_bom = C.ARQ_FILA
    monkeypatch.setattr(C, 'ARQ_FILA', pasta_sem_gravacao + '/fila.json')
    fila = fila_com(ApiFalsa(), '/api/login')
    monkeypatch.setattr(C, 'ARQ_FILA', arquivo_bom)  # ex.: liberaram espaço no disco
    fila.adicionar('/api/logout', {'maquina': 'PC'})
    assert [e['caminho'] for e in C.ler_json(arquivo_bom, [])] == ['/api/login', '/api/logout']
    assert fila.memoria is None


def test_falha_ao_gravar_o_log_nao_derruba_o_cliente(monkeypatch, pasta_sem_gravacao):
    monkeypatch.setattr(C, 'ARQ_LOG', pasta_sem_gravacao + '/cliente.log')
    C.log('nada acontece')


@pytest.mark.skipif(os.name != 'nt', reason='a trava usa um recurso do Windows')
def test_segunda_copia_do_cliente_e_detectada(monkeypatch):
    # Nome único: não colide com um cliente de verdade aberto nesta máquina.
    monkeypatch.setattr(C, 'NOME_TRAVA_INSTANCIA', f'Local\\TesteControleDeUso{os.getpid()}')
    assert C.ja_esta_aberto() is False  # primeira cópia cria a trava
    primeira = C._TRAVA_INSTANCIA
    assert C.ja_esta_aberto() is True   # a segunda encontra a trava já criada
    import ctypes
    for handle in (primeira, C._TRAVA_INSTANCIA):
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
