"""Testes dos fluxos do bot (registro, exoneracao, advertencia, ausencia, rotinas)
usando dublês de Discord e planilha. Nada aqui fala com o Discord ou o Google."""
import asyncio
import os
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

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
        self.aus = {}
        self.regs_apreensao = []
        self.linha_info = {"id": "5", "nome": "Edu Eps", "patente": "Soldado", "patente_txt": "︿ | Soldado ",
                           "unidade": "RPM", "cursos": [True] * 4 + [False, False], "status": "ATIVO"}

    def _r(self, nome, *a):
        self.chamadas.append((nome,) + a)

    def buscar_por_id(self, id_): return self.ids.get(str(id_))
    def inserir(self, *a): self._r("inserir", *a); return 99
    def marcar_police_pass(self, l): self._r("police_pass", l)
    def atualizar_cadastro(self, *a): self._r("atualizar", *a); return 30
    def trocar_id_historico(self, *a): self._r("historico", *a); return 4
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
    def nomes_por_id(self): return {"5": "Edu Eps", "77": "Sete Sete"}
    # ausencia com avaliacao
    def ausencia(self, proto): return self.aus.get(str(proto), (None, None))
    def set_status_ausencia(self, l, st, quem=None): self._r("status_aus", l, st)
    def pedidos_ausencia_vencidos(self): return getattr(self, "pend_vencidos", [])
    # promocao
    def ler_linha(self, l): return dict(self.linha_info)
    def promover(self, l, nova, atualizar_data=True):
        self._r("promover", l, nova); self.data_atualizada = atualizar_data; return 21
    def log_promocao(self, *a): self._r("log_promo", *a)
    def log_rebaixamento(self, *a): self._r("log_rebx", *a)
    # aprovadores
    def adicionar_aprovador(self, f, uid, quem): self._r("add_aprov", f, uid); return True
    def remover_aprovador(self, f, uid): self._r("rem_aprov", f, uid); return 1
    # apreensoes
    def registrar_apreensao(self, oficiais, desc, prova, quem, quando): self._r("apreensao", oficiais, prova); return 3
    def apreensoes_entre(self, a, b): return self.regs_apreensao
    def apreensoes_de(self, id_): return [main.datetime.now(main.timezone.utc)] * 3
    # cursos
    def nomes_cursos(self): return ["A.B", "A.C", "M.D", "P.N", "APH", "G.C"]
    def marcar_cursos(self, l, idx): self._r("cursos", l, list(idx))
    def log_curso(self, *a): self._r("log_curso", *a)
    def ordenar_bloco_da_linha(self, l): self._r("ordenar", l)
    def sem_cursos_basicos(self): return getattr(self, "pend_cursos", [])
    def ids_em_ausencia(self): return getattr(self, "ausentes", set())


def role(nome): return NS(name=nome)


def membro(id_=1, nick=None, roles=()):
    return NS(id=id_, nick=nick, display_name=nick or f"user{id_}", mention=f"<@{id_}>",
              roles=list(roles), add_roles=AsyncMock(), remove_roles=AsyncMock(), edit=AsyncMock())


class _Emoji:
    def __init__(self, name, id_):
        self.name, self.id = name, id_

    def __str__(self):
        return "<:%s:%d>" % (self.name, self.id)


def guild():
    g = MagicMock()
    g.id = 1
    g.ban, g.kick, g.unban = AsyncMock(), AsyncMock(), AsyncMock()
    g.roles = [role("Polícia"), role("︽ | Cabo"), role("︿ | Soldado"), role("RPM"), role("TOR"),
               role("Direção Hospital")]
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
        self.assertEqual(main.achar_cargo(self.g, "Cabo").name, "︽ | Cabo")
        self.assertEqual(main.achar_cargo(self.g, "Polícia").name, "Polícia")
        self.assertIsNone(main.achar_cargo(self.g, "Coronel"))


