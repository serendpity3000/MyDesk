from html import escape
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QTextOption
from PySide6.QtWidgets import (
    QLabel, QPushButton, QStyledItemDelegate, QStyle, QVBoxLayout, QWidget,
)

from .storage import NotebookCover, StorageError, list_notebook_covers
from .typography import ui_font


NOTEBOOK_ID = Qt.ItemDataRole.UserRole
COVER_COLOR = Qt.ItemDataRole.UserRole + 1


def _ink(color: QColor) -> QColor:
    def linear(value: float) -> float:
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    brightness = 0.2126 * linear(color.redF()) + 0.7152 * linear(color.greenF()) + 0.0722 * linear(color.blueF())
    return QColor("#ffffff" if brightness < 0.179 else "#000000")


def paint_cover(painter: QPainter, rect: QRectF, title: str, color: QColor, *, stacked: bool) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    book = rect.adjusted(4, 3, -5, -8)
    painter.setBrush(QColor(62, 38, 19, 48))
    painter.drawRoundedRect(book.translated(2, 6), 6, 6)
    painter.setBrush(color.darker(135))
    painter.drawRoundedRect(book.translated(0, 4), 5, 5)
    painter.setBrush(QColor("#f9edd3"))
    painter.drawRoundedRect(book.translated(1, 2), 5, 5)
    gradient = QLinearGradient(book.topLeft(), book.topRight())
    gradient.setColorAt(0, color.darker(136))
    gradient.setColorAt(0.08, color.darker(115))
    gradient.setColorAt(0.12, color.lighter(108))
    gradient.setColorAt(0.16, color)
    gradient.setColorAt(1, color)
    painter.setBrush(gradient)
    painter.drawRoundedRect(book, 5, 5)
    painter.setPen(QPen(QColor(255, 255, 255, 72), 1))
    seam = book.adjusted(3, 2, -4, 0)
    painter.drawLine(seam.topLeft(), seam.topRight())
    spine = book.left() + book.width() * 0.09
    painter.drawLine(QPointF(spine, book.top() + 4), QPointF(spine, book.bottom() - 4))
    painter.setFont(ui_font(9 if stacked else 10, QFont.Weight.DemiBold))
    painter.setPen(_ink(color))
    text = book.adjusted(book.width() * 0.17, 2, -8, -5)
    metrics = painter.fontMetrics()
    if stacked:
        text.setHeight(metrics.height() + 4)
        painter.drawText(text, Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(title, Qt.TextElideMode.ElideRight, int(text.width())))
    else:
        text.adjust(0, 8, 0, -8)
        painter.setClipRect(text)
        options = QTextOption(Qt.AlignmentFlag.AlignCenter)
        options.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        painter.drawText(text, title, options)
    painter.restore()


class CoverDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index) -> None:
        rect = QRectF(option.rect).adjusted(3, 3, -3, -3)
        paint_cover(painter, rect, index.data(), QColor(index.data(COVER_COLOR)), stacked=False)
        if option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus):
            painter.save()
            border = "#994818" if option.state & QStyle.StateFlag.State_HasFocus else "#21665f"
            painter.setPen(QPen(QColor(border), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 7, 7)
            painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return QSize(108, 140)


class CoverButton(QPushButton):
    def __init__(self, cover: NotebookCover, parent: QWidget) -> None:
        super().__init__(cover.title, parent)
        self.cover = cover
        self.setToolTip(escape(cover.title))
        self.setAccessibleDescription(f"Notebook {cover.id}")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        rect = QRectF(self.rect())
        paint_cover(painter, rect, self.cover.title, QColor(self.cover.color), stacked=True)
        if self.hasFocus() or self.underMouse():
            painter.setPen(QPen(QColor("#994818" if self.hasFocus() else "#fff9e9"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(2, 2, -3, -3), 6, 6)


class NotebookStack(QWidget):
    def __init__(self, database_path: Path, open_notebook) -> None:
        super().__init__()
        self.database_path = database_path
        self.open_notebook = open_notebook
        self.books: list[CoverButton] = []
        self.setMinimumSize(222, 150)
        self.stack = QWidget()
        self.empty = QLabel("No notebooks yet", self.stack)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view_all = QPushButton("View all notebooks")
        self.view_all.clicked.connect(lambda: self.open_notebook(None))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.stack, stretch=1)
        layout.addWidget(self.view_all, alignment=Qt.AlignmentFlag.AlignCenter)

    def refresh(self) -> None:
        try:
            covers = list_notebook_covers(self.database_path, limit=4, recent_first=True)
        except StorageError:
            covers = []
            self.empty.setText("Could not load notebooks")
        else:
            self.empty.setText("No notebooks yet")
        self.empty.setVisible(not covers)
        if covers == [book.cover for book in self.books]:
            return
        for book in self.books:
            book.hide()
            book.deleteLater()
        self.books = []
        for cover in covers:
            book = CoverButton(cover, self.stack)
            book.clicked.connect(lambda checked=False, key=cover.id: self.open_notebook(key))
            self.books.append(book)
            book.show()
        self._arrange()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        self.empty.setGeometry(self.stack.rect())
        if not self.books:
            return
        count = len(self.books)
        height = min(self.stack.height(), 228)
        width = min(self.stack.width() - 18, 240, height + 24)
        step = min(40, height // (count + 1))
        top = (self.stack.height() - height) // 2
        left = (self.stack.width() - width) // 2
        # The newest book is raised above the others, with the older titles exposed.
        for index, book in enumerate(reversed(self.books)):
            book.raise_()
            offset = (index - (count - 1) / 2) * 6
            book.setGeometry(left + int(offset), top + index * step, width, height - (count - 1) * step)
