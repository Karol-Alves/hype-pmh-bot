"""PMH Bot - Polícia Militar Hype: registro, exoneração, advertência, ausência, promoção e apreensões.

Servidor principal (GUILD_ID): usa a aba Policia de verdade.
Qualquer outro servidor (ex.: o de teste "palmeiras"): usa a aba "Teste - Policia" e abas com prefixo "Teste_",
então dá para testar tudo sem mexer na planilha real.
"""
import asyncio
import io
import logging
import re
import time
import unicodedata
from datetime import datetime, time as dtime, timedelta, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import tasks

from . import codigo_penal, config, regras
from .planilha import BR, STATUS_ATIVO, STATUS_AUSENCIA, Planilha

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("hype")

intents = discord.Intents.default()
intents.members = True
intents.message_content = config.LER_MENSAGENS

COR = 0x1F4E8C          # azul da PM
SEM_MENCAO = None       # preenchido depois (discord.AllowedMentions.none())


class SemTeste(RuntimeError):
    pass


class HypeBot(discord.Client):
    def __init__(self):
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.planilha: Optional[Planilha] = None
        self.planilha_teste: Optional[Planilha] = None
        self._em_andamento = set()
        self._cache_aprov = (0.0, {})
        self._cache_aprov_teste = (0.0, {})

    async def setup_hook(self):
        cred = config.credenciais_google()
        self.planilha = await asyncio.to_thread(Planilha, config.SHEET_ID, cred)
        try:
            self.planilha_teste = await asyncio.to_thread(
                Planilha, config.SHEET_ID, cred, config.ABA_TESTE, config.PREFIXO_TESTE, "Policia")
        except Exception:  # noqa  (sem modo de teste o bot continua funcionando no servidor principal)
            log.exception("nao consegui preparar a aba de teste")
        for v in (RegistroView(), AprovacaoView(), AtualizacaoView(), ExoneracaoP3View(), AusenciaView(), PedirAusenciaView(), RegistrarApreensaoView(), TicketPainelView(), FecharTicketView(), PromocaoView(),
                  SolicitarPromocaoView(), CursoView(), RebaixamentoView()):
            self.add_view(v)
        if config.email_robo():
            try:
                await asyncio.to_thread(self.planilha.proteger_config, config.email_robo())
            except Exception:  # noqa
                log.exception("nao consegui proteger a aba Bot_Config")
        guild = discord.Object(id=config.GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        for loop in (desbanir_vencidos, encerrar_ausencias, conferencia_diaria, ranking_semanal):
            loop.start()

    async def _sincronizar(self, guild):
        try:
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("comandos sincronizados em %s (%s)", guild.name, guild.id)
        except Exception:  # noqa
            log.exception("nao consegui sincronizar os comandos em %s", guild)

    async def on_ready(self):
        log.info("Conectado como %s", self.user)
        for g in self.guilds:
            if g.id != config.GUILD_ID:
                await self._sincronizar(g)
            else:
                await garantir_canal_logs_tickets(g)

    async def on_guild_join(self, guild):
        await self._sincronizar(guild)

    async def on_message(self, m):
        """Alguém escreveu no canal de apreensões (registro à mão): o painel de como registrar volta para baixo."""
        if getattr(m.author, "bot", False) or m.guild is None:
            return
        ch = canal_de("apreensoes", m.guild)
        if ch is not None and getattr(m.channel, "id", None) == ch.id:
            await repostar_texto(m.channel, "apreensao")

    # ----- permissoes -----
    async def aprovadores_extra(self, guild=None):
        teste = not eh_principal(guild)
        t, dados = self._cache_aprov_teste if teste else self._cache_aprov
        if time.time() - t > 60:
            dados = await asyncio.to_thread(P(guild).aprovadores_extra)
            if teste:
                self._cache_aprov_teste = (time.time(), dados)
            else:
                self._cache_aprov = (time.time(), dados)
        return dados

    @staticmethod
    def cargo_aprovador(membro) -> bool:
        """Tem cargo de Alto Comando / RH (sem contar a lista extra da Bot_Config)."""
        for r in membro.roles:
            limpo = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", r.name.lower())).strip()
            if any(limpo == n or limpo.endswith(" " + n) for n in config.APPROVER_ROLE_NAMES):
                return True
        return False

    async def pode_aprovar(self, membro: discord.Member, funcao: str) -> bool:
        if self.cargo_aprovador(membro):
            return True
        extra = await self.aprovadores_extra(getattr(membro, "guild", None))
        return membro.id in extra.get(funcao, set()) | extra.get("todas", set())


bot = HypeBot()
SEM_MENCAO = discord.AllowedMentions.none()


# =====================================================================
# servidor principal x servidor de teste
# =====================================================================
def eh_principal(guild) -> bool:
    return guild is None or getattr(guild, "id", None) == config.GUILD_ID


def P(guild) -> Planilha:
    """Planilha do servidor: a real no servidor da PM, a aba de teste em qualquer outro."""
    if eh_principal(guild):
        return bot.planilha
    if bot.planilha_teste is None:
        raise SemTeste("O modo de teste não está pronto (não consegui criar a aba de teste na planilha).")
    return bot.planilha_teste


def _guilds():
    gs = bot.guilds
    return list(gs.values()) if isinstance(gs, dict) else list(gs or [])


def _contextos():
    """[(guild, planilha)] de todos os servidores em que o bot está."""
    saida = []
    for g in _guilds():
        try:
            saida.append((g, P(g)))
        except SemTeste:
            continue
    return saida


def _limpo(nome):
    t = unicodedata.normalize("NFKD", str(nome).lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", t)


def canal(ref, guild=None):
    """Canal pelo ID ou pelo nome (ignora emojis, acentos e separadores: '📋・aprovações' casa com 'aprovacoes')."""
    if ref is None:
        return None
    if isinstance(ref, int):
        return bot.get_channel(ref)
    alvo = _limpo(ref)
    canais = getattr(guild or bot.get_guild(config.GUILD_ID), "text_channels", None) or []
    for c in canais:
        if _limpo(c.name) == alvo:
            return c
    for c in canais:
        if alvo and alvo in _limpo(c.name):
            return c
    return None


def canal_de(chave, guild=None):
    """Canal de uma função ('aprovacao', 'apreensoes'...). No servidor principal usa a variável do Railway
    (se vazia, o nome padrão); nos outros servidores, sempre o nome padrão."""
    if eh_principal(guild):
        ref = {
            "aprovacao": config.CH_APROVACAO,
            "exoneracoes": config.CH_EXONERACOES,
            "ausencias": config.CH_AUSENCIAS or config.CH_APROVACAO,
            "ausencias_publico": config.CH_REGISTRAR_AUSENCIA,
            "registro": config.CH_REGISTRO,
            "conferencia": config.CH_CONFERENCIA,
            "apreensoes": config.CH_APREENSOES,
            "ranking": config.CH_RANKING or config.CH_APREENSOES,
            "advertencias": config.CH_ADVERTENCIAS,
            "promocoes": config.CH_PROMOCOES,
            "rebaixamentos": None,
            "tickets_log": config.CH_TICKETS_LOG,
            "pedidos_promocao": config.CH_PEDIDOS_PROMOCAO,
        }.get(chave)
        achado = canal(ref, guild) if ref is not None else None
        achado = achado or canal(config.NOMES_CANAIS.get(chave), guild)
        if achado is None and chave in ("conferencia", "pedidos_promocao"):
            return canal_de("aprovacao", guild)
        return achado
    achado = canal(config.NOMES_CANAIS.get(chave), guild)
    if achado is None and chave == "pedidos_promocao":
        return canal_de("aprovacao", guild)
    return achado


def _palavras(nome):
    """'• • • | 3° Sargento' -> ['3', 'sargento']: sem emojis, acentos, º/° e separadores."""
    t = str(nome).lower().replace("º", "").replace("°", "").replace("ª", "")
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.findall(r"[a-z0-9]+", t)


# GIP e RH são subfunções: quem tem uma delas tem também o cargo da unidade principal (ex.: RH + RPM)
SUBFUNCOES = {"GIP", "RH"}
UNIDADES_PRINCIPAIS = ["RPM", "TOR", "GRR", "GAT", "PEN", "COTH", "GTM"]


def unidade_principal(membro) -> Optional[str]:
    """Unidade principal pelo cargo do Discord (RPM, TOR, GRR, GAT, PEN/PENAL, COTH, GTM)."""
    for r in getattr(membro, "roles", None) or []:
        palavras = _palavras(getattr(r, "name", ""))
        if not palavras:
            continue
        for u in UNIDADES_PRINCIPAIS:
            if palavras[-1] in [a.lower() for a in regras.CARGOS_UNIDADE.get(u, [u])]:
                return u
    return None


def unidade_para_ranking(unidade, membro=None):
    """Unidade que conta no ranking: GIP/RH viram a unidade principal da pessoa."""
    base = regras.unidade_base(unidade)
    if base in SUBFUNCOES:
        return unidade_principal(membro) or "Sem unidade"
    return base


def achar_cargo(guild: discord.Guild, nome: str) -> Optional[discord.Role]:
    """Cargo cujo nome (sem emojis, símbolos, acentos e º/°) termina com `nome`."""
    alvo = _palavras(nome)
    if not alvo:
        return None
    melhor = None
    for r in guild.roles:
        n = _palavras(r.name)
        if n[-len(alvo):] == alvo:
            if melhor is None or len(r.name) < len(melhor.name):
                melhor = r
    return melhor


async def trocar_cargo_patente(guild, membro, nova, motivo):
    """Tira TODOS os cargos de patente que a pessoa tiver e dá o da nova patente. Devolve avisos."""
    avisos = []
    novo = achar_cargo(guild, nova)
    velhos = [achar_cargo(guild, p) for p in regras.PATENTES]
    tirar = [r for r in membro.roles if any(r is v for v in velhos) and r is not novo]
    try:
        if tirar:
            await membro.remove_roles(*tirar, reason=motivo)
        if novo:
            if novo not in membro.roles:
                await membro.add_roles(novo, reason=motivo)
        else:
            avisos.append(f"Não achei o cargo **{nova}** no Discord; dê à mão.")
    except discord.Forbidden:
        avisos.append("Não consegui trocar o cargo de patente: arraste o cargo **PMH Bot** para cima dos cargos "
                      "de patente em Configurações do servidor → Cargos.")
    return avisos


def _apelido(membro):
    return membro.nick or membro.display_name


def _nome_do_apelido(apelido):
    return apelido.split("|", 1)[1].strip() if "|" in apelido else apelido


# =====================================================================
# mensagens de erro amigaveis
# =====================================================================
def msg_erro(e) -> str:
    e = getattr(e, "original", e)
    nome = type(e).__name__
    if isinstance(e, SemTeste):
        return f"⚠️ {e}"
    if isinstance(e, discord.Forbidden):
        return ("⚠️ O Discord não me deixou fazer isso. O cargo **PMH Bot** precisa ficar **acima** dos cargos "
                "que eu dou ou tiro, e eu preciso de permissão no canal.")
    if nome in ("APIError", "TransportError", "RefreshError") or "gspread" in type(e).__module__:
        return "⚠️ A planilha não respondeu agora. Espere 1 minuto e tente de novo."
    if isinstance(e, (ValueError, LookupError)) and str(e):
        return f"⚠️ {e}"
    return ("⚠️ Algo deu errado do meu lado e nada foi alterado. Tente de novo; se repetir, "
            f"mande um print desta mensagem para o RH. (código: `{nome}`)")


async def responder(i: discord.Interaction, texto: str = None, **kw):
    """Responde a interação, esteja ela respondida ou não (sempre só para quem usou)."""
    kw.setdefault("ephemeral", True)
    try:
        feito = i.response.is_done()
        feito = feito if isinstance(feito, bool) else False
    except Exception:  # noqa
        feito = False
    if feito:
        return await i.followup.send(texto, **kw)
    return await i.response.send_message(texto, **kw)


async def erro_comando(i: discord.Interaction, error):
    log.error("erro no comando %s", getattr(getattr(i, "command", None), "name", "?"), exc_info=error)
    try:
        await responder(i, msg_erro(error))
    except Exception:  # noqa
        pass


bot.tree.on_error = erro_comando


class BaseView(discord.ui.View):
    async def on_error(self, i, error, item=None):  # noqa
        log.error("erro em botão/menu", exc_info=error)
        try:
            await responder(i, msg_erro(error))
        except Exception:  # noqa
            pass


async def avisar_dm(guild, uid, texto):
    """Manda mensagem privada para a pessoa (se ela aceitar DMs). Nunca falha."""
    try:
        m = guild.get_member(uid) or await guild.fetch_member(uid)
        await m.send(texto)
    except Exception:  # noqa
        pass


class MotivoModal(discord.ui.Modal, title="Recusar pedido"):
    motivo = discord.ui.TextInput(label="Motivo da recusa", style=discord.TextStyle.paragraph, max_length=300,
                                  placeholder="Ex.: o ID não confere com o da cidade.")

    def __init__(self, ao_enviar):
        super().__init__()
        self.ao_enviar = ao_enviar

    async def on_submit(self, i: discord.Interaction):
        await self.ao_enviar(i, self.motivo.value.strip() or "Sem motivo informado")


def _campos(emb: discord.Embed):
    return {f.name: f.value for f in emb.fields}


# =====================================================================
# REGISTRO
# =====================================================================
class RegistroView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Registrar-se", emoji="📝", style=discord.ButtonStyle.primary, custom_id="reg:abrir")
    async def abrir(self, interaction: discord.Interaction, _):
        await interaction.response.send_modal(RegistroModal())

    @discord.ui.button(label="Atualizar dados", emoji="✏️", style=discord.ButtonStyle.secondary,
                       custom_id="reg:atualizar")
    async def atualizar(self, i: discord.Interaction, _):
        id_ = regras.id_do_apelido(_apelido(i.user))
        linha = await asyncio.to_thread(P(i.guild).buscar_por_id, id_) if id_ else None
        if not linha:
            return await i.response.send_message(
                "❌ Não te achei na planilha (seu apelido precisa ser `ID | Nome`). Se ainda não é registrado, "
                "clique em **Registrar-se**; se não, fale com o RH.", ephemeral=True)
        info = await asyncio.to_thread(P(i.guild).ler_linha, linha)
        view = AtualizarView(i.user.id, info)
        await i.response.send_message(
            f"**Seus dados hoje:** ID {info['id']} · {info['nome']} · {view.unidade_atual}\n"
            "**1.** Se mudou de **unidade**, escolha a nova no menu (se não mudou, deixe como está).\n"
            "**2.** Clique em **Continuar** e corrija o **nome** e/ou o **ID**.\n"
            "O pedido vai para o RH aprovar. Para mudar de **patente**, use o painel de promoção.",
            view=view, ephemeral=True)


UNIDADE_REGISTRO_DE = {v: k for k, v in regras.UNIDADE_PLANILHA.items()}   # PEN -> PENAL


class AtualizarView(BaseView):
    def __init__(self, user_id, info):
        super().__init__(timeout=600)
        self.user_id, self.info = user_id, info
        u = info["unidade"].strip().upper()
        self.unidade_atual = UNIDADE_REGISTRO_DE.get(u, u)
        self.unidade = self.unidade_atual
        sel = discord.ui.Select(placeholder=f"Unidade (atual: {self.unidade_atual})", options=[
            discord.SelectOption(label=u, default=(u == self.unidade_atual)) for u in regras.UNIDADES_REGISTRO])
        sel.callback = self._u
        self.add_item(sel)

    async def _u(self, i: discord.Interaction):
        self.unidade = i.data["values"][0]
        await i.response.defer()

    @discord.ui.button(label="Continuar", emoji="➡️", style=discord.ButtonStyle.success, row=1)
    async def continuar(self, i: discord.Interaction, _):
        await i.response.send_modal(AtualizarModal(self.info, self.unidade_atual, self.unidade))


class AtualizarModal(discord.ui.Modal, title="Atualizar meus dados"):
    nome = discord.ui.TextInput(label="Nome e sobrenome (igual ao da cidade)", max_length=40)
    id_novo = discord.ui.TextInput(label="ID (só números)", max_length=7)
    autorizado = discord.ui.TextInput(label="Autorizado por", max_length=60,
                                      placeholder="Quem autorizou essa mudança (ex.: 1323 | Rita)")

    def __init__(self, info, unidade_atual, unidade):
        super().__init__()
        self.info, self.unidade_atual, self.unidade = info, unidade_atual, unidade
        self.nome.default, self.id_novo.default = info["nome"], info["id"]

    async def on_submit(self, i: discord.Interaction):
        nome = " ".join(self.nome.value.split())
        id_ = re.sub(r"\D", "", self.id_novo.value or "")
        autorizado = " ".join((self.autorizado.value or "").split())
        if not autorizado:
            return await i.response.send_message("❌ Diga **quem autorizou** a mudança. "
                                                 "Clique em **Continuar** de novo.", ephemeral=True)
        if not id_ or len(nome.split()) < 2:
            return await i.response.send_message("❌ Coloque **nome e sobrenome** e o **ID só com números**. "
                                                 "Clique em **Continuar** de novo.", ephemeral=True)
        if (nome, id_, self.unidade) == (self.info["nome"], self.info["id"], self.unidade_atual):
            return await i.response.send_message("Nada mudou nos seus dados. 🙂", ephemeral=True)
        await i.response.defer(ephemeral=True)
        if id_ != self.info["id"] and await asyncio.to_thread(P(i.guild).buscar_por_id, id_):
            return await i.followup.send(f"❌ O ID **{id_}** já é de outra pessoa na planilha. Fale com o RH.",
                                         ephemeral=True)
        ch = canal_de("aprovacao", i.guild)
        if ch is None:
            return await i.followup.send("Canal de aprovação não configurado. Avise o RH.", ephemeral=True)

        def linha(antes, depois):
            return depois if antes == depois else f"~~{antes}~~ → **{depois}**"
        emb = discord.Embed(title="✏️ Atualização de cadastro", color=discord.Color.orange(),
                            description="RH / Alto Comando: confira e aprove.",
                            timestamp=datetime.now(timezone.utc))
        emb.add_field(name="Usuário", value=i.user.mention)
        emb.add_field(name="Patente", value=self.info["patente"])
        emb.add_field(name="ID", value=linha(self.info["id"], id_))
        emb.add_field(name="Nome", value=linha(self.info["nome"], nome))
        emb.add_field(name="Unidade", value=linha(self.unidade_atual, self.unidade))
        emb.add_field(name="Autorizado por", value=autorizado, inline=False)
        nome = nome.replace("|", "")
        emb.set_footer(text=f"uid:{i.user.id}|{self.info['id']}|{id_}|{nome}|{self.unidade_atual}|{self.unidade}")
        await ch.send(embed=emb, view=AtualizacaoView(), allowed_mentions=SEM_MENCAO)
        await i.followup.send("✅ Pedido de atualização enviado! Você recebe a resposta no privado.", ephemeral=True)


class AtualizacaoView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    async def _checar(self, i):
        if not await bot.pode_aprovar(i.user, "registro"):
            await i.response.send_message("Só o RH e o Alto Comando aprovam atualizações.", ephemeral=True)
            return False
        if i.message.id in bot._em_andamento:
            await i.response.send_message("Esse pedido já está sendo processado, aguarde.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Aprovar", emoji="✔️", style=discord.ButtonStyle.success, custom_id="atu:aprovar")
    async def aprovar(self, i: discord.Interaction, _):
        if not await self._checar(i):
            return
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer()
            emb = i.message.embeds[0]
            uid, id_velho, id_novo, nome, unid_velha, unid_nova = emb.footer.text.split(":", 1)[1].split("|")
            uid = int(uid)
            plan = P(i.guild)
            linha = await asyncio.to_thread(plan.buscar_por_id, id_velho)
            if not linha:
                return await i.followup.send(f"❌ Não achei o ID {id_velho} na planilha. Recuse este pedido.",
                                             ephemeral=True)
            if id_novo != id_velho and await asyncio.to_thread(plan.buscar_por_id, id_novo):
                return await i.followup.send(f"❌ O ID {id_novo} já está na planilha. Recuse este pedido.",
                                             ephemeral=True)
            nova = await asyncio.to_thread(plan.atualizar_cadastro, linha, id_novo, nome,
                                           regras.UNIDADE_PLANILHA.get(unid_nova, unid_nova))
            avisos = await _atualizar_discord(i.guild, uid, id_novo, nome, unid_velha, unid_nova)
            if id_novo != id_velho:                       # apreensões, ausências etc. passam para o ID novo
                try:
                    n = await asyncio.to_thread(plan.trocar_id_historico, id_velho, id_novo, nome)
                    if n:
                        avisos.append(f"Histórico passado para o ID novo ({n} registro(s)).")
                except Exception:  # noqa
                    log.exception("trocar id no historico")
                    avisos.append(f"Não consegui passar o histórico do ID {id_velho} para o {id_novo}; "
                                  "troque à mão nas abas Bot_.")
            emb.color = discord.Color.green()
            emb.add_field(name="Resultado", value=f"✅ Aprovado por {i.user.mention} (linha {nova} da planilha)",
                          inline=False)
            if avisos:
                emb.add_field(name="Atenção", value="\n".join(avisos), inline=False)
            await i.message.edit(embed=emb, view=None)
            await avisar_dm(i.guild, uid, "✅ Seus dados na Polícia Militar Hype foram **atualizados**: "
                                          f"{regras.apelido(id_novo, nome)} ({unid_nova}).")
        except Exception as e:  # noqa
            log.exception("erro ao aprovar atualizacao")
            await i.followup.send(msg_erro(e), ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Recusar", emoji="✖️", style=discord.ButtonStyle.danger, custom_id="atu:recusar")
    async def recusar(self, i: discord.Interaction, _):
        if not await self._checar(i):
            return
        msg = i.message

        async def concluir(i2, motivo):
            emb = msg.embeds[0]
            emb.color = discord.Color.red()
            emb.add_field(name="Resultado", value=f"❌ Recusado por {i2.user.mention}\n**Motivo:** {motivo}",
                          inline=False)
            await msg.edit(embed=emb, view=None)
            await i2.response.send_message("Pedido recusado.", ephemeral=True)
            uid = int(emb.footer.text.split(":", 1)[1].split("|")[0])
            await avisar_dm(i2.guild, uid, f"❌ Seu pedido de atualização de dados foi recusado.\n**Motivo:** {motivo}")
        await i.response.send_modal(MotivoModal(concluir))


async def _atualizar_discord(guild, uid, id_, nome, unid_velha, unid_nova):
    """Apelido novo e, se trocou de unidade, troca o cargo de unidade. Devolve avisos."""
    avisos = []
    membro = guild.get_member(uid) or await guild.fetch_member(uid)
    try:
        if unid_velha != unid_nova:
            def cargos(u):
                u = regras.SUBDIVISAO_DE.get(u, u)
                return [c for c in (achar_cargo(guild, n) for n in regras.CARGOS_UNIDADE.get(u, [u])) if c]
            tirar = [r for r in cargos(unid_velha) if r in membro.roles]
            novos = cargos(unid_nova)
            if tirar:
                await membro.remove_roles(*tirar, reason="Atualização de cadastro")
            if novos:
                await membro.add_roles(novos[0], reason="Atualização de cadastro")
            else:
                avisos.append(f"Não achei o cargo **{unid_nova}** no Discord; dê à mão.")
        await membro.edit(nick=regras.apelido(id_, nome), reason="Atualização de cadastro")
    except discord.Forbidden:
        avisos.append("Não consegui trocar cargo/apelido: o cargo **PMH Bot** precisa ficar acima dos outros.")
    return avisos


# =====================================================================
# /atualizar_dados: Comando, RH e Alto Comando atualizam os dados de outros policiais na hora
# (ex.: transferir vários de TOR para PENAL de uma vez, ou corrigir nome / ID de alguém)
# =====================================================================
MANTER = "Manter a unidade"


@bot.tree.command(name="atualizar_dados", description="Atualiza unidade, nome ou ID de policiais (Comando / RH / Alto Comando)")
async def atualizar_dados(i: discord.Interaction):
    if not await pode_pedir_promocao(i.user):
        return await i.response.send_message("Só o Comando, o RH e o Alto Comando usam o `/atualizar_dados`. "
                                             "Para mudar os seus dados, use o botão **Atualizar dados** do "
                                             "canal de registro.", ephemeral=True)
    await i.response.send_message(
        "**1.** Marque os policiais (até 25).\n"
        "**2.** Escolha a **nova unidade** (para trocar só nome/ID, deixe *Manter a unidade* e marque 1 pessoa).\n"
        "**3.** Clique em **Continuar**.", view=AtualizarOutrosView(i.user.id), ephemeral=True)


class AtualizarOutrosView(BaseView):
    def __init__(self, user_id):
        super().__init__(timeout=900)
        self.user_id, self.pessoas, self.unidade = user_id, [], None
        sel = discord.ui.UserSelect(placeholder="Policiais", min_values=1, max_values=25, row=0)
        sel.callback = self._pessoas(sel)
        self.add_item(sel)
        un = discord.ui.Select(placeholder="Nova unidade", row=1, options=[discord.SelectOption(label=MANTER)] + [
            discord.SelectOption(label=u) for u in regras.UNIDADES_REGISTRO])
        un.callback = self._unidade
        self.add_item(un)

    def _pessoas(self, sel):
        async def cb(i: discord.Interaction):
            self.pessoas = list(sel.values)
            await i.response.defer()
        return cb

    async def _unidade(self, i: discord.Interaction):
        v = i.data["values"][0]
        self.unidade = None if v == MANTER else v
        await i.response.defer()

    @discord.ui.button(label="Continuar", emoji="➡️", style=discord.ButtonStyle.success, row=2)
    async def continuar(self, i: discord.Interaction, _):
        if not self.pessoas:
            return await i.response.send_message("❌ Marque pelo menos um policial.", ephemeral=True)
        if len(self.pessoas) == 1:
            p = self.pessoas[0]
            id_ = regras.id_do_apelido(_apelido(p))
            linha = await asyncio.to_thread(P(i.guild).buscar_por_id, id_) if id_ else None
            if not linha:
                return await i.response.send_message(
                    f"❌ Não achei {p.mention} na planilha (o apelido precisa ser `ID | Nome`).", ephemeral=True)
            info = await asyncio.to_thread(P(i.guild).ler_linha, linha)
            return await i.response.send_modal(AtualizarUmModal(p, info, self.unidade))
        if not self.unidade:
            return await i.response.send_message("❌ Com mais de uma pessoa, escolha a **nova unidade**. "
                                                 "Nome e ID se trocam uma pessoa por vez.", ephemeral=True)
        await i.response.send_modal(AutorizadoModal(self.pessoas, self.unidade))


class AtualizarUmModal(discord.ui.Modal, title="Atualizar dados do policial"):
    nome = discord.ui.TextInput(label="Nome e sobrenome (igual ao da cidade)", max_length=40)
    id_novo = discord.ui.TextInput(label="ID (só números)", max_length=7)
    autorizado = discord.ui.TextInput(label="Autorizado por", max_length=60,
                                      placeholder="Quem autorizou (ex.: 503 | Shelby e 507 | Zé Pilintra)")

    def __init__(self, pessoa, info, unidade):
        super().__init__()
        self.pessoa, self.info, self.unidade = pessoa, info, unidade
        self.nome.default, self.id_novo.default = info["nome"], info["id"]

    async def on_submit(self, i: discord.Interaction):
        nome = " ".join(self.nome.value.split()).replace("|", "")
        id_ = re.sub(r"\D", "", self.id_novo.value or "")
        if not id_ or len(nome.split()) < 2:
            return await i.response.send_message("❌ Coloque **nome e sobrenome** e o **ID só com números**.",
                                                 ephemeral=True)
        await i.response.defer(ephemeral=True)
        await aplicar_atualizacoes(i, [self.pessoa], self.unidade, self.autorizado.value, {self.pessoa.id: (nome, id_)})


class AutorizadoModal(discord.ui.Modal, title="Atualizar dados"):
    autorizado = discord.ui.TextInput(label="Autorizado por", max_length=60,
                                      placeholder="Quem autorizou (ex.: 503 | Shelby e 507 | Zé Pilintra)")

    def __init__(self, pessoas, unidade):
        super().__init__()
        self.pessoas, self.unidade = pessoas, unidade

    async def on_submit(self, i: discord.Interaction):
        await i.response.defer(ephemeral=True)
        await aplicar_atualizacoes(i, self.pessoas, self.unidade, self.autorizado.value)


async def aplicar_atualizacoes(i, pessoas, unidade, autorizado, edicoes=None):
    """Aplica na hora: planilha (muda de bloco se precisar), apelido, cargo de unidade e histórico.
    Publica um resumo no canal de registro e avisa cada pessoa no privado."""
    autorizado = " ".join((autorizado or "").split())
    if not autorizado:
        return await i.followup.send("❌ Diga **quem autorizou** a mudança.", ephemeral=True)
    plan, feitos, erros, avisos = P(i.guild), [], [], []
    for p in pessoas:
        try:
            id_velho = regras.id_do_apelido(_apelido(p))
            linha = await asyncio.to_thread(plan.buscar_por_id, id_velho) if id_velho else None
            if not linha:
                erros.append(f"{p.mention}: não achei na planilha (apelido precisa ser `ID | Nome`).")
                continue
            info = await asyncio.to_thread(plan.ler_linha, linha)
            u = info["unidade"].strip().upper()
            unid_velha = UNIDADE_REGISTRO_DE.get(u, u)
            unid_nova = unidade or unid_velha
            nome, id_novo = (edicoes or {}).get(p.id, (info["nome"], info["id"]))
            if (nome, id_novo, unid_nova) == (info["nome"], info["id"], unid_velha):
                erros.append(f"{p.mention}: nada mudou.")
                continue
            if id_novo != info["id"] and await asyncio.to_thread(plan.buscar_por_id, id_novo):
                erros.append(f"{p.mention}: o ID **{id_novo}** já é de outra pessoa na planilha.")
                continue
            await asyncio.to_thread(plan.atualizar_cadastro, linha, id_novo, nome,
                                    regras.UNIDADE_PLANILHA.get(unid_nova, unid_nova))
            avisos += [f"{p.mention}: {a}" for a in await _atualizar_discord(i.guild, p.id, id_novo, nome,
                                                                             unid_velha, unid_nova)]
            if id_novo != info["id"]:
                try:
                    await asyncio.to_thread(plan.trocar_id_historico, info["id"], id_novo, nome)
                except Exception:  # noqa
                    log.exception("trocar id no historico")
                    avisos.append(f"{p.mention}: troque o ID {info['id']} → {id_novo} à mão nas abas Bot_.")

            def mud(a, b):
                return b if a == b else f"~~{a}~~ → **{b}**"
            feitos.append(f"{p.mention} · ID {mud(info['id'], id_novo)} · {mud(info['nome'], nome)} · "
                          f"{info['patente']} · {mud(unid_velha, unid_nova)}")
            await avisar_dm(i.guild, p.id, "✏️ Seus dados na Polícia Militar Hype foram **atualizados**: "
                                           f"{regras.apelido(id_novo, nome)} ({unid_nova}).")
        except Exception as e:  # noqa
            log.exception("atualizar dados de outro")
            erros.append(f"{p.mention}: {msg_erro(e)}")
    if feitos:
        await publicar_atualizacao(i, feitos, autorizado)
    txt = (f"✅ {len(feitos)} atualizado(s).\n" + "\n".join(feitos)) if feitos else "Nenhuma mudança feita."
    if erros:
        txt += "\n\n❌ " + "\n❌ ".join(erros)
    if avisos:
        txt += "\n\n⚠️ " + "\n⚠️ ".join(avisos)
    await i.followup.send(txt[:1990], ephemeral=True, allowed_mentions=SEM_MENCAO)


async def publicar_atualizacao(i, feitos, autorizado):
    """Posta o resumo no #registro (no lugar da mensagem manual) e traz o painel de volta para baixo."""
    try:
        ch = canal_de("registro", i.guild)
        if ch is None:
            return log.warning("canal de registro nao encontrado")
        emb = discord.Embed(title="✏️ Atualização de dados", color=discord.Color.orange(),
                            description="\n".join(feitos)[:4000], timestamp=datetime.now(timezone.utc))
        emb.add_field(name="Autorizado por", value=autorizado, inline=False)
        emb.set_footer(text=f"Feito por {i.user.display_name}")
        await ch.send(embed=emb, allowed_mentions=SEM_MENCAO)
        if await apagar_paineis_antigos(ch):
            await ch.send(embed=embed_painel(), view=RegistroView())
    except Exception:  # noqa
        log.exception("nao consegui publicar a atualizacao")


class RegistroModal(discord.ui.Modal, title="Registro na Polícia Militar Hype"):
    nome = discord.ui.TextInput(label="Nome e sobrenome do personagem",
                                placeholder="Igual ao da cidade, ex.: Lucas Alves", max_length=40)
    id_ = discord.ui.TextInput(label="ID (passaporte) da cidade",
                               placeholder="Só números, ex.: 4065", max_length=7)
    autorizado = discord.ui.TextInput(label="Autorizado por", max_length=60,
                                      placeholder="Quem autorizou sua entrada (ex.: 1323 | Rita)")

    async def on_submit(self, interaction: discord.Interaction):
        nome, erro = regras.validar_nome(self.nome.value)
        if erro:
            return await interaction.response.send_message(f"❌ {erro}\nClique em **Registrar-se** de novo.",
                                                           ephemeral=True)
        id_, erro = regras.validar_id(self.id_.value)
        if erro:
            return await interaction.response.send_message(f"❌ {erro}\nClique em **Registrar-se** de novo.",
                                                           ephemeral=True)
        autorizado = " ".join((self.autorizado.value or "").split())
        if not autorizado:
            return await interaction.response.send_message("❌ Diga **quem autorizou** sua entrada.\n"
                                                           "Clique em **Registrar-se** de novo.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        existe = await asyncio.to_thread(P(interaction.guild).buscar_por_id, id_)
        if existe:
            return await interaction.followup.send(
                f"❌ O ID **{id_}** já está registrado. Se ele é seu, fale com o RH.", ephemeral=True)
        view = EscolhaView(interaction.user.id, nome, id_, autorizado)
        await interaction.followup.send(
            f"Quase lá, **{nome}** (ID {id_})!\n"
            "**1.** Escolha a sua **patente** (quem está entrando agora é **Aluno**).\n"
            "**2.** Escolha a sua **unidade**.\n"
            "**3.** Diga se você é **Police Pass**.\n"
            "**4.** Clique em **Enviar pedido**.",
            view=view, ephemeral=True)


class EscolhaView(BaseView):
    def __init__(self, user_id, nome, id_, autorizado="-"):
        super().__init__(timeout=600)
        self.user_id, self.nome, self.id_, self.autorizado = user_id, nome, id_, autorizado
        self.patente = self.unidade = self.police_pass = None
        sp = discord.ui.Select(placeholder="1. Patente", options=[
            discord.SelectOption(label="Aluno", description="Quem está entrando agora na PM"),
            discord.SelectOption(label="Soldado", description="Só se você já é Soldado"),
            discord.SelectOption(label="Cabo", description="Só se você já é Cabo")])
        su = discord.ui.Select(placeholder="2. Unidade", options=[
            discord.SelectOption(label=u) for u in regras.UNIDADES_REGISTRO])
        spp = discord.ui.Select(placeholder="3. Você é Police Pass?", row=2, options=[
            discord.SelectOption(label="Sim", description="Tenho o Police Pass"),
            discord.SelectOption(label="Não")])
        sp.callback = self._p
        su.callback = self._u
        spp.callback = self._pp
        self.add_item(sp)
        self.add_item(su)
        self.add_item(spp)

    async def _p(self, i: discord.Interaction):
        self.patente = i.data["values"][0]
        await i.response.defer()

    async def _u(self, i: discord.Interaction):
        self.unidade = i.data["values"][0]
        await i.response.defer()

    async def _pp(self, i: discord.Interaction):
        self.police_pass = i.data["values"][0]
        await i.response.defer()

    @discord.ui.button(label="Enviar pedido", emoji="✅", style=discord.ButtonStyle.success, row=3)
    async def enviar(self, i: discord.Interaction, _):
        if not self.patente or not self.unidade or not self.police_pass:
            return await i.response.send_message("Escolha a **patente**, a **unidade** e se é **Police Pass** "
                                                 "nos menus primeiro.", ephemeral=True)
        ch = canal_de("aprovacao", i.guild)
        if ch is None:
            return await i.response.send_message("❌ Não achei o canal de aprovações. Avise o RH.", ephemeral=True)
        emb = discord.Embed(title="📝 Pedido de registro", color=discord.Color.blurple(),
                            description="RH / Alto Comando: confira o nome e o ID com a pessoa e clique em "
                                        "**Aprovar** ou **Recusar**.",
                            timestamp=datetime.now(timezone.utc))
        emb.add_field(name="Nome", value=self.nome)
        emb.add_field(name="ID", value=self.id_)
        emb.add_field(name="Patente", value=self.patente)
        emb.add_field(name="Unidade", value=self.unidade)
        emb.add_field(name="Police Pass", value=self.police_pass)
        emb.add_field(name="Usuário", value=f"<@{self.user_id}>")
        emb.add_field(name="Autorizado por", value=self.autorizado or "-", inline=False)
        emb.set_footer(text=f"uid:{self.user_id}")
        await ch.send(embed=emb, view=AprovacaoView(), allowed_mentions=SEM_MENCAO)
        await i.response.edit_message(
            content="✅ **Pedido enviado!** Quando for aprovado, você recebe os cargos e o apelido `ID | Nome` "
                    "automaticamente.", view=None)


class AprovacaoView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    async def _checar(self, i: discord.Interaction):
        if not await bot.pode_aprovar(i.user, "registro"):
            await i.response.send_message("Só o RH e o Alto Comando aprovam registros.", ephemeral=True)
            return False
        if i.message.id in bot._em_andamento:
            await i.response.send_message("Esse pedido já está sendo processado, aguarde.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Aprovar", emoji="✔️", style=discord.ButtonStyle.success, custom_id="reg:aprovar")
    async def aprovar(self, i: discord.Interaction, _):
        if not await self._checar(i):
            return
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer()
            c = _campos(i.message.embeds[0])
            uid = int(i.message.embeds[0].footer.text.split(":")[1])
            nome, id_, patente, unidade = c["Nome"], c["ID"], c["Patente"], c["Unidade"]
            plan = P(i.guild)
            if await asyncio.to_thread(plan.buscar_por_id, id_):
                return await i.followup.send(f"❌ O ID {id_} já está na planilha. Recuse este pedido.",
                                             ephemeral=True)
            linha = await asyncio.to_thread(plan.inserir, id_, nome, patente,
                                            regras.UNIDADE_PLANILHA.get(unidade, unidade))
            pp = c.get("Police Pass") == "Sim"
            avisos = await _aplicar_cargos(i.guild, uid, id_, nome, patente, unidade, pp)
            if pp:
                try:
                    await asyncio.to_thread(plan.marcar_police_pass, linha)
                except Exception:  # noqa
                    log.exception("police pass na planilha")
                    avisos.append("Não consegui pintar o ID de verde (Police Pass) na planilha; faça à mão.")
            emb = i.message.embeds[0]
            emb.color = discord.Color.green()
            emb.add_field(name="Resultado", value=f"✅ Aprovado por {i.user.mention} (linha {linha} da planilha)",
                          inline=False)
            if avisos:
                emb.add_field(name="Atenção", value="\n".join(avisos), inline=False)
            await i.message.edit(embed=emb, view=None)
            await publicar_registro(i, uid, nome, id_, patente, unidade)
            await avisar_dm(i.guild, uid, f"✅ Seu registro na Polícia Militar Hype foi **aprovado**! "
                                          f"Bem-vindo(a), {patente} {nome}. Use `/ajuda` para ver os comandos.")
        except Exception as e:  # noqa
            log.exception("erro ao aprovar registro")
            await i.followup.send(msg_erro(e), ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Recusar", emoji="✖️", style=discord.ButtonStyle.danger, custom_id="reg:recusar")
    async def recusar(self, i: discord.Interaction, _):
        if not await self._checar(i):
            return
        msg = i.message

        async def concluir(i2, motivo):
            emb = msg.embeds[0]
            emb.color = discord.Color.red()
            emb.add_field(name="Resultado", value=f"❌ Recusado por {i2.user.mention}\n**Motivo:** {motivo}",
                          inline=False)
            await msg.edit(embed=emb, view=None)
            await i2.response.send_message("Pedido recusado.", ephemeral=True)
            uid = int(emb.footer.text.split(":")[1])
            await avisar_dm(i2.guild, uid, f"❌ Seu pedido de registro foi recusado.\n**Motivo:** {motivo}\n"
                                           "Corrija e clique em **Registrar-se** de novo.")
        await i.response.send_modal(MotivoModal(concluir))


async def publicar_registro(i: discord.Interaction, uid, nome, id_, patente, unidade):
    """Registro aprovado: posta no #registro para todos verem. Nunca quebra a aprovação."""
    try:
        ch = canal_de("registro", i.guild)
        if ch is None:
            return log.warning("canal de registro nao encontrado")
        pub = discord.Embed(title="📝 Novo registro na PM", color=discord.Color.green(),
                            timestamp=datetime.now(timezone.utc))
        pub.add_field(name="Policial", value=f"<@{uid}>")
        pub.add_field(name="ID", value=id_)
        pub.add_field(name="Nome", value=nome)
        pub.add_field(name="Patente", value=patente)
        pub.add_field(name="Unidade", value=unidade)
        pub.set_footer(text=f"Aprovado por {i.user.display_name}")
        await ch.send(embed=pub, allowed_mentions=SEM_MENCAO)
        if await apagar_paineis_antigos(ch):               # o painel sobe com os posts: traz de volta para baixo
            await ch.send(embed=embed_painel(), view=RegistroView())
    except Exception:  # noqa
        log.exception("nao consegui publicar o registro")


async def _aplicar_cargos(guild: discord.Guild, uid: int, id_, nome, patente, unidade, police_pass=False):
    avisos = []
    membro = guild.get_member(uid) or await guild.fetch_member(uid)
    u = regras.SUBDIVISAO_DE.get(unidade, unidade)
    alvos = [[config.POLICIA_ROLE_NAME], [patente], regras.CARGOS_UNIDADE.get(u, [u])]
    if police_pass:
        alvos.append(["Police Pass"])
    cargos = []
    for nomes in alvos:
        r = next((c for c in (achar_cargo(guild, n) for n in nomes) if c), None)
        (cargos.append(r) if r else
         avisos.append(f"Não achei o cargo **{nomes[0]}** no Discord; dê esse cargo à mão."))
    try:
        if cargos:
            await membro.add_roles(*cargos, reason="Registro aprovado")
        await membro.edit(nick=regras.apelido(id_, nome), reason="Registro aprovado")
    except discord.Forbidden:
        avisos.append("Não consegui dar os cargos/apelido: o cargo **PMH Bot** precisa ficar acima dos outros.")
    return avisos


# =====================================================================
# /exoneracao
# =====================================================================
class ConfirmaView(BaseView):
    def __init__(self, autor_id):
        super().__init__(timeout=120)
        self.autor_id, self.ok = autor_id, None

    async def interaction_check(self, i):
        return i.user.id == self.autor_id

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.danger)
    async def sim(self, i, _):
        self.ok = True
        await i.response.defer()
        self.stop()

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def nao(self, i, _):
        self.ok = False
        await i.response.defer()
        self.stop()


async def executar_exoneracao(guild, pessoa, nome, id_, linha, motivo, quem, tem_bl, td, rot, responsavel=None):
    """Planilha primeiro (se falhar, levanta e nada acontece no Discord). Devolve lista de avisos."""
    problemas = []
    plan = P(guild)
    await asyncio.to_thread(plan.registrar_exoneracao, nome, id_ or "", motivo, quem,
                            f"BL {rot}" if tem_bl else "")
    if linha:
        await asyncio.to_thread(plan.remover, linha)
    ch = canal_de("exoneracoes", guild)
    if ch:
        await ch.send(f"**EXONERAÇÃO**\n- Nome: {nome}\n- ID: {id_ or '?'}\n- Motivo: {motivo}"
                      + (f"\n- BL: {rot}" if tem_bl else "") + f"\n- Responsável: {responsavel or quem}",
                      allowed_mentions=SEM_MENCAO)
    try:
        if tem_bl:
            ate = datetime.now(timezone.utc) + td
            await guild.ban(pessoa, reason=f"Exoneração com BL ({rot}): {motivo}", delete_message_seconds=0)
            await asyncio.to_thread(plan.salvar_ban, pessoa.id, ate.isoformat(), nome)
        else:
            await guild.kick(pessoa, reason=f"Exoneração: {motivo}")
    except discord.Forbidden:
        problemas.append("Não consegui expulsar/banir: o cargo do PMH Bot está abaixo do cargo da pessoa.")
    return problemas


@bot.tree.command(name="exoneracao", description="Exonera um policial: tira da planilha e expulsa ou bane (RH / Alto Comando)")
@app_commands.describe(pessoa="Quem será exonerado", motivo="Motivo da exoneração",
                       tem_bl="A pessoa leva BL da Polícia? (Sim = ban por um tempo; Não = só expulsa)",
                       duracao="Só se tiver BL: tempo do ban, ex.: 7 D (dias) ou 2 M (meses)")
async def exoneracao(i: discord.Interaction, pessoa: discord.Member, motivo: str,
                     tem_bl: bool, duracao: Optional[str] = None):
    if not await bot.pode_aprovar(i.user, "exoneracao"):
        return await i.response.send_message("Só o RH e o Alto Comando podem exonerar.", ephemeral=True)
    td = rot = None
    if tem_bl:
        if not duracao:
            return await i.response.send_message("Com BL, preencha a **duração** (ex.: `7 D` ou `2 M`).",
                                                 ephemeral=True)
        td, rot = regras.parse_duracao(duracao)
        if td is None:
            return await i.response.send_message(f"❌ {rot}", ephemeral=True)
    await i.response.defer(ephemeral=True)

    apelido = _apelido(pessoa)
    id_ = regras.id_do_apelido(apelido)
    linha = await asyncio.to_thread(P(i.guild).buscar_por_id, id_) if id_ else None
    nome = _nome_do_apelido(apelido)
    resumo = (f"**Confirme a exoneração**\n**Pessoa:** {pessoa.mention} ({apelido})\n**Motivo:** {motivo}\n"
              f"**O que vai acontecer:** {'ban por ' + rot if tem_bl else 'expulsão do servidor'} "
              f"e remoção da planilha\n"
              f"**Linha na planilha:** {linha if linha else '⚠️ não encontrada (apelido sem o ID)'}")
    view = ConfirmaView(i.user.id)
    await i.followup.send(resumo, view=view, ephemeral=True, allowed_mentions=SEM_MENCAO)
    await view.wait()
    if not view.ok:
        return await i.edit_original_response(content="Cancelado. Nada foi alterado.", view=None)

    try:
        problemas = await executar_exoneracao(i.guild, pessoa, nome, id_, linha, motivo, i.user.display_name,
                                              tem_bl, td, rot, i.user.mention)
    except Exception as e:  # noqa
        log.exception("planilha")
        return await i.edit_original_response(
            content="❌ A planilha falhou, então **nada foi feito no Discord**.\n" + msg_erro(e), view=None)
    await i.edit_original_response(
        content="✅ Exoneração concluída." + ("\n⚠️ " + "\n⚠️ ".join(problemas) if problemas else ""), view=None)


# =====================================================================
# desbanimento automatico
# =====================================================================
@tasks.loop(minutes=5)
async def desbanir_vencidos():
    await bot.wait_until_ready()   # nao roda antes do bot carregar os servidores
    for guild, plan in _contextos():
        try:
            for linha, uid in sorted(await asyncio.to_thread(plan.bans_vencidos), reverse=True):
                try:
                    await guild.unban(discord.Object(id=uid), reason="Fim do tempo da BL")
                except discord.NotFound:
                    pass
                await asyncio.to_thread(plan.apagar_ban, linha)
        except Exception:  # noqa
            log.exception("erro no desbanimento automatico")


# =====================================================================
# /advertencia
# =====================================================================
@bot.tree.command(name="advertencia", description="Aplica uma advertência: Verbal, P1, P2 ou P3 (RH / Alto Comando)")
@app_commands.describe(pessoa="Policial advertido",
                       nivel="Verbal (só registra), P1/P2 (marca na planilha) ou P3 (abre pedido de exoneração)",
                       motivo="Motivo da advertência", tem_bl="Só no P3: a pessoa leva BL da Polícia?",
                       duracao="Só no P3 com BL: tempo do ban, ex.: 7 D ou 2 M")
@app_commands.choices(nivel=[app_commands.Choice(name=n, value=n) for n in regras.NIVEIS_ADVERTENCIA])
async def advertencia(i: discord.Interaction, pessoa: discord.Member, nivel: app_commands.Choice[str],
                      motivo: str, tem_bl: bool = False, duracao: Optional[str] = None):
    if not await bot.pode_aprovar(i.user, "advertencia"):
        return await i.response.send_message("Só o RH e o Alto Comando aplicam advertências.", ephemeral=True)
    td = rot = None
    if nivel.value == "P3" and tem_bl:
        td, rot = regras.parse_duracao(duracao or "")
        if td is None:
            return await i.response.send_message(f"❌ {rot}", ephemeral=True)
    await i.response.defer(ephemeral=True)
    plan = P(i.guild)
    apelido = _apelido(pessoa)
    id_ = regras.id_do_apelido(apelido)
    nome = _nome_do_apelido(apelido)
    linha = await asyncio.to_thread(plan.buscar_por_id, id_) if id_ else None
    if not linha:
        return await i.followup.send("❌ Não achei essa pessoa na planilha. O apelido dela precisa estar no padrão "
                                     "`ID | Nome`.", ephemeral=True)
    await asyncio.to_thread(plan.log_advertencia, id_, nome, nivel.value, motivo, i.user.display_name)
    ch_adv = canal_de("advertencias", i.guild)
    if ch_adv:
        await ch_adv.send(f"**ADVERTÊNCIA {nivel.value}**\n- Nome: {nome}\n- ID: {id_}\n- Motivo: {motivo}\n"
                          f"- Aplicada por: {i.user.mention}", allowed_mentions=SEM_MENCAO)
    if nivel.value == "Verbal":
        return await i.followup.send(f"✅ Advertência verbal registrada para {nome}.", ephemeral=True)
    if nivel.value in ("P1", "P2"):
        n = int(nivel.value[1])
        cargo_txt = await dar_cargo_punicao(i.guild, pessoa, n)
        if await asyncio.to_thread(plan.punicao_marcada, linha, n):
            return await i.followup.send(f"⚠️ {nome} já tinha {nivel.value} marcada. A advertência foi registrada, "
                                         "a planilha ficou como estava." + cargo_txt, ephemeral=True)
        await asyncio.to_thread(plan.marcar_punicao, linha, n)
        return await i.followup.send(f"✅ {nivel.value} marcada na planilha para {nome}." + cargo_txt, ephemeral=True)
    # P3: so gera pedido, nunca exonera sozinho
    ch = canal_de("aprovacao", i.guild)
    if ch is None:
        return await i.followup.send("❌ Não achei o canal de aprovações.", ephemeral=True)
    emb = discord.Embed(title="⚠️ Pedido de exoneração (P3)", color=discord.Color.orange(),
                        description="Outro membro do RH / Alto Comando precisa aprovar.")
    emb.add_field(name="Pessoa", value=f"<@{pessoa.id}>")
    emb.add_field(name="Nome", value=nome)
    emb.add_field(name="ID", value=id_)
    emb.add_field(name="Motivo", value=f"P3 - {motivo}", inline=False)
    emb.add_field(name="BL", value=f"Sim, {rot}" if tem_bl else "Não")
    emb.add_field(name="Duração", value=duracao.strip() if tem_bl else "-")
    emb.add_field(name="Solicitante", value=i.user.mention)
    emb.set_footer(text=f"uid:{pessoa.id}")
    await ch.send(embed=emb, view=ExoneracaoP3View(), allowed_mentions=SEM_MENCAO)
    await i.followup.send("✅ P3 registrada. O pedido de exoneração foi para o canal de aprovações.", ephemeral=True)


async def dar_cargo_punicao(guild, pessoa, n):
    """P1/P2 dão o cargo Punição 1/2 no Discord (o cargo nunca é retirado pelo bot)."""
    cargo = achar_cargo(guild, f"Punição {n}")
    if cargo is None:
        return f"\n⚠️ Não achei o cargo **Punição {n}** no Discord; dê à mão."
    if cargo in getattr(pessoa, "roles", []):
        return ""
    try:
        await pessoa.add_roles(cargo, reason=f"Advertência P{n}")
        return f"\n✅ Cargo **{cargo.name}** dado."
    except discord.Forbidden:
        return f"\n⚠️ Não consegui dar o cargo **Punição {n}**: o cargo do PMH Bot está abaixo dele."


class ExoneracaoP3View(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Aprovar exoneração", style=discord.ButtonStyle.danger, custom_id="exo:aprovar")
    async def aprovar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "exoneracao"):
            return await i.response.send_message("Só o RH e o Alto Comando aprovam exonerações.", ephemeral=True)
        if i.message.id in bot._em_andamento:
            return await i.response.send_message("Já está sendo processado, aguarde.", ephemeral=True)
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer()
            emb = i.message.embeds[0]
            c = _campos(emb)
            uid = int(emb.footer.text.split(":")[1])
            pessoa = i.guild.get_member(uid)
            if pessoa is None:
                return await i.followup.send("A pessoa não está mais no servidor. Recuse e trate à mão.",
                                             ephemeral=True)
            tem_bl = c["BL"].startswith("Sim")
            td, rot = regras.parse_duracao(c["Duração"]) if tem_bl else (None, None)
            linha = await asyncio.to_thread(P(i.guild).buscar_por_id, c["ID"])
            problemas = await executar_exoneracao(i.guild, pessoa, c["Nome"], c["ID"], linha, c["Motivo"],
                                                  i.user.display_name, tem_bl, td, rot, i.user.mention)
            emb.color = discord.Color.dark_red()
            emb.add_field(name="Resultado", value=f"✅ Exonerado, aprovado por {i.user.mention}", inline=False)
            if problemas:
                emb.add_field(name="Atenção", value="\n".join(problemas), inline=False)
            await i.message.edit(embed=emb, view=None)
        except Exception as e:  # noqa
            log.exception("p3")
            await i.followup.send(msg_erro(e), ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Recusar", style=discord.ButtonStyle.secondary, custom_id="exo:recusar")
    async def recusar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "exoneracao"):
            return await i.response.send_message("Só o RH e o Alto Comando podem recusar.", ephemeral=True)
        msg = i.message

        async def concluir(i2, motivo):
            emb = msg.embeds[0]
            emb.color = discord.Color.light_grey()
            emb.add_field(name="Resultado", value=f"❌ Recusado por {i2.user.mention}\n**Motivo:** {motivo}",
                          inline=False)
            await msg.edit(embed=emb, view=None)
            await i2.response.send_message("Pedido recusado.", ephemeral=True)
        await i.response.send_modal(MotivoModal(concluir))


# =====================================================================
# /ausencia: qualquer policial envia; o RH / Alto Comando valida antes de valer na planilha
# =====================================================================
@bot.tree.command(name="ausencia", description="Pede uma ausência. O RH avalia antes de valer na planilha")
@app_commands.describe(dias="Quantos dias vai ficar fora (1 a 21)", motivo="Motivo da ausência")
async def ausencia(i: discord.Interaction, dias: int, motivo: str):
    await pedir_ausencia(i, dias, motivo)


def eh_policia(membro) -> bool:
    """Tem o cargo Polícia (ou é RH / Alto Comando)."""
    if bot.cargo_aprovador(membro):
        return True
    alvo = _palavras(config.POLICIA_ROLE_NAME)
    return any(_palavras(r.name)[-len(alvo):] == alvo for r in getattr(membro, "roles", []))


async def pedir_ausencia(i: discord.Interaction, dias, motivo: str):
    """Usado pelo /ausencia e pelo botão "Pedir ausência" (que funciona mesmo sem permissão de comandos)."""
    if not eh_policia(i.user):
        return await i.response.send_message("❌ Você não tem permissão para usar isso.",
                                             ephemeral=True)
    if not isinstance(dias, int) or not 1 <= dias <= 21:
        return await i.response.send_message("❌ Escolha de **1 a 21 dias**. Para mais tempo, fale com o RH.",
                                             ephemeral=True)
    apelido = _apelido(i.user)
    id_ = regras.id_do_apelido(apelido)
    if not id_:
        return await i.response.send_message("❌ Seu apelido no Discord precisa estar no padrão `ID | Nome`. "
                                             "Fale com o RH.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    plan = P(i.guild)
    if not await asyncio.to_thread(plan.buscar_por_id, id_):
        return await i.followup.send("❌ Você não está na planilha. Fale com o RH.", ephemeral=True)
    if await asyncio.to_thread(plan.ausencia_ativa, id_):
        return await i.followup.send("Você já tem uma ausência valendo ou esperando avaliação.", ephemeral=True)
    ch = canal_de("ausencias", i.guild)
    if ch is None:
        return await i.followup.send("❌ Não achei o canal de ausências. Avise o RH.", ephemeral=True)
    nome = _nome_do_apelido(apelido)
    ate = datetime.now(timezone.utc) + timedelta(days=dias)
    rot = f"{dias} dia" + ("s" if dias > 1 else "")
    proto = await asyncio.to_thread(plan.nova_ausencia, id_, nome, ate.isoformat(), motivo)
    emb = discord.Embed(title=f"🗓️ Pedido de ausência #{proto}", color=discord.Color.orange(),
                        description="RH / Alto Comando: clique em **Validar** para valer na planilha.",
                        timestamp=datetime.now(timezone.utc))
    emb.add_field(name="Policial", value=i.user.mention)
    emb.add_field(name="ID", value=id_)
    emb.add_field(name="Nome", value=nome)
    emb.add_field(name="Tempo", value=f"{rot} (até <t:{int(ate.timestamp())}:d>)")
    emb.add_field(name="Motivo", value=motivo, inline=False)
    emb.set_footer(text=f"aus:{proto}|uid:{i.user.id}")
    await ch.send(embed=emb, view=AusenciaView(), allowed_mentions=SEM_MENCAO)
    await i.followup.send(f"✅ Pedido de ausência #{proto} enviado ({rot}, até "
                          f"{ate.astimezone(BR):%d/%m}). Ele só vale depois que o RH validar.", ephemeral=True)


class AusenciaModal(discord.ui.Modal, title="Pedir ausência"):
    dias = discord.ui.TextInput(label="Quantos dias vai ficar fora? (1 a 21)", placeholder="Ex.: 3", max_length=2)
    motivo = discord.ui.TextInput(label="Motivo", style=discord.TextStyle.paragraph, max_length=300,
                                  placeholder="Ex.: viagem a trabalho")

    async def on_submit(self, i: discord.Interaction):
        txt = re.sub(r"\D", "", self.dias.value or "")
        if not txt:
            return await i.response.send_message("❌ Em **dias**, coloque só o número (de 1 a 21). "
                                                 "Clique em **Pedir ausência** de novo.", ephemeral=True)
        await pedir_ausencia(i, int(txt), self.motivo.value.strip() or "Sem motivo informado")


class PedirAusenciaView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Pedir ausência", emoji="🗓️", style=discord.ButtonStyle.primary, custom_id="aus:pedir")
    async def abrir(self, i: discord.Interaction, _):
        if not eh_policia(i.user):
            return await i.response.send_message("❌ Você não tem permissão para usar isso.",
                                                 ephemeral=True)
        await i.response.send_modal(AusenciaModal())


async def publicar_ausencia(i: discord.Interaction, pedido: discord.Embed, aus, uid):
    """Ausência validada: posta no #registrar-ausência para todos verem. Nunca quebra a validação."""
    try:
        ch = canal_de("ausencias_publico", i.guild)
        if ch is None:
            return log.warning("canal registrar-ausencia nao encontrado")
        c = _campos(pedido)
        volta = datetime.fromisoformat(aus["ate"])
        pub = discord.Embed(title="🗓️ Ausência registrada", color=discord.Color.green(),
                            timestamp=datetime.now(timezone.utc))
        pub.add_field(name="Policial", value=f"<@{uid}>" if uid else c.get("Nome", "-"))
        pub.add_field(name="ID", value=aus.get("id") or c.get("ID", "-"))
        pub.add_field(name="Nome", value=aus.get("nome") or c.get("Nome", "-"))
        pub.add_field(name="Tempo", value=(c.get("Tempo") or "-").split(" (")[0])
        pub.add_field(name="Volta em", value=f"{volta.astimezone(BR):%d/%m/%Y}")
        pub.add_field(name="Motivo", value=c.get("Motivo", "-"), inline=False)
        pub.set_footer(text=f"Validada por {i.user.display_name}")
        await ch.send(embed=pub, allowed_mentions=SEM_MENCAO)
        await repostar_texto(ch, "ausencia")               # o aviso com o botão volta para baixo
    except Exception:  # noqa
        log.exception("nao consegui publicar a ausencia")


class AusenciaView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    async def _avaliar(self, i: discord.Interaction, valida: bool, motivo: str = None):
        if i.message.id in bot._em_andamento:
            return await responder(i, "Já está sendo processado, aguarde.")
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer(ephemeral=True) if motivo else await i.response.defer()
            plan = P(i.guild)
            emb = i.message.embeds[0]
            proto = emb.footer.text.split("|")[0].split(":")[1]
            uid = int(emb.footer.text.split("uid:")[1]) if "uid:" in emb.footer.text else None
            linha_aba, aus = await asyncio.to_thread(plan.ausencia, proto)
            if aus is None or aus["status"] != "PENDENTE":
                return await i.followup.send(f"Esse pedido não está mais pendente ({aus and aus['status']}).",
                                             ephemeral=True)
            quem = i.user.display_name
            publicar = False
            if not valida:
                await asyncio.to_thread(plan.set_status_ausencia, linha_aba, "RECUSADA", quem)
                emb.color = discord.Color.red()
                txt = f"❌ Recusada por {i.user.mention}" + (f"\n**Motivo:** {motivo}" if motivo else "")
                aviso = f"❌ Seu pedido de ausência #{proto} foi recusado." + (f"\n**Motivo:** {motivo}" if motivo else "")
            elif datetime.fromisoformat(aus["ate"]) <= datetime.now(timezone.utc):
                await asyncio.to_thread(plan.set_status_ausencia, linha_aba, "EXPIRADA", quem)
                emb.color, txt, aviso = discord.Color.light_grey(), "⌛ O prazo já tinha acabado; nada mudou.", None
            else:
                linha = await asyncio.to_thread(plan.buscar_por_id, aus["id"])
                if linha:
                    await asyncio.to_thread(plan.set_status, linha, STATUS_AUSENCIA)
                await asyncio.to_thread(plan.set_status_ausencia, linha_aba, "ATIVA", quem)
                emb.color = discord.Color.green()
                txt = f"✅ Validada por {i.user.mention}" + ("" if linha else " (⚠️ ID não achado na planilha)")
                aviso = f"✅ Sua ausência #{proto} foi validada. Na volta, o status muda sozinho para ATIVO."
                publicar = True
            emb.add_field(name="Resultado", value=txt, inline=False)
            await i.message.edit(embed=emb, view=None)
            if publicar:
                await publicar_ausencia(i, emb, aus, uid)
            if motivo:
                await i.followup.send("Pedido recusado.", ephemeral=True)
            if aviso and uid:
                await avisar_dm(i.guild, uid, aviso)
        except Exception as e:  # noqa
            log.exception("ausencia")
            await i.followup.send(msg_erro(e), ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Validar", emoji="✔️", style=discord.ButtonStyle.success, custom_id="aus:validar")
    async def validar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "ausencia"):
            return await i.response.send_message("Só o RH e o Alto Comando avaliam ausências.", ephemeral=True)
        await self._avaliar(i, True)

    @discord.ui.button(label="Recusar", emoji="✖️", style=discord.ButtonStyle.danger, custom_id="aus:recusar")
    async def recusar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "ausencia"):
            return await i.response.send_message("Só o RH e o Alto Comando avaliam ausências.", ephemeral=True)
        msg = i.message

        async def concluir(i2, motivo):
            i2.message = msg
            await self._avaliar(i2, False, motivo)
        await i.response.send_modal(MotivoModal(concluir))


@tasks.loop(minutes=15)
async def encerrar_ausencias():
    await bot.wait_until_ready()   # nao roda antes do bot carregar os servidores
    for guild, plan in _contextos():
        try:
            ch = canal_de("ausencias", guild)
            for linha_aba, proto, id_ in await asyncio.to_thread(plan.ausencias_vencidas):
                linha = await asyncio.to_thread(plan.buscar_por_id, id_)
                if linha:
                    await asyncio.to_thread(plan.set_status, linha, STATUS_ATIVO)
                await asyncio.to_thread(plan.encerrar_ausencia, linha_aba)
                if ch:
                    await ch.send(f"🔙 Ausência #{proto} terminou: o ID {id_} voltou para ATIVO.")
            for linha_aba, proto, id_ in await asyncio.to_thread(plan.pedidos_ausencia_vencidos):
                await asyncio.to_thread(plan.set_status_ausencia, linha_aba, "EXPIRADA")
                if ch:
                    await ch.send(f"⌛ O pedido de ausência #{proto} (ID {id_}) passou do prazo sem ninguém avaliar; "
                                  "nada mudou na planilha.")
        except Exception:  # noqa
            log.exception("erro ao encerrar ausencias")


# =====================================================================
# conferencia diaria (somente relatorio, nao altera nada) - so no servidor principal
# =====================================================================
def _em_campos(emb, titulo, linhas):
    """Põe a lista em um ou mais campos (cada campo do Discord aceita até 1024 caracteres)."""
    if not linhas:
        return
    pedaco, n = [], 0
    for ln in ("• " + x for x in linhas):
        if pedaco and n + len(ln) + 1 > 1000:
            emb.add_field(name=f"{titulo} ({len(linhas)})", value="\n".join(pedaco), inline=False)
            titulo, pedaco, n = "↳ continuação", [], 0
        pedaco.append(ln)
        n += len(ln) + 1
    emb.add_field(name=f"{titulo} ({len(linhas)})" if not titulo.startswith("↳") else titulo,
                  value="\n".join(pedaco), inline=False)


def embed_conferencia(sem_planilha, sem_cargo, fora_padrao):
    emb = discord.Embed(title=f"📋 Conferência diária · {datetime.now(BR):%d/%m/%Y}", color=COR,
                        description="Comparação entre quem tem o cargo **Polícia** no Discord e a planilha. "
                                    "Staff fica de fora.")
    _em_campos(emb, "🔴 Têm o cargo, mas não estão na planilha", sem_planilha)
    _em_campos(emb, "🟡 Estão na planilha, mas sem o cargo no Discord", sem_cargo)
    _em_campos(emb, "⚪ Apelido fora do padrão ID | Nome", fora_padrao)
    return emb


def eh_staff(membro) -> bool:
    return any("staff" in r.name.lower() for r in getattr(membro, "roles", []))


@tasks.loop(time=dtime(hour=12, minute=0, tzinfo=BR))
async def conferencia_diaria():
    """Uma vez por dia, ao meio-dia (Brasília). Antes rodava a cada reinício do bot, por isso aparecia toda hora."""
    await bot.wait_until_ready()   # nao roda antes do bot carregar os servidores
    try:
        guild = bot.get_guild(config.GUILD_ID)
        if guild is None:
            return
        cargo = achar_cargo(guild, config.POLICIA_ROLE_NAME)
        if cargo is None:
            return
        no_discord = {}
        for m in cargo.members:
            if eh_staff(m):          # staff da cidade (HYPE | STAFF) não entra na conferência
                continue
            id_ = regras.id_do_apelido(_apelido(m))
            no_discord[id_ or f"sem-id:{m.id}"] = m
        so_d, so_p = regras.comparar_ids([k for k in no_discord if not k.startswith("sem-id")],
                                         await asyncio.to_thread(bot.planilha.ids_da_planilha))
        sem_id = [m for k, m in no_discord.items() if k.startswith("sem-id")]
        if not (so_d or so_p or sem_id):
            return
        ch = canal_de("conferencia", guild)
        if ch:
            nomes = {}
            if so_p:
                try:
                    nomes = await asyncio.to_thread(bot.planilha.nomes_por_id)
                except Exception:  # noqa
                    nomes = {}
            await ch.send(embed=embed_conferencia(
                [f"{no_discord[k].mention} · ID {k}" for k in so_d],
                [f"{k} | {nomes.get(k, '?')}" for k in so_p],
                [m.mention for m in sem_id]), allowed_mentions=SEM_MENCAO)
    except Exception:  # noqa
        log.exception("erro na conferencia diaria")


# =====================================================================
# /aprovador: so quem tem cargo de Alto Comando / RH mexe na lista extra (aba Bot_Config)
# =====================================================================
FUNCOES = ["registro", "exoneracao", "advertencia", "promocao", "ausencia", "todas"]


@bot.tree.command(name="aprovador", description="Libera alguém sem cargo de RH / Alto Comando para aprovar pedidos")
@app_commands.describe(acao="adicionar, remover ou listar", funcao="Qual tipo de pedido a pessoa poderá aprovar",
                       pessoa="Quem (não precisa para listar)")
@app_commands.choices(acao=[app_commands.Choice(name=a, value=a) for a in ("adicionar", "remover", "listar")],
                      funcao=[app_commands.Choice(name=f, value=f) for f in FUNCOES])
async def aprovador(i: discord.Interaction, acao: app_commands.Choice[str],
                    funcao: Optional[app_commands.Choice[str]] = None, pessoa: Optional[discord.Member] = None):
    if not bot.cargo_aprovador(i.user):
        return await i.response.send_message("Só quem tem cargo de Alto Comando ou RH mexe nessa lista.",
                                             ephemeral=True)
    await i.response.defer(ephemeral=True)
    plan = P(i.guild)
    if acao.value == "listar":
        dados = await asyncio.to_thread(plan.aprovadores_extra)
        txt = "\n".join(f"**{f}**: " + ", ".join(f"<@{u}>" for u in sorted(ids)) for f, ids in sorted(dados.items()))
        return await i.followup.send(txt or "Ninguém cadastrado além dos cargos Alto Comando e RH.", ephemeral=True,
                                     allowed_mentions=SEM_MENCAO)
    if funcao is None or pessoa is None:
        return await i.followup.send("Preencha a **função** e a **pessoa**.", ephemeral=True)
    if acao.value == "adicionar":
        ok = await asyncio.to_thread(plan.adicionar_aprovador, funcao.value, pessoa.id, i.user.display_name)
        msg = "✅ Cadastrado." if ok else "Essa pessoa já estava cadastrada nessa função."
    else:
        n = await asyncio.to_thread(plan.remover_aprovador, funcao.value, pessoa.id)
        msg = "✅ Removido." if n else "Essa pessoa não estava cadastrada nessa função."
    bot._cache_aprov = bot._cache_aprov_teste = (0.0, {})
    await i.followup.send(msg, ephemeral=True)


# =====================================================================
# /promocao: RH e Alto Comando promovem direto; Comando de unidade manda o pedido para o RH aprovar. Exige os 4 cursos basicos
# =====================================================================
async def pode_pedir_promocao(membro) -> bool:
    if await bot.pode_aprovar(membro, "promocao"):
        return True
    for r in membro.roles:
        limpo = re.sub(r"[^\w\s]", "", r.name.lower()).strip()
        if config.PROMOTER_ROLE_PREFIX and limpo.startswith(config.PROMOTER_ROLE_PREFIX):
            return True
    return False


async def _checar_promocao(id_, guild=None):
    """(linha, info, nova_patente, erro)."""
    plan = P(guild)
    linha = await asyncio.to_thread(plan.buscar_por_id, id_)
    if not linha:
        return None, None, None, "Não achei essa pessoa na planilha (o apelido precisa ser `ID | Nome`)."
    info = await asyncio.to_thread(plan.ler_linha, linha)
    if not info["patente"]:
        return linha, info, None, f"Não reconheci a patente da planilha: `{info['patente_txt']}`."
    nova = regras.proxima_patente(info["patente"])
    if nova is None:
        return linha, info, None, "Essa pessoa já está na patente mais alta."
    if not all(info["cursos"][:regras.CURSOS_BASICOS]):
        return linha, info, nova, "Essa pessoa não possui cursos básicos (A.B, A.C, M.D e P.N)."
    return linha, info, nova, None


async def efetivar_promocao(guild, uid, c, linha, nova, solicitante, aprovador):
    """Grava a promoção na planilha, troca o cargo, registra no log e posta no canal de promoções.
    c: dict com ID, Nome, Unidade, De, Motivo e (opcional) Autorizado por. Devolve (nova_linha, avisos)."""
    nova_linha = await asyncio.to_thread(P(guild).promover, linha, nova)
    avisos = []
    membro = guild.get_member(uid)
    if membro is None:
        avisos.append("A pessoa não está no servidor: os cargos não foram trocados.")
    else:
        avisos += await trocar_cargo_patente(guild, membro, nova, "Promoção")
    await asyncio.to_thread(P(guild).log_promocao, c["ID"], c["Nome"], c["Unidade"], c["De"], nova,
                            c["Motivo"] + (f" (autorizado por {c['Autorizado por']})"
                                           if c.get("Autorizado por") else ""),
                            solicitante, aprovador.display_name)
    ch_promo = canal_de("promocoes", guild)
    if ch_promo:
        await ch_promo.send(f"**PROMOÇÃO - {datetime.now(BR):%d/%m/%Y}**\n"
                            f"{c['De'].upper()} ➜ {nova.upper()}\n{c['ID']} | {c['Nome']} ({c['Unidade']})\n"
                            f"Autorizado por: {c.get('Autorizado por', '-')} · Aprovado por: {aprovador.mention}",
                            allowed_mentions=SEM_MENCAO)
    await avisar_dm(guild, uid, f"🎖️ Parabéns! Você foi promovido(a) a **{nova}**.")
    return nova_linha, avisos


@bot.tree.command(name="promocao", description="Promove para a próxima patente (Comando de unidade passa pelo RH)")
@app_commands.describe(pessoa="Quem será promovido", autorizado_por="Quem do Comando indicou a promoção",
                       motivo="Por que a pessoa merece a promoção")
async def promocao(i: discord.Interaction, pessoa: discord.Member, autorizado_por: discord.Member, motivo: str):
    direto = await bot.pode_aprovar(i.user, "promocao")          # RH e Alto Comando promovem na hora
    if not direto and not await pode_pedir_promocao(i.user):     # Comando de unidade manda para o RH aprovar
        return await i.response.send_message("Só o Comando, o RH e o Alto Comando usam o `/promocao`. Para pedir "
                                             "o seu up, use o painel de promoção.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    id_ = regras.id_do_apelido(_apelido(pessoa))
    if not id_:
        return await i.followup.send("❌ O apelido da pessoa precisa estar no padrão `ID | Nome`.", ephemeral=True)
    try:
        linha, info, nova, erro = await _checar_promocao(id_, i.guild)
        if erro:
            return await i.followup.send(f"❌ {erro}", ephemeral=True)
        if not direto:
            return await _pedir_promocao_ao_rh(i, pessoa, autorizado_por, motivo, id_, info, nova)
        c = {"ID": id_, "Nome": info["nome"], "Unidade": info["unidade"], "De": info["patente"],
             "Motivo": motivo, "Autorizado por": autorizado_por.mention}
        nova_linha, avisos = await efetivar_promocao(i.guild, pessoa.id, c, linha, nova,
                                                     i.user.display_name, i.user)
    except Exception as e:  # noqa
        log.exception("promocao")
        return await i.followup.send(msg_erro(e), ephemeral=True)
    txt = f"✅ {info['nome']} promovido(a) de **{info['patente']}** para **{nova}** (linha {nova_linha})."
    if avisos:
        txt += "\n⚠️ " + "\n⚠️ ".join(avisos)
    await i.followup.send(txt, ephemeral=True)


async def _pedir_promocao_ao_rh(i, pessoa, autorizado_por, motivo, id_, info, nova):
    ch = canal_de("pedidos_promocao", i.guild)
    if ch is None:
        return await i.followup.send("❌ Não achei o canal de pedidos de promoção.", ephemeral=True)
    emb = discord.Embed(title="⬆️ Pedido de promoção", color=discord.Color.blurple(),
                        description="RH / Alto Comando: clique em **Aprovar promoção** ou **Recusar**.",
                        timestamp=datetime.now(timezone.utc))
    emb.add_field(name="Pessoa", value=pessoa.mention)
    emb.add_field(name="Nome", value=info["nome"])
    emb.add_field(name="ID", value=id_)
    emb.add_field(name="Unidade", value=info["unidade"])
    emb.add_field(name="De", value=info["patente"])
    emb.add_field(name="Para", value=nova)
    emb.add_field(name="Motivo", value=motivo, inline=False)
    emb.add_field(name="Solicitante", value=i.user.mention)
    emb.add_field(name="Autorizado por", value=autorizado_por.mention)
    emb.set_footer(text=f"promo:{pessoa.id}|sol:{i.user.id}")
    await ch.send(embed=emb, view=PromocaoView(), allowed_mentions=SEM_MENCAO)
    await i.followup.send(f"✅ Pedido enviado: {info['nome']} de **{info['patente']}** para **{nova}**. "
                          "Agora é só aguardar a aprovação do RH.", ephemeral=True)


class PromocaoView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Aprovar promoção", emoji="✔️", style=discord.ButtonStyle.success,
                       custom_id="promo:aprovar")
    async def aprovar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "promocao"):
            return await i.response.send_message("Só o RH e o Alto Comando aprovam promoções.", ephemeral=True)
        if i.message.id in bot._em_andamento:
            return await i.response.send_message("Já está sendo processado, aguarde.", ephemeral=True)
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer()
            emb = i.message.embeds[0]
            c = _campos(emb)
            uid = int(emb.footer.text.split("|")[0].split(":")[1])
            linha, info, nova, erro = await _checar_promocao(c["ID"], i.guild)
            if erro or info["patente"] != c["De"] or nova != c["Para"]:
                return await i.followup.send("❌ A planilha mudou desde o pedido: " +
                                             (erro or f"agora está como {info['patente']}") +
                                             ". Recuse e peça de novo.", ephemeral=True)
            sol = emb.footer.text.split("sol:")[1] if "sol:" in emb.footer.text else "?"
            sol_m = i.guild.get_member(int(sol)) if sol.isdigit() else None
            nova_linha, avisos = await efetivar_promocao(i.guild, uid, c, linha, nova,
                                                         sol_m.display_name if sol_m else sol, i.user)
            emb.color = discord.Color.green()
            emb.add_field(name="Resultado", value=f"✅ Aprovado por {i.user.mention} (linha {nova_linha})",
                          inline=False)
            if avisos:
                emb.add_field(name="Atenção", value="\n".join(avisos), inline=False)
            await i.message.edit(embed=emb, view=None)
        except Exception as e:  # noqa
            log.exception("promocao")
            await i.followup.send(msg_erro(e), ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Recusar", emoji="✖️", style=discord.ButtonStyle.danger, custom_id="promo:recusar")
    async def recusar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "promocao"):
            return await i.response.send_message("Só o RH e o Alto Comando podem recusar.", ephemeral=True)
        msg = i.message

        async def concluir(i2, motivo):
            emb = msg.embeds[0]
            emb.color = discord.Color.red()
            emb.add_field(name="Resultado", value=f"❌ Recusado por {i2.user.mention}\n**Motivo:** {motivo}",
                          inline=False)
            await msg.edit(embed=emb, view=None)
            await i2.response.send_message("Pedido recusado.", ephemeral=True)
            uid = int(emb.footer.text.split("|")[0].split(":")[1])
            await avisar_dm(i2.guild, uid, f"❌ Seu pedido de promoção foi recusado.\n**Motivo:** {motivo}")
        await i.response.send_modal(MotivoModal(concluir))


# =====================================================================
# /rebaixar: RH e Alto Comando rebaixam na hora; o Comando da unidade pede e o RH / Alto Comando aprova
# =====================================================================
async def _checar_rebaixamento(id_, guild):
    plan = P(guild)
    linha = await asyncio.to_thread(plan.buscar_por_id, id_)
    if not linha:
        return None, None, None, "Não achei essa pessoa na planilha (o apelido precisa ser `ID | Nome`)."
    info = await asyncio.to_thread(plan.ler_linha, linha)
    if not info["patente"]:
        return linha, info, None, f"Não reconheci a patente da planilha: `{info['patente_txt']}`."
    nova = regras.patente_abaixo(info["patente"])
    if nova is None:
        return linha, info, None, "Essa pessoa já é Aluno, não tem como rebaixar."
    return linha, info, nova, None


async def aplicar_rebaixamento(guild, uid, linha, info, nova, motivo, solicitante, aprovador_membro):
    """Troca a patente na planilha e o cargo no Discord, registra e publica. Devolve (linha_final, avisos)."""
    plan = P(guild)
    nova_linha = await asyncio.to_thread(plan.promover, linha, nova, False)   # rebaixamento não muda a data
    avisos = []
    membro = guild.get_member(uid)
    if membro is None:
        avisos.append("A pessoa não está no servidor: os cargos não foram trocados.")
    else:
        avisos += await trocar_cargo_patente(guild, membro, nova, "Rebaixamento")
    await asyncio.to_thread(plan.log_rebaixamento, info["id"], info["nome"], info["unidade"], info["patente"], nova,
                            motivo, solicitante, aprovador_membro.display_name)
    ch = canal_de("rebaixamentos", guild)
    if ch:
        await ch.send(f"**REBAIXAMENTO - {datetime.now(BR):%d/%m/%Y}**\n"
                      f"{info['patente'].upper()} ➜ {nova.upper()}\n{info['id']} | {info['nome']} ({info['unidade']})\n"
                      f"Motivo: {motivo}\nResponsável: {aprovador_membro.mention}", allowed_mentions=SEM_MENCAO)
    await avisar_dm(guild, uid, f"⬇️ Você foi rebaixado(a) para **{nova}**.\n**Motivo:** {motivo}")
    return nova_linha, avisos


@bot.tree.command(name="rebaixar", description="Rebaixa um policial uma patente (Comando pede; RH / Alto Comando aprova)")
@app_commands.describe(pessoa="Quem será rebaixado", motivo="Motivo do rebaixamento")
async def rebaixar(i: discord.Interaction, pessoa: discord.Member, motivo: str):
    aprovador = await bot.pode_aprovar(i.user, "promocao")
    if not aprovador and not await pode_pedir_promocao(i.user):
        return await i.response.send_message("Só o Comando, o RH e o Alto Comando podem rebaixar.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    id_ = regras.id_do_apelido(_apelido(pessoa))
    if not id_:
        return await i.followup.send("❌ O apelido da pessoa precisa estar no padrão `ID | Nome`.", ephemeral=True)
    linha, info, nova, erro = await _checar_rebaixamento(id_, i.guild)
    if erro:
        return await i.followup.send(f"❌ {erro}", ephemeral=True)
    if aprovador:
        nova_linha, avisos = await aplicar_rebaixamento(i.guild, pessoa.id, linha, info, nova, motivo,
                                                        i.user.display_name, i.user)
        return await i.followup.send(f"✅ {info['nome']} rebaixado(a) de **{info['patente']}** para **{nova}**."
                                     + ("\n⚠️ " + "\n⚠️ ".join(avisos) if avisos else ""), ephemeral=True)
    ch = canal_de("aprovacao", i.guild)
    if ch is None:
        return await i.followup.send("❌ Não achei o canal de aprovações.", ephemeral=True)
    emb = discord.Embed(title="⬇️ Pedido de rebaixamento", color=discord.Color.orange(),
                        description="RH / Alto Comando: clique em **Aprovar rebaixamento** ou **Recusar**.",
                        timestamp=datetime.now(timezone.utc))
    emb.add_field(name="Pessoa", value=pessoa.mention)
    emb.add_field(name="Nome", value=info["nome"])
    emb.add_field(name="ID", value=id_)
    emb.add_field(name="Unidade", value=info["unidade"])
    emb.add_field(name="De", value=info["patente"])
    emb.add_field(name="Para", value=nova)
    emb.add_field(name="Motivo", value=motivo, inline=False)
    emb.add_field(name="Solicitante", value=i.user.mention)
    emb.set_footer(text=f"rebx:{pessoa.id}|sol:{i.user.id}")
    await ch.send(embed=emb, view=RebaixamentoView(), allowed_mentions=SEM_MENCAO)
    await i.followup.send(f"✅ Pedido enviado: {info['nome']} de **{info['patente']}** para **{nova}**. "
                          "O RH / Alto Comando vai avaliar.", ephemeral=True)


class RebaixamentoView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Aprovar rebaixamento", emoji="✔️", style=discord.ButtonStyle.success,
                       custom_id="rebx:aprovar")
    async def aprovar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "promocao"):
            return await i.response.send_message("Só o RH e o Alto Comando aprovam rebaixamentos.", ephemeral=True)
        if i.message.id in bot._em_andamento:
            return await i.response.send_message("Já está sendo processado, aguarde.", ephemeral=True)
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer()
            emb = i.message.embeds[0]
            c = _campos(emb)
            uid = int(emb.footer.text.split("|")[0].split(":")[1])
            linha, info, nova, erro = await _checar_rebaixamento(c["ID"], i.guild)
            if erro or info["patente"] != c["De"] or nova != c["Para"]:
                return await i.followup.send("❌ A planilha mudou desde o pedido: " +
                                             (erro or f"agora está como {info['patente']}") +
                                             ". Recuse e peça de novo.", ephemeral=True)
            sol = emb.footer.text.split("sol:")[1] if "sol:" in emb.footer.text else "?"
            sol_m = i.guild.get_member(int(sol)) if sol.isdigit() else None
            nova_linha, avisos = await aplicar_rebaixamento(i.guild, uid, linha, info, nova, c["Motivo"],
                                                            sol_m.display_name if sol_m else sol, i.user)
            emb.color = discord.Color.orange()
            emb.add_field(name="Resultado", value=f"✅ Aprovado por {i.user.mention} (linha {nova_linha})",
                          inline=False)
            if avisos:
                emb.add_field(name="Atenção", value="\n".join(avisos), inline=False)
            await i.message.edit(embed=emb, view=None)
        except Exception as e:  # noqa
            log.exception("rebaixamento")
            await i.followup.send(msg_erro(e), ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Recusar", emoji="✖️", style=discord.ButtonStyle.danger, custom_id="rebx:recusar")
    async def recusar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "promocao"):
            return await i.response.send_message("Só o RH e o Alto Comando podem recusar.", ephemeral=True)
        msg = i.message

        async def concluir(i2, motivo):
            emb = msg.embeds[0]
            emb.color = discord.Color.light_grey()
            emb.add_field(name="Resultado", value=f"❌ Recusado por {i2.user.mention}\n**Motivo:** {motivo}",
                          inline=False)
            await msg.edit(embed=emb, view=None)
            await i2.response.send_message("Pedido recusado.", ephemeral=True)
        await i.response.send_modal(MotivoModal(concluir))



# =====================================================================
# /apreensao: anexa o print no comando e preenche o boletim num formulário
# =====================================================================
class ApreensaoModal(discord.ui.Modal, title="Boletim de apreensão"):
    infrator = discord.ui.TextInput(label="Infrator (nome)", placeholder="Ex.: Vinicius Matia", max_length=60)
    id_infrator = discord.ui.TextInput(label="ID do infrator", placeholder="Ex.: 6700", max_length=12)
    descricao = discord.ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, max_length=500,
                                     placeholder="O que aconteceu na abordagem / apreensão")
    reducao = discord.ui.TextInput(label="Redução (%)", required=False,
                                   placeholder="Ex.: 20", max_length=5)
    motivo_reducao = discord.ui.TextInput(label="Motivo da redução", required=False, max_length=150,
                                          placeholder="Ex.: réu primário, colaborou")

    def __init__(self, foto, extras, artigos, advogado=False):
        super().__init__()
        self.foto, self.extras, self.artigos, self.advogado = foto, extras, artigos, advogado

    async def on_submit(self, i: discord.Interaction):
        porcento = codigo_penal.ler_porcentagem(self.reducao.value)
        motivo = (self.motivo_reducao.value or "").strip()
        if porcento is None:
            return await i.response.send_message("❌ Na **redução**, coloque só o número de 0 a 100 (ex.: `20`). "
                                                 "Clique em **Continuar** de novo.", ephemeral=True)
        if porcento and not motivo:
            return await i.response.send_message("❌ Informe o **motivo da redução**. "
                                                 "Clique em **Continuar** de novo.", ephemeral=True)
        await registrar_boletim(i, self.foto, self.extras, {
            "infrator": self.infrator.value.strip(), "id": self.id_infrator.value.strip(),
            "artigos": self.artigos, "descricao": self.descricao.value.strip(),
            "reducao": porcento, "motivo_reducao": motivo, "advogado": self.advogado})


def resumo_artigos(nums) -> str:
    if not nums:
        return "Nenhum artigo escolhido ainda."
    pena, multa = codigo_penal.calcular(nums)
    linhas = [f"• {codigo_penal.rotulo(n)} ({codigo_penal.detalhe(n)})" for n in nums]
    return "\n".join(linhas) + f"\n**Pena:** {pena} minutos · **Multa:** {codigo_penal.dinheiro(multa)}"


class ArtigosView(BaseView):
    """Menus com todo o código penal (25 artigos por menu) + botão para seguir para o boletim."""

    def __init__(self, user_id, foto, extras):
        super().__init__(timeout=900)
        self.user_id, self.foto, self.extras = user_id, foto, extras
        self.escolha = {}
        self.advogado = False
        self.menus = []
        for k, bloco in enumerate(codigo_penal.grupos()):
            sel = discord.ui.Select(
                placeholder=f"Artigos {bloco[0][0]} a {bloco[-1][0]}", min_values=0, max_values=len(bloco),
                row=k, options=[discord.SelectOption(label=codigo_penal.rotulo(n)[:100], value=str(n),
                                                     description=codigo_penal.detalhe(n)) for n, *_ in bloco])
            sel.callback = self._escolher(k, sel)
            self.menus.append(sel)
            self.add_item(sel)

    def artigos(self):
        return sorted(n for v in self.escolha.values() for n in v)

    def texto(self):
        return ("**Escolha os artigos** nos menus abaixo (pode marcar vários em cada um), marque se o infrator "
                "tem **advogado** e clique em **Continuar**.\n\n"
                f"**Advogado:** {'Sim' if self.advogado else 'Não'}\n" + resumo_artigos(self.artigos()))

    def _escolher(self, k, sel):
        async def cb(i: discord.Interaction):
            vals = {int(v) for v in i.data.get("values", [])}
            self.escolha[k] = vals
            for o in sel.options:                  # mantém marcado o que a pessoa escolheu
                o.default = int(o.value) in vals
            await i.response.edit_message(content=self.texto()[:1900], view=self)
        return cb

    @discord.ui.button(label="Advogado: Não", emoji="⚖️", style=discord.ButtonStyle.secondary, row=4)
    async def alternar_advogado(self, i: discord.Interaction, botao):
        self.advogado = not self.advogado
        botao.label = f"Advogado: {'Sim' if self.advogado else 'Não'}"
        await i.response.edit_message(content=self.texto()[:1900], view=self)

    @discord.ui.button(label="Continuar", emoji="➡️", style=discord.ButtonStyle.success, row=4)
    async def continuar(self, i: discord.Interaction, _):
        if not self.artigos():
            return await i.response.send_message("Escolha pelo menos **um artigo** nos menus.", ephemeral=True)
        await i.response.send_modal(ApreensaoModal(self.foto, self.extras, self.artigos(), self.advogado))


class PrintApreensaoModal(discord.ui.Modal, title="Registrar apreensão"):
    """1º passo pelo botão do painel: anexar o print (o canal fica fechado, então não dá para digitar /apreensao)."""
    foto = discord.ui.Label(text="Print da apreensão", description="Anexe o print da apreensão (obrigatório).",
                            component=discord.ui.FileUpload(required=True, max_values=1))

    async def on_submit(self, i: discord.Interaction):
        arquivos = list(getattr(self.foto.component, "values", None) or [])
        foto = arquivos[0] if arquivos else None
        if foto is None or not (getattr(foto, "content_type", "") or "").startswith("image/"):
            return await i.response.send_message("❌ O anexo precisa ser uma **imagem** (o print da apreensão). "
                                                 "Clique em **Registrar apreensão** de novo.", ephemeral=True)
        view = OficiaisApreensaoView(i.user.id, foto)
        await i.response.send_message(view.texto(), view=view, ephemeral=True)


class OficiaisApreensaoView(BaseView):
    """2º passo: marcar quem participou (opcional) e seguir para os artigos."""

    def __init__(self, user_id, foto):
        super().__init__(timeout=900)
        self.user_id, self.foto, self.extras = user_id, foto, []
        sel = discord.ui.UserSelect(placeholder="Outros oficiais que participaram (opcional)",
                                    min_values=0, max_values=3, row=0)
        sel.callback = self._marcar(sel)
        self.add_item(sel)

    def texto(self):
        return ("**Marque os outros oficiais** que participaram (se tiver) e clique em **Escolher artigos**.\n"
                "Só conta no ranking quem for marcado.")

    def _marcar(self, sel):
        async def cb(i: discord.Interaction):
            self.extras = list(sel.values)[:3]
            await i.response.defer()
        return cb

    @discord.ui.button(label="Escolher artigos", emoji="➡️", style=discord.ButtonStyle.success, row=1)
    async def seguir(self, i: discord.Interaction, _):
        view = ArtigosView(self.user_id, self.foto, self.extras)
        await i.response.edit_message(content=view.texto(), view=view)


class RegistrarApreensaoView(BaseView):
    """Botão fixo do painel do canal de apreensões."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Registrar apreensão", emoji="📸", style=discord.ButtonStyle.primary,
                       custom_id="apr:registrar")
    async def abrir(self, i: discord.Interaction, _):
        if not eh_policia(i.user):
            return await i.response.send_message("❌ Você não tem permissão para usar isso.", ephemeral=True)
        await i.response.send_modal(PrintApreensaoModal())


@bot.tree.command(name="apreensao", description="Registra uma apreensão: anexe o print, escolha os artigos e preencha o boletim")
@app_commands.describe(foto="Print da apreensão (obrigatório)", oficial2="Outro oficial que participou",
                       oficial3="Outro oficial que participou", oficial4="Outro oficial que participou")
async def apreensao(i: discord.Interaction, foto: discord.Attachment,
                    oficial2: Optional[discord.Member] = None, oficial3: Optional[discord.Member] = None,
                    oficial4: Optional[discord.Member] = None):
    if not (getattr(foto, "content_type", "") or "").startswith("image/"):
        return await i.response.send_message("❌ O anexo precisa ser uma **imagem** (o print da apreensão).",
                                             ephemeral=True)
    view = ArtigosView(i.user.id, foto, [oficial2, oficial3, oficial4])
    await i.response.send_message(view.texto(), view=view, ephemeral=True)


async def registrar_boletim(i: discord.Interaction, foto, extras, campos):
    await i.response.defer(ephemeral=True)
    plan = P(i.guild)
    vistos, oficiais, mencoes, avisos = set(), [], [], []
    for m in [i.user] + list(extras):
        if m is None or m.id in vistos:
            continue
        vistos.add(m.id)
        id_ = regras.id_do_apelido(_apelido(m))
        linha = await asyncio.to_thread(plan.buscar_por_id, id_) if id_ else None
        if not linha:
            if m is i.user:
                return await i.followup.send("❌ Você não está na planilha (seu apelido precisa ser `ID | Nome`). "
                                             "Fale com o RH.", ephemeral=True)
            avisos.append(f"{m.mention} não está na planilha e ficou sem crédito.")
            continue
        info = await asyncio.to_thread(plan.ler_linha, linha)
        oficiais.append((id_, info["nome"], unidade_para_ranking(info["unidade"], m)))
        mencoes.append(f"<@{m.id}>")
    nums = campos["artigos"]
    pena, multa = codigo_penal.calcular(nums)
    lista = "\n".join(f"• {codigo_penal.rotulo(n)}" for n in nums)
    cabeca = (f"**INFRATOR:** {campos['infrator']}\n**ID:** {campos['id']}\n"
              f"**OFICIAIS ENVOLVIDOS:** {' '.join(mencoes)}\n")
    fim = f"\n**DESCRIÇÃO:** {campos['descricao']}\n**ADVOGADO:** {'Sim' if campos.get('advogado') else 'Não'}\n\n"
    porcento = campos.get("reducao") or 0
    if porcento:
        pena_f, multa_f = codigo_penal.aplicar_reducao(pena, multa, porcento)
        fim += (f"**REDUÇÃO:** {porcento}% ({campos.get('motivo_reducao') or 'sem motivo'})\n"
                f"**PENA:** {pena_f} minutos (sem redução: {pena})\n"
                f"**MULTA:** {codigo_penal.dinheiro(multa_f)} (sem redução: {codigo_penal.dinheiro(multa)})")
    else:
        fim += f"**PENA:** {pena} minutos\n**MULTA:** {codigo_penal.dinheiro(multa)}"
    if len(cabeca) + len(lista) + len(fim) > 1900:          # muitos artigos: lista só os números
        lista = ", ".join(f"Art. {n}" for n in nums)
    boletim = cabeca + "**ARTIGOS:**\n" + lista + fim
    prova = foto.url
    ch = canal_de("apreensoes", i.guild)
    if ch:
        msg = await ch.send(boletim[:1900], file=await foto.to_file(), allowed_mentions=SEM_MENCAO)
        prova = getattr(msg, "jump_url", prova)
        await repostar_texto(ch, "apreensao")
    resumo = f"{campos['infrator']} (ID {campos['id']}) - " + ", ".join(f"Art. {n}" for n in nums)
    proto = await asyncio.to_thread(plan.registrar_apreensao, oficiais, resumo, prova,
                                    i.user.display_name, datetime.now(timezone.utc).isoformat())
    await i.followup.send(f"✅ Apreensão #{proto} registrada para {len(oficiais)} oficial(is)"
                          + (f" e postada em {ch.mention}." if ch and hasattr(ch, "mention") else ".")
                          + ("\n⚠️ " + "\n⚠️ ".join(avisos) if avisos else ""), ephemeral=True,
                          allowed_mentions=SEM_MENCAO)


MEDALHAS = ["🥇", "🥈", "🥉"]
# ordem das unidades no ranking (a mesma da planilha); as outras vêm depois e "Sem unidade" por último
ORDEM_RANKING = ["RPM", "PEN", "TOR", "GRR", "GAT"]


def _so_letras(txt):
    return re.sub(r"[^a-z0-9]", "", str(txt or "").lower())


# emoji do servidor de cada unidade (nomes como estão no Discord da PM)
EMOJI_UNIDADE = {"RPM": "RPM26", "PEN": "penal_26", "TOR": "TOR26", "COTH": "COTH26", "GRR": "GRR26", "GAT": "GAT26",
                 "GTM": "GTM26", "PMH": "PMH26", "Comando-Geral": "CMD",
                 "Sub. Comando-Geral": "CMD", "Alto Comando": "CMD"}


def emoji_unidade(guild, unidade):
    """Emoji do servidor da unidade (ex.: RPM -> :RPM26:). Se o nome não estiver na lista, procura um emoji
    chamado só com a sigla, com ou sem números (ex.: :PEN: ou :PEN26:). Vazio se não achar."""
    if guild is None:
        return ""
    emojis = {str(getattr(e, "name", "")).lower(): e for e in (getattr(guild, "emojis", None) or [])}
    nome = EMOJI_UNIDADE.get(unidade)
    if nome and nome.lower() in emojis:
        return str(emojis[nome.lower()]) + " "
    alvo = _so_letras(unidade)
    if alvo:
        for n in sorted(emojis, key=len):
            if re.fullmatch(re.escape(alvo) + r"\d*", n):
                return str(emojis[n]) + " "
    return ""


def _qtd(q):
    return f"**{q}** apreensão" if q == 1 else f"**{q}** apreensões"


async def texto_ranking(inicio, fim, guild=None):
    regs = await asyncio.to_thread(P(guild).apreensoes_entre, inicio.astimezone(timezone.utc),
                                   fim.astimezone(timezone.utc))
    membros = membros_por_id(guild) if guild is not None else {}
    for r in regs:      # registros antigos com GIP/RH contam na unidade principal da pessoa
        r["unidade"] = unidade_para_ranking(r["unidade"], membros.get(str(r["id"])))
    rk = regras.ranking_por_unidade(regs)
    rk = dict(sorted(rk.items(), key=lambda kv: (ORDEM_RANKING.index(kv[0]) if kv[0] in ORDEM_RANKING
                                                  else len(ORDEM_RANKING), kv[0] == "Sem unidade", kv[0])))
    titulo = (f"# 🏆 Ranking de Apreensões\n"
              f"📅 Semana de **{inicio:%d/%m}** a **{(fim - timedelta(days=1)):%d/%m}**\n\n")
    if not rk:
        return titulo + "Nenhuma apreensão registrada pelo painel nessa semana."
    partes = []
    for u, lista in rk.items():
        linhas = []
        for k, (n, id_, q) in enumerate(lista[:10], 1):
            pos = MEDALHAS[k - 1] if k <= 3 else f"`{k}º`"
            # menção (@apelido) quando a pessoa está no servidor; senão, nome e ID digitados
            quem = membros[id_].mention if id_ in membros else f"{n} ({id_})"
            linhas.append(f"{pos} {quem} — {_qtd(q)}")
        total = sum(q for _, _, q in lista)
        partes.append(f"### {emoji_unidade(guild, u)}{u}  ·  {_qtd(total)}\n" + "\n".join(linhas))
    return (titulo + "\n\n".join(partes))[:1990]


@bot.tree.command(name="ranking_apreensoes", description="Ranking de apreensões da semana por unidade (RH / Alto Comando)")
@app_commands.describe(semana="Semana atual ou a anterior")
@app_commands.choices(semana=[app_commands.Choice(name="atual", value="atual"),
                              app_commands.Choice(name="anterior", value="anterior")])
async def ranking_apreensoes(i: discord.Interaction, semana: Optional[app_commands.Choice[str]] = None):
    if not await bot.pode_aprovar(i.user, "todas"):
        return await i.response.send_message("O ranking é só para RH / Alto Comando.", ephemeral=True)
    await i.response.defer()
    ini, fim = regras.semana_de(datetime.now(BR))
    if semana and semana.value == "anterior":
        ini, fim = ini - timedelta(days=7), ini
    await i.followup.send(await texto_ranking(ini, fim, i.guild), allowed_mentions=SEM_MENCAO)


@tasks.loop(time=dtime(hour=0, minute=5, tzinfo=BR))
async def ranking_semanal():
    """Toda segunda 00:05 (Brasília) posta o ranking da semana que acabou."""
    await bot.wait_until_ready()   # nao roda antes do bot carregar os servidores
    agora = datetime.now(BR)
    if agora.weekday() != 0:
        return
    for guild, _ in _contextos():
        try:
            ch = canal_de("ranking", guild)
            if ch:
                ini, _f = regras.semana_de(agora)
                await ch.send(await texto_ranking(ini - timedelta(days=7), ini, guild), allowed_mentions=SEM_MENCAO)
        except Exception:  # noqa
            log.exception("erro no ranking semanal")


# =====================================================================
# /minha_ficha e /ajuda
# =====================================================================
@bot.tree.command(name="minha_ficha", description="Mostra seus dados na planilha e o que falta para a próxima patente")
async def minha_ficha(i: discord.Interaction):
    id_ = regras.id_do_apelido(_apelido(i.user))
    if not id_:
        return await i.response.send_message("❌ Seu apelido precisa estar no padrão `ID | Nome`. Se você ainda "
                                             "não se registrou, use o botão **Registrar-se**.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    plan = P(i.guild)
    linha = await asyncio.to_thread(plan.buscar_por_id, id_)
    if not linha:
        return await i.followup.send("❌ Você não está na planilha. Fale com o RH.", ephemeral=True)
    info = await asyncio.to_thread(plan.ler_linha, linha)
    datas = await asyncio.to_thread(plan.apreensoes_de, id_)
    ini, fim = regras.semana_de(datetime.now(BR))
    semana = sum(1 for d in datas if ini <= d.astimezone(BR) < fim)
    cursos = "  ".join(f"{'✅' if ok else '❌'} {n}" for n, ok in zip(regras.NOMES_CURSOS, info["cursos"]))
    emb = discord.Embed(title=f"🪪 {id_} | {info['nome']}", color=COR)
    emb.add_field(name="Patente", value=info["patente"] or info["patente_txt"] or "-")
    emb.add_field(name="Unidade", value=info["unidade"] or "-")
    emb.add_field(name="Status", value=info["status"] or "-")
    emb.add_field(name="Cursos", value=cursos or "-", inline=False)
    emb.add_field(name="Apreensões pelo /apreensao", value=f"{semana} nesta semana · {len(datas)} no total",
                  inline=False)
    emb.add_field(name="Próxima patente", value=regras.requisito_proxima(info["patente"]), inline=False)
    await i.followup.send(embed=emb, ephemeral=True)


AJUDA = [
    ("👮 Para todos", [
        ("Registrar-se (botão no canal de registro)", "Faz seu registro. Você preenche nome e ID, escolhe patente e "
         "unidade, e o RH aprova. Depois você recebe os cargos e o apelido `ID | Nome`."),
        ("Registrar apreensão (botão) ou /apreensao", "No canal de apreensões, clique em **📸 Registrar apreensão**, "
         "anexe o **print** e marque os outros oficiais (se tiver). Escolha os artigos "
         "no código penal, preencha infrator, ID, descrição e a redução (se tiver); pena e multa são calculadas sozinhas. "
         "O boletim é postado no canal de apreensões."),
        ("/ausencia", "Informe quantos **dias** vai ficar fora e o motivo. O RH valida e a planilha muda para "
         "AUSÊNCIA; na volta, ela volta sozinha para ATIVO."),
        ("/minha_ficha", "Mostra sua patente, unidade, cursos, apreensões e o que falta para subir."),
        ("Solicitar promoção (botão)", "Clique no botão do painel de promoção: o bot confere suas apreensões, "
         "seu tempo de PM e seus cursos e manda o pedido ao RH mostrando o que falta. Vale de Aluno até Cabo."),
    ]),
    ("🎖️ Comandantes", [
        ("/promocao", "Sobe alguém uma patente (exige os 4 cursos básicos). Do Comando de unidade, vai para o RH "
         "aprovar; do RH e do Alto Comando, promove na hora e publica no #promocoes."),
        ("/rebaixar", "Pede o rebaixamento de alguém uma patente abaixo. Vai para o RH / Alto Comando aprovar."),
        ("/atualizar_dados", "Troca a unidade de vários policiais de uma vez (ex.: TOR → PENAL) ou o nome / ID de "
         "um. Vale na hora: planilha, apelido e cargo de unidade; o resumo sai no canal de registro."),
        ("/curso (instrutores GIP)", "Escolha os cursos que aplicou e abra o painel. Os alunos clicam em "
         "**Participei**; ao clicar em **Finalizar curso**, os cursos são marcados na planilha de todos."),
    ]),
    ("🛡️ RH e Alto Comando", [
        ("Botões nos pedidos", "No canal de aprovações: **Aprovar** faz tudo sozinho (planilha, cargos, apelido); "
         "**Recusar** pede o motivo e avisa a pessoa por mensagem privada."),
        ("/advertencia", "Verbal só registra. P1 e P2 marcam na planilha e dão o cargo Punição 1 / 2. P3 abre um "
         "pedido de exoneração."),
        ("/rebaixar (RH e Alto Comando)", "Rebaixa na hora, troca o cargo e publica no #rebaixamento."),
        ("/exoneracao", "Tira da planilha e expulsa (ou bane por um tempo, se tiver BL). Pede confirmação antes."),
        ("/ranking_apreensoes", "Ranking da semana por unidade."),
        ("/alerta_cursos", "Manda no privado de quem está sem os cursos básicos (menos quem está de ausência) um alerta para fazer urgente "
         "(todos ou só uma pessoa, com prazo opcional)."),
        ("/aprovador", "Libera alguém sem cargo de RH / Alto Comando para aprovar pedidos."),
        ("/texto-...", "Um para cada canal (apreensao, registro, ausencia, promocao, curso, advertencia, exoneracao, "
         "rebaixamento, aprovacoes): posta um aviso curto explicando como usar o canal; o antigo é apagado."),
        ("/painel_registro, /painel_promocao e /painel_ticket", "Postam o botão de registro, o de pedir promoção "
         "ou o de abrir ticket no canal em que você estiver (o painel antigo é apagado)."),
    ]),
]


@bot.tree.command(name="ajuda", description="Explica como usar o PMH Bot")
async def ajuda(i: discord.Interaction):
    emb = discord.Embed(title="📘 Como usar o PMH Bot", color=COR,
                        description="Digite `/` no chat e escolha o comando. Os campos aparecem um por um, cada um "
                                    "com uma explicação. As respostas do bot só aparecem para você.")
    for secao, itens in AJUDA:
        emb.add_field(name=secao, value="\n".join(f"**{c}**: {t}" for c, t in itens)[:1024], inline=False)
    if not eh_principal(i.guild):
        emb.set_footer(text="Servidor de TESTE: tudo aqui grava na aba de teste, a planilha real não muda.")
    await i.response.send_message(embed=emb, ephemeral=True)


# =====================================================================
# painel de registro (so quando o RH quiser)
# =====================================================================
def embed_painel():
    return discord.Embed(title="📋 Registro - Polícia Militar Hype", color=COR,
                         description="Clique em **Registrar-se** e preencha seu **nome e sobrenome** (igual ao da "
                                     "cidade) e seu **ID**. Depois escolha a patente e a unidade.\n\n"
                                     "Já é registrado e mudou de **nome, ID ou unidade**? Clique em "
                                     "**Atualizar dados**.")


def view_do_texto(chave):
    """Botão que vai junto com o aviso do canal (ausência e apreensão têm botão)."""
    if chave == "ausencia":
        return PedirAusenciaView()
    if chave == "apreensao":
        return RegistrarApreensaoView()
    return None


async def repostar_texto(ch, chave):
    """Traz o aviso do canal (/texto-<chave>) de volta para baixo, se ele já estava postado lá."""
    try:
        titulo, linhas = TEXTOS_CANAL[chave]
        if await apagar_paineis_antigos(ch, titulo):
            view = view_do_texto(chave)
            extra = {"view": view} if view else {}
            await ch.send(embed=discord.Embed(title=titulo, color=COR, description="\n".join(linhas)), **extra)
    except Exception:  # noqa
        log.exception("nao consegui repostar o texto do canal")


async def apagar_paineis_antigos(ch, marca="Registro - Polícia Militar Hype"):
    """Apaga os painéis (com `marca` no título) que o próprio bot postou antes neste canal, para não duplicar."""
    apagados = 0
    try:
        async for m in ch.history(limit=100):
            if m.author.id != bot.user.id:
                continue
            titulo = m.embeds[0].title if m.embeds else ""
            if marca in (titulo or "") or marca in (m.content or ""):
                await m.delete()
                apagados += 1
    except Exception:  # noqa  (sem permissão para ler o histórico: só não apaga)
        log.exception("nao consegui apagar paineis antigos")
    return apagados


@bot.tree.command(name="painel_registro", description="Posta o botão de registro neste canal (RH / Alto Comando)")
async def painel_registro(i: discord.Interaction):
    if not await bot.pode_aprovar(i.user, "todas"):
        return await i.response.send_message("Só o RH e o Alto Comando postam o painel.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    apagados = await apagar_paineis_antigos(i.channel)
    await i.channel.send(embed=embed_painel(), view=RegistroView())
    await i.followup.send("✅ Painel postado." + (f" Apaguei {apagados} painel(is) antigo(s)." if apagados else ""),
                          ephemeral=True)


# =====================================================================
# painel de promocao: o proprio policial pede o up; o pedido cai no canal de aprovacoes
# =====================================================================
PATENTES_AUTO_PEDIDO = ("Aluno", "Soldado", "Cabo")   # acima de Cabo, so por indicacao do Comando
TITULO_PAINEL_PROMOCAO = "⬆️ Solicitar promoção"


def embed_painel_promocao():
    return discord.Embed(title=TITULO_PAINEL_PROMOCAO, color=COR,
                         description="Clique em **Solicitar promoção**. O bot confere seus requisitos e manda o pedido "
                                     "para o RH avaliar.\n\n" + "\n".join(
                                         regras.requisito_proxima(p) for p in PATENTES_AUTO_PEDIDO))


class SolicitarPromocaoView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Solicitar promoção", emoji="⬆️", style=discord.ButtonStyle.primary,
                       custom_id="promo:solicitar")
    async def solicitar(self, i: discord.Interaction, _):
        if not regras.id_do_apelido(_apelido(i.user)):
            return await i.response.send_message("❌ Seu apelido precisa estar no padrão `ID | Nome`. Faça o "
                                                 "registro primeiro.", ephemeral=True)
        await enviar_solicitacao_promocao(i)


async def contar_apreensoes(guild, membro, plan, id_):
    """Apreensões em que a pessoa foi marcada no canal de apreensões (registros feitos à mão ou pelo /apreensao).
    Se o bot não conseguir ler o canal, usa as registradas pelo /apreensao na planilha."""
    ch = canal_de("apreensoes", guild)
    if ch is not None:
        try:
            n = 0
            async for m in ch.history(limit=None):
                # m.mentions vem do Discord mesmo sem a intenção de conteúdo de mensagem (raw_mentions não)
                if any(u.id == membro.id for u in (getattr(m, "mentions", None) or [])):
                    n += 1
            return n, "canal de apreensões"
        except discord.Forbidden:
            log.warning("sem permissao para ler o canal de apreensoes")
    return len(await asyncio.to_thread(plan.apreensoes_de, id_)), "registros do /apreensao"


def dias_de_pm(membro):
    entrou = getattr(membro, "joined_at", None)
    if not entrou:
        return 0
    return (datetime.now(timezone.utc) - entrou).days


async def enviar_solicitacao_promocao(i: discord.Interaction):
    await i.response.defer(ephemeral=True)
    id_ = regras.id_do_apelido(_apelido(i.user))
    plan = P(i.guild)
    linha = await asyncio.to_thread(plan.buscar_por_id, id_) if id_ else None
    if not linha:
        return await i.followup.send("❌ Não achei você na planilha. Fale com o RH.", ephemeral=True)
    info = await asyncio.to_thread(plan.ler_linha, linha)
    patente = info["patente"]
    if patente not in PATENTES_AUTO_PEDIDO:
        return await i.followup.send("Acima de Cabo a promoção é por **indicação do Comando**, não por pedido.",
                                     ephemeral=True)
    nova = regras.proxima_patente(patente)
    apreensoes, fonte = await contar_apreensoes(i.guild, i.user, plan, id_)
    dias = dias_de_pm(i.user)
    ok, linhas = regras.conferir_criterios(patente, apreensoes, dias)
    faltam = [n for n, c in zip(regras.NOMES_CURSOS[:regras.CURSOS_BASICOS], info["cursos"]) if not c]
    linhas.append("✅ Cursos básicos" if not faltam else "❌ Cursos básicos: faltam " + ", ".join(faltam))
    ok = ok and not faltam
    ch = canal_de("pedidos_promocao", i.guild)
    if ch is None:
        return await i.followup.send("❌ Não achei o canal de aprovações. Avise o RH.", ephemeral=True)
    _, _, mentorias, obs = regras.CRITERIOS[patente]
    confirmar = []
    if mentorias:
        confirmar.append(f"Confirmar as {mentorias} mentorias realizadas.")
    if obs:
        confirmar.append(obs)
    titulo = ("⬆️ Pedido de promoção (conferido pelo bot)" if ok
              else "⚠️ Pedido de promoção (NÃO cumpre os requisitos)")
    emb = discord.Embed(title=titulo, color=discord.Color.blurple() if ok else discord.Color.orange(),
                        description="\n".join(linhas) + (f"\n\n**RH:** " + " ".join(confirmar) if confirmar else ""),
                        timestamp=datetime.now(timezone.utc))
    emb.add_field(name="Pessoa", value=i.user.mention)
    emb.add_field(name="Nome", value=info["nome"])
    emb.add_field(name="ID", value=id_)
    emb.add_field(name="Unidade", value=info["unidade"])
    emb.add_field(name="De", value=patente)
    emb.add_field(name="Para", value=nova)
    emb.add_field(name="Motivo", value=(f"Cumpriu os requisitos (apreensões contadas no {fonte})" if ok else
                                        f"Pediu mesmo sem cumprir os requisitos (apreensões contadas no {fonte})"),
                  inline=False)
    emb.add_field(name="Solicitante", value=i.user.mention)
    emb.set_footer(text=f"promo:{i.user.id}|sol:{i.user.id}")
    await ch.send(embed=emb, view=PromocaoView(), allowed_mentions=SEM_MENCAO)
    topo = (f"✅ Você cumpre os requisitos para **{nova}**!" if ok else
            f"⚠️ Você ainda não cumpre todos os requisitos para **{nova}**, mas o pedido foi enviado. "
            "O RH / Alto Comando decide.")
    await i.followup.send(topo + "\n" + "\n".join(linhas) +
                          "\n\nSeu pedido foi enviado. Você recebe uma mensagem no privado quando ele for avaliado.",
                          ephemeral=True)


# =====================================================================
# Tickets (alinhamento / dúvidas): canal novo com quem abriu + RH (marcado) + Alto Comando e staff (sem marcar)
# =====================================================================
TIPOS_TICKET = {"alinhamento": ("🤝", "Alinhamento"), "duvida": ("❓", "Dúvida")}
TITULO_PAINEL_TICKET = "🎫 Tickets - Polícia Militar Hype"


def embed_painel_ticket():
    return discord.Embed(title=TITULO_PAINEL_TICKET, color=COR, description=(
        "Precisa falar com o RH? Abra um ticket.\n\n"
        "🤝 **Alinhamento:** conversa sobre conduta, função ou situação na PM.\n"
        "❓ **Dúvida:** pergunta sobre regras, cursos, promoção, bot...\n\n"
        "Só você e a liderança (RH, Alto Comando e staff) veem o ticket."))


def nome_canal_ticket(tipo, membro):
    id_ = regras.id_do_apelido(_apelido(membro)) or str(membro.id)
    return f"{tipo}-{id_}"


def eh_rh(membro) -> bool:
    return any(_palavras(r.name)[-1:] == ["rh"] for r in getattr(membro, "roles", []) or [])


class TicketModal(discord.ui.Modal, title="Abrir ticket"):
    assunto = discord.ui.TextInput(label="Assunto", style=discord.TextStyle.paragraph, max_length=500,
                                   placeholder="Explique em poucas palavras o que você precisa")

    def __init__(self, tipo):
        super().__init__()
        self.tipo = tipo

    async def on_submit(self, i: discord.Interaction):
        await abrir_ticket(i, self.tipo, self.assunto.value.strip())


async def abrir_ticket(i: discord.Interaction, tipo, assunto):
    await i.response.defer(ephemeral=True)
    g = i.guild
    categoria = getattr(i.channel, "category", None)
    nome = nome_canal_ticket(tipo, i.user)
    for c in list(getattr(g, "text_channels", None) or []):
        if c.name == nome:
            return await i.followup.send(f"Você já tem um ticket aberto desse tipo: {c.mention}", ephemeral=True)
    rh = achar_cargo(g, "RH")
    pode = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                       attach_files=True, embed_links=True)
    perms = {g.default_role: discord.PermissionOverwrite(view_channel=False), i.user: pode,
             g.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                               manage_channels=True, embed_links=True)}
    if rh is not None:
        perms[rh] = pode
    for nome_cargo in ("Alto Comando", "HYPE | STAFF"):     # veem e podem responder, mas não são marcados
        cargo = achar_cargo(g, nome_cargo)
        if cargo is not None and cargo is not rh:
            perms[cargo] = pode
    try:
        ch = await g.create_text_channel(nome, category=categoria, overwrites=perms, topic=f"tk:{i.user.id}",
                                         reason=f"Ticket de {tipo} aberto por {i.user}")
    except discord.Forbidden:
        return await i.followup.send("❌ Não consegui criar o canal do ticket (o bot precisa da permissão "
                                     "**Gerenciar canais** nesta categoria). Avise o RH.", ephemeral=True)
    emoji, rotulo = TIPOS_TICKET[tipo]
    emb = discord.Embed(title=f"{emoji} Ticket de {rotulo.lower()}", color=COR, description=assunto or "-",
                        timestamp=datetime.now(timezone.utc))
    emb.add_field(name="Aberto por", value=i.user.mention)
    emb.set_footer(text=f"tk:{i.user.id}")
    chamada = f"{i.user.mention} {rh.mention if rh is not None else ''}".strip()
    await ch.send(content=f"{chamada}\nO RH já foi avisado. Pode escrever aqui.", embed=emb,
                  view=FecharTicketView())
    await i.followup.send(f"✅ Ticket aberto: {ch.mention}", ephemeral=True)


class TicketPainelView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    async def _abrir(self, i, tipo):
        if not eh_policia(i.user):
            return await i.response.send_message("❌ Você não tem permissão para usar isso.", ephemeral=True)
        await i.response.send_modal(TicketModal(tipo))

    @discord.ui.button(label="Alinhamento", emoji="🤝", style=discord.ButtonStyle.primary, custom_id="tk:alinhamento")
    async def alinhamento(self, i: discord.Interaction, _):
        await self._abrir(i, "alinhamento")

    @discord.ui.button(label="Dúvida", emoji="❓", style=discord.ButtonStyle.secondary, custom_id="tk:duvida")
    async def duvida(self, i: discord.Interaction, _):
        await self._abrir(i, "duvida")


async def garantir_canal_logs_tickets(g):
    """Cria o canal logs-tickets na categoria de Logs se ele ainda não existir (só RH, Alto Comando e o bot veem)."""
    try:
        if canal_de("tickets_log", g) is not None:
            return
        cat = next((c for c in getattr(g, "categories", []) or [] if "logs" in _palavras(c.name)), None)
        perms = {g.default_role: discord.PermissionOverwrite(view_channel=False),
                 g.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True,
                                                   embed_links=True, read_message_history=True)}
        for nome_cargo in ("RH", "Alto Comando"):
            cargo = achar_cargo(g, nome_cargo)
            if cargo is not None:
                perms[cargo] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                                           send_messages=False)
        await g.create_text_channel(config.NOMES_CANAIS["tickets_log"], category=cat, overwrites=perms,
                                    reason="Histórico dos tickets fechados (PMH Bot)")
        log.info("canal logs-tickets criado")
    except Exception:  # noqa  (sem permissão: o histórico só não é postado)
        log.exception("nao consegui criar o canal logs-tickets")


async def registrar_ticket_fechado(i: discord.Interaction, dono):
    """Posta no canal de logs dos tickets quem abriu, quem fechou e o histórico da conversa em .txt. Nunca falha."""
    try:
        ch = i.channel
        linhas, assunto, n = [], "-", 0
        async for m in ch.history(limit=None, oldest_first=True):
            quando = m.created_at.astimezone(BR).strftime("%d/%m %H:%M") if getattr(m, "created_at", None) else ""
            texto = m.content or ""
            if getattr(m.author, "bot", False) and m.embeds and str(m.embeds[0].footer.text or "").startswith("tk:"):
                assunto = m.embeds[0].description or "-"
                texto = (texto + f"\n[assunto] {assunto}").strip()
            anexos = " ".join(a.url for a in (getattr(m, "attachments", None) or []))
            if not texto and not anexos:
                texto = "(sem texto)" if config.LER_MENSAGENS else "(texto não disponível)"
            linhas.append(f"[{quando}] {m.author.display_name}: {texto}" + (f" {anexos}" if anexos else ""))
            n += 0 if getattr(m.author, "bot", False) else 1
        log_ch = canal_de("tickets_log", i.guild)
        if log_ch is None:
            return log.warning("canal de logs dos tickets nao encontrado")
        tipo = ch.name.split("-")[0]
        emoji, rotulo = TIPOS_TICKET.get(tipo, ("🎫", tipo))
        emb = discord.Embed(title=f"{emoji} Ticket de {rotulo.lower()} fechado", color=COR,
                            timestamp=datetime.now(timezone.utc))
        emb.add_field(name="Canal", value=ch.name)
        emb.add_field(name="Aberto por", value=f"<@{dono}>" if dono else "-")
        emb.add_field(name="Fechado por", value=i.user.mention)
        emb.add_field(name="Mensagens", value=str(n))
        emb.add_field(name="Assunto", value=assunto[:1000], inline=False)
        arquivo = discord.File(io.BytesIO("\n".join(linhas).encode("utf-8")), filename=f"{ch.name}.txt")
        await log_ch.send(embed=emb, file=arquivo, allowed_mentions=SEM_MENCAO)
    except Exception:  # noqa
        log.exception("nao consegui registrar o historico do ticket")


class FecharTicketView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Fechar ticket", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="tk:fechar")
    async def fechar(self, i: discord.Interaction, _):
        topo = getattr(i.channel, "topic", "") or ""
        dono = int(topo[3:]) if topo.startswith("tk:") and topo[3:].isdigit() else None
        if i.user.id != dono and not eh_rh(i.user):
            return await i.response.send_message("Só quem abriu ou o RH podem fechar.", ephemeral=True)
        await i.response.send_message(f"🔒 Ticket fechado por {i.user.mention}. O canal será apagado em 5 segundos.",
                                      allowed_mentions=SEM_MENCAO)
        await registrar_ticket_fechado(i, dono)
        await asyncio.sleep(5)
        try:
            await i.channel.delete(reason=f"Ticket fechado por {i.user}")
        except Exception:  # noqa
            log.exception("nao consegui apagar o canal do ticket")


@bot.tree.command(name="painel_ticket", description="Posta o painel de tickets neste canal (RH / Alto Comando)")
async def painel_ticket(i: discord.Interaction):
    if not await bot.pode_aprovar(i.user, "todas"):
        return await i.response.send_message("Só o RH e o Alto Comando postam o painel.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    apagados = await apagar_paineis_antigos(i.channel, TITULO_PAINEL_TICKET)
    await i.channel.send(embed=embed_painel_ticket(), view=TicketPainelView())
    await i.followup.send("✅ Painel de tickets postado." +
                          (f" Apaguei {apagados} painel(is) antigo(s)." if apagados else ""), ephemeral=True)


@bot.tree.command(name="painel_promocao", description="Posta o botão para o policial pedir promoção (RH / Alto Comando)")
async def painel_promocao(i: discord.Interaction):
    if not await bot.pode_aprovar(i.user, "todas"):
        return await i.response.send_message("Só o RH e o Alto Comando postam o painel.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    apagados = await apagar_paineis_antigos(i.channel, TITULO_PAINEL_PROMOCAO)
    await i.channel.send(embed=embed_painel_promocao(), view=SolicitarPromocaoView())
    await i.followup.send("✅ Painel de promoção postado." +
                          (f" Apaguei {apagados} painel(is) antigo(s)." if apagados else ""), ephemeral=True)



# =====================================================================
# /curso: o instrutor (GIP) abre um painel; os alunos clicam em "Participei"; ao finalizar, a planilha é marcada
# =====================================================================
RE_PARTICIPANTE = re.compile(r"<@(\d+)> \((\d+) \| ([^)]*)\)")


def eh_instrutor(membro) -> bool:
    if bot.cargo_aprovador(membro):
        return True
    for r in membro.roles:
        palavras = re.sub(r"[^\w\s]", " ", r.name.lower()).split()
        if "gip" in palavras:
            return True
    return False


def _estado_curso(emb):
    """(instrutor_id, [cursos], {uid: (id, nome)}) guardados no próprio painel (sobrevive a reinícios do bot)."""
    rodape = emb.footer.text or ""
    instrutor = int(re.search(r"instr:(\d+)", rodape).group(1))
    cursos = re.search(r"cursos:([^|]*)", rodape).group(1).split(",")
    partes = {int(u): (id_, n) for u, id_, n in RE_PARTICIPANTE.findall(emb.description or "")}
    return instrutor, [c for c in cursos if c], partes


def embed_curso(instrutor_id, cursos, partes, fechado=None):
    lista = "\n".join(f"• <@{u}> ({id_} | {n})" for u, (id_, n) in partes.items())
    emb = discord.Embed(title="🎓 Curso: " + ", ".join(cursos),
                        color=discord.Color.light_grey() if fechado else COR,
                        description=(f"**Instrutor:** <@{instrutor_id}>\n"
                                     + ("Clique em **Participei** se você fez este curso.\n" if not fechado else "")
                                     + f"\n**Participantes ({len(partes)}):**\n" + (lista or "_ninguém ainda_")))
    if fechado:
        emb.add_field(name="Resultado", value=fechado, inline=False)
    emb.set_footer(text=f"instr:{instrutor_id}|cursos:{','.join(cursos)}")
    return emb


class CursoView(BaseView):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Participei", emoji="🙋", style=discord.ButtonStyle.success, custom_id="curso:entrar")
    async def entrar(self, i: discord.Interaction, _):
        instrutor, cursos, partes = _estado_curso(i.message.embeds[0])
        id_ = regras.id_do_apelido(_apelido(i.user))
        if not id_:
            return await i.response.send_message("❌ Seu apelido precisa estar no padrão `ID | Nome`.", ephemeral=True)
        if i.user.id in partes:
            return await i.response.send_message("Você já está na lista.", ephemeral=True)
        partes[i.user.id] = (id_, _nome_do_apelido(_apelido(i.user)))
        await i.response.edit_message(embed=embed_curso(instrutor, cursos, partes))

    @discord.ui.button(label="Sair da lista", style=discord.ButtonStyle.secondary, custom_id="curso:sair")
    async def sair(self, i: discord.Interaction, _):
        instrutor, cursos, partes = _estado_curso(i.message.embeds[0])
        if i.user.id not in partes:
            return await i.response.send_message("Você não está na lista.", ephemeral=True)
        partes.pop(i.user.id)
        await i.response.edit_message(embed=embed_curso(instrutor, cursos, partes))

    @discord.ui.button(label="Finalizar curso", emoji="✅", style=discord.ButtonStyle.primary, custom_id="curso:finalizar")
    async def finalizar(self, i: discord.Interaction, _):
        instrutor, cursos, partes = _estado_curso(i.message.embeds[0])
        if i.user.id != instrutor and not bot.cargo_aprovador(i.user):
            return await i.response.send_message("Só o instrutor que abriu o curso (ou RH / Alto Comando) finaliza.",
                                                 ephemeral=True)
        if i.message.id in bot._em_andamento:
            return await i.response.send_message("Já está sendo finalizado, aguarde.", ephemeral=True)
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer()
            plan = P(i.guild)
            nomes = await asyncio.to_thread(plan.nomes_cursos)
            indices = [nomes.index(c) for c in cursos if c in nomes]
            ok, fora = [], []
            for uid, (id_, nome) in partes.items():
                linha = await asyncio.to_thread(plan.buscar_por_id, id_)
                if not linha:
                    fora.append(f"{id_} | {nome}")
                    continue
                await asyncio.to_thread(plan.marcar_cursos, linha, indices)
                ok.append(id_)
            for id_ in ok:     # mais cursos marcados muda a ordem dentro do bloco
                try:
                    linha = await asyncio.to_thread(plan.buscar_por_id, id_)
                    if linha:
                        await asyncio.to_thread(plan.ordenar_bloco_da_linha, linha)
                except Exception:  # noqa
                    log.exception("ordenar depois do curso")
            await asyncio.to_thread(plan.log_curso, cursos, i.user.display_name, ok)
            res = f"✅ Finalizado por {i.user.mention}: {len(ok)} participante(s) com o curso marcado na planilha."
            if fora:
                res += "\n⚠️ Não achei na planilha: " + ", ".join(fora)
            await i.message.edit(embed=embed_curso(instrutor, cursos, partes, fechado=res), view=None)
        except Exception as e:  # noqa
            log.exception("curso")
            await i.followup.send(msg_erro(e), ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.danger, custom_id="curso:cancelar")
    async def cancelar(self, i: discord.Interaction, _):
        instrutor, cursos, partes = _estado_curso(i.message.embeds[0])
        if i.user.id != instrutor and not bot.cargo_aprovador(i.user):
            return await i.response.send_message("Só o instrutor que abriu o curso cancela.", ephemeral=True)
        await i.response.edit_message(embed=embed_curso(instrutor, cursos, partes,
                                                        fechado=f"❌ Cancelado por {i.user.mention}. Nada foi marcado."),
                                      view=None)


class EscolhaCursoView(BaseView):
    def __init__(self, autor_id, nomes):
        super().__init__(timeout=300)
        self.autor_id, self.cursos = autor_id, []
        sel = discord.ui.Select(placeholder="Quais cursos você aplicou?", min_values=1, max_values=len(nomes),
                                options=[discord.SelectOption(label=n) for n in nomes])
        sel.callback = self._escolher
        self.add_item(sel)

    async def _escolher(self, i: discord.Interaction):
        self.cursos = list(i.data["values"])
        await i.response.defer()

    @discord.ui.button(label="Abrir painel do curso", emoji="🎓", style=discord.ButtonStyle.success, row=1)
    async def abrir(self, i: discord.Interaction, _):
        if not self.cursos:
            return await i.response.send_message("Escolha o curso (ou os cursos) no menu primeiro.", ephemeral=True)
        await i.channel.send(embed=embed_curso(self.autor_id, self.cursos, {}), view=CursoView())
        await i.response.edit_message(content="✅ Painel aberto. Quando todos clicarem em **Participei**, clique em "
                                              "**Finalizar curso** para marcar na planilha.", view=None)


@bot.tree.command(name="curso", description="Abre o painel de um curso para os participantes se marcarem (instrutores GIP)")
async def curso(i: discord.Interaction):
    if not eh_instrutor(i.user):
        return await i.response.send_message("Só instrutores da GIP (ou RH / Alto Comando) abrem cursos.",
                                             ephemeral=True)
    await i.response.defer(ephemeral=True)
    nomes = await asyncio.to_thread(P(i.guild).nomes_cursos)
    await i.followup.send("Escolha o curso (ou os cursos) que você aplicou e clique em **Abrir painel do curso**.",
                          view=EscolhaCursoView(i.user.id, nomes), ephemeral=True)



# =====================================================================
# /alerta_cursos: manda no privado de quem não tem os cursos básicos um alerta para fazer urgente
# =====================================================================
def texto_alerta_cursos(nome, faltam, prazo=None, quem=None):
    return ("🚨 **ALERTA URGENTE · Polícia Militar Hype**\n\n"
            f"Olá, **{nome}**! Você ainda **não concluiu os cursos básicos** obrigatórios.\n"
            f"❌ Falta(m): **{', '.join(faltam)}**\n\n"
            "Procure um **instrutor da GIP** e faça os cursos **o quanto antes**. "
            "Quem continuar sem os cursos básicos **pode ser exonerado**."
            + (f"\n⏰ **Prazo:** {prazo}" if prazo else "")
            + "\n\nDúvidas? Abra um ticket no Discord da PM."
            + (f"\n— Enviado por {quem}" if quem else ""))


def membros_por_id(guild):
    """{ID da cidade: membro do Discord}, lido do apelido `ID | Nome`."""
    saida = {}
    membros = getattr(guild, "members", None) or []
    for m in (membros.values() if isinstance(membros, dict) else membros):
        if getattr(m, "bot", False):
            continue
        id_ = regras.id_do_apelido(_apelido(m))
        if id_:
            saida[id_] = m
    return saida


@bot.tree.command(name="alerta_cursos",
                  description="Avisa no privado quem não tem os cursos básicos para fazer urgente (RH / Alto Comando)")
@app_commands.describe(pessoa="Só uma pessoa (deixe vazio para avisar todos que estão sem os cursos básicos)",
                       prazo="Opcional: prazo para fazer os cursos, ex.: até 15/12")
async def alerta_cursos(i: discord.Interaction, pessoa: Optional[discord.Member] = None,
                        prazo: Optional[str] = None):
    if not await bot.pode_aprovar(i.user, "todas"):
        return await i.response.send_message("Só o RH e o Alto Comando mandam o alerta de cursos.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    pendentes = await asyncio.to_thread(P(i.guild).sem_cursos_basicos)
    no_discord = membros_por_id(i.guild)
    if pessoa is not None:
        id_ = regras.id_do_apelido(_apelido(pessoa))
        if not id_:
            return await i.followup.send("❌ O apelido dessa pessoa não está no padrão `ID | Nome`.", ephemeral=True)
        if id_ in await asyncio.to_thread(P(i.guild).ids_em_ausencia):
            return await i.followup.send(f"🗓️ {pessoa.mention} está de ausência. O alerta não foi enviado.",
                                         ephemeral=True, allowed_mentions=SEM_MENCAO)
        pendentes = [p for p in pendentes if p[0] == id_]
        if not pendentes:
            return await i.followup.send(f"✅ {pessoa.mention} já tem os cursos básicos (ou não está na planilha).",
                                         ephemeral=True, allowed_mentions=SEM_MENCAO)
        no_discord[id_] = pessoa
    if not pendentes:
        return await i.followup.send("✅ Todo mundo da planilha já tem os cursos básicos.", ephemeral=True)

    achados = [(no_discord[id_], id_, nome, f) for id_, nome, f in pendentes if id_ in no_discord]
    fora = [f"{id_} | {nome}" for id_, nome, _ in pendentes if id_ not in no_discord]
    lista = "\n".join(f"• {m.mention} · falta {', '.join(f)}" for m, _, _, f in achados[:20])
    if len(achados) > 20:
        lista += f"\n… e mais {len(achados) - 20}"
    resumo = (f"**Confirme o alerta de cursos básicos**\n"
              f"Vai no privado de **{len(achados)}** pessoa(s)" + (f" · prazo: {prazo}" if prazo else "") + ".\n"
              "🗓️ Quem está de ausência fica de fora.\n"
              + (lista + "\n" if lista else "")
              + (f"⚠️ {len(fora)} sem cursos não foram achadas no Discord pelo apelido." if fora else ""))
    if not achados:
        return await i.followup.send(resumo, ephemeral=True, allowed_mentions=SEM_MENCAO)
    view = ConfirmaView(i.user.id)
    await i.followup.send(resumo[:1900], view=view, ephemeral=True, allowed_mentions=SEM_MENCAO)
    await view.wait()
    if not view.ok:
        return await i.edit_original_response(content="Cancelado. Ninguém foi avisado.", view=None)
    await i.edit_original_response(content=f"⏳ Enviando para {len(achados)} pessoa(s)...", view=None)

    enviados, falhas = 0, []
    for k, (m, id_, nome, faltam) in enumerate(achados):
        try:
            await m.send(texto_alerta_cursos(nome, faltam, prazo, i.user.display_name))
            enviados += 1
        except Exception:  # noqa  (DM fechada)
            falhas.append(f"{id_} | {nome}")
        if k + 1 < len(achados):
            await asyncio.sleep(1)     # sem estourar o limite de mensagens do Discord
    final = f"✅ Alerta enviado no privado de **{enviados}** pessoa(s)."
    if falhas:
        final += f"\n⚠️ DM fechada ({len(falhas)}): " + ", ".join(falhas)
    if fora:
        final += f"\n⚠️ Não achei no Discord ({len(fora)}): " + ", ".join(fora)
    await i.edit_original_response(content=final[:1900])


# =====================================================================
# /texto-...: o RH / Alto Comando posta no canal um aviso curto explicando como usar aquele canal
# =====================================================================
TEXTOS_CANAL = {
    "apreensao": ("📌 Como registrar uma apreensão", [
        "**1.** Clique em **📸 Registrar apreensão** aqui embaixo e anexe o print.",
        "**2.** Marque quem participou, escolha os artigos e o advogado e clique em **Continuar**.",
        "**3.** Preencha o boletim. Pena e multa saem calculadas.",
        "⚠️ Só conta no ranking quem for marcado.",
    ]),
    "ausencia": ("📌 Como pedir ausência", [
        "**1.** Clique no botão **🗓️ Pedir ausência** aqui embaixo.",
        "**2.** Coloque quantos **dias** vai ficar fora (de 1 a 21) e o **motivo**, e envie.",
        "Também dá para usar o comando `/ausencia`.",
        "O pedido só vale depois de validado. Você recebe a resposta no privado e, na volta, o status muda "
        "sozinho para ATIVO.",
    ]),
    "promocao": ("📌 Como pedir promoção", [
        "**1.** Clique em **Solicitar promoção** no painel deste canal.",
        "**2.** O bot confere sozinho suas apreensões, seu tempo de PM e seus cursos básicos.",
        "Se faltar algo, ele mostra o que falta. Se estiver tudo certo, o pedido segue para avaliação e "
        "você recebe a resposta no privado.",
        "Use `/minha_ficha` para ver como você está antes de pedir.",
    ]),
    "registro": ("📌 Como se registrar", [
        "**1.** Clique em **Registrar-se** no painel deste canal.",
        "**2.** Preencha seu **nome e sobrenome** igual ao da cidade (ex.: Lucas Alves) e seu **ID** (só números).",
        "**3.** Escolha a patente (quem está entrando agora é **Aluno**), a unidade e se é **Police Pass**, e clique em **Enviar pedido**.",
        "Quando for aprovado, você recebe os cargos e o apelido `ID | Nome` automaticamente.",
    ]),
    "advertencia": ("📌 Como aplicar advertência (RH / Alto Comando)", [
        "**1.** Digite `/advertencia` e marque a **pessoa**.",
        "**2.** Escolha o **nível**: **Verbal** (só registra), **P1** ou **P2** (marca na planilha e dá o cargo "
        "Punição) ou **P3** (abre um pedido de exoneração).",
        "**3.** Escreva o **motivo**. No P3, informe também se a pessoa leva BL e por quanto tempo.",
        "A advertência é postada neste canal.",
    ]),
    "exoneracao": ("📌 Como exonerar (RH / Alto Comando)", [
        "**1.** Digite `/exoneracao`, marque a **pessoa** e escreva o **motivo**.",
        "**2.** Em `tem_bl`, escolha **Sim** se a pessoa leva BL da Polícia e informe a **duração** "
        "(ex.: `7 D` para dias ou `2 M` para meses). Sem BL, ela só é expulsa.",
        "**3.** Confira o resumo e clique em **Confirmar**.",
        "O bot tira a pessoa da planilha, registra a exoneração e posta neste canal. Com BL, o ban sai sozinho no fim do prazo.",
    ]),
    "rebaixamento": ("📌 Como rebaixar", [
        "**1.** Digite `/rebaixar`, marque a **pessoa** e escreva o **motivo**.",
        "**RH e Alto Comando:** vale na hora; o bot desce uma patente, troca o cargo e posta neste canal.",
        "**Comando das unidades:** vira um pedido que o RH / Alto Comando aprova ou recusa.",
    ]),
    "aprovacoes": ("📌 Como avaliar os pedidos (RH / Alto Comando)", [
        "Registros, ausências, promoções, rebaixamentos e P3 chegam aqui com botões.",
        "**Aprovar / Validar:** o bot faz tudo sozinho (planilha, cargos, apelido) e avisa a pessoa no privado.",
        "**Recusar:** pede o motivo, que aparece no pedido e vai para a pessoa no privado.",
        "Confira nome e ID com a pessoa antes de aprovar um registro.",
    ]),
    "curso": ("📌 Como funcionam os cursos", [
        "**Instrutor:** digite `/curso`, escolha os cursos que aplicou e clique em **Abrir painel do curso**.",
        "**Participantes:** cliquem em **🙋 Participei** no painel.",
        "**Instrutor:** no fim, clique em **Finalizar curso**: os cursos são marcados na planilha de todos da lista.",
    ]),
}


async def postar_texto(i: discord.Interaction, chave):
    if not await bot.pode_aprovar(i.user, "todas"):
        return await i.response.send_message("Só o RH e o Alto Comando postam esses avisos.", ephemeral=True)
    titulo, linhas = TEXTOS_CANAL[chave]
    await i.response.defer(ephemeral=True)
    await apagar_paineis_antigos(i.channel, titulo)
    view = view_do_texto(chave)
    await i.channel.send(embed=discord.Embed(title=titulo, color=COR, description="\n".join(linhas)),
                         **({"view": view} if view else {}))
    await i.followup.send("✅ Aviso postado neste canal (o anterior, se tinha, foi apagado).", ephemeral=True)


@bot.tree.command(name="texto-apreensao", description="Posta no canal como registrar uma apreensão (RH / Alto Comando)")
async def texto_apreensao(i: discord.Interaction):
    await postar_texto(i, "apreensao")


@bot.tree.command(name="texto-ausencia", description="Posta no canal como pedir ausência (RH / Alto Comando)")
async def texto_ausencia(i: discord.Interaction):
    await postar_texto(i, "ausencia")


@bot.tree.command(name="texto-promocao", description="Posta no canal como pedir promoção (RH / Alto Comando)")
async def texto_promocao(i: discord.Interaction):
    await postar_texto(i, "promocao")


@bot.tree.command(name="texto-registro", description="Posta no canal como se registrar (RH / Alto Comando)")
async def texto_registro(i: discord.Interaction):
    await postar_texto(i, "registro")


@bot.tree.command(name="texto-advertencia", description="Posta no canal como aplicar advertência (RH / Alto Comando)")
async def texto_advertencia(i: discord.Interaction):
    await postar_texto(i, "advertencia")


@bot.tree.command(name="texto-exoneracao", description="Posta no canal como exonerar (RH / Alto Comando)")
async def texto_exoneracao(i: discord.Interaction):
    await postar_texto(i, "exoneracao")


@bot.tree.command(name="texto-rebaixamento", description="Posta no canal como rebaixar (RH / Alto Comando)")
async def texto_rebaixamento(i: discord.Interaction):
    await postar_texto(i, "rebaixamento")


@bot.tree.command(name="texto-aprovacoes", description="Posta no canal como avaliar os pedidos (RH / Alto Comando)")
async def texto_aprovacoes(i: discord.Interaction):
    await postar_texto(i, "aprovacoes")


@bot.tree.command(name="texto-curso", description="Posta no canal como funcionam os cursos (RH / Alto Comando)")
async def texto_curso(i: discord.Interaction):
    await postar_texto(i, "curso")



# =====================================================================
# /configurar_teste: monta o servidor de teste (cargos e canais que faltam). Nunca roda no servidor da PM.
# =====================================================================
CARGOS_TESTE = ["Alto Comando", "RH", "GIP", "Punição 1", "Punição 2", "Comando - RPM", "3º Sargento", "Cabo", "Soldado", "Aluno",
                "RPM", "TOR", "GRR", "GAT", "PENAL", "Police Pass", config.POLICIA_ROLE_NAME]
CANAIS_TESTE = ["registro", "solicitar-promocao", "aprovacoes-bot", "exoneracoes", "advertencias", "promocoes",
                "rebaixamento",
                "registro-apreensao", "logs-ausencia", "registrar-ausencia"]


@bot.tree.command(name="configurar_teste", description="Cria os cargos e canais do bot no servidor de TESTE")
async def configurar_teste(i: discord.Interaction):
    if eh_principal(i.guild):
        return await i.response.send_message("Esse comando só funciona no servidor de teste.", ephemeral=True)
    perms = getattr(i.user, "guild_permissions", None)
    if not (getattr(perms, "administrator", False) or getattr(perms, "manage_guild", False)):
        return await i.response.send_message("Só quem administra este servidor pode usar.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    g, feitos, falhas = i.guild, [], []
    for nome in CARGOS_TESTE:
        if achar_cargo(g, nome) is None:
            try:
                await g.create_role(name=nome, reason="Servidor de teste do PMH Bot")
                feitos.append(f"cargo {nome}")
            except discord.Forbidden:
                falhas.append(f"cargo {nome}")
    for nome in CANAIS_TESTE:
        if canal(nome, g) is None:
            try:
                await g.create_text_channel(nome, reason="Servidor de teste do PMH Bot")
                feitos.append(f"#{nome}")
            except discord.Forbidden:
                falhas.append(f"#{nome}")
    try:
        meus = [achar_cargo(g, n) for n in ("Alto Comando", config.POLICIA_ROLE_NAME)]
        await i.user.add_roles(*[r for r in meus if r], reason="Teste do PMH Bot")
    except discord.Forbidden:
        falhas.append("dar o cargo Alto Comando para você")
    reg = canal("registro", g)
    if reg is not None:
        try:
            await apagar_paineis_antigos(reg)
            await reg.send(embed=embed_painel(), view=RegistroView())
        except discord.Forbidden:
            falhas.append("postar o painel em #registro")
    sp = canal("solicitar-promocao", g)
    if sp is not None:
        try:
            await apagar_paineis_antigos(sp, TITULO_PAINEL_PROMOCAO)
            await sp.send(embed=embed_painel_promocao(), view=SolicitarPromocaoView())
        except discord.Forbidden:
            falhas.append("postar o painel em #solicitar-promocao")
    txt = "✅ Servidor de teste pronto." if not falhas else "⚠️ Servidor de teste parcialmente pronto."
    if feitos:
        txt += "\n**Criei:** " + ", ".join(feitos)
    if falhas:
        txt += ("\n**Não consegui (falta permissão de Gerenciar cargos/canais para o PMH Bot):** " +
                ", ".join(falhas))
    txt += ("\n\nTudo o que você fizer aqui grava na aba **Teste - Policia** da planilha. "
            "Use `/ajuda` para ver os comandos.")
    await i.followup.send(txt[:1900], ephemeral=True)


if __name__ == "__main__":
    if not config.TOKEN:
        raise SystemExit("Defina DISCORD_TOKEN.")
    bot.run(config.TOKEN)
