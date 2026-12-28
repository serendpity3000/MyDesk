from math import cos

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget


def _paper(painter: QPainter, rect: QRectF, color: str | QColor, radius: int = 5) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(rect, radius, radius)


def _shadow(painter: QPainter, rect: QRectF, radius: int = 6) -> None:
    for offset, opacity in ((8, 16), (5, 26), (2, 40)):
        _paper(painter, rect.translated(2, offset), QColor(85, 44, 17, opacity), radius)


def _memo_pad(painter: QPainter) -> None:
    painter.rotate(-7)
    pad = QRectF(-88, -61, 115, 121)
    _shadow(painter, pad)
    _paper(painter, pad, "#d99c4e")
    _paper(painter, pad.translated(0, -4), "#ffdb7d")
    _paper(painter, pad.translated(0, -8), "#ffebaa")
    _paper(painter, QRectF(-54, -75, 47, 15), "#fff6d4")
    painter.setPen(QPen(QColor("#927442"), 2))
    for y, length in ((-38, 68), (-23, 82), (-8, 75), (7, 48), (22, 38)):
        painter.drawLine(-73, y, -73 + length, y)
    painter.rotate(14)
    calendar = QRectF(3, -17, 90, 78)
    _shadow(painter, calendar)
    _paper(painter, calendar, "#fffdf7")
    _paper(painter, QRectF(3, -17, 90, 22), "#b64c35")
    for x in (23, 73):
        _paper(painter, QRectF(x - 3, -23, 6, 13), "#5b5148")
    painter.setPen(Qt.PenStyle.NoPen)
    for row in range(3):
        for column in range(5):
            color = "#b64c35" if (row, column) == (1, 2) else "#ddd6c6"
            _paper(painter, QRectF(15 + 14 * column, 14 + 14 * row, 9, 9), color, 2)


def _notebook(painter: QPainter) -> None:
    painter.rotate(8)
    cover = QRectF(-60, -67, 119, 132)
    _shadow(painter, cover, 8)
    _paper(painter, cover.translated(1, 4), "#143f40", 8)
    _paper(painter, cover.translated(0, 1), "#ffefca", 8)
    _paper(painter, cover.translated(0, -4), "#276864", 8)
    _paper(painter, QRectF(-60, -71, 16, 132), "#184946")
    _paper(painter, QRectF(-42, -69, 2, 129), "#4e8980", 1)
    _paper(painter, QRectF(-25, -45, 61, 35), "#fff3d6", 3)
    painter.setPen(QPen(QColor("#a49374"), 1.5))
    painter.drawLine(-15, -32, 26, -32)
    painter.drawLine(-15, -23, 18, -23)
    _paper(painter, QRectF(40, -71, 7, 132), "#143e3d", 2)
    _paper(painter, QRectF(5, 62, 13, 16), "#ce6645", 1)
    painter.setPen(QPen(QColor("#d4c498"), 2))
    painter.drawLine(-53, -64, -53, 55)


def _folder(painter: QPainter) -> None:
    painter.rotate(-5)
    folder = QRectF(-90, -43, 180, 105)
    _shadow(painter, folder, 9)
    _paper(painter, QRectF(-90, -57, 72, 36), "#b57930", 7)
    _paper(painter, folder, "#b57930", 8)
    _paper(painter, QRectF(-51, -55, 105, 94), "#ece2d1")
    painter.rotate(10)
    _paper(painter, QRectF(-38, -71, 102, 109), "#fffdf6")
    _paper(painter, QRectF(-25, -60, 39, 21), "#b44832", 3)
    painter.setPen(QColor("#ffffff"))
    painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
    painter.drawText(QRectF(-25, -60, 39, 21), Qt.AlignmentFlag.AlignCenter, "PDF")
    painter.setPen(QPen(QColor("#b1af9f"), 2))
    painter.drawLine(-25, -30, 46, -30)
    painter.drawLine(-25, -22, 36, -22)
    painter.rotate(-10)
    _paper(painter, QRectF(-90, -12, 180, 75), "#e8ae52", 8)
    _paper(painter, QRectF(-90, -15, 180, 72), "#f6c56e", 8)
    painter.setPen(QPen(QColor("#ffdc91"), 2))
    painter.drawLine(-81, -10, 81, -10)


