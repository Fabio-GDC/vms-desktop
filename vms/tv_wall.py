"""Janelas de exibição que compartilham um único quadro de vídeo."""
from PySide6.QtCore import QRect, QSettings, QTimer, Qt, Signal
from PySide6.QtGui import QImage, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QPushButton,
    QScrollArea, QSpinBox, QWidget,
)
from vms import theme as ui


def wall_regions(rows, columns, width, height, horizontal_gap, vertical_gap):
    canvas = QRect(0, 0, columns * width + (columns - 1) * horizontal_gap,
                   rows * height + (rows - 1) * vertical_gap)
    regions = [
        QRect(column * (width + horizontal_gap), row * (height + vertical_gap), width, height)
        for row in range(rows) for column in range(columns)
    ]
    return canvas, regions


class TvWallSetup(QDialog):
    def __init__(self, owner, screens, rows, columns):
        super().__init__(owner)
        self.setWindowTitle("Configurar painel de TVs")
        self.screens = screens
        self.rows = rows
        self.columns = columns
        self.settings = QSettings("Spuzzle", "VMS Desktop")
        self.settings.beginGroup(f"tv_wall/{rows}x{columns}")
        saved = self.settings.value("screens", [], type=list)
        self.selectors = []
        self.identifiers = []
        self.identify_timer = QTimer(self)
        self.identify_timer.setSingleShot(True)
        self.identify_timer.timeout.connect(self.hide_identifiers)
        form = QFormLayout(self)
        form.setContentsMargins(24, 22, 24, 22)
        form.setSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.resize(520, 510)
        identify = QPushButton("Identificar TVs")
        identify.clicked.connect(self.identify_screens)
        form.addRow(ui.row(ui.glyph("grid"), ui.label("Painel de TVs", "section"), None, identify))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(155)
        mapping = QWidget()
        selectors = QFormLayout(mapping)
        selectors.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        selectors.setContentsMargins(0, 0, 6, 0)
        scroll.setWidget(mapping)
        form.addRow(scroll)
        for channel in range(rows * columns):
            selector = QComboBox()
            for index, screen in enumerate(screens):
                selector.addItem(f"TV {index + 1} · {screen.name()}", screen.name())
            saved_index = selector.findData(saved[channel]) if channel < len(saved) else -1
            selector.setCurrentIndex(saved_index if saved_index >= 0 else channel)
            row, column = divmod(channel, columns)
            selectors.addRow(f"Linha {row + 1}, coluna {column + 1}", selector)
            self.selectors.append(selector)
        self.horizontal_gap = self.gap_input("horizontal_gap")
        self.vertical_gap = self.gap_input("vertical_gap")
        form.addRow("Compensação horizontal", self.horizontal_gap)
        form.addRow("Compensação vertical", self.vertical_gap)
        self.feedback = QLabel("Ajuste o espaço entre TVs em pixels da área de exibição de referência.")
        self.feedback.setWordWrap(True)
        form.addRow(self.feedback)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        start = buttons.addButton("Iniciar painel", QDialogButtonBox.ButtonRole.AcceptRole)
        ui.button(start, "play", "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        start.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.finished.connect(self.hide_identifiers)

    def gap_input(self, key):
        control = QSpinBox()
        control.setRange(0, 2000)
        control.setSuffix(" px")
        control.setValue(self.settings.value(key, 0, type=int))
        return control

    def identify_screens(self):
        self.hide_identifiers()
        for index, screen in enumerate(self.screens, 1):
            label = QLabel(f"TV {index}", self, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet("background: #171717; color: white; font-size: 40px;")
            label.resize(220, 100)
            label.winId()
            label.windowHandle().setScreen(screen)
            label.move(screen.geometry().center() - label.rect().center())
            label.show()
            self.identifiers.append(label)
        self.identify_timer.start(3000)

    def hide_identifiers(self):
        for label in self.identifiers:
            label.hide()
            label.deleteLater()
        self.identifiers.clear()

    def accept(self):
        indices = [selector.currentIndex() for selector in self.selectors]
        if -1 in indices or len(set(indices)) != len(indices):
            self.feedback.setText("Escolha uma TV diferente para cada posição.")
            return
        self.selected_screens = [self.screens[index] for index in indices]
        self.settings.setValue("screens", [screen.name() for screen in self.selected_screens])
        self.settings.setValue("horizontal_gap", self.horizontal_gap.value())
        self.settings.setValue("vertical_gap", self.vertical_gap.value())
        super().accept()


class TvScreen(QWidget):
    exit_requested = Signal()

    def __init__(self, owner, screen, canvas, viewport):
        super().__init__(owner, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.canvas = canvas
        self.viewport = viewport
        self.live_image = QImage()
        self.event_image = QImage()
        self.event_active = False
        shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        shortcut.activated.connect(self.exit_requested)
        self.winId()
        self.windowHandle().setScreen(screen)
        self.setGeometry(screen.geometry())

    def set_event(self, active):
        self.event_active = active
        if not active:
            self.event_image = QImage()
        self.update()

    def show_event_frame(self, image):
        self.event_image = image
        self.update()

    def show_live_frame(self, image):
        self.live_image = image
        if not self.event_active:
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        image = self.event_image if self.event_active else self.live_image
        if image.isNull():
            return
        if self.event_active:
            painter.scale(self.width() / self.viewport.width(), self.height() / self.viewport.height())
            area = QRect(-self.viewport.topLeft(), self.canvas.size())
        else:
            area = self.rect()
        size = image.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        target = QRect(
            area.x() + (area.width() - size.width()) // 2,
            area.y() + (area.height() - size.height()) // 2,
            size.width(), size.height(),
        )
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(target, image)
