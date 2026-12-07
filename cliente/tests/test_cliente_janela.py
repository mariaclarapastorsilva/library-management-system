"""Fluxos da janela do cliente (login, saída, bloqueio, manutenção) com servidor falso.

Usa uma janela Tk de verdade, mas escondida: os métodos que a mostrariam, a poriam
em tela cheia ou roubariam o foco são trocados por versões que não fazem nada.
"""
import json
import os
import runpy
import threading
import tkinter as tk
from types import SimpleNamespace

import pytest

import cliente as C


class Servidor:
    """Recebe tudo com `status`; status None simula o servidor fora do ar."""

    def __init__(self):
        self.status = 201
        self.recebidos = []

    def enviar(self, caminho, dados):
        if self.status is None:
            raise C.ErroRede('fora do ar')
        self.recebidos.append((caminho, dados))
        return self.status, {'erro': 'Prontuário inválido'} if self.status >= 400 else {}

    def caminhos(self):
        return [caminho for caminho, _ in self.recebidos]


class ThreadImediata:
    """Roda o envio da fila na hora, para o teste não depender de tempo."""

    def __init__(self, target, daemon=None):
        self.target = target

    def start(self):
        self.target()

    def is_alive(self):
        return False


class Dialogos:
    """Substitui as caixas de diálogo: anota o que seria mostrado e dá respostas prontas."""

    def __init__(self, monkeypatch):
        self.mostrados = []
        self.resposta_sim_nao = True
        self.senha = None
        for tipo in ('showwarning', 'showerror', 'showinfo'):
            monkeypatch.setattr(C.messagebox, tipo, self._anotar(tipo))
        monkeypatch.setattr(C.messagebox, 'askyesno', lambda *a, **k: self.resposta_sim_nao)
        monkeypatch.setattr(C.simpledialog, 'askstring', lambda *a, **k: self.senha)

    def _anotar(self, tipo):
        return lambda _titulo, mensagem, **_k: self.mostrados.append((tipo, mensagem))


@pytest.fixture(autouse=True)
def arquivos_temporarios(tmp_path, monkeypatch):
    for nome, arquivo in [('ARQ_FILA', 'fila.json'), ('ARQ_SESSAO', 'sessao.json'), ('ARQ_LOG', 'cliente.log')]:
        monkeypatch.setattr(C, nome, str(tmp_path / arquivo))


@pytest.fixture
def servidor(monkeypatch):
    s = Servidor()
    monkeypatch.setattr(C, 'Api', lambda *_a: s)
    monkeypatch.setattr(C, 'threading', SimpleNamespace(Thread=ThreadImediata, Lock=threading.Lock))
    return s


@pytest.fixture
def dialogos(monkeypatch):
    return Dialogos(monkeypatch)


@pytest.fixture
def raiz():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip('Tk indisponível neste ambiente')
    r.withdraw()
    for metodo in ('deiconify', 'iconify', 'lift', 'focus_force'):
        setattr(r, metodo, lambda *_a, **_k: None)
    r.atributos = {}
    r.attributes = lambda nome, valor=None: r.atributos.__setitem__(nome, valor)
    r.fechada = False
    destruir = r.destroy
    r.destroy = lambda: setattr(r, 'fechada', True)
    yield r
    destruir()


@pytest.fixture
def abrir(raiz, servidor, dialogos):
    def _abrir(**config):
        return C.Cliente(raiz, {'url': '', 'token': '', 'timeout': 1, 'maquina': 'PC-01', 'bloqueio': False,
                                'senha_manutencao': '', 'aviso': '', **config})
    return _abrir


def textos(widget):
    for filho in widget.winfo_children():
        try:
            yield filho.cget('text')
        except tk.TclError:
            pass
        yield from textos(filho)


def preencher(cliente, nome='Ana', curso='Informática', prontuario='jc123'):
    for campo, valor in [('nome', nome), ('curso', curso), ('prontuario', prontuario)]:
        cliente.campos[campo].insert(0, valor)


def entrar(cliente, **campos):
    preencher(cliente, **campos)
    cliente.entrar()


def sessao_salva():
    return C.ler_json(C.ARQ_SESSAO, None)


def fila_salva():
    return [e['caminho'] for e in C.ler_json(C.ARQ_FILA, [])]


# --- login ---

