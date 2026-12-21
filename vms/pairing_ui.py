"""Controles desktop para convites e dispositivos autorizados."""
import asyncio
import os

import aiohttp
from livekit import rtc
from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QHBoxLayout, QVBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QWidget,
)
from qasync import asyncSlot

from vms import device_keys, theme as ui
from vms.network import service_url


def saved_pairing():
    return QSettings("Spuzzle", "VMS Desktop").value("pairing/device", {})


async def device_request(pairing, path, method="GET"):
    if not pairing or not pairing.get("public_key"):
        raise ValueError("Ative uma nova chave na aba Transmitir.")
    base = pairing["service"]
    result = await pairing_request(base, "/challenge", "POST", json={"id": pairing["id"]})
    if not isinstance(result, dict) or not isinstance(result.get("nonce"), str) or len(result["nonce"]) != 64:
        raise ValueError("O servidor não retornou um desafio válido.")
    nonce = result["nonce"]
    message = f"VMS1 {nonce} {method} {path}".encode()
    signature = await asyncio.to_thread(device_keys.sign, pairing["public_key"], message)
    return await pairing_request(base, path, method, headers={
        "X-VMS-Nonce": nonce, "X-VMS-Signature": signature,
    })


async def pairing_request(base, path, method="GET", credential="", **kwargs):
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        headers = {"Authorization": f"Bearer {credential}"} if credential else kwargs.pop("headers", {})
        async with session.request(
            method, service_url(base) + path, headers=headers, allow_redirects=False, **kwargs
        ) as response:
            if response.status in (400, 401, 409):
                raise ValueError(await response.text())
            if response.status != 200:
                raise ValueError(f"Serviço de pareamento retornou HTTP {response.status}.")
            return await response.json()


