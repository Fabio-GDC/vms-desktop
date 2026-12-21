"""Serviço de pareamento e emissão de tokens para o LiveKit."""
import argparse
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from collections import OrderedDict
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from time import monotonic, time

from aiohttp import ClientError, ClientTimeout, web
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from livekit import api
from livekit.protocol.models import ParticipantInfo, TrackSource

from vms.access import issue_token
from vms.network import Network

INVITE_SECONDS = 300
NO_EXPIRATION = -1
TOKEN_SECONDS = 120
KEY_PREFIX = "ed25519:"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def load_profile(database):
    with closing(sqlite3.connect(database)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS network (id INTEGER PRIMARY KEY CHECK(id=1), profile TEXT NOT NULL)")
        stored = db.execute("SELECT profile FROM network WHERE id=1").fetchone()
    return Network.parse(json.loads(stored[0])) if stored else Network()


def store_profile(db, profile):
    with db:
        db.execute("INSERT OR REPLACE INTO network VALUES (1, ?)", (json.dumps(asdict(profile)),))


def create_app(database, admin_key, livekit_url, key, secret, room, *, managed_profile=None):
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
        CREATE TABLE IF NOT EXISTS network (
            id INTEGER PRIMARY KEY CHECK(id=1), profile TEXT NOT NULL
        );
    """)
    stored = db.execute("SELECT profile FROM network WHERE id=1").fetchone()
    network = managed_profile or (Network.parse(json.loads(stored[0])) if stored else Network())
    development = key == "devkey" or len(secret) < 32
    if network.mode != "local" and development:
        db.close()
        raise ValueError("O perfil de rede exige credenciais próprias do LiveKit.")
    challenges = OrderedDict()
    routes = web.RouteTableDef()

    def bearer(request):
        return request.headers.get("Authorization", "").removeprefix("Bearer ")

    def require_admin(request):
        if not hmac.compare_digest(bearer(request).encode(), admin_key.encode()):
            raise web.HTTPUnauthorized(text="Chave de administração inválida.")

    async def read_field(request, field, limit):
        try:
            value = (await request.json())[field]
        except KeyError as exc:
            if field == "public_key":
                raise web.HTTPBadRequest(text="Atualize o cliente para a ativação por máquina.") from exc
            raise web.HTTPBadRequest(text="Dados inválidos.") from exc
        except (ValueError, TypeError) as exc:
            raise web.HTTPBadRequest(text="Dados inválidos.") from exc
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise web.HTTPBadRequest(text="Dados inválidos.")
        return value.strip()

    @routes.get("/health")
    async def health(request):
        return web.Response(text="OK")

    @routes.get("/network")
    async def read_network(request):
        require_admin(request)
        return web.json_response(asdict(network))

    @routes.put("/network")
    async def update_network(request):
        nonlocal network
        require_admin(request)
        if managed_profile is not None:
            raise web.HTTPConflict(text="Aplique as alterações na aba Rede da própria VM.")
        try:
            profile = Network.parse(await request.json())
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc
        if profile.mode != "local" and development:
            raise web.HTTPBadRequest(text="Use chave própria e segredo LiveKit de pelo menos 32 caracteres na VM.")
        store_profile(db, profile)
        network = profile
        return web.json_response(asdict(network))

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
            "authorized_devices": db.execute("SELECT COUNT(*) FROM devices WHERE credential LIKE 'ed25519:%'").fetchone()[0],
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
        return web.json_response({"code": code, "service": network.pairing_url})

    @routes.post("/pair")
    async def pair(request):
        code = await read_field(request, "code", 80)
        public = await read_field(request, "public_key", 64)
        try:
            public = bytes.fromhex(public)
            Ed25519PublicKey.from_public_bytes(public)
        except ValueError as exc:
            raise web.HTTPBadRequest(text="Chave da máquina inválida.") from exc
        identity = "pc-" + secrets.token_hex(12)
        credential = KEY_PREFIX + public.hex()
        with db:
            invite = db.execute(
                "DELETE FROM invites WHERE code = ? AND (expires > ? OR expires = ?) RETURNING name",
                (digest(code), int(time()), NO_EXPIRATION),
            ).fetchone()
            if invite is None:
                raise web.HTTPUnauthorized(text="Chave inválida, expirada ou já utilizada.")
            try:
                db.execute("INSERT INTO devices VALUES (?, ?, ?)", (identity, invite["name"], credential))
            except sqlite3.IntegrityError as exc:
                raise web.HTTPConflict(text="Máquina já registrada.") from exc
        return web.json_response({"id": identity, "name": invite["name"]})

    @routes.post("/challenge")
    async def challenge(request):
        identity = await read_field(request, "id", 80)
        row = db.execute("SELECT credential FROM devices WHERE id=?", (identity,)).fetchone()
        if not row or not row[0].startswith(KEY_PREFIX):
            raise web.HTTPUnauthorized(text="Acesso revogado ou antigo. Ative uma nova chave.")
        now = monotonic()
        while challenges and (len(challenges) >= 4096 or next(iter(challenges.values()))[1] <= now):
            challenges.popitem(last=False)
        nonce = secrets.token_hex(32)
        challenges[nonce] = (identity, now + 30)
        return web.json_response({"nonce": nonce})

    def require_device(request):
        nonce = request.headers.get("X-VMS-Nonce", "")
        identity, expiry = challenges.pop(nonce, (None, 0))
        if expiry <= monotonic():
            raise web.HTTPUnauthorized(text="Autenticação expirada. Tente novamente.")
        device = db.execute("SELECT * FROM devices WHERE id=?", (identity,)).fetchone()
        if not device or not device["credential"].startswith(KEY_PREFIX):
            raise web.HTTPUnauthorized(text="Computador não autorizado. Ative uma nova chave.")
        try:
            public = bytes.fromhex(device["credential"].removeprefix(KEY_PREFIX))
            signature = bytes.fromhex(request.headers.get("X-VMS-Signature", ""))
            message = f"VMS1 {nonce} {request.method} {request.path}".encode()
            Ed25519PublicKey.from_public_bytes(public).verify(signature, message)
        except (InvalidSignature, ValueError) as exc:
            raise web.HTTPUnauthorized(text="A chave não corresponde a esta máquina.") from exc
        return device

    @routes.post("/token")
    async def token(request):
        device = require_device(request)
        token = issue_token(device["id"], device["name"], room, "client", key, secret, TOKEN_SECONDS)
        return web.json_response({"url": network.video_url or livekit_url, "token": token})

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
        return web.json_response({"url": network.video_url or livekit_url, "token": token})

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
        rows = db.execute("SELECT id, name, credential LIKE 'ed25519:%' AS bound FROM devices ORDER BY name, id").fetchall()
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
    parser.add_argument("--port", type=int)
    parser.add_argument("--database", type=Path, default=Path("pairing.sqlite3"))
    parser.add_argument("--livekit-url")
    parser.add_argument("--room", default="vms")
    args = parser.parse_args()
    admin = os.getenv("VMS_PAIRING_ADMIN", "")
    key = os.getenv("LIVEKIT_API_KEY", "")
    secret = os.getenv("LIVEKIT_API_SECRET", "")
    if len(admin) < 32 or not key or not secret:
        parser.error("Defina VMS_PAIRING_ADMIN (mínimo 32 caracteres), LIVEKIT_API_KEY e LIVEKIT_API_SECRET.")
    profile = load_profile(args.database)
    app = create_app(args.database, admin, args.livekit_url or profile.internal_video, key, secret, args.room)
    web.run_app(app, host=args.bind, port=args.port if args.port is not None else profile.pairing_port)


if __name__ == "__main__":
    main()
