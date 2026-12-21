import asyncio
from dataclasses import asdict
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from vms import device_keys
from vms.network import Network, service_url
from vms.pairing import create_app, digest
from vms.pairing_ui import device_request


class PairingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "test.sqlite3"
        self.admin = {"Authorization": "Bearer " + "a" * 40}
        await self.start()

    async def start(self, key="test-key"):
        app = create_app(self.db, "a" * 40, "ws://127.0.0.1:7880", key, "s" * 40, "test")
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def invite(self, permanent=False):
        response = await self.client.post("/invites", headers=self.admin,
                                          json={"name": "PC-01", "permanent": permanent})
        self.assertEqual(response.status, 200)
        return await response.json()

    async def activate(self, code, public):
        return await self.client.post("/pair", json={"code": code, "public_key": public})

    async def proof(self, identity, key, path="/token"):
        response = await self.client.post("/challenge", json={"id": identity})
        nonce = (await response.json())["nonce"]
        signature = key.sign(f"VMS1 {nonce} POST {path}".encode()).hex()
        return {"X-VMS-Nonce": nonce, "X-VMS-Signature": signature}

    async def test_one_activation_even_when_simultaneous(self):
        for permanent in (True, False):
            code = (await self.invite(permanent))["code"]
            keys = [Ed25519PrivateKey.generate() for _ in range(2)]
            results = await asyncio.gather(*(
                self.activate(code, key.public_key().public_bytes_raw().hex()) for key in keys))
            self.assertEqual(sorted(r.status for r in results), [200, 401])
            winner = 0 if results[0].status == 200 else 1
            identity = (await results[winner].json())["id"]
            bad = await self.proof(identity, keys[1-winner])
            self.assertEqual((await self.client.post("/token", headers=bad)).status, 401)
            good = await self.proof(identity, keys[winner])
            self.assertEqual((await self.client.post("/token", headers=good)).status, 200)
            self.assertEqual((await self.client.post("/token", headers=good)).status, 401)
            wrong_path = await self.proof(identity, keys[winner])
            self.assertEqual((await self.client.post("/viewer-token", headers=wrong_path)).status, 401)
            pending = await self.proof(identity, keys[winner])
            await self.client.delete("/devices/" + identity, headers=self.admin)
            self.assertEqual((await self.client.post("/token", headers=pending)).status, 401)

    async def test_expiration_and_validation(self):
        with patch("vms.pairing.time", return_value=100):
            code = (await self.invite())["code"]
            permanent = (await self.invite(True))["code"]
        key = Ed25519PrivateKey.generate()
        public = key.public_key().public_bytes_raw().hex()
        self.assertEqual((await self.activate(code, public)).status, 401)
        self.assertEqual((await self.activate(permanent, "invalid")).status, 400)
        result = await self.activate(permanent, public)
        identity = (await result.json())["id"]
        proof = await self.proof(identity, key)
        with patch("vms.pairing.monotonic", return_value=float("inf")):
            self.assertEqual((await self.client.post("/token", headers=proof)).status, 401)

    async def test_network_and_desktop_protocol(self):
        profile = Network("internet", "vms.example.org", 8443, 8881, 8882)
        for method in ("GET", "PUT"):
            resp = await self.client.request(method, "/network", json=asdict(profile))
            self.assertEqual(resp.status, 401)
        result = await self.client.put("/network", headers=self.admin, json=asdict(profile))
        self.assertEqual(result.status, 200)
        await self.client.close()
        await self.start()
        self.assertEqual(await (await self.client.get("/network", headers=self.admin)).json(), asdict(profile))
        invite = await self.invite()
        self.assertEqual(invite["service"], "https://vms.example.org:8443/vms")
        with patch("vms.device_keys.vault") as vault:
            public = device_keys.create_key()
            vault.return_value.get_password.return_value = vault.return_value.set_password.call_args.args[-1]
            device = await (await self.activate(invite["code"], public)).json()
            self.assertNotIn("credential", device)
            pairing = dict(device, public_key=public, service=str(self.client.make_url("/")))
            for path in ("/token", "/viewer-token"):
                result = await device_request(pairing, path, "POST")
                self.assertEqual(result["url"], "wss://vms.example.org:8443")
            self.assertEqual(await device_request(pairing, "/mosaics"), [])
            vault.return_value.get_password.return_value = None
            with self.assertRaises(ValueError):
                await device_request(pairing, "/token", "POST")

    async def test_legacy_credentials_and_dev_config(self):
        with sqlite3.connect(self.db) as db:
            db.execute("INSERT INTO devices VALUES ('pc-old', 'PC', ?)", (digest("old"),))
        db.close()
        for path in ("/token", "/viewer-token", "/mosaics"):
            method = "GET" if path == "/mosaics" else "POST"
            result = await self.client.request(method, path, headers={"Authorization": "Bearer old"})
            self.assertEqual(result.status, 401)
        await self.client.close()
        await self.start("devkey")
        response = await self.client.put("/network", headers=self.admin, json=asdict(Network("lan", "10.0.0.1")))
        self.assertEqual(response.status, 400)


class NetworkTests(unittest.TestCase):
    def test_invalid_configuration(self):
        for changes in ({"host": "127.0.0.1"}, {"host": "0.0.0.0"}, {"host": "host\n:443"},
                        {"host": "bad.example/path"}, {"host": "999.3.2.1"}, {"tcp_port": 443},
                        {"udp_port": 65536}, {"https_port": 0}, {"mode": "internet"}):
            data = asdict(Network("lan", "192.168.1.10"))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                Network.parse({**data, **changes})
        with self.assertRaises(ValueError):
            service_url("http://192.168.1.10:8090")

    def test_vm_templates(self):
        for mode, host in (("lan", "10.1.1.2"), ("internet", "video.example.com")):
            profile = Network.parse(asdict(Network(mode, host, 443, 7981, 7982)))
            self.assertEqual(profile.video_url, "wss://" + host)
            files = profile.vm_files()
            self.assertEqual("tls internal" in files["Caddyfile"], mode == "lan")
            self.assertNotIn("/invites", files["Caddyfile"])
            self.assertIn('bind_addresses: ["127.0.0.1"]', files["livekit.yaml"])
            self.assertIn("tcp_port: 7981", files["livekit.yaml"])
            self.assertIn("udp_port: 7982", files["livekit.yaml"])
