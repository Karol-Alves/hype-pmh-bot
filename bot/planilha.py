"""Acesso a planilha. Todas as funcoes sao sincronas: chame com asyncio.to_thread."""
import re
from datetime import datetime, timedelta, timezone

import gspread
from google.oauth2.service_account import Credentials

from . import regras

ESCOPOS = ["https://www.googleapis.com/auth/spreadsheets"]
PRIMEIRA_LINHA = 7
# colunas (1-based) da aba Policia
C_ID, C_NOME, C_PATENTE, C_UNIDADE = 2, 4, 6, 8
C_CURSOS = (16, 21)   # P:U
C_FUNCOES = (23, 24)  # W:X
C_PUNICAO = (26, 27)  # Z:AA  (P1, P2)
C_STATUS, C_DATA = 29, 31
BR = timezone(timedelta(hours=-3))


class Planilha:
    def __init__(self, sheet_id, info_credenciais):
        cred = Credentials.from_service_account_info(info_credenciais, scopes=ESCOPOS)
        self.gc = gspread.authorize(cred)
        self.sh = self.gc.open_by_key(sheet_id)
        self.ws = self.sh.worksheet("Policia")

    # ---------- leitura ----------
    def _linhas(self):
        """Linhas B..AE a partir da 7 (lista de listas, preenchidas ate AE)."""
        dados = self.ws.get("B%d:AE400" % PRIMEIRA_LINHA, value_render_option="FORMATTED_VALUE")
        return [r + [""] * (30 - len(r)) for r in dados]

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

    def ler_linha(self, linha):
        r = self.ws.get("B%d:AE%d" % (linha, linha))[0]
        r += [""] * (30 - len(r))
        return {"id": r[0], "nome": r[2], "patente": r[4], "unidade": r[6]}

    # ---------- escrita ----------
    def _opcoes_validacao(self, coluna, linha):
        """Lista de opcoes do menu (chips) de uma celula, lida da validacao de dados."""
        a1 = gspread.utils.rowcol_to_a1(linha, coluna)
        meta = self.sh.fetch_sheet_metadata({
            "includeGridData": True,
            "ranges": ["Policia!%s" % a1],
            "fields": "sheets.data.rowData.values.dataValidation",
        })
        try:
            v = meta["sheets"][0]["data"][0]["rowData"][0]["values"][0]["dataValidation"]
            return [x["userEnteredValue"] for x in v["condition"]["values"]]
        except (KeyError, IndexError):
            return []

    def texto_patente(self, patente, linha_modelo):
        """Texto exato do menu para a patente (ex.: '︿ | Cabo')."""
        for op in self._opcoes_validacao(C_PATENTE, linha_modelo):
            if regras.normalizar_patente(op) == patente:
                return op
        return patente

    def _data_hoje(self, linha_modelo):
        hoje = datetime.now(BR)
        atual = self.ws.cell(linha_modelo, C_DATA).value or ""
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", atual):
            return hoje.strftime("%d/%m/%Y")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", atual):
            return hoje.strftime("%Y-%m-%d")
        return hoje.strftime("%d/%m/%Y")

    def inserir(self, id_, nome, patente, unidade):
        """Insere a linha no fim do bloco certo (mantem formatacao, menus e checkboxes)."""
        bloco = regras.grupo_bloco(patente, unidade)
        if bloco is None:
            raise ValueError("Unidade sem bloco na planilha: %s" % unidade)
        nomes = [(r[0] if r else "") for r in self.ws.get("D%d:D400" % PRIMEIRA_LINHA)]
        blocos = regras.localizar_blocos(nomes)
        if bloco >= len(blocos):
            raise RuntimeError("Bloco %d nao encontrado na aba Policia (blocos achados: %d)." % (bloco, len(blocos)))
        fim = blocos[bloco][1]
        nova = fim + 1
        sid = self.ws.id
        pedidos = [
            {"insertDimension": {"range": {"sheetId": sid, "dimension": "ROWS",
                                           "startIndex": nova - 1, "endIndex": nova},
                                 "inheritFromBefore": True}},
        ]
        for tipo in ("PASTE_FORMAT", "PASTE_DATA_VALIDATION"):
            pedidos.append({"copyPaste": {
                "source": {"sheetId": sid, "startRowIndex": fim - 1, "endRowIndex": fim,
                           "startColumnIndex": 1, "endColumnIndex": 31},
                "destination": {"sheetId": sid, "startRowIndex": nova - 1, "endRowIndex": nova,
                                "startColumnIndex": 1, "endColumnIndex": 31},
                "pasteType": tipo}})
        data = self._data_hoje(fim)
        txt_patente = self.texto_patente(patente, fim)
        self.sh.batch_update({"requests": pedidos})
        self._escrever_linha(nova, id_, nome, txt_patente, unidade, data)
        return nova

    def _escrever_linha(self, linha, id_, nome, patente_txt, unidade, data):
        def a1(c):
            return gspread.utils.rowcol_to_a1(linha, c)
        cb = lambda a, b: [(a1(c), "FALSE") for c in range(a, b + 1)]
        itens = [(a1(C_ID), str(id_)), (a1(C_NOME), nome), (a1(C_PATENTE), patente_txt),
                 (a1(C_UNIDADE), unidade), (a1(C_STATUS), "ATIVO"), (a1(C_DATA), data)]
        itens += cb(*C_CURSOS) + cb(*C_FUNCOES) + cb(*C_PUNICAO)
        self.ws.batch_update([{"range": a, "values": [[v]]} for a, v in itens],
                             value_input_option="USER_ENTERED")

    def remover(self, linha):
        self.ws.delete_rows(linha)

    def marcar_punicao(self, linha, nivel):
        """nivel 1 ou 2 -> marca P1/P2."""
        self.ws.update_cell(linha, C_PUNICAO[0] + (nivel - 1), True)

    # ---------- abas auxiliares ----------
    def _aba(self, nome, cabecalho):
        try:
            return self.sh.worksheet(nome)
        except gspread.WorksheetNotFound:
            ws = self.sh.add_worksheet(nome, rows=200, cols=max(6, len(cabecalho)))
            ws.append_row(cabecalho)
            return ws

    def registrar_exoneracao(self, nome, id_, motivo, quem, bl_texto=""):
        """Acrescenta na aba Exoneração, casando colunas pelo cabecalho existente."""
        ws = self.sh.worksheet("Exoneração")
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
                break
        hoje = datetime.now(BR).strftime("%d/%m/%Y")
        if cab is None:
            ws.append_row([nome, str(id_), motivo, hoje, quem, bl_texto], value_input_option="USER_ENTERED")
            return
        largura = max(list(mapa.values()) + [5]) + 1
        linha = [""] * largura
        for k, v in (("nome", nome), ("id", str(id_)), ("motivo", motivo), ("data", hoje), ("quem", quem)):
            if k in mapa:
                linha[mapa[k]] = v
        ws.append_row(linha, value_input_option="USER_ENTERED")

    def aprovadores_extra(self):
        """IDs de Discord cadastrados na aba Bot_Config (coluna A = funcao, B = ID)."""
        try:
            ws = self.sh.worksheet("Bot_Config")
        except gspread.WorksheetNotFound:
            return {}
        res = {}
        for r in ws.get_all_values()[1:]:
            if len(r) >= 2 and r[1].strip().isdigit():
                res.setdefault(r[0].strip().lower(), set()).add(int(r[1]))
        return res

    def criar_aba_config(self):
        self._aba("Bot_Config", ["Função (registro/exoneracao/todas)", "ID do Discord"])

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

    # ---------- fase 2 ----------
    def set_status(self, linha, status):
        self.ws.update_cell(linha, C_STATUS, status)

    def punicao_marcada(self, linha, nivel):
        v = self.ws.cell(linha, C_PUNICAO[0] + (nivel - 1), value_render_option="UNFORMATTED_VALUE").value
        return str(v).strip().upper() in ("TRUE", "VERDADEIRO", "1")

    def log_advertencia(self, id_, nome, nivel, motivo, quem):
        ws = self._aba("Bot_Advertencias", ["Data", "ID", "Nome", "Nível", "Motivo", "Aplicada por"])
        ws.append_row([datetime.now(BR).strftime("%d/%m/%Y %H:%M"), str(id_), nome, nivel, motivo, quem],
                      value_input_option="USER_ENTERED")

    def nova_ausencia(self, id_, nome, ate_iso, motivo):
        """Cria a ausencia e devolve o numero do protocolo."""
        ws = self._aba("Bot_Ausencias", ["Protocolo", "ID", "Nome", "Até (ISO)", "Motivo", "Status"])
        protocolo = len(ws.get_all_values())  # cabecalho conta como 1 => primeiro protocolo = 1
        ws.append_row([protocolo, str(id_), nome, ate_iso, motivo, "ATIVA"])
        return protocolo

    def ausencias_vencidas(self):
        """[(linha_na_aba, protocolo, id)] das ausencias ATIVAS cujo prazo acabou."""
        ws = self._aba("Bot_Ausencias", ["Protocolo", "ID", "Nome", "Até (ISO)", "Motivo", "Status"])
        agora, saida = datetime.now(timezone.utc), []
        for k, r in enumerate(ws.get_all_values()[1:], start=2):
            try:
                if r[5].strip().upper() == "ATIVA" and datetime.fromisoformat(r[3]) <= agora:
                    saida.append((k, r[0], r[1]))
            except (IndexError, ValueError):
                continue
        return saida

    def encerrar_ausencia(self, linha_aba):
        ws = self._aba("Bot_Ausencias", ["Protocolo", "ID", "Nome", "Até (ISO)", "Motivo", "Status"])
        ws.update_cell(linha_aba, 6, "ENCERRADA")

    def ausencia_ativa(self, id_):
        ws = self._aba("Bot_Ausencias", ["Protocolo", "ID", "Nome", "Até (ISO)", "Motivo", "Status"])
        return any(len(r) > 5 and r[1].strip() == str(id_) and r[5].strip().upper() == "ATIVA"
                   for r in ws.get_all_values()[1:])

    def ids_da_planilha(self):
        return [str(r[0]).strip() for r in self._linhas() if str(r[2]).strip() and str(r[0]).strip()]