class PairingAdmin(QWidget):
    def __init__(self, mosaic_configuration=None):
        super().__init__()
        settings = QSettings("Spuzzle", "VMS Desktop")
        self.endpoint = QLineEdit(settings.value("pairing/admin_url", "http://127.0.0.1:8090", type=str))
        self.endpoint.editingFinished.connect(
            lambda: settings.setValue("pairing/admin_url", self.endpoint.text().strip())
        )
        self.key = QLineEdit()
        if mosaic_configuration is None:
            self.key.setText(os.getenv("VMS_PAIRING_ADMIN", ""))
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.name = QLineEdit()
        self.name.setMaxLength(80)
        self.mosaic_configuration = mosaic_configuration
        self.devices = QListWidget()
        self.feedback = ui.Message()
        self.token_type = QComboBox()
        self.token_type.addItem("Temporário (5 minutos)", False)
        self.token_type.addItem("Sem expiração", True)
        self.generate = QPushButton("Criar e copiar chave")
        self.code = ""
        self.copy_code = QPushButton("Copiar só o token")
        self.copy_code.setEnabled(False)
        self.copy_code.clicked.connect(self.copy_token)
        self.refresh = QPushButton("Atualizar")
        self.revoke = QPushButton("Revogar acesso")
        self.generate.clicked.connect(self.invite)
        self.refresh.clicked.connect(self.refresh_devices)
        self.revoke.clicked.connect(self.revoke_device)
        self.revoke.setEnabled(False)
        self.devices.currentItemChanged.connect(lambda item: self.revoke.setEnabled(item is not None))
        self.name.setPlaceholderText("Ex. Recepção")
        ui.button(self.generate, "key", "primary")
        ui.button(self.copy_code, "copy")
        ui.button(self.refresh, "refresh", "link")
        ui.button(self.revoke, None, "danger")
        main = QVBoxLayout(self)
        main.setContentsMargins(28, 26, 28, 24)
        main.setSpacing(16)
        main.addLayout(ui.row(ui.label("Acesso dos clientes", "title"), None, self.refresh))
        columns = QHBoxLayout()
        columns.setSpacing(16)
        create, box = ui.panel(spacing=11)
        box.addLayout(ui.row(ui.glyph("key"), ui.label("Nova ativação", "section"), None))
        box.addWidget(ui.label("Cada chave ativa um único computador para transmitir e visualizar.", wrap=True))
        box.addSpacing(6)
        ui.field(box, "Nome do computador", self.name)
        ui.field(box, "Prazo para ativar", self.token_type)
        box.addSpacing(5)
        box.addWidget(self.generate)
        box.addWidget(self.copy_code)
        box.addWidget(self.feedback)
        self.credentials, settings = ui.panel("plain", 0, 8)
        ui.field(settings, "Serviço de pareamento", self.endpoint)
        ui.field(settings, "Chave de administração", self.key)
        box.addWidget(self.credentials)
        if mosaic_configuration is not None:
            self.mosaic_name = QLineEdit()
            self.mosaic_name.setMaxLength(80)
            save = QPushButton("Salvar mosaico atual no servidor")
            save.clicked.connect(self.save_mosaic)
            ui.field(box, "Nome do mosaico", self.mosaic_name)
            box.addWidget(save)
        box.addStretch()
        devices, listing = ui.panel(spacing=12)
        listing.addLayout(ui.row(ui.glyph("screen", ui.MINT), ui.label("Computadores autorizados", "section"), None))
        self.empty = ui.label("Atualize a lista de computadores.", wrap=True)
        listing.addWidget(self.empty)
        self.devices.setMinimumHeight(100)
        listing.addWidget(self.devices, 1)
        listing.addWidget(self.revoke)
        listing.addWidget(ui.rule())
        listing.addWidget(ui.label("Prévia ao vivo", "field"))
        self.preview_layout = listing
        columns.addWidget(create, 5)
        columns.addWidget(devices, 6)
        main.addLayout(columns, 1)

    async def request(self, path, method="GET", **kwargs):
        return await pairing_request(self.endpoint.text(), path, method, self.key.text().strip(), **kwargs)

    @asyncSlot()
    async def save_mosaic(self):
        name = self.mosaic_name.text().strip()
        if not name:
            self.feedback.setText("Informe um nome para o mosaico.")
            return
        self.setEnabled(False)
        try:
            await self.request("/mosaics", "POST", json={"name": name, **self.mosaic_configuration()})
            self.feedback.setText(f"Mosaico {name} salvo no servidor.")
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            self.feedback.setText(f"Erro: {exc}")
        finally:
            self.setEnabled(True)

    async def load_devices(self):
        self.devices.clear()
        for device in await self.request("/devices"):
            suffix = "" if device.get("bound") else " · requer nova ativação"
            item = QListWidgetItem(ui.icon("screen", ui.CYAN), device["name"] + suffix)
            item.setToolTip(device["id"])
            item.setData(Qt.ItemDataRole.UserRole, device["id"])
            self.devices.addItem(item)
        self.empty.setText("Nenhum computador autorizado.")
        self.empty.setVisible(self.devices.count() == 0)

    def copy_token(self):
        QApplication.clipboard().setText(self.code)
        self.feedback.setText("Token copiado. Use a URL de acesso da aba Rede no cliente.")

    @asyncSlot()
    async def invite(self):
        self.setEnabled(False)
        self.code = ""
        self.copy_code.setEnabled(False)
        try:
            base = service_url(self.endpoint.text())
            name = self.name.text().strip()
            if not name:
                raise ValueError("Informe um nome para o computador.")
            permanent = self.token_type.currentData()
            result = await self.request("/invites", "POST", json={"name": name, "permanent": permanent})
            public = service_url(result.get("service") or base)
            self.code = result["code"]
            self.copy_code.setEnabled(True)
            QApplication.clipboard().setText(f"{public}#{result['code']}")
            validity = "Sem expiração" if permanent else "Válida por cinco minutos"
            self.feedback.setText(f"Chave copiada para {name}. {validity}, uso único. Servidor {public}")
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
            self.empty.setVisible(self.devices.count() == 0)
            self.feedback.setText("Acesso revogado para novos tokens. Uma transmissão em andamento pode continuar.")
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            self.feedback.setText(f"Erro: {exc}")
        finally:
            self.setEnabled(True)


async def verify_access(pairing):
    """Confirma a autorização do aparelho e a entrada na sala sem assinar mídia."""
    result = await device_request(pairing, "/viewer-token", "POST")
    if not isinstance(result, dict) or not all(isinstance(result.get(field), str) and result[field]
                                               for field in ("url", "token")):
        raise ValueError("O servidor não retornou uma sessão válida.")
    room = rtc.Room()
    try:
        await asyncio.wait_for(room.connect(result["url"], result["token"],
                                            rtc.RoomOptions(auto_subscribe=False)), timeout=12)
    except (rtc.ConnectError, TimeoutError) as exc:
        raise ValueError("Acesso ao vídeo indisponível. Confira o LiveKit e tente entrar novamente.") from exc
    finally:
        await room.disconnect()


