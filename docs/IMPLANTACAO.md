# Roteiro de implantação

Passo a passo para colocar o controle de acesso em uso: o servidor na CTI e o cliente nas máquinas da biblioteca.

O sistema já está pronto e testado. Os testes cobriram servidor fora do ar, queda de energia, 40 máquinas acessando ao mesmo tempo, bloqueio de tela e relatórios. Falta só instalar no ambiente real.

---

## 1. Decisões antes de começar

| # | Decisão | Quem decide | Sugestão / situação |
|---|---|---|---|
| 1 | Qual máquina da CTI será o servidor | CTI | ✅ **Decidido:** servidor na CTI com **IP fixo**. Falta saber qual é o IP, que vai no `config.ini` dos clientes |
| 2 | Faixas de IPs das máquinas da biblioteca **e dos administradores** | CTI | Necessárias para liberar o firewall só para quem usa o sistema (seção 2.6) |
| 3 | Usar token na API (`API_TOKEN`) | CTI | ✅ **Decidido: sim.** Impede que qualquer computador da rede registre sessões falsas. A CTI gera o token na instalação (seção 2.2) |
| 4 | Quem serão os administradores do painel | Biblioteca | ✅ **Decidido:** vários administradores, **cada um com login próprio**, acessando de máquinas diferentes. Falta a lista de nomes para criar os usuários (seção 2.3) |
| 5 | Senha de manutenção dos clientes | CTI | ✅ **Decidido: sim.** Conhecida só pela equipe da CTI, escolhida e configurada na instalação (seção 3.2) |
| 6 | Ligar o bloqueio de tela | CTI + Biblioteca | ✅ **Decidido: sim, a identificação é obrigatória.** `bloqueio = sim` em todas as máquinas, junto com a GPO na conta dos alunos (seção 5) |
| 7 | Por quanto tempo guardar os registros | Biblioteca | ⏳ **Prazo para a reunião com a biblioteca.** ✅ Já decidido: cada registro é mantido **completo** (nome, curso e prontuário) ou **apagado por inteiro**, sem guarda parcial. Sugestão de prazo: 1 ano (LGPD, seção 6). Na dúvida, consultar o Encarregado de Dados do IFSP. A limpeza já está pronta (seção 6.2) |
| 8 | Aviso aos usuários sobre o registro dos dados | Biblioteca | ⏳ **Para a reunião com a biblioteca.** Sugestão: texto curto na tela de login e/ou cartaz na biblioteca (LGPD). O aviso na tela já está pronto (seção 6.1) |
| 9 | Licença e visibilidade do repositório no GitHub | Supervisão | ✅ **Decidido:** licença **MIT**. O repositório está público |

---

## 2. Servidor (máquina da CTI)

Requisitos: Windows com **Python 3.12 ou mais novo** (o sistema funciona a partir do 3.9, mas as versões até a 3.10 não recebem mais correções de segurança). No instalador, escolha **Customize installation** e marque **Install Python for all users** e **Add Python to environment variables**. Sem isso, as tarefas agendadas (que rodam como sistema) não encontram o Python.

Anote o caminho completo do Python, que vai ser usado nas tarefas agendadas:

```bat
where python
```

Normalmente é `C:\Program Files\Python312\python.exe`.

### 2.1 Instalar

```bat
cd C:\
git clone https://github.com/mariaclarapastorsilva/library-management-system.git controle-biblioteca
cd controle-biblioteca\gerenciador
python -m pip install -r requirements.txt
```

Sem git, baixe o ZIP pelo GitHub (**Code → Download ZIP**) e extraia em `C:\controle-biblioteca`.

### 2.2 Configurar (como administrador)

Gere um token aleatório e grave como variável do sistema:

```bat
python -c "import secrets; print(secrets.token_urlsafe(24))"
setx /M API_TOKEN "COLE_O_TOKEN_AQUI"
```

Guarde o token: ele vai no `config.ini` de cada máquina da biblioteca. Para valer, feche e abra o terminal de novo.