def test_login_com_servidor_no_ar(abrir, servidor, raiz):
    cliente = abrir()
    entrar(cliente, nome='  Ana  ')
    caminho, dados = servidor.recebidos[-1]
    assert caminho == '/api/login'
    assert (dados['nome'], dados['prontuario'], dados['maquina']) == ('Ana', 'JC123', 'PC-01')
    assert sessao_salva()['prontuario'] == 'JC123'
    assert 'Ana (JC123)' in textos(raiz)
    assert fila_salva() == []


def test_login_funciona_mesmo_sem_poder_gravar_no_disco(abrir, servidor, raiz, tmp_path, monkeypatch):
    # Ex.: disco cheio. Com bloqueio, um erro aqui deixaria o aluno preso na tela de login.
    sem_gravacao = tmp_path / 'arquivo_no_lugar_da_pasta'
    sem_gravacao.write_text('')
    C.usar_pasta_de_dados(str(sem_gravacao))
    servidor.status = None
    cliente = abrir(bloqueio=True)
    entrar(cliente)
    assert cliente.sessao is not None
    assert 'Ana (JC123)' in textos(raiz)
    servidor.status = 201
    cliente.sinal_de_vida()
    assert servidor.caminhos() == ['/api/login']


def test_login_exige_todos_os_campos(abrir, servidor, dialogos):
    cliente = abrir()
    entrar(cliente, curso='')
    assert dialogos.mostrados == [('showwarning', 'Preencha nome, curso e prontuário.')]
    assert servidor.recebidos == []
    assert cliente.sessao is None and sessao_salva() is None


def test_login_com_servidor_fora_do_ar_vai_para_a_fila(abrir, servidor, raiz):
    servidor.status = None
    cliente = abrir()
    entrar(cliente)
    assert fila_salva() == ['/api/login']
    assert cliente.sessao is not None  # o aluno usa a máquina mesmo assim
    assert '1 registro(s) aguardando o servidor' in textos(raiz)


def test_login_espera_eventos_antigos_da_fila(abrir, servidor):
    servidor.status = None
    C.Fila(servidor).adicionar('/api/logout', {'maquina': 'PC-01', 'horario': '2026-03-01 10:00:00'})
    cliente = abrir()
    entrar(cliente)
    assert fila_salva() == ['/api/logout', '/api/login']

    servidor.status = 201
    cliente.sinal_de_vida()
    assert servidor.caminhos() == ['/api/logout', '/api/login']
    assert fila_salva() == []


@pytest.mark.parametrize('status, mensagem', [
    (400, 'Prontuário inválido'),
    (401, 'Avise a equipe da CTI'),
])
def test_login_recusado_mostra_erro_e_nao_abre_sessao(abrir, servidor, dialogos, status, mensagem):
    cliente = abrir()
    servidor.status = status
    entrar(cliente)
    tipo, texto = dialogos.mostrados[-1]
    assert tipo == 'showerror' and mensagem in texto
    assert cliente.sessao is None and sessao_salva() is None


def test_aviso_de_privacidade_na_tela_de_login(abrir, raiz):
    abrir(aviso='Seus dados ficam guardados por 12 meses.')
    assert 'Seus dados ficam guardados por 12 meses.' in textos(raiz)


# --- saída ---

def test_sair_sem_bloqueio_registra_logout_e_fecha(abrir, servidor, raiz):
    cliente = abrir()
    entrar(cliente)
    cliente.sair()
    assert servidor.caminhos()[-1] == '/api/logout'
    assert sessao_salva() is None
    assert raiz.fechada


def test_sair_com_bloqueio_volta_para_a_tela_de_login(abrir, servidor, raiz):
    cliente = abrir(bloqueio=True)
    entrar(cliente)
    assert raiz.atributos['-fullscreen'] is False
    cliente.sair()
    assert servidor.caminhos()[-1] == '/api/logout'
    assert not raiz.fechada
    assert raiz.atributos['-fullscreen'] is True
    assert 'Identifique-se para usar este computador' in textos(raiz)


def test_logout_fica_na_fila_se_o_servidor_cair(abrir, servidor, raiz):
    cliente = abrir()
    entrar(cliente)
    servidor.status = None
    cliente.sair()
    assert fila_salva() == ['/api/logout']
    assert raiz.fechada


