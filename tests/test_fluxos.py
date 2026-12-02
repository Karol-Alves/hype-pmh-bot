"""Testes dos fluxos do bot (registro, exoneracao, advertencia, ausencia, rotinas)
usando dublês de Discord e planilha. Nada aqui fala com o Discord ou o Google."""
import asyncio
import os
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

from tests import fakes

os.environ.update(GUILD_ID="1", CHANNEL_REGISTRO_ID="10", CHANNEL_APROVACAO_ID="11",
                  CHANNEL_EXONERACOES_ID="12", CHANNEL_AUSENCIAS_LOG_ID="13", SHEET_ID="x",
                  DISCORD_TOKEN="t")
fakes.instalar_discord()
fakes.instalar_gspread()
for m in [m for m in sys.modules if m.startswith("bot.")]:
    sys.modules.pop(m)
from bot import config, main  # noqa: E402


class FakePlan:
    def __init__(self):
        self.ids = {"5": 13}
        self.chamadas = []
        self.falhar_exoneracao = False
        self.punicoes = set()
        self.extra = {}
        self.bans = []
        self.ausentes = []

    def _r(self, nome, *a):
        self.chamadas.append((nome,) + a)

    def buscar_por_id(self, id_): return self.ids.get(str(id_))
    def inserir(self, *a): self._r("inserir", *a); return 99
    def remover(self, l): self._r("remover", l)
    def registrar_exoneracao(self, *a):
        if self.falhar_exoneracao: raise RuntimeError("planilha fora")
        self._r("registrar_exoneracao", *a)
    def salvar_ban(self, *a): self._r("salvar_ban", *a)
    def aprovadores_extra(self): return self.extra
    def log_advertencia(self, *a): self._r("log_adv", *a)
    def punicao_marcada(self, l, n): return (l, n) in self.punicoes
    def marcar_punicao(self, l, n): self._r("marcar", l, n)
    def set_status(self, l, s): self._r("status", l, s)
    def ausencia_ativa(self, id_): return str(id_) in self.ausentes
    def nova_ausencia(self, *a): self._r("nova_ausencia", *a); return 7
    def bans_vencidos(self): return self.bans
    def apagar_ban(self, l): self._r("apagar_ban", l)
    def ausencias_vencidas(self): return self.ausentes_vencidas if hasattr(self, "ausentes_vencidas") else []
    def encerrar_ausencia(self, l): self._r("encerrar", l)
    def ids_da_planilha(self): return ["5", "77"]


def role(nome): return NS(name=nome)


def membro(id_=1, nick=None, roles=()):
    return NS(id=id_, nick=nick, display_name=nick or f"user{id_}", mention=f"<@{id_}>",
              roles=list(roles), add_roles=AsyncMock(), edit=AsyncMock())


def guild():
    g = MagicMock()
    g.ban, g.kick, g.unban = AsyncMock(), AsyncMock(), AsyncMock()
    g.roles = [role("Polícia"), role("︿ | Cabo"), role("RPM"), role("TOR"), role("Direção Hospital")]
    g.members = {}
    g.get_member = lambda i: g.members.get(i)
    g.fetch_member = AsyncMock()
    return g


def inter(user, g=None):
    i = MagicMock()
    i.user, i.guild = user, g or guild()
    i.response.send_message = AsyncMock(); i.response.defer = AsyncMock()
    i.response.send_modal = AsyncMock(); i.response.edit_message = AsyncMock()
    i.followup.send = AsyncMock(); i.edit_original_response = AsyncMock()
    return i


def canal():
    c = MagicMock(); c.send = AsyncMock(); c.id = 0
    return c


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.plan = FakePlan()
        main.bot.planilha = self.plan
        main.bot._cache_aprov = (0.0, {})
        main.bot._em_andamento.clear()
        self.c_aprov, self.c_exo, self.c_aus = canal(), canal(), canal()
        main.bot.canais = {11: self.c_aprov, 12: self.c_exo, 13: self.c_aus}
        self.g = guild()
        main.bot.guilds = {1: self.g}
        self.admin = membro(900, "1 | Admin Um", [role("✦✦✦ | Alto Comando")])
        self.comum = membro(901, "2 | Comum Dois", [role("Polícia")])


