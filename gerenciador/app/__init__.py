import os
import secrets

from flask import Flask, abort, redirect, request, url_for

from . import db


def _chave_secreta():
    """Usa SECRET_KEY do ambiente ou gera uma e guarda em instance/secret.key."""
    if os.environ.get('SECRET_KEY'):
        return os.environ['SECRET_KEY']
    caminho = os.path.join(db.BASE, 'instance', 'secret.key')
    if not os.path.exists(caminho):
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        with open(caminho, 'w') as f:
            f.write(secrets.token_hex(32))
    with open(caminho) as f:
        return f.read().strip()


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=_chave_secreta(),
        DATABASE=os.environ.get('DATABASE', db.CAMINHO_PADRAO),
        # Se definido, os clientes precisam enviar o cabeçalho X-Token com este valor.
        API_TOKEN=os.environ.get('API_TOKEN', ''),
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_HTTPONLY=True,
        # Nenhuma requisição legítima chega perto disso (não há envio de arquivos);
        # acima do limite o Flask responde 413 sem ler o corpo.
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config:
        app.config.update(config)

    db.init_app(app)

    from .api import bp as api_bp
    from .painel import bp as painel_bp
    from .relatorios import bp as relatorios_bp
    from .estatisticas import bp as estatisticas_bp
    app.register_blueprint(api_bp)
    app.register_blueprint(painel_bp)
    app.register_blueprint(relatorios_bp)
    app.register_blueprint(estatisticas_bp)

    @app.template_filter('duracao')
    def duracao(minutos):
        if minutos is None:
            return '—'
        return f'{minutos // 60}h {minutos % 60:02d}min'

    @app.route('/')
    def inicio():
        return redirect(url_for('painel.ativas'))

    @app.before_request
    def recusar_formulario_de_outro_site():
        # Reforço além do cookie SameSite=Lax: o navegador informa de onde veio o envio.
        # A API fica de fora, porque os clientes das máquinas não são navegadores.
        origem = request.headers.get('Origin')
        if (request.method == 'POST' and request.path.startswith('/painel/')
                and origem is not None and origem != request.host_url.rstrip('/')):
            abort(403)

    @app.after_request
    def cabecalhos_de_seguranca(resposta):
        # O painel não pode ser embutido em página de outro site (clickjacking).
        resposta.headers.setdefault('X-Frame-Options', 'DENY')
        # O painel não usa JavaScript: o navegador não roda nenhum script, nem um que escape
        # num nome de aluno. Se um dia o painel passar a usar JS, ajuste script-src aqui.
        resposta.headers.setdefault('Content-Security-Policy', "frame-ancestors 'none'; script-src 'none'; "
                                    "object-src 'none'; base-uri 'none'; form-action 'self'")
        resposta.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resposta.headers.setdefault('Referrer-Policy', 'same-origin')
        # Páginas e relatórios têm nome e prontuário dos alunos: o navegador não guarda cópia
        # no cache, que continuaria no disco de um computador compartilhado depois do logout.
        resposta.headers['Cache-Control'] = 'no-store'
        return resposta

    return app
