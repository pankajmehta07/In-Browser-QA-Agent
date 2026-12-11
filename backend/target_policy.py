import asyncio
import ipaddress
import os
from urllib.parse import urlsplit

from backend.browser_runner import normalize_target_url


def is_private_address(address):
    return not ipaddress.ip_address(address).is_global


async def _resolve(hostname):
    try:
        return [str(ipaddress.ip_address(hostname))]
    except ValueError:
        addresses = await asyncio.get_running_loop().getaddrinfo(hostname, None)
        return list({item[4][0] for item in addresses})


async def assert_target_allowed(value, *, hosted=None, allowed_origins=None, resolver=None):
    target = normalize_target_url(value)
    if hosted is None:
        hosted = bool(os.getenv("OIDC_ISSUER"))
    if not hosted:
        return target
    parts = urlsplit(target)
    origin = f"{parts.scheme}://{parts.netloc}"
    if allowed_origins is None:
        allowed_origins = [item.strip() for item in os.getenv("ALLOWED_TARGET_ORIGINS", "").split(",")]
    if origin not in allowed_origins:
        raise ValueError("This website is not in the team's allowed target origins.")
    await assert_public_destination(target, resolver=resolver)
    return target


async def assert_public_destination(value, *, resolver=None):
    parts = urlsplit(normalize_target_url(value))
    addresses = await (resolver or _resolve)(parts.hostname)
    if not addresses or any(is_private_address(item) for item in addresses):
        raise ValueError("Private network destinations are blocked in hosted mode.")


async def protect_context(context, target_url, *, read_only=False, hosted=None, resolver=None, blocked=None):
    target = urlsplit(normalize_target_url(target_url))
    origin = (target.scheme, target.netloc)
    if hosted is None:
        hosted = bool(os.getenv("OIDC_ISSUER"))

    async def guard(route):
        request = route.request
        try:
            url = urlsplit(request.url)
            if url.scheme not in ("http", "https"):
                raise ValueError("Unsupported request protocol")
            if read_only and request.method not in ("GET", "HEAD", "OPTIONS"):
                raise ValueError("Read-only scan cannot submit data")
            if request.is_navigation_request() and (url.scheme, url.netloc) != origin:
                raise ValueError("Navigation leaves the target website")
            if hosted:
                await assert_public_destination(request.url, resolver=resolver)
            await route.continue_()
        except Exception as error:
            if blocked is not None and len(blocked) < 200:
                from backend.agent_contracts import public_url
                blocked.append({"url": public_url(request.url), "method": request.method,
                    "reason": str(error) if isinstance(error, ValueError) else "Destination validation unavailable"})
            await route.abort()

    await context.route("**/*", guard)