A chave secreta do painel (`SECRET_KEY`) é gerada sozinha na primeira execução, em `gerenciador\instance\secret.key`.

**Proteja as pastas com dados.** O banco (`gerenciador\database`) tem nome, curso e prontuário dos alunos, e com a chave secreta (`gerenciador\instance`) dá para entrar no painel sem senha. Pelo padrão do Windows, qualquer conta que entre no servidor consegue ler essas pastas. Deixe acesso só para administradores e para o sistema:

```bat
cd C:\controle-biblioteca\gerenciador
mkdir instance
icacls database /inheritance:r /grant:r *S-1-5-32-544:(OI)(CI)F *S-1-5-18:(OI)(CI)F
icacls instance /inheritance:r /grant:r *S-1-5-32-544:(OI)(CI)F *S-1-5-18:(OI)(CI)F
```

(`*S-1-5-32-544` é o grupo Administradores e `*S-1-5-18` é o sistema. Os códigos funcionam com o Windows em qualquer idioma.) Confira com `icacls database`: devem aparecer só **Administradores** e **SISTEMA**. Daqui em diante, rode `servir.py` e os scripts (`criar_admin.py`, `remover_admin.py`, `apagar_aluno.py`, `limpar_registros.py`, `git pull`) num terminal aberto com **Executar como administrador**. Sem isso, eles dão "acesso negado".

### 2.3 Criar os administradores do painel

```bat
python criar_admin.py nome.do.usuario
```

O comando pede a senha, com pelo menos 8 caracteres. Repita para cada administrador. Rodar de novo com o mesmo usuário troca a senha.

Quando alguém deixar de trabalhar com o painel (saiu da biblioteca, mudou de setor), **remova o usuário** para que ele não veja mais os dados dos alunos:

```bat
python remover_admin.py                    (lista os administradores)
python remover_admin.py nome.do.usuario
```

A pessoa perde o acesso na hora, mesmo se estiver com o painel aberto. O que ela fez continua na Auditoria.

### 2.4 Testar

```bat
python servir.py
```

Abra `http://localhost:5000/painel/` no navegador do servidor e entre com um administrador. Depois pare o servidor com **Ctrl+C**.

### 2.5 Iniciar junto com o Windows

No **Agendador de Tarefas → Criar Tarefa**:

- **Geral:** "Executar estando o usuário conectado ou não" e "Executar com privilégios mais altos".
- **Disparadores:** "Ao iniciar o sistema".
- **Ações:** programa = caminho completo do Python (ex.: `C:\Program Files\Python312\python.exe`), argumentos `servir.py`, **Iniciar em** `C:\controle-biblioteca\gerenciador`.
- **Configurações:** desmarcar "Interromper a tarefa se ela for executada por mais de...".

Reinicie a máquina e confira se o painel abre sem ninguém fazer login.

### 2.6 Liberar o firewall

Ajuste `remoteip` para as faixas da biblioteca **e das máquinas dos administradores** (decisão 2). Várias faixas vão separadas por vírgula:

```bat
netsh advfirewall firewall add rule name="Controle biblioteca" dir=in action=allow protocol=TCP localport=5000 remoteip=10.120.30.0/24,10.120.40.0/24
```

Os IPs acima são só exemplo. Se as faixas ainda não estiverem definidas, `remoteip=10.0.0.0/8` libera toda a rede interna.

**Teste:** abra `http://IP_DO_SERVIDOR:5000/painel/` num computador da biblioteca **e** na máquina de cada administrador. Se a tela de login aparecer, a rede está ok.

### 2.7 Backup diário

```bat
mkdir D:\backups\biblioteca
icacls D:\backups\biblioteca /inheritance:r /grant:r *S-1-5-32-544:(OI)(CI)F *S-1-5-18:(OI)(CI)F
schtasks /Create /SC DAILY /ST 22:00 /RU SYSTEM /TN "Backup controle biblioteca" ^
  /TR "\"C:\Program Files\Python312\python.exe\" C:\controle-biblioteca\gerenciador\backup.py D:\backups\biblioteca 30"
```

