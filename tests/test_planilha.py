import unittest
from datetime import datetime, timedelta, timezone

from tests import fakes

fakes.instalar_gspread()
import sys  # noqa: E402
sys.modules.pop("bot.planilha", None)
from bot.planilha import (C_CURSOS, C_DATA, C_FUNCOES, C_ID, C_NOME, C_PATENTE, C_PUNICAO,  # noqa: E402
                          C_STATUS, C_UNIDADE, Planilha)

MENU = ["✦✦✦ | Coronel", "✦✦✧ | Ten. Coronel", "✦✧✧ | Major", "✧✧✧ | Capitão", "★ ★ | 1º Tenente",
        "★ | 2º Tenente", "✯ | Aspirante", "△ | Subtenente", "1º | Sargento", "2º | Sargento", "3º | Sargento",
        "︽ | Cabo", "︿ | Soldado ", "🔰 | Aluno"]


def montar():
    """Mesmo desenho da aba Policia de dez/2026 (colunas C, E, G, I...; blocos separados por linhas vazias):
    oficiais 7-8 | comandantes e sargentos 10-11 | RPM 13-14 | (2 vazias) PEN 17 | TOR 19-20 | GRR 22 | GAT 24"""
    ws = fakes.FakeWS("Policia")
    linhas = {7: ("1", "Ana Alfa", "✦✦✦ | Coronel", "Comando-Geral"), 8: ("2", "Bia Beta", "✦✧✧ | Major", "(C) PMH"),
              10: ("3", "Caio Gama", "3º | Sargento", "(C) TOR"), 11: ("4", "Dani Delta", "︽ | Cabo", "(C) GAT"),
              13: ("5", "Edu Eps", "︽ | Cabo", "RPM"), 14: ("6", "Fabi Zeta", "︿ | Soldado ", "RPM"),
              17: ("7", "Ze Pilintra", "︿ | Soldado ", "(R) PEN"),
              19: ("8", "Gil Eta", "︽ | Cabo", "TOR"), 20: ("9", "Iris Iota", "🔰 | Aluno", "TOR"),
              22: ("10", "Hugo Teta", "🔰 | Aluno", "GRR"), 24: ("11", "Kami Kapa", "︿ | Soldado ", "GAT")}
    for r, (i, n, p, u) in linhas.items():
        ws.set(r, C_ID, i); ws.set(r, C_NOME, n); ws.set(r, C_PATENTE, p); ws.set(r, C_UNIDADE, u)
        for c in range(C_CURSOS[0], C_CURSOS[1] + 1):
            ws.set(r, c, True)
        ws.set(r, C_STATUS, "ATIVO"); ws.set(r, C_DATA, "12/11")
    sh = fakes.FakeSH(ws)
    sh.opcoes_patente = MENU
    p = Planilha.__new__(Planilha)
    p.sh, p.ws = sh, ws
    return p, ws, sh


class TestCaixasTexto(unittest.TestCase):
    """A planilha real usa caixas de selecao com valores de texto VERDADEIRO / FALSO."""
    def test_inserir_grava_falso_texto_e_unidade_do_menu(self):
        p, ws, sh = montar()
        sh.validacoes = {"Q": ("BOOLEAN", ["VERDADEIRO", "FALSO"]), "I": ("ONE_OF_LIST", ["RPM", "TOR", "GRR", "GAT"])}
        nova = p.inserir("50", "Zeca Novo", "Aluno", "GRR")
        for c in range(C_CURSOS[0], C_PUNICAO[1] + 1):
            if c in (24, 27):     # colunas pretas de separacao
                continue
            self.assertEqual(ws.g.get((nova, c)), "FALSO", c)
        self.assertEqual(ws.g[(nova, C_UNIDADE)], "GRR")
        self.assertIsInstance(ws.g[(nova, C_DATA)], int)          # data de verdade (serial), nao texto
        self.assertGreater(ws.g[(nova, C_DATA)], 46000)

    def test_police_pass_pinta_id_de_verde_com_nota(self):
        p, ws, sh = montar()
        p.marcar_police_pass(13)
        rq = sh.pedidos[-1]["requests"][0]["repeatCell"]
        self.assertEqual(rq["range"]["startRowIndex"], 12)
        self.assertEqual((rq["range"]["startColumnIndex"], rq["range"]["endColumnIndex"]), (C_ID - 1, C_ID))
        self.assertEqual(rq["cell"]["note"], "Police Pass")
        cor = rq["cell"]["userEnteredFormat"]["backgroundColor"]
        self.assertEqual(round(cor["red"] * 255), 147)

    def test_marcar_punicao_usa_verdadeiro(self):
        p, ws, sh = montar()
        sh.validacoes = {"Q": ("BOOLEAN", ["VERDADEIRO", "FALSO"])}
        p.marcar_punicao(13, 2)
        self.assertEqual(ws.g[(13, C_PUNICAO[0] + 1)], "VERDADEIRO")
        self.assertTrue(p.punicao_marcada(13, 2))


