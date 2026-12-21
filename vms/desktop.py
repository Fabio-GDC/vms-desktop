import argparse
import asyncio
import os
import sys
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import aiohttp
from livekit import rtc
from PySide6.QtCore import QMimeData, QRect, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QImage, QKeySequence, QPainter, QPainterPath, QPen, QRadialGradient, QShortcut
from PySide6.QtMultimedia import QMediaCaptureSession, QScreenCapture, QVideoSink, QWindowCapture
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QStackedWidget, QTabBar, QVBoxLayout, QWidget,
)
from qasync import QEventLoop, asyncSlot

from vms import theme as ui
from vms.mosaic_video import MosaicVideoEvent
from vms.server_ui import ServerWindow
from vms.server_runtime import ServerRuntime
from vms.tv_wall import TvScreen, TvWallSetup, wall_regions
from vms.pairing_ui import PairingAdmin, PairingClient, device_request, saved_pairing


class VideoTile(QWidget):
    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.caption = ""
        self.show_caption = True
        self.aspect_mode = Qt.AspectRatioMode.KeepAspectRatio
        self.background = QColor("#111827")
        self.setMinimumSize(95, 64)

    def show_frame(self, image):
        self.image = image
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        immersive = not self.show_caption
        if not immersive:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(self.rect()), 14, 14)
            painter.setClipPath(clip)
        painter.fillRect(self.rect(), self.background)
        if not self.image.isNull():
            size = self.image.size().scaled(self.size(), self.aspect_mode)
            x = (self.width() - size.width()) // 2
            y = (self.height() - size.height()) // 2
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(QRect(x, y, size.width(), size.height()), self.image)
        if immersive:
            return
        if self.image.isNull():
            self.draw_placeholder(painter)
        elif self.caption:
            painter.fillRect(0, self.height() - 28, self.width(), 28, QColor(7, 13, 22, 210))
            painter.setPen(QColor("#f0f5fe"))
            caption = self.fontMetrics().elidedText(self.caption, Qt.TextElideMode.ElideRight, self.width() - 24)
            painter.drawText(12, self.height() - 9, caption)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QColor("#293649"))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 14, 14)

    def draw_placeholder(self, painter):
        w, h = self.width(), self.height()
        center = self.rect().center()
        if self.caption:
            painter.setPen(QColor("#8397b2"))
            painter.drawText(14, 23, f"Canal {self.index + 1:02d}")
            if h > 100 and w > 115:
                ui.icon("plus", "#6c8aab", 24).paint(painter, center.x()-12, center.y()-12, 24, 24)
                if h > 150:
                    painter.drawText(QRect(0, center.y()+19, w, 23), Qt.AlignmentFlag.AlignCenter, "Sem tela")
            return
        gradient = QRadialGradient(center, max(w, h)*.63)
        gradient.setColorAt(0, QColor("#152c42"))
        gradient.setColorAt(.75, QColor("#0b1422"))
        gradient.setColorAt(1, QColor("#0b121e"))
        painter.fillRect(self.rect(), gradient)
        painter.setPen(QColor(116, 166, 220, 38))
        for x in range(12, w, 22):
            for y in range(12, h, 22):
                painter.drawPoint(x, y)
        if w < 240 or h < 170:
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        frame = QRectF(center.x()-57, center.y()-85, 114, 76)
        painter.setBrush(QColor("#080e18"))
        painter.setPen(QPen(QColor("#44657e"), 2))
        painter.drawRoundedRect(frame, 9, 9)
        painter.drawPixmap(frame.adjusted(24, 8, -24, -8), ui.logo(), QRectF(80, 63, 864, 775))
        painter.drawLine(center.x(), center.y()-9, center.x(), center.y())
        painter.drawLine(center.x()-18, center.y(), center.x()+18, center.y())
        painter.setPen(QColor("#edf4ff"))
        font = painter.font()
        font.setPixelSize(17)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QRect(0, center.y()+20, w, 24), Qt.AlignmentFlag.AlignCenter, "Prévia da transmissão")
        painter.setFont(self.font())
        painter.setPen(QColor("#9eafc7"))
        painter.drawText(QRect(0, center.y()+48, w, 24), Qt.AlignmentFlag.AlignCenter,
                         "A imagem aparecerá aqui ao transmitir.")