O `icacls` deixa a pasta dos backups só para administradores e para o sistema, como o banco (seção 2.2). O backup mantém as 30 cópias mais recentes e pode rodar com o servidor ligado. De vez em quando, copie a pasta para outra máquina ou para o drive institucional. Essas cópias não se renovam sozinhas: apague as antigas (ver seção 6.4).

**Para restaurar um backup:** pare o servidor, copie o arquivo escolhido por cima de `gerenciador\database\biblioteca.db`, apague `biblioteca.db-wal` e `biblioteca.db-shm` se existirem, e inicie o servidor de novo.

---

## 3. Cliente (cada máquina da biblioteca)

Requisitos: **Python 3.12 ou mais novo** (funciona a partir do 3.9, como o servidor), instalado **para todos os usuários** e com **Add Python to environment variables** marcado (mesmas opções da seção 2). Assim a conta dos alunos encontra o Python no logon. O cliente não precisa de `pip install`.

### 3.1 Copiar e configurar

1. Copie a pasta `cliente` para `C:\controle-biblioteca\cliente`.
2. Dentro dela, copie `config.example.ini` para `config.ini` e preencha:

```ini
[servidor]
url = http://IP_DO_SERVIDOR:5000
token = O_MESMO_TOKEN_DO_SERVIDOR

[maquina]
; vazio = usa o nome do computador
id =

[cliente]
bloqueio = sim
senha_manutencao = (ver 3.2)
aviso = (texto decidido com a biblioteca, ver seção 6)
```

### 3.2 Senha de manutenção

```bat
cd C:\controle-biblioteca\cliente
python cliente.py --gerar-senha
```

Cole a linha gerada no `config.ini`. Ela pode ser **a mesma linha em todas as máquinas**: gere uma vez e copie. Com a senha configurada, **Ctrl+Shift+F12** fecha o cliente em qualquer tela.

### 3.3 Testar

```bat
python cliente.py
```

1. Faça login com dados de teste e confira a sessão no painel ("Sessões ativas").
2. Clique em **Sair** e confira no "Histórico".
3. Aperte **Ctrl+Shift+F12**, digite a senha e confira se o cliente fecha.

### 3.4 Abrir sozinho no logon (como administrador)

```bat
instalar_inicio_automatico.bat todos
```

Faça logoff e login na conta dos alunos: a tela de identificação deve aparecer sozinha.

### 3.5 Proteger a pasta

O aluno não deve conseguir alterar o `config.ini` nem o `cliente.py`. Mas o cliente, que roda na conta do aluno, precisa **criar e substituir arquivos** na pasta: `fila.json`, `sessao.json`, `cliente.log` e arquivos temporários `.tmp`.

Uma forma de fazer isso nas permissões NTFS da pasta (**Propriedades → Segurança → Avançado**, desativando a herança):

- **Administradores e SYSTEM:** Controle total.
- **Grupo dos alunos**, duas entradas:
  - "Ler e executar", aplicado a **esta pasta, subpastas e arquivos**.
  - "Criar arquivos / gravar dados", aplicado a **somente esta pasta**. Se valer para os arquivos, essa mesma permissão vira "alterar conteúdo" e o aluno poderia editar o `config.ini`.
- **Não** dê "Excluir subpastas e arquivos" aos alunos: essa permissão deixaria apagar qualquer arquivo da pasta, inclusive o `config.ini`.
- **PROPRIETÁRIO CRIADOR:** "Modificar", aplicado a **somente arquivos**. Assim, os arquivos que o próprio cliente cria (fila, sessão, log) podem ser atualizados e substituídos por ele, e os arquivos copiados pela CTI continuam só para leitura.

Copie o `config.ini` e o `cliente.py` usando uma conta de administrador, para que o dono deles seja a CTI.

