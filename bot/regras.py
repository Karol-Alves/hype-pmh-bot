"""Regras puras (sem Discord nem Google), faceis de testar."""
import re
import unicodedata
from datetime import timedelta

PATENTES = ["Coronel", "Ten. Coronel", "Major", "Capitão", "1º Tenente", "2º Tenente",
            "Aspirante", "Subtenente", "1º Sargento", "2º Sargento", "3º Sargento",
            "Cabo", "Soldado", "Aluno"]
UNIDADES_REGISTRO = ["RPM", "TOR", "GRR", "GAT", "PENAL"]
# nome que aparece no menu do registro -> texto da unidade na planilha (o menu da planilha usa "PEN")
UNIDADE_PLANILHA = {"PENAL": "PEN"}
# cargos do Discord que valem para a unidade (tenta na ordem)
CARGOS_UNIDADE = {"PENAL": ["PENAL", "PEN"], "PEN": ["PENAL", "PEN"]}
SUBDIVISAO_DE = {"COTH": "TOR"}   # GAT agora e unidade propria (cargo GAT)
PARTICULAS = {"de", "da", "do", "das", "dos", "di", "e"}

# Blocos da aba Policia. Os dois primeiros sao fixos (oficiais; comandantes e sargentos);
# os de unidade sao reconhecidos pelo conteudo (RPM, PEN, TOR, GRR, GAT...).
BLOCO_OFICIAIS, BLOCO_SARGENTOS = "OFICIAIS", "SARGENTOS"
# unidade sem bloco proprio na planilha cai no bloco da unidade mae
BLOCO_RESERVA = {"COTH": "TOR", "GAT": "RPM", "PEN": "RPM"}
CURSOS_BASICOS = 4   # as 4 primeiras colunas de cursos (A.B, A.C, M.D, P.N)


def unidade_base(unidade):
    """'(C) GAT' -> 'GAT'; '(R) PEN' -> 'PEN'."""
    return re.sub(r"^\s*\([A-Z]\)\s*", "", str(unidade or "")).strip()


def eh_comandante(unidade):
    return str(unidade or "").strip().startswith("(C)")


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
    """Bloco da aba Policia onde a linha deve ficar (mesma regra do Apps Script):
    Coronel..Capitao -> oficiais; Tenentes..Sargentos e qualquer comandante (C) -> bloco de cima;
    o resto vai para o bloco da propria unidade."""
    i = PATENTES.index(patente)
    if i <= 3:
        return BLOCO_OFICIAIS
    if i <= 10 or eh_comandante(unidade):
        return BLOCO_SARGENTOS
    return unidade_base(unidade)


def proxima_patente(patente):
    """Promocao segue a hierarquia: so sobe um degrau (Soldado -> Cabo -> 3o Sargento ...)."""
    i = PATENTES.index(patente)
    return PATENTES[i - 1] if i > 0 else None


def patente_abaixo(patente):
    """Rebaixamento: desce um degrau (Cabo -> Soldado). Aluno nao tem para onde descer."""
    i = PATENTES.index(patente)
    return PATENTES[i + 1] if i + 1 < len(PATENTES) else None


def identificar_blocos(linhas, primeira_linha=7):
    """linhas = [[id, _, nome, _, patente, _, unidade], ...] a partir da linha 7.
    Devolve {chave: (inicio, fim)}: o 1o bloco e OFICIAIS, o 2o SARGENTOS e os demais
    levam o nome da unidade mais comum dentro deles."""
    nomes = [(r[2] if len(r) > 2 else "") for r in linhas]
    res = {}
    for k, (ini, fim) in enumerate(localizar_blocos(nomes, primeira_linha)):
        if k == 0:
            chave = BLOCO_OFICIAIS
        elif k == 1:
            chave = BLOCO_SARGENTOS
        else:
            cont = {}
            for r in linhas[ini - primeira_linha:fim - primeira_linha + 1]:
                u = unidade_base(r[6] if len(r) > 6 else "")
                if u:
                    cont[u] = cont.get(u, 0) + 1
            if not cont:
                continue
            chave = max(cont, key=cont.get)
        res.setdefault(chave, (ini, fim))
    return res


def bloco_destino(blocos, chave):
    """Bloco que existe na planilha para a chave (usa a unidade mae se a unidade nao tem bloco)."""
    if chave in blocos:
        return blocos[chave]
    reserva = BLOCO_RESERVA.get(chave)
    if reserva in blocos:
        return blocos[reserva]
    return None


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


