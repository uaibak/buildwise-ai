from __future__ import annotations

import base64
import json
import os

import pytest

from app.core.encryption import EncryptionService, LocalKeyProvider, mask_secret
from app.core.errors import CredentialError
from app.core.logging import get_logger, redact_object, redact_text


@pytest.fixture
def service() -> EncryptionService:
    return EncryptionService(
        LocalKeyProvider(
            master_key_b64=base64.urlsafe_b64encode(os.urandom(32)).decode(),
            key_id="k1",
        )
    )


def test_encrypt_decrypt_roundtrip(service: EncryptionService):
    secret = "sk-proj-abcdefghijklmnopqrstuvwxyz123456"
    envelope = service.encrypt_secret(
        secret, organization_id="org-1", connection_id="conn-1"
    )
    assert secret not in envelope
    assert envelope.startswith("bw1:k1:")
    assert service.decrypt_secret(
        envelope, organization_id="org-1", connection_id="conn-1"
    ) == secret
    # Random nonce/DEK per encryption
    assert envelope != service.encrypt_secret(
        secret, organization_id="org-1", connection_id="conn-1"
    )


def test_aad_binds_tenant_and_connection(service: EncryptionService):
    envelope = service.encrypt_secret(
        "sk-secret-value-1234", organization_id="org-1", connection_id="conn-1"
    )
    with pytest.raises(CredentialError):
        service.decrypt_secret(
            envelope, organization_id="org-2", connection_id="conn-1"
        )
    with pytest.raises(CredentialError):
        service.decrypt_secret(
            envelope, organization_id="org-1", connection_id="conn-2"
        )


def test_key_rotation(service: EncryptionService):
    old_key = LocalKeyProvider(
        master_key_b64=base64.urlsafe_b64encode(os.urandom(32)).decode(), key_id="k0"
    )
    rotated = EncryptionService(
        LocalKeyProvider(
            master_key_b64=base64.urlsafe_b64encode(os.urandom(32)).decode(), key_id="k2"
        ),
        previous_providers=[old_key, service._providers["k1"]],
    )
    legacy = EncryptionService(old_key)
    ciphertext = legacy.encrypt_secret(
        "sk-legacy-secret", organization_id="org-1", connection_id="c1"
    )
    assert ":k0:" in ciphertext
    new_ciphertext = rotated.rotate_secret(
        ciphertext, organization_id="org-1", connection_id="c1"
    )
    assert ":k2:" in new_ciphertext
    assert rotated.decrypt_secret(
        new_ciphertext, organization_id="org-1", connection_id="c1"
    ) == "sk-legacy-secret"


def test_mask_secret_constant_width():
    assert mask_secret("sk-ant-api03-supersecret1234") == "•" * 8 + "1234"
    assert mask_secret("short") == "•" * 12
    assert len(mask_secret("a")) == len(mask_secret("sk-" + "x" * 100)) == 12


def test_redaction_of_secrets_and_keys():
    text = "Authorization: Bearer sk-ant-api03-abcdefgh12345 and api_key=sk-proj-xyz987654321"
    cleaned = redact_text(text)
    assert "sk-ant-" not in cleaned
    assert "sk-proj-" not in cleaned
    assert "Bearer" not in cleaned or "[REDACTED]" in cleaned

    payload = {
        "api_key": "sk-abcdefghijklmnop1234",
        "nested": {"authorization": "Bearer token123456", "safe": "Lahore"},
        "message": "key=superSecretValue123",
    }
    cleaned_obj = redact_object(payload)
    assert cleaned_obj["api_key"] == "[REDACTED]"
    assert cleaned_obj["nested"]["authorization"] == "[REDACTED]"
    assert cleaned_obj["nested"]["safe"] == "Lahore"
    assert "superSecretValue123" not in json.dumps(cleaned_obj)


def test_structlog_processor_redacts(caplog):
    logger = get_logger("test.redaction")
    with caplog.at_level("INFO"):
        logger.info("event", api_key="sk-ant-api03-secretvalue999", safe="PKR")
    captured = caplog.text
    assert "sk-ant-api03-secretvalue999" not in captured
    assert "[REDACTED]" in captured
