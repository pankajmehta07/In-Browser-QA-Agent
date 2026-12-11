import base64
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _key(encoded):
    try:
        key = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("ENCRYPTION_KEY must be 32 random bytes encoded as base64.") from error
    if len(key) != 32:
        raise ValueError("ENCRYPTION_KEY must be 32 random bytes encoded as base64.")
    return key


def load_key(path, *, hosted=False):
    configured = os.getenv("ENCRYPTION_KEY")
    if configured:
        _key(configured)
        return configured
    if hosted:
        raise ValueError("ENCRYPTION_KEY is required for hosted storage.")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="ascii") as file:
            file.write(base64.b64encode(os.urandom(32)).decode("ascii"))
    except FileExistsError:
        pass
    value = path.read_text(encoding="ascii").strip()
    _key(value)
    return value


def seal(value, scope, encoded_key):
    iv = os.urandom(12)
    plaintext = json.dumps(value, separators=(",", ":")).encode("utf-8")
    encrypted = AESGCM(_key(encoded_key)).encrypt(iv, plaintext, scope.encode("utf-8"))
    return {
        "version": 1,
        "iv": base64.b64encode(iv).decode("ascii"),
        "tag": base64.b64encode(encrypted[-16:]).decode("ascii"),
        "data": base64.b64encode(encrypted[:-16]).decode("ascii"),
    }


def unseal(value, scope, encoded_key):
    try:
        iv = base64.b64decode(value["iv"], validate=True)
        tag = base64.b64decode(value["tag"], validate=True)
        data = base64.b64decode(value["data"], validate=True)
        plaintext = AESGCM(_key(encoded_key)).decrypt(iv, data + tag, scope.encode("utf-8"))
        return json.loads(plaintext)
    except (InvalidTag, KeyError, ValueError, TypeError) as error:
        raise ValueError("Could not decrypt this record for the requested scope.") from error