class TestNovoMembroVaiParaOFim(unittest.TestCase):
    def test_aluno_sem_curso_fica_depois_dos_que_entraram_antes(self):
        p, ws, sh = montar()
        sh.validacoes = {"Q": ("BOOLEAN", ["VERDADEIRO", "FALSO"])}
        for c in range(C_CURSOS[0], C_CURSOS[1] + 1):    # Fabi (linha 14) sem cursos e com data antiga (serial)
            ws.set(14, c, "FALSO")
        ws.set(14, C_DATA, 46345); ws.set(14, C_PATENTE, "🔰 | Aluno")
        nova = p.inserir("60", "Rodolfo Rdg", "Aluno", "RPM")
        nomes = [ws.g.get((r, C_NOME)) for r in range(13, 17)]
        self.assertEqual(nomes[:3], ["Edu Eps", "Fabi Zeta", "Rodolfo Rdg"])
        self.assertEqual(nova, 15)


class TestPlanilha(unittest.TestCase):
    def test_sem_cursos_basicos(self):
        p, ws, sh = montar()
        ws.set(13, C_CURSOS[0] + 1, "FALSO")          # Edu sem A.C
        ws.set(22, C_CURSOS[0], False); ws.set(22, C_CURSOS[0] + 3, "")   # Hugo sem A.B e P.N
        ws.set(19, C_CURSOS[0] + 4, False)            # Gil sem APH (não é básico): fica de fora
        self.assertEqual(p.sem_cursos_basicos(), [("5", "Edu Eps", ["A.C"]), ("10", "Hugo Teta", ["A.B", "P.N"])])

    def test_sem_cursos_basicos_ignora_ausencia(self):
        p, ws, sh = montar()
        ws.set(13, C_CURSOS[0] + 1, "FALSO")          # Edu sem A.C
        ws.set(22, C_CURSOS[0], False)                # Hugo sem A.B
        ws.set(22, C_STATUS, "AUSÊNCIA")              # ... mas está de ausência
        self.assertEqual(p.sem_cursos_basicos(), [("5", "Edu Eps", ["A.C"])])
        self.assertEqual(p.ids_em_ausencia(), {"10"})

    def test_buscar(self):
        p, ws, _ = montar()
        self.assertEqual(p.buscar_por_id("5"), 13)
        self.assertIsNone(p.buscar_por_id("99"))
        self.assertEqual(p.buscar_por_nome("hugo teta"), 22)
        self.assertEqual(p.ids_da_planilha(), [str(n) for n in range(1, 12)])

    def test_ler_linha(self):
        p, ws, _ = montar()
        info = p.ler_linha(14)
        self.assertEqual((info["id"], info["nome"], info["patente"], info["unidade"]),
                         ("6", "Fabi Zeta", "Soldado", "RPM"))
        self.assertTrue(p.cursos_basicos_ok(14))
        ws.set(14, C_CURSOS[0] + 2, False)
        self.assertFalse(p.cursos_basicos_ok(14))
        ws.set(14, C_CURSOS[0] + 2, True); ws.set(14, C_CURSOS[1], False)   # G.C nao e basico
        self.assertTrue(p.cursos_basicos_ok(14))

    def test_inserir_soldado_gat_vai_para_bloco_gat(self):
        p, ws, sh = montar()
        nova = p.inserir("50", "Zeca Novo", "Soldado", "GAT")
        self.assertEqual(nova, 25)                       # Kami tem mais cursos, Zeca fica embaixo
        self.assertEqual(ws.g[(25, C_NOME)], "Zeca Novo")
        self.assertEqual(ws.g[(25, C_UNIDADE)], "GAT")
        self.assertEqual(ws.g[(25, C_PATENTE)], "︿ | Soldado ")      # texto exato do menu
        self.assertEqual(ws.g[(25, C_STATUS)], "ATIVO")
        self.assertIsInstance(ws.g[(25, C_DATA)], int)                 # data de verdade, como na planilha
        for a, b in (C_CURSOS, C_FUNCOES, C_PUNICAO):
            for c in range(a, b + 1):
                self.assertIs(ws.g[(25, c)], False)
        tipos = [r["copyPaste"]["pasteType"] for r in sh.pedidos[0]["requests"] if "copyPaste" in r]
        self.assertEqual(tipos, ["PASTE_FORMAT", "PASTE_DATA_VALIDATION"])

    def test_inserir_blocos_certos(self):
        casos = [("Capitão", "RPM", 9), ("3º Sargento", "GRR", 12), ("Aluno", "RPM", 15),
                 ("Cabo", "TOR", 20), ("Cabo", "COTH", 20), ("Aluno", "GRR", 23), ("Soldado", "PEN", 18)]
        for pat, uni, esperado in casos:
            p, ws, _ = montar()
            self.assertEqual(p.inserir("60", "Teste Nome", pat, uni), esperado, (pat, uni))
            self.assertEqual(ws.g[(esperado, C_NOME)], "Teste Nome")
        # linhas de baixo foram empurradas, nada se perdeu
        p, ws, _ = montar()
        p.inserir("60", "Teste Nome", "Aluno", "RPM")
        self.assertEqual(ws.g[(18, C_NOME)], "Ze Pilintra")
        self.assertEqual(ws.g[(25, C_NOME)], "Kami Kapa")

    def test_insercao_ordena_o_bloco(self):
        p, ws, _ = montar()
        for c in range(C_CURSOS[0], C_CURSOS[1] + 1):
            ws.set(24, c, False)                       # Kami (GAT) sem cursos
        nova = p.inserir("50", "Zeca Novo", "Soldado", "GAT")   # Zeca entra sem cursos tambem, mas depois
        self.assertEqual(ws.g[(24, C_NOME)], "Kami Kapa")
        self.assertEqual(ws.g[(25, C_NOME)], "Zeca Novo")
        self.assertEqual(nova, 25)
        ws.set(25, C_CURSOS[0], True)                  # Zeca ganha um curso -> sobe ao ordenar
        p.ordenar_bloco_da_linha(25)
        self.assertEqual(ws.g[(24, C_NOME)], "Zeca Novo")
        self.assertEqual(ws.g[(25, C_NOME)], "Kami Kapa")
        self.assertEqual(ws.g[(25, C_STATUS)], "ATIVO")   # a linha inteira foi junto
        self.assertNotIn((24, 35), ws.g)                  # coluna auxiliar (AI) limpa

    def test_patente_antes_de_cursos(self):
        p, ws, _ = montar()
        nova = p.inserir("51", "Ana Nova", "Cabo", "RPM")       # Cabo entra no fim do RPM, mas sobe acima do Soldado
        self.assertEqual(nova, 14)
        self.assertEqual(ws.g[(14, C_NOME)], "Ana Nova")
        self.assertEqual(ws.g[(15, C_NOME)], "Fabi Zeta")

    def test_unidade_sem_bloco(self):
        p, _, _ = montar()
        with self.assertRaises(ValueError):
            p.inserir("60", "Teste Nome", "Cabo", "GTM")

    def test_promover_no_mesmo_bloco(self):
        p, ws, _ = montar()
        self.assertEqual(p.promover(14, "Cabo"), 14)
        self.assertEqual(ws.g[(14, C_PATENTE)], "︽ | Cabo")
        self.assertEqual(ws.g[(14, C_NOME)], "Fabi Zeta")
        self.assertIsInstance(ws.g[(14, C_DATA)], int)          # data de atualizacao vira hoje (serial)
        self.assertGreater(ws.g[(14, C_DATA)], 46000)

    def test_rebaixar_nao_muda_a_data(self):
        p, ws, _ = montar()
        antes = ws.g[(14, C_DATA)]
        p.promover(14, "Cabo", atualizar_data=False)
        self.assertEqual(ws.g[(14, C_DATA)], antes)

    def test_rebaixar_mudando_de_bloco_nao_muda_a_data(self):
        p, ws, _ = montar()
        antes = ws.g[(19, C_DATA)]
        final = p.promover(19, "3º Sargento", atualizar_data=False)
        self.assertEqual(ws.g[(final, C_DATA)], antes)

    def test_promover_muda_de_bloco_e_guarda_tudo(self):
        p, ws, _ = montar()
        ws.set(19, C_FUNCOES[0], True); ws.set(19, C_PUNICAO[0], True); ws.set(19, C_STATUS, "AUSÊNCIA")
        final = p.promover(19, "3º Sargento")          # Cabo da TOR vira sargento: sobe para o bloco de cima
        self.assertEqual(final, 12)
        self.assertEqual(ws.g[(12, C_NOME)], "Gil Eta")
        self.assertEqual(ws.g[(12, C_PATENTE)], "3º | Sargento")
        self.assertEqual(ws.g[(12, C_UNIDADE)], "TOR")
        self.assertIs(ws.g[(12, C_FUNCOES[0])], True)
        self.assertIs(ws.g[(12, C_PUNICAO[0])], True)
        self.assertEqual(ws.g[(12, C_STATUS)], "AUSÊNCIA")
        self.assertIsInstance(ws.g[(12, C_DATA)], int)          # data de atualizacao vira hoje
        self.assertGreater(ws.g[(12, C_DATA)], 46000)
        self.assertEqual(p.ids_da_planilha().count("8"), 1)     # nao duplicou
        self.assertEqual(ws.g[(20, C_NOME)], "Iris Iota")       # bloco TOR ficou certo
        self.assertEqual(p.buscar_por_id("9"), 20)

    def test_atualizar_cadastro_mesmo_bloco(self):
        p, ws, _ = montar()
        final = p.atualizar_cadastro(14, "66", "Fabi Nova", "RPM")
        self.assertEqual(ws.g[(final, C_ID)], "66")
        self.assertEqual(ws.g[(final, C_NOME)], "Fabi Nova")
        self.assertIsNone(p.buscar_por_id("6"))

    def test_atualizar_cadastro_troca_unidade_move_linha(self):
        p, ws, _ = montar()
        ws.set(14, C_PUNICAO[0], True)
        final = p.atualizar_cadastro(14, "6", "Fabi Zeta", "TOR")   # soldado da RPM vai para a TOR
        self.assertEqual(ws.g[(final, C_NOME)], "Fabi Zeta")
        self.assertEqual(ws.g[(final, C_UNIDADE)], "TOR")
        self.assertIs(ws.g[(final, C_PUNICAO[0])], True)
        self.assertEqual(p.ids_da_planilha().count("6"), 1)
        self.assertEqual(p.buscar_por_id("5"), 13)                 # RPM continua certa

    def test_trocar_id_historico(self):
        p, ws, sh = montar()
        ap = sh.add_worksheet("Bot_Apreensoes")
        for c, v in enumerate(["Protocolo", "Data", "ID", "Nome"], 1): ap.set(1, c, v)
        for r, (i, n) in enumerate([("5", "Edu Eps"), ("6", "Fabi"), ("5", "Edu Eps")], 2):
            ap.set(r, 1, r); ap.set(r, 3, i); ap.set(r, 4, n)
        cu = sh.add_worksheet("Bot_Cursos")
        for c, v in enumerate(["Data", "Curso", "Instrutor", "Participantes (ID)"], 1): cu.set(1, c, v)
        cu.set(2, 4, "6, 5, 77")
        self.assertEqual(p.trocar_id_historico("5", "55", "Edu Novo"), 3)
        self.assertEqual((ap.g[(2, 3)], ap.g[(2, 4)], ap.g[(4, 3)]), ("55", "Edu Novo", "55"))
        self.assertEqual(ap.g[(3, 3)], "6")                       # de outra pessoa: não mexe
        self.assertEqual(cu.g[(2, 4)], "6, 55, 77")

    def test_remover(self):
        p, ws, _ = montar()
        p.remover(13)
        self.assertEqual(ws.g[(13, C_NOME)], "Fabi Zeta")

    def test_status_e_punicao(self):
        p, ws, _ = montar()
        p.set_status(13, "AUSÊNCIA")
        self.assertEqual(ws.g[(13, C_STATUS)], "AUSÊNCIA")
        self.assertFalse(p.punicao_marcada(13, 1))
        p.marcar_punicao(13, 1)
        self.assertTrue(p.punicao_marcada(13, 1))
        self.assertFalse(p.punicao_marcada(13, 2))
        p.marcar_punicao(13, 2)
        self.assertIs(ws.g[(13, C_PUNICAO[1])], True)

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

    def test_exoneracao_cria_aba_se_nao_existe(self):
        p, ws, sh = montar()
        p.registrar_exoneracao("Edu Eps", "5", "Inatividade", "Karol", "BL 7 dia(s)")
        vals = sh.abas["Exoneração"].get_all_values()
        self.assertEqual(vals[0][:2], ["Nome", "ID"])
        self.assertEqual(vals[1][:3], ["Edu Eps", "5", "Inatividade"])
        self.assertEqual(vals[1][5], "BL 7 dia(s)")

    def test_bans(self):
        p, ws, sh = montar()
        agora = datetime.now(timezone.utc)
        p.salvar_ban(111, (agora - timedelta(days=1)).isoformat(), "A")
        p.salvar_ban(222, (agora + timedelta(days=1)).isoformat(), "B")
        self.assertEqual(p.bans_vencidos(), [(2, 111)])
        p.apagar_ban(2)
        self.assertEqual(p.bans_vencidos(), [])

    def test_ausencias_com_avaliacao(self):
        p, ws, sh = montar()
        agora = datetime.now(timezone.utc)
        self.assertEqual(p.nova_ausencia("5", "Edu Eps", (agora - timedelta(hours=1)).isoformat(), "viagem"), 1)
        self.assertEqual(p.nova_ausencia("6", "Fabi Zeta", (agora + timedelta(days=3)).isoformat(), "saúde"), 2)
        self.assertTrue(p.ausencia_ativa("5"))                  # pendente tambem bloqueia novo pedido
        self.assertEqual(p.ausencias_vencidas(), [])            # pendente nao "encerra"
        self.assertEqual([(x[1], x[2]) for x in p.pedidos_ausencia_vencidos()], [("1", "5")])
        linha, aus = p.ausencia(2)
        self.assertEqual((aus["id"], aus["status"]), ("6", "PENDENTE"))
        p.set_status_ausencia(linha, "ATIVA", "Karol")
        self.assertEqual(p.ausencia(2)[1]["status"], "ATIVA")
        l1, _ = p.ausencia(1)
        p.set_status_ausencia(l1, "ATIVA", "Karol")
        v = p.ausencias_vencidas()
        self.assertEqual([(x[1], x[2]) for x in v], [("1", "5")])
        p.encerrar_ausencia(v[0][0])
        self.assertFalse(p.ausencia_ativa("5"))
        self.assertTrue(p.ausencia_ativa("6"))
        self.assertEqual(p.ausencia(99), (None, None))

    def test_config_aprovadores(self):
        p, ws, sh = montar()
        self.assertEqual(p.aprovadores_extra(), {})
        self.assertTrue(p.adicionar_aprovador("registro", 123, "Karol"))
        self.assertFalse(p.adicionar_aprovador("registro", 123, "Karol"))
        p.adicionar_aprovador("todas", 456, "Karol")
        self.assertEqual(p.aprovadores_extra(), {"registro": {123}, "todas": {456}})
        self.assertEqual(p.remover_aprovador("registro", 123), 1)
        self.assertEqual(p.aprovadores_extra(), {"todas": {456}})

    def test_proteger_config_uma_vez(self):
        p, ws, sh = montar()
        self.assertTrue(p.proteger_config("robo@x.iam.gserviceaccount.com"))
        self.assertFalse(p.proteger_config("robo@x.iam.gserviceaccount.com"))
        prot = sh.abas["Bot_Config"].protegida[0]
        self.assertEqual(prot["editors"]["users"], ["robo@x.iam.gserviceaccount.com"])
        self.assertFalse(prot["warningOnly"])

    def test_log_advertencia(self):
        p, ws, sh = montar()
        p.log_advertencia("5", "Edu Eps", "P1", "atraso", "Karol")
        self.assertEqual(sh.abas["Bot_Advertencias"].get_all_values()[1][1:5], ["5", "Edu Eps", "P1", "atraso"])

    def test_log_promocao(self):
        p, ws, sh = montar()
        p.log_promocao("6", "Fabi Zeta", "RPM", "Soldado", "Cabo", "mérito", "Comandante", "Karol")
        self.assertEqual(sh.abas["Bot_Promocoes"].get_all_values()[1][1:],
                         ["6", "Fabi Zeta", "RPM", "Soldado", "Cabo", "mérito", "Comandante", "Karol"])

    def test_apreensoes(self):
        p, ws, sh = montar()
        t0 = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
        p1 = p.registrar_apreensao([("5", "Edu Eps", "RPM"), ("8", "Gil Eta", "TOR")], "armas", "link", "Edu",
                                   t0.isoformat())
        p2 = p.registrar_apreensao([("5", "Edu Eps", "RPM")], "drogas", "link", "Edu",
                                   (t0 + timedelta(days=8)).isoformat())
        self.assertEqual((p1, p2), (1, 2))
        semana = p.apreensoes_entre(t0 - timedelta(days=1), t0 + timedelta(days=6))
        self.assertEqual(sorted(r["id"] for r in semana), ["5", "8"])