def test_sessao_sem_logout_e_encerrada_no_ultimo_sinal(abrir, servidor):
    C.gravar_json(C.ARQ_SESSAO, {'nome': 'Ana', 'prontuario': 'JC123', 'curso': 'Info',
                                 'entrada': '2026-03-01 08:00:00', 'ultimo_sinal': '2026-03-01 10:30:00'})
    abrir()
    assert servidor.recebidos == [('/api/logout', {'maquina': 'PC-01', 'horario': '2026-03-01 10:30:00'})]
    assert not os.path.exists(C.ARQ_SESSAO)


@pytest.mark.parametrize('conteudo', [[], 'texto', {'nome': 'Ana'}, {'ultimo_sinal': 123}])
def test_sessao_salva_estranha_nao_impede_o_cliente_de_abrir(abrir, servidor, raiz, conteudo):
    C.gravar_json(C.ARQ_SESSAO, conteudo)
    abrir()
    assert servidor.recebidos == []
    assert not os.path.exists(C.ARQ_SESSAO)
    assert 'Identifique-se para usar este computador' in textos(raiz)
    if os.path.exists(C.ARQ_LOG):
        with open(C.ARQ_LOG, encoding='utf-8') as f:
            assert 'Ana' not in f.read()  # o log não guarda dados pessoais


def test_sessao_ilegivel_nao_impede_o_cliente_de_abrir(abrir, servidor, raiz):
    os.mkdir(C.ARQ_SESSAO)  # uma pasta com o nome do arquivo: ler e apagar falham
    cliente = abrir()
    entrar(cliente)
    cliente.sair()
    assert servidor.caminhos() == ['/api/login', '/api/logout']
    with open(C.ARQ_LOG, encoding='utf-8') as f:
        assert 'sessao.json' in f.read()


def test_sair_com_a_sessao_salva_ja_apagada(abrir, servidor, raiz):
    # Alguém (ou uma limpeza da máquina) apagou o sessao.json durante o uso.
    cliente = abrir()
    entrar(cliente)
    os.remove(C.ARQ_SESSAO)
    cliente.sair()
    assert servidor.caminhos() == ['/api/login', '/api/logout']
    assert raiz.fechada
    assert not os.path.exists(C.ARQ_LOG)  # arquivo já apagado não é problema para anotar


def test_sinal_de_vida_atualiza_a_sessao_salva(abrir, monkeypatch):
    cliente = abrir()
    entrar(cliente)
    monkeypatch.setattr(C, 'agora', lambda: '2099-01-01 12:00:00')
    cliente.sinal_de_vida()
    assert sessao_salva()['ultimo_sinal'] == '2099-01-01 12:00:00'


# --- fechar a janela e desligar ---

def test_fechar_sem_sessao(abrir, raiz):
    abrir().ao_fechar()
    assert raiz.fechada


def test_fechar_sem_sessao_com_bloqueio_nao_fecha(abrir, raiz):
    abrir(bloqueio=True).ao_fechar()
    assert not raiz.fechada


@pytest.mark.parametrize('confirma', [False, True])
def test_fechar_com_sessao_pergunta_antes(abrir, servidor, dialogos, raiz, confirma):
    cliente = abrir()
    entrar(cliente)
    dialogos.resposta_sim_nao = confirma
    cliente.ao_fechar()
    assert raiz.fechada is confirma
    assert (servidor.caminhos()[-1] == '/api/logout') is confirma


def test_desligar_o_computador_registra_logout(abrir, servidor, raiz):
    cliente = abrir(bloqueio=True)
    entrar(cliente)
    cliente.ao_desligar()
    assert servidor.caminhos()[-1] == '/api/logout'
    assert raiz.fechada


def test_desligar_sem_sessao_nao_registra_nada(abrir, servidor, raiz):
    abrir(bloqueio=True).ao_desligar()
    assert servidor.recebidos == [] and fila_salva() == []
    assert raiz.fechada


# --- saída de manutenção ---

@pytest.fixture
def com_senha(abrir):
    return lambda: abrir(bloqueio=True, senha_manutencao=C.gerar_hash_senha('senha-da-cti'))


def test_manutencao_com_senha_certa_fecha(com_senha, dialogos, servidor, raiz):
    cliente = com_senha()
    entrar(cliente)
    dialogos.senha = 'senha-da-cti'
    cliente.sair_manutencao()
    assert raiz.fechada
    assert servidor.caminhos()[-1] == '/api/logout'


