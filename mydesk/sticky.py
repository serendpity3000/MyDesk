from bisect import bisect_left
from dataclasses import dataclass
from html import escape

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTextBoundaryFinder, Signal, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QTextCursor
from PySide6.QtWidgets import QPlainTextEdit, QPushButton, QWidget

from .storage import Memo
from .typography import ui_font


PAPER = {"butter": "#ffeba3", "sage": "#cee6c4", "peach": "#ffd1b7", "sky": "#cce5f4"}
LINE_WIDTH = 40
MAX_LINES = 7
SOFT_BREAK = "\u2028"


@dataclass(frozen=True)
class PaperLine:
    text: str
    end: int
    hyphen: bool = False


def _boundaries(text: str, kind: QTextBoundaryFinder.BoundaryType) -> list[int]:
    finder = QTextBoundaryFinder(kind, text)
    offsets = []
    while (position := finder.toNextBoundary()) != -1:
        offsets.append(position)
    return offsets


def paper_lines(body: str, metrics: QFontMetrics, width: int) -> list[PaperLine]:
    """Measure logical lines. Offsets use Qt's UTF-16 units, including explicit newlines."""
    lines = []
    offset = 0
    for paragraph in body.split("\n"):
        data = paragraph.encode("utf-16-le")
        ends = [0, *_boundaries(paragraph, QTextBoundaryFinder.BoundaryType.Grapheme)]
        boundaries = set(_boundaries(paragraph, QTextBoundaryFinder.BoundaryType.Line))
        if not paragraph:
            lines.append(PaperLine("", offset))
        start = 0
        while start < len(ends) - 1:
            def segment(end: int) -> str:
                return data[2 * ends[start]:2 * ends[end]].decode("utf-16-le")

            stop = start + 1
            last_break = None
            while stop < len(ends) and stop - start <= LINE_WIDTH:
                if metrics.horizontalAdvance(segment(stop).rstrip()) > width:
                    break
                if ends[stop] in boundaries:
                    last_break = stop
                stop += 1
            end = max(start + 1, stop - 1)
            hyphen = False
            if end < len(ends) - 1:
                if segment(end + 1)[-1].isspace():
                    # A separator at the edge belongs to the preceding word.
                    end += 1
                elif last_break is not None:
                    end = last_break
                else:
                    # Only a word too long for a fresh line needs a visual hyphen.
                    left = segment(end)[-1]
                    right = segment(end + 1)[-1]
                    hyphen = left.isascii() and left.isalpha() and right.isascii() and right.isalpha()
                    if hyphen:
                        while end > start + 1 and (
                            end - start == LINE_WIDTH or metrics.horizontalAdvance(segment(end) + "-") > width
                        ):
                            end -= 1
            lines.append(PaperLine(segment(end), offset + ends[end], hyphen))
            start = end
        offset += ends[-1] + 1
    return lines