class TestRegistro(Base):
    def modal(self, nome, id_, autorizado="1323 | Rita"):
        m = main.RegistroModal()
        m.nome, m.id_, m.autorizado = NS(value=nome), NS(value=id_), NS(value=autorizado)
        return m

    async def test_sem_autorizado_por(self):
        i = inter(self.comum)
        await self.modal("Lucas Alves", "40", "  ").on_submit(i)
        self.assertIn("quem autorizou", i.response.send_message.call_args.args[0])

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
        v = i.followup.send.call_args.kwargs["view"]
        self.assertIsInstance(v, main.EscolhaView)
        self.assertEqual(v.autorizado, "1323 | Rita")

    async def test_envio_exige_escolhas_e_posta_pedido(self):
        v = main.EscolhaView(901, "Lucas Alves", "40", "1323 | Rita")
        i = inter(self.comum)
        await v.enviar(i, None)
        self.assertIn("Escolha", i.response.send_message.call_args.args[0])
        v.patente, v.unidade = "Soldado", "GAT"
        i2 = inter(self.comum)
        await v.enviar(i2, None)                                    # falta dizer se é Police Pass
        self.assertIn("Police Pass", i2.response.send_message.call_args.args[0])
        self.c_aprov.send.assert_not_called()
        v.police_pass = "Sim"
        i2 = inter(self.comum)
        await v.enviar(i2, None)
        emb = self.c_aprov.send.call_args.kwargs["embed"]
        campos = {f.name: f.value for f in emb.fields}
        self.assertEqual((campos["Nome"], campos["ID"], campos["Patente"], campos["Unidade"], campos["Police Pass"]),
                         ("Lucas Alves", "40", "Soldado", "GAT", "Sim"))
        self.assertEqual(campos["Autorizado por"], "1323 | Rita")
        self.assertEqual(emb.footer.text, "uid:901")

    def pedido(self, id_="40", unidade="RPM", police_pass="Não"):
        emb = main.discord.Embed(title="Pedido de registro")
        for k, v in (("Nome", "Lucas Alves"), ("ID", id_), ("Patente", "Cabo"), ("Unidade", unidade),
                     ("Police Pass", police_pass), ("Usuário", "<@901>")):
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
        self.assertEqual(nomes, ["Polícia", "RPM", "︽ | Cabo"])
        i.message.edit.assert_awaited()

    async def test_aprovado_aparece_no_canal_de_registro(self):
        c_reg = canal(); main.bot.canais[10] = c_reg
        antigo = main.bot.user; self.addCleanup(setattr, main.bot, "user", antigo); main.bot.user = NS(id=1)
        painel = NS(author=NS(id=1), embeds=[NS(title="📋 Registro - Polícia Militar Hype")], content="",
                    delete=AsyncMock())
        async def hist(limit=None):
            yield painel
        c_reg.history = hist
        self.g.members[901] = membro(901)
        i = inter(self.admin, self.g); i.message = self.pedido()
        await main.AprovacaoView().aprovar(i, None)
        pub = c_reg.send.call_args_list[0].kwargs["embed"]
        self.assertEqual(pub.title, "📝 Novo registro na PM")
        painel.delete.assert_awaited()                              # painel antigo some...
        self.assertIsInstance(c_reg.send.call_args.kwargs["view"], main.RegistroView)   # ...e volta embaixo
        c = {f.name: f.value for f in pub.fields}
        self.assertEqual((c["Policial"], c["ID"], c["Patente"]), ("<@901>", "40", "Cabo"))

    async def test_police_pass_da_cargo_e_pinta_id(self):
        self.g.roles.append(role("👮 | Police Pass"))
        alvo = membro(901); self.g.members[901] = alvo
        i = inter(self.admin, self.g); i.message = self.pedido(police_pass="Sim")
        await main.AprovacaoView().aprovar(i, None)
        self.assertIn("👮 | Police Pass", [r.name for r in alvo.add_roles.call_args.args])
        self.assertIn(("police_pass", 99), self.plan.chamadas)
        # quem não é Police Pass não ganha cargo nem cor
        self.plan.chamadas.clear(); self.plan.ids.pop("40", None)
        alvo = membro(901); self.g.members[901] = alvo
        i = inter(self.admin, self.g); i.message = self.pedido(police_pass="Não")
        await main.AprovacaoView().aprovar(i, None)
        self.assertNotIn("👮 | Police Pass", [r.name for r in alvo.add_roles.call_args.args])
        self.assertFalse(any(c[0] == "police_pass" for c in self.plan.chamadas))

    async def test_atualizar_dados_pede_e_rh_aprova(self):
        self.plan.ids["5"] = 13
        self.comum.nick = "5 | Edu Eps"
        i = inter(self.comum, self.g)
        await main.RegistroView().atualizar(i, None)
        view = i.response.send_message.call_args.kwargs["view"]
        self.assertEqual(view.unidade_atual, "RPM")
        view.unidade = "GAT"
        i = inter(self.comum, self.g)
        await view.continuar(i, None)
        modal = i.response.send_modal.call_args.args[0]
        modal.nome, modal.id_novo = NS(value="Edu  Novo"), NS(value="55")
        modal.autorizado = NS(value="")
        i = inter(self.comum, self.g)
        await modal.on_submit(i)
        self.assertIn("quem autorizou", i.response.send_message.call_args.args[0])
        modal.autorizado = NS(value="1323 |  Rita")
        i = inter(self.comum, self.g)
        await modal.on_submit(i)
        emb = self.c_aprov.send.call_args.kwargs["embed"]
        c = {f.name: f.value for f in emb.fields}
        self.assertEqual(c["Autorizado por"], "1323 | Rita")
        self.assertEqual(c["ID"], "~~5~~ → **55**")
        self.assertEqual(c["Unidade"], "~~RPM~~ → **GAT**")
        # RH aprova: planilha, apelido e cargo de unidade
        alvo = membro(901, "5 | Edu Eps", [role("RPM")]); self.g.members[901] = alvo
        self.g.roles += [role("RPM"), role("GAT")]
        emb.footer.text = emb.footer.text.replace(f"uid:{self.comum.id}", "uid:901")
        i = inter(self.admin, self.g); i.message = NS(id=777, embeds=[emb], edit=AsyncMock())
        await main.AtualizacaoView().aprovar(i, None)
        self.assertIn(("atualizar", 13, "55", "Edu Novo", "GAT"), self.plan.chamadas)
        self.assertIn(("historico", "5", "55", "Edu Novo"), self.plan.chamadas)
        alvo.edit.assert_awaited_with(nick="55 | Edu Novo", reason="Atualização de cadastro")
        self.assertEqual([r.name for r in alvo.remove_roles.call_args.args], ["RPM"])
        self.assertEqual(alvo.add_roles.call_args.args[0].name, "GAT")

    async def test_atualizar_dados_sem_mudanca_e_sem_registro(self):
        self.comum.nick = "sem id"
        i = inter(self.comum, self.g)
        await main.RegistroView().atualizar(i, None)
        self.assertIn("Não te achei", i.response.send_message.call_args.args[0])
        self.plan.ids["5"] = 13
        modal = main.AtualizarModal(self.plan.linha_info, "RPM", "RPM")
        modal.nome, modal.id_novo, modal.autorizado = NS(value="Edu Eps"), NS(value="5"), NS(value="Rita")
        i = inter(self.comum, self.g)
        await modal.on_submit(i)
        self.assertIn("Nada mudou", i.response.send_message.call_args.args[0])

    async def test_aprovar_id_duplicado_nao_insere(self):
        self.g.members[901] = membro(901)
        i = inter(self.admin, self.g); i.message = self.pedido(id_="5")
        await main.AprovacaoView().aprovar(i, None)
        self.assertEqual([c for c in self.plan.chamadas if c[0] == "inserir"], [])
        self.assertIn("já está na planilha", i.followup.send.call_args.args[0])

    async def test_aprovar_gat_da_cargo_gat(self):
        g = self.g
        g.roles.append(role("🚁 GAT")); g.roles.append(role("Comando - GAT"))
        alvo = membro(901); g.members[901] = alvo
        msg = self.pedido(); msg.embeds[0].fields[3].value = "GAT"
        i = inter(self.admin, g); i.message = msg
        await main.AprovacaoView().aprovar(i, None)
        nomes = [r.name for r in alvo.add_roles.call_args.args]
        self.assertIn("🚁 GAT", nomes)
        self.assertNotIn("RPM", nomes)
        self.assertNotIn("Comando - GAT", nomes)

    def test_painel_sem_coth(self):
        self.assertEqual(main.regras.UNIDADES_REGISTRO, ["RPM", "TOR", "GRR", "GAT", "PENAL"])

    async def test_aprovar_penal_grava_pen_e_da_cargo_penal(self):
        self.g.roles.append(role("PENAL"))
        alvo = membro(901); self.g.members[901] = alvo
        i = inter(self.admin, self.g); i.message = self.pedido(unidade="PENAL")
        await main.AprovacaoView().aprovar(i, None)
        ins = [c for c in self.plan.chamadas if c[0] == "inserir"][0]
        self.assertEqual(ins[-1], "PEN")
        self.assertIn("PENAL", [r.name for r in alvo.add_roles.call_args.args])

    async def test_recusar(self):
        i = inter(self.admin); i.message = self.pedido()
        await main.AprovacaoView().recusar(i, None)
        modal = i.response.send_modal.call_args.args[0]          # pede o motivo
        i2 = inter(self.admin)
        await modal.ao_enviar(i2, "ID errado")
        i.message.edit.assert_awaited()
        res = [f.value for f in i.message.embeds[0].fields if f.name == "Resultado"][0]
        self.assertIn("ID errado", res)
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
        self.assertIn("Só o RH", i.response.send_message.call_args.args[0])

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
        self.assertEqual(self.c_exo.send.call_args.args[0],
                         "**EXONERAÇÃO**\n- Nome: Edu Eps\n- ID: 5\n- Motivo: Inatividade\n- Responsável: <@900>")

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
        self.assertIn("Só o RH", i.response.send_message.call_args.args[0])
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
    async def test_ausencia_vira_pedido_sem_mexer_na_planilha(self):
        i = inter(self.comum, self.g); self.comum.nick = "5 | Edu Eps"
        await main.ausencia(i, 7, "viagem")
        self.assertFalse(any(c[0] == "status" for c in self.plan.chamadas))   # so vale depois do RH
        emb = self.c_aus.send.call_args.kwargs["embed"]
        self.assertEqual(emb.title, "🗓️ Pedido de ausência #7")
        self.assertTrue(emb.footer.text.startswith("aus:7|"))
        self.assertIsInstance(self.c_aus.send.call_args.kwargs["view"], main.AusenciaView)
        self.assertIn("depois que o RH validar", i.followup.send.call_args.args[0])

    def msg_aus(self, proto="7"):
        emb = main.discord.Embed(title=f"Pedido de ausência #{proto}")
        emb.set_footer(f"aus:{proto}|uid:901")
        return NS(id=800, embeds=[emb], edit=AsyncMock())

    async def test_rh_valida_e_planilha_fica_ausencia(self):
        futuro = (main.datetime.now(main.timezone.utc) + main.timedelta(days=3)).isoformat()
        self.plan.aus = {"7": (4, {"id": "5", "nome": "Edu", "ate": futuro, "status": "PENDENTE"})}
        i = inter(self.comum, self.g); i.message = self.msg_aus()
        await main.AusenciaView().validar(i, None)
        self.assertEqual(self.plan.chamadas, [])                               # policial comum nao avalia
        self.c_pub = canal(); self.c_pub.name = "🗓️・registrar-ausência"
        self.g.text_channels = [self.c_pub]
        i = inter(self.admin, self.g); i.message = self.msg_aus()
        i.message.embeds[0].add_field(name="Tempo", value="3 dias (até x)")
        await main.AusenciaView().validar(i, None)
        self.assertIn(("status", 13, "AUSÊNCIA"), self.plan.chamadas)
        self.assertIn(("status_aus", 4, "ATIVA"), self.plan.chamadas)
        i.message.edit.assert_awaited()
        pub = self.c_pub.send.call_args.kwargs["embed"]             # todos veem no #registrar-ausência
        self.assertEqual(pub.title, "🗓️ Ausência registrada")
        c = {f.name: f.value for f in pub.fields}
        self.assertEqual(c["Policial"], "<@901>")
        self.assertEqual(c["ID"], "5")
        self.assertEqual(c["Tempo"], "3 dias")

    async def test_rh_recusa_nao_mexe_na_planilha(self):
        futuro = (main.datetime.now(main.timezone.utc) + main.timedelta(days=3)).isoformat()
        self.plan.aus = {"7": (4, {"id": "5", "nome": "Edu", "ate": futuro, "status": "PENDENTE"})}
        i = inter(self.admin, self.g); i.message = self.msg_aus()
        await main.AusenciaView().recusar(i, None)
        modal = i.response.send_modal.call_args.args[0]
        await modal.ao_enviar(inter(self.admin, self.g), "sem justificativa")
        self.assertEqual(self.plan.chamadas, [("status_aus", 4, "RECUSADA")])

    async def test_ja_avaliada_nao_repete(self):
        self.plan.aus = {"7": (4, {"id": "5", "nome": "Edu", "ate": "2099-01-01T00:00:00+00:00", "status": "ATIVA"})}
        i = inter(self.admin, self.g); i.message = self.msg_aus()
        await main.AusenciaView().validar(i, None)
        self.assertEqual(self.plan.chamadas, [])
        self.assertIn("não está mais pendente", i.followup.send.call_args.args[0])

    async def test_ausencia_invalida_e_duplicada(self):
        i = inter(self.comum, self.g); self.comum.nick = "5 | Edu Eps"
        await main.ausencia(i, 0, "viagem")
        self.assertIn("❌", i.response.send_message.call_args.args[0])
        await main.ausencia(i, 22, "viagem")
        self.assertIn("1 a 21", i.response.send_message.call_args.args[0])
        self.plan.ausentes = ["5"]
        i = inter(self.comum, self.g)
        await main.ausencia(i, 7, "viagem")
        self.assertIn("já tem", i.followup.send.call_args.args[0])

    async def test_botao_pedir_ausencia_abre_formulario_e_envia(self):
        self.comum.nick = "5 | Edu Eps"
        i = inter(self.comum, self.g)
        await main.PedirAusenciaView().abrir(i, None)
        modal = i.response.send_modal.call_args.args[0]
        self.assertIsInstance(modal, main.AusenciaModal)
        modal.dias, modal.motivo = NS(value=" 3 dias"), NS(value="viagem")
        i = inter(self.comum, self.g)
        await modal.on_submit(i)
        emb = self.c_aus.send.call_args.kwargs["embed"]
        self.assertEqual(emb.title, "🗓️ Pedido de ausência #7")
        self.assertIn("3 dias", [f.value for f in emb.fields if f.name == "Tempo"][0])

    async def test_sem_cargo_policia_nao_pede_ausencia(self):
        de_fora = membro(950, "9 | Fulano", [])
        i = inter(de_fora, self.g)
        await main.PedirAusenciaView().abrir(i, None)
        i.response.send_modal.assert_not_called()
        self.assertIn("não tem permissão", i.response.send_message.call_args.args[0])
        i = inter(de_fora, self.g)
        await main.ausencia(i, 3, "viagem")
        self.assertIn("não tem permissão", i.response.send_message.call_args.args[0])
        self.c_aus.send.assert_not_called()

    async def test_fim_da_ausencia_volta_ativo_e_pedido_expira(self):
        self.plan.ausentes_vencidas = [(2, "1", "5")]
        self.plan.pend_vencidos = [(3, "2", "6")]
        await main.encerrar_ausencias.coro()
        self.assertIn(("status", 13, "ATIVO"), self.plan.chamadas)
        self.assertIn(("encerrar", 2), self.plan.chamadas)
        self.assertIn(("status_aus", 3, "EXPIRADA"), self.plan.chamadas)

    async def test_desbanimento(self):
        self.plan.bans = [(2, 111), (3, 222)]
        await main.desbanir_vencidos.coro()
        self.assertEqual(self.g.unban.await_count, 2)
        apagadas = [c[1] for c in self.plan.chamadas if c[0] == "apagar_ban"]
        self.assertEqual(apagadas, [3, 2])     # de baixo para cima, para nao deslocar linhas

    async def test_conferencia(self):
        cargo_membros = [membro(1, "5 | Edu Eps"), membro(2, "9 | Novo Sem Planilha"), membro(3, "semid"),
                         membro(4, "CMP | Trufa", [role("HYPE | STAFF")]), membro(6, "101 | Staff Um", [role("HYPE | STAFF")])]
        self.g.roles[0].members = cargo_membros
        await main.conferencia_diaria.coro()
        emb = self.c_aprov.send.call_args.kwargs["embed"]
        txt = "\n".join(f"{f.name}\n{f.value}" for f in emb.fields)
        self.assertIn("<@2> · ID 9", txt); self.assertIn("77 | Sete Sete", txt); self.assertIn("<@3>", txt)
        self.assertNotIn("<@4>", txt); self.assertNotIn("ID 101", txt)     # staff fica de fora


