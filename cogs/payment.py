"""
cogs/payment.py
Cog de pagamentos:
  /confirmar_pagamento  /ver_pagamentos  /meu_saldo  /adicionar_saldo
Inclui:
  - Confirmação manual via TXID
  - Histórico de pagamentos do usuário
  - Sistema de saldo interno
  - Estrutura pronta para integração com API automática
"""

import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from utils.database import DatabaseManager

log = logging.getLogger("QueueBot.Payment")

# Constantes visuais
COLOR_PRIMARY = discord.Color.from_rgb(88, 101, 242)
COLOR_SUCCESS = discord.Color.from_rgb(87, 242, 135)
COLOR_WARNING = discord.Color.from_rgb(254, 231, 92)
COLOR_ERROR   = discord.Color.from_rgb(237, 66, 69)
COLOR_PIX     = discord.Color.from_rgb(50, 205, 150)


# ═════════════════════════════════════════════════════════════════════════════
# COG DE PAGAMENTOS
# ═════════════════════════════════════════════════════════════════════════════

class PaymentCog(commands.Cog, name="Payment"):
    """Cog que gerencia pagamentos PIX, saldo e histórico dos usuários."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db: DatabaseManager = bot.db  # type: ignore

        # Inicia tarefa de expiração automática de pagamentos
        self.expirar_pagamentos.start()

    def cog_unload(self):
        self.expirar_pagamentos.cancel()

    # ─────────────────────────────────────────────────────────────────────────
    # TASK: EXPIRAR PAGAMENTOS PENDENTES
    # ─────────────────────────────────────────────────────────────────────────

    @tasks.loop(minutes=5)
    async def expirar_pagamentos(self):
        """
        Background task que expira pagamentos pendentes com mais de 30 minutos.
        Executa a cada 5 minutos.
        """
        try:
            self.db.expirar_pagamentos_antigos(minutos=30)
        except Exception as exc:
            log.error("Erro ao expirar pagamentos: %s", exc)

    @expirar_pagamentos.before_loop
    async def before_expirar(self):
        await self.bot.wait_until_ready()

    # ─────────────────────────────────────────────────────────────────────────
    # /confirmar_pagamento
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="confirmar_pagamento",
        description="[Admin] Confirma um pagamento PIX manualmente usando o TXID.",
    )
    @app_commands.describe(txid="TXID do pagamento a confirmar (25 caracteres)")
    @app_commands.default_permissions(manage_guild=True)
    async def confirmar_pagamento(
        self,
        interaction: discord.Interaction,
        txid: str,
    ):
        await interaction.response.defer(ephemeral=True)

        txid = txid.strip().upper()

        # Busca pagamento
        payment = self.db.get_pagamento_por_txid(txid)
        if not payment:
            await interaction.followup.send(
                embed=discord.Embed(
                    title="❌ Pagamento não encontrado",
                    description=f"Nenhum pagamento com TXID `{txid}` foi encontrado.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        if payment["status"] == "paid":
            await interaction.followup.send(
                embed=discord.Embed(
                    title="⚠️ Já Confirmado",
                    description=(
                        f"Este pagamento já foi confirmado anteriormente.\n"
                        f"**Usuário:** <@{payment['user_id']}>\n"
                        f"**Valor:** R$ {payment['valor']:.2f}"
                    ),
                    color=COLOR_WARNING,
                ),
                ephemeral=True,
            )
            return

        if payment["status"] == "expired":
            await interaction.followup.send(
                embed=discord.Embed(
                    title="⌛ Pagamento Expirado",
                    description=(
                        f"Este pagamento já expirou e não pode ser confirmado.\n"
                        f"**TXID:** `{txid}`"
                    ),
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        # Confirma o pagamento no banco
        confirmed = self.db.confirmar_pagamento(txid)
        if not confirmed:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Falha ao confirmar o pagamento. Tente novamente.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        user_id  = confirmed["user_id"]
        queue_id = confirmed["queue_id"]
        valor    = confirmed["valor"]

        # Adiciona ao histórico do usuário
        self.db.adicionar_historico(user_id, confirmed["payment_id"])

        # Entra na fila automaticamente após confirmar pagamento
        queue  = self.db.get_queue_by_id(queue_id)
        entrou = False
        if queue and queue["status"] in ("open", "full") and user_id not in queue["players"]:
            result = self.db.entrar_fila(queue_id, user_id)
            entrou = result is not None

        # Embed de confirmação para o admin
        embed_admin = discord.Embed(
            title="✅ Pagamento Confirmado",
            color=COLOR_SUCCESS,
            timestamp=datetime.now(timezone.utc),
        )
        embed_admin.add_field(name="👤 Usuário",  value=f"<@{user_id}>",      inline=True)
        embed_admin.add_field(name="💰 Valor",    value=f"R$ {valor:.2f}",    inline=True)
        embed_admin.add_field(name="🔑 TXID",     value=f"`{txid}`",          inline=False)
        embed_admin.add_field(
            name="🎮 Fila",
            value="✅ Adicionado à fila" if entrou else "⚠️ Não foi possível adicionar à fila",
            inline=False,
        )
        embed_admin.set_footer(text=f"Confirmado por {interaction.user.display_name}")
        await interaction.followup.send(embed=embed_admin, ephemeral=True)

        # Notifica o usuário via DM
        try:
            user = await self.bot.fetch_user(user_id)
            embed_user = discord.Embed(
                title="✅ Pagamento Confirmado!",
                description=(
                    f"Seu pagamento de **R$ {valor:.2f}** foi confirmado!\n"
                    + ("Você foi adicionado à fila. Boa sorte! 🎮" if entrou else "")
                ),
                color=COLOR_SUCCESS,
                timestamp=datetime.now(timezone.utc),
            )
            embed_user.add_field(name="🔑 TXID", value=f"`{txid}`", inline=False)
            await user.send(embed=embed_user)
        except (discord.Forbidden, discord.HTTPException):
            log.warning("Não foi possível enviar DM para o usuário %s", user_id)

        log.info(
            "Pagamento confirmado: txid=%s user=%s valor=R$%.2f por admin=%s",
            txid, user_id, valor, interaction.user.id,
        )

        # Auto-inicia partida se a fila lotou
        if entrou and queue and queue.get("status") == "full":
            from cogs.queue import _auto_iniciar_partida
            await _auto_iniciar_partida(interaction, self.db, queue)

    # ─────────────────────────────────────────────────────────────────────────
    # /ver_pagamentos
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="ver_pagamentos",
        description="Exibe seu histórico de pagamentos.",
    )
    @app_commands.describe(usuario="[Admin] Ver pagamentos de outro usuário")
    async def ver_pagamentos(
        self,
        interaction: discord.Interaction,
        usuario: discord.Member = None,
    ):
        await interaction.response.defer(ephemeral=True)

        # Apenas admins podem ver pagamentos de outros
        if usuario and usuario.id != interaction.user.id:
            if not interaction.user.guild_permissions.manage_guild:
                await interaction.followup.send(
                    embed=discord.Embed(
                        description="❌ Você não tem permissão para ver pagamentos de outros usuários.",
                        color=COLOR_ERROR,
                    ),
                    ephemeral=True,
                )
                return

        target_id   = (usuario or interaction.user).id
        target_name = (usuario or interaction.user).display_name
        pagamentos  = self.db.get_pagamentos_usuario(target_id, limit=10)

        if not pagamentos:
            await interaction.followup.send(
                embed=discord.Embed(
                    description=f"📭 **{target_name}** não possui histórico de pagamentos.",
                    color=COLOR_WARNING,
                ),
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title=f"📋 Histórico de Pagamentos — {target_name}",
            color=COLOR_PRIMARY,
            timestamp=datetime.now(timezone.utc),
        )

        STATUS_EMOJI = {
            "pending":   "⏳",
            "paid":      "✅",
            "expired":   "⌛",
            "cancelled": "❌",
        }

        for pag in pagamentos:
            emoji    = STATUS_EMOJI.get(pag["status"], "❓")
            data     = pag["criado_em"].strftime("%d/%m/%Y %H:%M") if pag.get("criado_em") else "N/A"
            embed.add_field(
                name=f"{emoji} R$ {pag['valor']:.2f} — {data}",
                value=f"TXID: `{pag['txid']}`\nStatus: **{pag['status'].upper()}**",
                inline=False,
            )

        embed.set_footer(text="Últimos 10 pagamentos")
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ─────────────────────────────────────────────────────────────────────────
    # /meu_saldo
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="meu_saldo",
        description="Exibe seu saldo atual e estatísticas.",
    )
    async def meu_saldo(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        user_data = self.db.get_user(interaction.user.id)

        embed = discord.Embed(
            title=f"💰 Perfil — {interaction.user.display_name}",
            color=COLOR_PIX,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_thumbnail(url=interaction.user.display_avatar.url)
        embed.add_field(name="💵 Saldo",           value=f"R$ {user_data.get('saldo', 0):.2f}",           inline=True)
        embed.add_field(name="🎮 Partidas",         value=str(user_data.get("partidas_jogadas", 0)),       inline=True)
        embed.add_field(name="📄 Pagamentos",       value=str(len(user_data.get("historico", []))),        inline=True)

        criado_em = user_data.get("criado_em")
        if criado_em:
            embed.set_footer(text=f"Membro desde {criado_em.strftime('%d/%m/%Y')}")

        await interaction.followup.send(embed=embed, ephemeral=True)

    # ─────────────────────────────────────────────────────────────────────────
    # /adicionar_saldo (Admin)
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="adicionar_saldo",
        description="[Admin] Adiciona saldo a um usuário.",
    )
    @app_commands.describe(
        usuario="Usuário que receberá o saldo",
        valor="Valor em reais a adicionar (pode ser negativo para débito)",
    )
    @app_commands.default_permissions(administrator=True)
    async def adicionar_saldo(
        self,
        interaction: discord.Interaction,
        usuario: discord.Member,
        valor: float,
    ):
        await interaction.response.defer(ephemeral=True)

        novo_saldo = self.db.atualizar_saldo(usuario.id, valor)

        operacao = "➕ Crédito" if valor >= 0 else "➖ Débito"
        embed    = discord.Embed(
            title=f"✅ Saldo Atualizado — {usuario.display_name}",
            color=COLOR_SUCCESS,
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name=operacao,         value=f"R$ {abs(valor):.2f}",  inline=True)
        embed.add_field(name="💰 Novo Saldo",  value=f"R$ {novo_saldo:.2f}",  inline=True)
        embed.set_footer(text=f"Operação realizada por {interaction.user.display_name}")

        await interaction.followup.send(embed=embed, ephemeral=True)
        log.info(
            "Saldo ajustado: user=%s delta=R$%.2f novo_saldo=R$%.2f por admin=%s",
            usuario.id, valor, novo_saldo, interaction.user.id,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # /buscar_pagamento (Admin)
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="buscar_pagamento",
        description="[Admin] Busca um pagamento específico pelo TXID.",
    )
    @app_commands.describe(txid="TXID do pagamento a buscar")
    @app_commands.default_permissions(manage_guild=True)
    async def buscar_pagamento(
        self,
        interaction: discord.Interaction,
        txid: str,
    ):
        await interaction.response.defer(ephemeral=True)

        txid    = txid.strip().upper()
        payment = self.db.get_pagamento_por_txid(txid)

        if not payment:
            await interaction.followup.send(
                embed=discord.Embed(
                    description=f"❌ Nenhum pagamento encontrado com TXID `{txid}`.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        STATUS_EMOJI = {
            "pending":   "⏳ Pendente",
            "paid":      "✅ Pago",
            "expired":   "⌛ Expirado",
            "cancelled": "❌ Cancelado",
        }

        embed = discord.Embed(
            title="🔍 Detalhes do Pagamento",
            color=COLOR_PRIMARY,
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name="👤 Usuário",    value=f"<@{payment['user_id']}>",                       inline=True)
        embed.add_field(name="💰 Valor",      value=f"R$ {payment['valor']:.2f}",                     inline=True)
        embed.add_field(name="📊 Status",     value=STATUS_EMOJI.get(payment["status"], "❓"),         inline=True)
        embed.add_field(name="🔑 TXID",       value=f"`{payment['txid']}`",                           inline=False)
        embed.add_field(name="🆔 ID Fila",    value=f"`{payment.get('queue_id', 'N/A')}`",            inline=True)

        criado_em = payment.get("criado_em")
        if criado_em:
            embed.add_field(
                name="📅 Criado em",
                value=criado_em.strftime("%d/%m/%Y %H:%M:%S"),
                inline=True,
            )

        pago_em = payment.get("pago_em")
        if pago_em:
            embed.add_field(
                name="✅ Pago em",
                value=pago_em.strftime("%d/%m/%Y %H:%M:%S"),
                inline=True,
            )

        await interaction.followup.send(embed=embed, ephemeral=True)


# ─────────────────────────────────────────────────────────────────────────────
# SETUP
# ─────────────────────────────────────────────────────────────────────────────

async def setup(bot: commands.Bot):
    await bot.add_cog(PaymentCog(bot))
    log.info("Cog 'Payment' carregado.")