def test_manutencao_com_senha_errada_nao_fecha(com_senha, dialogos, raiz):
    cliente = com_senha()
    dialogos.senha = 'chute'
    cliente.sair_manutencao()
    assert not raiz.fechada
    assert dialogos.mostrados == [('showerror', 'Senha incorreta.')]
    assert not cliente.em_manutencao  # a tela de bloqueio volta a funcionar
    with open(C.ARQ_LOG, encoding='utf-8') as f:
        assert 'senha errada' in f.read()


def test_manutencao_cancelada_nao_faz_nada(com_senha, dialogos, raiz):
    cliente = com_senha()
    dialogos.senha = None
    cliente.sair_manutencao()
    assert not raiz.fechada and dialogos.mostrados == []
    assert not cliente.em_manutencao


def test_atalho_de_manutencao_repetido_nao_abre_outra_caixa(com_senha, monkeypatch):
    cliente = com_senha()
    cliente.em_manutencao = True  # a caixa de senha já está aberta
    monkeypatch.setattr(C.simpledialog, 'askstring', lambda *a, **k: pytest.fail('abriu outra caixa'))
    cliente.sair_manutencao()


def test_tela_de_bloqueio_espera_a_manutencao_terminar(com_senha, raiz, monkeypatch):
    cliente = com_senha()
    agendados = []
    monkeypatch.setattr(raiz, 'after', lambda ms, funcao: agendados.append((ms, funcao)))
    cliente.em_manutencao = True
    cliente.manter_em_primeiro_plano()
    assert agendados == [(1000, cliente.manter_em_primeiro_plano)]  # não rouba o foco da caixa de senha


# --- abrir o programa ---

class RaizFalsa:
    def __init__(self):
        self.escondida = self.fechada = False

    def withdraw(self):
        self.escondida = True

    def destroy(self):
        self.fechada = True


@pytest.mark.skipif(os.name != 'nt', reason='a trava usa um recurso do Windows')
def test_segunda_copia_avisa_e_fecha_sem_abrir_a_janela(monkeypatch, dialogos):
    import ctypes
    kernel32 = SimpleNamespace(CreateMutexW=lambda *_a: 1)
    monkeypatch.setattr(ctypes, 'WinDLL', lambda *_a, **_k: kernel32)
    monkeypatch.setattr(ctypes, 'get_last_error', lambda: 183)  # a trava já existe
    raizes = []
    monkeypatch.setattr(tk, 'Tk', lambda: raizes.append(RaizFalsa()) or raizes[-1])
    monkeypatch.setattr('sys.argv', ['cliente.py'])

    runpy.run_path(os.path.join(C.PASTA, 'cliente.py'), run_name='__main__')

    [raiz] = raizes
    assert raiz.escondida and raiz.fechada
    [(tipo, mensagem)] = dialogos.mostrados
    assert tipo == 'showinfo' and 'já está aberto' in mensagem


# --- python cliente.py --gerar-senha ---

def rodar_gerar_senha(monkeypatch, *senhas):
    respostas = iter(senhas)
    monkeypatch.setattr('getpass.getpass', lambda _prompt='': next(respostas))
    monkeypatch.setattr('sys.argv', ['cliente.py', '--gerar-senha'])
    with pytest.raises(SystemExit) as saida:
        runpy.run_path(os.path.join(C.PASTA, 'cliente.py'), run_name='__main__')
    return saida.value.code


def test_gerar_senha_de_manutencao(monkeypatch, capsys):
    assert rodar_gerar_senha(monkeypatch, 'senha-da-cti', 'senha-da-cti') is None
    linha = capsys.readouterr().out.strip().splitlines()[-1]
    assert linha.startswith('senha_manutencao = pbkdf2$')
    assert C.conferir_senha('senha-da-cti', linha.split(' = ', 1)[1])


@pytest.mark.parametrize('senhas, mensagem', [
    (('curta', 'curta'), 'pelo menos 8'),
    (('senha-da-cti', 'outra-senha'), 'não conferem'),
])
def test_gerar_senha_recusa_senha_invalida(monkeypatch, senhas, mensagem):
    assert mensagem in rodar_gerar_senha(monkeypatch, *senhas)


def test_problema_na_configuracao_aparece_na_tela_de_login(abrir, raiz):
    abrir(problemas=['config.ini: arquivo sem seções'])
    assert any('Avise a CTI' in t for t in textos(raiz))


def test_sem_problemas_nao_mostra_aviso_de_configuracao(abrir, raiz):
    abrir(problemas=[])
    assert not any('Avise a CTI' in t for t in textos(raiz))
