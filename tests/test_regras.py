import unittest
from bot.regras import *


class T(unittest.TestCase):
    def test_nome(self):
        self.assertEqual(validar_nome("Lucas  Alves")[0], "Lucas Alves")
        self.assertIsNotNone(validar_nome("lucas alves")[1])
        self.assertIsNotNone(validar_nome("Lucas")[1])
        self.assertIsNone(validar_nome("Maria da Silva")[1])
        self.assertIsNotNone(validar_nome("Lucas 2")[1])

    def test_id(self):
        self.assertEqual(validar_id(" 0123 ")[0], "123")
        self.assertIsNotNone(validar_id("12a")[1])
        self.assertIsNotNone(validar_id("")[1])

    def test_apelido(self):
        self.assertEqual(id_do_apelido("4065 | Lucas Alves"), "4065")
        self.assertIsNone(id_do_apelido("Lucas"))
        self.assertEqual(apelido("4065", "Lucas Alves"), "4065 | Lucas Alves")

    def test_patente(self):
        self.assertEqual(normalizar_patente("︿ | Cabo"), "Cabo")
        self.assertEqual(normalizar_patente("3º | Sargento"), "3º Sargento")
        self.assertEqual(normalizar_patente("✦✦✧ | Ten. Coronel"), "Ten. Coronel")
        self.assertEqual(normalizar_patente("✦✦✦ | Coronel"), "Coronel")
        self.assertEqual(normalizar_patente("🔰 | Aluno"), "Aluno")
        self.assertEqual(normalizar_patente("1º Tenente"), "1º Tenente")
        self.assertIsNone(normalizar_patente("Xis"))

    def test_duracao(self):
        self.assertEqual(parse_duracao("7 D")[0].days, 7)
        self.assertEqual(parse_duracao("7d")[0].days, 7)
        self.assertEqual(parse_duracao("2 M")[0].days, 60)
        self.assertEqual(parse_duracao("3 meses")[0].days, 90)
        self.assertIsNone(parse_duracao("abc")[0])
        self.assertIsNone(parse_duracao("0 d")[0])
        self.assertIsNone(parse_duracao("5 x")[0])

    def test_grupo(self):
        self.assertEqual(grupo_bloco("Major", "RPM"), BLOCO_OFICIAIS)
        self.assertEqual(grupo_bloco("3º Sargento", "GRR"), BLOCO_SARGENTOS)
        self.assertEqual(grupo_bloco("Cabo", "(C) GAT"), BLOCO_SARGENTOS)     # comandante sobe
        self.assertEqual(grupo_bloco("Soldado", "GAT"), "GAT")
        self.assertEqual(grupo_bloco("Soldado", "(R) PEN"), "PEN")
        self.assertEqual(grupo_bloco("Aluno", "GRR"), "GRR")

    def test_hierarquia(self):
        self.assertEqual(proxima_patente("Aluno"), "Soldado")
        self.assertEqual(proxima_patente("Soldado"), "Cabo")
        self.assertEqual(proxima_patente("Cabo"), "3º Sargento")
        self.assertEqual(proxima_patente("3º Sargento"), "2º Sargento")
        self.assertIsNone(proxima_patente("Coronel"))
        self.assertEqual(normalizar_patente("︿ | Soldado "), "Soldado")
        self.assertEqual(normalizar_patente("★ ★ | 1º Tenente"), "1º Tenente")
        self.assertEqual(normalizar_patente("△ | Subtenente"), "Subtenente")

    def test_identificar_blocos(self):
        L = lambda n, u: ["1", "", n, "", "x", "", u]
        linhas = [L("a", "Comando-Geral"), [], L("b", "(C) TOR"), [], L("c", "RPM"), L("d", "(C) RPM"),
                  [], [], L("e", "(R) PEN"), L("f", "PEN"), [], L("g", "GAT")]
        b = identificar_blocos(linhas)
        self.assertEqual(b, {"OFICIAIS": (7, 7), "SARGENTOS": (9, 9), "RPM": (11, 12), "PEN": (15, 16),
                             "GAT": (18, 18)})
        self.assertEqual(bloco_destino(b, "COTH"), None)
        self.assertEqual(bloco_destino(dict(b, TOR=(1, 2)), "COTH"), (1, 2))

    def test_ranking(self):
        regs = [{"protocolo": "1", "id": "5", "nome": "Edu", "unidade": "RPM"},
                {"protocolo": "1", "id": "5", "nome": "Edu", "unidade": "RPM"},     # repetido nao conta 2x
                {"protocolo": "2", "id": "5", "nome": "Edu", "unidade": "RPM"},
                {"protocolo": "2", "id": "6", "nome": "Ana", "unidade": "(C) RPM"},
                {"protocolo": "3", "id": "8", "nome": "Gil", "unidade": "TOR"}]
        self.assertEqual(ranking_por_unidade(regs),
                         {"RPM": [("Edu", "5", 2), ("Ana", "6", 1)], "TOR": [("Gil", "8", 1)]})
        from datetime import datetime
        ini, fim = semana_de(datetime(2026, 12, 9, 15, 30))   # quarta
        self.assertEqual((ini.day, ini.weekday(), fim.day, ini.hour), (7, 0, 14, 0))

    def test_blocos(self):
        self.assertEqual(localizar_blocos(["a", "b", "", "c", "", ""]), [(7, 8), (10, 10)])
        self.assertEqual(localizar_blocos(["a", "b"]), [(7, 8)])

    def test_comparar(self):
        self.assertEqual(comparar_ids({"1", "2", "10"}, {"2", "3"}), (["1", "10"], ["3"]))


class TestOrdemPorData(unittest.TestCase):
    def test_sem_curso_quem_entrou_antes_fica_em_cima(self):
        from datetime import datetime as dt
        from bot import regras as r
        hoje = dt(2026, 12, 7)
        self.assertLess(r._data_chave(46345, hoje), r._data_chave("07/12", hoje))      # 19/11 serial x texto
        self.assertLess(r._data_chave("19/11", hoje), r._data_chave("07/12", hoje))
        self.assertEqual(r._data_chave("07/12", hoje), r._data_chave(46363, hoje))
        self.assertEqual(r._data_chave("", hoje), (9999, 99, 99))
        velho = r.chave_ordem("🔰 | Aluno", "RPM", 0, 46345, "Zé Velho")
        novo = r.chave_ordem("🔰 | Aluno", "RPM", 0, 46363, "Ana Nova")
        com_curso = r.chave_ordem("🔰 | Aluno", "RPM", 1, 46363, "Bia Curso")
        self.assertLess(com_curso, velho)
        self.assertLess(velho, novo)


if __name__ == "__main__":
    unittest.main()