class TestCanalPorNome(Base):
    def test_nome_com_emoji_e_acento(self):
        aprov = NS(name="📋・aprovações-bot", id=50); logs = NS(name="logs-gerais", id=51)
        self.g.text_channels = [logs, aprov]
        self.assertIs(main.canal("aprovacoes-bot"), aprov)
        self.assertIs(main.canal("aprovações"), aprov)
        self.assertIsNone(main.canal("nao-existe"))
        self.assertIs(main.canal(11), self.c_aprov)
        self.assertIsNone(main.canal(None))


class TestAprovador(Base):
    def ch(self, v): return NS(value=v)

    async def test_so_cargo_mexe(self):
        self.plan.extra = {"todas": {901}}           # nem quem esta na lista extra pode mexer na lista
        i = inter(self.comum, self.g)
        await main.aprovador(i, self.ch("adicionar"), self.ch("registro"), membro(5))
        self.assertIn("Só quem tem cargo", i.response.send_message.call_args.args[0])
        self.assertEqual(self.plan.chamadas, [])

    async def test_adicionar_remover(self):
        i = inter(self.admin, self.g)
        await main.aprovador(i, self.ch("adicionar"), self.ch("promocao"), membro(5))
        self.assertIn(("add_aprov", "promocao", 5), self.plan.chamadas)
        await main.aprovador(inter(self.admin, self.g), self.ch("remover"), self.ch("promocao"), membro(5))
        self.assertIn(("rem_aprov", "promocao", 5), self.plan.chamadas)


class TestPromocao(Base):
    async def pedir_pelo_painel(self, alvo):
        alvo.joined_at = main.datetime.now(main.timezone.utc) - main.timedelta(days=60)
        with patch.object(main, "canal_de", lambda chave, g=None, o=main.canal_de:
                          self.c_aprov if chave == "pedidos_promocao" else o(chave, g)):
            await main.SolicitarPromocaoView().solicitar(inter(alvo, self.g), None)

    async def test_quem_pode_usar(self):
        i = inter(self.comum, self.g)
        await main.promocao(i, membro(5, "5 | Edu Eps"), membro(900), "mérito")
        self.assertIn("Só o Comando", i.response.send_message.call_args.args[0])
        self.assertFalse(any(c[0] == "promover" for c in self.plan.chamadas))
        await main.promocao(inter(self.admin, self.g), membro(5, "5 | Edu Eps"), membro(900), "mérito")
        self.assertIn(("promover", 13, "Cabo"), self.plan.chamadas)          # Alto Comando: direto

    async def test_comando_de_unidade_vai_para_o_rh(self):
        cmt = membro(902, "3 | Cmt Gat", [role("Comando - GAT")])
        i = inter(cmt, self.g)
        await main.promocao(i, membro(5, "5 | Edu Eps"), membro(900), "mérito")
        self.assertFalse(any(c[0] == "promover" for c in self.plan.chamadas))
        emb = self.c_aprov.send.call_args.kwargs["embed"]
        c = {f.name: f.value for f in emb.fields}
        self.assertEqual((c["De"], c["Para"]), ("Soldado", "Cabo"))
        self.assertIn("aprovação do RH", i.followup.send.call_args.args[0])

    async def test_rh_promove_direto_sem_aprovacao(self):
        alvo = membro(5, "5 | Edu Eps", [self.g.roles[2]]); self.g.members[5] = alvo
        rh = membro(903, "4 | Rh Quatro", [role("🩺 | RH")])
        i = inter(rh, self.g)
        await main.promocao(i, alvo, membro(900), "mérito")
        self.assertIn(("promover", 13, "Cabo"), self.plan.chamadas)
        self.assertEqual(self.c_aprov.send.await_count, 0)        # nada vai para aprovação
        self.assertEqual(alvo.add_roles.call_args.args[0].name, "︽ | Cabo")
        log = [c for c in self.plan.chamadas if c[0] == "log_promo"][0]
        self.assertEqual(log[-1], "4 | Rh Quatro")
        self.assertIn("promovido", i.followup.send.call_args.args[0])

    async def test_sem_cursos_basicos(self):
        self.plan.linha_info["cursos"] = [True, True, False, True, True, True]
        i = inter(membro(903, "4 | Rh Quatro", [role("RH")]), self.g)
        await main.promocao(i, membro(5, "5 | Edu Eps"), membro(900), "mérito")
        self.assertIn("não possui cursos básicos", i.followup.send.call_args.args[0])
        self.assertFalse(any(c[0] == "promover" for c in self.plan.chamadas))

    async def test_aprovar_troca_planilha_e_cargo(self):
        alvo = membro(5, "5 | Edu Eps", [self.g.roles[2]]); self.g.members[5] = alvo
        await self.pedir_pelo_painel(alvo)
        msg = NS(id=900, embeds=[self.c_aprov.send.call_args.kwargs["embed"]], edit=AsyncMock())
        i = inter(self.comum, self.g); i.message = msg
        await main.PromocaoView().aprovar(i, None)
        self.assertFalse(any(c[0] == "promover" for c in self.plan.chamadas))
        i = inter(self.admin, self.g); i.message = msg
        await main.PromocaoView().aprovar(i, None)
        self.assertIn(("promover", 13, "Cabo"), self.plan.chamadas)
        self.assertEqual(alvo.remove_roles.call_args.args[0].name, "︿ | Soldado")
        self.assertEqual(alvo.add_roles.call_args.args[0].name, "︽ | Cabo")
        log = [c for c in self.plan.chamadas if c[0] == "log_promo"][0]
        self.assertEqual(log[-1], "1 | Admin Um")                 # quem aprovou fica registrado

    async def test_planilha_mudou_desde_o_pedido(self):
        alvo = membro(5, "5 | Edu Eps"); self.g.members[5] = alvo
        await self.pedir_pelo_painel(alvo)
        msg = NS(id=901, embeds=[self.c_aprov.send.call_args.kwargs["embed"]], edit=AsyncMock())
        self.plan.linha_info["patente"] = "Cabo"                    # alguem ja promoveu na mao
        i = inter(self.admin, self.g); i.message = msg
        await main.PromocaoView().aprovar(i, None)
        self.assertFalse(any(c[0] == "promover" for c in self.plan.chamadas))
        self.assertIn("planilha mudou", i.followup.send.call_args.args[0])


