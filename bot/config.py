import base64
import json
import os


def _int(nome):
    v = os.getenv(nome, "").strip()
    return int(v) if v else None


def _canal(nome, padrao=None):
    """Canal pelo ID (so numeros) ou pelo nome (ex.: 'aprovacoes-bot'). Vazio -> padrao."""
    v = os.getenv(nome, "").strip()
    if not v:
        return padrao
    return int(v) if v.isdigit() else v


TOKEN = os.getenv("DISCORD_TOKEN", "")
GUILD_ID = _int("GUILD_ID")
# cada canal aceita o ID ou o nome do canal
CH_REGISTRO = _canal("CHANNEL_REGISTRO_ID")
CH_APROVACAO = _canal("CHANNEL_APROVACAO_ID")
CH_EXONERACOES = _canal("CHANNEL_EXONERACOES_ID")
CH_AUSENCIAS = _canal("CHANNEL_AUSENCIAS_LOG_ID")      # opcional (padrao: canal de aprovacao)
CH_REGISTRAR_AUSENCIA = _canal("CHANNEL_REGISTRAR_AUSENCIA_ID")  # onde todos veem as ausencias validadas
CH_CONFERENCIA = _canal("CHANNEL_CONFERENCIA_ID", 1579352056811098232)  # canal so da conferencia diaria
CH_APREENSOES = _canal("CHANNEL_APREENSOES_ID")        # opcional: onde o bot reposta a foto da apreensao
CH_RANKING = _canal("CHANNEL_RANKING_ID", 1580240811478622319)  # canal do ranking semanal de apreensoes
CH_ADVERTENCIAS = _canal("CHANNEL_ADVERTENCIAS_ID", "advertencias")   # onde o bot posta as advertencias
CH_PROMOCOES = _canal("CHANNEL_PROMOCOES_ID", "promocoes")            # onde o bot publica as promocoes aprovadas
CH_TICKETS_LOG = _canal("CHANNEL_TICKETS_LOG_ID")    # onde fica o historico dos tickets fechados
# Ler o texto das mensagens (histórico dos tickets). Precisa ligar "Message Content Intent" no Discord Developer
# Portal ANTES de colocar LER_MENSAGENS=1 no Railway, senão o bot não conecta.
LER_MENSAGENS = os.getenv("LER_MENSAGENS", "").strip().lower() in ("1", "true", "sim")
CH_PEDIDOS_PROMOCAO = _canal("CHANNEL_PEDIDOS_PROMOCAO_ID", 1467623342658949212)  # pedidos de promoção (separado)
SHEET_ID = os.getenv("SHEET_ID", "")
# Servidor de teste (ex.: "palmeiras"): qualquer servidor que NAO seja o GUILD_ID usa a aba de teste,
# uma copia da Policia criada sozinha, e abas auxiliares com o prefixo abaixo. A planilha real nao e tocada.
ABA_TESTE = os.getenv("ABA_TESTE", "Teste - Policia")
PREFIXO_TESTE = os.getenv("PREFIXO_TESTE", "Teste_")
# nomes padrao dos canais (usados no servidor de teste, e no principal quando a variavel do canal esta vazia)
NOMES_CANAIS = {
    "registro": "registro", "aprovacao": "aprovacoes-bot", "exoneracoes": "exoneracoes",
    "ausencias": "logs-ausencia", "ausencias_publico": "registrar-ausencia", "conferencia": "aprovacoes-bot", "apreensoes": "registro-apreensao",
    "ranking": "registro-apreensao", "advertencias": "advertencias", "promocoes": "promocoes",
    "rebaixamentos": "rebaixamento", "tickets_log": "logs-tickets", "pedidos_promocao": "pedidos-promocao",
}
APPROVER_ROLE_NAMES = [n.strip().lower() for n in
                       os.getenv("APPROVER_ROLE_NAMES", "Alto Comando,RH,Comando RH").split(",") if n.strip()]
POLICIA_ROLE_NAME = os.getenv("POLICIA_ROLE_NAME", "Polícia")
# quem pode PEDIR promocao alem de Alto Comando / RH (cargos cujo nome comeca assim, ex.: "Comando - GAT")
PROMOTER_ROLE_PREFIX = os.getenv("PROMOTER_ROLE_PREFIX", "comando").strip().lower()


def email_robo():
    try:
        return credenciais_google().get("client_email", "")
    except RuntimeError:
        return ""


def _limpar_json(texto):
    t = (texto or "").strip().strip("`").strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
        t = t[1:-1].strip()
    return t


def credenciais_google():
    """Le a chave da conta de servico. Aceita o JSON colado (com ou sem espacos/aspas em volta)
    ou o base64 dele. Nunca mostra o conteudo da chave em erro."""
    b64 = _limpar_json(os.getenv("GOOGLE_CREDENTIALS_B64", ""))
    bruto = _limpar_json(os.getenv("GOOGLE_CREDENTIALS_JSON", ""))
    if b64:
        return json.loads(base64.b64decode(b64))
    if not bruto:
        raise RuntimeError("GOOGLE_CREDENTIALS_JSON está vazia no Railway. Cole o conteúdo inteiro do arquivo .json.")
    if not bruto.startswith("{"):
        try:  # talvez tenham colado o base64 no lugar do JSON
            return json.loads(base64.b64decode(bruto, validate=True))
        except Exception:  # noqa
            raise RuntimeError("GOOGLE_CREDENTIALS_JSON não começa com '{' (tamanho %d). Cole o conteúdo do "
                               "arquivo .json (abra no Bloco de Notas, Ctrl+A, Ctrl+C), não o nome do arquivo."
                               % len(bruto)) from None
    try:
        return json.loads(bruto)
    except json.JSONDecodeError as e:
        raise RuntimeError("GOOGLE_CREDENTIALS_JSON está incompleta ou cortada (tamanho %d, erro na posição %d). "
                           "Cole de novo o arquivo inteiro." % (len(bruto), e.pos)) from None
