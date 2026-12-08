"""Dublês de `discord` e `gspread` para testar a lógica sem rede nem pacotes instalados.
Se os pacotes reais estiverem instalados, os dublês NÃO são usados nos testes de planilha/regras,
mas os testes de fluxo do Discord sempre usam este dublê (não falam com o Discord de verdade)."""
import asyncio
import re
import sys
import types
from types import SimpleNamespace


# ------------------------------------------------------------------ discord
def instalar_discord():
    d = types.ModuleType("discord")

    class _Obj:
        def __init__(self, *a, **k):
            self.__dict__.update(k)

    class Forbidden(Exception): pass
    class NotFound(Exception): pass
    class Object:
        def __init__(self, id): self.id = id
    class Member: pass
    class Guild: pass
    class Role: pass
    class Interaction: pass
    class Attachment: pass
    class SelectOption:
        def __init__(self, label, description=None, value=None, default=False):
            self.label, self.description, self.default = label, description, default
            self.value = label if value is None else value
    class File:
        def __init__(self, fp, filename=None): self.fp, self.filename = fp, filename
    class PermissionOverwrite:
        def __init__(self, **k): self.k = k
    class ChannelType:
        private_thread = 12
    class ButtonStyle:
        primary = success = danger = secondary = 1
    class Color:
        @staticmethod
        def blurple(): return "blurple"
        @staticmethod
        def green(): return "green"
        @staticmethod
        def red(): return "red"
        @staticmethod
        def orange(): return "orange"
        @staticmethod
        def dark_red(): return "dark_red"
        @staticmethod
        def light_grey(): return "light_grey"
    class AllowedMentions:
        @staticmethod
        def none(): return "none"
    class Intents:
        members = False
        @staticmethod
        def default(): return Intents()
    class TextStyle:
        short = 1
        paragraph = 2
    class Embed:
        def __init__(self, title=None, color=None, timestamp=None, description=None):
            self.title, self.color, self.timestamp, self.description = title, color, timestamp, description
            self.fields, self.footer = [], SimpleNamespace(text=None)
        def add_field(self, name, value, inline=True):
            self.fields.append(SimpleNamespace(name=name, value=value, inline=inline))
        def set_footer(self, text): self.footer = SimpleNamespace(text=text)
        def set_image(self, url): self.image = url
    class Client:
        def __init__(self, intents=None):
            self.canais, self.guilds = {}, {}
            self.user = "bot"
        def get_channel(self, id): return self.canais.get(id)
        async def wait_until_ready(self): pass
        def get_guild(self, id): return self.guilds.get(id)
        def run(self, token): raise AssertionError("bot.run nao deve ser chamado nos testes")

    class View:
        def __init__(self, timeout=None):
            self.itens, self._ev = [], asyncio.Event()
        def add_item(self, i): self.itens.append(i)
        def stop(self): self._ev.set()
        async def wait(self): await self._ev.wait()

    class Modal:
        def __init_subclass__(cls, title=None, **k): pass
    class TextInput:
        def __init__(self, **k): self.value = ""
    class Select:
        def __init__(self, placeholder=None, options=None, **k): self.options, self.callback = options, None

    class UserSelect:
        def __init__(self, **k): self.values, self.callback = [], None
    class FileUpload:
        def __init__(self, **k): self.values = []
    class Label:
        def __init__(self, text=None, description=None, component=None, **k): self.component = component

    def button(**k):
        return lambda f: f

    ui = types.SimpleNamespace(View=View, Modal=Modal, TextInput=TextInput, Select=Select, button=button,
                               UserSelect=UserSelect, FileUpload=FileUpload, Label=Label)

    class Choice:
        def __init__(self, name, value): self.name, self.value = name, value
        def __class_getitem__(cls, item): return cls

    class CommandTree:
        def __init__(self, client): self.cmds = {}
        def command(self, name=None, description=None):
            def deco(f):
                self.cmds[name] = f
                return f
            return deco
        def copy_global_to(self, guild): pass
        async def sync(self, guild=None): pass

    app_commands = types.SimpleNamespace(
        CommandTree=CommandTree, Choice=Choice,
        describe=lambda **k: (lambda f: f), choices=lambda **k: (lambda f: f))

    class Loop:
        def __init__(self, coro): self.coro = coro
        def start(self): pass
    tasks = types.SimpleNamespace(loop=lambda **k: (lambda f: Loop(f)))

    for k, v in dict(Forbidden=Forbidden, NotFound=NotFound, Object=Object, Member=Member, Guild=Guild,
                     Role=Role, ChannelType=ChannelType, PermissionOverwrite=PermissionOverwrite, File=File, Interaction=Interaction, Attachment=Attachment, SelectOption=SelectOption, ButtonStyle=ButtonStyle,
                     Color=Color, TextStyle=TextStyle, AllowedMentions=AllowedMentions, Intents=Intents, Embed=Embed,
                     Client=Client, ui=ui, app_commands=app_commands).items():
        setattr(d, k, v)
    ext = types.ModuleType("discord.ext")
    ext.tasks = tasks
    d.ext = ext
    ac = types.ModuleType("discord.app_commands")
    for k, v in vars(app_commands).items():
        setattr(ac, k, v)
    sys.modules.update({"discord": d, "discord.ext": ext, "discord.ext.tasks": tasks, "discord.app_commands": ac})
    return d


# ------------------------------------------------------------------ gspread
def _col(letras):
    n = 0
    for c in letras:
        n = n * 26 + ord(c) - 64
    return n


def rowcol_to_a1(row, col):
    s = ""
    while col:
        col, r = divmod(col - 1, 26)
        s = chr(65 + r) + s
    return f"{s}{row}"