class TestApreensao(Base):
    def foto(self, tipo="image/png"):
        return NS(content_type=tipo, url="https://cdn/x.png", to_file=AsyncMock(return_value="arquivo"))

    async def test_exige_imagem(self):
        i = inter(self.comum, self.g)
        await main.apreensao(i, self.foto("application/pdf"))
        self.assertIn("imagem", i.response.send_message.call_args.args[0])
        i.response.send_modal.assert_not_awaited()

    async def test_credito_para_todos_os_citados(self):
        self.comum.nick = "5 | Edu Eps"
        i = inter(self.comum, self.g)
        await main.apreensao(i, self.foto(), oficial2=membro(8, "99 | Fora Dela"))
        view = i.response.send_message.call_args.kwargs["view"]
        self.assertIsInstance(view, main.ArtigosView)
        i2 = inter(self.comum, self.g)
        main.bot.canais = {}                                        # sem canal de apreensoes: prova = url
        self.g.text_channels = []
        await main.registrar_boletim(i2, view.foto, view.extras,
                                     {"infrator": "Fulano", "id": "123", "artigos": [33], "descricao": "x"})
        reg = [c for c in self.plan.chamadas if c[0] == "apreensao"][0]
        self.assertEqual(reg[1], [("5", "Edu Eps", "RPM")])
        self.assertEqual(reg[2], "https://cdn/x.png")
        self.assertIn("ficou sem crédito", i2.followup.send.call_args.args[0])

    async def test_codigo_penal_menus_e_calculo(self):
        cp = main.codigo_penal
        self.assertEqual(len(cp.ARTIGOS), 76)
        self.assertTrue(all(len(g) <= 25 for g in cp.grupos()))
        self.assertEqual(cp.calcular([6, 42, 47]), (45, 41500))
        self.assertEqual(cp.dinheiro(30500), "$30.500")
        i = inter(self.comum, self.g)
        await main.apreensao(i, self.foto())
        view = i.response.send_message.call_args.kwargs["view"]
        self.assertEqual(len(view.menus), 4)
        self.assertIn("Fugir de Abordagem", view.menus[0].options[5].label)
        self.assertEqual(view.menus[0].options[5].description, "15 minutos · $10.500")
        # sem artigo nao continua
        i = inter(self.comum, self.g)
        await view.continuar(i, None)
        self.assertIn("pelo menos", i.response.send_message.call_args.args[0])
        # escolhe nos menus: o resumo soma pena e multa
        i = inter(self.comum, self.g); i.data = {"values": ["6", "42"]}
        await view.menus[0].callback(i)
        i = inter(self.comum, self.g); i.data = {"values": ["47"]}
        await view.menus[1].callback(i)
        txt = i.response.edit_message.call_args.kwargs["content"]
        self.assertIn("**Pena:** 45 minutos · **Multa:** $41.500", txt)
        self.assertTrue(view.menus[0].options[5].default)
        i = inter(self.comum, self.g); botao = NS(label="Advogado: Não")
        await view.alternar_advogado(i, botao)
        self.assertEqual(botao.label, "Advogado: Sim")
        self.assertIn("**Advogado:** Sim", i.response.edit_message.call_args.kwargs["content"])
        i = inter(self.comum, self.g)
        await view.continuar(i, None)
        modal = i.response.send_modal.call_args.args[0]
        self.assertEqual(modal.artigos, [6, 42, 47])
        self.assertTrue(modal.advogado)

    async def test_boletim_no_canal_com_mencoes(self):
        self.comum.nick = "5 | Edu Eps"
        ch = canal(); ch.name = "📁・registro-apreensão"; ch.send.return_value = NS(jump_url="https://msg")
        self.g.text_channels = [ch]
        i = inter(self.comum, self.g)
        modal = main.ApreensaoModal(self.foto(), [], [6, 42])
        modal.infrator, modal.id_infrator, modal.descricao = NS(value="Fulano"), NS(value="123"), NS(value="fugiu")
        modal.reducao, modal.motivo_reducao = NS(value=""), NS(value="")
        await modal.on_submit(i)
        txt = ch.send.call_args.args[0]
        self.assertIn("**OFICIAIS ENVOLVIDOS:** <@901>", txt)
        self.assertIn("**ID:** 123", txt)
        self.assertIn("• Art. 6 - Fugir de Abordagem de Autoridade Policial", txt)
        self.assertTrue(txt.endswith("**PENA:** 25 minutos\n**MULTA:** $21.000"))
        self.assertIn("file", ch.send.call_args.kwargs)            # a foto vem depois do texto
        # com o aviso do canal já postado, ele volta para baixo depois do boletim
        antigo = main.bot.user; self.addCleanup(setattr, main.bot, "user", antigo); main.bot.user = NS(id=1)
        aviso = NS(author=NS(id=1), embeds=[NS(title="📌 Como registrar uma apreensão")], content="",
                   delete=AsyncMock())
        async def hist(limit=None):
            yield aviso
        ch.history = hist
        i = inter(self.comum, self.g)
        await modal.on_submit(i)
        aviso.delete.assert_awaited()
        self.assertEqual(ch.send.call_args.kwargs["embed"].title, "📌 Como registrar uma apreensão")
        reg = [c for c in self.plan.chamadas if c[0] == "apreensao"][0]
        self.assertEqual(reg[2], "https://msg")

    async def test_reducao_na_pena_e_multa(self):
        cp = main.codigo_penal
        self.assertEqual(cp.ler_porcentagem("20%"), 20)
        self.assertEqual(cp.ler_porcentagem(""), 0)
        self.assertIsNone(cp.ler_porcentagem("150"))
        self.assertIsNone(cp.ler_porcentagem("abc"))
        self.assertEqual(cp.aplicar_reducao(25, 21000, 20), (20, 16800))
        self.comum.nick = "5 | Edu Eps"
        ch = canal(); ch.name = "registro-apreensão"; ch.send.return_value = NS(jump_url="https://msg")
        self.g.text_channels = [ch]

        def modal(red, motivo):
            m = main.ApreensaoModal(self.foto(), [], [6, 42])
            m.infrator, m.id_infrator, m.descricao = NS(value="Fulano"), NS(value="123"), NS(value="fugiu")
            m.reducao, m.motivo_reducao = NS(value=red), NS(value=motivo)
            return m
        i = inter(self.comum, self.g)
        await modal("20", "").on_submit(i)                         # sem motivo: recusa
        self.assertIn("motivo da redução", i.response.send_message.call_args.args[0])
        i = inter(self.comum, self.g)
        await modal("200", "x").on_submit(i)
        self.assertIn("0 a 100", i.response.send_message.call_args.args[0])
        ch.send.assert_not_called()
        i = inter(self.comum, self.g)
        await modal("20%", "réu primário").on_submit(i)            # sem advogado: redução vale normal
        txt = ch.send.call_args.args[0]
        self.assertIn("**ADVOGADO:** Não", txt)
        self.assertIn("**REDUÇÃO:** 20% (réu primário)", txt)
        self.assertNotIn("advogado", i.followup.send.call_args.args[0])
        m = modal("20", "réu primário"); m.advogado = True
        i = inter(self.comum, self.g)
        await m.on_submit(i)
        txt = ch.send.call_args.args[0]
        self.assertIn("**ADVOGADO:** Sim", txt)
        self.assertNotIn("sem advogado", txt)
        self.assertIn("**REDUÇÃO:** 20% (réu primário)", txt)
        self.assertIn("**PENA:** 20 minutos (sem redução: 25)", txt)
        self.assertTrue(txt.endswith("**MULTA:** $16.800 (sem redução: $21.000)"))

    async def test_ranking(self):
        self.plan.regs_apreensao = [{"protocolo": "1", "id": "5", "nome": "Edu", "unidade": "RPM"},
                                    {"protocolo": "2", "id": "8", "nome": "Gil", "unidade": "TOR"}]
        i = inter(self.comum, self.g)
        await main.ranking_apreensoes(i, None)
        self.assertIn("só para RH", i.response.send_message.call_args.args[0])
        i = inter(self.admin, self.g)
        await main.ranking_apreensoes(i, None)
        txt = i.followup.send.call_args.args[0]
        self.assertIn("### RPM", txt); self.assertIn("### TOR", txt); self.assertIn("🥇 Edu (5) — **1** apreensão", txt)

    async def test_ranking_menciona_quem_esta_no_servidor(self):
        self.plan.regs_apreensao = [{"protocolo": "1", "id": "5", "nome": "Edu", "unidade": "RPM"},
                                    {"protocolo": "2", "id": "8", "nome": "Gil", "unidade": "TOR"}]
        self.g.members[901] = membro(901, "5 | Edu Eps")
        i = inter(self.admin, self.g)
        await main.ranking_apreensoes(i, None)
        txt = i.followup.send.call_args.args[0]
        self.assertIn("🥇 <@901> — **1** apreensão", txt)   # está no servidor: menção
        self.assertIn("🥇 Gil (8) — **1** apreensão", txt)  # não achou no servidor: nome e ID
        self.assertIs(i.followup.send.call_args.kwargs["allowed_mentions"], main.SEM_MENCAO)  # não notifica

    async def test_ranking_emoji_da_unidade_e_medalhas(self):
        regs = []
        for p, (id_, n) in enumerate([("1", "Ana")] * 3 + [("2", "Bia")] * 2 + [("3", "Caio"), ("4", "Duda")]):
            regs.append({"protocolo": str(p), "id": id_, "nome": n, "unidade": "(C) GIP" if id_ == "1" else "GIP"})
        self.plan.regs_apreensao = regs
        self.g.emojis = [_Emoji("RPM26_2", 9), _Emoji("RPM26", 10), _Emoji("GIP25", 12), _Emoji("GIP26", 11)]
        for k, id_ in enumerate("1234", 1):     # todos são da RPM no Discord (GIP é subfunção)
            self.g.members[900 + k] = NS(**{**vars(membro(900 + k, f"{id_} | X")), "roles": [role("RPM"), role("GIP")]})
        i = inter(self.admin, self.g)
        await main.ranking_apreensoes(i, None)
        txt = i.followup.send.call_args.args[0]
        self.assertIn("### <:RPM26:10> RPM  ·  **7** apreensões", txt)   # GIP conta na RPM
        self.assertNotIn("GIP", txt)
        self.assertIn("🥇 <@901> — **3** apreensões", txt)
        self.assertIn("🥈 <@902> — **2** apreensões", txt)
        self.assertIn("🥉 <@903> — **1** apreensão", txt)
        self.assertIn("`4º` <@904> — **1** apreensão", txt)

    async def test_ranking_usa_o_emoji_certo_da_rpm(self):
        self.plan.regs_apreensao = [{"protocolo": "1", "id": "5", "nome": "Edu", "unidade": "RPM"},
                                    {"protocolo": "2", "id": "6", "nome": "Lia", "unidade": "PEN"}]
        self.g.emojis = [_Emoji("RPM26_2", 9), _Emoji("RPM26", 10), _Emoji("penal_26", 13)]
        i = inter(self.admin, self.g)
        await main.ranking_apreensoes(i, None)
        txt = i.followup.send.call_args.args[0]
        self.assertIn("### <:RPM26:10> RPM", txt)       # nao o RPM26_2
        self.assertIn("### <:penal_26:13> PEN", txt)

    def test_unidade_para_ranking(self):
        rh_rpm = NS(roles=[role("★ | RH"), role("GIP"), role("Comando RPM"), role("RPM")])
        penal = NS(roles=[role("RH"), role("PENAL")])
        self.assertEqual(main.unidade_para_ranking("RH", rh_rpm), "RPM")
        self.assertEqual(main.unidade_para_ranking("(C) GIP", rh_rpm), "RPM")
        self.assertEqual(main.unidade_para_ranking("RH", penal), "PEN")
        self.assertEqual(main.unidade_para_ranking("GIP", None), "Sem unidade")
        self.assertEqual(main.unidade_para_ranking("(C) TOR", rh_rpm), "TOR")   # unidade normal fica

    async def test_ranking_segue_a_ordem_da_planilha(self):
        self.plan.regs_apreensao = [{"protocolo": str(k), "id": str(k), "nome": f"P{k}", "unidade": u}
                                    for k, u in enumerate(["GAT", "COTH", "GRR", "TOR", "PEN", "RPM"])]
        self.g.emojis = []
        i = inter(self.admin, self.g)
        await main.ranking_apreensoes(i, None)
        txt = i.followup.send.call_args.args[0]
        pos = [txt.index("### " + u) for u in ("RPM", "PEN", "TOR", "GRR", "GAT", "COTH")]
        self.assertEqual(pos, sorted(pos))

    async def test_ranking_sem_emoji_fica_so_o_nome(self):
        self.plan.regs_apreensao = [{"protocolo": "1", "id": "5", "nome": "Edu", "unidade": "TOR"}]
        self.g.emojis = []
        i = inter(self.admin, self.g)
        await main.ranking_apreensoes(i, None)
        self.assertIn("### TOR  ·  **1** apreensão", i.followup.send.call_args.args[0])