if __name__ == "__main__":
    unittest.main()


class TestLayoutCPO(unittest.TestCase):
    """A coluna CPO (W) entra depois do G.C; o bot funciona com a planilha antes e depois dela."""
    def tearDown(self):
        from bot import planilha
        planilha.usar_layout(True)

    def test_detecta_layout(self):
        from bot import planilha
        cab = ["", "", "ID", "", "Nome", "", "Patentes", "", "Unidades", "", "", "", "", "", "", "",
               "A.B", "A.C", "M.D", "P.N", "APH", "G.C"]
        self.assertFalse(planilha.layout_tem_cpo(cab))
        self.assertTrue(planilha.layout_tem_cpo(cab + ["CPO"]))
        self.assertTrue(planilha.layout_tem_cpo([]))

    def test_layout_antigo_e_novo(self):
        from bot import planilha
        planilha.usar_layout(False)
        self.assertEqual((planilha.C_CURSOS, planilha.C_FUNCOES, planilha.C_PUNICAO, planilha.C_STATUS,
                          planilha.C_DATA, planilha.COL_AUX), ((17, 22), (24, 25), (27, 28), 30, 32, 34))
        planilha.usar_layout(True)
        self.assertEqual((planilha.C_CURSOS, planilha.C_FUNCOES, planilha.C_PUNICAO, planilha.C_STATUS,
                          planilha.C_DATA, planilha.COL_AUX), ((17, 23), (25, 26), (28, 29), 31, 33, 35))

    def test_nomes_cursos_com_cpo(self):
        p, ws, sh = montar()
        for k, n in enumerate(["A.B", "A.C", "M.D", "P.N", "APH", "G.C", "CPO"]):
            ws.set(5, 17 + k, n)
        self.assertEqual(p.nomes_cursos()[-1], "CPO")
        p.marcar_cursos(14, [6])
        self.assertEqual(ws.g[(14, 23)], True)


class TestOrdemContaFuncoes(unittest.TestCase):
    def test_gip_e_rh_contam_na_ordem(self):
        p, ws, sh = montar()
        # RPM 13-14: Edu e Fabi viram Soldados com os mesmos cursos; Fabi é do RH -> sobe
        ws.set(13, C_PATENTE, "︿ | Soldado ")
        ws.set(14, C_FUNCOES[1], True)
        p.ordenar_bloco_da_linha(13)
        self.assertEqual(ws.g[(13, C_NOME)], "Fabi Zeta")
        self.assertEqual(ws.g[(14, C_NOME)], "Edu Eps")

    def test_punicao_nao_conta(self):
        p, ws, sh = montar()
        ws.set(13, C_PATENTE, "︿ | Soldado ")
        ws.set(14, C_PUNICAO[0], True)
        p.ordenar_bloco_da_linha(13)
        self.assertEqual(ws.g[(13, C_NOME)], "Edu Eps")
