"""Cliente das máquinas: identifica quem está usando e avisa o gerenciador.

Todo evento (login/logout) é gravado primeiro na fila local (fila.json) e só sai
dela quando o servidor responde. Assim nada se perde se a rede ou o servidor
caírem. Enquanto há sessão aberta, sessao.json guarda o último "sinal de vida";
se a máquina for desligada sem logout, a saída é registrada com esse horário
na próxima vez que o cliente abrir.
"""
import configparser
import getpass
import hashlib
import hmac
import json
import os
import secrets
import socket
import sys
import threading
import tkinter as tk
import urllib.error
import urllib.request
from datetime import datetime
from tkinter import messagebox, simpledialog

PASTA = os.path.dirname(os.path.abspath(__file__))
ARQ_CONFIG = os.path.join(PASTA, 'config.ini')
ARQ_CONFIG_EXEMPLO = os.path.join(PASTA, 'config.example.ini')
ARQ_FILA = os.path.join(PASTA, 'fila.json')
ARQ_SESSAO = os.path.join(PASTA, 'sessao.json')
ARQ_LOG = os.path.join(PASTA, 'cliente.log')
FORMATO_DATA = '%Y-%m-%d %H:%M:%S'
INTERVALO_SINAL_MS = 60_000
# Trava do Windows que impede duas cópias do cliente na mesma máquina.
NOME_TRAVA_INSTANCIA = 'Global\\ControleDeUsoBiblioteca'


def agora():
    return datetime.now().strftime(FORMATO_DATA)


TAMANHO_MAXIMO_LOG = 256 * 1024


def log(mensagem):
    """Anota no cliente.log. Nunca passe nome, curso ou prontuário: o log fica na máquina
    dos alunos e não entra na limpeza de registros antigos."""
    try:
        if os.path.getsize(ARQ_LOG) > TAMANHO_MAXIMO_LOG:
            # Guarda só o log anterior, para o arquivo não crescer para sempre.
            os.replace(ARQ_LOG, ARQ_LOG + '.1')
    except OSError:
        pass
    try:
        with open(ARQ_LOG, 'a', encoding='utf-8') as f:
            f.write(f'{agora()} {mensagem}\n')
    except OSError:
        pass  # sem log, mas o cliente continua funcionando


def pasta_de_dados(*candidatas):
    """Primeira pasta em que dá para gravar a fila, a sessão e o log.

    A pasta do programa pode não aceitar gravação pela conta dos alunos (ex.: instalado
    para todas as contas); nesse caso os dados vão para uma pasta do próprio usuário.
    """
    for pasta in candidatas:
        teste = os.path.join(pasta, f'.teste_gravacao_{os.getpid()}')
        try:
            os.makedirs(pasta, exist_ok=True)
            with open(teste, 'w'):
                pass
            os.remove(teste)
            return pasta
        except OSError:
            continue
    return candidatas[0]


def usar_pasta_de_dados(pasta):
    global ARQ_FILA, ARQ_SESSAO, ARQ_LOG
    ARQ_FILA = os.path.join(pasta, 'fila.json')
    ARQ_SESSAO = os.path.join(pasta, 'sessao.json')
    ARQ_LOG = os.path.join(pasta, 'cliente.log')