Depois de ajustar, **teste na conta de um aluno**: login, logout e o caso do servidor fora do ar, que precisa gravar a fila. Se várias contas de aluno diferentes usarem a mesma máquina, teste também a troca de conta.

---

## 4. Checklist de validação

- [ ] Painel abre a partir de um computador da biblioteca e da máquina de cada administrador
- [ ] Cada administrador entra com o próprio usuário e senha
- [ ] `icacls` nas pastas `database`, `instance` e de backups mostra só Administradores e SISTEMA (seções 2.2 e 2.7)
- [ ] Login no cliente aparece em "Sessões ativas"
- [ ] Logout aparece no "Histórico" com o horário certo
- [ ] **Servidor fora do ar:** pare o servidor, faça login e logout no cliente, ligue o servidor de novo. Em até 1 minuto a sessão aparece no histórico com os horários reais
- [ ] **Queda de energia:** com sessão aberta, desligue a máquina no botão. Ao religar, a sessão é fechada sozinha
- [ ] Tela de bloqueio não fecha com Alt+F4 e volta se minimizada (Windows+D)
- [ ] Ctrl+Shift+F12 com a senha fecha o cliente
- [ ] Relatórios CSV, Excel e PDF baixam e abrem corretamente
- [ ] Backup gerado na pasta configurada no dia seguinte

---

## 5. Política de Grupo (GPO) para a conta dos alunos

A identificação é **obrigatória** (decisão 6). O bloqueio do cliente impede fechar a tela com Alt+F4 ou minimizá-la, mas não impede Ctrl+Alt+Del, a tecla Windows nem o Gerenciador de Tarefas: isso só é possível pelo Windows. Sem as regras abaixo, um aluno que conheça esses atalhos consegue fechar o cliente à força. Para a conta dos alunos:

- Remover o Gerenciador de Tarefas (*Configuração do Usuário → Modelos Administrativos → Sistema → Opções Ctrl+Alt+Del*).
- Impedir acesso ao Prompt de Comando e ao Editor do Registro.
- Restringir a pasta `C:\controle-biblioteca` (ver 3.5).

---

## 6. Dados pessoais (LGPD)

O sistema guarda **nome, curso e prontuário** dos usuários, com horários de uso. Um resumo para o Encarregado de Dados (finalidade, base legal, prazos, direitos dos alunos, segurança e o que fazer num incidente) está em [LGPD.md](LGPD.md).

- Esses dados ficam **só no servidor da CTI** e nos backups, e nunca vão para o GitHub (estão no `.gitignore`).
- Nas máquinas da biblioteca, só ficam os eventos que ainda não chegaram ao servidor (`fila.json`) e a sessão em andamento (`sessao.json`). Os dois arquivos se esvaziam sozinhos. O `cliente.log` não guarda nome, curso nem prontuário, e tem tamanho limitado.
- No servidor, o banco, a chave do painel e os backups ficam em pastas só para administradores (seções 2.2 e 2.7).
- O painel usa HTTP, sem criptografia: senhas e dados dos alunos passam pela rede interna sem proteção. Por isso, o firewall (seção 2.6) deve liberar só as faixas da biblioteca e dos administradores, e a porta 5000 nunca deve ficar acessível de fora da rede do campus.
- Os relatórios exportados também têm dados pessoais: guarde-os em local com acesso restrito.
- O painel pede para o navegador não guardar cópia das páginas nem dos relatórios, e o login no painel vale por no máximo 10 horas. Mesmo assim, clique em **Sair** ao terminar, principalmente em computadores compartilhados.
- Painel → **Auditoria** mostra o que cada administrador fez: entradas no painel (com o computador de origem), consultas a um aluno no Histórico (busca ou clique no prontuário), relatórios exportados (formato e filtros), sessões encerradas, máquinas alteradas e trocas de senha. Os scripts rodados no servidor também aparecem: limpeza, exclusão a pedido do aluno, criação e remoção de administrador e redefinição de senha, com a conta do Windows que rodou cada um. Ali não ficam nomes nem prontuários de alunos (de uma busca, só fica anotado que ela foi feita). A auditoria segue o mesmo prazo de guarda das sessões (seção 6.2). Por isso, cada administrador deve ter o próprio usuário: não compartilhem logins.
- Defina por quanto tempo os registros serão mantidos (decisão 7) e informe os usuários (decisão 8).

