import base64
import json
import os


def _int(nome):
    v = os.getenv(nome, "").strip()
    return int(v) if v else None


TOKEN = os.getenv("DISCORD_TOKEN", "")
GUILD_ID = _int("GUILD_ID")
CH_REGISTRO = _int("CHANNEL_REGISTRO_ID")
CH_APROVACAO = _int("CHANNEL_APROVACAO_ID")
CH_EXONERACOES = _int("CHANNEL_EXONERACOES_ID")
CH_AUSENCIAS = _int("CHANNEL_AUSENCIAS_LOG_ID")      # opcional
CH_CONFERENCIA = _int("CHANNEL_CONFERENCIA_ID")      # opcional (padrao: canal de aprovacao)
SHEET_ID = os.getenv("SHEET_ID", "")
APPROVER_ROLE_NAMES = [n.strip().lower() for n in
                       os.getenv("APPROVER_ROLE_NAMES", "Alto Comando,RH,Comando RH").split(",") if n.strip()]
POLICIA_ROLE_NAME = os.getenv("POLICIA_ROLE_NAME", "Polícia")


def credenciais_google():
    if os.getenv("GOOGLE_CREDENTIALS_B64"):
        return json.loads(base64.b64decode(os.environ["GOOGLE_CREDENTIALS_B64"]))
    if os.getenv("GOOGLE_CREDENTIALS_JSON"):
        return json.loads(os.environ["GOOGLE_CREDENTIALS_JSON"])
    raise RuntimeError("Defina GOOGLE_CREDENTIALS_B64 ou GOOGLE_CREDENTIALS_JSON.")
