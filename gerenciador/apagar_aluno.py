"""Apaga todos os dados de um aluno que pediu a exclusão (LGPD, art. 18).

Uso:
    python apagar_aluno.py SP123456              (só mostra o que faria)
    python apagar_aluno.py SP123456 --confirmar

Apaga o cadastro (nome, curso e prontuário) e todas as sessões do aluno, inclusive
uma em andamento. Se ele voltar a usar os computadores, um cadastro novo é criado no
próximo login. Os backups ainda guardam os dados por até 30 dias (ver docs/IMPLANTACAO.md).
"""
import argparse
import os

from app.db import CAMINHO_PADRAO, auditar_linha_de_comando, conectar, reescrever_arquivo


def apagar(con, prontuario, confirmar):
    """Retorna False se o prontuário não existe."""
    prontuario = prontuario.strip().upper()  # a API guarda o prontuário em maiúsculas
    aluno = con.execute('SELECT id, nome, curso FROM usuarios WHERE prontuario = ?', (prontuario,)).fetchone()
    if aluno is None:
        print(f'Nenhum aluno com o prontuário {prontuario}. Nada foi alterado.')
        return False
    total, em_andamento = con.execute('SELECT COUNT(*), COUNT(*) - COUNT(saida) FROM sessoes '
                                      'WHERE usuario_id = ?', (aluno['id'],)).fetchone()
    print(f'{prontuario} ({aluno["nome"]}, {aluno["curso"]}): {total} sessões.')
    if em_andamento:
        print('Atenção: o aluno está usando um computador agora; essa sessão também será apagada.')
    if not confirmar:
        print('Nada foi alterado. Confira se é o aluno certo e rode de novo com --confirmar.')
        return True

    con.execute('DELETE FROM sessoes WHERE usuario_id = ?', (aluno['id'],))
    con.execute('DELETE FROM usuarios WHERE id = ?', (aluno['id'],))
    # Sem o prontuário, de propósito: a auditoria não guarda dados de alunos. A data e a
    # hora daqui comprovam a exclusão junto com a anotação do pedido feita pela biblioteca.
    auditar_linha_de_comando(con, 'apagou os dados de um aluno a pedido', f'cadastro e {total} sessões')
    con.commit()
    reescrever_arquivo(con)
    print(f'Feito: cadastro e {total} sessões apagados. Os backups ainda têm esses dados por até 30 dias.')
    return True


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument('prontuario', help='prontuário do aluno')
    args.add_argument('--confirmar', action='store_true', help='apaga de verdade (sem isso, só mostra)')
    opcoes = args.parse_args()
    if not opcoes.prontuario.strip():
        args.error('informe o prontuário')

    caminho = os.environ.get('DATABASE', CAMINHO_PADRAO)
    if not os.path.isfile(caminho):  # sem isso, o sqlite criaria um banco vazio nesse caminho
        args.exit(1, f'Banco não encontrado: {caminho}. Nada foi alterado.\n')
    con = conectar(caminho)
    try:
        encontrado = apagar(con, opcoes.prontuario, opcoes.confirmar)
    finally:
        con.close()
    if not encontrado:
        args.exit(1)
