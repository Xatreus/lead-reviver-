"""Bearer authorization, bounded request handling and metadata-only logging."""

import hashlib
import logging
import os
import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime

from cryptography.fernet import Fernet
from fastapi import HTTPException, Request
from starlette.responses import JSONResponse

from app.models import AuditEvent

log = logging.getLogger("uvicorn.error")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
MAX_BODY = 2_100_000


@dataclass(frozen=True)
class Principal:
    workspace: str
    role: str
    actor: str


def policy(database_url):
    mode = os.getenv("APP_ENV", "local")
    if mode not in {"local", "production"}:
        raise RuntimeError("APP_ENV must be local or production.")
    production = mode == "production"
    hosts = {h.strip().lower() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()}
    keys = {}
    for entry in filter(None, os.getenv("WORKSPACE_KEYS", "").split(",")):
        if not re.fullmatch(
            r"[\w-]{1,64}:(admin|editor|viewer):[A-Za-z0-9_-]{32,128}", entry.strip(), re.ASCII
        ):
            raise RuntimeError(
                "Invalid WORKSPACE_KEYS entry. Use workspace:role:random_urlsafe_token."
            )
        workspace, role, token = entry.strip().split(":")
        digest = hashlib.sha256(token.encode()).hexdigest()
        if digest in keys:
            raise RuntimeError("Each access key must be unique.")
        keys[digest] = Principal(workspace, role, digest[:16])
    if "*" in hosts or (
        production
        and (not hosts or not keys or not database_url.startswith("postgresql+psycopg://"))
    ):
        raise RuntimeError(
            "Production requires PostgreSQL, explicit ALLOWED_HOSTS and WORKSPACE_KEYS."
        )
    if os.getenv("CREDENTIAL_KEY"):
        Fernet(os.environ["CREDENTIAL_KEY"].encode())
    return hosts or LOCAL_HOSTS, keys, production


def audit(db, user, action, resource_id=None):
    db.add(
        AuditEvent(
            workspace=user.workspace,
            actor=user.actor,
            action=action,
            resource_id=resource_id,
            created_at=datetime.now(UTC).isoformat(),
        )
    )


def admin(request: Request):
    if request.state.user.role != "admin":
        raise HTTPException(403, "Administrator access required.")
    return request.state.user


class Guard:
    def __init__(self, app):
        self.app = app
        self.windows = OrderedDict()

    def limited(self, key, limit):
        now = time.monotonic()
        start, count = self.windows.pop(key, (now, 0))
        if now - start >= 60:
            start, count = now, 0
        self.windows[key] = start, count + 1
        if len(self.windows) > 8192:
            self.windows.popitem(last=False)
        return count >= limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        hosts, keys, prod = request.app.state.policy
        start = time.monotonic()
        rid = secrets.token_hex(10)
        path = scope["path"]
        status = 500
        begun = False

        async def respond(msg):
            nonlocal status, begun
            if msg["type"] == "http.response.start":
                status = msg["status"]
                begun = True
                headers = {
                    "x-request-id": rid,
                    "x-content-type-options": "nosniff",
                    "referrer-policy": "no-referrer",
                    "cache-control": "no-store",
                    "x-frame-options": "DENY",
                    "permissions-policy": "camera=(), microphone=(), geolocation=()",
                }
                if prod or path not in {"/docs", "/docs/oauth2-redirect", "/redoc"}:
                    headers["content-security-policy"] = (
                        "default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
                        "base-uri 'none'; form-action 'self'; connect-src 'self'"
                    )
                if prod:
                    headers["strict-transport-security"] = "max-age=31536000"
                msg["headers"].extend((k.encode(), v.encode()) for k, v in headers.items())
            await send(msg)

        async def reject(code, detail, headers=None):
            await JSONResponse({"detail": detail}, status_code=code, headers=headers)(
                scope, receive, respond
            )

        try:
            peer = request.client.host if request.client else ""
            host = request.url.hostname
            if host not in hosts:
                return await reject(400, "Host not allowed.")
            if request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
                return await reject(403, "Use the workspace origin.")
            origin = request.headers.get("origin")
            if origin and origin != f"{request.url.scheme}://{request.headers['host']}":
                return await reject(403, "Origin not allowed.")
            if path.startswith("/api"):
                if keys:
                    auth = request.headers.get("authorization", "")
                    digest = hashlib.sha256(auth[7:].encode()).hexdigest()
                    user = keys.get(digest) if auth[:7].lower() == "bearer " else None
                    if not user:
                        if self.limited(("auth", peer), 20):
                            return await reject(
                                429, "Try again in one minute.", {"Retry-After": "60"}
                            )
                        return await reject(
                            401, "Enter a valid workspace key.", {"WWW-Authenticate": "Bearer"}
                        )
                elif peer in LOCAL_HOSTS and host in LOCAL_HOSTS:
                    user = Principal("default", "admin", "local")
                else:
                    return await reject(403, "Configure workspace keys for remote access.")
                request.state.user = user
                if request.method not in {"GET", "HEAD"} and user.role == "viewer":
                    return await reject(403, "Read-only access.")
                expensive = path.rstrip("/").endswith(
                    ("/draft", "/test", "/import", "/knowledge", "/search")
                )
                if self.limited((user.actor, "api"), 240) or (
                    expensive
                    and (request.method != "GET" or path.rstrip("/").endswith("/search"))
                    and self.limited((user.workspace, "model"), 20)
                ):
                    return await reject(429, "Try again in one minute.", {"Retry-After": "60"})
            if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                cap = MAX_BODY if path.rstrip("/") == "/api/leads/import" else 650_000
                size = request.headers.get("content-length", "0")
                if not size.isdecimal() or len(size) > 10 or int(size) > cap:
                    return await reject(413, "Request too large.")
                body = bytearray()
                async for part in request.stream():
                    if len(body) + len(part) > cap:
                        return await reject(413, "Request too large.")
                    body.extend(part)
                replay = [{"type": "http.request", "body": bytes(body), "more_body": False}]

                async def buffered():
                    return replay.pop() if replay else await receive()

                await self.app(scope, buffered, respond)
            else:
                await self.app(scope, receive, respond)
        except Exception as exc:
            log.error("request=%s error=%s", rid, type(exc).__name__)
            if not begun:
                await reject(500, "Unexpected server error. Refer to the request ID.")
        finally:
            route = getattr(scope.get("route"), "path", "-")
            log.info(
                "request=%s route=%s status=%d ms=%d",
                rid,
                route,
                status,
                (time.monotonic() - start) * 1000,
            )
