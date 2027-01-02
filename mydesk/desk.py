from datetime import datetime
from math import cos
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .memo_board import board_order, tear_off
from .notebook_covers import NotebookStack
from .sticky import StickyNote
from .storage import Memo, StorageError, document_count, list_board_memos


def _paper(painter: QPainter, rect: QRectF, color: str | QColor, radius: int = 5) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(rect, radius, radius)


def _shadow(painter: QPainter, rect: QRectF, radius: int = 6) -> None:
    for offset, opacity in ((8, 16), (5, 26), (2, 40)):
        _paper(painter, rect.translated(2, offset), QColor(85, 44, 17, opacity), radius)


def _folder(painter: QPainter, count: int) -> None:
    painter.rotate(-5)
    folder = QRectF(-90, -43, 180, 105)
    _shadow(painter, folder, 9)
    _paper(painter, QRectF(-90, -57, 72, 36), "#b57930", 7)
    _paper(painter, folder, "#b57930", 8)
    sheets = min(count, 5)
    for index in range(sheets):
        painter.save()
        painter.rotate(5 + (index - sheets + 1) * 4)
        paper = QRectF(-51 + 7 * (index - sheets + 1), -71 + 3 * (sheets - index - 1), 104, 105)
        _paper(painter, paper, "#fffdf6" if index == sheets - 1 else "#ede5d8", 3)
        painter.setPen(QPen(QColor("#d1c5b6"), 1))
        painter.drawRoundedRect(paper, 3, 3)
        if index == sheets - 1:
            _paper(painter, QRectF(-40, -60, 38, 21), "#b44832", 3)
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            painter.drawText(QRectF(-40, -60, 38, 21), Qt.AlignmentFlag.AlignCenter, "PDF")
            painter.setPen(QPen(QColor("#b1af9f"), 2))
            painter.drawLine(-40, -30, 33, -30)
            painter.drawLine(-40, -22, 24, -22)
        painter.restore()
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


class DocumentFolder(DeskButton):
    def __init__(self, title: str, database_path: Path) -> None:
        self.count = 0
        self.database_path = database_path
        self.title = title
        super().__init__(title, lambda painter: _folder(painter, self.count))

    def refresh(self) -> None:
        try:
            self.count = document_count(self.database_path)
        except StorageError as error:
            self.setText(self.title)
            self.setToolTip(str(error))
            return
        self.setText(f"{self.title} ({self.count})")
        self.setToolTip("Open document library")
        self.update()


class MemoCorner(QWidget):
    removed = Signal()

    def __init__(self, database_path: Path, open_memos) -> None:
        super().__init__()
        self.database_path = database_path
        self.open_memos = open_memos
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notes = []
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(2)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        self.grid.setRowStretch(0, 1)
        self.grid.setRowStretch(1, 1)
        self.view_all = QPushButton("View all memos")
        self.view_all.clicked.connect(lambda: self.open_memos(None))
        self.grid.addWidget(self.view_all, 2, 0, 1, 2, Qt.AlignmentFlag.AlignCenter)
        self.notice = QLabel("Restore within 14 days in the rubbish bin.")
        self.notice.setWordWrap(True)
        self.notice.hide()
        self.grid.addWidget(self.notice, 3, 0, 1, 2, Qt.AlignmentFlag.AlignCenter)
        self.empty = QLabel("Your desk is clear")
        self.grid.addWidget(self.empty, 0, 0, 2, 2, Qt.AlignmentFlag.AlignCenter)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(30_000)
        self.refresh_timer.timeout.connect(self.refresh)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_timer.start()

    def hideEvent(self, event) -> None:
        self.refresh_timer.stop()
        super().hideEvent(event)

    def refresh(self) -> None:
        now = datetime.now()
        try:
            memos = list_board_memos(self.database_path, intended_on=now.date())
        except StorageError:
            self._display([])
            self.empty.setText("Could not load memos")
            self.view_all.setText("Open memo board")
            return

        selected = board_order(memos, now)[:4]
        label = f"View all · {len(memos)}" if len(memos) > 4 else "Memo board"
        if self.view_all.text() != label:
            self.view_all.setText(label)
        if self.empty.text() != "Your desk is clear":
            self.empty.setText("Your desk is clear")
        self._display(selected)

    def _display(self, memos: list[Memo]) -> None:
        if memos == [note.memo for note in self.notes]:
            return
        previous = {note.memo.id: note for note in self.notes}
        for note in self.notes:
            self.grid.removeWidget(note)
        self.notes.clear()
        self.empty.setVisible(not memos)
        for index, memo in enumerate(memos):
            note = previous.get(memo.id)
            if note is None or note.memo != memo:
                note = StickyNote(memo, compact=True, tear_off=self.tear_off)
                note.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                note.clicked.connect(lambda checked=False, item=memo: self.open_memos(item))
            else:
                del previous[memo.id]
            self.grid.addWidget(note, *divmod(index, 2))
            self.notes.append(note)
        for note in previous.values():
            note.hide()
            note.deleteLater()

    def tear_off(self, note: StickyNote) -> None:
        peel = tear_off(self.database_path, note, self)
        if peel is not None:
            self.notice.show()
            self.refresh()
            self.removed.emit()
            peel.raise_()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.open_memos(None)
        else:
            super().mouseReleaseEvent(event)


class Desk(QWidget):
    def __init__(
        self, titles: tuple[str, ...], show_page, database_path: Path, open_memos, open_notebook
    ) -> None:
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
        self.memo_corner = MemoCorner(database_path, open_memos)
        grid.addWidget(self.memo_corner, 0, 0)
        grid.setColumnStretch(0, 6)
        grid.setColumnStretch(1, 4)
        grid.setRowStretch(0, 6)
        grid.setRowStretch(1, 4)
        self.notebook_stack = NotebookStack(database_path, open_notebook)
        grid.addWidget(self.notebook_stack, 0, 1)
        self.document_folder = DocumentFolder(titles[2], database_path)
        self.document_folder.clicked.connect(lambda: show_page(3))
        grid.addWidget(self.document_folder, 1, 0)
        timer = DeskButton(titles[3], _timer)
        timer.clicked.connect(lambda: show_page(4))
        grid.addWidget(timer, 1, 1)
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
