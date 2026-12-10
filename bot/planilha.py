"""Acesso a planilha. Todas as funcoes sao sincronas: chame com asyncio.to_thread."""
import re
import time
from datetime import datetime, timedelta, timezone

import gspread
from google.oauth2.service_account import Credentials

from . import regras

ESCOPOS = ["https://www.googleapis.com/auth/spreadsheets"]
PRIMEIRA_LINHA = 7
# colunas (1-based) da aba Policia (layout de dez/2026, com as colunas pretas de separacao)
C_ID, C_NOME, C_PATENTE, C_UNIDADE = 3, 5, 7, 9          # C, E, G, I
# layout com o CPO (dez/2026). Sem a coluna CPO na planilha, usar_layout(False) volta tudo uma coluna.
C_CURSOS = (17, 23)    # Q:W  (A.B, A.C, M.D, P.N, APH, G.C, CPO)
C_FUNCOES = (25, 26)   # Y:Z  (GIP, RH)
C_PUNICAO = (28, 29)   # AB:AC (P1, P2)
C_STATUS, C_DATA = 31, 33                                 # AE, AG
LARGURA = C_DATA - C_ID + 1                               # C..AG
COL_AUX = 35                                              # AI (chave temporaria da ordenacao)
STATUS_ATIVO, STATUS_AUSENCIA = "ATIVO", "AUSÊNCIA"       # textos exatos do menu de status
BR = timezone(timedelta(hours=-3))
COR_POLICE_PASS = {"red": 147 / 255, "green": 196 / 255, "blue": 125 / 255}   # verde claro do ID (#93c47d)

CAB_CONFIG = ["Função (registro/exoneracao/advertencia/promocao/ausencia/todas)", "ID do Discord",
              "Cadastrado por", "Data"]
CAB_AUSENCIAS = ["Protocolo", "ID", "Nome", "Até (ISO)", "Motivo", "Status", "Avaliado por"]
CAB_PROMOCOES = ["Data", "ID", "Nome", "Unidade", "De", "Para", "Motivo", "Solicitado por", "Aprovado por"]
CAB_APREENSOES = ["Protocolo", "Data (ISO)", "ID", "Nome", "Unidade", "Descrição", "Prova (link)", "Registrado por"]
CAB_EXONERACAO = ["Nome", "ID", "Motivo", "Data", "Exonerado por", "BL"]


def _a1(linha, col):
    return gspread.utils.rowcol_to_a1(linha, col)


def _letra(col):
    return re.sub(r"\d", "", _a1(1, col))


def usar_layout(com_cpo):
    """Com a coluna CPO (W) os cursos vao de Q a W e o resto anda uma coluna para a direita."""
    global C_CURSOS, C_FUNCOES, C_PUNICAO, C_STATUS, C_DATA, LARGURA, COL_AUX
    d = 0 if com_cpo else -1
    C_CURSOS = (17, 23 + d)
    C_FUNCOES = (25 + d, 26 + d)
    C_PUNICAO = (28 + d, 29 + d)
    C_STATUS, C_DATA = 31 + d, 33 + d
    LARGURA = C_DATA - C_ID + 1
    COL_AUX = 35 + d


def layout_tem_cpo(cabecalho):
    """Cabecalho da linha 5 da aba Policia -> True se a coluna CPO ja existe (ou se nao der para saber)."""
    nomes = [str(x).strip().upper() for x in (cabecalho or [])]
    return "CPO" in nomes or "G.C" not in nomes


def serial_data(momento):
    """Data -> numero serial do Google Planilhas (dias desde 30/12/1899)."""
    return (momento.date() - datetime(1899, 12, 30).date()).days


def _em_ausencia(r):
    """A linha crua (a partir do ID) está com status AUSÊNCIA?"""
    k = C_STATUS - C_ID
    return len(r) > k and str(r[k]).strip().upper() == STATUS_AUSENCIA


def _bool(v):
    return v is True or str(v).strip().upper() in ("TRUE", "VERDADEIRO", "1")


