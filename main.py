"""
main.py
Ponto de entrada do Queue Bot.
Inicializa o bot, carrega os Cogs e conecta ao Discord.
"""

import asyncio
import logging
import os
import sys
from datetime import datetime, timezone

import discord
from discord.ext import commands
from dotenv import load_dotenv

from utils.database import DatabaseManager

# ─── Carrega variáveis de ambiente ───────────────────────────────────────────
load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
MONGO_URI     = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "queue_bot")
PIX_KEY       = os.getenv("PIX_KEY", "sua@chave.pix")
GUILD_ID_STR  = os.getenv("GUILD_ID", "")   # Opcional: sync instantâneo em dev

# ─── Configuração de logging ─────────────────────────────────────────────────
LOG_FORMAT = "[%(asctime)s] [%(levelname)s] %(name)s — %(message)s"
logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("bot.log", encoding="utf-8"),
    ],
)
log = logging.getLogger("QueueBot")

# Silencia logs verbosos de bibliotecas externas
logging.getLogger("discord").setLevel(logging.WARNING)
logging.getLogger("pymongo").setLevel(logging.WARNING)


# ═════════════════════════════════════════════════════════════════════════════
# CLASSE DO BOT
# ═════════════════════════════════════════════════════════════════════════════

class QueueBot(commands.Bot):
    """
    Bot principal com suporte a:
    - Slash Commands (app_commands)
    - Components V2 (Buttons, Select Menus)
    - Cogs modulares
    - MongoDB via DatabaseManager
    """

    def __init__(self):
        intents = discord.Intents.all()

        super().__init__(
            command_prefix="!",           # Prefix legado (não usado, mas necessário)
            intents=intents,
            help_command=None,             # Desabilita o help padrão
            case_insensitive=True,
        )

        # Injetado no bot para acesso nos Cogs
        self.db: DatabaseManager = None    # type: ignore
        self.pix_key: str        = PIX_KEY
        self.start_time          = datetime.now(timezone.utc)

    # ─────────────────────────────────────────────────────────────────────────
    # SETUP (async)
    # ─────────────────────────────────────────────────────────────────────────

    async def setup_hook(self):
        """
        Chamado antes do login. Inicializa DB e carrega os Cogs.
        """
        log.info("Iniciando setup do bot...")

        # Inicializa MongoDB
        self.db = DatabaseManager(MONGO_URI, MONGO_DB_NAME)
        log.info("MongoDB inicializado.")

        # Carrega Cogs
        cogs = [
            "cogs.queue",
            "cogs.payment",
            "cogs.admin",
        ]
        for cog in cogs:
            try:
                await self.load_extension(cog)
                log.info("Cog carregado: %s", cog)
            except Exception as exc:
                log.error("Falha ao carregar Cog '%s': %s", cog, exc, exc_info=True)

        # Sincroniza Slash Commands
        if GUILD_ID_STR:
            # Modo desenvolvimento: sync instantâneo em um servidor específico
            guild = discord.Object(id=int(GUILD_ID_STR))
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Slash Commands sincronizados (guild dev): %s comandos", len(synced))
        else:
            # Modo produção: sync global (pode demorar até 1 hora)
            synced = await self.tree.sync()
            log.info("Slash Commands sincronizados (global): %s comandos", len(synced))

    # ─────────────────────────────────────────────────────────────────────────
    # EVENTOS
    # ─────────────────────────────────────────────────────────────────────────

    async def on_ready(self):
        """Disparado quando o bot está pronto e conectado ao Discord."""
        log.info("=" * 50)
        log.info("Queue Bot online!")
        log.info("Usuário: %s (ID: %s)", self.user, self.user.id)
        log.info("Servidores: %s", len(self.guilds))
        log.info("Latência: %.1fms", self.latency * 1000)
        log.info("=" * 50)

        # Define presença (status) do bot
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching,
                name="as filas 🎮",
            ),
            status=discord.Status.online,
        )

    async def on_guild_join(self, guild: discord.Guild):
        """Disparado quando o bot entra em um novo servidor."""
        log.info("Bot adicionado ao servidor: %s (ID: %s)", guild.name, guild.id)

    async def on_guild_remove(self, guild: discord.Guild):
        """Disparado quando o bot é removido de um servidor."""
        log.info("Bot removido do servidor: %s (ID: %s)", guild.name, guild.id)

    async def on_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ):
        """Tratamento global de erros em Slash Commands."""
        COLOR_ERROR = discord.Color.from_rgb(237, 66, 69)

        if isinstance(error, app_commands.MissingPermissions):
            msg = "❌ Você não tem permissão para usar este comando."
        elif isinstance(error, app_commands.CommandOnCooldown):
            msg = f"⏳ Aguarde `{error.retry_after:.1f}s` antes de usar este comando novamente."
        elif isinstance(error, app_commands.BotMissingPermissions):
            msg = "❌ O bot não tem as permissões necessárias para executar esta ação."
        else:
            msg = f"❌ Ocorreu um erro inesperado: `{str(error)}`"
            log.error("Erro em app_command: %s", error, exc_info=True)

        embed = discord.Embed(description=msg, color=COLOR_ERROR)

        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception:
            pass  # Ignora erros ao tentar enviar a mensagem de erro

    async def close(self):
        """Cleanup ao desligar o bot."""
        log.info("Desligando Queue Bot...")
        if self.db:
            self.db.close()
        await super().close()


# ═════════════════════════════════════════════════════════════════════════════
# PONTO DE ENTRADA
# ═════════════════════════════════════════════════════════════════════════════

async def main():
    """Função principal assíncrona."""
    if not DISCORD_TOKEN:
        log.critical("DISCORD_TOKEN não definido no .env! Encerrando.")
        sys.exit(1)

    bot = QueueBot()

    try:
        async with bot:
            await bot.start(DISCORD_TOKEN)
    except discord.LoginFailure:
        log.critical("Token do Discord inválido! Verifique o .env.")
        sys.exit(1)
    except KeyboardInterrupt:
        log.info("Interrompido pelo usuário.")
    except Exception as exc:
        log.critical("Erro fatal: %s", exc, exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
