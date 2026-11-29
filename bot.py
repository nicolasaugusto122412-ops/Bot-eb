import json
import os
import random
import re
import string
import time
import unicodedata
from threading import Thread

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from flask import Flask

# ============================================================
# Pg Studios - Sistema de Verificação Roblox (Python)
# Grupo: Exército Brasileiro (ID 409206944)
# ============================================================

TOKEN = os.environ.get("DISCORD_TOKEN") or "COLE_O_TOKEN_AQUI"

ID_GRUPO_ROBLOX = 409206944
LINK_GRUPO = f"https://www.roblox.com/groups/{ID_GRUPO_ROBLOX}"
COR_MILITAR = 0x4B5320
CRIAR_CARGOS_AUSENTES = True
ALTERAR_APELIDO = True

NOME_CARGO_CIVIL = "(CV) Civil"
NOME_CARGO_MILITARES = "Militares"

ARQUIVO_VERIFICADOS = "database_verificados.json"
ARQUIVO_PENDENTES = "verificacao_pendentes.json"

CATEGORIAS = [
    ("Desenvolvimento", [("L-DEV", "Head Desenvolvedor"), ("DEV", "Desenvolvedor")]),
    ("Corregedoria", [("CRT-GRL", "Corretor Geral"), ("S-GRL", "Supervisor Geral"), ("FC", "Fiscalização")]),
    ("Governo", [("PRES", "Presidente"), ("V-PRES", "Vice-Presidente")]),
    ("Investidores", [("SC", "Sócios")]),
    ("Alto Escalão", [("CMDT", "Comandante"), ("SUB-CMT", "Subcomandante")]),
    ("Elites", [("ER", "Elite Real"), ("ES", "Elite Secreta"), ("EM", "Elite Militar")]),
    ("Oficiais Generais", [("GENE", "General de Exército"), ("GEND", "General de Divisão"),
                           ("GENB", "General de Brigada"), ("GENT", "General em Treinamento")]),
    ("Oficiais Superiores", [("COL", "Coronel"), ("TN-COL", "Tenente-Coronel"), ("MAJ", "Major")]),
    ("Oficiais Intermediários", [("CAP", "Capitão")]),
    ("Oficiais Subalternos", [("P-TN", "Primeiro-Tenente"), ("S-TN", "Segundo-Tenente"),
                              ("AAO", "Aspirante a Oficial")]),
    ("Praças Especiais", [("CDT", "Cadete")]),
    ("Militares Graduados", [("ST", "Subtenente"), ("P-SGT", "Primeiro-Sargento"),
                             ("S-SGT", "Segundo-Sargento"), ("T-SGT", "Terceiro-Sargento")]),
    ("Praças", [("CB", "Cabo"), ("SLD", "Soldado"), ("REC", "Recruta")]),
]

ENTRADAS = [(cat, sigla, nome) for cat, lista in CATEGORIAS for sigla, nome in lista]

# ============================================================
# KEEP ALIVE (FLASK)
# ============================================================

app = Flask(__name__)


@app.route("/")
def home():
    return "Pg Studios - Bot de verificação online!"


def run_flask():
    # A porta vem do ambiente (o Render define a variável PORT).
    porta = int(os.environ.get("PORT", 3000))
    app.run(host="0.0.0.0", port=porta)


def keep_alive():
    t = Thread(target=run_flask)
    t.daemon = True
    t.start()


# ============================================================
# PERSISTÊNCIA
# ============================================================

def carregar_json(caminho: str) -> dict:
    try:
        if os.path.isfile(caminho):
            with open(caminho, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"[JSON] Erro ao ler {caminho}: {e}")
    return {}


def salvar_json(caminho: str, dados: dict):
    try:
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(dados, f, indent=4, ensure_ascii=False)
    except Exception as e:
        print(f"[JSON] Erro ao salvar {caminho}: {e}")


database_v = carregar_json(ARQUIVO_VERIFICADOS)
pendentes_v = carregar_json(ARQUIVO_PENDENTES)

# ============================================================
# UTILITÁRIOS DE CARGOS E TEXTO
# ============================================================

REGEX_TAGS = r"\[[^\]]*\]|\([^\)]*\)|【[^】]*】|〖[^〗]*〗|⟦[^⟧]*⟧|《[^》]*》|„[^“]*“|『[^』]*』|❨[^❩]*❩|⦗[^⦘]*⦘"


def limpar(texto: str) -> str:
    t = unicodedata.normalize("NFD", str(texto))
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return "".join(c for c in t.lower() if c.isalnum())


def remover_tags(texto: str) -> str:
    return re.sub(REGEX_TAGS, "", str(texto))


