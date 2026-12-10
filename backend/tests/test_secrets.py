import base64

import pytest

from backend.secrets import load_key, seal, unseal


def test_encrypted_payload_round_trip_is_scoped_to_one_record():
    key = base64.b64encode(bytes(range(32))).decode()
    value = {"password": "example", "nested": [1, True]}
    encrypted = seal(value, "local:job:123", key)
    assert encrypted["version"] == 1
    assert set(encrypted) == {"version", "iv", "tag", "data"}
    assert "example" not in str(encrypted)
    assert unseal(encrypted, "local:job:123", key) == value
    with pytest.raises(ValueError, match="decrypt"):
        unseal(encrypted, "other:job:123", key)


def test_key_must_be_32_bytes():
    with pytest.raises(ValueError, match="32 random bytes"):
        seal({"ok": True}, "local:job:123", base64.b64encode(b"short").decode())


def test_local_key_is_persistent_and_hosted_mode_requires_explicit_key(tmp_path, monkeypatch):
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    path = tmp_path / "encryption.key"
    first = load_key(path, hosted=False)
    assert first == load_key(path, hosted=False)
    assert len(base64.b64decode(first)) == 32
    with pytest.raises(ValueError, match="required for hosted"):
        load_key(tmp_path / "missing.key", hosted=True)
