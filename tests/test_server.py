from contextlib import ExitStack
from dataclasses import asdict, replace
from pathlib import Path
import shutil
import socket
import tempfile
import unittest
from unittest.mock import patch

from vms.firewall import rules
from vms.network import Network
from vms.pairing import load_profile
from vms.pairing_ui import pairing_request
from vms.server_runtime import ServerRuntime, check_ports


def free_profile():
    with ExitStack() as stack:
        def port(kind):
            sock = stack.enter_context(socket.socket(socket.AF_INET, kind))
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]
        return Network(pairing_port=port(socket.SOCK_STREAM), livekit_port=port(socket.SOCK_STREAM),
                       tcp_port=port(socket.SOCK_STREAM), udp_port=port(socket.SOCK_DGRAM))


class ProfileTests(unittest.TestCase):
    def test_legacy_and_custom_ports(self):
        legacy = dict(mode="lan", host="10.1.2.3", tcp_port=7881, udp_port=7882, https_port=443)
        profile = Network.parse(legacy)
        self.assertEqual((profile.livekit_port, profile.pairing_port), (7880, 8090))
        changed = Network.parse(dict(**legacy, livekit_port=17770, pairing_port=18880,
                                     interface_ip="10.1.2.3"))
        files = changed.vm_files()
        self.assertIn("port: 17770\n", files["livekit.yaml"])
        self.assertIn('10.1.2.3/32', files["livekit.yaml"])
        self.assertIn("bind 10.1.2.3", files["Caddyfile"])
        self.assertIn("reverse_proxy 127.0.0.1:17770", files["Caddyfile"])
        self.assertEqual(files["Caddyfile"].count("reverse_proxy 127.0.0.1:18880"), 2)
        self.assertEqual(changed.pairing_url, "https://10.1.2.3/vms")

    def test_port_validation(self):
        for values in (dict(pairing_port=7880), dict(livekit_port=7881), dict(pairing_port=True),
                       dict(livekit_port=65536), dict(livekit_port=0)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                Network.parse({**asdict(Network()), **values})
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen(1)
            with self.assertRaisesRegex(ValueError, "Pareamento interno"):
                check_ports(replace(free_profile(), pairing_port=occupied.getsockname()[1]))

    def test_firewall_scopes(self):
        programs = {"livekit-server": "livekit.exe", "caddy": "caddy.exe"}
        profile = Network("lan", "10.1.2.3", firewall=True, vpn_subnet="10.0.0.0/24")
        entries = rules(profile, programs)
        self.assertEqual([r["ports"] for r in entries], [[443], [7881], [7882]])
        self.assertTrue(all(r["remote"] == ["LocalSubnet", "10.0.0.0/24"] for r in entries))
        self.assertEqual(rules(replace(profile, firewall=False), programs), [])
        self.assertEqual(rules(replace(profile, mode="local"), programs), [])
        entries = rules(replace(profile, mode="internet", host="vm.example.com", http_port=8080), programs)
        self.assertEqual(entries[0]["ports"], [443, 8080])
        self.assertEqual(entries[0]["remote"], ["Any"])


@unittest.skipUnless(shutil.which("livekit-server"), "Requer LiveKit Server no PATH")
class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_change_and_rollback(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        runtime = ServerRuntime(Path(directory.name) / "test.sqlite3")
        self.addAsyncCleanup(runtime.close)
        first, second = free_profile(), free_profile()
        await runtime.apply(first)
        await runtime.apply(second)
        self.assertEqual(load_profile(runtime.database), second)
        livekit = runtime.processes["livekit-server"]
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen(1)
            with self.assertRaisesRegex(ValueError, "ocupada"):
                await runtime.apply(replace(second, pairing_port=occupied.getsockname()[1]))
            self.assertIs(runtime.processes["livekit-server"], livekit)
        with patch("vms.server_runtime.store_profile", side_effect=OSError("falha simulada")):
            with self.assertRaisesRegex(ValueError, "restaurada"):
                await runtime.apply(first)
        self.assertEqual(runtime.active, second)
        self.assertEqual(load_profile(runtime.database), second)
        status = await pairing_request(second.internal_pairing, "/status", credential=runtime.admin)
        self.assertEqual(status["sessions"], 0)
