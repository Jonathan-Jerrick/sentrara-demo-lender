"""Conversation text at rest, AES-256-GCM.

Two keys are derived from LENDER_DATA_KEY: one seals text, one signs the
borrower cookie, so neither use can stand in for the other. Each sealed value is
bound to its borrower and row, so a ciphertext copied onto another row (or
another borrower) fails to open rather than showing someone else's words.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from functools import lru_cache

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from lender.config import get_settings


@lru_cache
def _key(purpose: str) -> bytes:
    raw = get_settings().data_key
    if not raw:
        raise RuntimeError("LENDER_DATA_KEY is not set")
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=f"lender-{purpose}".encode()
    ).derive(bytes.fromhex(raw))


def _binding(borrower_id: str, row_id: str) -> bytes:
    return f"{borrower_id}|{row_id}".encode()


def seal(text: str, borrower_id: str, row_id: str) -> tuple[str, str]:
    nonce = os.urandom(12)
    sealed = AESGCM(_key("data")).encrypt(nonce, text.encode(), _binding(borrower_id, row_id))
    return base64.b64encode(sealed).decode(), nonce.hex()


def open_sealed(ciphertext: str, nonce: str, borrower_id: str, row_id: str) -> str:
    plain = AESGCM(_key("data")).decrypt(
        bytes.fromhex(nonce), base64.b64decode(ciphertext), _binding(borrower_id, row_id)
    )
    return plain.decode()


def sign(value: str) -> str:
    mac = hmac.new(_key("cookie"), value.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def verify(value: str, signature: str) -> bool:
    # A forged cookie with non-ASCII text would make compare_digest raise.
    return signature.isascii() and hmac.compare_digest(sign(value), signature)


def pseudonym(value: str) -> str:
    """An address as a stable keyed hash, so rate limits never store a raw IP."""
    return sign(f"ip|{value}")[:22]
