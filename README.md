# Bot da Polícia Militar Hype

Registro com aprovação, exoneração, advertências, ausências avaliadas pelo RH, promoções pela hierarquia
e apreensões com ranking semanal por unidade, tudo gravando direto na planilha
"Quadro de Oficiais ... 2027 - Filter" (aba `Policia`).

> ⚠️ Nada aqui roda sozinho: o bot só age no Discord depois que você iniciar o processo.
> Teste primeiro em um servidor de teste.

## Comandos
| Comando | Quem usa | O que faz |
|---|---|---|
| botão **Registrar-se** (painel) | qualquer pessoa | formulário → validação → aprovação → linha no bloco certo + cargos + apelido `ID \| Nome` |
| `/painel_registro` | Alto Comando / RH | posta o botão no canal atual |
| `/exoneracao pessoa motivo tem_bl [duracao]` | Alto Comando / RH | pede confirmação; sem BL expulsa, com BL bane (`7 D`, `2 M`); remove da planilha e grava na aba Exoneração (criada se não existir) |
| `/advertencia pessoa nivel motivo` | Alto Comando / RH | Verbal: só registra (`Bot_Advertencias`). P1/P2: marca o checkbox. **P3: só abre pedido de exoneração**, executado apenas com aprovação humana |
| `/ausencia tempo motivo` | qualquer policial | vira **pedido**; o RH/Alto Comando clica em *Validar* ou *Recusar*. Só depois de validada a planilha fica `AUSÊNCIA`; volta a `ATIVO` sozinha no fim do prazo. Pedido não avaliado até o fim do prazo expira |
| `/promocao pessoa motivo` | comandantes, RH, Alto Comando | só sobe **um degrau** (Aluno → Soldado → Cabo → 3º Sargento → ...), exige os 4 cursos básicos (A.B, A.C, M.D, P.N); vai para aprovação; ao aprovar troca a patente (movendo a linha de bloco se precisar), troca o cargo e registra quem pediu e quem aprovou (`Bot_Promocoes`) |
| `/apreensao foto descricao [oficial2..4]` | qualquer policial | foto obrigatória; dá crédito a todos os oficiais citados (`Bot_Apreensoes`) |
| `/ranking_apreensoes [atual\|anterior]` | qualquer pessoa | ranking da semana separado por unidade |
| `/aprovador adicionar\|remover\|listar` | **só** cargos Alto Comando / RH | lista extra de quem pode aprovar cada função (aba `Bot_Config`, trancada para edição manual) |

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
