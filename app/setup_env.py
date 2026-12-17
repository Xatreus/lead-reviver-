"""Create a private Compose configuration using only Python's standard library."""

import base64
import os
import secrets
from pathlib import Path


def create(target=Path(".env")):
    values = {
        "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "APP_DB_PASSWORD": secrets.token_urlsafe(32),
        "WORKSPACE_KEYS": "default:admin:" + secrets.token_urlsafe(32),
        "CREDENTIAL_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
    }
    data = Path(".env.example").read_text(encoding="utf-8")
    for key, value in values.items():
        data = data.replace(f"\n{key}=\n", f"\n{key}={value}\n")
    with os.fdopen(
        os.open(target, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w", encoding="utf-8"
    ) as dest:
        dest.write(data)


if __name__ == "__main__":
    try:
        create()
    except FileExistsError:
        raise SystemExit("Existing .env left unchanged. See README for upgrades.") from None
    print("Created .env. Copy only the token after default:admin: to unlock the dashboard.")