def achar_entrada(nome_roblox: str):
    a = limpar(nome_roblox)
    b = limpar(remover_tags(nome_roblox))
    for cat, sigla, nome in ENTRADAS:
        candidatos = {limpar(nome), limpar(sigla) + limpar(nome)}
        if a in candidatos or b in candidatos:
            return cat, sigla, nome
    return None


def achar_cargo_patente(guild: discord.Guild, sigla: str, nome: str):
    candidatos = {limpar(nome), limpar(sigla) + limpar(nome)}
    for r in guild.roles:
        if r.is_default():
            continue
        if limpar(r.name) in candidatos or limpar(remover_tags(r.name)) in candidatos:
            return r
    return None


def achar_cargo_simples(guild: discord.Guild, nome: str):
    alvo = limpar(nome)
    alvo_sem_tag = limpar(remover_tags(nome))
    for r in guild.roles:
        if r.is_default():
            continue
        if limpar(r.name) == alvo or limpar(remover_tags(r.name)) in (alvo, alvo_sem_tag):
            return r
    return None


def cargos_do_bot(guild: discord.Guild) -> dict:
    achados = {}
    for _cat, sigla, nome in ENTRADAS:
        r = achar_cargo_patente(guild, sigla, nome)
        if r:
            achados[r.id] = r
    for cat, _ in CATEGORIAS:
        r = achar_cargo_simples(guild, cat)
        if r:
            achados[r.id] = r
    for nome in (NOME_CARGO_CIVIL, NOME_CARGO_MILITARES):
        r = achar_cargo_simples(guild, nome)
        if r:
            achados[r.id] = r
    return achados


def cargo_gerenciavel(cargo: discord.Role, guild: discord.Guild) -> bool:
    return (
        not cargo.managed
        and not cargo.is_default()
        and cargo < guild.me.top_role
        and not cargo.permissions.administrator
    )


async def garantir_cargo(guild: discord.Guild, nome: str):
    existente = achar_cargo_simples(guild, nome)
    if existente:
        return existente
    if CRIAR_CARGOS_AUSENTES:
        try:
            return await guild.create_role(name=nome, reason="Criado pelo sistema de verificação")
        except discord.HTTPException as e:
            print(f"[CARGO] Erro ao criar {nome}: {e}")
    return None


async def garantir_cargo_patente(guild: discord.Guild, sigla: str, nome_patente: str):
    cargo = achar_cargo_patente(guild, sigla, nome_patente)
    if cargo:
        return cargo
    nome_completo = f"[{sigla}] {nome_patente}"
    if CRIAR_CARGOS_AUSENTES:
        try:
            return await guild.create_role(name=nome_completo, reason="Criado automaticamente pelo sistema de verificação")
        except discord.HTTPException as e:
            print(f"[CARGO] Erro ao criar patente {nome_completo}: {e}")
    return None


# ============================================================
# CONSULTA PÚBLICA ROBLOX
# ============================================================

async def buscar_usuario_roblox(sessao: aiohttp.ClientSession, username: str):
    url = "https://users.roblox.com/v1/usernames/users"
    corpo = {"usernames": [username], "excludeBannedUsers": True}
    async with sessao.post(url, json=corpo) as r:
        if r.status == 429:
            raise RuntimeError("LIMITE")
        if r.status != 200:
            raise RuntimeError(f"HTTP_{r.status}")
        dados = await r.json()
    if not dados.get("data"):
        return None
    return {"id": dados["data"][0]["id"], "name": dados["data"][0]["name"]}


async def buscar_detalhes_usuario(sessao: aiohttp.ClientSession, user_id: int):
    url = f"https://users.roblox.com/v1/users/{user_id}"
    async with sessao.get(url) as r:
        if r.status != 200:
            return None
        return await r.json()


async def buscar_patente_usuario(sessao: aiohttp.ClientSession, user_id: int):
    url = f"https://groups.roblox.com/v2/users/{user_id}/groups/roles"
    async with sessao.get(url) as r:
        if r.status == 429:
            raise RuntimeError("LIMITE")
        if r.status != 200:
            raise RuntimeError(f"HTTP_{r.status}")
        dados = await r.json()
    for item in dados.get("data", []):
        if item.get("group", {}).get("id") == ID_GRUPO_ROBLOX:
            return {"name": item["role"]["name"], "rank": item["role"]["rank"]}
    return None


# ============================================================
# LÓGICA DE VERIFICAÇÃO E UI
# ============================================================