As duas funções já estão prontas no sistema. Depois da reunião com a biblioteca, basta configurar.

### 6.1 Aviso aos usuários (decisão 8)

No `config.ini` de cada máquina, seção `[cliente]`:

```ini
aviso = Seus dados (nome, curso, prontuário e horários de uso) são registrados
    pela biblioteca para controle de uso dos computadores.
```

O texto aparece embaixo do formulário de login. Para continuar numa nova linha, comece a linha seguinte com espaços. Vazio = nenhum aviso.

### 6.2 Limpeza dos registros antigos (decisão 7)

O script `limpar_registros.py` **apaga por completo** as sessões mais antigas que o prazo decidido. Enquanto um registro é mantido, ele fica inteiro (nome, curso, prontuário, máquina e horários). Não há guarda parcial nem anonimização.

Os alunos que ficarem sem nenhuma sessão saem do cadastro, e o arquivo do banco é reescrito para que os dados apagados não fiquem no disco.

**Primeiro, veja o que seria feito** (nada é alterado sem `--confirmar`):

```bat
cd C:\controle-biblioteca\gerenciador
python limpar_registros.py --meses 12
```

**Depois, faça um backup e rode de verdade:**

```bat
python backup.py D:\backups\biblioteca 30
python limpar_registros.py --meses 12 --confirmar
```

**Agende para todo dia 1º do mês**, às 23h, depois do backup diário:

```bat
schtasks /Create /SC MONTHLY /D 1 /ST 23:00 /RU SYSTEM /TN "Limpeza controle biblioteca" ^
  /TR "\"C:\Program Files\Python312\python.exe\" C:\controle-biblioteca\gerenciador\limpar_registros.py --meses 12 --confirmar"
```

Troque `12` pelo prazo decidido, em meses.

Cada rodada fica registrada na **Auditoria**, mesmo quando não há nada a apagar. A página da Auditoria mostra a data da última limpeza e um aviso em vermelho se a limpeza nunca rodou ou não roda há mais de 40 dias (tarefa desativada, Python mudou de lugar etc.). Sem a limpeza, os dados ficam guardados além do prazo.

Se o script avisar que há **sessões abertas desde antes do prazo**, são sessões de máquinas que sumiram sem fechar a sessão. Encerre-as no painel (**Sessões ativas → Encerrar**): na próxima limpeza elas serão apagadas.

Contando os backups (seção 6.4) e o intervalo entre as limpezas mensais, um registro some de vez em até **prazo + 2 meses**. Informe esse prazo total à biblioteca e ao Encarregado de Dados.

### 6.3 Aluno que pede para ver ou apagar os dados dele

A LGPD dá ao aluno o direito de saber quais dados o sistema tem sobre ele e de pedir que sejam apagados.

**Para mostrar os dados:** Painel → **Histórico** → busque pelo prontuário → **clique no prontuário** do aluno na tabela → exporte em **PDF**. Clicar no prontuário filtra pelo número exato (a página mostra "Só o aluno de prontuário ..."), então o arquivo não leva sessões de outro aluno cujo prontuário apenas *contém* o mesmo número, como a busca faria. Não use nenhum outro filtro (datas, curso, máquina): assim o PDF sai com o título "Dados guardados sobre um aluno" e explica que dados o sistema guarda, para quê e por quanto tempo, como pede a LGPD. Entregue o arquivo só ao aluno, em até 15 dias do pedido.

**Para apagar**, no servidor (primeiro veja o que será apagado):

```bat
cd C:\controle-biblioteca\gerenciador
python apagar_aluno.py SP123456
python apagar_aluno.py SP123456 --confirmar
```

