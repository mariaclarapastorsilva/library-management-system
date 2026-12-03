"""API usada pelos clientes das máquinas."""
import hmac
from datetime import datetime, timedelta

from flask import Blueprint, current_app, jsonify, request

from .db import FORMATO_DATA, agora, get_db

bp = Blueprint('api', __name__, url_prefix='/api')

# Diferença de relógio até a qual o horário do cliente é aceito como veio.
TOLERANCIA_RELOGIO = timedelta(minutes=2)


@bp.before_request
def verificar_token():
    token = current_app.config['API_TOKEN']
    if token and not hmac.compare_digest(request.headers.get('X-Token', '').encode(), token.encode()):
        return jsonify(erro='token inválido'), 401


def _dados():
    """Corpo JSON da requisição; qualquer coisa que não seja um objeto vira {}."""
    dados = request.get_json(silent=True)
    return dados if isinstance(dados, dict) else {}


TAMANHO_MAXIMO = {'prontuario': 30, 'nome': 150, 'curso': 150, 'maquina': 100}


def _campos(dados, *nomes):
    return {n: str(dados.get(n) or '').strip() for n in nomes}


def _longo_demais(campos):
    """Mensagem de erro para o primeiro campo acima do tamanho máximo, ou None."""
    for nome, valor in campos.items():
        if len(valor) > TAMANHO_MAXIMO[nome]:
            return f'{nome} muito longo (máximo {TAMANHO_MAXIMO[nome]} caracteres)'
    return None


def _ler_horario(valor):
    try:
        return datetime.strptime(str(valor), FORMATO_DATA)
    except ValueError:
        return None


def _horario(dados):
    """Horário do evento, já no relógio do servidor; None se vier num formato inválido.

    O cliente manda o horário do evento (que pode ser antigo, se veio da fila offline) e
    `enviado_em`, o relógio dele no momento do envio. Se esse relógio estiver adiantado
    ou atrasado (ex.: bateria da placa-mãe fraca), o evento é corrigido pela diferença.
    Nenhum evento fica no futuro.
    """
    servidor = _ler_horario(agora())
    if not dados.get('horario'):
        return agora()
    horario = _ler_horario(dados['horario'])
    if horario is None:
        return None
    relogio_cliente = _ler_horario(dados.get('enviado_em'))
    if relogio_cliente is not None:
        diferenca = servidor - relogio_cliente
        if abs(diferenca) > TOLERANCIA_RELOGIO:
            try:
                horario += diferenca
            except OverflowError:
                return None
    return min(horario, servidor).strftime(FORMATO_DATA)


@bp.post('/login')
def login():
    dados = _dados()
    campos = _campos(dados, 'prontuario', 'nome', 'curso', 'maquina')
    faltando = [n for n, v in campos.items() if not v]
    if faltando:
        return jsonify(erro='campos obrigatórios: ' + ', '.join(faltando)), 400
    erro = _longo_demais(campos)
    if erro:
        return jsonify(erro=erro), 400
    entrada = _horario(dados)
    if entrada is None:
        return jsonify(erro='horario deve estar no formato AAAA-MM-DD HH:MM:SS'), 400

    db = get_db()
    maquina = db.execute('SELECT id, ativa FROM maquinas WHERE identificador = ?',
                         (campos['maquina'],)).fetchone()
    if maquina is None:
        # Máquina nova se cadastra sozinha; o admin pode desativá-la no painel.
        maquina_id = db.execute('INSERT INTO maquinas (identificador) VALUES (?)',
                                (campos['maquina'],)).lastrowid
    elif not maquina['ativa']:
        return jsonify(erro='máquina desativada no painel'), 403
    else:
        maquina_id = maquina['id']

    prontuario = campos['prontuario'].upper()
    db.execute('''INSERT INTO usuarios (prontuario, nome, curso) VALUES (?, ?, ?)
                  ON CONFLICT(prontuario) DO UPDATE
                  SET nome = excluded.nome, curso = excluded.curso''',
               (prontuario, campos['nome'], campos['curso']))
    usuario_id = db.execute('SELECT id FROM usuarios WHERE prontuario = ?',
                            (prontuario,)).fetchone()['id']

    # Sessão que ficou aberta nesta máquina (ex.: queda de energia) é fechada agora.
    db.execute('''UPDATE sessoes SET saida = ?
                  WHERE maquina_id = ? AND saida IS NULL AND entrada <= ?''',
               (entrada, maquina_id, entrada))
    sessao_id = db.execute('INSERT INTO sessoes (usuario_id, maquina_id, entrada) VALUES (?, ?, ?)',
                           (usuario_id, maquina_id, entrada)).lastrowid
    db.commit()
    return jsonify(sessao_id=sessao_id, entrada=entrada), 201


@bp.post('/logout')
def logout():
    dados = _dados()
    maquina = _campos(dados, 'maquina')['maquina']
    if not maquina:
        return jsonify(erro='campo obrigatório: maquina'), 400
    saida = _horario(dados)
    if saida is None:
        return jsonify(erro='horario deve estar no formato AAAA-MM-DD HH:MM:SS'), 400

    db = get_db()
    cur = db.execute('''UPDATE sessoes SET saida = ?
                        WHERE saida IS NULL AND entrada <= ?
                          AND maquina_id = (SELECT id FROM maquinas WHERE identificador = ?)''',
                     (saida, saida, maquina))
    db.commit()
    if cur.rowcount == 0:
        return jsonify(erro='nenhuma sessão aberta nesta máquina'), 404
    return jsonify(saida=saida, encerradas=cur.rowcount)