async def concluir_verificacao(interaction: discord.Interaction, roblox_id: int, roblox_name: str, codigo: str):
    await interaction.response.defer(ephemeral=True, thinking=True)
    guild = interaction.guild

    try:
        tempo = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=tempo) as sessao:
            detalhes = await buscar_detalhes_usuario(sessao, roblox_id)
            patente = await buscar_patente_usuario(sessao, roblox_id)
    except Exception:
        await interaction.followup.send("Erro ao consultar a API do Roblox. Tente novamente mais tarde.", ephemeral=True)
        return

    if not detalhes or "description" not in detalhes:
        await interaction.followup.send("Não foi possível ler os detalhes da sua conta do Roblox.", ephemeral=True)
        return

    descricao_perfil = detalhes.get("description", "")

    if codigo not in descricao_perfil:
        await interaction.followup.send(
            f"❌ O código **{codigo}** não foi encontrado na descrição da sua conta do Roblox (**{roblox_name}**).\n\n"
            f"Certifique-se de que colocou exatamente esse código na bio do seu perfil e tente novamente. "
            f"O seu código continua salvo: depois de colocar, é só clicar em **Já coloquei o código** de novo.",
            ephemeral=True,
        )
        return

    membro = guild.get_member(interaction.user.id) or await guild.fetch_member(interaction.user.id)
    no_grupo = patente is not None and patente["rank"] > 0
    desejados = []
    entrada = None

    if not no_grupo:
        cargo_civil = await garantir_cargo(guild, NOME_CARGO_CIVIL)
        if cargo_civil:
            desejados.append(cargo_civil)
    else:
        cargo_militares = await garantir_cargo(guild, NOME_CARGO_MILITARES)
        if cargo_militares:
            desejados.append(cargo_militares)

        entrada = achar_entrada(patente["name"])
        if entrada:
            cat, sigla, nome = entrada
            cargo_patente = await garantir_cargo_patente(guild, sigla, nome)
            if cargo_patente:
                desejados.append(cargo_patente)
            cargo_categoria = await garantir_cargo(guild, cat)
            if cargo_categoria:
                desejados.append(cargo_categoria)

    gerenciados = cargos_do_bot(guild)
    alvo_ids = {r.id for r in desejados}
    remover = [r for r in gerenciados.values() if r.id not in alvo_ids and r in membro.roles and cargo_gerenciavel(r, guild)]
    adicionar = [r for r in desejados if r not in membro.roles and cargo_gerenciavel(r, guild)]

    try:
        if remover:
            await membro.remove_roles(*remover, reason="Verificação Roblox")
        if adicionar:
            await membro.add_roles(*adicionar, reason="Verificação Roblox")
    except Exception as e:
        print(f"[VERIFICACAO] Erro ao ajustar cargos: {e}")

    if ALTERAR_APELIDO and guild.owner_id != membro.id:
        apelido = f"[{entrada[1]}] {roblox_name}" if (no_grupo and entrada) else roblox_name
        try:
            await membro.edit(nick=apelido[:32], reason="Verificação Roblox")
        except Exception:
            pass

    database_v[str(interaction.user.id)] = {
        "roblox_id": roblox_id,
        "roblox_name": roblox_name,
    }
    salvar_json(ARQUIVO_VERIFICADOS, database_v)

    pendentes_v.pop(str(interaction.user.id), None)
    salvar_json(ARQUIVO_PENDENTES, pendentes_v)

    if not no_grupo:
        embed = discord.Embed(
            title="CONTA VINCULADA, MAS FALTA ENTRAR NO GRUPO",
            description=(
                f"Sua conta do Roblox **{roblox_name}** foi salva e vinculada com sucesso!\n"
                f"No entanto, você ainda não está no grupo oficial.\n\n"
                f"Entre no grupo abaixo e clique em verificar novamente:\n{LINK_GRUPO}"
            ),
            color=0xB22222,
        )
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Entrar no grupo", style=discord.ButtonStyle.link, url=LINK_GRUPO))
        await interaction.followup.send(embed=embed, view=view, ephemeral=True)
    else:
        embed = discord.Embed(title="VERIFICAÇÃO CONCLUÍDA COM SUCESSO!", color=COR_MILITAR)
        embed.add_field(name="Usuário Roblox", value=roblox_name, inline=True)
        embed.add_field(name="Patente", value=patente["name"], inline=True)
        embed.set_footer(text="Sua conta foi salva! Você já pode remover o código da descrição do seu perfil.")
        await interaction.followup.send(embed=embed, ephemeral=True)