# ---------------- apreensoes ----------------
def semana_de(momento):
    """(inicio, fim) da semana (segunda 00:00 ate a segunda seguinte) que contem `momento`."""
    ini = (momento - timedelta(days=momento.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return ini, ini + timedelta(days=7)


def ranking_por_unidade(registros):
    """registros = [{'protocolo','id','nome','unidade'}...].
    Devolve {unidade: [(nome, id, qtd), ...]} do maior para o menor; cada apreensao conta 1 por oficial."""
    vistos, cont, nomes = set(), {}, {}
    for r in registros:
        chave = (str(r["protocolo"]), str(r["id"]))
        if chave in vistos:
            continue
        vistos.add(chave)
        u = unidade_base(r["unidade"]) or "Sem unidade"
        cont.setdefault(u, {})
        cont[u][str(r["id"])] = cont[u].get(str(r["id"]), 0) + 1
        nomes[str(r["id"])] = r["nome"]
    return {u: sorted(((nomes[i], i, q) for i, q in d.items()), key=lambda x: (-x[2], x[0].lower()))
            for u, d in sorted(cont.items())}


# ---------------- ordenacao dentro de um bloco (mesma regra do Apps Script) ----------------
ORDEM_UNIDADES = ["Comando-Geral", "Sub. Comando-Geral", "Alto Comando", "PMH", "GIP", "RH", "RPM", "PEN",
                  "TOR", "COTH", "GRR", "GAT", "GTM"]


def _data_chave(txt, hoje=None):
    """Data de entrada -> (ano, mes, dia). Aceita data da planilha (numero serial), 'dd/mm/aaaa' e 'dd/mm'.
    Sem ano: usa o ano atual (ou o anterior, se o mes ainda nao chegou). Sem data: vai para o fim."""
    from datetime import datetime as _dt
    hoje = hoje or _dt.now()
    if isinstance(txt, (int, float)) and not isinstance(txt, bool) and txt > 1000:
        d = _dt(1899, 12, 30) + timedelta(days=float(txt))
        return (d.year, d.month, d.day)
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", str(txt or ""))
    if not m:
        return (9999, 99, 99)
    dia, mes = int(m.group(1)), int(m.group(2))
    if m.group(3):
        ano = int(m.group(3))
        ano += 2000 if ano < 100 else 0
    else:
        ano = hoje.year if mes <= hoje.month else hoje.year - 1
    return (ano, mes, dia)


def chave_ordem(patente_txt, unidade, cursos_marcados, data_txt, nome):
    """1) comandante (C) / responsavel (R) primeiro  2) patente  3) unidade  4) mais cursos + GIP/RH  5) entrou antes  6) nome."""
    pat = normalizar_patente(patente_txt)
    i_pat = PATENTES.index(pat) if pat else 99
    base = unidade_base(unidade)
    i_uni = ORDEM_UNIDADES.index(base) if base in ORDEM_UNIDADES else 99
    # oficiais (Coronel..Capitao) seguem so a patente; abaixo disso o comandante (C) / responsavel (R) vem antes
    if i_pat <= 3:
        grupo = 0
    else:
        grupo = 1 if re.match(r"\s*\([CR]\)", str(unidade or "")) else 2
    return (grupo, i_pat, i_uni, -int(cursos_marcados), _data_chave(data_txt), str(nome).lower())


# ---------------- ficha / requisitos de promocao (texto do Comando RPM) ----------------
NOMES_CURSOS = ["A.B", "A.C", "M.D", "P.N", "APH", "G.C", "CPO"]   # CPO = Curso de Postura Operacional
REQUISITOS = {
    "Aluno": "**Aluno → Soldado:** 15 apreensões registradas e 1 semana de PM.",
    "Soldado": "**Soldado → Cabo:** 30 apreensões registradas, 2 semanas de PM e 5 mentorias realizadas.",
    "Cabo": ("**Cabo → Sargento:** 4 semanas de PM e cumprir as funções (limpeza do baú, organização das "
             "barcas e liderança dos praças)."),
}
REQUISITO_SARGENTO = ("**Sargento ou superior:** indicação direta do Comando, fazer parte da GIP ou do RH, "
                      "orientar os registros de apreensões e acompanhar os cabos.")


def requisito_proxima(patente):
    return REQUISITOS.get(patente, REQUISITO_SARGENTO)


# criterios conferidos pelo bot no pedido de promocao: (apreensoes, dias de PM, mentorias, observacao p/ o RH)
CRITERIOS = {
    "Aluno": (15, 7, 0, None),
    "Soldado": (30, 14, 5, None),
    "Cabo": (0, 28, 0, "Confirmar se cumpre as funções (limpeza do baú, organização das barcas e liderança dos praças)."),
}


def conferir_criterios(patente, apreensoes, dias):
    """(ok, linhas). Linhas: uma por criterio, com ✅ ou ❌ e o que falta."""
    if patente not in CRITERIOS:
        return False, ["❌ Acima de Cabo a promoção é por indicação do Comando."]
    min_ap, min_dias, _, _ = CRITERIOS[patente]
    linhas, ok = [], True
    if min_ap:
        bate = apreensoes >= min_ap
        ok &= bate
        linhas.append(f"{'✅' if bate else '❌'} Apreensões: {apreensoes} de {min_ap}"
                      + ("" if bate else f" (faltam {min_ap - apreensoes})"))
    bate = dias >= min_dias
    ok &= bate
    semanas = min_dias // 7
    linhas.append(f"{'✅' if bate else '❌'} Tempo de PM: {dias} dia(s) de {min_dias} ({semanas} semana"
                  f"{'s' if semanas > 1 else ''})" + ("" if bate else f" (faltam {min_dias - dias})"))
    return ok, linhas
