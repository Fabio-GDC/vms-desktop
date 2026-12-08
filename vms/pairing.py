"""Serviço de pareamento e emissão de tokens para o LiveKit."""
import argparse
import hashlib
import hmac
import os
import secrets
import sqlite3
from pathlib import Path
from time import time

from aiohttp import web

from vms.access import issue_token

INVITE_SECONDS = 300
TOKEN_SECONDS = 120


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def create_app(database, admin_key, livekit_url, key, secret, room):
    db = sqlite3.connect(database)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS invites (
            code TEXT PRIMARY KEY, name TEXT NOT NULL, expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, credential TEXT UNIQUE NOT NULL
        );
    """)
    routes = web.RouteTableDef()

    def bearer(request):
        return request.headers.get("Authorization", "").removeprefix("Bearer ")

    def require_admin(request):
        if not hmac.compare_digest(bearer(request).encode(), admin_key.encode()):
            raise web.HTTPUnauthorized(text="Chave de administração inválida.")

    async def read_field(request, field, limit):
        try:
            value = (await request.json())[field]
        except (KeyError, ValueError, TypeError) as exc:
            raise web.HTTPBadRequest(text="Dados inválidos.") from exc
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise web.HTTPBadRequest(text="Dados inválidos.")
        return value.strip()

    @routes.post("/invites")
    async def invite(request):
        require_admin(request)
        name = await read_field(request, "name", 80)
        code = secrets.token_urlsafe(16)
        now = int(time())
        with db:
            db.execute("DELETE FROM invites WHERE expires <= ?", (now,))
            db.execute("INSERT INTO invites VALUES (?, ?, ?)", (digest(code), name, now + INVITE_SECONDS))
        return web.json_response({"code": code})

    @routes.post("/pair")
    async def pair(request):
        code = await read_field(request, "code", 80)
        identity = "pc-" + secrets.token_hex(12)
        credential = secrets.token_urlsafe(32)
        with db:
            invite = db.execute(
                "DELETE FROM invites WHERE code = ? AND expires > ? RETURNING name",
                (digest(code), int(time())),
            ).fetchone()
            if invite is None:
                raise web.HTTPUnauthorized(text="Convite expirado ou já utilizado.")
            db.execute("INSERT INTO devices VALUES (?, ?, ?)", (identity, invite["name"], digest(credential)))
        return web.json_response({"credential": credential, "name": invite["name"]})

    @routes.post("/token")
    async def token(request):
        device = db.execute("SELECT * FROM devices WHERE credential = ?", (digest(bearer(request)),)).fetchone()
        if device is None:
            raise web.HTTPUnauthorized(text="Computador não autorizado. Solicite um novo convite.")
        token = issue_token(device["id"], device["name"], room, "client", key, secret, TOKEN_SECONDS)
        return web.json_response({"url": livekit_url, "token": token})

    @routes.get("/devices")
    async def devices(request):
        require_admin(request)
        rows = db.execute("SELECT id, name FROM devices ORDER BY name, id").fetchall()
        return web.json_response([dict(row) for row in rows])

    @routes.delete("/devices/{identity}")
    async def revoke(request):
        require_admin(request)
        with db:
            db.execute("DELETE FROM devices WHERE id = ?", (request.match_info["identity"],))
        return web.json_response({})

    async def close_database(app):
        db.close()

    app = web.Application(client_max_size=4096)
    app.add_routes(routes)
    app.on_cleanup.append(close_database)
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--database", type=Path, default=Path("pairing.sqlite3"))
    parser.add_argument("--livekit-url", required=True)
    parser.add_argument("--room", default="vms")
    args = parser.parse_args()
    admin = os.getenv("VMS_PAIRING_ADMIN", "")
    key = os.getenv("LIVEKIT_API_KEY", "")
    secret = os.getenv("LIVEKIT_API_SECRET", "")
    if len(admin) < 32 or not key or not secret:
        parser.error("Defina VMS_PAIRING_ADMIN (mínimo 32 caracteres), LIVEKIT_API_KEY e LIVEKIT_API_SECRET.")
    app = create_app(args.database, admin, args.livekit_url, key, secret, args.room)
    web.run_app(app, host=args.bind, port=args.port)


if __name__ == "__main__":
    main()