class StickyEditor(QPlainTextEdit):
    """Use soft line breaks for display and preserve the user's explicit newlines."""

    layout_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._hyphens = []
        self.line_count = 1
        self._original = ""
        self._loaded_text = ""
        self._verbatim = False
        self.setAccessibleName("Memo text")
        self.legacy = False
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(ui_font(13))
        self.setPlaceholderText("Write a memo")
        self.textChanged.connect(self._wrap)

    def body(self) -> str:
        if self._verbatim:
            text = self.toPlainText()
            return self._original if text == self._loaded_text else text
        return self.document().toRawText().replace(SOFT_BREAK, "").replace("\u2029", "\n")

    def load_body(self, body: str) -> None:
        self._original = body
        self._loaded_text = body
        self._verbatim = SOFT_BREAK in body
        self.legacy = self._verbatim or len(self._lines(body)) > MAX_LINES
        self._hyphens = []
        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if self._verbatim else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.setPlainText(body)
        self._loaded_text = self.toPlainText()
        self._wrap()
        self.document().setModified(False)

    def insertFromMimeData(self, source) -> None:
        # A pasted line separator is an intentional break, unlike a display wrap.
        if source.hasText():
            self.insertPlainText(source.text().replace(SOFT_BREAK, "\n"))

    def _lines(self, body: str) -> list[PaperLine]:
        width = self.viewport().width() - int(2 * self.document().documentMargin()) - 2
        return paper_lines(body, self.fontMetrics(), max(width, 1))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Wait for Qt to finish sizing the viewport and any scroll bars.
        QTimer.singleShot(0, self._reflow)

    def _reflow(self) -> None:
        modified = self.document().isModified()
        # Only evaluate the saved text for the long-memo exception, never an overflowing draft.
        self.legacy = self._verbatim or len(self._lines(self._original)) > MAX_LINES
        self._wrap()
        self.document().setModified(modified)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._hyphens:
            return
        painter = QPainter(self.viewport())
        painter.setPen(self.palette().text().color())
        cursor = QTextCursor(self.document())
        for position in self._hyphens:
            cursor.setPosition(position)
            rect = self.cursorRect(cursor)
            painter.drawText(rect.left(), rect.top() + self.fontMetrics().ascent(), "-")

    def _wrap(self) -> None:
        if self._verbatim:
            self.layout_changed.emit()
            return
        raw = self.document().toRawText()
        old = []
        position = 0
        for character in raw:
            if character == SOFT_BREAK:
                old.append(position)
            position += 2 if ord(character) > 0xFFFF else 1
        body = self.body()
        lines = self._lines(body)
        self.line_count = len(lines)
        data = body.encode("utf-16-le")
        breaks = [line for line in lines[:-1] if data[2 * line.end:2 * line.end + 2] != b"\n\x00"]
        new = [line.end + index for index, line in enumerate(breaks)]
        self._hyphens = [position for position, line in zip(new, breaks) if line.hyphen]
        if old == new:
            self.viewport().update()
            self.layout_changed.emit()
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
        self.viewport().update()
        self.layout_changed.emit()


class PaperPeel(QWidget):
    """A mouse-transparent snapshot, independent of the live note and its layout."""

    def __init__(self, note: QWidget, surface: QWidget) -> None:
        super().__init__(surface)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.move(note.mapTo(surface, note.rect().topLeft()))
        self.resize(note.size())
        self.image = note.grab()
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(260)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.valueChanged.connect(self.update_frame)
        self.animation.finished.connect(self.deleteLater)
        self.progress = 0.0
        self.show()
        self.raise_()
        self.animation.start()

    def update_frame(self, progress: float) -> None:
        self.progress = progress
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        extent = (self.width() + self.height()) * (1.0 - self.progress)
        path = QPainterPath()
        path.addPolygon(QPolygonF([QPointF(0, 0), QPointF(extent, 0), QPointF(0, extent)]))
        painter.setClipPath(path)
        painter.drawPixmap(0, 0, self.image)
        painter.setPen(Qt.PenStyle.NoPen)
        fold = QLinearGradient(extent / 2 - 12, extent / 2 - 12, extent / 2, extent / 2)
        fold.setColorAt(0, QColor(0, 0, 0, 0))
        fold.setColorAt(0.6, QColor(100, 67, 34, 65))
        fold.setColorAt(1, QColor(255, 250, 235, 230))
        painter.setBrush(fold)
        painter.drawPolygon(QPolygonF([
            QPointF(extent, 0), QPointF(0, extent), QPointF(0, extent - 24), QPointF(extent - 24, 0)
        ]))


