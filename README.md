# Bot da Polícia Militar Hype

Fase 1: **registro** (formulário, validação, aprovação RH/Alto Comando) e **/exoneracao**
(com ou sem BL), gravando direto na planilha. Especificação completa no documento do projeto.

> ⚠️ Nada aqui roda sozinho: o bot só age no Discord depois que você iniciar o processo
> (passo 5). Teste primeiro em um servidor de teste.

## Comandos
| Comando | Quem usa | O que faz |
|---|---|---|
| botão **Registrar-se** (painel) | qualquer pessoa | formulário → validação → aprovação |
| `/painel_registro` | Alto Comando / RH | posta o botão no canal atual |
| `/exoneracao pessoa motivo tem_bl [duracao]` | Alto Comando / RH | pede confirmação; sem BL expulsa, com BL bane (`7 D`, `2 M`); remove da planilha e grava na aba Exoneração |

| `/advertencia pessoa nivel motivo` | Alto Comando / RH | Verbal: só registra (aba `Bot_Advertencias`). P1/P2: marca o checkbox. **P3: só abre um pedido de exoneração**, executado apenas com aprovação humana |
| `/ausencia tempo motivo` | qualquer policial | marca AUSENTE na planilha (protocolo na aba `Bot_Ausencias`) e volta para ATIVO sozinho no fim do prazo |

Rotinas automáticas: desbanimento (5 min), fim de ausência (15 min) e **conferência diária** do cargo Polícia x planilha
(só relatório, não altera nada; roda também uma vez ao ligar o bot).

Desbanimento automático a cada 5 min (aba `Bot_Bans`). Aprovadores extras por ID: aba `Bot_Config`
(coluna A = `registro`, `exoneracao` ou `todas`; coluna B = ID do Discord).

## Passo a passo
1. **Discord Developer Portal**: crie o app e o bot, copie o token, ative *Server Members Intent*.
   Convide com os escopos `bot` e `applications.commands` e as permissões *Manage Roles, Manage Nicknames,
   Kick Members, Ban Members, Send Messages, Embed Links*. O cargo do bot deve ficar **acima** dos cargos que ele dá/remove.
2. **Google**: ative a Google Sheets API, crie uma *conta de serviço*, baixe a chave JSON e
   compartilhe a planilha com o e-mail dela (Editor). Converta a chave: `base64 -w0 chave.json`.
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
- ✅ Regras puras testadas (`bot/regras.py`).
- ✅ Testes automatizados com dublês (rodam no GitHub Actions). ⚠️ Teste real com Discord e Google Sheets ainda pendente.
- ⚠️ Aba *Exoneração*: colunas detectadas pelo cabeçalho; confirmar no primeiro teste.
- ✅ Fase 2 escrita (branch `fase-2-advertencia-ausencias`): `/advertencia`, `/ausencia`, conferência diária. Não testada de ponta a ponta.
- 🔜 Fases seguintes: `/promocao`, `/apreensao` e ranking.

## Desenvolvimento
```
python -m unittest discover -s tests -t .
```
Os testes (`tests/`) não precisam de internet nem de pacotes do Discord/Google: usam dublês (`tests/fakes.py`).
Cobrem as regras, a escrita na planilha (blocos, linhas, abas auxiliares) e os fluxos do bot
(registro, aprovação, exoneração, P3, ausência, desbanimento, conferência). Rodam sozinhos no GitHub Actions a cada push.
Eles **não** substituem um teste real com o Discord e o Google: a API de verdade pode se comportar diferente dos dublês.