class TestPainelPromocao(Base):
    def canal_apreensoes(self, qtd, uid=901):
        msgs = [NS(mentions=[NS(id=uid)]) for _ in range(qtd)] + [NS(mentions=[NS(id=1)])]

        async def hist(limit=None):
            for m in msgs:
                yield m
        ch = canal(); ch.name = "registro-apreensão"; ch.history = hist
        self.g.text_channels = [ch]

    def policial(self, dias):
        self.comum.nick = "5 | Edu Eps"
        self.comum.joined_at = main.datetime.now(main.timezone.utc) - main.timedelta(days=dias)
        return inter(self.comum, self.g)

    async def test_cumpre_tudo_e_vai_para_aprovacao(self):
        self.plan.linha_info["patente"] = "Aluno"
        self.canal_apreensoes(16)
        i = self.policial(10)
        await main.SolicitarPromocaoView().solicitar(i, None)
        emb = self.c_aprov.send.call_args.kwargs["embed"]
        c = {f.name: f.value for f in emb.fields}
        self.assertEqual((c["De"], c["Para"]), ("Aluno", "Soldado"))
        self.assertIn("✅ Apreensões: 16 de 15", emb.description)
        self.assertIn("cumpre os requisitos", i.followup.send.call_args.args[0])

    async def test_nao_cumpre_pede_mesmo_assim(self):
        self.plan.linha_info["patente"] = "Aluno"
        self.canal_apreensoes(4)
        i = self.policial(3)
        await main.SolicitarPromocaoView().solicitar(i, None)
        txt = i.followup.send.call_args.args[0]
        self.assertIn("pedido foi enviado", txt)
        self.assertIn("faltam 11", txt)
        self.assertIn("faltam 4", txt)
        emb = self.c_aprov.send.call_args.kwargs["embed"]
        self.assertIn("NÃO cumpre", emb.title)
        self.assertIn("faltam 11", emb.description)

    async def test_sem_cursos_basicos_pede_mesmo_assim(self):
        self.plan.linha_info.update(patente="Aluno", cursos=[True, False, True, False, True, True])
        self.canal_apreensoes(20)
        i = self.policial(30)
        await main.SolicitarPromocaoView().solicitar(i, None)
        self.assertIn("faltam A.C, P.N", i.followup.send.call_args.args[0])
        self.assertIn("faltam A.C, P.N", self.c_aprov.send.call_args.kwargs["embed"].description)

    async def test_soldado_pede_e_rh_confere_mentorias(self):
        self.canal_apreensoes(31)
        i = self.policial(15)
        await main.SolicitarPromocaoView().solicitar(i, None)
        self.assertIn("5 mentorias", self.c_aprov.send.call_args.kwargs["embed"].description)

    async def test_sargento_nao_pede(self):
        self.plan.linha_info["patente"] = "3º Sargento"
        i = self.policial(60)
        await main.SolicitarPromocaoView().solicitar(i, None)
        self.assertIn("indicação do Comando", i.followup.send.call_args.args[0])

    async def test_botao_sem_registro(self):
        i = inter(membro(77, "Sem Id"), self.g)
        await main.SolicitarPromocaoView().solicitar(i, None)
        self.assertIn("registro", i.response.send_message.call_args.args[0])