Apaga o cadastro e todas as sessões do aluno, e reescreve o arquivo do banco para os dados não ficarem no disco. Se o aluno voltar a usar os computadores, ele é cadastrado de novo no próximo login. Os backups ainda têm os dados por até 30 dias (seção 6.4). A exclusão fica registrada em Painel → **Auditoria**, com data, hora e a conta do Windows que rodou o script, mas sem o prontuário (a auditoria não guarda dados de alunos). Por isso, anote em outro lugar a data do pedido e de quem ele veio, caso precise comprovar.

### 6.4 Backups

Os backups também contêm dados pessoais, mas se renovam sozinhos: só os 30 mais recentes são mantidos. Assim, um dado apagado (pela limpeza ou a pedido do aluno) ainda existe nos backups por até 30 dias.

**Cópias dos backups fora do servidor** (outra máquina, drive institucional) **não** se renovam sozinhas. Apague as que tiverem mais de 30 dias, senão os dados continuam guardados depois do prazo.

---

## 7. Uso no dia a dia

| Situação | O que fazer |
|---|---|
| Aluno esqueceu de sair | Painel → **Sessões ativas** → **Encerrar** |
| Máquina nova na biblioteca | Instalar o cliente (seção 3). Ela aparece sozinha no painel no primeiro login |
| Máquina com defeito ou fora de uso | Painel → **Máquinas** → **Desativar**. Ela passa a recusar logins |
| Relatório do mês | Painel → **Histórico** → filtrar as datas → **CSV**, **XLSX** ou **PDF** |
| Administrador quer trocar a senha | No painel: **Trocar senha**, no canto superior direito |
| Administrador esqueceu a senha | A CTI, no servidor: `python criar_admin.py usuario` |
| Alguém saiu da biblioteca ou não usa mais o painel | A CTI, no servidor: `python remover_admin.py usuario` (seção 2.3) |
| Aluno pede para ver ou apagar os dados dele | Seção 6.3 |
| Saber quem exportou um relatório ou encerrou uma sessão | Painel → **Auditoria** |
| Aviso vermelho na Auditoria sobre a limpeza | A tarefa agendada da limpeza não está rodando. A CTI confere no Agendador de Tarefas (seção 6.2) |
| Cliente mostra "configuração incorreta" | O token do `config.ini` não bate com o do servidor. Os registros ficam guardados na máquina até a correção |
| Atualizar o servidor (versão nova do sistema ou falha de segurança numa biblioteca) | Seção 7.1 |

### 7.1 Atualizar o servidor

Toda semana, o GitHub confere se alguma biblioteca usada pelo servidor (Flask, waitress, openpyxl, reportlab) tem falha de segurança conhecida. Se a verificação **Testes** ficar vermelha na parte **vulnerabilidades**, atualize. Para pegar uma versão nova do sistema, o caminho é o mesmo. Num terminal aberto com **Executar como administrador**:

```bat
cd C:\controle-biblioteca
git pull
cd gerenciador
python -m pip install --upgrade -r requirements.txt
```

Depois reinicie o servidor (Agendador de Tarefas → a tarefa da seção 2.5 → **Finalizar** e **Executar**). As máquinas da biblioteca guardam os registros enquanto o servidor está parado e enviam sozinhas quando ele volta.

---

## 8. Problemas comuns

| Sintoma | Causa provável |
|---|---|
| Cliente mostra "N registro(s) aguardando o servidor" | Servidor desligado ou rede fora. Os registros são enviados sozinhos quando voltar |
| Painel não abre de outro computador | Firewall (2.6) ou servidor rodando com `run.py` em vez de `servir.py` |
| Sessão ficou "em uso" depois de a máquina desligar | Normal: ela é fechada quando o cliente abrir de novo naquela máquina |
| "O controle de uso já está aberto neste computador" | Já existe um cliente rodando. Procure "Controle de uso" na barra de tarefas |
| O que aconteceu numa máquina | Ver `cliente.log` na pasta do cliente |
