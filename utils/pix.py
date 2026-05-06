"""
utils/pix.py
Geração de payload PIX EMV (Copia e Cola) e QR Code.
Implementação completa do padrão BACEN para pagamentos PIX.
"""

import qrcode
import io
import uuid
import re
from PIL import Image


# ─────────────────────────────────────────────
# FUNÇÕES AUXILIARES EMV
# ─────────────────────────────────────────────

def _crc16_ccitt(data: str) -> str:
    """
    Calcula o CRC16-CCITT (0xFFFF) exigido pelo padrão PIX EMV.
    Retorna string HEX em maiúsculas com 4 caracteres.
    """
    crc = 0xFFFF
    for byte in data.encode("utf-8"):
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc <<= 1
            crc &= 0xFFFF
    return format(crc, "04X")


def _emv_field(tag: str, value: str) -> str:
    """
    Monta um campo EMV no formato TAG + LENGTH (2 dígitos) + VALUE.
    Exemplo: tag='00', value='01' → '000201'
    """
    length = str(len(value)).zfill(2)
    return f"{tag}{length}{value}"


def _sanitize(text: str) -> str:
    """Remove caracteres especiais não permitidos no payload PIX."""
    return re.sub(r"[^A-Za-z0-9 @._-]", "", text)


# ─────────────────────────────────────────────
# GERAÇÃO DO PAYLOAD PIX (COPIA E COLA)
# ─────────────────────────────────────────────

def gerar_payload_pix(
    chave_pix: str,
    valor: float,
    txid: str,
    nome: str = "N",
    cidade: str = "C",
    descricao: str = "Queue Bot",
) -> str:
    """
    Gera o payload PIX EMV completo (Copia e Cola).

    Args:
        chave_pix:  Chave PIX do recebedor (CPF, CNPJ, email, telefone ou chave aleatória).
        valor:      Valor em reais (ex: 10.00).
        txid:       Identificador único da transação (max 25 chars, alfanumérico).
        nome:       Nome do recebedor — campo 59 (fixado como "N" por padrão).
        cidade:     Cidade do recebedor — campo 60 (fixado como "C" por padrão).
        descricao:  Descrição da cobrança (campo 02 do Merchant Account).

    Returns:
        String com o payload EMV pronto para exibição ou QR Code.
    """
    # Sanitiza entradas
    chave_pix = _sanitize(chave_pix)
    txid       = re.sub(r"[^A-Za-z0-9]", "", txid)[:25]
    nome       = _sanitize(nome)[:25]
    cidade     = _sanitize(cidade)[:15]
    descricao  = _sanitize(descricao)[:72]
    valor_fmt  = f"{valor:.2f}"

    # ── Merchant Account Information (campo 26) ──────────────────────────────
    gui        = _emv_field("00", "BR.GOV.BCB.PIX")          # 00 → GUI
    chave_f    = _emv_field("01", chave_pix)                  # 01 → Chave PIX
    desc_f     = _emv_field("02", descricao)                  # 02 → Descrição
    merchant   = _emv_field("26", gui + chave_f + desc_f)     # Campo 26

    # ── Additional Data Field Template (campo 62) ────────────────────────────
    ref_label  = _emv_field("05", txid)                       # 05 → TXID/Ref
    additional = _emv_field("62", ref_label)                  # Campo 62

    # ── Payload sem CRC ──────────────────────────────────────────────────────
    payload = (
        _emv_field("00", "01")          # Payload Format Indicator
        + _emv_field("01", "12")        # Point of Initiation Method (12 = dinâmico; use 11 p/ estático)
        + merchant                       # Merchant Account Information
        + _emv_field("52", "0000")      # Merchant Category Code
        + _emv_field("53", "986")       # Transaction Currency (986 = BRL)
        + _emv_field("54", valor_fmt)   # Transaction Amount
        + _emv_field("58", "BR")        # Country Code
        + _emv_field("59", nome)        # Merchant Name
        + _emv_field("60", cidade)      # Merchant City
        + additional                     # Additional Data
        + "6304"                         # CRC16 tag + length (placeholder)
    )

    # ── Calcula e anexa CRC ──────────────────────────────────────────────────
    crc     = _crc16_ccitt(payload)
    payload = payload + crc

    return payload


# ─────────────────────────────────────────────
# GERAÇÃO DO QR CODE (PNG em bytes)
# ─────────────────────────────────────────────

def gerar_qrcode_bytes(payload: str) -> bytes:
    """
    Gera o QR Code PIX a partir do payload EMV e retorna como bytes PNG.

    Args:
        payload: String do payload PIX (copia e cola).

    Returns:
        Bytes da imagem PNG do QR Code.
    """
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(payload)
    qr.make(fit=True)

    img: Image.Image = qr.make_image(fill_color="#1a1a2e", back_color="#ffffff")

    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer.read()


# ─────────────────────────────────────────────
# GERAÇÃO DO TXID ÚNICO
# ─────────────────────────────────────────────

def gerar_txid() -> str:
    """
    Gera um TXID único e válido para identificar a transação PIX.
    Formato: alfanumérico, sem hífens, máx 25 chars.
    """
    return uuid.uuid4().hex[:25].upper()