def ler_json(caminho, padrao):
    try:
        with open(caminho, encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return padrao
    except OSError as e:  # ex.: sem permissão de leitura
        log(f'não foi possível ler {caminho}: {e}')
        return padrao


def gravar_json(caminho, dados):
    # Grava em arquivo temporário e troca, para não corromper se a energia cair no meio.
    temporario = caminho + '.tmp'
    with open(temporario, 'w', encoding='utf-8') as f:
        json.dump(dados, f, ensure_ascii=False)
    os.replace(temporario, caminho)


ITERACOES_SENHA = 200_000


def gerar_hash_senha(senha):
    """Formato 'pbkdf2$iteracoes$sal$hash', para guardar no config.ini sem a senha em texto."""
    sal = secrets.token_hex(16)
    resumo = hashlib.pbkdf2_hmac('sha256', senha.encode(), bytes.fromhex(sal), ITERACOES_SENHA)
    return f'pbkdf2${ITERACOES_SENHA}${sal}${resumo.hex()}'


def conferir_senha(senha, guardado):
    try:
        _, iteracoes, sal, esperado = guardado.split('$')
        resumo = hashlib.pbkdf2_hmac('sha256', senha.encode(), bytes.fromhex(sal), int(iteracoes))
    except ValueError:
        return False
    return hmac.compare_digest(resumo.hex(), esperado)


def _ler_ini(cfg, caminho, problemas):
    """Lê um .ini sem nunca impedir o cliente de abrir: o que der errado vai para `problemas`."""
    if not os.path.exists(caminho):
        return
    # O Bloco de Notas salva em UTF-8, "UTF-8 com BOM" ou ANSI (cp1252), conforme a versão.
    for codificacao in ('utf-8-sig', 'cp1252'):
        try:
            with open(caminho, encoding=codificacao) as f:
                cfg.read_file(f)
            return
        except UnicodeDecodeError:
            continue
        except configparser.Error as e:
            # As linhas válidas anteriores ao erro continuam valendo.
            problemas.append(f'{os.path.basename(caminho)}: {e.message.splitlines()[0]}')
            return


def carregar_config():
    # strict=False: chave ou seção repetida vale a última, em vez de ser um erro.
    cfg = configparser.ConfigParser(strict=False)
    problemas = []
    # O exemplo (versionado) dá os padrões; o config.ini da máquina (fora do git) sobrescreve.
    for caminho in (ARQ_CONFIG_EXEMPLO, ARQ_CONFIG):
        _ler_ini(cfg, caminho, problemas)
    try:
        timeout = cfg.getfloat('servidor', 'timeout', fallback=5)
        if timeout <= 0:
            raise ValueError
    except ValueError:
        problemas.append(f'timeout inválido ({cfg.get("servidor", "timeout")!r}); usando 5 segundos')
        timeout = 5
    for problema in problemas:
        log(f'problema na configuração: {problema}')
    return {
        'problemas': problemas,
        'url': cfg.get('servidor', 'url', fallback='http://127.0.0.1:5000').rstrip('/'),
        'token': cfg.get('servidor', 'token', fallback='').strip(),
        'timeout': timeout,
        'maquina': cfg.get('maquina', 'id', fallback='').strip() or socket.gethostname(),
        'bloqueio': cfg.get('cliente', 'bloqueio', fallback='nao').strip().lower()
                    in ('sim', 's', 'yes', 'true', '1'),
        'senha_manutencao': cfg.get('cliente', 'senha_manutencao', fallback='').strip(),
        # Aviso de privacidade (LGPD) mostrado na tela de login; vazio = não mostra nada.
        'aviso': cfg.get('cliente', 'aviso', raw=True, fallback='').strip(),
    }


class ErroRede(Exception):
    """Servidor inalcançável ou com erro interno: o evento deve ficar na fila."""


class Api:
    def __init__(self, url, token, timeout):
        self.url, self.token, self.timeout = url, token, timeout

    def enviar(self, caminho, dados):
        """Retorna (status, corpo) para respostas 2xx/4xx; levanta ErroRede no resto."""
        cabecalhos = {'Content-Type': 'application/json'}
        if self.token:
            cabecalhos['X-Token'] = self.token
        # enviado_em deixa o servidor corrigir o horário se o relógio desta máquina estiver errado.
        corpo = {**dados, 'enviado_em': agora()}
        req = urllib.request.Request(self.url + caminho, data=json.dumps(corpo).encode(),
                                     headers=cabecalhos, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, json.loads(resp.read() or b'{}')
        except urllib.error.HTTPError as e:
            with e:  # fecha a resposta de erro, que também é uma conexão aberta
                if e.code >= 500:
                    raise ErroRede(f'servidor respondeu {e.code}') from e
                try:
                    corpo = json.loads(e.read() or b'{}')
                except ValueError:
                    corpo = {}
                return e.code, corpo
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ErroRede(str(e)) from e


class Fila:
    def __init__(self, api):
        self.api = api
        self.trava = threading.Lock()
        # Cópia em memória enquanto o arquivo não puder ser gravado (ex.: disco cheio):
        # o aluno continua entrando e saindo, e os eventos ainda podem ser enviados.
        self.memoria = None

    def _ler(self):
        return list(self.memoria) if self.memoria is not None else ler_json(ARQ_FILA, [])

    def _gravar(self, eventos):
        try:
            gravar_json(ARQ_FILA, eventos)
            self.memoria = None
        except OSError as e:
            if self.memoria is None:
                log(f'não foi possível gravar a fila ({e}); eventos ficam na memória por enquanto')
            self.memoria = list(eventos)

    def adicionar(self, caminho, dados):
        with self.trava:
            eventos = self._ler()
            eventos.append({'caminho': caminho, 'dados': dados})
            self._gravar(eventos)

    def pendentes(self):
        return len(self._ler())

    def enviar(self):
        """Envia os eventos em ordem e para no primeiro erro de rede.

        Eventos recusados pelo servidor (4xx) são descartados e anotados no log,
        porque reenviar não mudaria a resposta. Retorna quantos ficaram na fila.
        """
        with self.trava:
            eventos = self._ler()
            while eventos:
                evento = eventos[0]
                try:
                    status, corpo = self.api.enviar(evento['caminho'], evento['dados'])
                except ErroRede:
                    break
                if status == 401:
                    # Token errado é problema de configuração, não do evento: mantém na fila
                    # para ser enviado quando o config.ini for corrigido.
                    log('servidor recusou o token; eventos mantidos na fila')
                    break
                if status >= 400:
                    dados = evento.get('dados', {})
                    log(f'evento descartado ({status} {corpo.get("erro", "")}): {evento.get("caminho")} '
                        f'máquina {dados.get("maquina")} horário {dados.get("horario")}')
                eventos.pop(0)
                self._gravar(eventos)
            return len(eventos)


class Cliente:
    def __init__(self, root, config):
        self.root = root
        self.config = config
        self.fila = Fila(Api(config['url'], config['token'], config['timeout']))
        self.sessao = None
        self.envio = None
        self.em_manutencao = False

        root.title('Controle de uso')
        root.protocol('WM_DELETE_WINDOW', self.ao_fechar)
        # O Tk no Windows dispara este protocolo quando o sistema vai desligar ou fazer logoff.
        root.protocol('WM_SAVE_YOURSELF', self.ao_desligar)
        if config['senha_manutencao']:
            root.bind_all('<Control-Shift-F12>', lambda _e: self.sair_manutencao())

        self.recuperar_sessao_perdida()
        self.tela_login()
        self.enviar_fila_em_segundo_plano()
        root.after(INTERVALO_SINAL_MS, self.sinal_de_vida)

    # ---- sessão e fila ----

    def recuperar_sessao_perdida(self):
        anterior = ler_json(ARQ_SESSAO, None)
        if anterior is None:
            return
        ultimo_sinal = anterior.get('ultimo_sinal') if isinstance(anterior, dict) else None
        if isinstance(ultimo_sinal, str):
            log(f'sessão sem logout encontrada; saída registrada em {ultimo_sinal}')
            self.fila.adicionar('/api/logout', {'maquina': self.config['maquina'], 'horario': ultimo_sinal})
        else:
            # O cliente abre no logon: um arquivo estranho aqui não pode impedi-lo de abrir.
            log(f'sessao.json com conteúdo inesperado ({type(anterior).__name__}), ignorado')
        self.apagar_sessao()

    def apagar_sessao(self):
        try:
            os.remove(ARQ_SESSAO)
        except FileNotFoundError:
            pass
        except OSError as e:
            log(f'não foi possível apagar a sessão: {e}')

    def enviar_fila_em_segundo_plano(self):
        # A thread só recebe a fila: nada do Tk pode ser usado fora da thread principal.
        if self.envio is None or not self.envio.is_alive():
            self.envio = threading.Thread(target=self.fila.enviar, daemon=True)
            self.envio.start()

    def salvar_sessao(self):
        # O arquivo só serve para registrar a saída se o computador desligar sem logout;
        # não conseguir gravá-lo não pode impedir o aluno de usar a máquina.
        try:
            gravar_json(ARQ_SESSAO, self.sessao)
        except OSError as e:
            log(f'não foi possível gravar a sessão: {e}')

    def sinal_de_vida(self):
        if self.sessao:
            self.sessao['ultimo_sinal'] = agora()
            self.salvar_sessao()
        self.enviar_fila_em_segundo_plano()
        self.atualizar_status()
        self.root.after(INTERVALO_SINAL_MS, self.sinal_de_vida)

    def registrar_logout(self):
        if not self.sessao:
            return
        self.fila.adicionar('/api/logout', {'maquina': self.config['maquina'], 'horario': agora()})
        self.sessao = None
        self.apagar_sessao()

    # ---- eventos da janela ----

    def entrar(self):
        nome = self.campos['nome'].get().strip()
        curso = self.campos['curso'].get().strip()
        prontuario = self.campos['prontuario'].get().strip().upper()
        if not (nome and curso and prontuario):
            messagebox.showwarning('Controle de uso', 'Preencha nome, curso e prontuário.', parent=self.root)
            return

        dados = {'prontuario': prontuario, 'nome': nome, 'curso': curso,
                 'maquina': self.config['maquina'], 'horario': agora()}
        self.root.config(cursor='watch')
        self.root.update_idletasks()
        try:
            # Eventos antigos precisam chegar antes deste, então só envia direto se a fila esvaziou.
            if self.fila.enviar() == 0:
                try:
                    status, corpo = self.fila.api.enviar('/api/login', dados)
                except ErroRede:
                    self.fila.adicionar('/api/login', dados)
                else:
                    if status >= 400:
                        if status == 401:
                            mensagem = ('Este computador está com a configuração incorreta '
                                        '(token do servidor). Avise a equipe da CTI.')
                        else:
                            mensagem = corpo.get('erro', f'Erro {status}')
                        messagebox.showerror('Controle de uso', mensagem, parent=self.root)
                        return
            else:
                self.fila.adicionar('/api/login', dados)
        finally:
            self.root.config(cursor='')

        self.sessao = {'nome': nome, 'prontuario': prontuario, 'curso': curso,
                       'entrada': dados['horario'], 'ultimo_sinal': dados['horario']}
        self.salvar_sessao()
        self.tela_sessao()

    def sair(self):
        self.registrar_logout()
        if self.config['bloqueio']:
            self.enviar_fila_em_segundo_plano()
            self.tela_login()
        else:
            self.fila.enviar()  # se falhar, o logout fica na fila para a próxima abertura
            self.root.destroy()

    def ao_fechar(self):
        if self.sessao:
            if messagebox.askyesno('Controle de uso', 'Encerrar sua sessão?', parent=self.root):
                self.sair()
        elif not self.config['bloqueio']:
            self.root.destroy()
        # Com bloqueio ativo, a tela de login não fecha.

    def ao_desligar(self):
        self.registrar_logout()
        self.fila.enviar()  # tentativa rápida; se falhar, o evento já está salvo na fila
        self.root.destroy()

    def sair_manutencao(self):
        """Ctrl+Shift+F12: a equipe da CTI fecha o cliente (mesmo com bloqueio) usando a senha."""
        if self.em_manutencao:
            return
        self.em_manutencao = True  # pausa a tela de bloqueio, que roubaria o foco da caixa de senha
        try:
            senha = simpledialog.askstring('Manutenção', 'Senha de manutenção:', show='*', parent=self.root)
            if senha is None:
                return
            if not conferir_senha(senha, self.config['senha_manutencao']):
                log('tentativa de saída de manutenção com senha errada')
                messagebox.showerror('Manutenção', 'Senha incorreta.', parent=self.root)
                return
            log('cliente encerrado pela saída de manutenção')
            self.ao_desligar()
        finally:
            self.em_manutencao = False

    # ---- telas ----

    def limpar(self):
        for widget in self.root.winfo_children():
            widget.destroy()

    def atualizar_status(self):
        if getattr(self, 'status', None) and self.status.winfo_exists():
            n = self.fila.pendentes()
            self.status.config(text=f'{n} registro(s) aguardando o servidor' if n else '')

    def tela_login(self):
        self.limpar()
        self.root.deiconify()
        bloqueio = self.config['bloqueio']
        self.root.attributes('-fullscreen', bloqueio)
        self.root.attributes('-topmost', bloqueio)
        if not bloqueio:
            self.root.geometry('')
            self.root.resizable(False, False)

        quadro = tk.Frame(self.root, padx=30, pady=30)
        if bloqueio:
            quadro.place(relx=0.5, rely=0.5, anchor='center')
        else:
            quadro.pack()

        tk.Label(quadro, text='Identifique-se para usar este computador',
                 font=('Segoe UI', 14, 'bold')).grid(row=0, column=0, columnspan=2, pady=(0, 15))
        self.campos = {}
        for linha, (chave, rotulo) in enumerate([('nome', 'Nome'), ('curso', 'Curso'),
                                                 ('prontuario', 'Prontuário')], start=1):
            tk.Label(quadro, text=rotulo, font=('Segoe UI', 11)).grid(row=linha, column=0, sticky='e', pady=4)
            entrada = tk.Entry(quadro, width=32, font=('Segoe UI', 11))
            entrada.grid(row=linha, column=1, pady=4, padx=(8, 0))
            self.campos[chave] = entrada
        tk.Button(quadro, text='Entrar', width=14, font=('Segoe UI', 11),
                  command=self.entrar).grid(row=4, column=0, columnspan=2, pady=(15, 5))
        tk.Label(quadro, text=f'Máquina: {self.config["maquina"]}', fg='gray').grid(row=5, column=0, columnspan=2)
        self.status = tk.Label(quadro, fg='#b26b00')
        self.status.grid(row=6, column=0, columnspan=2)
        self.atualizar_status()
        if self.config['aviso']:
            tk.Label(quadro, text=self.config['aviso'], wraplength=440, justify='center',
                     fg='#555', font=('Segoe UI', 9)).grid(row=7, column=0, columnspan=2, pady=(15, 0))
        if self.config.get('problemas'):
            tk.Label(quadro, text='Configuração deste computador com problema (ver cliente.log). Avise a CTI.',
                     fg='#b00020', font=('Segoe UI', 9)).grid(row=8, column=0, columnspan=2, pady=(10, 0))

        self.root.bind('<Return>', lambda _e: self.entrar())
        self.campos['nome'].focus_set()
        if bloqueio:
            self.manter_em_primeiro_plano()

    def manter_em_primeiro_plano(self):
        if self.em_manutencao:
            self.root.after(1000, self.manter_em_primeiro_plano)
        elif self.sessao is None and self.root.winfo_exists():
            # Desfaz minimização (ex.: Windows+D) e devolve a tela cheia e o foco.
            if self.root.state() != 'normal':
                self.root.deiconify()
                self.root.attributes('-fullscreen', True)
            self.root.lift()
            self.root.focus_force()
            self.root.after(1000, self.manter_em_primeiro_plano)

    def tela_sessao(self):
        self.limpar()
        self.root.unbind('<Return>')
        self.root.attributes('-fullscreen', False)
        self.root.attributes('-topmost', False)
        self.root.resizable(False, False)

        quadro = tk.Frame(self.root, padx=20, pady=15)
        quadro.pack()
        tk.Label(quadro, text=f'{self.sessao["nome"]} ({self.sessao["prontuario"]})',
                 font=('Segoe UI', 11, 'bold')).pack()
        tk.Label(quadro, text=f'Em uso desde {self.sessao["entrada"][11:16]}').pack()
        tk.Button(quadro, text='Sair (encerrar sessão)', command=self.sair).pack(pady=(10, 0))
        self.status = tk.Label(quadro, fg='#b26b00')
        self.status.pack()
        self.atualizar_status()
        self.root.geometry('')
        self.root.iconify()


def ja_esta_aberto():
    """Impede duas cópias do cliente na mesma máquina, que registrariam sessões duplicadas."""
    if os.name != 'nt':
        return False
    import ctypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    # O handle precisa continuar aberto enquanto o programa roda.
    global _TRAVA_INSTANCIA
    _TRAVA_INSTANCIA = kernel32.CreateMutexW(None, False, NOME_TRAVA_INSTANCIA)
    # 183 = já existe; 5 = existe, criado por outra conta do Windows.
    return ctypes.get_last_error() in (183, 5)


if __name__ == '__main__':
    if '--gerar-senha' in sys.argv:
        senha = getpass.getpass('Nova senha de manutenção: ')
        if len(senha) < 8:
            sys.exit('A senha precisa ter pelo menos 8 caracteres.')
        if senha != getpass.getpass('Repita a senha: '):
            sys.exit('As senhas não conferem.')
        print('\nCole esta linha na seção [cliente] do config.ini:\n')
        print(f'senha_manutencao = {gerar_hash_senha(senha)}')
        sys.exit()

    dados = pasta_de_dados(PASTA, os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'),
                                               'ControleDeUso'))
    usar_pasta_de_dados(dados)
    if dados != PASTA:
        log(f'{PASTA} não aceita gravação; fila, sessão e log ficam em {dados}')

    raiz = tk.Tk()
    if ja_esta_aberto():
        raiz.withdraw()
        messagebox.showinfo('Controle de uso', 'O controle de uso já está aberto neste computador.\n'
                            'Procure a janela "Controle de uso" na barra de tarefas.')
        raiz.destroy()
    else:
        Cliente(raiz, carregar_config())
        raiz.mainloop()