class TestPermissao(Base):
    async def test_cargos(self):
        pa = main.bot.pode_aprovar
        self.assertTrue(await pa(self.admin, "registro"))
        self.assertTrue(await pa(membro(2, roles=[role("RH")]), "registro"))
        self.assertTrue(await pa(membro(2, roles=[role("🩺 | Comando RH")]), "registro"))
        self.assertFalse(await pa(self.comum, "registro"))
        self.assertFalse(await pa(membro(2, roles=[role("Direção Hospital"), role("GRR")]), "registro"))

    async def test_extra_por_id(self):
        self.plan.extra = {"registro": {901}, "todas": {902}}
        self.assertTrue(await main.bot.pode_aprovar(self.comum, "registro"))
        self.assertFalse(await main.bot.pode_aprovar(self.comum, "exoneracao"))
        self.assertTrue(await main.bot.pode_aprovar(membro(902), "exoneracao"))

    def test_achar_cargo(self):
        self.assertEqual(main.achar_cargo(self.g, "Cabo").name, "︿ | Cabo")
        self.assertEqual(main.achar_cargo(self.g, "Polícia").name, "Polícia")
        self.assertIsNone(main.achar_cargo(self.g, "Coronel"))


class TestRegistro(Base):
    def modal(self, nome, id_):
        m = main.RegistroModal()
        m.nome, m.id_ = NS(value=nome), NS(value=id_)
        return m

    async def test_nome_invalido(self):
        i = inter(self.comum)
        await self.modal("lucas", "40").on_submit(i)
        self.assertIn("❌", i.response.send_message.call_args.args[0])

    async def test_id_duplicado(self):
        i = inter(self.comum)
        await self.modal("Lucas Alves", "5").on_submit(i)
        self.assertIn("já está registrado", i.followup.send.call_args.args[0])

    async def test_valido_abre_escolha(self):
        i = inter(self.comum)
        await self.modal("Lucas Alves", "40").on_submit(i)
        self.assertIsInstance(i.followup.send.call_args.kwargs["view"], main.EscolhaView)

    async def test_envio_exige_escolhas_e_posta_pedido(self):
        v = main.EscolhaView(901, "Lucas Alves", "40")
        i = inter(self.comum)
        await v.enviar(i, None)
        self.assertIn("Escolha", i.response.send_message.call_args.args[0])
        v.patente, v.unidade = "Soldado", "GAT"
        i2 = inter(self.comum)
        await v.enviar(i2, None)
        emb = self.c_aprov.send.call_args.kwargs["embed"]
        campos = {f.name: f.value for f in emb.fields}
        self.assertEqual((campos["Nome"], campos["ID"], campos["Patente"], campos["Unidade"]),
                         ("Lucas Alves", "40", "Soldado", "GAT"))
        self.assertEqual(emb.footer.text, "uid:901")

    def pedido(self, id_="40"):
        emb = main.discord.Embed(title="Pedido de registro")
        for k, v in (("Nome", "Lucas Alves"), ("ID", id_), ("Patente", "Cabo"), ("Unidade", "RPM"), ("Usuário", "<@901>")):
            emb.add_field(k, v)
        emb.set_footer(f"uid:901")
        msg = NS(id=555, embeds=[emb], edit=AsyncMock())
        return msg

    async def test_aprovar_sem_permissao(self):
        i = inter(self.comum); i.message = self.pedido()
        await main.AprovacaoView().aprovar(i, None)
        self.assertEqual([c for c in self.plan.chamadas if c[0] == "inserir"], [])

    async def test_aprovar_ok(self):
        alvo = membro(901)
        self.g.members[901] = alvo
        i = inter(self.admin, self.g); i.message = self.pedido()
        await main.AprovacaoView().aprovar(i, None)
        self.assertIn(("inserir", "40", "Lucas Alves", "Cabo", "RPM"), self.plan.chamadas)
        alvo.edit.assert_awaited_with(nick="40 | Lucas Alves", reason="Registro aprovado")
        nomes = sorted(r.name for r in alvo.add_roles.call_args.args)
        self.assertEqual(nomes, ["Polícia", "RPM", "︿ | Cabo"])
        i.message.edit.assert_awaited()

    async def test_aprovar_id_duplicado_nao_insere(self):
        self.g.members[901] = membro(901)
        i = inter(self.admin, self.g); i.message = self.pedido(id_="5")
        await main.AprovacaoView().aprovar(i, None)
        self.assertEqual([c for c in self.plan.chamadas if c[0] == "inserir"], [])
        self.assertIn("já existe", i.followup.send.call_args.args[0])

    async def test_aprovar_gat_da_cargo_da_unidade_mae(self):
        g = self.g
        alvo = membro(901); g.members[901] = alvo
        msg = self.pedido(); msg.embeds[0].fields[3].value = "COTH"
        i = inter(self.admin, g); i.message = msg
        await main.AprovacaoView().aprovar(i, None)
        self.assertIn("TOR", [r.name for r in alvo.add_roles.call_args.args])

    async def test_recusar(self):
        i = inter(self.admin); i.message = self.pedido()
        await main.AprovacaoView().recusar(i, None)
        i.response.edit_message.assert_awaited()
        self.assertEqual([c for c in self.plan.chamadas if c[0] == "inserir"], [])


