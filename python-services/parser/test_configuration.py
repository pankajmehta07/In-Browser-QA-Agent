"""Stored test settings, independent of action-schema and execution versions."""

import json
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator


class TestConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    target_url: str | None = Field(default=None, max_length=4096)
    use_saved_session: bool = False
    category: str = Field(default="Manual", min_length=1, max_length=200)
    requirement_id: str | None = Field(default=None, max_length=1000)
    expected_outcome: str | None = Field(default=None, max_length=10000)
    variables: dict[str, str] = Field(default_factory=dict, max_length=100)
    generation_metadata: dict[str, JsonValue] = Field(default_factory=dict, max_length=100)
    source_metadata: dict[str, JsonValue] = Field(default_factory=dict, max_length=100)

    @field_validator("target_url")
    @classmethod
    def http_target(cls, value):
        if value is None:
            return value
        if not value or value != value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Target must be an absolute HTTP(S) URL without credentials")
        try:
            parsed = urlsplit(value)
            port = parsed.port
            valid = (parsed.scheme in {"http", "https"} and parsed.hostname
                     and parsed.username is None and parsed.password is None
                     and "\\" not in parsed.netloc and " " not in parsed.netloc
                     and (port is None or port > 0))
        except ValueError as exc:
            raise ValueError("Invalid target URL") from exc
        if not valid:
            raise ValueError("Target must be an absolute HTTP(S) URL without credentials")
        return value

    @field_validator("category")
    @classmethod
    def nonblank_category(cls, value):
        if not value.strip():
            raise ValueError("Category must not be blank")
        return value

    @field_validator("variables", "generation_metadata", "source_metadata")
    @classmethod
    def bounded_data(cls, value):
        if any(not key.strip() or len(key) > 200 for key in value):
            raise ValueError("Configuration keys must be nonblank and at most 200 characters")
        if len(json.dumps(value, ensure_ascii=True, allow_nan=False)) > 32768:
            raise ValueError("Configuration data exceeds 32 KiB")
        return value
