"""Servidor de produção (waitress). Uso: python servir.py

Variáveis de ambiente opcionais: HOST (padrão 0.0.0.0), PORT (5000),
DATABASE, SECRET_KEY e API_TOKEN.
"""
import os

from waitress import serve

from app import create_app

if __name__ == '__main__':
    host = os.environ.get('HOST', '0.0.0.0')
    porta = int(os.environ.get('PORT', 5000))
    app = create_app()
    print(f'Servindo em http://{host}:{porta}')
    # O backup e a limpeza precisam apontar para este mesmo arquivo.
    print(f'Banco de dados: {os.path.abspath(app.config["DATABASE"])}')
    if not app.config['API_TOKEN']:
        print('ATENÇÃO: API_TOKEN não definido. Qualquer computador da rede consegue registrar '
              'entradas e saídas. Defina API_TOKEN aqui e o mesmo token no config.ini das máquinas.')
    serve(app, host=host, port=porta, threads=8)
