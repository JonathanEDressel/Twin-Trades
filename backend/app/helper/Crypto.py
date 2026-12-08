"""Envelope encryption for user secrets stored in the database.

Layout
------
* Every user gets their own random 256-bit **data key** (DEK). It lives in
  ``users.dek_wrapped``, encrypted ("wrapped") by a **master key** (KEK).
* The KEK is either AWS KMS (``KMS_KEY_ID`` set: production) or a local key
  from ``BROKERAGE_ENCRYPTION_KEY`` (development). ``users.dek_kek_id`` says
  which KEK wrapped the DEK ("kms:<key id>" or "local:<version>"), so the
  master key can be rotated by re-wrapping DEKs (scripts/rotate_keys.py)
  without touching any field ciphertext.
* Each field is sealed with AES-256-GCM under the user's DEK, with associated
  data ``"{table}:{column}:{user_id}"``. Ciphertext copied to another user's
  row, or to another column, fails to decrypt.

Field ciphertext format: ``v1:`` + base64(12-byte nonce || ciphertext+tag).
Values without the prefix are the pre-1.3 format (master key, no associated
data); they are still readable so old rows keep working until
alembic revision c3d4e5f6a7b8 (or rotate_keys.py) re-encrypts them.
"""
from __future__ import annotations

import base64
import os
import threading
import time
from dataclasses import dataclass

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.helper.Config import settings

FIELD_PREFIX = "v1:"
_NONCE_BYTES = 12
_DEK_BYTES = 32

# Plaintext DEKs are cached briefly so a request (or a KMS-backed batch job)
# doesn't unwrap the same key over and over. Short TTL, bounded size.
_DEK_CACHE_TTL_SECONDS = 300
_DEK_CACHE_MAX = 1000


class CryptoError(Exception):
    """Ciphertext could not be decrypted (wrong key, wrong owner, tampered)."""


# ── Key ring (local master keys) ─────────────────────────────────────────────

def _parse_hex_key(value: str, name: str) -> bytes:
    try:
        key = bytes.fromhex(value.strip())
    except ValueError:
        raise ValueError(f"{name} must be hex") from None
    if len(key) != 32:
        raise ValueError(f"{name} must be exactly 32 bytes (64 hex characters)")
    return key


@dataclass(frozen=True)
class LocalKeyRing:
    current_version: int
    keys: dict[int, bytes]

    @classmethod
    def from_settings(cls) -> "LocalKeyRing":
        current = settings.BROKERAGE_ENCRYPTION_KEY_VERSION
        keys = {current: _parse_hex_key(settings.BROKERAGE_ENCRYPTION_KEY, "BROKERAGE_ENCRYPTION_KEY")}
        for item in filter(None, (p.strip() for p in settings.BROKERAGE_ENCRYPTION_RETIRED_KEYS.split(","))):
            version_text, _, hex_key = item.partition(":")
            version = int(version_text)
            if version == current:
                raise ValueError("A retired key can't reuse the current key version")
            keys[version] = _parse_hex_key(hex_key, f"retired key {version}")
        return cls(current_version=current, keys=keys)

    def key(self, version: int) -> bytes:
        try:
            return self.keys[version]
        except KeyError:
            raise CryptoError(f"Master key version {version} is not configured") from None


def key_ring() -> LocalKeyRing:
    return LocalKeyRing.from_settings()


# ── Low-level AES-GCM ────────────────────────────────────────────────────────

