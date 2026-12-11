# Bot da Polícia Militar Hype

Registro com aprovação, exoneração, advertências, ausências avaliadas pelo RH, promoções pela hierarquia
e apreensões com ranking semanal por unidade, tudo gravando direto na planilha
"Quadro de Oficiais ... 2027 - Filter" (aba `Policia`).

> ⚠️ Nada aqui roda sozinho: o bot só age no Discord depois que você iniciar o processo.
> Teste primeiro em um servidor de teste.

## Comandos
Digite `/ajuda` no Discord para ver tudo explicado. Resumo:

| Comando | Quem usa | O que faz |
|---|---|---|
| botão **Registrar-se** (painel) | qualquer pessoa | nome e ID → escolhe patente e unidade → RH aprova → postado no #registro para todos + linha no bloco certo + cargos + apelido `ID \| Nome` + aviso no privado |
| `/ajuda` | todos | explica cada comando |
| `/minha_ficha` | todos | patente, unidade, status, cursos, apreensões e o que falta para a próxima patente |
| `/apreensao foto [oficial2..4]` | todos | anexa o print; escolhe os artigos em menus com o código penal inteiro (pena e multa de cada um, código em `bot/codigo_penal.py`); preenche infrator, ID e descrição; posta o boletim no #registro-apreensão com pena e multa somadas antes da foto |
| botão **Pedir ausência** (aviso do `/texto-ausencia`) ou `/ausencia dias motivo` | cargo Polícia | pedido de 1 a 21 dias; o RH valida, a planilha fica `AUSÊNCIA` e a ausência é postada no #registrar-ausência para todos; volta a `ATIVO` sozinha |
| botão **Solicitar promoção** (painel) | Aluno, Soldado e Cabo | o bot confere sozinho: apreensões em que a pessoa foi marcada no #registro-apreensão, dias desde que entrou no servidor e cursos básicos. Não bateu: recusa na hora e diz o que falta. Bateu: vai para aprovação (mentorias e funções o RH confirma) |
| `/painel_promocao` | RH / Alto Comando | posta o botão de pedir promoção (apaga o painel antigo) |
| `/promocao pessoa autorizado_por motivo` | Comando, RH, Alto Comando | RH e Alto Comando promovem na hora; Comando de unidade manda para o RH aprovar; (sem aprovação), sobe um degrau, exige os 4 cursos básicos |
| `/rebaixar pessoa motivo` | Comando pede; RH / Alto Comando rebaixam | desce uma patente. RH / Alto Comando: vale na hora. Comando: vira pedido no canal de aprovações. Troca o cargo, move a linha de bloco se precisar, publica no #rebaixamento e avisa no privado (aba `Bot_Rebaixamentos`) |
| `/advertencia pessoa nivel motivo` | RH / Alto Comando | Verbal registra; P1/P2 marcam a caixa e dão o cargo Punição 1/2 (nunca retirado); P3 abre pedido de exoneração |
| `/curso` | instrutores (cargo GIP), RH, Alto Comando | escolhe os cursos aplicados (A.B, A.C, M.D, P.N, APH, G.C e CPO — Curso de Postura Operacional) e abre um painel; os alunos clicam em **Participei**; **Finalizar curso** marca os cursos na planilha de todos (aba `Bot_Cursos` guarda o histórico) |
| `/exoneracao pessoa motivo tem_bl [duracao]` | RH / Alto Comando | confirma, tira da planilha, expulsa ou bane por um tempo |
| `/ranking_apreensoes` | RH / Alto Comando | ranking da semana por unidade |
| `/alerta_cursos [pessoa] [prazo]` | RH / Alto Comando | lê na planilha quem está sem algum dos 4 cursos básicos (A.B, A.C, M.D, P.N), mostra a lista para confirmar e manda no privado de cada um um alerta urgente dizendo quais faltam e que pode ser exonerado; no fim diz quem estava com a DM fechada ou não foi achado no Discord |
| `/aprovador` | RH / Alto Comando | libera alguém para aprovar pedidos |
| `/texto-apreensao`, `/texto-registro`, `/texto-ausencia`, `/texto-promocao`, `/texto-curso`, `/texto-advertencia`, `/texto-exoneracao`, `/texto-rebaixamento`, `/texto-aprovacoes` | RH / Alto Comando | posta no canal um aviso curto de como usar aquele canal (apaga o aviso antigo) |
| botão **Atualizar dados** (no painel de registro) | registrados | troca nome, ID e/ou unidade; vai para o RH aprovar; atualiza planilha (muda de bloco se precisar), apelido e cargo de unidade |
| `/atualizar_dados` | Comando, RH e Alto Comando | troca a unidade de vários policiais de uma vez (ex.: TOR → PENAL) ou nome/ID de um; vale na hora (planilha, apelido, cargo de unidade, histórico), posta o resumo no #registro e avisa cada um no privado |
| `/painel_registro` | RH / Alto Comando | posta o botão de registro |
| `/configurar_teste` | admin do servidor de teste | cria os cargos e canais que faltam no servidor de teste |

