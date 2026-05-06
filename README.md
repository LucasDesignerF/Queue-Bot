# 🎮 Queue Bot — Discord Bot com Sistema de Filas e PIX

Bot Discord completo para gerenciamento de filas com monetização via PIX.  
Desenvolvido com Python 3.11+, discord.py, MongoDB e Components V2.

---

## 📁 Estrutura do Projeto

```
discord_queue_bot/
├── main.py                  # Ponto de entrada do bot
├── requirements.txt         # Dependências Python
├── .env.example             # Modelo de variáveis de ambiente
├── .env                     # Suas credenciais (NÃO commitar)
├── bot.log                  # Log gerado automaticamente
│
├── cogs/
│   ├── __init__.py
│   ├── queue.py             # Sistema de filas (/criar_fila, /entrar_fila, etc.)
│   ├── payment.py           # Pagamentos PIX (/confirmar_pagamento, /meu_saldo, etc.)
│   └── admin.py             # Administração (/fechar_fila, /status_bot, etc.)
│
└── utils/
    ├── __init__.py
    ├── pix.py               # Geração de payload EMV e QR Code PIX
    └── database.py          # Abstração MongoDB (users, queues, matches, payments)
```

---

## ⚙️ Instalação

### 1. Pré-requisitos

- Python 3.11 ou superior
- MongoDB rodando localmente ou MongoDB Atlas
- Conta de desenvolvedor Discord com um bot criado

### 2. Clone e configure

```bash
# Clone o repositório
git clone <seu-repo>
cd discord_queue_bot

# Crie e ative o ambiente virtual
python -m venv venv
source venv/bin/activate        # Linux/Mac
venv\Scripts\activate           # Windows

# Instale as dependências
pip install -r requirements.txt
```

### 3. Configure o .env

```bash
cp .env.example .env
```

Edite o `.env` com suas credenciais:

```env
DISCORD_TOKEN=seu_token_aqui
MONGO_URI=mongodb://localhost:27017
MONGO_DB_NAME=queue_bot
PIX_KEY=sua@chave.pix
GUILD_ID=123456789  # Opcional, apenas para dev
```

### 4. Inicie o bot

```bash
python main.py
```

---

## 🤖 Criando o Bot no Discord

1. Acesse: https://discord.com/developers/applications
2. Clique em **New Application**
3. Vá em **Bot** → **Add Bot**
4. Em **Privileged Gateway Intents**, ative:
   - `PRESENCE INTENT`
   - `SERVER MEMBERS INTENT`
   - `MESSAGE CONTENT INTENT`
5. Copie o **Token** e cole no `.env`
6. Em **OAuth2 → URL Generator**, selecione:
   - Scopes: `bot`, `applications.commands`
   - Permissions: `Administrator` (ou configure manualmente)
7. Acesse a URL gerada para adicionar o bot ao servidor

---

## 📋 Comandos

### 🎮 Sistema de Filas

| Comando | Descrição | Permissão |
|---|---|---|
| `/criar_fila` | Cria uma nova fila | Manage Guild |
| `/entrar_fila` | Entra na fila ativa | Todos |
| `/sair_fila` | Sai da fila ativa | Todos |
| `/ver_fila` | Exibe o status da fila | Todos |
| `/iniciar_partida` | Inicia a partida manualmente | Manage Guild |

#### Parâmetros do `/criar_fila`

| Parâmetro | Tipo | Descrição |
|---|---|---|
| `max_players` | int | Jogadores máximos (2–100) |
| `nome` | string | Nome da fila (padrão: "Fila Principal") |
| `valor_entrada` | float | Valor em R$ (0 = grátis) |

---

### 💳 Pagamentos PIX

| Comando | Descrição | Permissão |
|---|---|---|
| `/confirmar_pagamento` | Confirma um PIX via TXID | Manage Guild |
| `/ver_pagamentos` | Histórico de pagamentos | Todos (admin ver outros) |
| `/meu_saldo` | Exibe saldo e estatísticas | Todos |
| `/adicionar_saldo` | Adiciona/debita saldo | Administrator |
| `/buscar_pagamento` | Busca pagamento por TXID | Manage Guild |

---

### 🛠️ Administração

