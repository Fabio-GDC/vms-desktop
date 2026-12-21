"""Identidade visual compartilhada do Infinity."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget,
)

ASSETS = Path(__file__).with_name("assets")
CYAN = "#55d9f5"
MINT = "#57e6b0"
BLUE = "#7ca6ff"
MUTED = "#a2b1c6"

# Traços de 24 unidades, renderizados em alta densidade no tamanho de uso.
PATHS = {
    "screen": "M5 4h14q2 0 2 2v9q0 2-2 2H5q-2 0-2-2V6q0-2 2-2z M12 17v4m-4 0h8",
    "share": "M7 18H5q-2 0-2-2V6q0-2 2-2h14q2 0 2 2v10q0 2-2 2h-2 M12 21V9m-4 4 4-4 4 4",
    "grid": "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
    "network": "M9 3h6v6H9z M3 16h6v5H3z M15 16h6v5h-6z M12 9v4 M6 16v-3h12v3",
    "key": "M14 14a6 6 0 1 0-4-4l-7 7v4h4v-3h3v-2l2-2z M16 8h.6",
    "users": "M14 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0z M3 21v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2 M17 5a3 3 0 0 1 0 6 M19 15q3 1 3 5",
    "copy": "M10 8h9q2 0 2 2v9q0 2-2 2h-9q-2 0-2-2v-9q0-2 2-2z M15 5q0-2-2-2H5q-2 0-2 2v8q0 2 2 2",
    "refresh": "M20 10a8 8 0 1 0-1 7 M20 4v6h-6",
    "arrow": "M4 12h15m-6-6 6 6-6 6",
    "exit": "M10 4H5q-2 0-2 2v12q0 2 2 2h5 M9 12h12m-5-5 5 5-5 5",
    "expand": "M9 4H4v5m11-5h5v5M4 15v5h5m11-5v5h-5",
    "play": "M6 4v16l14-8z",
    "pulse": "M2 12h5l3-8 4 16 3-8h5",
    "server": "M5 4h14q2 0 2 2v3q0 2-2 2H5q-2 0-2-2V6q0-2 2-2z M5 14h14q2 0 2 2v2q0 2-2 2H5q-2 0-2-2v-2q0-2 2-2z M7 7.5h1M7 17h1",
    "lock": "M6 10h12q2 0 2 2v7q0 2-2 2H6q-2 0-2-2v-7q0-2 2-2z M8 10V7a4 4 0 1 1 8 0v3m-4 4v3",
    "signal": "M10 12a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M7 7a7 7 0 0 0 0 10 M17 7a7 7 0 0 1 0 10 M4 4a11 11 0 0 0 0 16 M20 4a11 11 0 0 1 0 16",
    "plus": "M5 12h14M12 5v14",
    "stop": "M6 6h12v12H6z",
    "tune": "M3 7h4m4 0h10M3 17h10m4 0h4 M7 7a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M13 17a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
}


@lru_cache(maxsize=120)
def icon(name, color=MUTED, size=18):
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
        <path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.8"
              stroke-linecap="round" stroke-linejoin="round"/></svg>'''
    pix = QPixmap(size * 3, size * 3)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


@lru_cache
def logo():
    return QPixmap(str(ASSETS / "infinity.png"))


def mark(size):
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    frame = QRectF(0, 0, size, size)
    mask = QPainterPath()
    mask.addRoundedRect(frame, size * .23, size * .23)
    painter.setClipPath(mask)
    painter.drawPixmap(frame, logo(), QRectF(112, 43, 800, 800))
    painter.end()
    return pix


def install(app):
    app.setApplicationName("Infinity")
    app.setApplicationDisplayName("Infinity")
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(mark(256)))
    palette = app.palette()
    for role, color in {
        "Window": "#0b101a", "WindowText": "#f1f5fc", "Text": "#eff4fc",
        "Base": "#101722", "AlternateBase": "#151e2d", "Button": "#202b3b",
        "ButtonText": "#edf4ff", "Highlight": "#285777", "HighlightedText": "#ffffff",
        "PlaceholderText": "#8293ac", "ToolTipBase": "#182230", "ToolTipText": "#f0f5fa",
    }.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    app.setPalette(palette)
    font = app.font()
    font.setPixelSize(14)
    app.setFont(font)
    app.setStyleSheet((ASSETS / "infinity.qss").read_text(encoding="utf-8")
                      .replace("@assets", ASSETS.as_posix()))


def role(widget, name):
    widget.setObjectName(name)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    return widget


def label(text, style="muted", wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(style)
    widget.setWordWrap(wrap)
    return widget


def glyph(name, color=CYAN, size=20):
    widget = QLabel()
    widget.setPixmap(icon(name, color, size).pixmap(QSize(size, size), 2))
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.setFixedSize(size + 2, size + 2)
    return widget


def button(widget, name=None, style="secondary"):
    role(widget, style)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if name:
        color = {"primary": "#06192a", "danger": "#ff8b98", "link": CYAN}.get(style, "#c9d9ec")
        widget.setIcon(icon(name, color))
        widget.setIconSize(QSize(17, 17))
    return widget


def row(*items, gap=10):
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(gap)
    for widget in items:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    return layout


def panel(name="card", padding=20, spacing=12):
    container = QFrame()
    container.setObjectName(name)
    layout = QVBoxLayout(container)
    layout.setContentsMargins(padding, padding, padding, padding)
    layout.setSpacing(spacing)
    return container, layout


def field(layout, text, widget):
    caption = label(text, "field")
    caption.setBuddy(widget)
    layout.addWidget(caption)
    layout.addWidget(widget)


def brand():
    group = QWidget()
    emblem = QLabel()
    emblem.setPixmap(mark(144).scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation))
    emblem.setScaledContents(True)
    emblem.setFixedSize(46, 46)
    words = QVBoxLayout()
    words.setSpacing(2)
    words.addWidget(label("INFINITY", "brand"))
    words.addWidget(label("MATRIX BROADCAST", "signature"))
    layout = row(emblem)
    layout.addLayout(words)
    group.setLayout(layout)
    return group


def leading(field, name):
    action = field.addAction(icon(name), QLineEdit.ActionPosition.LeadingPosition)
    action.setEnabled(False)


class Artwork(QWidget):
    """Exibe a arte quadrada original sem deformar a marca ao redimensionar."""
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#080c16"))
        size = min(self.width(), self.height())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap((self.width()-size)//2, (self.height()-size)//2, size, size, logo())


class Message(QLabel):
    """Feedback textual que não reserva espaço quando está vazio."""
    def __init__(self):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.hide()

    def setText(self, text):
        super().setText(text)
        if text.startswith(("Erro", "Não foi", "Falha", "Sem resposta", "Porta ocupada", "Parado")):
            style = "error"
        elif text.startswith(("Respondendo", "Em execução", "Transmissão iniciada", "Conectado",
                              "Transmitindo", "Chave copiada", "Serviços reiniciados", "URL copiada")):
            style = "good"
        else:
            style = "muted"
        role(self, style)
        self.setVisible(bool(text))

    def clear(self):
        self.setText("")


def rule():
    line = QFrame()
    line.setObjectName("rule")
    return line