class Planilha:
    """aba: nome da aba principal. prefixo: prefixo das abas auxiliares (Bot_..., Exoneração).
    Para o servidor de teste: aba="Teste - Policia", prefixo="Teste_". Se a aba de teste nao existir,
    ela e criada como copia da aba `copiar_de` (a Policia de verdade nao e alterada)."""
    def __init__(self, sheet_id, info_credenciais, aba="Policia", prefixo="", copiar_de=None):
        cred = Credentials.from_service_account_info(info_credenciais, scopes=ESCOPOS)
        self.gc = gspread.authorize(cred)
        self.sh = self.gc.open_by_key(sheet_id)
        self.prefixo = prefixo
        try:
            self.ws = self.sh.worksheet(aba)
        except gspread.WorksheetNotFound:
            if not copiar_de:
                raise
            fonte = self.sh.worksheet(copiar_de)
            self.sh.batch_update({"requests": [{"duplicateSheet": {
                "sourceSheetId": fonte.id, "newSheetName": aba, "insertSheetIndex": 99}}]})
            self.ws = self.sh.worksheet(aba)
        self.conferir_layout()

    def conferir_layout(self):
        """Le o cabecalho (linha 5) e ajusta as colunas: funciona antes e depois de a coluna CPO entrar."""
        try:
            usar_layout(layout_tem_cpo(self.ws.row_values(5)))
            self._layout_em = time.monotonic()
        except Exception:  # noqa  (sem conseguir ler, fica o layout novo)
            pass

    def _layout_recente(self):
        """Confere o cabecalho de novo a cada 2 min (pega a coluna CPO entrando com o bot ligado)."""
        if hasattr(self.ws, "row_values") and time.monotonic() - getattr(self, "_layout_em", 0) > 120:
            self.conferir_layout()

    @property
    def _nome_aba(self):
        return "'%s'" % getattr(self.ws, "title", "Policia").replace("'", "''")

    # ---------- leitura ----------
    def _linhas(self, render="FORMATTED_VALUE"):
        """Linhas C..(Data) a partir da 7. Indices: 0=ID, 2=Nome, 4=Patente, 6=Unidade."""
        self._layout_recente()
        dados = self.ws.get("C%d:%s400" % (PRIMEIRA_LINHA, _letra(C_DATA)), value_render_option=render)
        return [list(r) + [""] * (LARGURA - len(r)) for r in dados]

    def buscar_por_id(self, id_):
        for k, r in enumerate(self._linhas()):
            if str(r[0]).strip() == str(id_):
                return PRIMEIRA_LINHA + k
        return None

    def buscar_por_nome(self, nome):
        alvo = nome.strip().lower()
        for k, r in enumerate(self._linhas()):
            if str(r[2]).strip().lower() == alvo:
                return PRIMEIRA_LINHA + k
        return None

    def _linha_crua(self, linha):
        self._layout_recente()
        r = self.ws.get("C%d:%s%d" % (linha, _letra(C_DATA), linha), value_render_option="UNFORMATTED_VALUE")
        r = list(r[0]) if r else []
        return r + [""] * (LARGURA - len(r))

    def ler_linha(self, linha):
        r = self._linha_crua(linha)
        cursos = [_bool(r[c - C_ID]) for c in range(C_CURSOS[0], C_CURSOS[1] + 1)]
        return {"id": str(r[0]).strip(), "nome": str(r[2]).strip(), "patente_txt": str(r[4]),
                "patente": regras.normalizar_patente(r[4]), "unidade": str(r[6]).strip(),
                "cursos": cursos, "status": str(r[C_STATUS - C_ID]).strip()}

    def cursos_basicos_ok(self, linha):
        return all(self.ler_linha(linha)["cursos"][:regras.CURSOS_BASICOS])

    def sem_cursos_basicos(self):
        """[(id, nome, [cursos básicos que faltam])] de quem está na planilha e não tem os 4 cursos básicos.
        Quem está de AUSÊNCIA fica de fora (não recebe o alerta enquanto está ausente)."""
        nomes = regras.NOMES_CURSOS[:regras.CURSOS_BASICOS]
        saida = []
        for r in self._linhas(render="UNFORMATTED_VALUE"):
            id_, nome = str(r[0]).strip(), str(r[2]).strip()
            if not id_ or not nome or _em_ausencia(r):
                continue
            caixas = [_bool(r[C_CURSOS[0] - C_ID + k]) for k in range(regras.CURSOS_BASICOS)]
            faltam = [n for n, ok in zip(nomes, caixas) if not ok]
            if faltam:
                saida.append((id_, nome, faltam))
        return saida

    def ids_em_ausencia(self):
        """IDs de quem está com o status AUSÊNCIA na planilha."""
        return {str(r[0]).strip() for r in self._linhas() if str(r[0]).strip() and _em_ausencia(r)}

    def nomes_por_id(self):
        return {str(r[0]).strip(): str(r[2]).strip() for r in self._linhas() if str(r[0]).strip()}

    def ids_da_planilha(self):
        return [str(r[0]).strip() for r in self._linhas() if str(r[2]).strip() and str(r[0]).strip()]

    # ---------- escrita ----------
    def _opcoes_validacao(self, coluna, linha):
        """Lista de opcoes do menu (chips) de uma celula, lida da validacao de dados."""
        meta = self.sh.fetch_sheet_metadata({
            "includeGridData": True,
            "ranges": ["%s!%s" % (self._nome_aba, _a1(linha, coluna))],
            "fields": "sheets.data.rowData.values.dataValidation",
        })
        try:
            v = meta["sheets"][0]["data"][0]["rowData"][0]["values"][0]["dataValidation"]
            return v["condition"].get("type"), [x["userEnteredValue"] for x in v["condition"]["values"]]
        except (KeyError, IndexError):
            return None, []

    def _opcoes_menu(self, coluna, linha):
        return self._opcoes_validacao(coluna, linha)[1]

    def valores_caixa(self, linha_modelo):
        """(marcado, desmarcado) das caixas de selecao. A planilha usa caixas com valores
        personalizados em texto ('VERDADEIRO' / 'FALSO'); gravar True/False deixa a celula invalida."""
        if getattr(self, "_caixa", None) is None:
            tipo, vals = self._opcoes_validacao(C_CURSOS[0], linha_modelo)
            self._caixa = (vals[0], vals[1]) if tipo == "BOOLEAN" and len(vals) >= 2 else (True, False)
        return self._caixa

    def texto_unidade(self, unidade, linha_modelo):
        """Texto exato do menu de unidade (ex.: 'GAT'); se nao achar, usa o que veio."""
        alvo = regras.unidade_base(unidade).lower()
        for op in self._opcoes_menu(C_UNIDADE, linha_modelo):
            if str(op).strip().lower() == alvo:
                return op
        return unidade

    def texto_patente(self, patente, linha_modelo):
        """Texto exato do menu para a patente (ex.: '︽ | Cabo')."""
        for op in self._opcoes_menu(C_PATENTE, linha_modelo):
            if regras.normalizar_patente(op) == patente:
                return op
        return patente

    def _data_hoje(self, linha_modelo):
        hoje = datetime.now(BR)
        atual = str(self.ws.cell(linha_modelo, C_DATA).value or "")
        if re.fullmatch(r"\d{2}/\d{2}", atual):
            return hoje.strftime("%d/%m")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", atual):
            return hoje.strftime("%Y-%m-%d")
        return hoje.strftime("%d/%m/%Y")

    def _blocos(self):
        return regras.identificar_blocos(self._linhas(), PRIMEIRA_LINHA)

    def _abrir_linha(self, patente, unidade):
        """Cria uma linha vazia no fim do bloco certo, copiando formato e menus. Devolve (linha, linha_modelo)."""
        chave = regras.grupo_bloco(patente, unidade)
        bloco = regras.bloco_destino(self._blocos(), chave)
        if bloco is None:
            raise ValueError("Não achei na planilha o bloco de %s (%s)." % (chave, unidade))
        fim = bloco[1]
        nova = fim + 1
        sid = self.ws.id
        pedidos = [{"insertDimension": {"range": {"sheetId": sid, "dimension": "ROWS",
                                                  "startIndex": nova - 1, "endIndex": nova},
                                        "inheritFromBefore": True}}]
        for tipo in ("PASTE_FORMAT", "PASTE_DATA_VALIDATION"):
            pedidos.append({"copyPaste": {
                "source": {"sheetId": sid, "startRowIndex": fim - 1, "endRowIndex": fim,
                           "startColumnIndex": 0, "endColumnIndex": C_DATA},
                "destination": {"sheetId": sid, "startRowIndex": nova - 1, "endRowIndex": nova,
                                "startColumnIndex": 0, "endColumnIndex": C_DATA},
                "pasteType": tipo}})
        self.sh.batch_update({"requests": pedidos})
        return nova, fim

    def inserir(self, id_, nome, patente, unidade):
        """Insere a linha no fim do bloco certo (mantem formatacao, menus e checkboxes)."""
        chave = regras.grupo_bloco(patente, unidade)
        bloco = regras.bloco_destino(self._blocos(), chave)
        if bloco is None:
            raise ValueError("Unidade sem bloco na planilha: %s" % unidade)
        data = serial_data(datetime.now(BR))
        txt_patente = self.texto_patente(patente, bloco[1])
        txt_unidade = self.texto_unidade(unidade, bloco[1])
        _, desmarcado = self.valores_caixa(bloco[1])
        nova, _ = self._abrir_linha(patente, unidade)
        itens = [(_a1(nova, C_ID), str(id_)), (_a1(nova, C_NOME), nome), (_a1(nova, C_PATENTE), txt_patente),
                 (_a1(nova, C_UNIDADE), txt_unidade), (_a1(nova, C_STATUS), STATUS_ATIVO), (_a1(nova, C_DATA), data)]
        for a, b in (C_CURSOS, C_FUNCOES, C_PUNICAO):
            itens += [(_a1(nova, c), desmarcado) for c in range(a, b + 1)]
        # RAW: as caixas recebem o valor do menu delas ("FALSO"). A data vai como DATA de verdade (numero
        # serial com formato dd/mm), igual as outras linhas; como texto ela ficava fora da ordem.
        self.ws.batch_update([{"range": a, "values": [[v]]} for a, v in itens], value_input_option="RAW")
        self._formatar_data(nova)
        try:
            self.ordenar_bloco_da_linha(nova)
        except Exception:  # noqa  (ordenar e conforto; a linha ja esta no bloco certo)
            pass
        return self.buscar_por_id(id_) or nova

    def marcar_police_pass(self, linha):
        """Pinta o ID de verde claro (#93c47d) e põe a nota "Police Pass" na célula, como o RH faz à mão."""
        self.sh.batch_update({"requests": [{"repeatCell": {
            "range": {"sheetId": self.ws.id, "startRowIndex": linha - 1, "endRowIndex": linha,
                      "startColumnIndex": C_ID - 1, "endColumnIndex": C_ID},
            "cell": {"note": "Police Pass", "userEnteredFormat": {"backgroundColor": COR_POLICE_PASS}},
            "fields": "note,userEnteredFormat.backgroundColor"}}]})

    def _formatar_data(self, linha):
        """Deixa a celula de data da linha no formato dd/mm (a data vai como numero serial)."""
        self.sh.batch_update({"requests": [{"repeatCell": {
            "range": {"sheetId": self.ws.id, "startRowIndex": linha - 1, "endRowIndex": linha,
                      "startColumnIndex": C_DATA - 1, "endColumnIndex": C_DATA},
            "cell": {"userEnteredFormat": {"numberFormat": {"type": "DATE", "pattern": 'dd"/"mm'}}},
            "fields": "userEnteredFormat.numberFormat"}}]})

    def promover(self, linha, nova_patente, atualizar_data=True):
        """Troca a patente. Se a nova patente pertence a outro bloco (ex.: Cabo -> 3o Sargento),
        move a linha inteira para o fim do bloco certo, mantendo cursos, funcoes, punicoes e status.
        Devolve a linha final."""
        info = self.ler_linha(linha)
        txt = self.texto_patente(nova_patente, linha)
        hoje = serial_data(datetime.now(BR))       # data de atualizacao = dia da promocao (rebaixamento nao mexe)
        if regras.grupo_bloco(info["patente"], info["unidade"]) == regras.grupo_bloco(nova_patente, info["unidade"]):
            itens = [{"range": _a1(linha, C_PATENTE), "values": [[txt]]}]
            if atualizar_data:
                itens.append({"range": _a1(linha, C_DATA), "values": [[hoje]]})
            self.ws.batch_update(itens, value_input_option="RAW")
            if atualizar_data:
                self._formatar_data(linha)
            return self._ordenar_e_achar(linha, info["id"])
        valores = self._linha_crua(linha)
        valores[C_PATENTE - C_ID] = txt
        if atualizar_data:
            valores[C_DATA - C_ID] = hoje
        nova, _ = self._abrir_linha(nova_patente, info["unidade"])
        self.ws.update(range_name="C%d:%s%d" % (nova, _letra(C_DATA), nova), values=[valores], value_input_option="RAW")
        if atualizar_data:
            self._formatar_data(nova)
        self.ws.delete_rows(linha + 1 if nova <= linha else linha)
        return self._ordenar_e_achar(nova if nova <= linha else nova - 1, info["id"])

    def atualizar_cadastro(self, linha, novo_id, novo_nome, nova_unidade):
        """Troca ID, nome e unidade. Se a nova unidade fica em outro bloco (ex.: RPM -> GAT), move a
        linha inteira (cursos, funções, punições, status e data vão junto). Devolve a linha final."""
        info = self.ler_linha(linha)
        txt_unid = self.texto_unidade(nova_unidade, linha)
        if regras.grupo_bloco(info["patente"], info["unidade"]) == regras.grupo_bloco(info["patente"], nova_unidade):
            self.ws.batch_update([{"range": _a1(linha, c), "values": [[v]]} for c, v in
                                  ((C_ID, str(novo_id)), (C_NOME, novo_nome), (C_UNIDADE, txt_unid))],
                                 value_input_option="RAW")
            return self._ordenar_e_achar(linha, novo_id)
        valores = self._linha_crua(linha)
        valores[C_ID - C_ID], valores[C_NOME - C_ID], valores[C_UNIDADE - C_ID] = str(novo_id), novo_nome, txt_unid
        nova, _ = self._abrir_linha(info["patente"], nova_unidade)
        self.ws.update(range_name="C%d:%s%d" % (nova, _letra(C_DATA), nova), values=[valores], value_input_option="RAW")
        self.ws.delete_rows(linha + 1 if nova <= linha else linha)
        return self._ordenar_e_achar(nova if nova <= linha else nova - 1, novo_id)

    # abas de histórico: (aba, coluna do ID, coluna do nome) - colunas 1-based
    HISTORICO_POR_ID = [("Bot_Apreensoes", 3, 4), ("Bot_Ausencias", 2, 3), ("Bot_Promocoes", 2, 3),
                        ("Bot_Rebaixamentos", 2, 3), ("Bot_Advertencias", 2, 3)]

    def trocar_id_historico(self, id_velho, id_novo, nome_novo):
        """Passa o histórico do ID antigo para o novo (apreensões, ausências, promoções, rebaixamentos,
        advertências e participantes de cursos). Não cria abas que não existem. Devolve quantas linhas mudou."""
        id_velho, id_novo = str(id_velho).strip(), str(id_novo).strip()
        total = 0
        abas = self.HISTORICO_POR_ID + [("Bot_Cursos", 4, None)]
        for aba, c_id, c_nome in abas:
            try:
                ws = self.sh.worksheet(getattr(self, "prefixo", "") + aba)
            except gspread.WorksheetNotFound:
                continue
            itens = []
            for n, r in enumerate(ws.get_all_values()[1:], start=2):
                if len(r) < c_id:
                    continue
                cel = str(r[c_id - 1])
                if c_nome is None:                          # cursos: lista "5, 40, 77"
                    ids = [x.strip() for x in cel.split(",")]
                    if id_velho in ids:
                        novo = ", ".join(id_novo if x == id_velho else x for x in ids)
                        itens.append({"range": _a1(n, c_id), "values": [[novo]]})
                elif cel.strip() == id_velho:
                    itens.append({"range": _a1(n, c_id), "values": [[id_novo]]})
                    if nome_novo:
                        itens.append({"range": _a1(n, c_nome), "values": [[nome_novo]]})
            if itens:
                ws.batch_update(itens, value_input_option="RAW")
                total += len(itens) if c_nome is None or not nome_novo else len(itens) // 2
        return total

    def _ordenar_e_achar(self, linha, id_):
        try:
            self.ordenar_bloco_da_linha(linha)
        except Exception:  # noqa
            pass
        return self.buscar_por_id(id_) or linha

    def ordenar_bloco_da_linha(self, linha):
        """Reordena o bloco onde a linha esta (a planilha so reordena sozinha em edicao manual).
        Usa a coluna AI como chave temporaria e o sortRange do Google, que move a linha inteira com formato."""
        for ini, fim in self._blocos().values():
            if ini <= linha <= fim:
                break
        else:
            return
        if fim <= ini:
            return
        dados = self.ws.get("C%d:%s%d" % (ini, _letra(C_DATA), fim), value_render_option="UNFORMATTED_VALUE")
        dados = [list(r) + [""] * (LARGURA - len(r)) for r in dados]
        q0 = C_CURSOS[0] - C_ID
        chaves = []
        for r in dados:
            f0 = C_FUNCOES[0] - C_ID
            marcados = (sum(1 for v in r[q0:q0 + C_CURSOS[1] - C_CURSOS[0] + 1] if _bool(v))   # cursos
                        + sum(1 for v in r[f0:f0 + 2] if _bool(v)))                          # GIP e RH
            data = self.ws_data_txt(r[C_DATA - C_ID])
            chaves.append(regras.chave_ordem(r[C_PATENTE - C_ID], r[C_UNIDADE - C_ID], marcados, data, r[C_NOME - C_ID]))
        ordem = sorted(range(len(chaves)), key=lambda k: chaves[k])
        posicao = [0] * len(ordem)
        for pos, k in enumerate(ordem):
            posicao[k] = pos
        if posicao == list(range(len(posicao))):
            return
        aux = _letra(COL_AUX)
        sid = self.ws.id
        self.ws.update(range_name="%s%d:%s%d" % (aux, ini, aux, fim), values=[[p] for p in posicao], value_input_option="RAW")
        self.sh.batch_update({"requests": [{"sortRange": {
            "range": {"sheetId": sid, "startRowIndex": ini - 1, "endRowIndex": fim,
                      "startColumnIndex": 1, "endColumnIndex": COL_AUX},
            "sortSpecs": [{"dimensionIndex": COL_AUX - 1, "sortOrder": "ASCENDING"}]}}]})
        self.ws.batch_clear(["%s%d:%s%d" % (aux, ini, aux, fim)])

    @staticmethod
    def ws_data_txt(v):
        """Data crua da planilha (numero serial ou texto) -> 'dd/mm/aaaa'."""
        if isinstance(v, (int, float)) and v > 1000:
            d = datetime(1899, 12, 30) + timedelta(days=float(v))
            return d.strftime("%d/%m/%Y")
        return str(v or "")

    def remover(self, linha):
        self.ws.delete_rows(linha)

    def marcar_punicao(self, linha, nivel):
        """nivel 1 ou 2 -> marca P1/P2 (com o valor que a caixa da planilha usa, ex.: 'VERDADEIRO')."""
        marcado, _ = self.valores_caixa(linha)
        self.ws.update(range_name=_a1(linha, C_PUNICAO[0] + (nivel - 1)), values=[[marcado]], value_input_option="RAW")

    def set_status(self, linha, status):
        self.ws.update_cell(linha, C_STATUS, status)

    def punicao_marcada(self, linha, nivel):
        v = self.ws.cell(linha, C_PUNICAO[0] + (nivel - 1), value_render_option="UNFORMATTED_VALUE").value
        return _bool(v)

    # ---------- abas auxiliares ----------
    def _aba(self, nome, cabecalho):
        nome = getattr(self, "prefixo", "") + nome
        try:
            return self.sh.worksheet(nome)
        except gspread.WorksheetNotFound:
            ws = self.sh.add_worksheet(nome, rows=200, cols=max(6, len(cabecalho)))
            ws.append_row(cabecalho)
            return ws

    def registrar_exoneracao(self, nome, id_, motivo, quem, bl_texto=""):
        """Acrescenta na aba Exoneração (cria se nao existir), casando colunas pelo cabecalho."""
        ws = self._aba("Exoneração", CAB_EXONERACAO)
        topo = ws.get("A1:L12")
        mapa, cab = {}, None
        for k, r in enumerate(topo):
            baixo = [str(c).strip().lower() for c in r]
            if any("nome" in c for c in baixo) and any(c == "id" or "id" in c.split() for c in baixo):
                cab = k
                for j, c in enumerate(baixo):
                    if "nome" in c: mapa.setdefault("nome", j)
                    elif c == "id" or "id" in c.split(): mapa.setdefault("id", j)
                    elif "motivo" in c: mapa.setdefault("motivo", j)
                    elif "data" in c: mapa.setdefault("data", j)
                    elif "exonerad" in c or "respons" in c or "quem" in c: mapa.setdefault("quem", j)
                    elif c == "bl" or "bl" in c.split(): mapa.setdefault("bl", j)
                break
        hoje = datetime.now(BR).strftime("%d/%m/%Y")
        if cab is None:
            ws.append_row([nome, str(id_), motivo, hoje, quem, bl_texto], value_input_option="USER_ENTERED")
            return
        largura = max(list(mapa.values()) + [5]) + 1
        linha = [""] * largura
        for k, v in (("nome", nome), ("id", str(id_)), ("motivo", motivo), ("data", hoje), ("quem", quem),
                     ("bl", bl_texto)):
            if k in mapa:
                linha[mapa[k]] = v
        ws.append_row(linha, value_input_option="USER_ENTERED")

    # ----- aprovadores extras (so Alto Comando / RH cadastram, pelo comando /aprovador) -----
    def aprovadores_extra(self):
        """IDs de Discord cadastrados na aba Bot_Config (coluna A = funcao, B = ID)."""
        try:
            ws = self.sh.worksheet(getattr(self, "prefixo", "") + "Bot_Config")
        except gspread.WorksheetNotFound:
            return {}
        res = {}
        for r in ws.get_all_values()[1:]:
            if len(r) >= 2 and r[1].strip().isdigit():
                res.setdefault(r[0].strip().lower(), set()).add(int(r[1]))
        return res

    def adicionar_aprovador(self, funcao, user_id, quem):
        if user_id in self.aprovadores_extra().get(funcao, set()):
            return False
        self._aba("Bot_Config", CAB_CONFIG).append_row(
            [funcao, str(user_id), quem, datetime.now(BR).strftime("%d/%m/%Y")])
        return True

    def remover_aprovador(self, funcao, user_id):
        ws = self._aba("Bot_Config", CAB_CONFIG)
        linhas = [k for k, r in enumerate(ws.get_all_values()[1:], start=2)
                  if len(r) >= 2 and r[0].strip().lower() == funcao and r[1].strip() == str(user_id)]
        for k in sorted(linhas, reverse=True):
            ws.delete_rows(k)
        return len(linhas)

    def proteger_config(self, email_robo):
        """Tranca a aba Bot_Config: so o bot (e o dono da planilha) editam direto.
        Assim a lista muda apenas pelo /aprovador, que so Alto Comando e RH usam."""
        ws = self._aba("Bot_Config", CAB_CONFIG)
        meta = self.sh.fetch_sheet_metadata({"fields": "sheets(properties.sheetId,protectedRanges.range)"})
        for aba in meta.get("sheets", []):
            if aba["properties"]["sheetId"] == ws.id and aba.get("protectedRanges"):
                return False
        self.sh.batch_update({"requests": [{"addProtectedRange": {"protectedRange": {
            "range": {"sheetId": ws.id}, "warningOnly": False,
            "description": "Editada só pelo bot (/aprovador, Alto Comando e RH)",
            "editors": {"users": [email_robo]}}}}]})
        return True

    # ----- bans -----
    def salvar_ban(self, user_id, ate_iso, nome):
        self._aba("Bot_Bans", ["ID Discord", "Desbanir em (ISO)", "Nome"]).append_row([str(user_id), ate_iso, nome])

    def bans_vencidos(self):
        ws = self._aba("Bot_Bans", ["ID Discord", "Desbanir em (ISO)", "Nome"])
        agora = datetime.now(timezone.utc)
        saida = []
        for k, r in enumerate(ws.get_all_values()[1:], start=2):
            try:
                if r[0].strip().isdigit() and datetime.fromisoformat(r[1]) <= agora:
                    saida.append((k, int(r[0])))
            except (IndexError, ValueError):
                continue
        return saida

    def apagar_ban(self, linha):
        self._aba("Bot_Bans", ["ID Discord", "Desbanir em (ISO)", "Nome"]).delete_rows(linha)

    # ----- advertencias -----
    def log_advertencia(self, id_, nome, nivel, motivo, quem):
        ws = self._aba("Bot_Advertencias", ["Data", "ID", "Nome", "Nível", "Motivo", "Aplicada por"])
        ws.append_row([datetime.now(BR).strftime("%d/%m/%Y %H:%M"), str(id_), nome, nivel, motivo, quem],
                      value_input_option="USER_ENTERED")

    # ----- ausencias: PENDENTE -> (RH avalia) -> ATIVA / RECUSADA; ATIVA -> ENCERRADA; PENDENTE vencida -> EXPIRADA
    def _aus(self):
        return self._aba("Bot_Ausencias", CAB_AUSENCIAS)

    def nova_ausencia(self, id_, nome, ate_iso, motivo):
        """Cria o pedido de ausencia (PENDENTE) e devolve o numero do protocolo."""
        ws = self._aus()
        protocolo = len(ws.get_all_values())  # cabecalho conta como 1 => primeiro protocolo = 1
        ws.append_row([protocolo, str(id_), nome, ate_iso, motivo, "PENDENTE", ""])
        return protocolo

    def ausencia(self, protocolo):
        """(linha_na_aba, {id, nome, ate, status}) ou (None, None)."""
        for k, r in enumerate(self._aus().get_all_values()[1:], start=2):
            r = r + [""] * (7 - len(r))
            if r[0].strip() == str(protocolo):
                return k, {"id": r[1].strip(), "nome": r[2], "ate": r[3], "status": r[5].strip().upper()}
        return None, None

    def set_status_ausencia(self, linha_aba, status, quem=None):
        ws = self._aus()
        ws.update_cell(linha_aba, 6, status)
        if quem is not None:
            ws.update_cell(linha_aba, 7, quem)

    def _ausencias_vencidas(self, status):
        agora, saida = datetime.now(timezone.utc), []
        for k, r in enumerate(self._aus().get_all_values()[1:], start=2):
            try:
                if r[5].strip().upper() == status and datetime.fromisoformat(r[3]) <= agora:
                    saida.append((k, r[0], r[1]))
            except (IndexError, ValueError):
                continue
        return saida

    def ausencias_vencidas(self):
        """[(linha_na_aba, protocolo, id)] das ausencias ATIVAS cujo prazo acabou."""
        return self._ausencias_vencidas("ATIVA")

    def pedidos_ausencia_vencidos(self):
        """Pedidos que ninguem avaliou ate o fim do prazo."""
        return self._ausencias_vencidas("PENDENTE")

    def encerrar_ausencia(self, linha_aba):
        self.set_status_ausencia(linha_aba, "ENCERRADA")

    def ausencia_ativa(self, id_):
        """Ja tem ausencia valendo ou esperando avaliacao?"""
        return any(len(r) > 5 and r[1].strip() == str(id_) and r[5].strip().upper() in ("ATIVA", "PENDENTE")
                   for r in self._aus().get_all_values()[1:])

    # ----- promocoes -----
    def log_promocao(self, id_, nome, unidade, de, para, motivo, solicitante, aprovador):
        self._aba("Bot_Promocoes", CAB_PROMOCOES).append_row(
            [datetime.now(BR).strftime("%d/%m/%Y %H:%M"), str(id_), nome, unidade, de, para, motivo,
             solicitante, aprovador], value_input_option="USER_ENTERED")

    # ----- apreensoes -----
    def registrar_apreensao(self, oficiais, descricao, prova, quem, quando_iso):
        """oficiais = [(id, nome, unidade)]. Uma linha por oficial, todas com o mesmo protocolo."""
        ws = self._aba("Bot_Apreensoes", CAB_APREENSOES)
        linhas = ws.get_all_values()[1:]
        protocolo = max([int(r[0]) for r in linhas if r and str(r[0]).strip().isdigit()] + [0]) + 1
        for id_, nome, unidade in oficiais:
            ws.append_row([protocolo, quando_iso, str(id_), nome, unidade, descricao, prova, quem])
        return protocolo

    def apreensoes_entre(self, inicio, fim):
        saida = []
        for r in self._aba("Bot_Apreensoes", CAB_APREENSOES).get_all_values()[1:]:
            try:
                quando = datetime.fromisoformat(r[1])
            except (IndexError, ValueError):
                continue
            if inicio <= quando < fim:
                saida.append({"protocolo": r[0], "id": r[2], "nome": r[3], "unidade": r[4]})
        return saida

    def apreensoes_de(self, id_):
        """Datas (UTC) de cada apreensao registrada pelo bot para o ID."""
        datas = set()
        for r in self._aba("Bot_Apreensoes", CAB_APREENSOES).get_all_values()[1:]:
            if len(r) > 2 and str(r[2]).strip() == str(id_):
                try:
                    datas.add((r[0], datetime.fromisoformat(r[1])))
                except ValueError:
                    continue
        return [d for _, d in datas]

    # ----- cursos (painel /curso) -----
    def nomes_cursos(self):
        """Nomes das colunas de cursos (cabeçalho da linha 5: A.B, A.C, M.D, P.N, APH, G.C, CPO)."""
        self.conferir_layout()
        r = self.ws.get("%s5:%s5" % (_letra(C_CURSOS[0]), _letra(C_CURSOS[1])))
        nomes = [str(x).strip() for x in (r[0] if r else [])]
        padrao = regras.NOMES_CURSOS[:C_CURSOS[1] - C_CURSOS[0] + 1]
        return [nomes[k] if k < len(nomes) and nomes[k] else padrao[k] for k in range(len(padrao))]

    def marcar_cursos(self, linha, indices):
        """Marca as caixas dos cursos (indices 0..6) na linha, com o valor que a caixa usa."""
        marcado, _ = self.valores_caixa(linha)
        itens = [{"range": _a1(linha, C_CURSOS[0] + k), "values": [[marcado]]} for k in indices]
        if itens:
            self.ws.batch_update(itens, value_input_option="RAW")

    def log_curso(self, cursos, instrutor, participantes):
        self._aba("Bot_Cursos", ["Data", "Curso(s)", "Instrutor", "Participantes (ID)"]).append_row(
            [datetime.now(BR).strftime("%d/%m/%Y %H:%M"), ", ".join(cursos), instrutor, ", ".join(participantes)])

    def log_rebaixamento(self, id_, nome, unidade, de, para, motivo, solicitante, aprovador):
        self._aba("Bot_Rebaixamentos", ["Data", "ID", "Nome", "Unidade", "De", "Para", "Motivo", "Solicitado por",
                                        "Aprovado por"]).append_row(
            [datetime.now(BR).strftime("%d/%m/%Y %H:%M"), str(id_), nome, unidade, de, para, motivo,
             solicitante, aprovador], value_input_option="USER_ENTERED")