def _timer(painter: QPainter) -> None:
    _shadow(painter, QRectF(-67, -57, 134, 132), 66)
    _paper(painter, QRectF(-17, -78, 34, 23), "#874638")
    _paper(painter, QRectF(-18, -79, 36, 12), "#cf6748")
    for radius, color in ((67, "#913f2b"), (64, "#c95a3d"), (54, "#813c29"), (51, "#fff7e3")):
        _paper(painter, QRectF(-radius, -radius + 5, 2 * radius, 2 * radius), color, radius)
    painter.translate(0, 5)
    for minute in range(60):
        width = 2.5 if minute % 5 == 0 else 1
        painter.setPen(QPen(QColor("#3d4a47"), width))
        painter.drawLine(0, -44, 0, -36 if minute % 5 == 0 else -40)
        painter.rotate(6)
    painter.setPen(QPen(QColor("#354440"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(0, 0, 18, -22)
    painter.drawLine(0, 0, -21, -7)
    _paper(painter, QRectF(-6, -6, 12, 12), "#b54d32", 6)
    painter.setPen(QPen(QColor("#235c57"), 4))
    painter.drawLine(85, -40, 85, -6)
    painter.drawLine(85, -40, 101, -32)
    _paper(painter, QRectF(70, -12, 17, 12), "#235c57", 6)


class DeskButton(QPushButton):
    def __init__(self, title: str, illustration) -> None:
        super().__init__(title)
        self.illustration = illustration
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(222, 132)
        self.setFont(QFont("Segoe UI", 12, QFont.Weight.DemiBold))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        if self.underMouse() or self.hasFocus():
            _paper(painter, bounds, QColor(255, 252, 239, 85), 14)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#155a55"), 3))
            painter.drawRoundedRect(bounds, 14, 14)
        caption = self.fontMetrics().height() + 12
        height = bounds.height() - caption
        scale = min(height / 175, bounds.width() / 240, 1.6)
        painter.save()
        painter.translate(bounds.center().x(), bounds.top() + height / 2 + (3 if self.isDown() else 0))
        painter.scale(scale, scale)
        self.illustration(painter)
        painter.restore()
        painter.setPen(QColor("#273f3c"))
        painter.drawText(QRectF(0, bounds.bottom() - caption, self.width(), caption),
                         Qt.AlignmentFlag.AlignCenter, self.text())


class Desk(QWidget):
    def __init__(self, titles: tuple[str, ...], show_page) -> None:
        super().__init__()
        self.setObjectName("desk")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 14, 24, 20)
        heading = QLabel("MyDesk")
        heading.setFont(QFont("Georgia", 25, QFont.Weight.Bold))
        heading.setStyleSheet("color: #39342b;")
        layout.addWidget(heading, alignment=Qt.AlignmentFlag.AlignCenter)
        grid = QGridLayout()
        grid.setSpacing(8)
        for position, (title, draw) in enumerate(zip(titles, (_memo_pad, _notebook, _folder, _timer))):
            button = DeskButton(title, draw)
            button.clicked.connect(lambda checked=False, page=position + 1: show_page(page))
            grid.addWidget(button, *divmod(position, 2))
        layout.addLayout(grid, stretch=1)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        oak = QLinearGradient(0, 0, 0, self.height())
        oak.setColorAt(0, "#edd1a7")
        oak.setColorAt(0.5, "#f4dfbd")
        oak.setColorAt(1, "#e8c69d")
        painter.fillRect(self.rect(), oak)
        # Subtle, deterministic grain stays in place as the window is resized.
        for y in range(0, self.height(), 5):
            wave = 7 * cos(y / 19)
            painter.setPen(QPen(QColor(144, 84, 45, 9 + y % 13), 0.8))
            grain = QPainterPath(QPointF(0, y))
            grain.cubicTo(self.width() * 0.25, y + wave, self.width() * 0.6, y - wave, self.width(), y)
            painter.drawPath(grain)