class PairingClient(QWidget):
    authenticated = Signal(dict)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Infinity · Entrar")
        self.settings = QSettings("Spuzzle", "VMS Desktop")
        self.endpoint = QLineEdit()
        self.endpoint.setPlaceholderText("Cole a URL de acesso da aba Rede")
        self.invitation = QLineEdit()
        self.invitation.setEchoMode(QLineEdit.EchoMode.Password)
        self.invitation.textChanged.connect(self.fill_url)
        self.feedback = ui.Message()
        self.pair = QPushButton("Entrar")
        self.pair.clicked.connect(self.pair_device)
        self.invitation.returnPressed.connect(self.pair_device)
        self.forget = QPushButton("Esquecer acesso")
        self.forget.clicked.connect(self.forget_device)
        self.setObjectName("root")
        self.resize(900, 514)
        self.setMinimumSize(760, 460)
        main = QHBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        main.addWidget(ui.Artwork(), 11)
        form, box = ui.panel("login", 40, 10)
        form.setMinimumWidth(386)
        box.addStretch()
        box.addWidget(ui.label("INFINITY   /   CLIENTE", "eyebrow"))
        box.addWidget(ui.label("Conectar ao servidor", "title"))
        box.addSpacing(16)
        ui.leading(self.endpoint, "network")
        ui.leading(self.invitation, "key")
        self.endpoint.setMinimumHeight(26)
        self.invitation.setMinimumHeight(26)
        self.endpoint.setPlaceholderText("https://servidor.empresa.com/vms")
        ui.field(box, "URL de acesso", self.endpoint)
        box.addSpacing(4)
        ui.field(box, "Token de ativação", self.invitation)
        box.addSpacing(10)
        ui.button(self.pair, "arrow", "primary")
        self.pair.setMinimumHeight(25)
        self.pair.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        ui.button(self.forget, None, "link")
        box.addWidget(self.pair)
        box.addWidget(self.feedback)
        box.addWidget(self.forget)
        box.addStretch()
        main.addWidget(form, 10)
        self.update_status()

    def fill_url(self, value):
        address, separator, code = value.strip().partition("#")
        if separator and code:
            self.endpoint.setText(address)
            self.invitation.setText(code)

    def pairing(self):
        return self.settings.value("pairing/device", {})

    def update_status(self):
        pairing = self.pairing()
        self.endpoint.setText(pairing.get("service", ""))
        self.forget.setVisible(bool(pairing))
        self.invitation.setPlaceholderText("Cole o token ou a chave completa")
        if pairing and not pairing.get("public_key"):
            self.feedback.setText("Pareamento antigo. Ative uma nova chave gerada pelo servidor.")
        elif pairing:
            self.invitation.setPlaceholderText("Usar acesso salvo")
            self.feedback.setText(f"Acesso salvo de {pairing['name']}. Deixe o token vazio para reutilizar.")
        else:
            self.feedback.setText("O mesmo token permite transmitir e visualizar o mosaico.")

    def forget_device(self):
        try:
            device_keys.remove_key(self.pairing().get("public_key"))
        except ValueError as exc:
            self.feedback.setText(str(exc))
            return
        self.settings.remove("pairing/device")
        self.settings.sync()
        self.invitation.clear()
        self.update_status()

    async def activate(self, base, code):
        previous = self.pairing()
        public = await asyncio.to_thread(device_keys.create_key)
        try:
            result = await pairing_request(base, "/pair", "POST", json={"code": code, "public_key": public})
            if not isinstance(result, dict) or not result.get("id") or not result.get("name"):
                raise ValueError("Atualize o servidor para usar a ativação por máquina.")
            pairing = {"service": base, "public_key": public, "name": result["name"], "id": result["id"]}
            # A chave de uso único já foi consumida. Preserve o acesso mesmo se o vídeo cair.
            self.settings.setValue("pairing/device", pairing)
            self.settings.sync()
            if self.settings.status() != QSettings.Status.NoError:
                self.settings.setValue("pairing/device", previous)
                raise ValueError("Falha ao salvar o acesso. Revogue a ativação e gere outra chave.")
        except Exception:
            await asyncio.to_thread(device_keys.remove_key, public)
            raise
        self.invitation.clear()
        self.update_status()
        await asyncio.to_thread(device_keys.remove_key, previous.get("public_key"))
        return pairing

    @asyncSlot()
    async def pair_device(self):
        if not self.isEnabled():
            return
        self.setEnabled(False)
        self.feedback.setText("Validando o acesso ao servidor…")
        try:
            if not self.endpoint.text().strip():
                raise ValueError("Cole a URL de acesso e o token ou cole a chave completa.")
            base = service_url(self.endpoint.text())
            code = self.invitation.text().strip()
            if code:
                pairing = await self.activate(base, code)
            else:
                pairing = self.pairing()
                if not pairing.get("public_key") or pairing.get("service") != base:
                    raise ValueError("Informe o token de ativação para esta URL.")
            await verify_access(pairing)
            self.authenticated.emit(pairing)
        except (aiohttp.ClientError, TimeoutError):
            self.feedback.setText("Não foi possível acessar o servidor. Confira a URL, a rede e o certificado.")
        except (ValueError, KeyError, TypeError) as exc:
            self.feedback.setText(f"Não foi possível entrar. {exc}")
        finally:
            self.setEnabled(True)