class TestExoneracao(Base):
    async def rodar(self, **kw):
        alvo = membro(5, "5 | Edu Eps"); self.alvo = alvo
        i = inter(self.admin, self.g)
        args = dict(pessoa=alvo, motivo="Inatividade", tem_bl=False, duracao=None); args.update(kw)
        t = asyncio.create_task(main.exoneracao(i, **args))
        for _ in range(50):
            await asyncio.sleep(0)
            if i.followup.send.await_count: break
        if i.followup.send.await_count:
            await i.followup.send.call_args.kwargs["view"].sim(inter(self.admin), None)
        await t
        return i

    async def test_sem_permissao(self):
        i = inter(self.comum)
        await main.exoneracao(i, membro(5), "x", False, None)
        self.assertIn("não pode", i.response.send_message.call_args.args[0])

    async def test_bl_exige_duracao_valida(self):
        i = inter(self.admin)
        await main.exoneracao(i, membro(5, "5 | A B"), "x", True, None)
        self.assertIn("duração", i.response.send_message.call_args.args[0].lower())
        i = inter(self.admin)
        await main.exoneracao(i, membro(5, "5 | A B"), "x", True, "abc")
        self.assertIn("❌", i.response.send_message.call_args.args[0])

    async def test_sem_bl_expulsa_e_remove(self):
        await self.rodar()
        self.g.kick.assert_awaited(); self.g.ban.assert_not_awaited()
        self.assertIn(("remover", 13), self.plan.chamadas)
        self.assertTrue(any(c[0] == "registrar_exoneracao" for c in self.plan.chamadas))
        self.assertEqual(self.c_exo.send.call_args.args[0], "- Nome: Edu Eps\n- ID: 5\n- Motivo: Inatividade")

    async def test_com_bl_bane_e_agenda_desban(self):
        await self.rodar(tem_bl=True, duracao="7 D")
        self.g.ban.assert_awaited(); self.g.kick.assert_not_awaited()
        self.assertTrue(any(c[0] == "salvar_ban" and c[1] == 5 for c in self.plan.chamadas))

    async def test_falha_planilha_nao_toca_discord(self):
        self.plan.falhar_exoneracao = True
        await self.rodar()
        self.g.kick.assert_not_awaited(); self.g.ban.assert_not_awaited()
        self.assertEqual(self.c_exo.send.await_count, 0)

    async def test_cancelar(self):
        alvo = membro(5, "5 | Edu Eps"); i = inter(self.admin, self.g)
        t = asyncio.create_task(main.exoneracao(i, alvo, "x", False, None))
        for _ in range(50):
            await asyncio.sleep(0)
            if i.followup.send.await_count: break
        await i.followup.send.call_args.kwargs["view"].nao(inter(self.admin), None)
        await t
        self.g.kick.assert_not_awaited()


