import pytest

from backend.active_scope import validate_external_active_scope


def approved(**changes):
    return {"authorized": True, "approved": True, "authorizedOrigin": "https://example.com",
            "allowedActions": ["form_validation"], **changes}


def test_external_active_scope_needs_exact_origin_and_final_approval():
    with pytest.raises(ValueError, match="exact website origin"):
        validate_external_active_scope("https://example.com/page", approved(authorizedOrigin="https://other.com"))
    with pytest.raises(ValueError, match="exact website origin"):
        validate_external_active_scope("https://example.com/page", approved(approved=False))


def test_button_scope_rejects_destructive_or_submit_controls():
    with pytest.raises(ValueError, match="harmless non-submit"):
        validate_external_active_scope("https://example.com/", approved(allowedActions=["button_click"], buttonName="Delete account", expectedText="Done"))
    scope = validate_external_active_scope("https://example.com/", approved(
        allowedActions=["button_click"], buttonName="Show details", expectedText="More information"))
    assert scope["buttonName"] == "Show details"


def test_sql_scope_requires_one_same_origin_read_only_get_parameter():
    with pytest.raises(ValueError, match="one named GET parameter"):
        validate_external_active_scope("https://example.com/", approved(
            allowedActions=["sql_injection"], sqlUrl="https://other.com/search?q=x", sqlParameter="q"))
    with pytest.raises(ValueError, match="read-only GET endpoint"):
        validate_external_active_scope("https://example.com/", approved(
            allowedActions=["sql_injection"], sqlUrl="https://example.com/delete?q=x", sqlParameter="q"))
    scope = validate_external_active_scope("https://example.com/", approved(
        allowedActions=["sql_injection"], sqlUrl="https://example.com/search?q=x", sqlParameter="q"))
    assert scope["sqlParameter"] == "q"
