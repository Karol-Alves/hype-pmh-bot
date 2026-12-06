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
CH_CONFERENCIA = _canal("CHANNEL_CONFERENCIA_ID")      # opcional (padrao: canal de aprovacao)
CH_APREENSOES = _canal("CHANNEL_APREENSOES_ID")        # opcional: onde o bot reposta a foto da apreensao
CH_RANKING = _canal("CHANNEL_RANKING_ID")              # opcional (padrao: canal de apreensoes)
SHEET_ID = os.getenv("SHEET_ID", "")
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


def credenciais_google():
    if os.getenv("GOOGLE_CREDENTIALS_B64"):
        return json.loads(base64.b64decode(os.environ["GOOGLE_CREDENTIALS_B64"]))
    if os.getenv("GOOGLE_CREDENTIALS_JSON"):
        return json.loads(os.environ["GOOGLE_CREDENTIALS_JSON"])
    raise RuntimeError("Defina GOOGLE_CREDENTIALS_B64 ou GOOGLE_CREDENTIALS_JSON.")