class TestAdvertencia(Base):
    def nivel(self, v): return NS(value=v)

    async def test_verbal_so_registra(self):
        i = inter(self.admin, self.g)
        await main.advertencia(i, membro(5, "5 | Edu Eps"), self.nivel("Verbal"), "atraso")
        self.assertFalse(any(c[0] == "marcar" for c in self.plan.chamadas))
        self.assertTrue(any(c[0] == "log_adv" for c in self.plan.chamadas))

    async def test_p1_marca_e_nao_duplica(self):
        i = inter(self.admin, self.g)
        await main.advertencia(i, membro(5, "5 | Edu Eps"), self.nivel("P1"), "atraso")
        self.assertIn(("marcar", 13, 1), self.plan.chamadas)
        self.plan.chamadas.clear(); self.plan.punicoes.add((13, 1))
        await main.advertencia(inter(self.admin, self.g), membro(5, "5 | Edu Eps"), self.nivel("P1"), "x")
        self.assertFalse(any(c[0] == "marcar" for c in self.plan.chamadas))

    async def test_sem_permissao_e_fora_da_planilha(self):
        i = inter(self.comum, self.g)
        await main.advertencia(i, membro(5, "5 | Edu Eps"), self.nivel("P1"), "x")
        self.assertIn("não pode", i.response.send_message.call_args.args[0])
        i = inter(self.admin, self.g)
        await main.advertencia(i, membro(8, "99 | Fora Dela"), self.nivel("P1"), "x")
        self.assertIn("Não achei", i.followup.send.call_args.args[0])

    async def test_p3_so_gera_pedido_e_exonera_apos_aprovar(self):
        alvo = membro(5, "5 | Edu Eps"); self.g.members[5] = alvo
        i = inter(self.admin, self.g)
        await main.advertencia(i, alvo, self.nivel("P3"), "reincidência", tem_bl=True, duracao="2 M")
        self.g.kick.assert_not_awaited(); self.g.ban.assert_not_awaited()      # NUNCA exonera sozinho
        emb = self.c_aprov.send.call_args.kwargs["embed"]
        msg = NS(id=777, embeds=[emb], edit=AsyncMock())
        # quem nao pode aprovar
        i2 = inter(self.comum, self.g); i2.message = msg
        await main.ExoneracaoP3View().aprovar(i2, None)
        self.g.ban.assert_not_awaited()
        # aprovador
        i3 = inter(self.admin, self.g); i3.message = msg
        await main.ExoneracaoP3View().aprovar(i3, None)
        self.g.ban.assert_awaited()
        self.assertIn(("remover", 13), self.plan.chamadas)


class TestAusenciaERotinas(Base):
    async def test_ausencia(self):
        i = inter(self.comum, self.g); self.comum.nick = "5 | Edu Eps"
        await main.ausencia(i, "7 D", "viagem")
        self.assertIn(("status", 13, "AUSENTE"), self.plan.chamadas)
        self.assertIn("#7", self.c_aus.send.call_args.args[0])

    async def test_ausencia_invalida_e_duplicada(self):
        i = inter(self.comum, self.g); self.comum.nick = "5 | Edu Eps"
        await main.ausencia(i, "xx", "viagem")
        self.assertIn("❌", i.response.send_message.call_args.args[0])
        self.plan.ausentes = ["5"]
        i = inter(self.comum, self.g)
        await main.ausencia(i, "7 D", "viagem")
        self.assertIn("já tem", i.followup.send.call_args.args[0])

    async def test_fim_da_ausencia_volta_ativo(self):
        self.plan.ausentes_vencidas = [(2, "1", "5")]
        await main.encerrar_ausencias.coro()
        self.assertIn(("status", 13, "ATIVO"), self.plan.chamadas)
        self.assertIn(("encerrar", 2), self.plan.chamadas)

    async def test_desbanimento(self):
        self.plan.bans = [(2, 111), (3, 222)]
        await main.desbanir_vencidos.coro()
        self.assertEqual(self.g.unban.await_count, 2)
        apagadas = [c[1] for c in self.plan.chamadas if c[0] == "apagar_ban"]
        self.assertEqual(apagadas, [3, 2])     # de baixo para cima, para nao deslocar linhas

    async def test_conferencia(self):
        cargo_membros = [membro(1, "5 | Edu Eps"), membro(2, "9 | Novo Sem Planilha"), membro(3, "semid")]
        self.g.roles[0].members = cargo_membros
        await main.conferencia_diaria.coro()
        txt = self.c_aprov.send.call_args.args[0]
        self.assertIn("(9)", txt); self.assertIn("77", txt); self.assertIn("<@3>", txt)


if __name__ == "__main__":
    unittest.main()