class StickyNote(QPushButton):
    def __init__(self, memo: Memo, *, compact: bool = False, tear_off=None) -> None:
        super().__init__()
        self.memo = memo
        self.compact = compact
        self._layout_key = None
        self.lines = []
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(memo.body)
        day = memo.intended_date
        when = memo.scheduled_at.strftime("%Y-%m-%d %H:%M") if memo.scheduled_at else day or "Undated"
        self.setToolTip(escape(f"{memo.body}\n{when}"))
        self.setFont(ui_font(9 if compact else 11))
        self.setObjectName("stickyNote")
        self.tear_button = None
        if tear_off is not None:
            self.tear_button = QPushButton(self)
            self.tear_button.setAccessibleName("Tear off memo")
            self.tear_button.setAccessibleDescription("Move to the rubbish bin. Restore within 14 days.")
            self.tear_button.setToolTip("Tear off · Restore from the rubbish bin within 14 days.")
            self.tear_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tear_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.tear_button.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; }")
            self.tear_button.setFixedSize(36, 36)
            self.tear_button.installEventFilter(self)
            self.tear_button.clicked.connect(lambda: tear_off(self))
        if not compact:
            # The shared button style sets a minimum height for ordinary controls.
            self.setStyleSheet("QPushButton#stickyNote { padding: 0; border: none; min-height: 232px; }")
            self.setFixedSize(196, 232)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.tear_button:
            self.tear_button.move(self.width() - 40, self.height() - 5 - self.tear_button.height())

    def eventFilter(self, watched, event) -> bool:
        if watched is self.tear_button and event.type() in (
            QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.FocusIn, QEvent.Type.FocusOut,
        ):
            self.update()
        return super().eventFilter(watched, event)

    def hitButton(self, point) -> bool:
        return super().hitButton(point) and not (
            self.tear_button and self.tear_button.geometry().contains(point)
        )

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
        corner = paper.bottomRight()
        focused = self.tear_button and self.tear_button.hasFocus()
        lifted = self.tear_button and (self.underMouse() or self.tear_button.underMouse() or focused)
        fold = 29 if lifted else 12
        left, top = corner - QPointF(fold, 0), corner - QPointF(0, fold)
        outline = QPolygonF([paper.topLeft(), paper.topRight(), top, left, paper.bottomLeft()])
        painter.setBrush(gradient)
        painter.drawPolygon(outline)
        tip = corner - QPointF(fold, fold)
        painter.setBrush(QColor(102, 65, 36, 55))
        painter.drawPolygon(QPolygonF([left, top, tip + QPointF(2, 5)]))
        painter.setBrush(color.lighter(119))
        if focused:
            painter.setPen(QPen(QColor("#18564e"), 2))
        painter.drawPolygon(QPolygonF([left, top, tip]))
        if self.underMouse() or self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#18564e"), 2 if self.hasFocus() else 1))
            painter.drawPolygon(outline)
        painter.setPen(QColor("#303c35"))
        text_area = paper.adjusted(10, 7, -9, -7)
        if self.tear_button:
            text_area.adjust(0, 0, 0, -24)
        metrics = self.fontMetrics()
        key = (int(text_area.width()), self.font().toString())
        if key != self._layout_key:
            self.lines = paper_lines(self.memo.body, metrics, key[0])
            self._layout_key = key
        if self.memo.scheduled_at:
            time = self.memo.scheduled_at.strftime("%m/%d %H:%M" if self.compact else "%Y-%m-%d  %H:%M")
            painter.setPen(QColor("#47665d"))
            painter.drawEllipse(QRectF(text_area.x(), text_area.y() + 3, 10, 10))
            center = QPointF(text_area.x() + 5, text_area.y() + 8)
            painter.drawLine(center, center + QPointF(0, -3))
            painter.drawLine(center, center + QPointF(3, 0))
            painter.drawText(text_area.adjusted(16, 0, 0, 0), Qt.AlignmentFlag.AlignTop, time)
        else:
            day = self.memo.intended_date
            painter.setPen(QColor("#47665d"))
            painter.drawText(text_area, Qt.AlignmentFlag.AlignTop, day.isoformat() if day else "Undated")
        text_area.adjust(0, metrics.height() + 4, 0, 0)
        painter.setPen(QColor("#303c35"))
        line_height = metrics.height() + (1 if self.compact else 2)
        count = max(1, min(MAX_LINES, int(text_area.height() / line_height)))
        for index, entry in enumerate(self.lines[:count]):
            line = entry.text.rstrip()
            if index == count - 1 and len(self.lines) > count:
                line += "…"
            elif entry.hyphen:
                line += "-"
            line = metrics.elidedText(line, Qt.TextElideMode.ElideRight, int(text_area.width()))
            painter.drawText(QPointF(text_area.x(), text_area.y() + index * line_height + metrics.ascent()), line)
