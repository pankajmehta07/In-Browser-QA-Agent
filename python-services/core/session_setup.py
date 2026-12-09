"""Explicit local-operator setup; never accepts plaintext secrets in arguments."""

import argparse
import asyncio
import getpass
import json
import sys

from cryptography.fernet import Fernet

from core.browser import launch_browser, close_browser, navigate_to
from core.target_sessions import SessionError, SessionSettings, canonical_origin
from stores.session_store import SessionStore


async def capture(settings, store, target, *, credential_reference=None,
                  username_field="Email", password_field="Password", submit="Login"):
    origin = settings.authorize(target)
    credentials = await store.load("credential", origin, reference=credential_reference) if credential_reference else None
    session = await launch_browser(headless=False, storage_state={"cookies": [], "origins": []}, allowed_origin=origin)
    try:
        if not await navigate_to(session.page, target, private=True):
            raise SessionError("The authorized login page could not be opened.")
        if credentials:
            await session.page.get_by_label(username_field, exact=True).fill(credentials["username"])
            await session.page.get_by_label(password_field, exact=True).fill(credentials["password"])
            await session.page.get_by_role("button", name=submit, exact=True).click()
            credentials = None
        await asyncio.to_thread(input, "Complete login in the browser. Press Enter to capture only when the intended account is ready: ")
        if canonical_origin(session.page.url) != origin:
            raise SessionError("The page left the authorized origin; no session was saved.")
        state = await session.page.context.storage_state()
        return await store.save("session", origin, state)
    finally:
        await close_browser(session)


async def run(args):
    if args.command == "keygen":
        print(Fernet.generate_key().decode())
        return
    if not args.authorized:
        raise SessionError("Confirm ownership or testing authorization with --authorized.")
    settings = SessionSettings.from_env()
    settings.authorize(args.target)
    store = SessionStore(settings)
    if args.command == "credential":
        if not sys.stdin.isatty():
            raise SessionError("Credential setup requires a private interactive terminal.")
        value = {"username": getpass.getpass("Username (hidden): "), "password": getpass.getpass("Password (hidden): ")}
        result = await store.save("credential", args.target, value)
    elif args.command == "capture":
        result = await capture(settings, store, args.target, credential_reference=args.credential_reference,
                               username_field=args.username_field, password_field=args.password_field, submit=args.submit)
    elif args.command == "status":
        result = await store.status(args.target)
    else:
        result = {"revoked": await store.revoke(args.target, args.reference)}
    print(json.dumps(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("keygen", help="Print a new key once for private secret-manager storage; do not commit or log it")
    for name in ("capture", "credential", "status", "revoke"):
        command = commands.add_parser(name)
        command.add_argument("target", help="Explicitly authorized target URL")
        command.add_argument("--authorized", action="store_true")
        if name == "capture":
            command.add_argument("--credential-reference")
            command.add_argument("--username-field", default="Email")
            command.add_argument("--password-field", default="Password")
            command.add_argument("--submit", default="Login")
        if name == "revoke":
            command.add_argument("--reference", required=True)
    try:
        asyncio.run(run(parser.parse_args()))
        return 0
    except SessionError as error:
        print(f"Authentication setup refused: {error}", file=sys.stderr)
        return 1
    except (Exception, KeyboardInterrupt):
        # Playwright and DB exception messages can echo fill values or SQL details.
        print("Authentication setup did not complete. Check authorization, encryption, migration, connectivity and the selected login controls. No automatic retry was performed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
