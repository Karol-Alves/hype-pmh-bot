import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

from tests import fakes

fakes.instalar_gspread()
sys.modules.pop("bot.planilha", None)
from bot.planilha import Planilha  # noqa: E402


def montar():
    ws = fakes.FakeWS("Policia")
    # blocos: oficiais 7-8 | sargentos 10-11 | RPM 13-14 | TOR 16 | GRR 18
    linhas = {7: ("1", "Ana Alfa", "✦✦✦ | Coronel", "Comando-Geral"), 8: ("2", "Bia Beta", "✦✧✧ | Major", "RH"),
              10: ("3", "Caio Gama", "3º | Sargento", "RPM"), 11: ("4", "Dani Delta", "3º | Sargento", "TOR"),
              13: ("5", "Edu Eps", "︿ | Cabo", "RPM"), 14: ("6", "Fabi Zeta", "︽ | Soldado", "RPM"),
              16: ("7", "Gil Eta", "︿ | Cabo", "TOR"), 18: ("8", "Hugo Teta", "🔰 | Aluno", "GRR")}
    for r, (i, n, p, u) in linhas.items():
        ws.set(r, 2, i); ws.set(r, 4, n); ws.set(r, 6, p); ws.set(r, 8, u)
        ws.set(r, 29, "ATIVO"); ws.set(r, 31, "01/01/2026")
    sh = fakes.FakeSH(ws)
    sh.opcoes_patente = ["✦✦✦ | Coronel", "3º | Sargento", "︿ | Cabo", "︽ | Soldado", "🔰 | Aluno"]
    p = Planilha.__new__(Planilha)
    p.sh, p.ws = sh, ws
    return p, ws, sh


