"""Painel web do administrador."""
import hashlib
import hmac
import time
from functools import wraps

from flask import (Blueprint, current_app, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import agora, get_db

bp = Blueprint('painel', __name__, url_prefix='/painel')

# Contra quem tenta adivinhar a senha: depois de MAX_FALHAS_LOGIN erros seguidos, o
# computador (IP) fica sem poder tentar até o erro mais antigo ter BLOQUEIO_LOGIN_SEGUNDOS.
MAX_FALHAS_LOGIN = 5
BLOQUEIO_LOGIN_SEGUNDOS = 15 * 60
_relogio = time.monotonic

# Um login vale por um dia de trabalho, contado da entrada (a página de sessões ativas se
# recarrega sozinha, então contar só o tempo parado nunca derrubaria um painel esquecido aberto).
DURACAO_LOGIN_SEGUNDOS = 10 * 60 * 60
_relogio_de_parede = time.time  # o cookie sobrevive a reinícios do servidor; monotonic não

# A limpeza de registros antigos roda uma vez por mês (tarefa agendada, ver IMPLANTACAO.md).
# Passado este tempo sem rodar, a página da auditoria avisa.
DIAS_SEM_LIMPEZA = 40


def _falhas_recentes(ip):
    """Lista (alterável) dos horários das senhas erradas recentes deste IP."""
    falhas = current_app.extensions.setdefault('falhas_login', {})
    limite = _relogio() - BLOQUEIO_LOGIN_SEGUNDOS
    lista = falhas.setdefault(ip, [])
    lista[:] = [t for t in lista if t > limite]
    return lista


_hash_de_ninguem = None


def _senha_confere(admin, senha):
    """Confere a senha gastando o mesmo tempo quando o usuário não existe.

    Sem isso, a resposta mais rápida para um usuário inexistente revelaria quais existem.
    """
    global _hash_de_ninguem
    if admin is None:
        if _hash_de_ninguem is None:
            _hash_de_ninguem = generate_password_hash('ninguem')
        check_password_hash(_hash_de_ninguem, senha)
        return False
    return check_password_hash(admin['senha_hash'], senha)

CONSULTA_SESSOES = '''
    SELECT s.id, s.entrada, s.saida, u.prontuario, u.nome, u.curso,
           m.identificador AS maquina, m.descricao AS maquina_descricao,
           CASE WHEN s.saida IS NULL THEN NULL
                ELSE CAST(round((julianday(s.saida) - julianday(s.entrada)) * 1440) AS INTEGER)
           END AS minutos
    FROM sessoes s
    JOIN usuarios u ON u.id = s.usuario_id
    JOIN maquinas m ON m.id = s.maquina_id
'''


def consultar_historico(args, limite=None):
    """Sessões filtradas pelos parâmetros da URL (usado também pelos relatórios)."""
    where, params = [], []
    if args.get('inicio'):
        where.append('s.entrada >= ?')
        params.append(args['inicio'] + ' 00:00:00')
    if args.get('fim'):
        where.append('s.entrada <= ?')
        params.append(args['fim'] + ' 23:59:59')
    if args.get('busca'):
        where.append('(u.prontuario LIKE ? OR u.nome LIKE ?)')
        params += ['%' + args['busca'] + '%'] * 2
    if args.get('prontuario'):
        # Exato, ao contrário da busca: para entregar a um aluno só os dados dele (LGPD).
        where.append('u.prontuario = ?')
        params.append(args['prontuario'].strip().upper())
    if args.get('curso'):
        where.append('u.curso = ?')
        params.append(args['curso'])
    if args.get('maquina'):
        where.append('m.identificador = ?')
        params.append(args['maquina'])

    sql = CONSULTA_SESSOES
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    sql += ' ORDER BY s.entrada DESC'
    if limite:
        sql += f' LIMIT {int(limite)}'
    return get_db().execute(sql, params).fetchall()


def auditar(acao, detalhe='', administrador=None):
    """Anota na auditoria; quem chama faz o commit. Nunca passe nome nem prontuário de aluno."""
    get_db().execute('INSERT INTO auditoria (quando, administrador, acao, detalhe) VALUES (?, ?, ?, ?)',
                     (agora(), administrador or g.admin['usuario'], acao, detalhe))


def descrever_filtros(args):
    """Filtros usados, para a auditoria, sem o texto buscado (que seria nome ou prontuário de um aluno)."""
    partes = []
    if args.get('inicio') or args.get('fim'):
        partes.append(f'período {args.get("inicio") or "início"} a {args.get("fim") or "hoje"}')
    if args.get('curso'):
        partes.append(f'curso {args["curso"]}')
    if args.get('maquina'):
        partes.append(f'máquina {args["maquina"]}')
    if args.get('busca'):
        partes.append('com busca por nome/prontuário')
    if args.get('prontuario'):
        partes.append('só um aluno (prontuário exato)')
    return '; '.join(partes) or 'sem filtros (histórico inteiro)'


def login_obrigatorio(view):
    @wraps(view)
    def interna(*args, **kwargs):
        if g.admin is None:
            return redirect(url_for('painel.login', proximo=request.path))
        return view(*args, **kwargs)
    return interna


def _marca(senha_hash):
    """Vai no cookie da sessão: muda quando a senha muda, o que derruba os logins antigos.

    É um resumo do hash, para o cookie (que pode ser lido por quem o tem) não carregar
    nenhum pedaço do hash da senha.
    """
    return hashlib.sha256(senha_hash.encode()).hexdigest()[:32]


@bp.before_app_request
def carregar_admin():
    admin_id = session.get('admin_id')
    g.admin = None
    if admin_id is not None:
        admin = get_db().execute('SELECT id, usuario, senha_hash FROM administradores WHERE id = ?',
                                 (admin_id,)).fetchone()
        entrou_em = session.get('entrou_em')
        expirou = not isinstance(entrou_em, (int, float)) or \
            not -5 * 60 <= _relogio_de_parede() - entrou_em <= DURACAO_LOGIN_SEGUNDOS  # folga p/ ajuste do relógio
        if expirou:
            session.clear()
            flash('Sua sessão no painel expirou. Entre de novo.', 'erro')
        elif admin and hmac.compare_digest(session.get('marca', ''), _marca(admin['senha_hash'])):
            g.admin = admin
        else:
            session.clear()  # administrador removido ou senha trocada depois deste login


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        falhas = _falhas_recentes(request.remote_addr)
        if len(falhas) >= MAX_FALHAS_LOGIN:
            flash('Muitas tentativas com senha errada neste computador. '
                  f'Espere {BLOQUEIO_LOGIN_SEGUNDOS // 60} minutos e tente de novo.', 'erro')
            return render_template('login.html'), 429
        admin = get_db().execute('SELECT * FROM administradores WHERE usuario = ?',
                                 (request.form.get('usuario', '').strip(),)).fetchone()
        if _senha_confere(admin, request.form.get('senha', '')):
            falhas.clear()
            session.clear()
            session['admin_id'] = admin['id']
            session['marca'] = _marca(admin['senha_hash'])
            session['entrou_em'] = _relogio_de_parede()
            auditar('entrou no painel', f'computador {request.remote_addr}', administrador=admin['usuario'])
            get_db().commit()
            proximo = request.args.get('proximo', '')
            # Só redireciona para caminhos internos do painel.
            if not proximo.startswith('/painel/'):
                proximo = url_for('painel.ativas')
            return redirect(proximo)
        falhas.append(_relogio())
        flash('Usuário ou senha inválidos.', 'erro')
    return render_template('login.html')


@bp.route('/senha', methods=['GET', 'POST'])
@login_obrigatorio
def trocar_senha():
    if request.method == 'POST':
        db = get_db()
        atual = db.execute('SELECT senha_hash FROM administradores WHERE id = ?',
                           (g.admin['id'],)).fetchone()['senha_hash']
        nova = request.form.get('nova', '')
        if not check_password_hash(atual, request.form.get('atual', '')):
            flash('A senha atual está incorreta.', 'erro')
        elif len(nova) < 8:
            flash('A nova senha precisa ter pelo menos 8 caracteres.', 'erro')
        elif nova != request.form.get('confirmacao', ''):
            flash('A confirmação não confere com a nova senha.', 'erro')
        else:
            novo_hash = generate_password_hash(nova)
            db.execute('UPDATE administradores SET senha_hash = ? WHERE id = ?', (novo_hash, g.admin['id']))
            auditar('trocou a própria senha')
            db.commit()
            session['marca'] = _marca(novo_hash)  # esta sessão continua; as outras caem
            flash('Senha alterada.', 'ok')
            return redirect(url_for('painel.ativas'))
    return render_template('senha.html')


@bp.post('/sair')
def sair():
    session.clear()
    return redirect(url_for('painel.login'))


@bp.route('/')
@login_obrigatorio
def ativas():
    sessoes = get_db().execute(CONSULTA_SESSOES + ' WHERE s.saida IS NULL ORDER BY s.entrada').fetchall()
    return render_template('ativas.html', sessoes=sessoes)


@bp.post('/sessoes/<int:sessao_id>/encerrar')
@login_obrigatorio
def encerrar_sessao(sessao_id):
    db = get_db()
    if db.execute('UPDATE sessoes SET saida = ? WHERE id = ? AND saida IS NULL', (agora(), sessao_id)).rowcount:
        maquina = db.execute('SELECT m.identificador FROM sessoes s JOIN maquinas m ON m.id = s.maquina_id '
                             'WHERE s.id = ?', (sessao_id,)).fetchone()[0]
        auditar('encerrou uma sessão', f'sessão {sessao_id}, máquina {maquina}')
    db.commit()
    flash('Sessão encerrada.', 'ok')
    return redirect(url_for('painel.ativas'))


@bp.route('/historico')
@login_obrigatorio
def historico():
    db = get_db()
    limite = 500
    sessoes = consultar_historico(request.args, limite=limite)
    if request.args.get('busca') or request.args.get('prontuario'):
        # Procurar um aluno específico é ver os dados dele: vai para a auditoria (sem dizer quem).
        auditar('consultou aluno no histórico', descrever_filtros(request.args))
        db.commit()
    cursos = [r[0] for r in db.execute('SELECT DISTINCT curso FROM usuarios ORDER BY curso')]
    maquinas = [r[0] for r in db.execute('SELECT identificador FROM maquinas ORDER BY identificador')]
    return render_template('historico.html', sessoes=sessoes, cursos=cursos, maquinas=maquinas,
                           filtros=request.args, limite=limite)


@bp.route('/maquinas', methods=['GET', 'POST'])
@login_obrigatorio
def maquinas():
    db = get_db()
    if request.method == 'POST':
        identificador = request.form.get('identificador', '').strip()
        descricao = request.form.get('descricao', '').strip()
        if not identificador:
            flash('Informe o identificador (hostname) da máquina.', 'erro')
        else:
            db.execute('''INSERT INTO maquinas (identificador, descricao) VALUES (?, ?)
                          ON CONFLICT(identificador) DO UPDATE SET descricao = excluded.descricao''',
                       (identificador, descricao))
            auditar('salvou máquina', identificador)
            db.commit()
            flash(f'Máquina {identificador} salva.', 'ok')
        return redirect(url_for('painel.maquinas'))

    lista = db.execute('''
        SELECT m.*, COUNT(s.id) AS total_sessoes,
               SUM(CASE WHEN s.id IS NOT NULL AND s.saida IS NULL THEN 1 ELSE 0 END) AS em_uso
        FROM maquinas m LEFT JOIN sessoes s ON s.maquina_id = m.id
        GROUP BY m.id ORDER BY m.identificador''').fetchall()
    return render_template('maquinas.html', maquinas=lista)


@bp.post('/maquinas/<int:maquina_id>/alternar')
@login_obrigatorio
def alternar_maquina(maquina_id):
    db = get_db()
    db.execute('UPDATE maquinas SET ativa = 1 - ativa WHERE id = ?', (maquina_id,))
    maquina = db.execute('SELECT identificador, ativa FROM maquinas WHERE id = ?', (maquina_id,)).fetchone()
    if maquina:
        auditar('ativou máquina' if maquina['ativa'] else 'desativou máquina', maquina['identificador'])
    db.commit()
    return redirect(url_for('painel.maquinas'))


@bp.route('/auditoria')
@login_obrigatorio
def auditoria():
    limite = 500
    db = get_db()
    registros = db.execute('SELECT * FROM auditoria ORDER BY id DESC LIMIT ?', (limite,)).fetchall()
    # A limpeza é uma tarefa agendada no servidor: se parou, ninguém percebe sem este aviso.
    limpeza = db.execute("""SELECT quando, detalhe, julianday(?) - julianday(quando) AS dias FROM auditoria
                            WHERE acao = 'limpeza de registros antigos' ORDER BY quando DESC LIMIT 1""",
                         (agora(),)).fetchone()
    return render_template('auditoria.html', registros=registros, limite=limite, limpeza=limpeza,
                           limpeza_atrasada=limpeza is None or limpeza['dias'] > DIAS_SEM_LIMPEZA)