async def confirmar_codigo_salvo(interaction: discord.Interaction):
    pendente = pendentes_v.get(str(interaction.user.id))
    if not pendente:
        await interaction.response.send_message(
            "Você não tem nenhum código salvo. Clique em **Verificar minha conta** para gerar um novo.",
            ephemeral=True,
        )
        return
    await concluir_verificacao(interaction, pendente["roblox_id"], pendente["roblox_name"], pendente["codigo"])


class ViewConfirmarVerificacao(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Já coloquei o código", style=discord.ButtonStyle.success, custom_id="btn_ja_coloquei_codigo")
    async def ja_coloquei(self, interaction: discord.Interaction, button: discord.ui.Button):
        await confirmar_codigo_salvo(interaction)


class ModalVerificacao(discord.ui.Modal, title="Verificação de Conta Roblox"):
    username = discord.ui.TextInput(
        label="Nome de usuário do Roblox",
        placeholder="Digite ex.: SeuNickNoRoblox",
        min_length=3,
        max_length=20,
        required=True,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        nome_digitado = str(self.username.value).strip()

        if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", nome_digitado):
            await interaction.followup.send("Nome de usuário inválido.", ephemeral=True)
            return

        try:
            tempo = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=tempo) as sessao:
                usuario = await buscar_usuario_roblox(sessao, nome_digitado)
                if not usuario:
                    await interaction.followup.send(f"Conta **{nome_digitado}** não encontrada no Roblox.", ephemeral=True)
                    return
        except Exception:
            await interaction.followup.send("Erro ao consultar o Roblox.", ephemeral=True)
            return

        letras_numeros = "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
        codigo = f"PG[{letras_numeros}]"

        pendentes_v[str(interaction.user.id)] = {
            "roblox_id": usuario["id"],
            "roblox_name": usuario["name"],
            "codigo": codigo,
            "criado_em": int(time.time()),
        }
        salvar_json(ARQUIVO_PENDENTES, pendentes_v)

        embed = discord.Embed(
            title="PASSO FINAL: CONFIRMAÇÃO POR DESCRIÇÃO",
            description=(
                f"Conta encontrada: **{usuario['name']}**\n\n"
                f"Para confirmar que a conta é sua, copie e cole o código abaixo na **descrição (bio)** do seu perfil no Roblox:\n\n"
                f"### `{codigo}`\n\n"
                f"Depois de atualizar sua bio no site ou app do Roblox, clique no botão verde abaixo **'Já coloquei o código'**.\n\n"
                f"Seu código fica salvo: se precisar, você pode voltar depois e clicar em **'Já coloquei o código'** no painel de verificação."
            ),
            color=COR_MILITAR,
        )
        embed.set_footer(text="Pg Studios | Sistema de Verificação Segura")

        await interaction.followup.send(embed=embed, view=ViewConfirmarVerificacao(), ephemeral=True)


class PainelVerificacao(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label="Entrar no grupo", style=discord.ButtonStyle.link, url=LINK_GRUPO))

    @discord.ui.button(label="Verificar minha conta", style=discord.ButtonStyle.success, custom_id="verificar_minha_conta")
    async def verificar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModalVerificacao())

    @discord.ui.button(label="Já coloquei o código", style=discord.ButtonStyle.primary, custom_id="confirmar_codigo_salvo")
    async def confirmar_salvo(self, interaction: discord.Interaction, button: discord.ui.Button):
        await confirmar_codigo_salvo(interaction)


# ============================================================
# BOT DISCORD
# ============================================================

intents = discord.Intents.default()
intents.members = True


class BotVerificacao(commands.Bot):
    async def setup_hook(self):
        self.add_view(PainelVerificacao())
        self.add_view(ViewConfirmarVerificacao())
        await self.tree.sync()


bot = BotVerificacao(command_prefix="!", intents=intents)


@bot.event
async def on_ready():
    print(f"Conectado como {bot.user}")


@bot.tree.command(name="iniciar-verificacao", description="Envia o painel de verificação")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def iniciar_verificacao(interaction: discord.Interaction):
    embed = discord.Embed(
        title="EXÉRCITO BRASILEIRO - CENTRAL DE VERIFICAÇÃO",
        description="Clique no botão abaixo para iniciar a verificação da sua conta do Roblox.",
        color=COR_MILITAR,
    )
    embed.set_footer(text="Pg Studios | Sistema de Verificação")
    await interaction.channel.send(embed=embed, view=PainelVerificacao())
    await interaction.response.send_message("Painel enviado.", ephemeral=True)


if __name__ == "__main__":
    if not TOKEN or "COLE_O_TOKEN" in TOKEN:
        print("ERRO: defina a variável de ambiente DISCORD_TOKEN com o token do bot.")
    else:
        keep_alive()
        bot.run(TOKEN)
