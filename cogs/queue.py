"""
cogs/queue.py
Cog responsável por todo o sistema de filas:
  /criar_fila  /entrar_fila  /sair_fila  /ver_fila  /iniciar_partida
"""

import io
import logging
import uuid
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.database import DatabaseManager
from utils.pix import gerar_payload_pix, gerar_qrcode_bytes, gerar_txid

log = logging.getLogger("QueueBot.Queue")

# ─── Constantes visuais ──────────────────────────────────────────────────────
COLOR_PRIMARY   = discord.Color.from_rgb(88, 101, 242)   # Azul índigo
COLOR_SUCCESS   = discord.Color.from_rgb(87, 242, 135)   # Verde suave
COLOR_WARNING   = discord.Color.from_rgb(254, 231, 92)   # Amarelo
COLOR_ERROR     = discord.Color.from_rgb(237, 66, 69)    # Vermelho
COLOR_PIX       = discord.Color.from_rgb(50, 205, 150)   # Verde PIX


# ═════════════════════════════════════════════════════════════════════════════
# VIEW: BOTÕES PARA ENTRAR NA FILA (sem pagamento)
# ═════════════════════════════════════════════════════════════════════════════

class FilaView(discord.ui.View):
    """View com botão de entrada direta na fila (sem cobrança)."""

    def __init__(self, queue_id: str, db: DatabaseManager):
        super().__init__(timeout=300)
        self.queue_id = queue_id
        self.db = db

    @discord.ui.button(
        label="🎮 Entrar na Fila",
        style=discord.ButtonStyle.primary,
        custom_id="btn_entrar_fila",
    )
    async def entrar_fila(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)

        queue = self.db.get_queue_by_id(self.queue_id)
        if not queue or queue["status"] not in ("open", "full"):
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Esta fila não está mais ativa.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        user_id = interaction.user.id
        if user_id in queue["players"]:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="⚠️ Você já está nesta fila!",
                    color=COLOR_WARNING,
                ),
                ephemeral=True,
            )
            return

        result = self.db.entrar_fila(self.queue_id, user_id)
        if not result:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ A fila está cheia ou foi fechada.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        players_count = len(result["players"])
        max_players   = result["max_players"]

        embed = discord.Embed(
            title="✅ Você entrou na fila!",
            description=(
                f"**Posição:** `{players_count}/{max_players}`\n"
                f"**Fila:** {result['nome']}\n"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text="Aguarde a fila completar para iniciar a partida.")
        await interaction.followup.send(embed=embed, ephemeral=True)

        # Dispara partida automaticamente se lotou
        if result["status"] == "full":
            await _auto_iniciar_partida(interaction, self.db, result)


# ═════════════════════════════════════════════════════════════════════════════
# VIEW: PAGAMENTO PIX
# ═════════════════════════════════════════════════════════════════════════════

class PixView(discord.ui.View):
    """
    View com botões de pagamento PIX:
    - Copiar payload (ephemeral)
    - Já paguei (verificação)
    """

    def __init__(self, payment_id: str, txid: str, payload: str, db: DatabaseManager):
        super().__init__(timeout=600)  # 10 minutos
        self.payment_id = payment_id
        self.txid       = txid
        self.payload    = payload
        self.db         = db

    @discord.ui.button(
        label="📋 Copiar PIX (Copia e Cola)",
        style=discord.ButtonStyle.secondary,
        custom_id="btn_copiar_pix",
    )
    async def copiar_pix(self, interaction: discord.Interaction, button: discord.ui.Button):
        """Exibe o payload PIX em caixa de código para o usuário copiar."""
        embed = discord.Embed(
            title="📋 PIX — Copia e Cola",
            description=f"```\n{self.payload}\n```",
            color=COLOR_PIX,
        )
        embed.add_field(name="🔑 TXID", value=f"`{self.txid}`", inline=False)
        embed.set_footer(text="Copie o código acima e cole no seu banco.")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(
        label="✅ Já Paguei",
        style=discord.ButtonStyle.success,
        custom_id="btn_ja_paguei",
    )
    async def ja_paguei(self, interaction: discord.Interaction, button: discord.ui.Button):
        """Informa o usuário que o pagamento será validado por um admin."""
        payment = self.db.get_pagamento_por_txid(self.txid)

        if not payment:
            await interaction.response.send_message(
                embed=discord.Embed(
                    description="❌ Pagamento não encontrado.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        if payment["status"] == "paid":
            await interaction.response.send_message(
                embed=discord.Embed(
                    description="✅ Seu pagamento já foi confirmado! Você está na fila.",
                    color=COLOR_SUCCESS,
                ),
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="⏳ Aguardando Confirmação",
            description=(
                "Seu pagamento está sendo verificado por um administrador.\n\n"
                f"**TXID:** `{self.txid}`\n"
                "Assim que confirmado, você será adicionado à fila automaticamente."
            ),
            color=COLOR_WARNING,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text="Em caso de dúvidas, contate um administrador.")
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ═════════════════════════════════════════════════════════════════════════════
# FUNÇÃO AUXILIAR: INICIAR PARTIDA AUTOMATICAMENTE
# ═════════════════════════════════════════════════════════════════════════════

async def _auto_iniciar_partida(
    interaction: discord.Interaction,
    db: DatabaseManager,
    queue: dict,
):
    """
    Cria uma partida automaticamente quando a fila atinge max_players.
    Chamada tanto pelo botão quanto pelo comando /iniciar_partida.
    """
    match_id = uuid.uuid4().hex[:12].upper()
    players  = queue["players"].copy()

    db.criar_match(
        match_id  = match_id,
        guild_id  = interaction.guild_id,
        players   = players,
        queue_id  = queue["queue_id"],
    )

    # Incrementa partidas de cada jogador
    for uid in players:
        db.incrementar_partidas(uid)

    # Reseta a fila para nova rodada
    db.resetar_fila(queue["queue_id"])

    # Monta a lista de menções
    mencoes = " ".join(f"<@{uid}>" for uid in players)

    embed = discord.Embed(
        title="🎮 PARTIDA INICIADA!",
        description=(
            f"**ID da Partida:** `{match_id}`\n"
            f"**Jogadores ({len(players)}):** {mencoes}\n\n"
            "Boa sorte a todos! 🏆"
        ),
        color=COLOR_SUCCESS,
        timestamp=datetime.now(timezone.utc),
    )
    embed.set_footer(text=f"Fila: {queue['nome']} • Resetada para nova rodada")

    channel = interaction.channel
    if channel:
        await channel.send(embed=embed)

    log.info("Partida auto-iniciada: %s (%s jogadores)", match_id, len(players))


# ═════════════════════════════════════════════════════════════════════════════
# COG PRINCIPAL
# ═════════════════════════════════════════════════════════════════════════════

class QueueCog(commands.Cog, name="Queue"):
    """Cog de gerenciamento de filas e partidas."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.db: DatabaseManager = bot.db  # type: ignore

    # ─────────────────────────────────────────────────────────────────────────
    # /criar_fila
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="criar_fila",
        description="Cria uma nova fila de espera para partidas.",
    )
    @app_commands.describe(
        max_players    = "Número máximo de jogadores (2–100)",
        nome           = "Nome da fila (ex: 'Free Fire Ranked')",
        valor_entrada  = "Valor em reais para entrar (0 = gratuito)",
    )
    @app_commands.default_permissions(manage_guild=True)
    async def criar_fila(
        self,
        interaction: discord.Interaction,
        max_players:   int,
        nome:          str = "Fila Principal",
        valor_entrada: float = 0.0,
    ):
        await interaction.response.defer()

        # Validações
        if not (2 <= max_players <= 100):
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ O número de jogadores deve ser entre **2** e **100**.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        if valor_entrada < 0:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ O valor de entrada não pode ser negativo.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        queue_id = uuid.uuid4().hex[:12].upper()
        queue    = self.db.criar_fila(
            queue_id      = queue_id,
            guild_id      = interaction.guild_id,
            max_players   = max_players,
            criador_id    = interaction.user.id,
            valor_entrada = valor_entrada,
            nome          = nome[:50],
        )

        # Determina o view correto
        view = FilaView(queue_id=queue_id, db=self.db)

        pix_info = ""
        if valor_entrada > 0:
            pix_info = f"\n💳 **Entrada:** R$ {valor_entrada:.2f} (via PIX)"
            view     = FilaView(queue_id=queue_id, db=self.db)  # mesmo view; fluxo PIX no /entrar_fila

        embed = discord.Embed(
            title=f"🎮 {nome}",
            description=(
                f"Uma nova fila foi criada! Clique no botão para participar.\n"
                f"{pix_info}"
            ),
            color=COLOR_PRIMARY,
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name="👥 Jogadores",    value=f"`0/{max_players}`",    inline=True)
        embed.add_field(name="🆔 ID da Fila",   value=f"`{queue_id}`",         inline=True)
        embed.add_field(name="📊 Status",       value="🟢 Aberta",             inline=True)
        embed.set_footer(text=f"Criada por {interaction.user.display_name}")

        await interaction.followup.send(embed=embed, view=view)
        log.info("Fila criada: %s por %s", queue_id, interaction.user.id)

    # ─────────────────────────────────────────────────────────────────────────
    # /entrar_fila
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="entrar_fila",
        description="Entra na fila ativa do servidor.",
    )
    async def entrar_fila(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        queue = self.db.get_queue(interaction.guild_id)
        if not queue:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Não há nenhuma fila ativa neste servidor.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        user_id = interaction.user.id

        # Verifica se já está na fila
        if user_id in queue["players"]:
            posicao = queue["players"].index(user_id) + 1
            await interaction.followup.send(
                embed=discord.Embed(
                    description=f"⚠️ Você já está na posição **{posicao}** desta fila!",
                    color=COLOR_WARNING,
                ),
                ephemeral=True,
            )
            return

        valor_entrada = queue.get("valor_entrada", 0.0)

        # ── Fluxo PAGO ───────────────────────────────────────────────────────
        if valor_entrada > 0:
            # Verifica pagamento pendente já existente
            pag_existente = self.db.get_pagamento_pendente(user_id, queue["queue_id"])
            if pag_existente:
                embed = discord.Embed(
                    title="💳 Pagamento Pendente",
                    description=(
                        f"Você já tem um pagamento pendente para esta fila.\n"
                        f"**Valor:** R$ {pag_existente['valor']:.2f}\n"
                        f"**TXID:** `{pag_existente['txid']}`"
                    ),
                    color=COLOR_PIX,
                )
                view = PixView(
                    payment_id=pag_existente["payment_id"],
                    txid=pag_existente["txid"],
                    payload=pag_existente["payload"],
                    db=self.db,
                )
                await interaction.followup.send(embed=embed, view=view, ephemeral=True)
                return

            await self._fluxo_pagamento(interaction, queue, valor_entrada)
            return

        # ── Fluxo GRATUITO ───────────────────────────────────────────────────
        result = self.db.entrar_fila(queue["queue_id"], user_id)
        if not result:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ A fila está cheia ou foi fechada.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        players_count = len(result["players"])
        max_players   = result["max_players"]

        embed = discord.Embed(
            title="✅ Você entrou na fila!",
            description=(
                f"**Fila:** {result['nome']}\n"
                f"**Posição:** `{players_count}/{max_players}`"
            ),
            color=COLOR_SUCCESS,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_footer(text="Aguarde a fila completar.")
        await interaction.followup.send(embed=embed, ephemeral=True)

        if result["status"] == "full":
            await _auto_iniciar_partida(interaction, self.db, result)

    async def _fluxo_pagamento(
        self,
        interaction: discord.Interaction,
        queue: dict,
        valor: float,
    ):
        """
        Gera o QR Code e payload PIX e envia para o usuário pagar.
        Registra o pagamento no banco como 'pending'.
        """
        txid       = gerar_txid()
        payment_id = uuid.uuid4().hex

        # Pega a chave PIX do bot (definida em config/env)
        chave_pix  = getattr(self.bot, "pix_key", "sua@chave.pix")

        payload    = gerar_payload_pix(
            chave_pix=chave_pix,
            valor=valor,
            txid=txid,
            descricao=f"Entrada {queue['nome'][:20]}",
        )

        # Salva no banco
        self.db.criar_pagamento(
            payment_id=payment_id,
            user_id=interaction.user.id,
            guild_id=interaction.guild_id,
            queue_id=queue["queue_id"],
            valor=valor,
            txid=txid,
            payload=payload,
        )

        # Gera QR Code
        qr_bytes = gerar_qrcode_bytes(payload)
        qr_file  = discord.File(io.BytesIO(qr_bytes), filename="pix_qrcode.png")

        embed = discord.Embed(
            title="💳 Pagamento via PIX",
            description=(
                f"Para entrar na fila **{queue['nome']}**, realize o pagamento abaixo.\n\n"
                f"**Valor:** `R$ {valor:.2f}`\n"
                f"**TXID:** `{txid}`\n\n"
                "Escaneie o QR Code ou use o botão **Copia e Cola**.\n"
                "Após o pagamento, clique em **✅ Já Paguei**."
            ),
            color=COLOR_PIX,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_image(url="attachment://pix_qrcode.png")
        embed.set_footer(text="⏰ Este pagamento expira em 10 minutos.")

        view = PixView(
            payment_id=payment_id,
            txid=txid,
            payload=payload,
            db=self.db,
        )

        await interaction.followup.send(embed=embed, file=qr_file, view=view, ephemeral=True)
        log.info("PIX gerado: txid=%s user=%s valor=R$%.2f", txid, interaction.user.id, valor)

    # ─────────────────────────────────────────────────────────────────────────
    # /sair_fila
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="sair_fila",
        description="Sai da fila ativa do servidor.",
    )
    async def sair_fila(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        queue = self.db.get_queue(interaction.guild_id)
        if not queue:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Não há nenhuma fila ativa neste servidor.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        user_id = interaction.user.id
        if user_id not in queue["players"]:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="⚠️ Você não está nesta fila.",
                    color=COLOR_WARNING,
                ),
                ephemeral=True,
            )
            return

        self.db.sair_fila(queue["queue_id"], user_id)

        await interaction.followup.send(
            embed=discord.Embed(
                title="👋 Você saiu da fila",
                description=f"Você foi removido da fila **{queue['nome']}**.",
                color=COLOR_WARNING,
                timestamp=datetime.now(timezone.utc),
            ),
            ephemeral=True,
        )
        log.info("Usuário %s saiu da fila %s", user_id, queue["queue_id"])

    # ─────────────────────────────────────────────────────────────────────────
    # /ver_fila
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="ver_fila",
        description="Exibe o status atual da fila do servidor.",
    )
    async def ver_fila(self, interaction: discord.Interaction):
        await interaction.response.defer()

        queue = self.db.get_queue(interaction.guild_id)
        if not queue:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Não há nenhuma fila ativa neste servidor.",
                    color=COLOR_ERROR,
                ),
                ephemeral=True,
            )
            return

        players      = queue["players"]
        max_players  = queue["max_players"]
        valor        = queue.get("valor_entrada", 0.0)

        # Monta lista de jogadores
        if players:
            lista_players = "\n".join(
                f"`{i+1}.` <@{uid}>" for i, uid in enumerate(players)
            )
        else:
            lista_players = "*Nenhum jogador na fila ainda.*"

        # Barra de progresso visual
        preenchido   = int((len(players) / max_players) * 10)
        barra        = "█" * preenchido + "░" * (10 - preenchido)

        status_emoji = {
            "open":   "🟢 Aberta",
            "full":   "🔴 Cheia",
            "closed": "⚫ Fechada",
        }.get(queue["status"], "❓")

        embed = discord.Embed(
            title=f"🎮 {queue['nome']}",
            color=COLOR_PRIMARY,
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(
            name="📊 Progresso",
            value=f"`{barra}` {len(players)}/{max_players}",
            inline=False,
        )
        embed.add_field(name="🔖 Status",      value=status_emoji,                              inline=True)
        embed.add_field(name="💰 Entrada",     value=f"R$ {valor:.2f}" if valor else "Grátis",  inline=True)
        embed.add_field(name="🆔 ID",          value=f"`{queue['queue_id']}`",                  inline=True)
        embed.add_field(name="👥 Jogadores",   value=lista_players,                              inline=False)
        embed.set_footer(text=f"Fila criada por <@{queue['criador_id']}>")

        view = FilaView(queue_id=queue["queue_id"], db=self.db)
        await interaction.followup.send(embed=embed, view=view)

    # ─────────────────────────────────────────────────────────────────────────
    # /iniciar_partida
    # ─────────────────────────────────────────────────────────────────────────

    @app_commands.command(
        name="iniciar_partida",
        description="Inicia a partida manualmente com os jogadores na fila.",
    )
    @app_commands.default_permissions(manage_guild=True)
    async def iniciar_partida(self, interaction: discord.Interaction):
        await interaction.response.defer()

        queue = self.db.get_queue(interaction.guild_id)
        if not queue:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="❌ Não há nenhuma fila ativa neste servidor.",
                    color=COLOR_ERROR,
                ),
            )
            return

        if len(queue["players"]) < 2:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="⚠️ São necessários pelo menos **2 jogadores** para iniciar a partida.",
                    color=COLOR_WARNING,
                ),
            )
            return

        await _auto_iniciar_partida(interaction, self.db, queue)
        await interaction.followup.send(
            embed=discord.Embed(
                description="✅ Partida iniciada com sucesso!",
                color=COLOR_SUCCESS,
            ),
            ephemeral=True,
        )


# ─────────────────────────────────────────────────────────────────────────────
# SETUP
# ─────────────────────────────────────────────────────────────────────────────

async def setup(bot: commands.Bot):
    await bot.add_cog(QueueCog(bot))
    log.info("Cog 'Queue' carregado.")
