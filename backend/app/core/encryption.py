from __future__ import annotations

import base64
import os
from typing import Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.keywrap import aes_key_unwrap, aes_key_wrap

from app.core.config import Settings
from app.core.errors import CredentialError

ENVELOPE_PREFIX = "bw1"
_DEK_BYTES = 32
_NONCE_BYTES = 12


class KeyProvider(Protocol):
    """KMS abstraction: wraps/unwraps per-secret data encryption keys."""

    @property
    def key_id(self) -> str: ...

    def wrap_dek(self, dek: bytes) -> bytes: ...

    def unwrap_dek(self, wrapped_dek: bytes) -> bytes: ...


class LocalKeyProvider:
    """Development/single-node key provider backed by a 32-byte env master key."""

    def __init__(self, *, master_key_b64: str, key_id: str) -> None:
        self._master_key = base64.urlsafe_b64decode(master_key_b64.encode("ascii"))
        if len(self._master_key) != 32:
            raise ValueError("Master key must be 32 bytes")
        self._key_id = key_id

    @property
    def key_id(self) -> str:
        return self._key_id

    def wrap_dek(self, dek: bytes) -> bytes:
        return aes_key_wrap(self._master_key, dek)

    def unwrap_dek(self, wrapped_dek: bytes) -> bytes:
        return aes_key_unwrap(self._master_key, wrapped_dek)


class ExternalKmsKeyProvider:
    """Production KMS adapter.

    Inject a real KMS client (AWS KMS, GCP Cloud KMS, Vault Transit, etc.)
    implementing wrap/unwrap of a 32-byte data key. No cryptographic work is
    performed locally on the master key, which never enters application memory.
    """

    def __init__(self, *, key_id: str, client: KeyProvider) -> None:
        self._key_id = key_id
        self._client = client

    @property
    def key_id(self) -> str:
        return self._key_id

    def wrap_dek(self, dek: bytes) -> bytes:
        return self._client.wrap_dek(dek)

    def unwrap_dek(self, wrapped_dek: bytes) -> bytes:
        return self._client.unwrap_dek(wrapped_dek)


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _b64decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data.encode("ascii"))


def _aad(organization_id: str, connection_id: str, key_id: str) -> bytes:
    return f"buildwise:credential:v1:{organization_id}:{connection_id}:{key_id}".encode("utf-8")


def mask_secret(secret: str) -> str:
    """Return a constant-width hint that never reveals the secret or its length."""
    if len(secret) <= 8:
        return "•" * 12
    tail = secret[-4:]
    return ("•" * 8) + tail


class EncryptionService:
    """Envelope encryption for provider credentials with tenant-bound AAD."""

    def __init__(self, key_provider: KeyProvider, previous_providers: list[KeyProvider] | None = None
                 ) -> None:
        self._providers: dict[str, KeyProvider] = {key_provider.key_id: key_provider}
        for provider in previous_providers or []:
            self._providers[provider.key_id] = provider

    @classmethod
    def from_settings(cls, settings: Settings) -> EncryptionService:
        if settings.kms_provider == "external":
            raise ValueError(
                "External KMS requires injecting a KeyProvider via EncryptionService(ExternalKmsKeyProvider(...))"
            )
        return cls(LocalKeyProvider(
            master_key_b64=settings.encryption_key or _b64encode(os.urandom(32)),
            key_id=settings.encryption_key_id,
        ))

    @property
    def active_key_id(self) -> str:
        return next(iter(self._providers))

    def encrypt_secret(self, plaintext: str, *, organization_id: str, connection_id: str) -> str:
        if not plaintext:
            raise ValueError("Cannot encrypt an empty credential")
        provider = self._providers[self.active_key_id]
        dek = os.urandom(_DEK_BYTES)
        nonce = os.urandom(_NONCE_BYTES)
        wrapped_dek = provider.wrap_dek(dek)
        ciphertext = AESGCM(dek).encrypt(
            nonce,
            plaintext.encode("utf-8"),
            _aad(organization_id, connection_id, provider.key_id),
        )
        return ":".join([
            ENVELOPE_PREFIX,
            provider.key_id,
            _b64encode(wrapped_dek),
            _b64encode(nonce),
            _b64encode(ciphertext),
        ])

    def decrypt_secret(
        self, envelope: str, *, organization_id: str, connection_id: str
    ) -> str:
        parts = envelope.split(":")
        if len(parts) != 5 or parts[0] != ENVELOPE_PREFIX:
            raise CredentialError("Stored credential envelope is malformed")
        _, key_id, wrapped_dek_b64, nonce_b64, ciphertext_b64 = parts
        provider = self._providers.get(key_id)
        if provider is None:
            raise CredentialError("Credential encryption key is unavailable")
        try:
            dek = provider.unwrap_dek(_b64decode(wrapped_dek_b64))
            plaintext = AESGCM(dek).decrypt(
                _b64decode(nonce_b64),
                _b64decode(ciphertext_b64),
                _aad(organization_id, connection_id, key_id),
            )
        except Exception as exc:  # noqa: BLE001 - cover InvalidTag, keywrap, base64 and decoding failures
            raise CredentialError("Stored credential could not be decrypted") from exc
        return plaintext.decode("utf-8")

    def rotate_secret(
        self, envelope: str, *, organization_id: str, connection_id: str
    ) -> str:
        plaintext = self.decrypt_secret(
            envelope, organization_id=organization_id, connection_id=connection_id
        )
        return self.encrypt_secret(
            plaintext, organization_id=organization_id, connection_id=connection_id
        )