class TestPunicaoECurso(Base):
    def nivel(self, v): return NS(value=v)

    async def test_p1_da_cargo_punicao(self):
        self.g.roles.append(role("Punição 1"))
        alvo = membro(5, "5 | Edu Eps")
        i = inter(self.admin, self.g)
        await main.advertencia(i, alvo, self.nivel("P1"), "atraso")
        self.assertEqual(alvo.add_roles.call_args.args[0].name, "Punição 1")
        self.assertIn("Punição 1", i.followup.send.call_args.args[0])

    async def test_verbal_nao_da_cargo(self):
        self.g.roles.append(role("Punição 1"))
        alvo = membro(5, "5 | Edu Eps")
        await main.advertencia(inter(self.admin, self.g), alvo, self.nivel("Verbal"), "atraso")
        alvo.add_roles.assert_not_awaited()

    async def test_curso_do_painel_ate_a_planilha(self):
        instrutor = membro(950, "3 | Ana Instrutora", [role("GIP")])
        self.assertTrue(main.eh_instrutor(instrutor))
        self.assertFalse(main.eh_instrutor(self.comum))
        emb = main.embed_curso(950, ["A.B", "APH"], {})
        msg = NS(id=700, embeds=[emb], edit=AsyncMock())
        aluno = membro(5, "5 | Edu Eps")
        i = inter(aluno, self.g); i.message = msg
        await main.CursoView().entrar(i, None)
        emb = i.response.edit_message.call_args.kwargs["embed"]
        self.assertIn("<@5> (5 | Edu Eps)", emb.description)
        msg.embeds = [emb]
        i = inter(self.comum, self.g); i.message = msg          # quem nao e o instrutor nao finaliza
        await main.CursoView().finalizar(i, None)
        self.assertFalse(any(c[0] == "cursos" for c in self.plan.chamadas))
        i = inter(instrutor, self.g); i.message = msg
        await main.CursoView().finalizar(i, None)
        self.assertIn(("cursos", 13, [0, 4]), self.plan.chamadas)
        self.assertIn(("ordenar", 13), self.plan.chamadas)
        self.assertIn("1 participante", msg.edit.call_args.kwargs["embed"].fields[0].value)


class TestAlertaCursos(Base):
    def setUp(self):
        super().setUp()
        self.plan.pend_cursos = [("5", "Edu Eps", ["A.C"]), ("6", "Fabi Zeta", ["A.B", "P.N"]),
                                 ("99", "Sumido", ["M.D"])]
        self.edu, self.fabi = membro(5, "5 | Edu Eps"), membro(6, "6 | Fabi Zeta")
        self.edu.send, self.fabi.send = AsyncMock(), AsyncMock(side_effect=Exception("DM fechada"))
        self.g.members = {5: self.edu, 6: self.fabi, 901: self.comum}

    async def rodar(self, quem, confirmar=True, **kw):
        i = inter(quem, self.g)
        async def wait(v): v.ok = confirmar
        with patch.object(main.ConfirmaView, "wait", wait), patch.object(main.asyncio, "sleep", AsyncMock()):
            await main.alerta_cursos(i, **kw)
        return i

    async def test_so_rh_e_alto_comando(self):
        i = await self.rodar(self.comum)
        self.assertIn("Só o RH", i.response.send_message.call_args.args[0])
        self.edu.send.assert_not_awaited()

    async def test_avisa_todos_sem_cursos(self):
        i = await self.rodar(self.admin, prazo="até 15/12")
        resumo = i.followup.send.call_args.args[0]
        self.assertIn("**2** pessoa(s)", resumo)
        self.assertIn("1 sem cursos não foram achadas", resumo)
        dm = self.edu.send.call_args.args[0]
        self.assertIn("A.C", dm); self.assertIn("exonerado", dm); self.assertIn("até 15/12", dm)
        final = i.edit_original_response.call_args.kwargs["content"]
        self.assertIn("**1** pessoa(s)", final)
        self.assertIn("DM fechada (1): 6 | Fabi Zeta", final)
        self.assertIn("99 | Sumido", final)

    async def test_cancelar_nao_envia(self):
        i = await self.rodar(self.admin, confirmar=False)
        self.edu.send.assert_not_awaited()
        self.assertIn("Cancelado", i.edit_original_response.call_args.kwargs["content"])

    async def test_uma_pessoa(self):
        await self.rodar(self.admin, pessoa=self.edu)
        self.edu.send.assert_awaited_once()
        self.fabi.send.assert_not_awaited()
        i = await self.rodar(self.admin, pessoa=membro(1, "1 | Admin Um"))
        self.assertIn("já tem os cursos básicos", i.followup.send.call_args.args[0])

    async def test_uma_pessoa_de_ausencia_nao_recebe(self):
        self.plan.ausentes = {"5"}
        i = await self.rodar(self.admin, pessoa=self.edu)
        self.edu.send.assert_not_awaited()
        self.assertIn("está de ausência", i.followup.send.call_args.args[0])


class TestCargoPatente(Base):
    def test_acha_cargo_com_simbolos(self):
        g = guild()
        g.roles = [role("• • • | 3° Sargento"), role("Comando RH"), role("RH"), role("︽ | Cabo")]
        self.assertEqual(main.achar_cargo(g, "3º Sargento").name, "• • • | 3° Sargento")
        self.assertEqual(main.achar_cargo(g, "RH").name, "RH")
        self.assertIsNone(main.achar_cargo(g, "Soldado"))

    async def test_tira_qualquer_cargo_de_patente(self):
        g = guild()
        sarg, cabo, rpm = role("• • • | 3° Sargento"), role("︽ | Cabo"), role("RPM")
        g.roles = [sarg, cabo, rpm]
        m = membro(5, "5 | X", [sarg, rpm])
        avisos = await main.trocar_cargo_patente(g, m, "Cabo", "teste")
        self.assertEqual(m.remove_roles.call_args.args, (sarg,))
        self.assertEqual(m.add_roles.call_args.args, (cabo,))
        self.assertEqual(avisos, [])


class TestRebaixar(Base):
    async def test_rh_rebaixa_na_hora(self):
        alvo = membro(5, "5 | Edu Eps", [self.g.roles[2]]); self.g.members[5] = alvo
        i = inter(self.admin, self.g)
        await main.rebaixar(i, alvo, "faltas")
        self.assertIn(("promover", 13, "Aluno"), self.plan.chamadas)          # Soldado -> Aluno
        self.assertEqual(alvo.remove_roles.call_args.args[0].name, "︿ | Soldado")
        self.assertTrue(any(c[0] == "log_rebx" for c in self.plan.chamadas))
        self.assertIn("rebaixado", i.followup.send.call_args.args[0])
        self.assertEqual(self.c_aprov.send.await_count, 0)

    async def test_comando_pede_e_rh_aprova(self):
        alvo = membro(5, "5 | Edu Eps"); self.g.members[5] = alvo
        cmt = membro(902, "3 | Cmt Rpm", [role("Comando - RPM")])
        await main.rebaixar(inter(cmt, self.g), alvo, "faltas")
        self.assertFalse(any(c[0] == "promover" for c in self.plan.chamadas))   # ainda nao vale
        msg = NS(id=910, embeds=[self.c_aprov.send.call_args.kwargs["embed"]], edit=AsyncMock())
        i = inter(cmt, self.g); i.message = msg
        await main.RebaixamentoView().aprovar(i, None)                          # comando nao aprova
        self.assertFalse(any(c[0] == "promover" for c in self.plan.chamadas))
        i = inter(self.admin, self.g); i.message = msg
        await main.RebaixamentoView().aprovar(i, None)
        self.assertIn(("promover", 13, "Aluno"), self.plan.chamadas)

    async def test_policial_comum_nao_usa_e_aluno_nao_desce(self):
        i = inter(self.comum, self.g)
        await main.rebaixar(i, membro(5, "5 | Edu Eps"), "x")
        self.assertIn("Só o Comando", i.response.send_message.call_args.args[0])
        self.plan.linha_info["patente"] = "Aluno"
        i = inter(self.admin, self.g)
        await main.rebaixar(i, membro(5, "5 | Edu Eps"), "x")
        self.assertIn("já é Aluno", i.followup.send.call_args.args[0])