def _encrypt(key: bytes, plaintext: bytes, aad: bytes | None) -> bytes:
    nonce = os.urandom(_NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _decrypt(key: bytes, blob: bytes, aad: bytes | None) -> bytes:
    if len(blob) < _NONCE_BYTES + 16:
        raise CryptoError("Ciphertext is too short")
    try:
        return AESGCM(key).decrypt(blob[:_NONCE_BYTES], blob[_NONCE_BYTES:], aad)
    except Exception:
        raise CryptoError("Decryption failed") from None


# ── Keys split between the server and the user's phone ──────────────────────

DEVICE_KEY_BYTES = 32


def device_bound_key(dek: bytes, device_key: bytes, user_id: int, purpose: str) -> bytes:
    """A key that needs both the user's data key (server) and a key that only lives
    in their phone's keychain. Neither half alone opens what it seals, so a copy of
    the database plus the master key still can't read a device-bound secret."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    if len(dek) != _DEK_BYTES or len(device_key) != DEVICE_KEY_BYTES:
        raise CryptoError("Bad key length")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"twintrades-device-bound-v1",
                info=f"{purpose}:{user_id}".encode()).derive(dek + device_key)


# ── Field sealing ────────────────────────────────────────────────────────────

def field_aad(table: str, column: str, user_id: int) -> bytes:
    return f"{table}:{column}:{user_id}".encode()


def seal(dek: bytes, plaintext: str, table: str, column: str, user_id: int) -> str:
    blob = _encrypt(dek, plaintext.encode(), field_aad(table, column, user_id))
    return FIELD_PREFIX + base64.b64encode(blob).decode()


def unseal(dek: bytes, token: str, table: str, column: str, user_id: int) -> str:
    if not token.startswith(FIELD_PREFIX):
        raise CryptoError("Not a sealed field")
    try:
        blob = base64.b64decode(token[len(FIELD_PREFIX):], validate=True)
    except Exception:
        raise CryptoError("Malformed ciphertext") from None
    return _decrypt(dek, blob, field_aad(table, column, user_id)).decode()


def is_sealed(token: str | None) -> bool:
    return bool(token) and token.startswith(FIELD_PREFIX)


def legacy_decrypt(token: str) -> str:
    """Pre-1.3 format: master key version 1, no associated data."""
    ring = key_ring()
    version = 1 if 1 in ring.keys else ring.current_version
    try:
        blob = base64.b64decode(token, validate=True)
    except Exception:
        raise CryptoError("Malformed ciphertext") from None
    return _decrypt(ring.key(version), blob, None).decode()


def legacy_encrypt(plaintext: str) -> str:
    """Only for downgrading the 1.3 migration; never used for new data."""
    ring = key_ring()
    version = 1 if 1 in ring.keys else ring.current_version
    return base64.b64encode(_encrypt(ring.key(version), plaintext.encode(), None)).decode()


# ── Data keys ────────────────────────────────────────────────────────────────

def _dek_aad(user_id: int) -> bytes:
    return f"users:dek:{user_id}".encode()


def _kms_client():
    try:
        import boto3  # installed with aioboto3
    except ImportError as e:  # pragma: no cover - depends on deployment
        raise CryptoError("KMS_KEY_ID is set but boto3 is not installed") from e
    return boto3.client("kms", region_name=settings.AWS_REGION)


def current_kek_id() -> str:
    if settings.KMS_KEY_ID:
        return f"kms:{settings.KMS_KEY_ID}"
    return f"local:{key_ring().current_version}"


def new_dek() -> bytes:
    return os.urandom(_DEK_BYTES)


def wrap_dek(dek: bytes, user_id: int) -> tuple[str, str]:
    """Encrypt a DEK with the current master key. Returns (wrapped, kek_id)."""
    kek_id = current_kek_id()
    if kek_id.startswith("kms:"):
        resp = _kms_client().encrypt(
            KeyId=settings.KMS_KEY_ID,
            Plaintext=dek,
            EncryptionContext={"purpose": "user-dek", "user_id": str(user_id)},
        )
        return base64.b64encode(resp["CiphertextBlob"]).decode(), kek_id
    ring = key_ring()
    blob = _encrypt(ring.key(ring.current_version), dek, _dek_aad(user_id))
    return base64.b64encode(blob).decode(), kek_id


def unwrap_dek(wrapped: str, kek_id: str, user_id: int) -> bytes:
    cache_key = (user_id, kek_id, wrapped)
    cached = _dek_cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        blob = base64.b64decode(wrapped, validate=True)
    except Exception:
        raise CryptoError("Malformed wrapped key") from None
    kind, _, ref = kek_id.partition(":")
    if kind == "kms":
        try:
            resp = _kms_client().decrypt(
                KeyId=ref,
                CiphertextBlob=blob,
                EncryptionContext={"purpose": "user-dek", "user_id": str(user_id)},
            )
        except CryptoError:
            raise
        except Exception:
            raise CryptoError("KMS could not unwrap the data key") from None
        dek = resp["Plaintext"]
    elif kind == "local":
        dek = _decrypt(key_ring().key(int(ref)), blob, _dek_aad(user_id))
    else:
        raise CryptoError(f"Unknown master key id {kek_id!r}")
    if len(dek) != _DEK_BYTES:
        raise CryptoError("Data key has the wrong length")
    _dek_cache.put(cache_key, dek)
    return dek


class _DekCache:
    def __init__(self):
        self._lock = threading.Lock()
        self._items: dict[tuple, tuple[float, bytes]] = {}

    def get(self, key: tuple) -> bytes | None:
        with self._lock:
            hit = self._items.get(key)
            if hit is None:
                return None
            if hit[0] < time.monotonic():
                del self._items[key]
                return None
            return hit[1]

    def put(self, key: tuple, dek: bytes) -> None:
        with self._lock:
            if len(self._items) >= _DEK_CACHE_MAX:
                self._items.clear()
            self._items[key] = (time.monotonic() + _DEK_CACHE_TTL_SECONDS, dek)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


_dek_cache = _DekCache()


def clear_dek_cache() -> None:
    _dek_cache.clear()


def validate_configuration() -> None:
    """Fail fast at startup if the encryption keys are missing or malformed."""
    key_ring()
    if settings.KMS_KEY_ID:
        _kms_client()
