import argparse
import asyncio
import os
import sys
from time import monotonic
from urllib.parse import urlsplit

from livekit import rtc
from PySide6.QtCore import QMimeData, QRect, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QImage, QKeySequence, QPainter, QShortcut
from PySide6.QtMultimedia import QMediaCaptureSession, QScreenCapture, QVideoSink, QWindowCapture
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QStackedWidget, QTabBar, QVBoxLayout, QWidget,
)
from qasync import QEventLoop

from vms.pairing_ui import PairingAdmin, PairingClient, pairing_request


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
        painter.fillRect(self.rect(), self.background)
        if not self.image.isNull():
            size = self.image.size().scaled(self.size(), self.aspect_mode)
            x = (self.width() - size.width()) // 2
            y = (self.height() - size.height()) // 2
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(QRect(x, y, size.width(), size.height()), self.image)
        if self.show_caption and self.caption:
            painter.fillRect(0, self.height() - 24, self.width(), 24, QColor(17, 24, 39, 225))
            painter.setPen(QColor("#f8fafc"))
            caption = self.fontMetrics().elidedText(self.caption, Qt.TextElideMode.ElideRight, self.width() - 16)
            painter.drawText(8, self.height() - 7, caption)


class Desktop(QWidget):
    def __init__(self, args):
        super().__init__()
        self.room = None
        self.operation = None
        self.close_task = None
        self.closed = False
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
        self.status = QLabel("Desconectado")
        self.status.setWordWrap(True)
        self.layout.addWidget(self.status)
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

    async def finish_close(self):
        if self.operation is not None and not self.operation.done():
            self.operation.cancel()
            await asyncio.gather(self.operation, return_exceptions=True)
        try:
            await self.stop()
        finally:
            self.closed = True
            self.close()


