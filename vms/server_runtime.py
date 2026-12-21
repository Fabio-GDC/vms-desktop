"""Serviços pertencentes à janela local. Nunca encerra processos externos."""
import asyncio
from contextlib import closing
from dataclasses import asdict
import os
from pathlib import Path
import secrets
import shutil
import socket
import sqlite3
import subprocess
import tempfile
from time import monotonic

import aiohttp
from aiohttp import web

from vms import firewall
from vms.network import Network
from vms.pairing import create_app, load_profile, store_profile


def listeners(profile):
    yield "LiveKit interno", "127.0.0.1", profile.livekit_port, "TCP"
    yield "Pareamento interno", "127.0.0.1", profile.pairing_port, "TCP"
    yield "Mídia", "0.0.0.0", profile.tcp_port, "TCP"
    address = profile.interface_ip or "0.0.0.0"
    yield "Mídia", address, profile.udp_port, "UDP"
    if profile.mode != "local":
        yield "HTTPS", address, profile.https_port, "TCP"
        yield "HTTP/3", address, profile.https_port, "UDP"
    if profile.mode == "internet":
        yield "HTTP", "0.0.0.0", profile.http_port, "TCP"


def check_ports(profile, active=None):
    current = {(address, port, protocol) for _, address, port, protocol in listeners(active)} if active else set()
    problems = []
    for label, host, port, protocol in listeners(profile):
        if (host, port, protocol) in current or ("0.0.0.0", port, protocol) in current:
            continue
        kind = socket.SOCK_STREAM if protocol == "TCP" else socket.SOCK_DGRAM
        with socket.socket(socket.AF_INET, kind) as sock:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            elif protocol == "TCP":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, port))
                if protocol == "TCP":
                    sock.listen(1)
            except OSError:
                problems.append(f"{label} {port}/{protocol}")
    if problems:
        raise ValueError("Porta ocupada ou indisponível em " + ", ".join(problems) + ".")


def resolve_programs(profile):
    programs = {}
    for name in (["livekit-server"] if profile.mode == "local" else ["livekit-server", "caddy"]):
        program = shutil.which(name)
        if not program:
            raise ValueError(f"Instale {name} e inclua o executável no PATH do servidor.")
        programs[name] = str(Path(program).resolve())
    return programs


def terminate(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class ServerRuntime:
    def __init__(self, database):
        self.database = Path(database).resolve()
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.saved = load_profile(self.database)
        self.active = None
        self.admin = os.getenv("VMS_PAIRING_ADMIN") or secrets.token_urlsafe(36)
        self.key = os.getenv("LIVEKIT_API_KEY") or "vms" + secrets.token_hex(12)
        self.secret = os.getenv("LIVEKIT_API_SECRET") or secrets.token_urlsafe(36)
        self.processes = {}
        self.runner = None
        self.directory = None
        self.lock = asyncio.Lock()

    def running(self, name):
        process = self.processes.get(name)
        return process is not None and process.poll() is None

    def launch(self, name, programs):
        env = os.environ.copy()
        for variable in ("VMS_PAIRING_ADMIN", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET",
                         "LIVEKIT_KEYS", "LIVEKIT_CONFIG", "UDP_PORT"):
            env.pop(variable, None)
        if name == "livekit-server":
            env["LIVEKIT_KEYS"] = f"{self.key}: {self.secret}"
            args = ["--config", "livekit.yaml"]
        else:
            args = ["run", "--config", "Caddyfile"]
        self.processes[name] = subprocess.Popen(
            [programs[name], *args], cwd=self.directory.name, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    async def wait_ready(self, profile, name):
        deadline = monotonic() + 15
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=1)) as session:
            while self.running(name) and monotonic() < deadline:
                try:
                    if name == "caddy":
                        host = profile.interface_ip or "127.0.0.1"
                        _, writer = await asyncio.wait_for(asyncio.open_connection(host, profile.https_port), 1)
                        writer.close()
                        await writer.wait_closed()
                        return
                    url = f"http://127.0.0.1:{profile.livekit_port}/"
                    async with session.get(url, allow_redirects=False) as response:
                        if response.status == 200 and (await response.text()).strip() == "OK":
                            return
                except (OSError, TimeoutError, aiohttp.ClientError):
                    pass
                await asyncio.sleep(.15)
        raise ValueError(f"{name} não iniciou. Confira as portas, a interface e as permissões.")

    async def start(self, profile, programs):
        self.directory = tempfile.TemporaryDirectory(prefix="spuzzle-")
        for name, data in profile.vm_files().items():
            (Path(self.directory.name) / name).write_text(data, encoding="utf-8")
        self.launch("livekit-server", programs)
        await self.wait_ready(profile, "livekit-server")
        app = create_app(self.database, self.admin, profile.internal_video, self.key, self.secret,
                         "vms", managed_profile=profile)
        self.runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", profile.pairing_port).start()
        if profile.mode != "local":
            self.launch("caddy", programs)
            await self.wait_ready(profile, "caddy")
        self.active = profile

    async def stop(self):
        self.active = None
        for process in reversed(self.processes.values()):
            await asyncio.to_thread(terminate, process)
        self.processes.clear()
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
        if self.directory:
            self.directory.cleanup()
            self.directory = None

    async def close(self):
        async with self.lock:
            await self.stop()

    async def apply(self, profile):
        async with self.lock:
            profile = Network.parse(asdict(profile))
            if len(self.admin) < 32:
                raise ValueError("A chave administrativa precisa de pelo menos 32 caracteres.")
            if profile.mode != "local" and (self.key == "devkey" or len(self.secret) < 32):
                raise ValueError("Use credenciais próprias do LiveKit na VM.")
            programs = resolve_programs(profile)
            previous = self.active
            check_ports(profile, previous)
            change_rules = profile.firewall or self.saved.firewall
            if change_rules:
                firewall.check_permission()
            await self.stop()
            rules_attempted = False
            try:
                await self.start(profile, programs)
                if change_rules:
                    rules_attempted = True
                    await asyncio.to_thread(firewall.configure, self.database, profile, programs)
                with closing(sqlite3.connect(self.database)) as db:
                    store_profile(db, profile)
                self.saved = profile
            except Exception as exc:
                await self.stop()
                errors = []
                if rules_attempted:
                    try:
                        old = resolve_programs(self.saved) if self.saved.firewall else {}
                        await asyncio.to_thread(firewall.configure, self.database, self.saved, old)
                    except Exception as error:
                        errors.append(f"Confira o firewall. {error}")
                if previous:
                    try:
                        await self.start(previous, resolve_programs(previous))
                        errors.append("Configuração anterior restaurada.")
                    except Exception as error:
                        await self.stop()
                        errors.append(f"Falha ao restaurar os serviços. {error}")
                raise ValueError(" ".join([str(exc), *errors])) from exc
