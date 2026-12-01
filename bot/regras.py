"""Regras puras (sem Discord nem Google), faceis de testar."""
import re
import unicodedata
from datetime import timedelta

PATENTES = ["Coronel", "Ten. Coronel", "Major", "Capitão", "1º Tenente", "2º Tenente",
            "Aspirante", "Subtenente", "1º Sargento", "2º Sargento", "3º Sargento",
            "Cabo", "Soldado", "Aluno"]
UNIDADES_REGISTRO = ["RPM", "TOR", "GRR", "GAT", "COTH"]
SUBDIVISAO_DE = {"GAT": "RPM", "COTH": "TOR"}
PARTICULAS = {"de", "da", "do", "das", "dos", "di", "e"}

# Blocos da aba Policia, na ordem em que aparecem
BLOCO_OFICIAIS, BLOCO_SARGENTOS, BLOCO_RPM, BLOCO_TOR, BLOCO_GRR = range(5)
_BLOCO_UNIDADE = {"RPM": BLOCO_RPM, "TOR": BLOCO_TOR, "GRR": BLOCO_GRR}


def validar_nome(texto):
    """Retorna (nome_normalizado, erro)."""
    nome = " ".join((texto or "").split())
    partes = nome.split(" ")
    if len(partes) < 2:
        return None, "Informe nome **e sobrenome** (ex.: Lucas Alves)."
    for p in partes:
        if p.lower() in PARTICULAS and p != partes[0]:
            continue
        if not p[0].isalpha() or not p[0].isupper():
            return None, f"Cada parte do nome começa com letra maiúscula (corrija: \"{p}\")."
    if not all(re.fullmatch(r"[A-Za-zÀ-ÿ'’\-]+", p) for p in partes):
        return None, "O nome só pode ter letras (sem números ou símbolos)."
    return nome, None


def validar_id(texto):
    t = (texto or "").strip()
    if not re.fullmatch(r"\d{1,7}", t):
        return None, "O ID deve conter apenas números."
    return str(int(t)), None


def id_do_apelido(apelido):
    """'4065 | Lucas Alves' -> '4065'."""
    m = re.match(r"\s*(\d{1,7})\s*\|", apelido or "")
    return m.group(1) if m else None


def apelido(id_, nome):
    return f"{id_} | {nome}"[:32]


def normalizar_patente(s):
    """Reduz 'Cabo', '︿ | Cabo', '3º | Sargento' a um nome de PATENTES (ou None)."""
    t = unicodedata.normalize("NFC", str(s or ""))
    t = re.sub(r"\s+", " ", t.replace("|", " ")).strip()
    melhor = None
    for p in PATENTES:
        base = p.replace("º ", "º ")
        cand = {base, base.replace("º ", "º | ")}
        if any(t.endswith(c.replace("|", "").strip()) or t.replace(" ", "").endswith(c.replace("|", "").replace(" ", "")) for c in cand):
            if melhor is None or len(p) > len(melhor):
                melhor = p
    return melhor


def parse_duracao(texto):
    """'7 D', '7 dias', '2 m', '2 meses' -> (timedelta, rotulo) ou (None, erro)."""
    m = re.fullmatch(r"\s*(\d{1,4})\s*([a-zçê]+)\s*", (texto or "").lower())
    if not m:
        return None, "Duração inválida. Use por exemplo `7 D` (dias) ou `2 M` (meses)."
    n, u = int(m.group(1)), m.group(2)
    if n <= 0:
        return None, "A duração precisa ser maior que zero."
    if u in ("d", "dia", "dias"):
        dias, rot = n, f"{n} dia(s)"
    elif u in ("m", "mes", "mês", "meses"):
        dias, rot = n * 30, f"{n} mês(es)"
    else:
        return None, "Use `D` para dias ou `M` para meses (ex.: `7 D`, `2 M`)."
    if dias > 3650:
        return None, "Duração longa demais."
    return timedelta(days=dias), rot


def grupo_bloco(patente, unidade):
    """Bloco da aba Policia onde a linha deve ficar (mesma regra do Apps Script)."""
    i = PATENTES.index(patente)
    if i <= 3:
        return BLOCO_OFICIAIS
    if i <= 10:
        return BLOCO_SARGENTOS
    mae = SUBDIVISAO_DE.get(unidade, unidade)
    return _BLOCO_UNIDADE.get(mae)


def localizar_blocos(nomes, primeira_linha=7):
    """nomes = valores da coluna D a partir da linha 7.
    Retorna lista de (linha_inicio, linha_fim), 1-based, de linhas consecutivas preenchidas."""
    blocos, ini = [], None
    for k, v in enumerate(list(nomes) + [""]):
        linha = primeira_linha + k
        if str(v).strip():
            if ini is None:
                ini = linha
        elif ini is not None:
            blocos.append((ini, linha - 1))
            ini = None
    return blocos


def comparar_ids(ids_discord, ids_planilha):
    """Conferencia diaria: (so_no_discord, so_na_planilha)."""
    d, p = set(ids_discord), set(ids_planilha)
    return sorted(d - p, key=int), sorted(p - d, key=int)


NIVEIS_ADVERTENCIA = ["Verbal", "P1", "P2", "P3"]
