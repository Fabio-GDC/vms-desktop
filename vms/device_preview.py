"""Prévia sob demanda da tela compartilhada por um computador autorizado."""
import asyncio
from time import monotonic

import aiohttp
from livekit import rtc
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel


class DevicePreview(QLabel):
    def __init__(self, request_token):
        super().__init__("Selecione um computador para ver a prévia.")
        self.request_token = request_token
        self.task = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setFixedHeight(185)
        self.setStyleSheet("background: #111827; color: #f8fafc; border-radius: 6px;")

    def select(self, identity):
        previous = self.task
        if previous and not previous.done() and not previous.cancelling():
            previous.cancel()
        if identity:
            self.setText("Conectando à prévia…")
            self.task = asyncio.create_task(self.watch(identity, previous))
        else:
            self.setText("Selecione um computador para ver a prévia.")

    async def watch(self, identity, previous):
        if previous:
            await asyncio.shield(asyncio.gather(previous, return_exceptions=True))
        room = rtc.Room()
        reader = None
        reading = None
        try:
            credentials = await self.request_token(f"/devices/{identity}/preview-token", "POST")
            await asyncio.wait_for(room.connect(credentials["url"], credentials["token"],
                                                rtc.RoomOptions(auto_subscribe=False)), timeout=12)
            selected = None
            while room.connection_state != rtc.ConnectionState.CONN_DISCONNECTED:
                participant = room.remote_participants.get(identity)
                publications = participant.track_publications.values() if participant else ()
                publication = next((item for item in publications
                                    if item.source == rtc.TrackSource.SOURCE_SCREENSHARE and not item.muted), None)
                if publication is not selected:
                    if selected is not None and selected in publications:
                        selected.set_subscribed(False)
                    selected = publication
                    if selected is not None:
                        selected.set_subscribed(True)
                        if selected.simulcasted:
                            selected.set_video_quality(rtc.VideoQuality.VIDEO_QUALITY_LOW)
                track = selected.track if selected else None
                if reader and (reader.done() or track is not reading):
                    reader.cancel()
                    await asyncio.gather(reader, return_exceptions=True)
                    reader = None
                if track is not None and reader is None:
                    reading = track
                    reader = asyncio.create_task(self.show_track(track))
                if track is None:
                    self.setText("Aguardando imagem…" if selected else "Computador sem transmissão no momento.")
                await asyncio.sleep(.25)
            self.setText("Conexão com a prévia encerrada.")
        except (aiohttp.ClientError, TimeoutError, ValueError, rtc.ConnectError) as exc:
            self.setText(f"Prévia indisponível. {exc}")
        finally:
            if reader:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
            await room.disconnect()

    async def show_track(self, track):
        stream = rtc.VideoStream(track, capacity=1, format=rtc.VideoBufferType.RGBA)
        last = 0
        try:
            async for event in stream:
                now = monotonic()
                if now - last < .1:
                    continue
                last = now
                frame = event.frame
                image = QImage(frame.data, frame.width, frame.height, frame.width * 4,
                               QImage.Format.Format_RGBA8888)
                self.setPixmap(QPixmap.fromImage(image.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                             Qt.TransformationMode.SmoothTransformation)))
        finally:
            await stream.aclose()
