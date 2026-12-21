import os
from argparse import Namespace
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from vms.desktop import ClientLogin


class LoginTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = QSettings(folder.name + "/client.ini", QSettings.Format.IniFormat)
        mock = self.enterContext(patch("vms.pairing_ui.QSettings", return_value=settings))
        mock.Status.NoError = QSettings.Status.NoError
        self.main = self.enterContext(patch("vms.desktop.ClientWindow"))
        self.login = ClientLogin(Namespace(), auto=False)
        self.addCleanup(self.login.close)

    async def test_failed_or_missing_code_blocks_main_window(self):
        self.login.endpoint.setText("http://127.0.0.1:18091")
        await self.login.pair_device()
        self.main.assert_not_called()
        self.login.invitation.setText("expired")
        with patch.object(self.login, "activate", AsyncMock(side_effect=ValueError("Expirado"))):
            await self.login.pair_device()
        self.main.assert_not_called()
        self.assertIn("Expirado", self.login.feedback.text())

    async def test_one_activation_video_failure_and_saved_retry(self):
        self.login.invitation.setText("http://127.0.0.1:18091#single-use")
        self.assertEqual(self.login.endpoint.text(), "http://127.0.0.1:18091")
        self.assertEqual(self.login.invitation.text(), "single-use")
        with (patch("vms.pairing_ui.device_keys.create_key", return_value="test-public"),
              patch("vms.pairing_ui.device_keys.remove_key"),
              patch("vms.pairing_ui.pairing_request", return_value={"id": "test", "name": "PC"}) as pair,
              patch("vms.pairing_ui.verify_access", side_effect=[ValueError("Vídeo offline"), None]) as verify):
            await self.login.pair_device()
            self.main.assert_not_called()
            self.assertIn("Vídeo offline", self.login.feedback.text())
            self.assertFalse(self.login.invitation.text())
            await self.login.pair_device()
            pair.assert_awaited_once()
            self.assertEqual(verify.await_count, 2)
            self.main.assert_called_once_with(self.login.args, self.login.pairing())

    async def test_different_address_does_not_submit_stored_credentials(self):
        self.login.settings.setValue("pairing/device", {
            "service": "https://old.example.org/vms", "public_key": "test", "id": "x", "name": "PC"
        })
        self.login.endpoint.setText("https://new.example.org/vms")
        with patch("vms.pairing_ui.verify_access") as verify:
            await self.login.pair_device()
            verify.assert_not_awaited()
        self.main.assert_not_called()
