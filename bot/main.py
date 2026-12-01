"""Bot da Policia Militar Hype - fase 1: registro (com aprovacao) e /exoneracao."""
import asyncio
import logging
import re
import time
from datetime import datetime, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import tasks

from . import config, regras
from .planilha import Planilha

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("hype")

intents = discord.Intents.default()
intents.members = True


class HypeBot(discord.Client):
    def __init__(self):
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.planilha: Optional[Planilha] = None
        self._em_andamento = set()
        self._cache_aprov = (0.0, {})

    async def setup_hook(self):
        self.planilha = await asyncio.to_thread(Planilha, config.SHEET_ID, config.credenciais_google())
        self.add_view(RegistroView())
        self.add_view(AprovacaoView())
        self.add_view(ExoneracaoP3View())
        guild = discord.Object(id=config.GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        desbanir_vencidos.start()
        encerrar_ausencias.start()
        conferencia_diaria.start()

    async def on_ready(self):
        log.info("Conectado como %s", self.user)

    # ----- permissoes -----
    async def aprovadores_extra(self):
        t, dados = self._cache_aprov
        if time.time() - t > 60:
            dados = await asyncio.to_thread(self.planilha.aprovadores_extra)
            self._cache_aprov = (time.time(), dados)
        return dados

    async def pode_aprovar(self, membro: discord.Member, funcao: str) -> bool:
        for r in membro.roles:
            limpo = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", r.name.lower())).strip()
            if any(limpo == n or limpo.endswith(" " + n) for n in config.APPROVER_ROLE_NAMES):
                return True
        extra = await self.aprovadores_extra()
        return membro.id in extra.get(funcao, set()) | extra.get("todas", set())


bot = HypeBot()


def achar_cargo(guild: discord.Guild, nome: str) -> Optional[discord.Role]:
    """Cargo cujo nome (sem emojis/simbolos) termina com `nome`."""
    alvo = re.sub(r"[^\w\sº.]", "", nome.lower()).replace("º ", "º").strip()
    melhor = None
    for r in guild.roles:
        n = re.sub(r"[^\w\sº.]", "", r.name.lower()).replace("º ", "º").strip()
        n = re.sub(r"\s+", " ", n)
        if n == alvo or n.endswith(" " + alvo):
            if melhor is None or len(r.name) < len(melhor.name):
                melhor = r
    return melhor


# =====================================================================
# REGISTRO
# =====================================================================
class RegistroView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Registrar-se", style=discord.ButtonStyle.primary, custom_id="reg:abrir")
    async def abrir(self, interaction: discord.Interaction, _):
        await interaction.response.send_modal(RegistroModal())


class RegistroModal(discord.ui.Modal, title="Registro - Polícia Militar Hype"):
    nome = discord.ui.TextInput(label="Nome e sobrenome", placeholder="Lucas Alves", max_length=40)
    id_ = discord.ui.TextInput(label="ID", placeholder="4065", max_length=7)

    async def on_submit(self, interaction: discord.Interaction):
        nome, erro = regras.validar_nome(self.nome.value)
        if erro:
            return await interaction.response.send_message(f"❌ {erro}", ephemeral=True)
        id_, erro = regras.validar_id(self.id_.value)
        if erro:
            return await interaction.response.send_message(f"❌ {erro}", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        existe = await asyncio.to_thread(bot.planilha.buscar_por_id, id_)
        if existe:
            return await interaction.followup.send(
                f"❌ O ID **{id_}** já está registrado na planilha. Se for o seu, fale com o RH.", ephemeral=True)
        view = EscolhaView(interaction.user.id, nome, id_)
        await interaction.followup.send(
            f"**{nome}** (ID {id_})\nEscolha a patente e a unidade e clique em **Enviar pedido**.",
            view=view, ephemeral=True)


class EscolhaView(discord.ui.View):
    def __init__(self, user_id, nome, id_):
        super().__init__(timeout=600)
        self.user_id, self.nome, self.id_ = user_id, nome, id_
        self.patente = self.unidade = None
        sp = discord.ui.Select(placeholder="Patente", options=[
            discord.SelectOption(label=p) for p in ("Aluno", "Soldado", "Cabo")])
        su = discord.ui.Select(placeholder="Unidade", options=[
            discord.SelectOption(label=u, description=(f"Subdivisão de {regras.SUBDIVISAO_DE[u]}"
                                                       if u in regras.SUBDIVISAO_DE else None))
            for u in regras.UNIDADES_REGISTRO])
        sp.callback = self._p
        su.callback = self._u
        self.add_item(sp)
        self.add_item(su)

    async def _p(self, i: discord.Interaction):
        self.patente = i.data["values"][0]
        await i.response.defer()

    async def _u(self, i: discord.Interaction):
        self.unidade = i.data["values"][0]
        await i.response.defer()

    @discord.ui.button(label="Enviar pedido", style=discord.ButtonStyle.success, row=2)
    async def enviar(self, i: discord.Interaction, _):
        if not self.patente or not self.unidade:
            return await i.response.send_message("Escolha a patente e a unidade primeiro.", ephemeral=True)
        canal = bot.get_channel(config.CH_APROVACAO)
        if canal is None:
            return await i.response.send_message("❌ Canal de aprovação não configurado.", ephemeral=True)
        emb = discord.Embed(title="Pedido de registro", color=discord.Color.blurple(),
                            timestamp=datetime.now(timezone.utc))
        emb.add_field(name="Nome", value=self.nome)
        emb.add_field(name="ID", value=self.id_)
        emb.add_field(name="Patente", value=self.patente)
        emb.add_field(name="Unidade", value=self.unidade)
        emb.add_field(name="Usuário", value=f"<@{self.user_id}>")
        emb.set_footer(text=f"uid:{self.user_id}")
        await canal.send(embed=emb, view=AprovacaoView(),
                         allowed_mentions=discord.AllowedMentions.none())
        await i.response.edit_message(content="✅ Pedido enviado! Aguarde a aprovação do RH / Alto Comando.",
                                      view=None)


def _campos(emb: discord.Embed):
    return {f.name: f.value for f in emb.fields}


class AprovacaoView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _checar(self, i: discord.Interaction):
        if not await bot.pode_aprovar(i.user, "registro"):
            await i.response.send_message("Você não pode aprovar registros.", ephemeral=True)
            return False
        if i.message.id in bot._em_andamento:
            await i.response.send_message("Esse pedido já está sendo processado.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Aprovar", style=discord.ButtonStyle.success, custom_id="reg:aprovar")
    async def aprovar(self, i: discord.Interaction, _):
        if not await self._checar(i):
            return
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer()
            c = _campos(i.message.embeds[0])
            uid = int(i.message.embeds[0].footer.text.split(":")[1])
            nome, id_, patente, unidade = c["Nome"], c["ID"], c["Patente"], c["Unidade"]
            if await asyncio.to_thread(bot.planilha.buscar_por_id, id_):
                return await i.followup.send(f"❌ ID {id_} já existe na planilha. Recuse o pedido.", ephemeral=True)
            linha = await asyncio.to_thread(bot.planilha.inserir, id_, nome, patente, unidade)
            avisos = await _aplicar_cargos(i.guild, uid, id_, nome, patente, unidade)
            emb = i.message.embeds[0]
            emb.color = discord.Color.green()
            emb.add_field(name="Resultado", value=f"✅ Aprovado por {i.user.mention} (linha {linha})", inline=False)
            if avisos:
                emb.add_field(name="Atenção", value="\n".join(avisos), inline=False)
            await i.message.edit(embed=emb, view=None)
        except Exception as e:  # noqa
            log.exception("erro ao aprovar")
            await i.followup.send(f"❌ Erro ao aprovar: `{e}`", ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Recusar", style=discord.ButtonStyle.danger, custom_id="reg:recusar")
    async def recusar(self, i: discord.Interaction, _):
        if not await self._checar(i):
            return
        emb = i.message.embeds[0]
        emb.color = discord.Color.red()
        emb.add_field(name="Resultado", value=f"❌ Recusado por {i.user.mention}", inline=False)
        await i.response.edit_message(embed=emb, view=None)


async def _aplicar_cargos(guild: discord.Guild, uid: int, id_, nome, patente, unidade):
    avisos = []
    membro = guild.get_member(uid) or await guild.fetch_member(uid)
    alvos = [config.POLICIA_ROLE_NAME, patente, regras.SUBDIVISAO_DE.get(unidade, unidade)]
    cargos = []
    for n in alvos:
        r = achar_cargo(guild, n)
        (cargos.append(r) if r else avisos.append(f"Cargo '{n}' não encontrado."))
    try:
        if cargos:
            await membro.add_roles(*cargos, reason="Registro aprovado")
        await membro.edit(nick=regras.apelido(id_, nome), reason="Registro aprovado")
    except discord.Forbidden:
        avisos.append("Sem permissão para dar cargos/apelido (o cargo do bot precisa ficar acima dos outros).")
    return avisos


# =====================================================================
# /exoneracao
# =====================================================================
class ConfirmaView(discord.ui.View):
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



async def executar_exoneracao(guild, pessoa, nome, id_, linha, motivo, quem, tem_bl, td, rot):
    """Planilha primeiro (se falhar, levanta e nada acontece no Discord). Devolve lista de avisos."""
    problemas = []
    await asyncio.to_thread(bot.planilha.registrar_exoneracao, nome, id_ or "", motivo, quem,
                            f"BL {rot}" if tem_bl else "")
    if linha:
        await asyncio.to_thread(bot.planilha.remover, linha)
    canal = bot.get_channel(config.CH_EXONERACOES)
    if canal:
        await canal.send(f"- Nome: {nome}\n- ID: {id_ or '?'}\n- Motivo: {motivo}",
                         allowed_mentions=discord.AllowedMentions.none())
    try:
        if tem_bl:
            ate = datetime.now(timezone.utc) + td
            await guild.ban(pessoa, reason=f"Exoneração com BL ({rot}): {motivo}", delete_message_seconds=0)
            await asyncio.to_thread(bot.planilha.salvar_ban, pessoa.id, ate.isoformat(), nome)
        else:
            await guild.kick(pessoa, reason=f"Exoneração: {motivo}")
    except discord.Forbidden:
        problemas.append("Sem permissão para expulsar/banir (cargo do bot abaixo do alvo).")
    return problemas

@bot.tree.command(name="exoneracao", description="Exonera um policial (Alto Comando / RH)")
@app_commands.describe(pessoa="Quem será exonerado", motivo="Motivo da exoneração",
                       tem_bl="A pessoa tem BL da Polícia?",
                       duracao="Só se tiver BL: tempo do ban (ex.: 7 D ou 2 M)")
async def exoneracao(i: discord.Interaction, pessoa: discord.Member, motivo: str,
                     tem_bl: bool, duracao: Optional[str] = None):
    if not await bot.pode_aprovar(i.user, "exoneracao"):
        return await i.response.send_message("Você não pode usar este comando.", ephemeral=True)
    td = rot = None
    if tem_bl:
        if not duracao:
            return await i.response.send_message("Com BL, informe a **duração** (ex.: `7 D` ou `2 M`).", ephemeral=True)
        td, rot = regras.parse_duracao(duracao)
        if td is None:
            return await i.response.send_message(f"❌ {rot}", ephemeral=True)
    await i.response.defer(ephemeral=True)

    apelido = pessoa.nick or pessoa.display_name
    id_ = regras.id_do_apelido(apelido)
    linha = await asyncio.to_thread(bot.planilha.buscar_por_id, id_) if id_ else None
    nome = apelido.split("|", 1)[1].strip() if "|" in apelido else apelido
    resumo = (f"**Pessoa:** {pessoa.mention} ({apelido})\n**Motivo:** {motivo}\n"
              f"**Ação:** {'BAN por ' + rot if tem_bl else 'Expulsão'} + remoção da planilha\n"
              f"**Linha na planilha:** {linha if linha else '⚠️ não encontrada (ID não identificado)'}")
    view = ConfirmaView(i.user.id)
    await i.followup.send(resumo, view=view, ephemeral=True,
                          allowed_mentions=discord.AllowedMentions.none())
    await view.wait()
    if not view.ok:
        return await i.edit_original_response(content="Cancelado. Nada foi alterado.", view=None)

    try:
        problemas = await executar_exoneracao(i.guild, pessoa, nome, id_, linha, motivo, i.user.display_name,
                                              tem_bl, td, rot)
    except Exception as e:  # noqa
        log.exception("planilha")
        return await i.edit_original_response(
            content=f"❌ Falha na planilha, **nada foi feito no Discord**: `{e}`", view=None)
    await i.edit_original_response(
        content="✅ Exoneração concluída." + ("\n⚠️ " + "\n⚠️ ".join(problemas) if problemas else ""), view=None)


# =====================================================================
# desbanimento automatico
# =====================================================================
@tasks.loop(minutes=5)
async def desbanir_vencidos():
    try:
        vencidos = await asyncio.to_thread(bot.planilha.bans_vencidos)
        guild = bot.get_guild(config.GUILD_ID)
        for linha, uid in sorted(vencidos, reverse=True):
            try:
                await guild.unban(discord.Object(id=uid), reason="Fim do tempo da BL")
            except discord.NotFound:
                pass
            await asyncio.to_thread(bot.planilha.apagar_ban, linha)
    except Exception:  # noqa
        log.exception("erro no desbanimento automatico")



# =====================================================================
# /advertencia
# =====================================================================
@bot.tree.command(name="advertencia", description="Aplica uma advertência (Alto Comando / RH)")
@app_commands.describe(pessoa="Policial advertido", nivel="Verbal, P1, P2 ou P3 (P3 pede exoneração)",
                       motivo="Motivo", tem_bl="(P3) a pessoa tem BL da Polícia?",
                       duracao="(P3 com BL) tempo do ban, ex.: 7 D ou 2 M")
@app_commands.choices(nivel=[app_commands.Choice(name=n, value=n) for n in regras.NIVEIS_ADVERTENCIA])
async def advertencia(i: discord.Interaction, pessoa: discord.Member, nivel: app_commands.Choice[str],
                      motivo: str, tem_bl: bool = False, duracao: Optional[str] = None):
    if not await bot.pode_aprovar(i.user, "advertencia"):
        return await i.response.send_message("Você não pode usar este comando.", ephemeral=True)
    td = rot = None
    if nivel.value == "P3" and tem_bl:
        td, rot = regras.parse_duracao(duracao or "")
        if td is None:
            return await i.response.send_message(f"❌ {rot}", ephemeral=True)
    await i.response.defer(ephemeral=True)
    apelido = pessoa.nick or pessoa.display_name
    id_ = regras.id_do_apelido(apelido)
    nome = apelido.split("|", 1)[1].strip() if "|" in apelido else apelido
    linha = await asyncio.to_thread(bot.planilha.buscar_por_id, id_) if id_ else None
    if not linha:
        return await i.followup.send("❌ Não achei essa pessoa na planilha (apelido precisa ser `ID | Nome`).",
                                     ephemeral=True)
    await asyncio.to_thread(bot.planilha.log_advertencia, id_, nome, nivel.value, motivo, i.user.display_name)
    if nivel.value == "Verbal":
        return await i.followup.send(f"✅ Advertência verbal registrada para {nome}.", ephemeral=True)
    if nivel.value in ("P1", "P2"):
        n = int(nivel.value[1])
        if await asyncio.to_thread(bot.planilha.punicao_marcada, linha, n):
            return await i.followup.send(f"⚠️ {nome} já tem {nivel.value} marcada. Log registrado, planilha mantida.",
                                         ephemeral=True)
        await asyncio.to_thread(bot.planilha.marcar_punicao, linha, n)
        return await i.followup.send(f"✅ {nivel.value} marcada na planilha para {nome}.", ephemeral=True)
    # P3: so gera pedido, nunca exonera sozinho
    canal = bot.get_channel(config.CH_APROVACAO)
    if canal is None:
        return await i.followup.send("❌ Canal de aprovação não configurado.", ephemeral=True)
    emb = discord.Embed(title="Pedido de exoneração (P3)", color=discord.Color.orange())
    emb.add_field(name="Pessoa", value=f"<@{pessoa.id}>")
    emb.add_field(name="Nome", value=nome)
    emb.add_field(name="ID", value=id_)
    emb.add_field(name="Motivo", value=f"P3 - {motivo}", inline=False)
    emb.add_field(name="BL", value=f"Sim, {rot}" if tem_bl else "Não")
    emb.add_field(name="Duração", value=duracao.strip() if tem_bl else "-")
    emb.add_field(name="Solicitante", value=i.user.mention)
    emb.set_footer(text=f"uid:{pessoa.id}")
    await canal.send(embed=emb, view=ExoneracaoP3View(), allowed_mentions=discord.AllowedMentions.none())
    await i.followup.send("✅ P3 registrada. Pedido de exoneração enviado para aprovação humana.", ephemeral=True)


class ExoneracaoP3View(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Aprovar exoneração", style=discord.ButtonStyle.danger, custom_id="exo:aprovar")
    async def aprovar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "exoneracao"):
            return await i.response.send_message("Você não pode aprovar exonerações.", ephemeral=True)
        if i.message.id in bot._em_andamento:
            return await i.response.send_message("Já está sendo processado.", ephemeral=True)
        bot._em_andamento.add(i.message.id)
        try:
            await i.response.defer()
            emb = i.message.embeds[0]
            c = _campos(emb)
            uid = int(emb.footer.text.split(":")[1])
            pessoa = i.guild.get_member(uid)
            if pessoa is None:
                return await i.followup.send("A pessoa não está mais no servidor. Recuse e trate manualmente.",
                                             ephemeral=True)
            tem_bl = c["BL"].startswith("Sim")
            td, rot = regras.parse_duracao(c["Duração"]) if tem_bl else (None, None)
            linha = await asyncio.to_thread(bot.planilha.buscar_por_id, c["ID"])
            problemas = await executar_exoneracao(i.guild, pessoa, c["Nome"], c["ID"], linha, c["Motivo"],
                                                  i.user.display_name, tem_bl, td, rot)
            emb.color = discord.Color.dark_red()
            emb.add_field(name="Resultado", value=f"✅ Exonerado, aprovado por {i.user.mention}", inline=False)
            if problemas:
                emb.add_field(name="Atenção", value="\n".join(problemas), inline=False)
            await i.message.edit(embed=emb, view=None)
        except Exception as e:  # noqa
            log.exception("p3")
            await i.followup.send(f"❌ Erro: `{e}`", ephemeral=True)
        finally:
            bot._em_andamento.discard(i.message.id)

    @discord.ui.button(label="Recusar", style=discord.ButtonStyle.secondary, custom_id="exo:recusar")
    async def recusar(self, i: discord.Interaction, _):
        if not await bot.pode_aprovar(i.user, "exoneracao"):
            return await i.response.send_message("Você não pode recusar.", ephemeral=True)
        emb = i.message.embeds[0]
        emb.color = discord.Color.light_grey()
        emb.add_field(name="Resultado", value=f"❌ Recusado por {i.user.mention}", inline=False)
        await i.response.edit_message(embed=emb, view=None)


# =====================================================================
# /ausencia (substitui o Hype Police APP)
# =====================================================================
@bot.tree.command(name="ausencia", description="Registra sua ausência (você fica como AUSENTE na planilha)")
@app_commands.describe(tempo="Por quanto tempo (ex.: 7 D ou 1 M)", motivo="Motivo da ausência")
async def ausencia(i: discord.Interaction, tempo: str, motivo: str):
    td, rot = regras.parse_duracao(tempo)
    if td is None:
        return await i.response.send_message(f"❌ {rot}", ephemeral=True)
    apelido = i.user.nick or i.user.display_name
    id_ = regras.id_do_apelido(apelido)
    if not id_:
        return await i.response.send_message("Seu apelido precisa estar no padrão `ID | Nome`.", ephemeral=True)
    await i.response.defer(ephemeral=True)
    linha = await asyncio.to_thread(bot.planilha.buscar_por_id, id_)
    if not linha:
        return await i.followup.send("❌ Você não está na planilha. Fale com o RH.", ephemeral=True)
    if await asyncio.to_thread(bot.planilha.ausencia_ativa, id_):
        return await i.followup.send("Você já tem uma ausência ativa.", ephemeral=True)
    nome = apelido.split("|", 1)[1].strip()
    ate = datetime.now(timezone.utc) + td
    proto = await asyncio.to_thread(bot.planilha.nova_ausencia, id_, nome, ate.isoformat(), motivo)
    await asyncio.to_thread(bot.planilha.set_status, linha, "AUSENTE")
    canal = bot.get_channel(config.CH_AUSENCIAS)
    if canal:
        await canal.send(f"**Ausência #{proto}** - {i.user.mention}\nTempo: {rot} (até <t:{int(ate.timestamp())}:d>)\n"
                         f"Motivo: {motivo}", allowed_mentions=discord.AllowedMentions.none())
    await i.followup.send(f"✅ Ausência #{proto} registrada por {rot}. Você volta a ATIVO sozinho no fim do prazo.",
                          ephemeral=True)


@tasks.loop(minutes=15)
async def encerrar_ausencias():
    try:
        for linha_aba, proto, id_ in await asyncio.to_thread(bot.planilha.ausencias_vencidas):
            linha = await asyncio.to_thread(bot.planilha.buscar_por_id, id_)
            if linha:
                await asyncio.to_thread(bot.planilha.set_status, linha, "ATIVO")
            await asyncio.to_thread(bot.planilha.encerrar_ausencia, linha_aba)
            canal = bot.get_channel(config.CH_AUSENCIAS)
            if canal:
                await canal.send(f"Ausência #{proto} encerrada, ID {id_} voltou para ATIVO.")
    except Exception:  # noqa
        log.exception("erro ao encerrar ausencias")


# =====================================================================
# conferencia diaria (somente relatorio, nao altera nada)
# =====================================================================
@tasks.loop(hours=24)
async def conferencia_diaria():
    try:
        guild = bot.get_guild(config.GUILD_ID)
        cargo = achar_cargo(guild, config.POLICIA_ROLE_NAME)
        if cargo is None:
            return
        no_discord = {}
        for m in cargo.members:
            id_ = regras.id_do_apelido(m.nick or m.display_name)
            no_discord[id_ or f"sem-id:{m.id}"] = m
        so_d, so_p = regras.comparar_ids([k for k in no_discord if not k.startswith("sem-id")],
                                         await asyncio.to_thread(bot.planilha.ids_da_planilha))
        sem_id = [m.mention for k, m in no_discord.items() if k.startswith("sem-id")]
        if not (so_d or so_p or sem_id):
            return
        canal = bot.get_channel(config.CH_CONFERENCIA or config.CH_APROVACAO)
        if canal:
            txt = "**Conferência diária (cargo Polícia x planilha)**\n"
            if so_d: txt += "No Discord e fora da planilha: " + ", ".join(f"{no_discord[k].mention} ({k})" for k in so_d) + "\n"
            if so_p: txt += "Na planilha sem membro no Discord: " + ", ".join(so_p) + "\n"
            if sem_id: txt += "Apelido fora do padrão `ID | Nome`: " + ", ".join(sem_id)
            await canal.send(txt[:1900], allowed_mentions=discord.AllowedMentions.none())
    except Exception:  # noqa
        log.exception("erro na conferencia diaria")


# =====================================================================
# instalacao manual do painel de registro (so quando voce quiser)
# =====================================================================
@bot.tree.command(name="painel_registro", description="Posta o botão de registro neste canal (Alto Comando / RH)")
async def painel_registro(i: discord.Interaction):
    if not await bot.pode_aprovar(i.user, "todas"):
        return await i.response.send_message("Sem permissão.", ephemeral=True)
    await i.channel.send("**Registro de novos policiais**\nClique no botão e preencha seus dados.",
                         view=RegistroView())
    await i.response.send_message("Painel postado.", ephemeral=True)


if __name__ == "__main__":
    if not config.TOKEN:
        raise SystemExit("Defina DISCORD_TOKEN.")
    bot.run(config.TOKEN)