class TestTextos(Base):
    async def test_texto_apreensao(self):
        i = inter(self.comum, self.g)
        await main.texto_apreensao(i)
        self.assertIn("Só o RH", i.response.send_message.call_args.args[0])
        i = inter(self.admin, self.g)
        i.channel = canal()
        async def hist(limit=None):
            if False:
                yield None
        i.channel.history = hist
        await main.texto_apreensao(i)
        emb = i.channel.send.call_args.kwargs["embed"]
        self.assertIn("Registrar apreensão", emb.description)
        self.assertIn("quem for marcado", emb.description)
        self.assertIsInstance(i.channel.send.call_args.kwargs["view"], main.RegistrarApreensaoView)


class TestAjudaEFicha(Base):
    async def test_ajuda(self):
        i = inter(self.comum, self.g)
        await main.ajuda(i)
        emb = i.response.send_message.call_args.kwargs["embed"]
        txt = " ".join(f.value for f in emb.fields)
        for c in ("/apreensao", "/ausencia", "/promocao", "/exoneracao", "/minha_ficha"):
            self.assertIn(c, txt)

    async def test_minha_ficha(self):
        self.comum.nick = "5 | Edu Eps"
        i = inter(self.comum, self.g)
        await main.minha_ficha(i)
        emb = i.followup.send.call_args.kwargs["embed"]
        c = {f.name: f.value for f in emb.fields}
        self.assertIn("3 nesta semana", c["Apreensões pelo /apreensao"])
        self.assertIn("Soldado → Cabo", c["Próxima patente"])


class TestServidorDeTeste(Base):
    def test_outro_servidor_usa_planilha_de_teste(self):
        teste = FakePlan(); main.bot.planilha_teste = teste
        palmeiras = guild(); palmeiras.id = 2
        self.assertIs(main.P(self.g), self.plan)
        self.assertIs(main.P(palmeiras), teste)
        main.bot.planilha_teste = None
        with self.assertRaises(main.SemTeste):
            main.P(palmeiras)

    def test_canais_por_nome_no_teste(self):
        palmeiras = guild(); palmeiras.id = 2
        aprov = NS(name="aprovacoes-bot", id=70)
        palmeiras.text_channels = [aprov]
        self.assertIs(main.canal_de("aprovacao", palmeiras), aprov)
        self.assertIs(main.canal_de("aprovacao", self.g), self.c_aprov)   # principal: variavel do Railway

    async def test_registro_no_teste_grava_na_aba_de_teste(self):
        teste = FakePlan(); main.bot.planilha_teste = teste
        palmeiras = guild(); palmeiras.id = 2
        palmeiras.members[901] = membro(901)
        emb = main.discord.Embed(title="Pedido de registro")
        for k, v in (("Nome", "Lucas Alves"), ("ID", "40"), ("Patente", "Aluno"), ("Unidade", "RPM")):
            emb.add_field(name=k, value=v)
        emb.set_footer("uid:901")
        i = inter(self.admin, palmeiras); i.message = NS(id=1, embeds=[emb], edit=AsyncMock())
        await main.AprovacaoView().aprovar(i, None)
        self.assertTrue(any(c[0] == "inserir" for c in teste.chamadas))
        self.assertFalse(any(c[0] == "inserir" for c in self.plan.chamadas))
        main.bot.planilha_teste = None

    def test_mensagens_de_erro(self):
        self.assertIn("PMH Bot", main.msg_erro(main.discord.Forbidden()))
        self.assertIn("nada foi alterado", main.msg_erro(KeyError()))
        self.assertIn("teste", main.msg_erro(main.SemTeste("O modo de teste não está pronto")))


if __name__ == "__main__":
    unittest.main()


class TestPainelApreensao(Base):
    def setUp(self):
        super().setUp()
        self.ch = canal(); self.ch.id = 77; self.ch.name = "registro-apreensão"
        antigo = main.bot.user; self.addCleanup(setattr, main.bot, "user", antigo); main.bot.user = NS(id=1)
        aviso = NS(author=NS(id=1),
                   embeds=[NS(title="📌 Como registrar uma apreensão")], content="", delete=AsyncMock())
        self.aviso = aviso

        async def hist(limit=None):
            yield aviso
        self.ch.history = hist
        self.g.text_channels = [self.ch]

    async def test_registro_manual_traz_o_painel_para_baixo(self):
        with patch.object(main, "canal_de", return_value=self.ch):
            await main.bot.on_message(NS(author=NS(bot=False), guild=self.g, channel=self.ch))
        self.aviso.delete.assert_awaited()
        emb = self.ch.send.call_args.kwargs["embed"]
        self.assertIn("Como registrar uma apreensão", emb.title)
        self.assertIsInstance(self.ch.send.call_args.kwargs["view"], main.RegistrarApreensaoView)

    async def test_mensagem_do_bot_ou_outro_canal_nao_reposta(self):
        outro = canal(); outro.id = 5
        with patch.object(main, "canal_de", return_value=self.ch):
            await main.bot.on_message(NS(author=NS(bot=True), guild=self.g, channel=self.ch))
            await main.bot.on_message(NS(author=NS(bot=False), guild=self.g, channel=outro))
        self.assertEqual(self.ch.send.await_count, 0)


class TestApreensaoPorBotao(Base):
    async def test_botao_abre_o_print(self):
        i = inter(self.comum, self.g)
        await main.RegistrarApreensaoView().abrir(i, None)
        self.assertIsInstance(i.response.send_modal.call_args.args[0], main.PrintApreensaoModal)

    async def test_sem_cargo_policia_nao_abre(self):
        i = inter(membro(950, "9 | Fora Daqui", []), self.g)
        await main.RegistrarApreensaoView().abrir(i, None)
        self.assertIn("permissão", i.response.send_message.call_args.args[0])

    async def test_print_que_nao_e_imagem_recusa(self):
        m = main.PrintApreensaoModal()
        m.foto.component.values = [NS(content_type="application/pdf")]
        i = inter(self.comum, self.g)
        await m.on_submit(i)
        self.assertIn("imagem", i.response.send_message.call_args.args[0])

    async def test_print_marcar_oficiais_e_ir_para_artigos(self):
        m = main.PrintApreensaoModal()
        foto = NS(content_type="image/png")
        m.foto.component.values = [foto]
        i = inter(self.comum, self.g)
        await m.on_submit(i)
        v = i.response.send_message.call_args.kwargs["view"]
        self.assertIsInstance(v, main.OficiaisApreensaoView)
        sel = v.itens[0]
        sel.values = [self.admin]
        i2 = inter(self.comum, self.g)
        await sel.callback(i2)
        i3 = inter(self.comum, self.g)
        await v.seguir(i3, None)
        art = i3.response.edit_message.call_args.kwargs["view"]
        self.assertIsInstance(art, main.ArtigosView)
        self.assertIs(art.foto, foto)
        self.assertEqual(art.extras, [self.admin])