class Client(Desktop):
    FRAME_RATE = 30

    def __init__(self, args):
        super().__init__(args)
        self.setWindowTitle("VMS Desktop · Transmissor")
        self.resize(720, 560)
        self.pairing_ui = PairingClient()
        self.layout.addWidget(self.pairing_ui)
        row = QHBoxLayout()
        self.sources = QComboBox()
        self.refresh = QPushButton("Atualizar fontes")
        self.refresh.clicked.connect(self.load_sources)
        row.addWidget(QLabel("Fonte"))
        row.addWidget(self.sources, 1)
        row.addWidget(self.refresh)
        self.layout.addLayout(row)
        quality_row = QHBoxLayout()
        self.quality = QComboBox()
        self.quality.addItem("1080p · até 30 fps", (1920, 1080, 6_000_000))
        self.quality.addItem("720p · até 30 fps", (1280, 720, 3_000_000))
        quality_row.addWidget(QLabel("Qualidade"))
        quality_row.addWidget(self.quality, 1)
        self.layout.addLayout(quality_row)
        self.preview = VideoTile()
        self.layout.addWidget(self.preview, 1)
        self.layout.addWidget(self.action)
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
            self.sources.addItem(f"Tela {number} · {screen.name()}", ("screen", screen))
        for window in QWindowCapture.capturableWindows():
            self.sources.addItem(f"Janela · {window.description()}", ("window", window))

    def update_controls(self):
        active = self.room is not None
        self.sources.setEnabled(not active)
        self.refresh.setEnabled(not active)
        self.quality.setEnabled(not active)
        self.pairing_ui.setEnabled(not active)
        self.url.setEnabled(not active)
        self.token.setEnabled(not active)
        self.action.setText("Parar transmissão" if active else "Transmitir")

    async def start(self):
        selection = self.sources.currentData()
        if selection is None:
            raise ValueError("Selecione uma tela ou janela.")
        kind, target = selection
        credentials = None
        pairing = self.pairing_ui.pairing()
        if pairing and not self.token.text().strip():
            self.status.setText("Solicitando acesso…")
            result = await pairing_request(pairing["service"], "/token", "POST", pairing["credential"])
            credentials = (result["url"], result["token"])
        await self.connect_room(rtc.Room(), credentials)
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
    def __init__(self, args):
        super().__init__(args)
        self.setWindowTitle("VMS Desktop · Central")
        self.resize(1080, 700)
        self.publications = {}
        self.readers = {}
        self.tiles = {}
        self.assignments = {}
        self.subscribed = set()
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
        pages.addWidget(PairingAdmin())
        self.tabs.currentChanged.connect(pages.setCurrentIndex)
        self.layout.addWidget(pages, 1)
        self.toolbar = QWidget()
        toolbar = QHBoxLayout(self.toolbar)
        toolbar.setContentsMargins(0, 0, 0, 0)
        self.mode = QComboBox()
        for rows, cols in ((1, 1), (1, 2), (2, 2), (4, 4)):
            self.mode.addItem(f"{rows}×{cols}", (rows, cols))
        self.mode.setCurrentIndex(2)
        self.mode.currentIndexChanged.connect(self.rebuild)
        toolbar.addWidget(QLabel("Layout"))
        toolbar.addWidget(self.mode)
        toolbar.addStretch()
        fullscreen = QPushButton("Tela cheia")
        fullscreen.setToolTip("Exibir apenas o mosaico. Pressione Esc para sair.")
        fullscreen.clicked.connect(self.enter_mosaic_fullscreen)
        toolbar.addWidget(fullscreen)
        toolbar.addWidget(self.action)
        mosaic_layout.addWidget(self.toolbar)
        body = QHBoxLayout()
        self.sidebar = QWidget()
        sidebar = QVBoxLayout(self.sidebar)
        sidebar.setContentsMargins(0, 0, 0, 0)
        sidebar.addWidget(QLabel("Telas disponíveis"))
        self.sources = ScreenList()
        self.sources.setFixedWidth(210)
        self.sources.setDragEnabled(True)
        self.sources.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sources.customContextMenuRequested.connect(self.open_source_menu)
        sidebar.addWidget(self.sources)
        body.addWidget(self.sidebar)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.normal_grid_spacing = self.grid.spacing()
        self.immersive = False
        body.addLayout(self.grid, 1)
        mosaic_layout.addLayout(body, 1)
        self.restore_maximized = False
        self.normal_margins = self.layout.contentsMargins()
        self.exit_fullscreen = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.exit_fullscreen.setEnabled(False)
        self.exit_fullscreen.activated.connect(self.leave_mosaic_fullscreen)
        self.update_controls()
        self.rebuild()

    def enter_mosaic_fullscreen(self):
        self.restore_maximized = self.isMaximized()
        self.set_mosaic_controls_visible(False)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.exit_fullscreen.setEnabled(True)
        self.set_immersive(True)
        self.showFullScreen()

    def leave_mosaic_fullscreen(self):
        self.set_immersive(False)
        self.exit_fullscreen.setEnabled(False)
        self.set_mosaic_controls_visible(True)
        self.layout.setContentsMargins(self.normal_margins)
        if self.restore_maximized:
            self.showMaximized()
        else:
            self.showNormal()

    def set_immersive(self, enabled):
        self.immersive = enabled
        if enabled:
            self.normal_grid_spacing = self.grid.spacing()
        self.grid.setSpacing(0 if enabled else self.normal_grid_spacing)
        for index in range(self.grid.count()):
            self.grid.itemAt(index).widget().set_immersive(enabled)

    def set_mosaic_controls_visible(self, visible):
        for widget in (self.connection_form, self.status, self.tabs, self.toolbar, self.sidebar):
            widget.setVisible(visible)

    def update_controls(self):
        active = self.room is not None
        self.url.setEnabled(not active)
        self.token.setEnabled(not active)
        self.action.setText("Desconectar" if active else "Conectar")

    async def start(self):
        room = rtc.Room()
        room.on("track_published", self.add_track)
        room.on("track_unpublished", self.remove_track)
        room.on("participant_disconnected", self.remove_participant)
        room.on("track_subscribed", self.start_reader)
        room.on("track_unsubscribed", self.stop_reader)
        await self.connect_room(room)
        for participant in room.remote_participants.values():
            for publication in participant.track_publications.values():
                self.add_track(publication, participant)
        self.status.setText("Conectado")

    def add_track(self, publication, participant):
        if publication.source != rtc.TrackSource.SOURCE_SCREENSHARE or publication.sid in self.publications:
            return
        self.publications[publication.sid] = publication
        item = QListWidgetItem(participant.name or participant.identity)
        item.setData(Qt.ItemDataRole.UserRole, publication.sid)
        self.sources.addItem(item)

    def remove_track(self, publication, participant):
        sid = publication.sid
        if self.publications.pop(sid, None) is None:
            return
        for channel, assigned_sid in list(self.assignments.items()):
            if assigned_sid == sid:
                del self.assignments[channel]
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
        rows, cols = self.mode.currentData()
        for index in range(rows * cols):
            row, col = divmod(index, cols)
            tile = ChannelTile(index)
            tile.set_immersive(self.immersive)
            tile.source_dropped.connect(self.assign_source)
            sid = self.assignments.get(index)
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
                    tile.show_frame(image.copy())
        finally:
            await stream.aclose()

    async def stop(self):
        await super().stop()
        tasks = list(self.readers.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.publications.clear()
        self.assignments.clear()
        self.subscribed.clear()
        self.sources.clear()
        self.rebuild()


def main():
    parser = argparse.ArgumentParser(description="VMS Desktop")
    parser.add_argument("role", choices=["client", "panel"])
    parser.add_argument("--url", default=os.getenv("VMS_URL", "ws://127.0.0.1:7880"))
    parser.add_argument("--token", default=os.getenv("VMS_TOKEN", ""))
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    loop = QEventLoop(app)
    asyncio.set_event_loop(loop)
    window = Client(args) if args.role == "client" else Panel(args)
    window.show()
    with loop:
        loop.run_forever()


if __name__ == "__main__":
    main()
