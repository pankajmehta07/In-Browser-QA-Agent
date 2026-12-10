from authlib.integrations.starlette_client import OAuth


def can_access(role, method, path):
    if role == "owner":
        return True
    if role not in ("tester", "viewer"):
        return False
    if path.startswith(("/members", "/ai/check", "/schedules", "/secrets")):
        return False
    return role == "tester" or method in ("GET", "HEAD", "OPTIONS")


def create_oidc_client(issuer, client_id, client_secret):
    oauth = OAuth()
    oauth.register(
        name="identity",
        client_id=client_id,
        client_secret=client_secret,
        server_metadata_url=issuer.rstrip("/") + "/.well-known/openid-configuration",
        client_kwargs={"scope": "openid profile email"},
    )
    return oauth.identity


async def resolve_member(store, identity, owner_email):
    if not isinstance(identity, dict) or identity.get("email_verified") is not True:
        return None
    email = str(identity.get("email") or "").strip().lower()
    subject = str(identity.get("sub") or "").strip()
    if not email or not subject:
        return None
    pool = await store._pool()
    async with pool.acquire() as connection:
        async with connection.transaction():
            if email == owner_email.lower():
                await connection.execute(
                    """INSERT INTO members(team_id,subject,email,role) VALUES($1,$2,$3,'owner')
                    ON CONFLICT(team_id,subject) DO NOTHING""",
                    store.team_id, subject, email,
                )
            row = await connection.fetchrow(
                "SELECT subject,email,role FROM members WHERE team_id=$1 AND subject=$2",
                store.team_id, subject,
            )
            if row is None:
                row = await connection.fetchrow(
                    """UPDATE members SET subject=$2 WHERE team_id=$1 AND subject=$3 AND email=$4
                    RETURNING subject,email,role""",
                    store.team_id, subject, f"invite:{email}", email,
                )
            return dict(row) if row else None
