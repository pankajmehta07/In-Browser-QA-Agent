import pytest


@pytest.fixture
def hosted_env(monkeypatch):
    values = {
        "OIDC_ISSUER": "https://issuer.example",
        "OIDC_SESSION_SECRET": "test-session-secret-with-at-least-32-chars",
        "OIDC_CLIENT_ID": "client",
        "OIDC_CLIENT_SECRET": "client-secret",
        "OIDC_OWNER_EMAIL": "owner@example.com",
        "APP_ORIGIN": "https://app.example",
        "API_BASE_URL": "https://api.example",
        "ENCRYPTION_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