class TestTickets(Base):
    def preparar(self):
        self.rh = MagicMock(); self.rh.name = "★ | RH"; self.rh.mention = "<@&7>"
        ac = MagicMock(); ac.name = "✦✦✦ | Alto Comando"; ac.mention = "<@&8>"
        self.g.roles = list(self.g.roles) + [ac, self.rh]
        u = MagicMock(); u.id = self.comum.id; u.nick = self.comum.nick; u.display_name = self.comum.display_name
        u.mention = self.comum.mention; u.roles = self.comum.roles
        self.comum = u
        self.g.text_channels = []
        self.novo = MagicMock(); self.novo.send = AsyncMock(); self.novo.mention = "<#99>"
        self.g.create_text_channel = AsyncMock(return_value=self.novo)
        i = inter(self.comum, self.g); i.channel = canal(); i.channel.category = "ATENDIMENTO"
        return i

    async def test_painel_so_rh(self):
        i = inter(self.comum, self.g)
        await main.painel_ticket(i)
        self.assertIn("Só o RH", i.response.send_message.call_args.args[0])
        i = inter(self.admin, self.g); i.channel = canal()
        async def hist(limit=None):
            if False:
                yield None
        i.channel.history = hist
        await main.painel_ticket(i)
        self.assertIsInstance(i.channel.send.call_args.kwargs["view"], main.TicketPainelView)

    async def test_botao_abre_modal(self):
        i = inter(self.comum, self.g)
        await main.TicketPainelView().duvida(i, None)
        self.assertEqual(i.response.send_modal.call_args.args[0].tipo, "duvida")

    async def test_abrir_cria_canal_so_com_rh(self):
        i = self.preparar()
        await main.abrir_ticket(i, "alinhamento", "Quero alinhar minha função")
        args, kw = self.g.create_text_channel.call_args
        self.assertEqual(args[0], "alinhamento-2")
        self.assertEqual(kw["category"], "ATENDIMENTO")
        self.assertEqual(kw["topic"], f"tk:{self.comum.id}")
        perms = kw["overwrites"]
        self.assertIn(self.rh, perms); self.assertIn(self.comum, perms)
        self.assertFalse(perms[self.g.default_role].k["view_channel"])
        self.assertIn(self.g.roles[-2], perms)      # Alto Comando vê o canal...
        txt = self.novo.send.call_args.kwargs["content"]
        self.assertIn("<@&7>", txt); self.assertNotIn("<@&8>", txt)   # ...mas só o RH é marcado
        self.assertEqual(self.novo.send.call_args.kwargs["embed"].description, "Quero alinhar minha função")
        self.assertIn("<#99>", i.followup.send.call_args.args[0])

    async def test_nao_abre_dois_iguais(self):
        i = self.preparar()
        self.g.text_channels = [NS(name="duvida-2", mention="<#5>")]
        await main.abrir_ticket(i, "duvida", "x")
        self.assertIn("já tem um ticket", i.followup.send.call_args.args[0])
        self.g.create_text_channel.assert_not_awaited()

    async def test_fechar_so_dono_ou_rh(self):
        estranho = membro(950, "9 | Fora Daqui", [role("Polícia"), role("✦✦✦ | Alto Comando")])
        i = inter(estranho, self.g); i.channel.topic = f"tk:{self.comum.id}"
        await main.FecharTicketView().fechar(i, None)
        self.assertIn("Só quem abriu ou o RH", i.response.send_message.call_args.args[0])
        rh = membro(951, "8 | Do Rh", [role("★ | RH")])
        i = inter(rh, self.g); i.channel.topic = f"tk:{self.comum.id}"; i.channel.delete = AsyncMock()
        i.channel.name = "duvida-2"
        hora = main.datetime(2026, 12, 8, 2, 0, tzinfo=main.timezone.utc)
        msgs = [NS(author=NS(bot=True, display_name="PMH Bot"), content="abriu", attachments=[], created_at=hora,
                   embeds=[NS(footer=NS(text="tk:901"), description="Como faço o curso?")]),
                NS(author=NS(bot=False, display_name="2 | Comum Dois"), content="oi rh", attachments=[],
                   created_at=hora, embeds=[])]

        async def hist(limit=None, oldest_first=False):
            for m in msgs:
                yield m
        i.channel.history = hist
        logs = canal()
        with patch.object(main.asyncio, "sleep", AsyncMock()), \
             patch.object(main, "canal_de", lambda chave, g=None: logs if chave == "tickets_log" else None):
            await main.FecharTicketView().fechar(i, None)
        i.channel.delete.assert_awaited()
        kw = logs.send.call_args.kwargs
        c = {f.name: f.value for f in kw["embed"].fields}
        self.assertEqual((c["Aberto por"], c["Assunto"], c["Mensagens"]), ("<@901>", "Como faço o curso?", "1"))
        txt = kw["file"].fp.getvalue().decode()
        self.assertIn("2 | Comum Dois: oi rh", txt)
        self.assertEqual(kw["file"].filename, "duvida-2.txt")


class TestCanalPedidosPromocao(Base):
    async def test_pedido_do_painel_vai_para_o_canal_de_pedidos(self):
        pedidos = canal()
        orig = main.canal_de
        with patch.object(main, "canal_de", lambda chave, g=None: pedidos if chave == "pedidos_promocao"
                          else orig(chave, g)):
            self.plan.linha_info["patente"] = "Aluno"
            self.comum.nick = "5 | Edu Eps"
            self.comum.joined_at = main.datetime.now(main.timezone.utc) - main.timedelta(days=10)
            i = inter(self.comum, self.g)
            await main.SolicitarPromocaoView().solicitar(i, None)
        self.assertEqual(pedidos.send.await_count, 1)
        self.assertEqual(self.c_aprov.send.await_count, 0)

    def test_sem_canal_de_pedidos_usa_aprovacoes(self):
        self.g.text_channels = [NS(name="📋・aprovacoes-bot", id=11)]
        with patch.object(main.config, "CH_PEDIDOS_PROMOCAO", None):
            self.assertIs(main.canal_de("pedidos_promocao", self.g), main.canal_de("aprovacao", self.g))


class TestCanalLogsTickets(Base):
    async def test_cria_na_categoria_logs_se_nao_existe(self):
        self.g.text_channels = []
        logs_cat = NS(name="📁 | LOGS"); self.g.categories = [NS(name="ATENDIMENTO"), logs_cat]
        self.g.create_text_channel = AsyncMock()
        with patch.object(main.config, "CH_TICKETS_LOG", None):
            await main.garantir_canal_logs_tickets(self.g)
        args, kw = self.g.create_text_channel.call_args
        self.assertEqual(args[0], "logs-tickets")
        self.assertIs(kw["category"], logs_cat)

    async def test_nao_cria_se_ja_existe(self):
        self.g.text_channels = [NS(name="📜・logs-tickets", id=3)]
        self.g.create_text_channel = AsyncMock()
        with patch.object(main.config, "CH_TICKETS_LOG", None):
            await main.garantir_canal_logs_tickets(self.g)
        self.g.create_text_channel.assert_not_awaited()


class TestAtualizarOutros(Base):
    def setUp(self):
        super().setUp()
        self.plan.ids = {"5": 13, "6": 14}
        self.plan.linha_info["unidade"] = "TOR"
        self.g.roles += [role("PENAL"), role("PEN")]
        self.a = membro(5, "5 | Edu Eps", [role("TOR")]); self.b = membro(6, "6 | Ana Bia", [role("TOR")])
        self.g.members.update({5: self.a, 6: self.b})
        self.cmt = membro(902, "3 | Cmt Tor", [role("Comando - TOR")])

    async def test_comum_nao_usa(self):
        i = inter(self.comum, self.g)
        await main.atualizar_dados(i)
        self.assertIn("Só o Comando", i.response.send_message.call_args.args[0])

    async def test_comando_transfere_varios_para_penal(self):
        i = inter(self.cmt, self.g)
        await main.atualizar_dados(i)
        view = i.response.send_message.call_args.kwargs["view"]
        view.pessoas = [self.a, self.b]
        i = inter(self.cmt, self.g)
        await view.continuar(i, None)                       # sem unidade com 2 pessoas: barra
        self.assertIn("nova unidade", i.response.send_message.call_args.args[0])
        view.unidade = "PENAL"
        i = inter(self.cmt, self.g)
        await view.continuar(i, None)
        modal = i.response.send_modal.call_args.args[0]
        modal.autorizado = NS(value="503 | Shelby e 507 | Zé")
        i = inter(self.cmt, self.g)
        with patch.object(main, "publicar_atualizacao", AsyncMock()) as pub:
            await modal.on_submit(i)
        self.assertIn(("atualizar", 13, "5", "Edu Eps", "PEN"), self.plan.chamadas)
        self.assertIn(("atualizar", 14, "5", "Edu Eps", "PEN"), self.plan.chamadas)
        self.assertEqual(self.a.remove_roles.call_args.args[0].name, "TOR")
        self.assertIn("2 atualizado", i.followup.send.call_args.args[0])
        self.assertEqual(pub.call_args.args[2], "503 | Shelby e 507 | Zé")

    async def test_um_so_troca_nome_e_id(self):
        i = inter(self.admin, self.g)
        await main.atualizar_dados(i)
        view = i.response.send_message.call_args.kwargs["view"]
        view.pessoas = [self.a]
        i = inter(self.admin, self.g)
        await view.continuar(i, None)
        modal = i.response.send_modal.call_args.args[0]
        modal.nome, modal.id_novo, modal.autorizado = NS(value="Edu Novo"), NS(value="55"), NS(value="Rita")
        i = inter(self.admin, self.g)
        with patch.object(main, "publicar_atualizacao", AsyncMock()):
            await modal.on_submit(i)
        self.assertIn(("atualizar", 13, "55", "Edu Novo", "TOR"), self.plan.chamadas)
        self.assertIn(("historico", "5", "55", "Edu Novo"), self.plan.chamadas)
        self.a.edit.assert_awaited_with(nick="55 | Edu Novo", reason="Atualização de cadastro")