class FakeWS:
    def __init__(self, nome, sid=1):
        self.title, self.id, self.g = nome, sid, {}
        self.chamadas = []

    def set(self, linha, col, v): self.g[(linha, col)] = v

    def _max(self): return max([k[0] for k in self.g] + [0])

    def get(self, rng, **k):
        m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", rng)
        c1, r1, c2, r2 = _col(m[1]), int(m[2]), _col(m[3]), int(m[4])
        fim = min(r2, self._max())
        out = []
        for r in range(r1, fim + 1):
            linha = [self.g.get((r, c), "") for c in range(c1, c2 + 1)]
            while linha and linha[-1] == "":
                linha.pop()
            out.append(linha)
        while out and not out[-1]:
            out.pop()
        return out

    def get_all_values(self):
        out = []
        for r in range(1, self._max() + 1):
            cols = [c for (rr, c) in self.g if rr == r]
            linha = [str(self.g.get((r, c), "")) for c in range(1, (max(cols) if cols else 0) + 1)]
            out.append(linha)
        return out

    def cell(self, r, c, value_render_option=None): return SimpleNamespace(value=self.g.get((r, c)))
    def update_cell(self, r, c, v): self.g[(r, c)] = v

    def update(self, rng=None, valores=None, value_input_option=None, range_name=None, values=None):
        rng, valores = range_name or rng, values if values is not None else valores
        m = re.fullmatch(r"([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?", rng)
        c1, r1 = _col(m[1]), int(m[2])
        for i, linha in enumerate(valores):
            for j, v in enumerate(linha):
                self.g[(r1 + i, c1 + j)] = v

    def batch_update(self, itens, value_input_option=None):
        for it in itens:
            m = re.fullmatch(r"([A-Z]+)(\d+)", it["range"])
            self.g[(int(m[2]), _col(m[1]))] = it["values"][0][0]
        self.chamadas.append(("batch_update", itens))

    def batch_clear(self, rngs):
        for rng in rngs:
            m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", rng)
            for r in range(int(m[2]), int(m[4]) + 1):
                for c in range(_col(m[1]), _col(m[3]) + 1):
                    self.g.pop((r, c), None)

    def append_row(self, valores, value_input_option=None):
        r = self._max() + 1
        for j, v in enumerate(valores, 1):
            self.g[(r, j)] = v

    def delete_rows(self, r):
        novo = {}
        for (rr, c), v in self.g.items():
            if rr < r: novo[(rr, c)] = v
            elif rr > r: novo[(rr - 1, c)] = v
        self.g = novo

    def inserir_linha(self, r):
        self.g = {((rr + 1 if rr >= r else rr), c): v for (rr, c), v in self.g.items()}


class FakeSH:
    def __init__(self, ws):
        self.abas = {ws.title: ws}
        self.pedidos = []
        self.opcoes_patente = []

    def worksheet(self, nome):
        if nome not in self.abas:
            raise sys.modules["gspread"].WorksheetNotFound(nome)
        return self.abas[nome]

    def add_worksheet(self, nome, rows=0, cols=0):
        self.abas[nome] = FakeWS(nome, sid=len(self.abas) + 1)
        return self.abas[nome]

    def batch_update(self, body):
        self.pedidos.append(body)
        for rq in body["requests"]:
            if "addProtectedRange" in rq:
                sid = rq["addProtectedRange"]["protectedRange"]["range"]["sheetId"]
                for w in self.abas.values():
                    if w.id == sid:
                        w.protegida = [rq["addProtectedRange"]["protectedRange"]]
            if "sortRange" in rq:
                ws = self.abas["Policia"]
                g = rq["sortRange"]["range"]
                r0, r1, c0, c1 = g["startRowIndex"] + 1, g["endRowIndex"], g["startColumnIndex"] + 1, g["endColumnIndex"]
                kcol = rq["sortRange"]["sortSpecs"][0]["dimensionIndex"] + 1
                linhas = [{c: ws.g.get((r, c), "") for c in range(c0, c1 + 1)} for r in range(r0, r1 + 1)]
                linhas.sort(key=lambda d: d[kcol])
                for k, d in enumerate(linhas):
                    for c, v in d.items():
                        ws.g[(r0 + k, c)] = v
            if "insertDimension" in rq:
                ws = self.abas["Policia"]
                ws.inserir_linha(rq["insertDimension"]["range"]["startIndex"] + 1)

    def fetch_sheet_metadata(self, params):
        if "ranges" not in params:
            return {"sheets": [{"properties": {"sheetId": w.id}, "protectedRanges": getattr(w, "protegida", [])}
                               for w in self.abas.values()]}
        col = re.match(r".*!([A-Z]+)\d+$", params["ranges"][0])[1]
        tipo, ops = getattr(self, "validacoes", {}).get(col, (None, self.opcoes_patente))
        cond = {"values": [{"userEnteredValue": o} for o in ops]}
        if tipo:
            cond["type"] = tipo
        return {"sheets": [{"data": [{"rowData": [{"values": [{"dataValidation": {"condition": cond}}]}]}]}]}


def instalar_gspread():
    if getattr(sys.modules.get("gspread"), "_fake", False):
        return sys.modules["gspread"]
    g = types.ModuleType("gspread")
    g._fake = True
    class WorksheetNotFound(Exception): pass
    g.WorksheetNotFound = WorksheetNotFound
    g.utils = types.SimpleNamespace(rowcol_to_a1=rowcol_to_a1)
    g.authorize = lambda c: None
    sys.modules["gspread"] = g
    for nome in ("google", "google.oauth2", "google.oauth2.service_account"):
        sys.modules.setdefault(nome, types.ModuleType(nome))
    sys.modules["google.oauth2.service_account"].Credentials = SimpleNamespace(
        from_service_account_info=lambda info, scopes=None: None)
    return g