Toda recusa pede um **motivo**, que aparece no pedido e vai para a pessoa no privado.

## Servidor de teste (ex.: "palmeiras")
O bot funciona em qualquer servidor em que estiver. **Fora do servidor da PM (`GUILD_ID`) ele grava só na aba
`Teste - Policia`** (cópia da Policia, criada sozinha) e nas abas `Teste_Bot_...`. A planilha real não muda.
1. Convide o PMH Bot para o servidor de teste (dê a ele permissão de administrador lá, é só teste).
2. Rode `/configurar_teste`: ele cria os cargos (Alto Comando, RH, patentes, unidades, Polícia) e os canais
   (registro, aprovacoes-bot, exoneracoes, advertencias, promocoes, registro-apreensao, logs-ausencia),
   te dá o cargo Alto Comando e posta o painel de registro.
3. Teste à vontade. Para recomeçar do zero, apague a aba `Teste - Policia`: ela é recriada no próximo deploy.

## Planilha: caixas de seleção
As caixas da aba Policia usam valores de **texto** (`VERDADEIRO` / `FALSO`). O bot lê o valor da própria caixa
e grava o mesmo texto; gravar `TRUE/FALSE` deixava a célula inválida e quebrava a ordenação da aba Página7.

Rotinas automáticas: desbanimento (5 min), fim de ausência (15 min), conferência diária do cargo Polícia x planilha
(só relatório) e ranking de apreensões toda segunda às 00:05.

Os canais podem ser configurados pelo **ID ou pelo nome** (`CHANNEL_APROVACAO_ID=aprovacoes-bot`).

## Passo a passo
1. **Discord Developer Portal**: crie o app e o bot, copie o token, ative *Server Members Intent*.
   Convide com os escopos `bot` e `applications.commands` e as permissões *Manage Roles, Manage Nicknames,
   Kick Members, Ban Members, Send Messages, Embed Links*. O cargo do bot deve ficar **acima** dos cargos que ele dá/remove.
2. **Google**: ative a Google Sheets API, crie uma *conta de serviço*, baixe a chave JSON e
   compartilhe a planilha com o e-mail dela (Editor). Cole o conteúdo do JSON em `GOOGLE_CREDENTIALS_JSON` (ou o base64 em `GOOGLE_CREDENTIALS_B64`).
3. **Deploy (Railway)**: *New Project → Deploy from GitHub repo*. Em *Variables* coloque as do `.env.example`
   (token, IDs de servidor/canais — `CHANNEL_AUSENCIAS_LOG_ID` e `CHANNEL_CONFERENCIA_ID` são opcionais — `SHEET_ID`, `GOOGLE_CREDENTIALS_B64`). Tipo de serviço: worker (usa o `Procfile`).
   No Render, use o `render.yaml` (Background Worker).
4. **Ordenação**: escritas por API não disparam o `onEdit` da planilha. O bot já insere a linha no bloco certo;
   para reordenar por cursos/unidade, crie no Apps Script um gatilho por tempo (a cada 5–10 min) para `ordenarAgora`.
5. Primeira execução em **servidor de teste**, com uma cópia da planilha (`SHEET_ID` da cópia).

## Deploy automático (Railway)
1. No Railway, **New Project → Deploy from GitHub repo → hype-police-bot**, branch `main`.
2. Em *Settings → Deploy*, deixe **Automatic Deployments** ligado: cada merge na `main` republica o bot.
3. Variáveis ficam só no Railway (*Variables*), nunca no código.

## Fluxo de trabalho
- Cada fase nova é desenvolvida pela Claude em uma **branch** (`fase-2-advertencia`, ...) com um **pull request**.
- Você revisa e dá o merge na `main`; só então o Railway publica.
- Nada vai ao ar sem a sua aprovação.

## Status
- ✅ Testes automatizados com dublês (rodam no GitHub Actions). ⚠️ Teste real com Discord e Google ainda pendente.
- ✅ Colunas atualizadas para o layout de dez/2026 (ID na C, Nome na E, Patente na G, Unidade na I...).
- ✅ Blocos achados pelo conteúdo (Oficiais, Comandantes/Sargentos, RPM, PEN, TOR, GRR, GAT).
- ⚠️ Decisão pendente: dar/tirar os cargos *Punição 1* e *Punição 2* no Discord junto com P1/P2.

## Desenvolvimento
```
python -m unittest discover -s tests -t .
```
Os testes (`tests/`) não precisam de internet nem de pacotes do Discord/Google: usam dublês (`tests/fakes.py`).
Cobrem as regras, a escrita na planilha (blocos, linhas, abas auxiliares) e os fluxos do bot
(registro, aprovação, exoneração, P3, ausência, desbanimento, conferência). Rodam sozinhos no GitHub Actions a cada push.
Eles **não** substituem um teste real com o Discord e o Google: a API de verdade pode se comportar diferente dos dublês.