class Desktop(QWidget):
    def __init__(self, args):
        super().__init__()
        self.room = None
        self.operation = None
        self.close_task = None
        self.closed = False
        self.setObjectName("root")
        self.layout = QVBoxLayout(self)
        self.connection_form = QWidget()
        form = QFormLayout(self.connection_form)
        form.setContentsMargins(0, 0, 0, 0)
        self.url = QLineEdit(args.url)
        self.token = QLineEdit(args.token)
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Servidor LiveKit", self.url)
        form.addRow("Token de acesso", self.token)
        self.layout.addWidget(self.connection_form)
        self.status = ui.Message()
        self.layout.addWidget(self.status)
        self.status.setText("Desconectado")
        self.action = QPushButton()
        self.action.clicked.connect(self.toggle)

    def toggle(self):
        if self.operation is None or self.operation.done():
            self.operation = asyncio.create_task(self.change_state())

    async def change_state(self):
        self.action.setEnabled(False)
        try:
            if self.room is not None:
                await self.stop()
                self.status.setText("Desconectado")
            else:
                await self.start()
        except Exception as exc:
            await self.stop()
            self.status.setText(f"Erro: {exc}")
        finally:
            self.action.setEnabled(True)
            self.update_controls()

    async def connect_room(self, room, credentials=None):
        url, token = credentials or (self.url.text().strip(), self.token.text().strip())
        if not url or not token:
            raise ValueError("Informe o servidor e o token de acesso.")
        self.room = room
        room.on("reconnecting", lambda: self.status.setText("Reconectando…"))
        room.on("reconnected", lambda: self.status.setText("Conexão restabelecida"))

        @room.on("disconnected")
        def disconnected(reason):
            if self.room is room and self.close_task is None:
                previous = self.operation
                self.operation = asyncio.create_task(self.connection_lost(previous))

        self.status.setText("Conectando…")
        await asyncio.wait_for(
            room.connect(url, token, rtc.RoomOptions(auto_subscribe=False)),
            timeout=15,
        )

    async def connection_lost(self, previous):
        if previous is not None and not previous.done():
            previous.cancel()
            await asyncio.gather(previous, return_exceptions=True)
        await self.stop()
        self.status.setText("Conexão encerrada")
        self.update_controls()

    async def stop(self):
        room, self.room = self.room, None
        if room is not None:
            await room.disconnect()

    def closeEvent(self, event):
        if self.closed:
            event.accept()
            return
        event.ignore()
        if self.close_task is None:
            self.setEnabled(False)
            self.close_task = asyncio.create_task(self.finish_close())

    async def shutdown(self):
        if self.operation is not None and not self.operation.done():
            self.operation.cancel()
            await asyncio.gather(self.operation, return_exceptions=True)
        await self.stop()

    async def finish_close(self):
        try:
            await self.shutdown()
        finally:
            self.closed = True
            self.close()


