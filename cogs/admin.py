"""
cogs/admin.py
Cog de administração do bot:
  /fechar_fila   /resetar_fila   /listar_filas   /ver_partidas
  /status_bot    /limpar_expirados
"""

import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.database import DatabaseManager

log = logging.getLogger("QueueBot.Admin")

COLOR_PRIMARY = discord.Color.from_rgb(88, 101, 242)
COLOR_SUCCESS = discord.Color.from_rgb(87, 242, 135)
COLOR_WARNING = discord.Color.from_rgb(254, 231, 92)
COLOR_ERROR   = discord.Color.from_rgb(237, 66, 69)
COLOR_DARK    = discord.Color.from_rgb(32, 34, 37)


# ═════════════════════════════════════════════════════════════════════════════
# COG DE ADMINISTRAÇÃO
# ═════════════════════════════════════════════════════════════════════════════

class AdminCog(commands.Cog, name="Admin"):
    """Cog de ferramentas administrativas do Queue Bot."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db: DatabaseManager = bot.db  # type: ignore

    # ─────────────────────────────────────────────────────────────────────────
    # /fechar_fila
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="fechar_fila",
        description="[Admin] Fecha a fila ativa do servidor.",
    )
    @app_commands.default_permissions(manage_guild=True)
    async def fechar_fila(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        queue = self.db.get_queue(interaction.guild_id)
        if not queue:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Não há nenhuma fila ativa para fechar.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        self.db.fechar_fila(queue["queue_id"])

        embed = discord.Embed(
            title="🔒 Fila Fechada",
            description=(
                f"A fila **{queue['nome']}** foi fechada.\n"
                f"**Jogadores na fila:** {len(queue['players'])}\n"
                f"**ID:** `{queue['queue_id']}`"
            ),
            color=COLOR_WARNING,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text=f"Fechada por {interaction.user.display_name}")
        await interaction.followup.send(embed=embed, ephemeral=True)

        # Anuncia no canal
        await interaction.channel.send(
            embed=discord.Embed(
                title="🔒 Fila Encerrada",
                description=f"A fila **{queue['nome']}** foi fechada por um administrador.",
                color=COLOR_WARNING,
                timestamp=datetime.now(timezone.utc),
            )
        )
        log.info("Fila fechada: %s por admin=%s", queue["queue_id"], interaction.user.id)

    # ─────────────────────────────────────────────────────────────────────────
    # /resetar_fila
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="resetar_fila",
        description="[Admin] Limpa todos os jogadores da fila e a reabre.",
    )
    @app_commands.default_permissions(manage_guild=True)
    async def resetar_fila(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        queue = self.db.get_queue(interaction.guild_id)
        if not queue:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Não há nenhuma fila para resetar.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        players_antes = len(queue["players"])
        self.db.resetar_fila(queue["queue_id"])

        embed = discord.Embed(
            title="🔄 Fila Resetada",
            description=(
                f"A fila **{queue['nome']}** foi limpa e reaberta.\n"
                f"**Jogadores removidos:** {players_antes}"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text=f"Resetada por {interaction.user.display_name}")
        await interaction.followup.send(embed=embed, ephemeral=True)

        await interaction.channel.send(
            embed=discord.Embed(
                title="🔄 Fila Resetada",
                description=(
                    f"A fila **{queue['nome']}** foi reiniciada por um administrador.\n"
                    "Use `/entrar_fila` para participar!"
                ),
                color=COLOR_SUCCESS,
                timestamp=datetime.now(timezone.utc),
            )
        )
        log.info("Fila resetada: %s por admin=%s", queue["queue_id"], interaction.user.id)

    # ─────────────────────────────────────────────────────────────────────────
    # /listar_partidas
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="listar_partidas",
        description="[Admin] Lista as últimas partidas criadas no servidor.",
    )
    @app_commands.describe(quantidade="Número de partidas a exibir (padrão: 5)")
    @app_commands.default_permissions(manage_guild=True)
    async def listar_partidas(
        self,
        interaction: discord.Interaction,
        quantidade: int = 5,
    ):
        await interaction.response.defer(ephemeral=True)

        quantidade = max(1, min(quantidade, 10))
        matches    = self.db.get_matches_guild(interaction.guild_id, limit=quantidade)

        if not matches:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="📭 Nenhuma partida registrada neste servidor.",
                    color=COLOR_WARNING,
                ),
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title=f"🏆 Últimas {len(matches)} Partidas",
            color=COLOR_PRIMARY,
            timestamp=datetime.now(timezone.utc),
        )

        for match in matches:
            data       = match["created_at"].strftime("%d/%m/%Y %H:%M") if match.get("created_at") else "N/A"
            players_m  = ", ".join(f"<@{uid}>" for uid in match["players"][:5])
            extras     = f" +{len(match['players']) - 5}" if len(match["players"]) > 5 else ""
            status_sym = "🟢" if match.get("status") == "active" else "⚫"

            embed.add_field(
                name=f"{status_sym} `{match['match_id']}` — {data}",
                value=f"**Jogadores ({len(match['players'])}):** {players_m}{extras}",
                inline=False,
            )

        await interaction.followup.send(embed=embed, ephemeral=True)

    # ─────────────────────────────────────────────────────────────────────────
    # /status_bot
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="status_bot",
        description="Exibe o status e estatísticas do Queue Bot.",
    )
    async def status_bot(self, interaction: discord.Interaction):
        await interaction.response.defer()

        queue  = self.db.get_queue(interaction.guild_id)
        import time
        latency_ms = round(self.bot.latency * 1000, 1)

        embed = discord.Embed(
            title="🤖 Queue Bot — Status",
            color=COLOR_DARK,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_thumbnail(url=self.bot.user.display_avatar.url)

        embed.add_field(name="📡 Latência",   value=f"`{latency_ms}ms`",                    inline=True)
        embed.add_field(name="🌐 Servidores", value=str(len(self.bot.guilds)),               inline=True)
        embed.add_field(name="🐍 Python",     value="3.11+",                                 inline=True)

        if queue:
            embed.add_field(
                name="🎮 Fila Ativa",
                value=(
                    f"**{queue['nome']}**\n"
                    f"Jogadores: `{len(queue['players'])}/{queue['max_players']}`\n"
                    f"Status: `{queue['status'].upper()}`"
                ),
                inline=False,
            )
        else:
            embed.add_field(
                name="🎮 Fila Ativa",
                value="*Nenhuma fila ativa.*",
                inline=False,
            )

        embed.set_footer(text="Queue Bot v1.0.0 — Desenvolvido com ❤️")
        await interaction.followup.send(embed=embed)

    # ─────────────────────────────────────────────────────────────────────────
    # /limpar_expirados
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="limpar_expirados",
        description="[Admin] Expira manualmente todos os pagamentos pendentes antigos.",
    )
    @app_commands.default_permissions(administrator=True)
    async def limpar_expirados(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        self.db.expirar_pagamentos_antigos(minutos=30)

        await interaction.followup.send(
            embed=discord.Embed(
                title="🧹 Limpeza Concluída",
                description="Pagamentos pendentes com mais de 30 minutos foram expirados.",
                color=COLOR_SUCCESS,
                timestamp=datetime.now(timezone.utc),
            ),
            ephemeral=True,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # /remover_jogador (Admin)
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="remover_jogador",
        description="[Admin] Remove um jogador da fila ativa.",
    )
    @app_commands.describe(usuario="Usuário a remover da fila")
    @app_commands.default_permissions(manage_guild=True)
    async def remover_jogador(
        self,
        interaction: discord.Interaction,
        usuario: discord.Member,
    ):
        await interaction.response.defer(ephemeral=True)

        queue = self.db.get_queue(interaction.guild_id)
        if not queue:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Não há nenhuma fila ativa.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        if usuario.id not in queue["players"]:
            await interaction.followup.send(
                embed=discord.Embed(
                    description=f"⚠️ **{usuario.display_name}** não está nesta fila.",
                    color=COLOR_WARNING,
                ),
                ephemeral=True,
            )
            return

        self.db.sair_fila(queue["queue_id"], usuario.id)

        await interaction.followup.send(
            embed=discord.Embed(
                title="✅ Jogador Removido",
                description=f"**{usuario.display_name}** foi removido da fila **{queue['nome']}**.",
                color=COLOR_SUCCESS,
                timestamp=datetime.now(timezone.utc),
            ),
            ephemeral=True,
        )
        log.info(
            "Jogador %s removido da fila %s por admin %s",
            usuario.id, queue["queue_id"], interaction.user.id,
        )


# ─────────────────────────────────────────────────────────────────────────────
# SETUP
# ─────────────────────────────────────────────────────────────────────────────

async def setup(bot: commands.Bot):
    await bot.add_cog(AdminCog(bot))
    log.info("Cog 'Admin' carregado.")
