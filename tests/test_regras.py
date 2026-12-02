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
        self.assertEqual(grupo_bloco("Soldado", "GAT"), BLOCO_RPM)
        self.assertEqual(grupo_bloco("Cabo", "COTH"), BLOCO_TOR)
        self.assertEqual(grupo_bloco("Aluno", "GRR"), BLOCO_GRR)

    def test_blocos(self):
        self.assertEqual(localizar_blocos(["a", "b", "", "c", "", ""]), [(7, 8), (10, 10)])
        self.assertEqual(localizar_blocos(["a", "b"]), [(7, 8)])

    def test_comparar(self):
        self.assertEqual(comparar_ids({"1", "2", "10"}, {"2", "3"}), (["1", "10"], ["3"]))


if __name__ == "__main__":
    unittest.main()
