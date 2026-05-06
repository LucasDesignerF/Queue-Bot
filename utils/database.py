"""
utils/database.py
Camada de abstração do MongoDB.
Gerencia todas as collections: users, queues, matches, payments.
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from pymongo import MongoClient, ASCENDING, DESCENDING
from pymongo.collection import Collection
from pymongo.database import Database

log = logging.getLogger("QueueBot.Database")


# ─────────────────────────────────────────────
# CLASSE PRINCIPAL DE BANCO DE DADOS
# ─────────────────────────────────────────────

class DatabaseManager:
    """
    Gerencia a conexão com o MongoDB e expõe métodos de alto nível
    para cada collection do sistema.
    """

    def __init__(self, mongo_uri: str, db_name: str = "queue_bot"):
        self.client: MongoClient = MongoClient(mongo_uri)
        self.db: Database = self.client[db_name]

        # Collections
        self.users:    Collection = self.db["users"]
        self.queues:   Collection = self.db["queues"]
        self.matches:  Collection = self.db["matches"]
        self.payments: Collection = self.db["payments"]

        self._create_indexes()
        log.info("MongoDB conectado — banco: %s", db_name)

    # ─────────────────────────────────
    # ÍNDICES
    # ─────────────────────────────────

    def _create_indexes(self):
        """Cria índices para otimizar as consultas mais frequentes."""
        # Users
        self.users.create_index([("user_id", ASCENDING)], unique=True)

        # Queues
        self.queues.create_index([("queue_id", ASCENDING)], unique=True)
        self.queues.create_index([("guild_id", ASCENDING)])
        self.queues.create_index([("status", ASCENDING)])

        # Matches
        self.matches.create_index([("match_id", ASCENDING)], unique=True)
        self.matches.create_index([("guild_id", ASCENDING)])
        self.matches.create_index([("created_at", DESCENDING)])

        # Payments
        self.payments.create_index([("payment_id", ASCENDING)], unique=True)
        self.payments.create_index([("txid", ASCENDING)], unique=True)
        self.payments.create_index([("user_id", ASCENDING)])
        self.payments.create_index([("status", ASCENDING)])

        log.info("Índices MongoDB criados com sucesso.")

    # ══════════════════════════════════════════
    # USERS
    # ══════════════════════════════════════════

    def get_user(self, user_id: int) -> dict:
        """
        Retorna o documento do usuário ou cria um novo se não existir.
        """
        user = self.users.find_one({"user_id": user_id})
        if not user:
            user = self._create_user(user_id)
        return user

    def _create_user(self, user_id: int) -> dict:
        """Cria um novo documento de usuário com valores padrão."""
        doc = {
            "user_id":           user_id,
            "saldo":             0.0,
            "historico":         [],       # Lista de payment_ids
            "partidas_jogadas":  0,
            "criado_em":         datetime.now(timezone.utc),
        }
        self.users.insert_one(doc)
        log.debug("Usuário criado: %s", user_id)
        return doc

    def atualizar_saldo(self, user_id: int, delta: float) -> float:
        """
        Adiciona `delta` ao saldo do usuário (pode ser negativo para débito).
        Retorna o novo saldo.
        """
        result = self.users.find_one_and_update(
            {"user_id": user_id},
            {"$inc": {"saldo": delta}},
            upsert=True,
            return_document=True,
        )
        return result["saldo"]

    def adicionar_historico(self, user_id: int, payment_id: str):
        """Adiciona um payment_id ao histórico do usuário."""
        self.users.update_one(
            {"user_id": user_id},
            {"$push": {"historico": payment_id}},
            upsert=True,
        )

    def incrementar_partidas(self, user_id: int):
        """Incrementa o contador de partidas jogadas."""
        self.users.update_one(
            {"user_id": user_id},
            {"$inc": {"partidas_jogadas": 1}},
            upsert=True,
        )

    # ══════════════════════════════════════════
    # QUEUES
    # ══════════════════════════════════════════

    def get_queue(self, guild_id: int) -> Optional[dict]:
        """Retorna a fila ativa de um servidor, se existir."""
        return self.queues.find_one({"guild_id": guild_id, "status": "open"})

    def get_queue_by_id(self, queue_id: str) -> Optional[dict]:
        """Retorna uma fila pelo seu ID único."""
        return self.queues.find_one({"queue_id": queue_id})

    def criar_fila(
        self,
        queue_id: str,
        guild_id: int,
        max_players: int,
        criador_id: int,
        valor_entrada: float = 0.0,
        nome: str = "Fila Principal",
    ) -> dict:
        """
        Cria uma nova fila para o servidor.
        Retorna o documento criado.
        """
        # Fecha qualquer fila anterior aberta
        self.queues.update_many(
            {"guild_id": guild_id, "status": "open"},
            {"$set": {"status": "closed"}},
        )

        doc = {
            "queue_id":      queue_id,
            "guild_id":      guild_id,
            "nome":          nome,
            "max_players":   max_players,
            "valor_entrada": valor_entrada,
            "players":       [],           # Lista de user_ids
            "criador_id":    criador_id,
            "status":        "open",       # open | full | closed
            "criado_em":     datetime.now(timezone.utc),
        }
        self.queues.insert_one(doc)
        log.info("Fila criada: %s (guild=%s, max=%s)", queue_id, guild_id, max_players)
        return doc

    def entrar_fila(self, queue_id: str, user_id: int) -> Optional[dict]:
        """
        Adiciona o usuário à fila. Retorna o documento atualizado ou None se cheio.
        """
        queue = self.get_queue_by_id(queue_id)
        if not queue or queue["status"] != "open":
            return None
        if user_id in queue["players"]:
            return queue  # Já está na fila

        result = self.queues.find_one_and_update(
            {
                "queue_id": queue_id,
                "status":   "open",
                "$expr":    {"$lt": [{"$size": "$players"}, "$max_players"]},
            },
            {"$push": {"players": user_id}},
            return_document=True,
        )
        if result:
            # Verifica se a fila encheu
            if len(result["players"]) >= result["max_players"]:
                self.queues.update_one(
                    {"queue_id": queue_id},
                    {"$set": {"status": "full"}},
                )
                result["status"] = "full"
        return result

    def sair_fila(self, queue_id: str, user_id: int) -> Optional[dict]:
        """Remove o usuário da fila. Retorna o documento atualizado."""
        result = self.queues.find_one_and_update(
            {"queue_id": queue_id},
            {"$pull": {"players": user_id}, "$set": {"status": "open"}},
            return_document=True,
        )
        return result

    def fechar_fila(self, queue_id: str):
        """Fecha a fila (após criar partida ou manualmente)."""
        self.queues.update_one(
            {"queue_id": queue_id},
            {"$set": {"status": "closed"}},
        )

    def resetar_fila(self, queue_id: str):
        """Limpa os jogadores e reabre a fila."""
        self.queues.update_one(
            {"queue_id": queue_id},
            {"$set": {"players": [], "status": "open"}},
        )

    # ══════════════════════════════════════════
    # MATCHES
    # ══════════════════════════════════════════

    def criar_match(self, match_id: str, guild_id: int, players: list, queue_id: str) -> dict:
        """Registra uma nova partida criada a partir de uma fila."""
        doc = {
            "match_id":   match_id,
            "guild_id":   guild_id,
            "queue_id":   queue_id,
            "players":    players,
            "status":     "active",     # active | finished
            "created_at": datetime.now(timezone.utc),
        }
        self.matches.insert_one(doc)
        log.info("Partida criada: %s (%s jogadores)", match_id, len(players))
        return doc

    def get_matches_guild(self, guild_id: int, limit: int = 5) -> list:
        """Retorna as últimas partidas de um servidor."""
        return list(
            self.matches.find(
                {"guild_id": guild_id},
                sort=[("created_at", DESCENDING)],
                limit=limit,
            )
        )

    def finalizar_match(self, match_id: str):
        """Marca uma partida como finalizada."""
        self.matches.update_one(
            {"match_id": match_id},
            {"$set": {"status": "finished", "finished_at": datetime.now(timezone.utc)}},
        )

    # ══════════════════════════════════════════
    # PAYMENTS
    # ══════════════════════════════════════════

    def criar_pagamento(
        self,
        payment_id: str,
        user_id: int,
        guild_id: int,
        queue_id: str,
        valor: float,
        txid: str,
        payload: str,
    ) -> dict:
        """Registra um novo pagamento pendente."""
        doc = {
            "payment_id": payment_id,
            "user_id":    user_id,
            "guild_id":   guild_id,
            "queue_id":   queue_id,
            "valor":      valor,
            "txid":       txid,
            "payload":    payload,
            "status":     "pending",    # pending | paid | expired | cancelled
            "criado_em":  datetime.now(timezone.utc),
            "pago_em":    None,
        }
        self.payments.insert_one(doc)
        log.info("Pagamento criado: %s (user=%s, R$%.2f)", payment_id, user_id, valor)
        return doc

    def confirmar_pagamento(self, txid: str) -> Optional[dict]:
        """
        Marca um pagamento como 'paid' via TXID.
        Retorna o documento atualizado ou None se não encontrado.
        """
        result = self.payments.find_one_and_update(
            {"txid": txid, "status": "pending"},
            {
                "$set": {
                    "status":  "paid",
                    "pago_em": datetime.now(timezone.utc),
                }
            },
            return_document=True,
        )
        if result:
            log.info("Pagamento confirmado: txid=%s", txid)
        return result

    def get_pagamento_por_txid(self, txid: str) -> Optional[dict]:
        """Busca um pagamento pelo TXID."""
        return self.payments.find_one({"txid": txid})

    def get_pagamentos_usuario(self, user_id: int, limit: int = 10) -> list:
        """Retorna os últimos pagamentos de um usuário."""
        return list(
            self.payments.find(
                {"user_id": user_id},
                sort=[("criado_em", DESCENDING)],
                limit=limit,
            )
        )

    def get_pagamento_pendente(self, user_id: int, queue_id: str) -> Optional[dict]:
        """Verifica se o usuário tem um pagamento pendente para uma fila específica."""
        return self.payments.find_one(
            {"user_id": user_id, "queue_id": queue_id, "status": "pending"}
        )

    def expirar_pagamentos_antigos(self, minutos: int = 30):
        """
        Expira pagamentos pendentes com mais de `minutos` minutos.
        Ideal para rodar em background task.
        """
        from datetime import timedelta
        limite = datetime.now(timezone.utc) - timedelta(minutes=minutos)
        result = self.payments.update_many(
            {"status": "pending", "criado_em": {"$lt": limite}},
            {"$set": {"status": "expired"}},
        )
        if result.modified_count:
            log.info("Pagamentos expirados: %s", result.modified_count)

    # ─────────────────────────────────
    # UTILITÁRIO
    # ─────────────────────────────────

    def close(self):
        """Fecha a conexão com o MongoDB."""
        self.client.close()
        log.info("Conexão MongoDB encerrada.")
