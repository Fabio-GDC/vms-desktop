"""Reprodução periódica de vídeo local sobre o mosaico em tela cheia."""
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QSpinBox,
)

from vms import theme as ui


class VideoEventSettings(QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle("Evento de vídeo")
        self.resize(560, 270)
        self.enabled = QCheckBox("Reproduzir durante a tela cheia")
        self.enabled.setChecked(settings.value("enabled", False, type=bool))
        self.file = QLineEdit(settings.value("file", "", type=str))
        self.file.setReadOnly(True)
        choose = QPushButton("Escolher vídeo…")
        choose.clicked.connect(self.choose_file)
        file_row = QHBoxLayout()
        file_row.addWidget(self.file, 1)
        file_row.addWidget(choose)
        self.interval = QSpinBox()
        self.interval.setRange(1, 1440)
        self.interval.setSuffix(" min")
        self.interval.setValue(settings.value("interval_minutes", 5, type=int))
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        ui.button(buttons.button(QDialogButtonBox.StandardButton.Save), None, "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form = QFormLayout(self)
        form.setSpacing(14)
        form.setContentsMargins(24, 22, 24, 22)
        form.addRow(ui.row(ui.glyph("play"), ui.label("Evento de vídeo", "section"), None))
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow(self.enabled)
        form.addRow("Arquivo de vídeo", file_row)
        form.addRow("Intervalo entre exibições", self.interval)
        form.addRow(self.feedback)
        form.addRow(buttons)

    def choose_file(self):
        dialog = QFileDialog(self, "Escolher vídeo", self.file.text())
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setNameFilters(["Vídeos (*.mp4 *.mov *.mkv *.webm *.avi *.m4v)", "Todos os arquivos (*)"])
        dialog.fileSelected.connect(self.file.setText)
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def accept(self):
        if self.enabled.isChecked() and not (self.file.text() and Path(self.file.text()).is_file()):
            self.feedback.setText("Escolha um arquivo de vídeo disponível neste computador.")
            return
        super().accept()


class MosaicVideoEvent(QVideoWidget):
    playing_changed = Signal(bool)
    failed = Signal(str)
    wall_frame = Signal(QImage)

    def __init__(self):
        super().__init__()
        self.settings = QSettings("Spuzzle", "VMS Desktop")
        self.settings.beginGroup("mosaic_video_event")
        self.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        self.setStyleSheet("background: black;")
        self.player = QMediaPlayer(self)
        self.player.setVideoOutput(self)
        self.wall_sink = QVideoSink(self)
        self.wall_sink.videoFrameChanged.connect(self.forward_wall_frame)
        self.player.mediaStatusChanged.connect(self.media_status_changed)
        self.player.errorOccurred.connect(self.playback_error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.play)
        self.playing = False

    def set_wall_output(self, enabled):
        if enabled:
            self.player.setVideoSink(self.wall_sink)
        else:
            self.player.setVideoOutput(self)

    def forward_wall_frame(self, frame):
        if self.playing and frame.isValid():
            self.wall_frame.emit(frame.toImage())

    def configure(self):
        dialog = VideoEventSettings(self.window(), self.settings)
        dialog.accepted.connect(lambda: self.save(dialog))
        dialog.finished.connect(dialog.deleteLater)
        dialog.open()

    def save(self, dialog):
        self.settings.setValue("enabled", dialog.enabled.isChecked())
        self.settings.setValue("file", dialog.file.text())
        self.settings.setValue("interval_minutes", dialog.interval.value())
        self.settings.sync()

    def schedule(self):
        if self.settings.value("enabled", False, type=bool):
            self.timer.start(self.settings.value("interval_minutes", 5, type=int) * 60_000)

    def play(self):
        path = self.settings.value("file", "", type=str)
        if not path or not Path(path).is_file():
            self.failed.emit("O arquivo do evento de vídeo não está disponível.")
            return
        self.playing = True
        self.playing_changed.emit(True)
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.play()

    def stop(self):
        self.timer.stop()
        if self.playing:
            self.playing = False
            self.player.stop()
            self.player.setSource(QUrl())
            self.playing_changed.emit(False)

    def media_status_changed(self, status):
        if self.playing and status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.stop()
            self.schedule()

    def playback_error(self, error, message):
        if self.playing:
            self.stop()
            self.failed.emit(f"Erro no evento de vídeo: {message}")
