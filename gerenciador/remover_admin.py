"""Lista os administradores do painel ou remove um (quem saiu da biblioteca, por exemplo).

Uso:
  python remover_admin.py            lista os administradores
  python remover_admin.py <usuario>  remove o administrador

Quem for removido perde o acesso na hora, mesmo se estiver com o painel aberto.
O que ele fez continua na auditoria.
"""
import os
import sys

from app.db import CAMINHO_PADRAO, auditar_linha_de_comando, conectar


def listar(con):
    admins = con.execute('SELECT usuario, criado_em FROM administradores ORDER BY usuario').fetchall()
    if not admins:
        print('Nenhum administrador. Crie um com: python criar_admin.py <usuario>')
    for a in admins:
        print(f'{a["usuario"]}  (criado em {a["criado_em"]})')


def remover(con, usuario):
    """Remove e registra na auditoria. Devolve False se o usuário não existe."""
    if not con.execute('DELETE FROM administradores WHERE usuario = ?', (usuario,)).rowcount:
        print(f'Nenhum administrador "{usuario}". Nada foi alterado. Os administradores são:')
        listar(con)
        return False
    auditar_linha_de_comando(con, 'removeu administrador', usuario)
    con.commit()
    print(f'Administrador "{usuario}" removido.')
    if not con.execute('SELECT 1 FROM administradores').fetchone():
        print('Não sobrou nenhum administrador. Crie outro com: python criar_admin.py <usuario>')
    return True


if __name__ == '__main__':
    if len(sys.argv) > 2:
        sys.exit(__doc__)
    caminho = os.environ.get('DATABASE', CAMINHO_PADRAO)
    if not os.path.exists(caminho):
        sys.exit(f'Banco não encontrado: {caminho}')
    con = conectar(caminho)
    try:
        if len(sys.argv) == 1:
            listar(con)
            ok = True
        else:
            ok = remover(con, sys.argv[1].strip())
    finally:
        con.close()
    sys.exit(0 if ok else 1)
