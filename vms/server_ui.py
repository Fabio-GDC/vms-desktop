"""Gerenciador gráfico dos serviços que atendem o cliente Infinity."""
import asyncio
from datetime import datetime
from time import monotonic
from urllib.parse import urlsplit

import aiohttp
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)
from qasync import asyncSlot

from vms import theme as ui
from vms.device_preview import DevicePreview
from vms.network_ui import NetworkTab
from vms.network import Network, service_url
from vms.pairing_ui import PairingAdmin, pairing_request


def livekit_health_url(value):
    url = urlsplit(value.strip())
    scheme = {"ws": "http", "wss": "https"}.get(url.scheme)
    if scheme is None or not url.hostname or url.username is not None or url.query or url.fragment:
        raise ValueError("Informe um endereço LiveKit ws:// ou wss://.")
    try:
        if url.port == 0:
            raise ValueError
    except ValueError as exc:
        raise ValueError("A porta do LiveKit é inválida.") from exc
    return url._replace(scheme=scheme, path=url.path.rstrip("/") + "/").geturl()


class ServerWindow(QWidget):
    def __init__(self, livekit_url, runtime=None):
        super().__init__()
        self.runtime = runtime
        self.setWindowTitle("Infinity · Servidor")
        self.setObjectName("root")
        self.resize(1060, 740)
        self.access = PairingAdmin()
        self.preview = DevicePreview(self.access.request)
        self.access.preview_layout.addWidget(self.preview)
        self.access.credentials.setVisible(runtime is None)
        self.access.devices.currentItemChanged.connect(self.refresh_preview)
        self.access.endpoint.editingFinished.connect(self.refresh_preview)
        self.access.key.editingFinished.connect(self.refresh_preview)
        self.closing = False
        self.close_task = None
        self.endpoint = QLineEdit(livekit_url)
        if runtime:
            self.endpoint.setReadOnly(True)
            self.access.endpoint.setReadOnly(True)
            self.access.key.setReadOnly(True)
            self.access.key.setText(runtime.admin)
            self.access.setEnabled(False)
            self.set_endpoints(runtime.saved)
        self.livekit_status = ui.Message()
        self.pairing_status = ui.Message()
        self.proxy_status = ui.Message()
        self.service_message = ui.Message()
        self.room = QLabel("—")
        self.sessions = QLabel("—")
        self.screens = QLabel("—")
        self.devices = QLabel("—")
        self.last_check = QLabel("—")
        self.activity_status = ui.Message()
        self.room.setTextFormat(Qt.TextFormat.PlainText)
        self.refresh = QPushButton("Verificar serviços")
        self.refresh.clicked.connect(self.refresh_services)
        overview = QWidget()
        form = QVBoxLayout(overview)
        form.setContentsMargins(30, 28, 30, 26)
        form.setSpacing(18)
        ui.button(self.refresh, "refresh")
        form.addLayout(ui.row(ui.label("Visão geral", "title"), None, self.refresh))
        metrics = QHBoxLayout()
        metrics.setSpacing(14)
        for name, value, symbol, tint in [
            ("Sessões", self.sessions, "users", ui.BLUE),
            ("Transmissões", self.screens, "signal", ui.CYAN),
            ("Autorizados", self.devices, "screen", ui.MINT),
        ]:
            card, box = ui.panel("metric", 18, 8)
            box.addLayout(ui.row(ui.glyph(symbol, tint, 21), ui.label(name, "field"), None))
            box.addWidget(ui.role(value, "value"))
            metrics.addWidget(card, 1)
        form.addLayout(metrics)
        services, box = ui.panel(padding=22, spacing=14)
        box.addLayout(ui.row(ui.label("Serviços", "section"), None, ui.label("Sala"), ui.role(self.room, "badge")))
        for name, status, symbol, tint in [
            ("LiveKit", self.livekit_status, "signal", ui.BLUE),
            ("Pareamento", self.pairing_status, "key", ui.CYAN),
            ("Proxy HTTPS", self.proxy_status, "lock", ui.MINT),
        ]:
            box.addWidget(ui.rule())
            box.addLayout(ui.row(ui.glyph(symbol, tint), ui.label(name, "field"), None, status))
        box.addWidget(self.service_message)
        box.addWidget(self.activity_status)
        if runtime is None:
            ui.field(box, "Endereço do LiveKit para consulta", self.endpoint)
        else:
            self.endpoint.hide()
        form.addWidget(services)
        self.proxy_status.setText("Aguardando verificação" if runtime else "Gerenciado externamente")
        address, info = ui.panel("address")
        self.address = ui.label("Aguardando o servidor", "section", True)
        self.address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy = ui.button(QPushButton("Copiar URL"), "copy", "primary")
        self.copy.clicked.connect(self.copy_address)
        self.copy.setEnabled(False)
        details = QVBoxLayout()
        details.setSpacing(5)
        details.addWidget(ui.label("URL de acesso do cliente", "field"))
        details.addWidget(self.address)
        address_row = QHBoxLayout()
        address_row.addLayout(details, 1)
        address_row.addWidget(self.copy)
        info.addLayout(address_row)
        form.addWidget(address)
        form.addStretch()
        form.addLayout(ui.row(ui.label("Última verificação"), ui.role(self.last_check, "muted"), None,
                              ui.label("Atualização a cada 15 s")))
        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.tabs.addTab(overview, "Serviços")
        self.tabs.addTab(self.access, "Acesso dos clientes")
        self.network = NetworkTab(self.access.request, runtime, self.apply_services)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.network)
        self.tabs.addTab(self.scroll, "Rede")
        rail, navigation = ui.panel("rail", 16, 6)
        rail.setFixedWidth(218)
        navigation.setContentsMargins(16, 24, 16, 22)
        navigation.addWidget(ui.brand())
        navigation.addSpacing(30)
        navigation.addWidget(ui.label("SERVIDOR", "eyebrow"))
        navigation.addSpacing(4)
        self.nav = QButtonGroup(self)
        for index, (text, symbol) in enumerate([
            ("Visão geral", "pulse"), ("Acesso dos clientes", "users"), ("Rede", "network")
        ]):
            button = ui.button(QPushButton(text), symbol, "nav")
            button.setCheckable(True)
            self.nav.addButton(button, index)
            navigation.addWidget(button)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.select_page)
        navigation.addStretch()
        navigation.addWidget(ui.rule())
        navigation.addSpacing(8)
        navigation.addLayout(ui.row(ui.glyph("server", ui.MUTED, 17),
                                    ui.label("Servidor local" if runtime else "Servidor externo"), None))
        self.tabs.currentChanged.connect(self.load_network)
        self.tabs.currentChanged.connect(self.refresh_preview)
        layout = QHBoxLayout(self)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(rail)
        layout.addWidget(self.tabs, 1)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(15_000)
        self.refresh_timer.timeout.connect(self.refresh_services)
        self.refresh_timer.start()
        QTimer.singleShot(0, self.start_services if runtime else self.refresh_services)

    def select_page(self, index):
        self.nav.button(index).setChecked(True)
        self.nav.button(index).setFocus()

    def copy_address(self):
        QApplication.clipboard().setText(self.address.text())
        self.copy.setText("URL copiada")
        QTimer.singleShot(1800, lambda: self.copy.setText("Copiar URL"))

    def set_endpoints(self, profile):
        self.endpoint.setText(profile.internal_video)
        self.access.endpoint.setText(profile.internal_pairing)

    @asyncSlot()
    async def start_services(self):
        self.network.setEnabled(False)
        try:
            await self.apply_services(self.runtime.saved)
        except (ValueError, OSError) as exc:
            self.network.feedback.setText(str(exc))
        finally:
            self.network.setEnabled(True)

    async def apply_services(self, profile):
        self.refresh_timer.stop()
        self.access.setEnabled(False)
        self.refresh.setEnabled(False)
        self.service_message.setText("Iniciando serviços…")
        try:
            await self.runtime.apply(profile)
            self.service_message.clear()
        except (ValueError, OSError) as exc:
            self.service_message.setText(str(exc))
            raise
        finally:
            profile = self.runtime.active or self.runtime.saved
            self.set_endpoints(profile)
            self.address.setText(profile.pairing_url or profile.internal_pairing)
            self.copy.setEnabled(self.runtime.active is not None)
            self.access.setEnabled(self.runtime.active is not None)
            self.refresh.setEnabled(True)
            if self.close_task is None:
                self.refresh_timer.start()
                await self.refresh_services()

    def load_network(self):
        if self.tabs.currentWidget() is self.access and self.access.isEnabled() and self.access.key.text():
            self.access.refresh_devices()
        if self.tabs.currentWidget() is self.scroll and not self.runtime:
            self.network.load()

    def refresh_preview(self):
        item = self.access.devices.currentItem()
        identity = item.data(Qt.ItemDataRole.UserRole) if item and self.tabs.currentWidget() is self.access else None
        self.preview.select(identity)

    def closeEvent(self, event):
        if self.closing:
            event.accept()
            return
        event.ignore()
        if self.close_task is None:
            self.refresh_timer.stop()
            self.preview.select(None)
            self.close_task = asyncio.create_task(self.finish_close())

    async def finish_close(self):
        if self.preview.task is not None:
            await asyncio.gather(self.preview.task, return_exceptions=True)
        if self.runtime:
            await self.runtime.close()
        self.closing = True
        self.close()

    async def check_service(self, session, label, url, expected):
        started = monotonic()
        try:
            async with session.get(url(), allow_redirects=False) as response:
                if response.status != 200:
                    label.setText(f"Resposta inesperada (HTTP {response.status})")
                    return
                try:
                    body = await response.content.readexactly(len(expected) + 1)
                except asyncio.IncompleteReadError as exc:
                    body = exc.partial
                if body.strip() != expected:
                    label.setText("Resposta diferente da esperada")
                    return
                elapsed = round((monotonic() - started) * 1000)
                label.setText(f"Respondendo · {elapsed} ms")
        except (aiohttp.ClientError, TimeoutError):
            label.setText("Sem resposta neste endereço")
        except ValueError as exc:
            label.setText(str(exc))

    async def refresh_activity(self, pairing, key):
        try:
            if not key:
                raise ValueError("Informe a chave em Acesso dos clientes para consultar a atividade.")
            result = await pairing_request(pairing, "/status", credential=key)
            if not self.runtime:
                data = await pairing_request(pairing, "/network", credential=key)
                self.address.setText(Network.parse(data).pairing_url or service_url(pairing))
                self.copy.setEnabled(True)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            for label in (self.room, self.sessions, self.screens, self.devices):
                label.setText("—")
            self.activity_status.setText(str(exc) if isinstance(exc, ValueError) else "Atividade indisponível.")
        else:
            self.room.setText(result["room"])
            self.sessions.setText(str(result["sessions"]))
            self.screens.setText(str(result["screens"]))
            self.devices.setText(str(result["authorized_devices"]))
            self.activity_status.clear()

    @asyncSlot()
    async def refresh_services(self):
        if not self.refresh.isEnabled():
            return
        if self.runtime:
            profile = self.runtime.active
            if not profile:
                self.livekit_status.setText("Parado")
                self.pairing_status.setText("Parado")
                self.proxy_status.setText("Parado")
                for label in (self.room, self.sessions, self.screens, self.devices):
                    label.setText("—")
                return
            if profile.mode == "local":
                self.proxy_status.setText("Desativado no teste local")
            else:
                self.proxy_status.setText(f"Em execução · TCP {profile.https_port}"
                                          if self.runtime.running("caddy") else "Parado")
        self.refresh.setEnabled(False)
        livekit = self.endpoint.text()
        pairing = self.access.endpoint.text()
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as session:
                await asyncio.gather(
                    self.check_service(session, self.livekit_status, lambda: livekit_health_url(livekit), b"OK"),
                    self.check_service(session, self.pairing_status, lambda: service_url(pairing) + "/health", b"OK"),
                    self.refresh_activity(pairing, self.access.key.text().strip()),
                )
        finally:
            self.last_check.setText(datetime.now().strftime("%H:%M:%S"))
            self.refresh.setEnabled(True)
