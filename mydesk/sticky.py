from bisect import bisect_left
from html import escape

from PySide6.QtCore import QPointF, QRectF, Qt, QTextBoundaryFinder
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen, QPolygonF, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QPushButton

from .storage import Memo


PAPER = {"butter": "#ffeba3", "sage": "#cee6c4", "peach": "#ffd1b7", "sky": "#cce5f4"}
LINE_WIDTH = 12
MAX_LINES = 7
SOFT_BREAK = "\u2028"


def wrap_positions(body: str) -> list[int]:
    """Return UTF-16 offsets, the same units used by Qt's text cursor."""
    positions = []
    offset = 0
    for line in body.split("\n"):
        finder = QTextBoundaryFinder(QTextBoundaryFinder.BoundaryType.Grapheme, line)
        count = 0
        while (end := finder.toNextBoundary()) != -1:
            if count and count % LINE_WIDTH == 0:
                positions.append(offset + previous)
            previous = end
            count += 1
        offset += len(line.encode("utf-16-le")) // 2 + 1
    return positions


def wrapped_lines(body: str) -> list[str]:
    data = body.encode("utf-16-le")
    offsets = [0, *wrap_positions(body), len(data) // 2]
    lines = []
    for start, end in zip(offsets, offsets[1:]):
        lines.extend(data[2 * start:2 * end].decode("utf-16-le").split("\n"))
    return lines


class StickyEditor(QPlainTextEdit):
    """Use soft line breaks for display and preserve the user's explicit newlines."""

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("Memo text")
        self.legacy = False
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(QFont("Segoe UI", 13))
        self.setPlaceholderText("Write a memo")
        self.textChanged.connect(self._wrap)

    def body(self) -> str:
        if self.legacy:
            text = self.toPlainText()
            return self._original if text == self._loaded_text else text
        return self.document().toRawText().replace(SOFT_BREAK, "").replace("\u2029", "\n")

    def load_body(self, body: str) -> None:
        self._original = body
        self._loaded_text = body
        self.legacy = len(wrapped_lines(body)) > MAX_LINES or SOFT_BREAK in body
        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if self.legacy else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.setPlainText(body)
        self._loaded_text = self.toPlainText()
        self.document().setModified(False)

    def insertFromMimeData(self, source) -> None:
        # A pasted line separator is an intentional break, unlike a display wrap.
        if source.hasText():
            self.insertPlainText(source.text().replace(SOFT_BREAK, "\n"))

    def _wrap(self) -> None:
        if self.legacy:
            return
        raw = self.document().toRawText()
        old = []
        position = 0
        for character in raw:
            if character == SOFT_BREAK:
                old.append(position)
            position += 2 if ord(character) > 0xFFFF else 1
        new = [offset + index for index, offset in enumerate(wrap_positions(self.body()))]
        if old == new:
            return

        cursor = self.textCursor()

        def mapped(position: int) -> int:
            logical = position - bisect_left(old, position)
            for offset in new:
                if offset < logical:
                    logical += 1
            return logical

        anchor, position = mapped(cursor.anchor()), mapped(cursor.position())
        self.blockSignals(True)
        try:
            edit = QTextCursor(self.document())
            edit.joinPreviousEditBlock()
            for offset in reversed(old):
                edit.setPosition(offset)
                edit.deleteChar()
            for offset in new:
                edit.setPosition(offset)
                edit.insertText(SOFT_BREAK)
            edit.endEditBlock()
            cursor.setPosition(anchor)
            cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
        finally:
            self.blockSignals(False)


class StickyNote(QPushButton):
    def __init__(self, memo: Memo, *, compact: bool = False) -> None:
        super().__init__()
        self.memo = memo
        self.compact = compact
        self.lines = wrapped_lines(memo.body)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(memo.body)
        event = f"\nScheduled {memo.scheduled_at:%Y-%m-%d %H:%M}" if memo.scheduled_at else ""
        self.setToolTip(escape(memo.body + event))
        self.setFont(QFont("Segoe UI", 9 if compact else 11))
        self.setObjectName("stickyNote")
        if not compact:
            # The shared button style sets a minimum height for ordinary controls.
            self.setStyleSheet("QPushButton { padding: 0; border: none; min-height: 208px; }")
            self.setFixedSize(196, 208)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.width() / 2, self.height() / 2)
        painter.rotate((-2, 1, -1, 2)[self.memo.id % 4])
        paper = QRectF(-self.width() / 2 + 6, -self.height() / 2 + 5, self.width() - 12, self.height() - 12)
        painter.setPen(Qt.PenStyle.NoPen)
        for shift, alpha in ((5, 20), (3, 32), (1, 32)):
            painter.fillRect(paper.translated(1, shift), QColor(82, 53, 22, alpha))
        color = QColor(PAPER[self.memo.color])
        gradient = QLinearGradient(paper.topLeft(), paper.bottomLeft())
        gradient.setColorAt(0, color.darker(107))
        gradient.setColorAt(0.16, color)
        gradient.setColorAt(1, color.lighter(104))
        painter.fillRect(paper, gradient)
        corner = paper.bottomRight()
        painter.setBrush(color.lighter(119))
        painter.drawPolygon(QPolygonF([corner, corner - QPointF(13, 0), corner - QPointF(0, 13)]))
        if self.underMouse() or self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#18564e"), 2 if self.hasFocus() else 1))
            painter.drawRect(paper)
        painter.setPen(QColor("#303c35"))
        text_area = paper.adjusted(10, 7, -9, -7)
        font = self.font()
        metrics = QFontMetrics(font)
        # Chinese glyphs can be wider than Latin letters at the same point size.
        if not self.compact:
            while font.pointSize() > 9 and any(
                metrics.horizontalAdvance(line) > text_area.width() for line in self.lines[:MAX_LINES]
            ):
                font.setPointSize(font.pointSize() - 1)
                metrics = QFontMetrics(font)
            painter.setFont(font)
        if self.memo.scheduled_at:
            time = self.memo.scheduled_at.strftime("%m/%d %H:%M" if self.compact else "%Y-%m-%d  %H:%M")
            painter.setPen(QColor("#47665d"))
            painter.drawEllipse(QRectF(text_area.x(), text_area.y() + 3, 10, 10))
            center = QPointF(text_area.x() + 5, text_area.y() + 8)
            painter.drawLine(center, center + QPointF(0, -3))
            painter.drawLine(center, center + QPointF(3, 0))
            painter.drawText(text_area.adjusted(16, 0, 0, 0), Qt.AlignmentFlag.AlignTop, time)
            text_area.adjust(0, metrics.height() + 4, 0, 0)
            painter.setPen(QColor("#303c35"))
        line_height = metrics.height() + (1 if self.compact else 2)
        count = max(1, min(MAX_LINES, int(text_area.height() / line_height)))
        for index, line in enumerate(self.lines[:count]):
            if index == count - 1 and len(self.lines) > count:
                line += "…"
            line = metrics.elidedText(line, Qt.TextElideMode.ElideRight, int(text_area.width()))
            painter.drawText(QPointF(text_area.x(), text_area.y() + index * line_height + metrics.ascent()), line)
