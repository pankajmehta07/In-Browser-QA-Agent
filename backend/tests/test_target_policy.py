import pytest

from backend.target_policy import assert_target_allowed, is_private_address


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.8", "172.16.1.2", "192.168.1.1", "169.254.169.254", "::1", "fd00::1", "::ffff:127.0.0.1"])
def test_private_addresses_are_blocked(address):
    assert is_private_address(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(address):
    assert not is_private_address(address)


@pytest.mark.asyncio
async def test_hosted_targets_require_allowlist_and_public_dns():
    async def public(_):
        return ["8.8.8.8"]

    async def private(_):
        return ["8.8.8.8", "127.0.0.1"]

    with pytest.raises(ValueError, match="allowed target origins"):
        await assert_target_allowed("https://example.com/", hosted=True, allowed_origins=["https://elsewhere.test"], resolver=public)
    with pytest.raises(ValueError, match="Private network"):
        await assert_target_allowed("https://example.com/", hosted=True, allowed_origins=["https://example.com"], resolver=private)
    assert await assert_target_allowed("https://example.com/path", hosted=True, allowed_origins=["https://example.com"], resolver=public) == "https://example.com/path"
