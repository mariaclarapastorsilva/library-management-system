# Dados pessoais no controle de uso dos computadores da biblioteca

Resumo para o Encarregado de Dados do IFSP e para a biblioteca: que dados o sistema trata, para quê, por quanto tempo e com que proteções. Serve de base para o registro das operações de tratamento (LGPD, art. 37). Os detalhes técnicos e o passo a passo estão no [roteiro de implantação](IMPLANTACAO.md).

Itens marcados com ⏳ dependem de decisão da biblioteca ou do Encarregado.

## 1. O tratamento

| | |
|---|---|
| **Titulares** | Alunos (e demais usuários) que usam os computadores da biblioteca |
| **Dados** | Nome, curso e prontuário; para cada uso, a máquina e os horários de entrada e de saída. Nenhum dado sensível (art. 5º, II) e nenhum outro dado é coletado |
| **Origem** | Digitados pelo próprio aluno na tela de login do computador, a cada uso |
| **Finalidade** | Controlar o uso dos computadores da biblioteca: quem usou qual máquina e quando, e estatísticas de uso (horários de pico, máquinas e cursos que mais usam) |
| **Base legal** | ⏳ A confirmar pelo Encarregado. Por ser órgão público, a hipótese provável é o art. 7º, III, com o art. 23 (tratamento para cumprir as atribuições da instituição) |
| **Obrigatoriedade** | A identificação é obrigatória para usar os computadores (tela de bloqueio) |
| **Quem acessa** | Só os administradores do painel, cada um com login próprio, definidos pela biblioteca. A CTI administra o servidor |
| **Onde fica** | Só no servidor da CTI e nos backups dele. Nada vai para serviços externos ou para a internet. O código está no GitHub, mas os dados não |
| **Compartilhamento** | O sistema não envia dados a ninguém. Relatórios exportados (PDF, CSV, Excel) saem do sistema por decisão de um administrador e ficam registrados na Auditoria |

## 2. Por quanto tempo

- ⏳ **Prazo de guarda:** a definir pela biblioteca (sugestão: 1 ano). Cada registro fica completo ou é apagado por inteiro, sem guarda parcial.
- Uma tarefa mensal no servidor apaga o que passou do prazo e reescreve o arquivo do banco, para que os dados apagados não fiquem no disco. Alunos sem nenhum uso restante saem do cadastro.
- Os backups guardam os 30 dias mais recentes. Por isso, um registro some de vez em até **prazo + 2 meses** (prazo, mais o intervalo entre as limpezas, mais os backups).
- A Auditoria do painel mostra a data da última limpeza e avisa em vermelho se ela parar de rodar.

## 3. Direitos do aluno (art. 18)

| Pedido | Como atender | Onde no roteiro |
|---|---|---|
| Saber se há dados e ver quais são | Painel → Histórico → clicar no prontuário → PDF. O PDF sai como "Dados guardados sobre um aluno" e explica que dados são, a origem, a finalidade e o prazo | Seção 6.3 |
| Corrigir nome ou curso | O aluno entra de novo num computador com os dados certos: o cadastro é atualizado no login | — |
| Apagar os dados | A CTI roda `apagar_aluno.py` no servidor. Apaga o cadastro e todos os usos, e reescreve o arquivo do banco. Nos backups, os dados somem em até 30 dias | Seção 6.3 |

Prazo de resposta da declaração completa: até 15 dias do pedido (art. 19, II). A Auditoria registra a exclusão sem o prontuário. Por isso, anote fora do sistema a data do pedido e quem pediu, caso precise comprovar.

## 4. Informação ao aluno (art. 9º)

⏳ Texto a definir pela biblioteca. O sistema já mostra um aviso configurável na tela de login (roteiro, seção 6.1), e um cartaz na biblioteca complementa. Sugestão:

> Seus dados (nome, curso, prontuário e horários de uso) são registrados pela biblioteca para controle de uso dos computadores e guardados por [prazo]. Para ver ou pedir a exclusão dos seus dados, procure a biblioteca.

## 5. Medidas de segurança (art. 46)

**Acesso**
- Painel com login e senha individuais, com no mínimo 8 caracteres e guardadas só como hash.
- Bloqueio do computador de origem após 5 senhas erradas.
- O login no painel expira em 10 horas. Trocar a senha encerra os outros logins da mesma conta.
- Quem deixa de ser administrador é removido (`remover_admin.py`) e perde o acesso na hora.
- O firewall do servidor libera só as faixas de IP da biblioteca e dos administradores. Os computadores da biblioteca só conseguem registrar usos com um token secreto.

**Rastreabilidade (art. 37)**
- A Auditoria registra cada entrada no painel, cada consulta a um aluno, cada relatório exportado, sessões encerradas, máquinas alteradas, trocas de senha e os scripts rodados no servidor (limpeza, exclusão, criação e remoção de administradores).
- A própria auditoria não guarda nome nem prontuário de alunos. Ela segue o mesmo prazo de guarda.

**Armazenamento**
- O banco, a chave do painel e os backups ficam em pastas que só administradores do servidor e o sistema podem ler.
- O painel pede ao navegador que não guarde cópia das páginas nem dos relatórios.
- Nos computadores da biblioteca, só ficam os usos ainda não enviados e a sessão em andamento. Os dois arquivos se esvaziam sozinhos, e o log local não guarda dados pessoais.

**Manutenção**
- Testes automáticos a cada mudança no código.
- Conferência semanal de falhas de segurança conhecidas nas bibliotecas usadas pelo servidor.

**Limitações conhecidas**
- O painel usa HTTP, sem criptografia, dentro da rede do campus. Por isso o firewall deve restringir o acesso, e a porta do painel nunca deve ficar acessível de fora do campus.
- Os relatórios exportados saem do controle do sistema: quem exporta deve guardá-los em local restrito e apagá-los quando não forem mais necessários.
- O sistema não confere a identidade do aluno: quem digitar o prontuário de outra pessoa fica registrado com ele.

## 6. Incidente de segurança (art. 48)

Se houver suspeita de vazamento (relatório enviado a quem não devia, acesso indevido ao servidor ou ao painel, perda de um backup):

1. Avise a CTI e o Encarregado de Dados no mesmo dia.
2. A CTI troca as senhas envolvidas e, se for o caso, remove o administrador. Se a chave do painel pode ter vazado, a CTI apaga `gerenciador\instance\secret.key` (ou troca a variável `SECRET_KEY`, se ela for usada) e reinicia o servidor. Uma chave nova é gerada sozinha, e todos os logins caem.
3. A Auditoria mostra quem entrou, consultou ou exportou o quê, e quando.
4. O Encarregado avalia se é preciso comunicar a ANPD e os alunos afetados.
