"""Controles desktop para convites e dispositivos autorizados."""
from urllib.parse import urlsplit

import aiohttp
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QApplication, QFormLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QWidget,
)
from qasync import asyncSlot


def service_url(value):
    url = urlsplit(value.strip())
    loopback = url.hostname in {"127.0.0.1", "localhost", "::1"}
    if (not url.hostname or url.username is not None or url.query or url.fragment
            or not (url.scheme == "https" or (url.scheme == "http" and loopback))):
        raise ValueError("Use HTTPS para o serviço de pareamento. HTTP é permitido no teste local.")
    return url.geturl().rstrip("/")


async def pairing_request(base, path, method="GET", credential="", **kwargs):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        headers = {"Authorization": f"Bearer {credential}"} if credential else {}
        async with session.request(
            method, service_url(base) + path, headers=headers, allow_redirects=False, **kwargs
        ) as response:
            if response.status == 401:
                raise ValueError(await response.text())
            if response.status != 200:
                raise ValueError(f"Serviço de pareamento retornou HTTP {response.status}.")
            return await response.json()


class PairingAdmin(QWidget):
    def __init__(self):
        super().__init__()
        settings = QSettings("Spuzzle", "VMS Desktop")
        self.endpoint = QLineEdit(settings.value("pairing/admin_url", "http://127.0.0.1:8090", type=str))
        self.endpoint.editingFinished.connect(
            lambda: settings.setValue("pairing/admin_url", self.endpoint.text().strip())
        )
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.name = QLineEdit()
        self.name.setMaxLength(80)
        self.devices = QListWidget()
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.generate = QPushButton("Gerar e copiar convite")
        self.refresh = QPushButton("Atualizar computadores")
        self.revoke = QPushButton("Revogar selecionado")
        self.generate.clicked.connect(self.invite)
        self.refresh.clicked.connect(self.refresh_devices)
        self.revoke.clicked.connect(self.revoke_device)
        form = QFormLayout(self)
        form.addRow("Serviço de pareamento", self.endpoint)
        form.addRow("Chave de administração", self.key)
        form.addRow("Nome do computador", self.name)
        form.addRow(self.generate)
        form.addRow(self.refresh)
        form.addRow("Computadores autorizados", self.devices)
        form.addRow(self.revoke)
        form.addRow(self.feedback)

    async def request(self, path, method="GET", **kwargs):
        return await pairing_request(self.endpoint.text(), path, method, self.key.text().strip(), **kwargs)

    async def load_devices(self):
        self.devices.clear()
        for device in await self.request("/devices"):
            item = QListWidgetItem(device["name"])
            item.setData(Qt.ItemDataRole.UserRole, device["id"])
            self.devices.addItem(item)

    @asyncSlot()
    async def invite(self):
        self.setEnabled(False)
        try:
            base = service_url(self.endpoint.text())
            result = await self.request("/invites", "POST", json={"name": self.name.text()})
            QApplication.clipboard().setText(f"{base}#{result['code']}")
            self.feedback.setText("Convite copiado. Ele vale por cinco minutos e pode ser usado uma vez.")
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            self.feedback.setText(f"Erro: {exc}")
        finally:
            self.setEnabled(True)

    @asyncSlot()
    async def refresh_devices(self):
        self.setEnabled(False)
        try:
            await self.load_devices()
            self.feedback.setText("Lista atualizada.")
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            self.feedback.setText(f"Erro: {exc}")
        finally:
            self.setEnabled(True)

    @asyncSlot()
    async def revoke_device(self):
        item = self.devices.currentItem()
        if item is None:
            self.feedback.setText("Selecione um computador para revogar.")
            return
        self.setEnabled(False)
        try:
            await self.request(f"/devices/{item.data(Qt.ItemDataRole.UserRole)}", "DELETE")
            self.devices.takeItem(self.devices.row(item))
            self.feedback.setText("Acesso revogado para novos tokens. Uma transmissão em andamento pode continuar.")
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            self.feedback.setText(f"Erro: {exc}")
        finally:
            self.setEnabled(True)


class PairingClient(QWidget):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("Spuzzle", "VMS Desktop")
        self.invitation = QLineEdit()
        self.invitation.setEchoMode(QLineEdit.EchoMode.Password)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        self.pair = QPushButton("Parear")
        self.pair.clicked.connect(self.pair_device)
        self.forget = QPushButton("Esquecer pareamento")
        self.forget.clicked.connect(self.forget_device)
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Convite da Central", self.invitation)
        form.addRow(self.pair, self.forget)
        form.addRow(self.feedback)
        self.update_status()

    def pairing(self):
        return self.settings.value("pairing/device", {})

    def update_status(self):
        pairing = self.pairing()
        self.forget.setEnabled(bool(pairing))
        self.feedback.setText(f"Pareado como {pairing['name']}." if pairing else "Cole o convite para entrar sem digitar token.")

    def forget_device(self):
        self.settings.remove("pairing/device")
        self.settings.sync()
        self.update_status()

    @asyncSlot()
    async def pair_device(self):
        self.setEnabled(False)
        try:
            base, separator, code = self.invitation.text().strip().partition("#")
            if not separator or not code:
                raise ValueError("Cole o convite completo copiado na Central.")
            base = service_url(base)
            result = await pairing_request(base, "/pair", "POST", json={"code": code})
            self.settings.setValue("pairing/device", {"service": base, **result})
            self.settings.sync()
            self.invitation.clear()
            self.update_status()
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            self.feedback.setText(f"Erro: {exc}")
        finally:
            self.setEnabled(True)