| Comando | Descrição | Permissão |
|---|---|---|
| `/fechar_fila` | Fecha a fila ativa | Manage Guild |
| `/resetar_fila` | Limpa e reabre a fila | Manage Guild |
| `/listar_partidas` | Lista últimas partidas | Manage Guild |
| `/status_bot` | Status e stats do bot | Todos |
| `/limpar_expirados` | Expira pagamentos antigos | Administrator |
| `/remover_jogador` | Remove jogador da fila | Manage Guild |

---

## 💰 Fluxo de Pagamento PIX

```
Usuário → /entrar_fila
    │
    ├─[Fila gratuita]─→ Entra direto na fila
    │
    └─[Fila paga]─→ Bot gera QR Code + Payload PIX
                         │
                         ├─[Botão] Copiar PIX (Copia e Cola)
                         ├─[Botão] Já Paguei (aguarda admin)
                         │
                         └─ Admin usa /confirmar_pagamento <TXID>
                                  │
                                  └─→ Usuário entra na fila automaticamente
                                       │
                                       └─[Fila cheia]─→ Partida criada!
```

---

## 🗄️ Schema MongoDB

### Collection: `users`
```json
{
  "user_id": 123456789,
  "saldo": 0.0,
  "historico": ["payment_id_1", "payment_id_2"],
  "partidas_jogadas": 0,
  "criado_em": "2024-01-01T00:00:00Z"
}
```

### Collection: `queues`
```json
{
  "queue_id": "ABC123DEF456",
  "guild_id": 987654321,
  "nome": "Free Fire Ranked",
  "max_players": 10,
  "valor_entrada": 5.00,
  "players": [111, 222, 333],
  "criador_id": 111222333,
  "status": "open",
  "criado_em": "2024-01-01T00:00:00Z"
}
```

### Collection: `matches`
```json
{
  "match_id": "ABC123456DEF",
  "guild_id": 987654321,
  "queue_id": "ABC123DEF456",
  "players": [111, 222, 333],
  "status": "active",
  "created_at": "2024-01-01T00:00:00Z"
}
```

### Collection: `payments`
```json
{
  "payment_id": "uuid-hex",
  "user_id": 123456789,
  "guild_id": 987654321,
  "queue_id": "ABC123DEF456",
  "valor": 5.00,
  "txid": "ABC123DEF456GHI789JKL012M",
  "payload": "00020126...",
  "status": "pending",
  "criado_em": "2024-01-01T00:00:00Z",
  "pago_em": null
}
```

---

## 🔒 Segurança e Boas Práticas

- ✅ Nunca commite o `.env` (adicione ao `.gitignore`)
- ✅ Use MongoDB Atlas com autenticação em produção
- ✅ Configure permissões mínimas necessárias no Discord
- ✅ Rotacione o token do bot periodicamente
- ✅ Monitore os logs (`bot.log`)

---

## 🚀 Deploy em Produção

### VPS / Servidor Linux (com systemd)

Crie `/etc/systemd/system/queuebot.service`:

```ini
[Unit]
Description=Discord Queue Bot
After=network.target

[Service]
Type=simple
User=seu_usuario
WorkingDirectory=/caminho/para/discord_queue_bot
ExecStart=/caminho/para/venv/bin/python main.py
Restart=always
RestartSec=10
EnvironmentFile=/caminho/para/discord_queue_bot/.env

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable queuebot
sudo systemctl start queuebot
sudo systemctl status queuebot
```

---

## 🔧 Integração com API PIX Automática (Estrutura Pronta)

O sistema está preparado para integração com APIs PIX bancárias (ex: Gerencianet, Mercado Pago, Stone):

1. **`utils/pix.py`** — Payload e QR Code já gerados no padrão EMV
2. **`utils/database.py`** — Campo `txid` indexado para consultas rápidas
3. **`cogs/payment.py`** — Adicione um webhook endpoint para receber callbacks

Exemplo de integração futura:
```python
# No cog payment.py, adicione um loop que consulta a API:
@tasks.loop(seconds=30)
async def verificar_pagamentos_api(self):
    pagamentos_pendentes = self.db.payments.find({"status": "pending"})
    for pag in pagamentos_pendentes:
        # Consulta API do banco
        status = await sua_api.consultar_pix(pag["txid"])
        if status == "CONCLUIDA":
            self.db.confirmar_pagamento(pag["txid"])
```

---

## 📝 Licença

MIT — Livre para uso comercial e modificação.
