"""Serviço de pareamento e emissão de tokens para o LiveKit."""
import argparse
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from pathlib import Path
from time import time

from aiohttp import ClientError, ClientTimeout, web
from livekit import api
from livekit.protocol.models import ParticipantInfo, TrackSource

from vms.access import issue_token

INVITE_SECONDS = 300
NO_EXPIRATION = -1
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
        CREATE TABLE IF NOT EXISTS mosaics (
            name TEXT PRIMARY KEY, configuration TEXT NOT NULL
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

    @routes.get("/health")
    async def health(request):
        return web.Response(text="OK")

    @routes.get("/status")
    async def status(request):
        require_admin(request)
        try:
            async with api.LiveKitAPI(livekit_url, key, secret, timeout=ClientTimeout(total=3)) as livekit:
                response = await livekit.room.list_participants(api.ListParticipantsRequest(room=room))
            participants = [participant for participant in response.participants
                            if participant.state == ParticipantInfo.ACTIVE
                            and not participant.identity.startswith("preview-")]
        except api.TwirpError as exc:
            if exc.code != api.TwirpErrorCode.NOT_FOUND:
                raise web.HTTPBadGateway(text="Não foi possível consultar a sala no LiveKit.") from exc
            participants = []
        except (ClientError, TimeoutError, ValueError) as exc:
            raise web.HTTPBadGateway(text="Não foi possível consultar a sala no LiveKit.") from exc
        return web.json_response({
            "room": room,
            "sessions": len(participants),
            "screens": sum(track.source == TrackSource.SCREEN_SHARE and not track.muted
                           for participant in participants for track in participant.tracks),
            "authorized_devices": db.execute("SELECT COUNT(*) FROM devices").fetchone()[0],
        })

    @routes.post("/invites")
    async def invite(request):
        require_admin(request)
        name = await read_field(request, "name", 80)
        permanent = (await request.json()).get("permanent", False)
        if type(permanent) is not bool:
            raise web.HTTPBadRequest(text="Tipo de token inválido.")
        code = secrets.token_urlsafe(16)
        now = int(time())
        expires = NO_EXPIRATION if permanent else now + INVITE_SECONDS
        with db:
            db.execute("DELETE FROM invites WHERE expires <= ? AND expires != ?", (now, NO_EXPIRATION))
            db.execute("INSERT INTO invites VALUES (?, ?, ?)", (digest(code), name, expires))
        return web.json_response({"code": code})

    @routes.post("/pair")
    async def pair(request):
        code = await read_field(request, "code", 80)
        identity = "pc-" + secrets.token_hex(12)
        credential = secrets.token_urlsafe(32)
        with db:
            invite = db.execute(
                "DELETE FROM invites WHERE code = ? AND (expires > ? OR expires = ?) RETURNING name",
                (digest(code), int(time()), NO_EXPIRATION),
            ).fetchone()
            if invite is None:
                raise web.HTTPUnauthorized(text="Convite expirado ou já utilizado.")
            db.execute("INSERT INTO devices VALUES (?, ?, ?)", (identity, invite["name"], digest(credential)))
        return web.json_response({"credential": credential, "name": invite["name"]})

    def require_device(request):
        device = db.execute("SELECT * FROM devices WHERE credential = ?", (digest(bearer(request)),)).fetchone()
        if device is None:
            raise web.HTTPUnauthorized(text="Computador não autorizado. Solicite um novo convite.")
        return device

    @routes.post("/token")
    async def token(request):
        device = require_device(request)
        token = issue_token(device["id"], device["name"], room, "client", key, secret, TOKEN_SECONDS)
        return web.json_response({"url": livekit_url, "token": token})

    @routes.get("/mosaics")
    async def mosaics(request):
        require_device(request)
        rows = db.execute("SELECT name, configuration FROM mosaics ORDER BY name").fetchall()
        return web.json_response([{"name": row["name"], **json.loads(row["configuration"])} for row in rows])

    @routes.post("/mosaics")
    async def save_mosaic(request):
        require_admin(request)
        try:
            data = await request.json()
            name = data["name"].strip()
            rows, columns = data["layout"]
            channels = data["channels"]
            count = rows * columns
            if (not 1 <= len(name) <= 80 or (rows, columns) not in ((1, 1), (1, 2), (2, 2), (4, 4))
                    or type(rows) is not int or type(columns) is not int
                    or not isinstance(channels, list) or len(channels) != count
                    or any(source is not None and (not isinstance(source, str) or not 1 <= len(source) <= 128)
                           for source in channels)
                    or len(set(filter(None, channels))) != sum(source is not None for source in channels)):
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise web.HTTPBadRequest(text="Configuração de mosaico inválida.") from exc
        configuration = json.dumps({"layout": [rows, columns], "channels": channels})
        with db:
            db.execute("INSERT INTO mosaics VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET configuration=excluded.configuration",
                       (name, configuration))
        return web.json_response({})

    @routes.post("/viewer-token")
    async def viewer_token(request):
        device = require_device(request)
        identity = "viewer-" + secrets.token_hex(12)
        token = issue_token(identity, device["name"], room, "panel", key, secret, TOKEN_SECONDS)
        return web.json_response({"url": livekit_url, "token": token})

    @routes.post("/devices/{identity}/preview-token")
    async def preview_token(request):
        require_admin(request)
        device = db.execute("SELECT id FROM devices WHERE id = ?", (request.match_info["identity"],)).fetchone()
        if device is None:
            raise web.HTTPNotFound(text="Computador não autorizado.")
        token = issue_token("preview-" + secrets.token_hex(12), "Prévia do servidor",
                            room, "panel", key, secret, TOKEN_SECONDS)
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
