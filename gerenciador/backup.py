"""Cópia consistente do banco (funciona com o servidor rodando).

Uso: python backup.py [pasta_destino] [quantidade_a_manter]
Agende no Agendador de Tarefas do Windows (ver README).
"""
import glob
import os
import sqlite3
import sys
from datetime import datetime

from app.db import BASE, CAMINHO_PADRAO


def tem_tabelas_do_sistema(con):
    return con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
                       "AND name IN ('usuarios', 'maquinas', 'sessoes')").fetchone()[0] == 3


if __name__ == '__main__':
    destino = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, 'backups')
    try:
        manter = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    except ValueError:
        manter = 0
    if manter < 1:
        sys.exit('A quantidade de backups a manter precisa ser um número maior que zero.')

    # Um caminho errado não pode virar um "backup" vazio que tira o lugar dos bons:
    # sem estas checagens, o sqlite criaria um banco novo e vazio nesse caminho.
    caminho = os.environ.get('DATABASE', CAMINHO_PADRAO)
    if not os.path.isfile(caminho):
        sys.exit(f'Banco não encontrado: {caminho}. Nenhum backup foi feito ou apagado.')
    origem = sqlite3.connect(caminho)
    try:
        if not tem_tabelas_do_sistema(origem):
            sys.exit(f'{caminho} não é o banco do sistema. Nenhum backup foi feito ou apagado.')
        os.makedirs(destino, exist_ok=True)
        arquivo = os.path.join(destino, f'biblioteca_{datetime.now():%Y%m%d_%H%M%S}.db')
        copia = sqlite3.connect(arquivo)
        try:
            origem.backup(copia)
            ok = copia.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
        except sqlite3.Error as e:  # ex.: disco cheio no meio da cópia
            print(f'Erro ao copiar: {e}', file=sys.stderr)
            ok = False
        finally:
            copia.close()
    finally:
        origem.close()
    if not ok:
        # Uma cópia pela metade não pode ficar na pasta, senão conta como backup na rotação.
        os.remove(arquivo)
        sys.exit('A cópia saiu com erro e foi descartada. Nenhum backup antigo foi apagado.')
    print(f'Backup salvo em {arquivo}')

    for antigo in sorted(glob.glob(os.path.join(destino, 'biblioteca_*.db')))[:-manter]:
        os.remove(antigo)