class Client(Desktop):
    FRAME_RATE = 30

    def __init__(self, args, pairing):
        super().__init__(args)
        self.pairing = pairing
        self.setWindowTitle("Infinity · Transmissor")
        self.resize(720, 560)
        self.connection_form.hide()
        self.sources = QComboBox()
        self.sources.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.sources.setMinimumContentsLength(8)
        self.sources.currentTextChanged.connect(self.sources.setToolTip)
        self.refresh = ui.button(QPushButton("Atualizar fontes"), "refresh", "link")
        self.refresh.clicked.connect(self.load_sources)
        self.quality = QComboBox()
        self.quality.addItem("1080p · até 30 fps", (1920, 1080, 6_000_000))
        self.quality.addItem("720p · até 30 fps", (1280, 720, 3_000_000))
        self.layout.removeWidget(self.status)
        self.status.setText("Aguardando transmissão")
        self.layout.addLayout(ui.row(ui.label("Compartilhar tela", "title"), None, self.status))
        self.layout.setContentsMargins(26, 24, 26, 26)
        self.layout.setSpacing(20)
        body = QHBoxLayout()
        body.setSpacing(18)
        self.preview = VideoTile()
        body.addWidget(self.preview, 1)
        controls, box = ui.panel(padding=20, spacing=12)
        controls.setFixedWidth(314)
        box.addLayout(ui.row(ui.glyph("tune"), ui.label("Transmissão", "section"), None))
        box.addSpacing(8)
        ui.field(box, "Tela ou janela", self.sources)
        box.addWidget(self.refresh, 0, Qt.AlignmentFlag.AlignRight)
        ui.field(box, "Qualidade", self.quality)
        box.addSpacing(6)
        box.addWidget(ui.rule())
        box.addWidget(ui.label("Identificação", "field"))
        box.addLayout(ui.row(ui.glyph("screen", ui.MINT, 18), ui.label(pairing["name"], "field", True)))
        box.addStretch()
        box.addWidget(ui.label("Somente a tela ou janela escolhida será compartilhada.", wrap=True))
        box.addWidget(self.action)
        body.addWidget(controls)
        self.layout.addLayout(body, 1)
        self.session = QMediaCaptureSession(self)
        self.screen = QScreenCapture(self)
        self.window = QWindowCapture(self)
        self.sink = QVideoSink(self)
        self.session.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self.on_frame)
        for capture in (self.screen, self.window):
            capture.errorOccurred.connect(self.capture_error)
        self.capture = None
        self.source = None
        self.publication = None
        self.first_frame = None
        self.next_frame_time = 0
        self.load_sources()
        self.update_controls()

    def load_sources(self):
        self.sources.clear()
        for number, screen in enumerate(QApplication.screens(), 1):
            suffix = f" · {screen.name()}" if screen.name() else ""
            self.sources.addItem(ui.icon("screen"), f"Tela {number}{suffix}", ("screen", screen))
        for window in QWindowCapture.capturableWindows():
            self.sources.addItem(ui.icon("grid"), f"Janela · {window.description()}", ("window", window))

    def update_controls(self):
        active = self.room is not None
        self.sources.setEnabled(not active)
        self.refresh.setEnabled(not active)
        self.quality.setEnabled(not active)
        self.url.setEnabled(not active)
        self.token.setEnabled(not active)
        self.action.setText("Parar transmissão" if active else "Transmitir")
        ui.button(self.action, "stop" if active else "signal", "danger" if active else "primary")

    async def start(self):
        selection = self.sources.currentData()
        if selection is None:
            raise ValueError("Selecione uma tela ou janela.")
        kind, target = selection
        self.status.setText("Solicitando acesso…")
        result = await device_request(self.pairing, "/token", "POST")
        await self.connect_room(rtc.Room(), (result["url"], result["token"]))
        self.update_controls()
        self.status.setText("Iniciando captura…")
        self.first_frame = asyncio.get_running_loop().create_future()
        if kind == "screen":
            self.screen.setScreen(target)
            self.session.setWindowCapture(None)
            self.session.setScreenCapture(self.screen)
            self.capture = self.screen
        else:
            self.window.setWindow(target)
            self.session.setScreenCapture(None)
            self.session.setWindowCapture(self.window)
            self.capture = self.window
        self.next_frame_time = monotonic()
        self.capture.start()
        try:
            image = await asyncio.wait_for(self.first_frame, timeout=15)
        except TimeoutError as exc:
            raise RuntimeError("A captura não entregou quadros. Confira a fonte e a permissão do sistema.") from exc
        self.source = rtc.VideoSource(image.width(), image.height(), is_screencast=True)
        track = rtc.LocalVideoTrack.create_video_track("compartilhamento", self.source)
        _, _, bitrate = self.quality.currentData()
        self.publication = await self.room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(
                source=rtc.TrackSource.SOURCE_SCREENSHARE,
                video_codec=rtc.VideoCodec.VP8,
                video_encoding=rtc.VideoEncoding(max_bitrate=bitrate, max_framerate=self.FRAME_RATE),
            ),
        )
        self.status.setText("Transmitindo")

    def capture_error(self, error, message):
        if self.capture is None:
            return
        if self.first_frame is not None and not self.first_frame.done():
            self.first_frame.set_exception(RuntimeError(message))
        elif self.operation is None or self.operation.done():
            self.operation = asyncio.create_task(self.stop_after_error(message))

    async def stop_after_error(self, message):
        await self.stop()
        self.update_controls()
        self.status.setText(f"Captura encerrada: {message}")

    def on_frame(self, frame):
        now = monotonic()
        if self.capture is None or not frame.isValid() or now < self.next_frame_time:
            return
        interval = 1 / self.FRAME_RATE
        self.next_frame_time = max(self.next_frame_time + interval, now + interval / 2)
        image = frame.toImage()
        if image.isNull():
            return
        width, height, _ = self.quality.currentData()
        if image.width() > width or image.height() > height:
            image = image.scaled(QSize(width, height), Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        image = image.convertToFormat(QImage.Format.Format_RGBA8888)
        self.preview.show_frame(image)
        if self.first_frame is not None and not self.first_frame.done():
            self.first_frame.set_result(image)
        if self.source is not None and self.publication is not None:
            self.source.capture_frame(rtc.VideoFrame(
                image.width(), image.height(), rtc.VideoBufferType.RGBA, bytes(image.constBits())
            ))

    async def stop(self):
        capture, self.capture = self.capture, None
        if capture is not None:
            capture.stop()
        if self.first_frame is not None:
            self.first_frame.cancel()
            self.first_frame = None
        self.publication = None
        source, self.source = self.source, None
        try:
            await super().stop()
        finally:
            if source is not None:
                await source.aclose()
            self.preview.show_frame(QImage())


SCREEN_SOURCE_MIME = "application/x-vms-screen-source"


class ScreenList(QListWidget):
    def startDrag(self, supported_actions):
        item = self.currentItem()
        if item is None:
            return
        mime = QMimeData()
        mime.setData(SCREEN_SOURCE_MIME, item.data(Qt.ItemDataRole.UserRole).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)
        drag.deleteLater()


class ChannelTile(VideoTile):
    source_dropped = Signal(int, str)

    def __init__(self, index):
        super().__init__()
        self.index = index
        self.aspect_mode = Qt.AspectRatioMode.KeepAspectRatioByExpanding
        self.setAcceptDrops(True)

    def set_immersive(self, enabled):
        self.show_caption = not enabled
        self.background = QColor("#000000" if enabled else "#111827")
        self.update()

    def dragEnterEvent(self, event):
        if isinstance(event.source(), ScreenList) and event.mimeData().hasFormat(SCREEN_SOURCE_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if isinstance(event.source(), ScreenList) and event.mimeData().hasFormat(SCREEN_SOURCE_MIME):
            sid = bytes(event.mimeData().data(SCREEN_SOURCE_MIME)).decode()
            self.source_dropped.emit(self.index, sid)
            event.acceptProposedAction()


def client_server_url(address):
    address = address.strip()
    if not address or any(char.isspace() for char in address):
        raise ValueError("Informe o IP ou o nome DNS do servidor.")
    explicit_url = "://" in address
    try:
        url = urlsplit(address if explicit_url else f"ws://{address}")
        port = url.port
    except ValueError as exc:
        raise ValueError("Endereço ou porta inválida. Para IPv6, use colchetes.") from exc
    if (url.scheme not in ("ws", "wss") or not url.hostname or port == 0
            or url.username is not None or url.path not in ("", "/") or url.query or url.fragment):
        raise ValueError("Use um IP, nome DNS ou endereço ws:// ou wss:// do LiveKit.")
    host = url.hostname.rstrip(".")
    if host in ("localhost", "0.0.0.0", "::", "::1") or host.startswith("127."):
        raise ValueError("Use o endereço da VM acessível pelos outros computadores.")
    port_suffix = ":7880" if not explicit_url and port is None else ""
    return f"{url.scheme}://{url.netloc}{port_suffix}"


class ClientConnectionPage(QWidget):
    def __init__(self, initial_address):
        super().__init__()
        self.settings = QSettings("Spuzzle", "VMS Desktop")
        self.address = QLineEdit()
        self.address.setPlaceholderText("Ex.: 192.168.1.50 ou wss://vms.empresa.local")
        self.link = QLineEdit()
        self.link.setReadOnly(True)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.copy_link = QPushButton("Copiar link")
        self.copy_link.clicked.connect(self.copy_address)
        form = QFormLayout(self)
        form.addRow("Endereço acessível pelos clientes", self.address)
        form.addRow("Link para o Transmissor", self.link)
        form.addRow(self.copy_link)
        form.addRow(self.feedback)
        self.address.textChanged.connect(self.update_link)
        self.address.setText(self.settings.value("client_connection/address", initial_address, type=str))
        self.update_link()

    def update_link(self):
        try:
            link = client_server_url(self.address.text())
        except ValueError as exc:
            self.link.clear()
            self.copy_link.setEnabled(False)
            self.feedback.setText(str(exc))
            return
        self.link.setText(link)
        self.copy_link.setEnabled(True)
        self.feedback.setText("Cole o link no campo Servidor LiveKit do Transmissor e use o token do cliente.")

    def copy_address(self):
        QApplication.clipboard().setText(self.link.text())
        self.settings.setValue("client_connection/address", self.address.text().strip())
        self.feedback.setText("Link copiado. Cole no campo Servidor LiveKit do Transmissor.")


class Panel(Desktop):
    presentation_changed = Signal(bool)
    LAYOUTS = ((1, 1), (1, 2), (2, 2), (4, 4))

    def __init__(self, args, viewer=False, embedded=False, pairing=None):
        super().__init__(args)
        self.viewer = viewer
        self.embedded = embedded
        self.pairing = pairing
        self.tv_windows = []
        self.tv_channels = {}
        self.setWindowTitle("Infinity · Visualizador" if viewer else "Infinity · Central")
        self.identities = {}
        self.saved_channels = []
        self.mosaics = QComboBox()
        self.reload_mosaics = QPushButton("Atualizar lista")
        self.reload_mosaics.clicked.connect(self.fetch_mosaics)
        if viewer or embedded:
            self.connection_form.hide()

        self.resize(1080, 700)
        self.publications = {}
        self.readers = {}
        self.tiles = {}
        self.assignments = {}
        self.subscribed = set()
        self.tabs = None
        mosaic_layout = self.layout
        if not (embedded or viewer):
            self.tabs = QTabBar()
            self.tabs.addTab("Mosaico")
            self.tabs.addTab("Conexão dos clientes")
            self.tabs.addTab("Pareamento")
            self.layout.addWidget(self.tabs)
            pages = QStackedWidget()
            mosaic = QWidget()
            mosaic_layout = QVBoxLayout(mosaic)
            mosaic_layout.setContentsMargins(0, 0, 0, 0)
            pages.addWidget(mosaic)
            try:
                initial_address = client_server_url(args.url)
            except ValueError:
                initial_address = ""
            pages.addWidget(ClientConnectionPage(initial_address))
            pages.addWidget(PairingAdmin(self.mosaic_configuration))
            self.tabs.currentChanged.connect(pages.setCurrentIndex)
            self.layout.addWidget(pages, 1)
        self.layout.setContentsMargins(22, 16, 22, 22)
        self.layout.setSpacing(14)
        self.toolbar = QWidget()
        toolbar = QHBoxLayout(self.toolbar)
        toolbar.setContentsMargins(0, 0, 0, 0)
        self.mode = QComboBox()
        for rows, cols in self.LAYOUTS:
            self.mode.addItem(f"{rows}×{cols}", (rows, cols))
        self.mode.setCurrentIndex(2)
        self.mode.currentIndexChanged.connect(self.rebuild)
        if viewer:
            toolbar.addWidget(QLabel("Mosaico"))
            toolbar.addWidget(self.mosaics, 1)
            toolbar.addWidget(self.reload_mosaics)
        else:
            toolbar.addWidget(QLabel("Layout"))
            toolbar.addWidget(self.mode)
        toolbar.addStretch()
        fullscreen = QPushButton("Tela cheia")
        fullscreen.setToolTip("Exibir apenas o mosaico. Pressione Esc para sair.")
        fullscreen.clicked.connect(self.enter_mosaic_fullscreen)
        video_event_button = QPushButton("Evento de vídeo")
        video_event_button.clicked.connect(self.configure_video_event)
        toolbar.addWidget(ui.button(video_event_button, "play"))
        tv_wall_button = QPushButton("Painel de TVs")
        tv_wall_button.clicked.connect(self.enter_tv_wall)
        toolbar.addWidget(ui.button(tv_wall_button, "grid"))
        toolbar.addWidget(ui.button(fullscreen, "expand"))
        toolbar.addWidget(self.action)
        mosaic_layout.addWidget(self.toolbar)
        body = QHBoxLayout()
        body.setSpacing(14)
        self.sidebar, sidebar = ui.panel(padding=14)
        sidebar.addWidget(ui.label("Telas disponíveis", "section"))
        self.sources = ScreenList()
        self.sources.setFixedWidth(184)
        self.sources.setDragEnabled(True)
        self.sources.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sources.customContextMenuRequested.connect(self.open_source_menu)
        sidebar.addWidget(self.sources, 1)
        sidebar.addWidget(ui.label("Arraste uma tela para um canal ou use o botão direito.", wrap=True))
        if embedded:
            self.layout.removeWidget(self.status)
            sidebar.addWidget(ui.rule())
            sidebar.addWidget(self.status)
        body.addWidget(self.sidebar)
        self.sidebar.setVisible(not viewer)
        grid_page = QWidget()
        self.grid = QGridLayout(grid_page)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.normal_grid_spacing = self.grid.spacing()
        self.immersive = False
        self.mosaic_content = QStackedWidget()
        self.mosaic_content.addWidget(grid_page)
        self.video_event = None
        body.addWidget(self.mosaic_content, 1)
        mosaic_layout.addLayout(body, 1)
        self.restore_maximized = False
        self.normal_margins = self.layout.contentsMargins()
        self.exit_fullscreen = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.exit_fullscreen.setEnabled(False)
        self.exit_fullscreen.activated.connect(self.leave_mosaic_fullscreen)
        self.update_controls()
        self.rebuild()
        if viewer:
            QTimer.singleShot(0, self.fetch_mosaics)

    def mosaic_configuration(self):
        rows, cols = self.mode.currentData()
        return {
            "layout": [rows, cols],
            "channels": [self.identities.get(self.assignments.get(index)) for index in range(rows * cols)],
        }

    async def viewer_request(self, path, method="GET"):
        pairing = self.pairing if self.embedded else saved_pairing()
        if not pairing:
            raise ValueError("Pareie o Transmissor antes de abrir um mosaico.")
        return await device_request(pairing, path, method)

    @asyncSlot()
    async def fetch_mosaics(self):
        self.reload_mosaics.setEnabled(False)
        self.action.setEnabled(False)
        try:
            mosaics = await self.viewer_request("/mosaics")
            current_name = self.mosaics.currentText()
            self.mosaics.clear()
            for mosaic in mosaics:
                self.mosaics.addItem(mosaic["name"], mosaic)
            index = self.mosaics.findText(current_name)
            if index >= 0:
                self.mosaics.setCurrentIndex(index)
            self.status.setText("Escolha um mosaico." if mosaics else "O servidor ainda não tem mosaicos.")
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            self.status.setText(f"Erro: {exc}")
        finally:
            self.update_controls()

    def configure_video_event(self):
        self.video_event_widget().configure()

    def video_event_widget(self):
        if self.video_event is None:
            self.video_event = MosaicVideoEvent()
            self.mosaic_content.addWidget(self.video_event)
            self.video_event.playing_changed.connect(self.show_video_event)
            self.video_event.wall_frame.connect(self.show_tv_event_frame)
            self.video_event.failed.connect(self.status.setText)
        return self.video_event

    def show_video_event(self, playing):
        if self.tv_windows:
            for window in self.tv_windows:
                window.set_event(playing)
        else:
            self.mosaic_content.setCurrentIndex(1 if playing else 0)

    def show_tv_event_frame(self, image):
        for window in self.tv_windows:
            window.show_event_frame(image)

    def enter_tv_wall(self):
        if self.tv_windows:
            return
        rows, cols = self.mode.currentData()
        screens = QApplication.screens()
        if rows * cols < 2 or len(screens) < rows * cols:
            self.status.setText("Escolha um layout com pelo menos dois canais e TVs suficientes.")
            return
        dialog = TvWallSetup(self, screens, rows, cols)
        dialog.accepted.connect(lambda: self.start_tv_wall(dialog))
        dialog.finished.connect(dialog.deleteLater)
        QApplication.instance().screenRemoved.connect(dialog.reject)
        dialog.open()

    def start_tv_wall(self, setup):
        screens = setup.selected_screens
        size = screens[0].geometry().size()
        canvas, regions = wall_regions(setup.rows, setup.columns, size.width(), size.height(),
                                       setup.horizontal_gap.value(), setup.vertical_gap.value())
        for screen, region in zip(screens, regions, strict=True):
            window = TvScreen(self, screen, canvas, region)
            window.exit_requested.connect(self.leave_tv_wall)
            self.tv_windows.append(window)
        self.sync_tv_channels()
        for window in self.tv_windows:
            window.showFullScreen()
        QApplication.instance().screenRemoved.connect(self.tv_screen_removed)
        event = self.video_event_widget()
        event.set_wall_output(True)
        event.schedule()

    def tv_screen_removed(self, screen):
        self.leave_tv_wall()

    def leave_tv_wall(self):
        if not self.tv_windows:
            return
        QApplication.instance().screenRemoved.disconnect(self.tv_screen_removed)
        self.video_event.stop()
        self.video_event.set_wall_output(False)
        windows, self.tv_windows = self.tv_windows, []
        self.tv_channels.clear()
        for window in windows:
            window.close()
            window.deleteLater()
        self.raise_()
        self.activateWindow()

    def sync_tv_channels(self):
        self.tv_channels.clear()
        for index, window in enumerate(self.tv_windows):
            item = self.grid.itemAt(index)
            tile = item.widget() if item else None
            window.show_live_frame(tile.image if tile else QImage())
            if tile:
                self.tv_channels[tile] = window

    def enter_mosaic_fullscreen(self):
        self.restore_maximized = self.window().isMaximized()
        self.set_mosaic_controls_visible(False)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.exit_fullscreen.setEnabled(True)
        self.set_immersive(True)
        self.presentation_changed.emit(True)
        self.window().showFullScreen()
        self.video_event_widget().schedule()

    def leave_mosaic_fullscreen(self):
        self.video_event.stop()
        self.set_immersive(False)
        self.exit_fullscreen.setEnabled(False)
        self.set_mosaic_controls_visible(True)
        self.layout.setContentsMargins(self.normal_margins)
        self.presentation_changed.emit(False)
        if self.restore_maximized:
            self.window().showMaximized()
        else:
            self.window().showNormal()

    def set_immersive(self, enabled):
        self.immersive = enabled
        if enabled:
            self.normal_grid_spacing = self.grid.spacing()
        self.grid.setSpacing(0 if enabled else self.normal_grid_spacing)
        for index in range(self.grid.count()):
            self.grid.itemAt(index).widget().set_immersive(enabled)

    def set_mosaic_controls_visible(self, visible):
        for widget in (self.connection_form, self.status, self.tabs, self.toolbar, self.sidebar):
            if widget is not None and not (self.embedded and widget is self.connection_form):
                widget.setVisible(visible and (not self.viewer or widget in (self.status, self.toolbar)))

    def update_controls(self):
        active = self.room is not None
        self.url.setEnabled(not active)
        self.token.setEnabled(not active)
        self.action.setText("Desconectar" if active else "Conectar")
        ui.button(self.action, "exit" if active else "signal", "danger" if active else "primary")
        if self.viewer:
            self.mosaics.setEnabled(not active)
            self.reload_mosaics.setEnabled(not active)
            self.action.setEnabled(active or self.mosaics.count() > 0)
            self.action.setText("Fechar mosaico" if active else "Abrir mosaico")

    async def start(self):
        room = rtc.Room()
        room.on("track_published", self.add_track)
        room.on("track_unpublished", self.remove_track)
        room.on("participant_disconnected", self.remove_participant)
        room.on("track_subscribed", self.start_reader)
        room.on("track_unsubscribed", self.stop_reader)
        credentials = None
        if self.viewer:
            mosaic = self.mosaics.currentData()
            if mosaic is None:
                raise ValueError("Escolha um mosaico.")
            result = await self.viewer_request("/viewer-token", "POST")
            credentials = (result["url"], result["token"])
            self.saved_channels = mosaic["channels"]
            self.mode.setCurrentIndex(self.LAYOUTS.index(tuple(mosaic["layout"])))
        elif self.embedded:
            self.status.setText("Solicitando acesso ao mosaico…")
            result = await self.viewer_request("/viewer-token", "POST")
            credentials = (result["url"], result["token"])
        await self.connect_room(room, credentials)
        if self.viewer:
            self.rebuild()
        for participant in room.remote_participants.values():
            for publication in participant.track_publications.values():
                self.add_track(publication, participant)
        self.status.setText("Conectado")

    def add_track(self, publication, participant):
        if publication.source != rtc.TrackSource.SOURCE_SCREENSHARE or publication.sid in self.publications:
            return
        self.publications[publication.sid] = publication
        self.identities[publication.sid] = participant.identity
        item = QListWidgetItem(ui.icon("screen", ui.CYAN), participant.name or participant.identity)
        item.setData(Qt.ItemDataRole.UserRole, publication.sid)
        self.sources.addItem(item)
        if self.viewer:
            self.rebuild()

    def remove_track(self, publication, participant):
        sid = publication.sid
        if self.publications.pop(sid, None) is None:
            return
        for channel, assigned_sid in list(self.assignments.items()):
            if assigned_sid == sid:
                del self.assignments[channel]
        self.identities.pop(sid, None)
        task = self.readers.get(sid)
        if task is not None:
            task.cancel()
        self.subscribed.discard(sid)
        for index in range(self.sources.count()):
            if self.sources.item(index).data(Qt.ItemDataRole.UserRole) == sid:
                self.sources.takeItem(index)
                break
        self.rebuild()

    def remove_participant(self, participant):
        for publication in participant.track_publications.values():
            if publication.sid in self.publications:
                self.remove_track(publication, participant)

    def open_source_menu(self, position):
        item = self.sources.itemAt(position)
        if item is None:
            return
        self.sources.setCurrentItem(item)
        sid = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self.sources)
        menu.aboutToHide.connect(menu.deleteLater)
        rows, cols = self.mode.currentData()
        for channel in range(rows * cols):
            action = menu.addAction(f"Canal {channel + 1}")
            action.setEnabled(self.assignments.get(channel) != sid)
            action.triggered.connect(lambda checked=False, index=channel: self.assign_source(index, sid))
        if sid in self.assignments.values():
            menu.addSeparator()
            menu.addAction("Remover do mosaico", lambda: self.unassign_source(sid))
        menu.popup(self.sources.viewport().mapToGlobal(position))

    def unassign_source(self, sid):
        for channel, assigned_sid in list(self.assignments.items()):
            if assigned_sid == sid:
                del self.assignments[channel]
                self.rebuild()
                return

    def assign_source(self, channel, sid):
        rows, cols = self.mode.currentData()
        if sid not in self.publications or not 0 <= channel < rows * cols:
            return
        if self.assignments.get(channel) == sid:
            return
        for previous, assigned_sid in list(self.assignments.items()):
            if assigned_sid == sid:
                del self.assignments[previous]
                break
        self.assignments[channel] = sid
        self.rebuild()

    def rebuild(self):
        previous = {sid: tile.image for sid, tile in self.tiles.items()}
        self.tiles.clear()
        while self.grid.count():
            self.grid.takeAt(0).widget().deleteLater()
        for index in range(4):
            self.grid.setRowStretch(index, 0)
            self.grid.setColumnStretch(index, 0)
        names = {
            item.data(Qt.ItemDataRole.UserRole): item.text()
            for item in (self.sources.item(i) for i in range(self.sources.count()))
        }
        assignments = self.assignments
        if self.viewer:
            ids = {identity: sid for sid, identity in self.identities.items()}
            assignments = {index: ids.get(identity) for index, identity in enumerate(self.saved_channels)}
        rows, cols = self.mode.currentData()
        for index in range(rows * cols):
            row, col = divmod(index, cols)
            tile = ChannelTile(index)
            tile.set_immersive(self.immersive)
            if self.viewer:
                tile.setAcceptDrops(False)
            else:
                tile.source_dropped.connect(self.assign_source)
            sid = assignments.get(index)
            tile.caption = f"Canal {index + 1} · {names.get(sid, 'Sem tela')}"
            if sid in self.publications:
                self.tiles[sid] = tile
                tile.image = previous.get(sid, QImage())
            self.grid.addWidget(tile, row, col)
            self.grid.setRowStretch(row, 1)
            self.grid.setColumnStretch(col, 1)
        wanted = set(self.tiles)
        for sid in self.subscribed - wanted:
            self.publications[sid].set_subscribed(False)
        for sid in wanted - self.subscribed:
            self.publications[sid].set_subscribed(True)
        self.subscribed = wanted
        if self.tv_windows:
            self.sync_tv_channels()

    def start_reader(self, track, publication, participant):
        sid = publication.sid
        previous = self.readers.get(sid)
        if previous is not None:
            previous.cancel()
        task = asyncio.create_task(self.read_video(sid, track))
        self.readers[sid] = task
        task.add_done_callback(lambda done: self.reader_finished(sid, done))

    def reader_finished(self, sid, task):
        if self.readers.get(sid) is task:
            self.readers.pop(sid)
        if not task.cancelled() and task.exception() is not None:
            self.status.setText(f"Erro ao receber vídeo: {task.exception()}")

    def stop_reader(self, track, publication, participant):
        task = self.readers.get(publication.sid)
        if task is not None:
            task.cancel()

    async def read_video(self, sid, track):
        stream = rtc.VideoStream(track, capacity=1, format=rtc.VideoBufferType.RGBA)
        try:
            async for event in stream:
                tile = self.tiles.get(sid)
                if tile is not None:
                    frame = event.frame
                    image = QImage(
                        frame.data, frame.width, frame.height, frame.width * 4, QImage.Format.Format_RGBA8888
                    )
                    snapshot = image.copy()
                    tile.show_frame(snapshot)
                    tv = self.tv_channels.get(tile)
                    if tv is not None:
                        tv.show_live_frame(snapshot)
        finally:
            await stream.aclose()

    async def shutdown(self):
        self.leave_tv_wall()
        if self.video_event is not None:
            self.video_event.stop()
        await super().shutdown()

    async def stop(self):
        await super().stop()
        tasks = list(self.readers.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.publications.clear()
        self.identities.clear()
        self.saved_channels = []
        self.assignments.clear()
        self.subscribed.clear()
        self.sources.clear()
        self.rebuild()


class ClientLogin(PairingClient):
    def __init__(self, args, auto=True):
        super().__init__()
        self.args = args
        self.window_client = None
        self.authenticated.connect(self.open_client)
        if auto and self.pairing().get("public_key"):
            QTimer.singleShot(0, self.pair_device)

    def open_client(self, pairing):
        self.window_client = ClientWindow(self.args, pairing)
        self.window_client.logout.connect(self.return_to_login)
        self.window_client.show()
        self.hide()

    def return_to_login(self):
        self.update_status()
        self.show()
        self.window_client.deleteLater()
        self.window_client = None


class ClientWindow(QWidget):
    logout = Signal()

    def __init__(self, args, pairing):
        super().__init__()
        self.setWindowTitle("Infinity · Cliente")
        self.resize(1080, 700)
        self.close_task = None
        self.closed = False
        self.switching = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setObjectName("root")
        layout.setSpacing(0)
        self.header, top = ui.panel("header", 0)
        top.setContentsMargins(24, 12, 24, 12)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.addTab(ui.icon("share", ui.CYAN), "Transmitir")
        self.tabs.addTab(ui.icon("grid", ui.CYAN), "Mosaico")
        self.switch = ui.button(QPushButton("Trocar servidor"), "exit")
        self.switch.clicked.connect(self.switch_server)
        top.addLayout(ui.row(ui.brand(), None, self.tabs, None, self.switch))
        layout.addWidget(self.header)
        pages = QStackedWidget()
        self.transmitter = Client(args, pairing)
        self.mosaic = Panel(args, embedded=True, pairing=pairing)
        pages.addWidget(self.transmitter)
        pages.addWidget(self.mosaic)
        self.tabs.currentChanged.connect(pages.setCurrentIndex)
        self.mosaic.presentation_changed.connect(self.set_presentation)
        layout.addWidget(pages, 1)

    def switch_server(self):
        self.switching = True
        self.close()

    def set_presentation(self, active):
        self.header.setVisible(not active)
        self.tabs.setVisible(not active)

    def closeEvent(self, event):
        if self.closed:
            event.accept()
            return
        event.ignore()
        if self.close_task is None:
            self.setEnabled(False)
            self.close_task = asyncio.create_task(self.finish_close())
            self.transmitter.close_task = self.close_task
            self.mosaic.close_task = self.close_task

    async def finish_close(self):
        try:
            await asyncio.gather(self.transmitter.shutdown(), self.mosaic.shutdown(), return_exceptions=True)
        finally:
            self.closed = True
            if self.switching:
                self.logout.emit()
            self.close()


def main():
    parser = argparse.ArgumentParser(description="Infinity")
    parser.add_argument("role", choices=["client", "panel", "viewer", "server"])
    parser.add_argument("--url", default=os.getenv("VMS_URL", "ws://127.0.0.1:7880"))
    parser.add_argument("--token", default=os.getenv("VMS_TOKEN", ""))
    parser.add_argument("--viewer-token", default=os.getenv("VMS_VIEWER_TOKEN", ""))
    parser.add_argument("--external", action="store_true", help="Administrar serviços iniciados separadamente")
    parser.add_argument("--database", type=Path, help="Banco do servidor gerenciado")
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    ui.install(app)
    loop = QEventLoop(app)
    asyncio.set_event_loop(loop)
    if args.role == "server":
        default = Path("pairing.sqlite3")
        if sys.platform == "win32" and not default.exists():
            default = Path(os.environ["LOCALAPPDATA"]) / "Spuzzle/Servidor/pairing.sqlite3"
        runtime = None if args.external else ServerRuntime(args.database or default)
        window = ServerWindow(args.url, runtime)
    elif args.role == "client":
        window = ClientLogin(args)
    else:
        window = Panel(args, viewer=args.role == "viewer")
    window.show()
    with loop:
        loop.run_forever()


if __name__ == "__main__":
    main()
