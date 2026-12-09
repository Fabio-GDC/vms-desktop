"""Gerenciador gráfico dos serviços que atendem o cliente VMS."""
import asyncio
from datetime import datetime
from time import monotonic
from urllib.parse import urlsplit

import aiohttp
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QFormLayout, QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)
from qasync import asyncSlot

from vms.device_preview import DevicePreview
from vms.pairing_ui import PairingAdmin, pairing_request, service_url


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
    def __init__(self, livekit_url):
        super().__init__()
        self.setWindowTitle("VMS Desktop · Servidor")
        self.resize(680, 660)
        self.access = PairingAdmin()
        self.preview = DevicePreview(self.access.request)
        self.access.layout().addRow("Prévia ao vivo", self.preview)
        self.access.devices.currentItemChanged.connect(self.refresh_preview)
        self.access.endpoint.editingFinished.connect(self.refresh_preview)
        self.access.key.editingFinished.connect(self.refresh_preview)
        self.closing = False
        self.close_task = None
        self.endpoint = QLineEdit(livekit_url)
        self.livekit_status = QLabel("Aguardando verificação")
        self.pairing_status = QLabel("Aguardando verificação")
        for label in (self.livekit_status, self.pairing_status):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.room = QLabel("—")
        self.sessions = QLabel("—")
        self.screens = QLabel("—")
        self.devices = QLabel("—")
        self.last_check = QLabel("—")
        self.activity_status = QLabel()
        self.activity_status.setWordWrap(True)
        self.activity_status.setTextFormat(Qt.TextFormat.PlainText)
        self.room.setTextFormat(Qt.TextFormat.PlainText)
        self.refresh = QPushButton("Verificar serviços")
        self.refresh.clicked.connect(self.refresh_services)
        overview = QWidget()
        form = QFormLayout(overview)
        form.addRow("Endereço do LiveKit para consulta", self.endpoint)
        form.addRow("LiveKit · vídeo", self.livekit_status)
        form.addRow("Serviço de pareamento", self.pairing_status)
        form.addRow("Sala monitorada", self.room)
        form.addRow("Sessões conectadas", self.sessions)
        form.addRow("Telas transmitindo", self.screens)
        form.addRow("Computadores autorizados", self.devices)
        form.addRow(self.activity_status)
        form.addRow("Última verificação", self.last_check)
        form.addRow(self.refresh)
        self.tabs = QTabWidget()
        self.tabs.addTab(overview, "Serviços")
        self.tabs.addTab(self.access, "Acesso dos clientes")
        self.tabs.currentChanged.connect(self.refresh_preview)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(15_000)
        self.refresh_timer.timeout.connect(self.refresh_services)
        self.refresh_timer.start()
        QTimer.singleShot(0, self.refresh_services)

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