class TestPlanilha(unittest.TestCase):
    def test_buscar(self):
        p, ws, _ = montar()
        self.assertEqual(p.buscar_por_id("5"), 13)
        self.assertIsNone(p.buscar_por_id("99"))
        self.assertEqual(p.buscar_por_nome("hugo teta"), 18)
        self.assertEqual(p.ids_da_planilha(), ["1", "2", "3", "4", "5", "6", "7", "8"])

    def test_inserir_soldado_gat_vai_para_bloco_rpm(self):
        p, ws, sh = montar()
        nova = p.inserir("50", "Zeca Novo", "Soldado", "GAT")
        self.assertEqual(nova, 15)                     # fim do bloco RPM (14) + 1
        self.assertEqual(ws.g[(15, 4)], "Zeca Novo")
        self.assertEqual(ws.g[(15, 8)], "GAT")
        self.assertEqual(ws.g[(15, 6)], "︽ | Soldado")  # texto exato do menu
        self.assertEqual(ws.g[(15, 29)], "ATIVO")
        self.assertRegex(ws.g[(15, 31)], r"\d{2}/\d{2}/\d{4}")
        for c in list(range(16, 22)) + [23, 24, 26, 27]:
            self.assertEqual(ws.g[(15, c)], "FALSE")
        # linhas de baixo foram empurradas, nada se perdeu
        self.assertEqual(ws.g[(17, 4)], "Gil Eta")
        self.assertEqual(ws.g[(19, 4)], "Hugo Teta")
        # copiou formatacao e validacao
        tipos = [r["copyPaste"]["pasteType"] for r in sh.pedidos[0]["requests"] if "copyPaste" in r]
        self.assertEqual(tipos, ["PASTE_FORMAT", "PASTE_DATA_VALIDATION"])

    def test_inserir_blocos_certos(self):
        casos = [("Capitão", "RPM", 9), ("3º Sargento", "GRR", 12), ("Cabo", "COTH", 17), ("Aluno", "GRR", 19)]
        for pat, uni, esperado in casos:
            p, ws, _ = montar()
            self.assertEqual(p.inserir("60", "Teste Nome", pat, uni), esperado, (pat, uni))

    def test_unidade_invalida(self):
        p, _, _ = montar()
        with self.assertRaises(ValueError):
            p.inserir("60", "Teste Nome", "Cabo", "GIP")

    def test_remover(self):
        p, ws, _ = montar()
        p.remover(13)
        self.assertEqual(ws.g[(13, 4)], "Fabi Zeta")

    def test_status_e_punicao(self):
        p, ws, _ = montar()
        p.set_status(13, "AUSENTE")
        self.assertEqual(ws.g[(13, 29)], "AUSENTE")
        self.assertFalse(p.punicao_marcada(13, 1))
        p.marcar_punicao(13, 1)
        self.assertTrue(p.punicao_marcada(13, 1))
        self.assertFalse(p.punicao_marcada(13, 2))
        p.marcar_punicao(13, 2)
        self.assertEqual(ws.g[(13, 27)], True)

    def test_exoneracao_com_cabecalho(self):
        p, ws, sh = montar()
        ex = sh.add_worksheet("Exoneração")
        for j, h in enumerate(["Nome", "ID", "Motivo", "Data", "Exonerado por"], 1):
            ex.set(2, j, h)
        p.registrar_exoneracao("Edu Eps", "5", "Inatividade", "Karol", "BL 7 dia(s)")
        linha = ex.get_all_values()[-1]
        self.assertEqual(linha[:3], ["Edu Eps", "5", "Inatividade"])
        self.assertEqual(linha[4], "Karol")
        self.assertRegex(linha[3], r"\d{2}/\d{2}/\d{4}")

    def test_exoneracao_sem_cabecalho(self):
        p, ws, sh = montar()
        sh.add_worksheet("Exoneração")
        p.registrar_exoneracao("Edu Eps", "5", "Inatividade", "Karol")
        self.assertEqual(sh.abas["Exoneração"].get_all_values()[0][:3], ["Edu Eps", "5", "Inatividade"])

    def test_bans(self):
        p, ws, sh = montar()
        agora = datetime.now(timezone.utc)
        p.salvar_ban(111, (agora - timedelta(days=1)).isoformat(), "A")
        p.salvar_ban(222, (agora + timedelta(days=1)).isoformat(), "B")
        self.assertEqual(p.bans_vencidos(), [(2, 111)])
        p.apagar_ban(2)
        self.assertEqual(p.bans_vencidos(), [])

    def test_ausencias(self):
        p, ws, sh = montar()
        agora = datetime.now(timezone.utc)
        self.assertEqual(p.nova_ausencia("5", "Edu Eps", (agora - timedelta(hours=1)).isoformat(), "viagem"), 1)
        self.assertEqual(p.nova_ausencia("6", "Fabi Zeta", (agora + timedelta(days=3)).isoformat(), "saúde"), 2)
        self.assertTrue(p.ausencia_ativa("5"))
        v = p.ausencias_vencidas()
        self.assertEqual([(x[1], x[2]) for x in v], [("1", "5")])
        p.encerrar_ausencia(v[0][0])
        self.assertFalse(p.ausencia_ativa("5"))
        self.assertTrue(p.ausencia_ativa("6"))
        self.assertEqual(p.ausencias_vencidas(), [])

    def test_config_aprovadores(self):
        p, ws, sh = montar()
        self.assertEqual(p.aprovadores_extra(), {})
        cfg = sh.add_worksheet("Bot_Config")
        cfg.append_row(["Função", "ID"]); cfg.append_row(["registro", "123"]); cfg.append_row(["todas", "x"])
        self.assertEqual(p.aprovadores_extra(), {"registro": {123}})

    def test_log_advertencia(self):
        p, ws, sh = montar()
        p.log_advertencia("5", "Edu Eps", "P1", "atraso", "Karol")
        self.assertEqual(sh.abas["Bot_Advertencias"].get_all_values()[1][1:5], ["5", "Edu Eps", "P1", "atraso"])


if __name__ == "__main__":
    unittest.main()
