from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QMessageBox, QToolButton, QVBoxLayout, QWidget

from .memo_board import MemoBoard, RubbishBin
from .storage import StorageError, purge_expired_memos


def bin_icon() -> QIcon:
    image = QPixmap(24, 24)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("#315b54"), 1.8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.drawLine(4, 6, 20, 6)
    painter.drawLine(9, 3, 15, 3)
    painter.drawRoundedRect(6, 6, 12, 15, 2, 2)
    painter.drawLine(10, 10, 10, 17)
    painter.drawLine(14, 10, 14, 17)
    painter.end()
    return QIcon(image)


class MemoView(QWidget):
    def __init__(self, database_path: Path, workspace: QWidget | None = None) -> None:
        super().__init__()
        self.database_path = database_path
        self.bin_button = QToolButton()
        self.bin_button.setIcon(bin_icon())
        self.bin_button.setAccessibleName("Rubbish bin")
        self.bin_button.setToolTip("Rubbish bin · Restore within 14 days")
        self.bin_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.bin_button.setStyleSheet("""
            QToolButton { background: transparent; border: 2px solid transparent; border-radius: 6px; }
            QToolButton:hover { background: #e2efe9; }
            QToolButton:focus { border-color: #994818; }
        """)
        self.bin_button.setFixedSize(34, 34)
        self.bin_button.clicked.connect(self.show_bin)
        self.board = MemoBoard(database_path, self.show_overlay, self.bin_button)
        self.workspace = workspace or self.board
        self.overlay = None
        self.bin = RubbishBin(database_path)
        self.board.bulk_removed.connect(self.bin.refresh)
        self.bin.restored.connect(lambda: self.board.refresh(preserve_scroll=True))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.board)
        self.expiry_timer = QTimer(self)
        self.expiry_timer.timeout.connect(self._expire)
        self.expiry_timer.start(60_000)
        self._expire()

    def _expire(self) -> None:
        self.board.refresh_date()
        try:
            deleted = purge_expired_memos(self.database_path)
        except StorageError as error:
            QMessageBox.warning(self, "Could not check the rubbish bin", str(error))
            return
        if deleted and self.overlay is self.bin:
            self.bin.refresh()

    def show_bin(self) -> None:
        self.bin.refresh()
        self.show_overlay(self.bin, self.bin.close_button, self.bin_button)

    def show_overlay(self, dialog: QDialog, focus: QWidget, opener: QWidget) -> None:
        # A sibling of the workspace can cover navigation while remaining enabled.
        self.overlay = dialog
        self.opener = opener
        dialog.setParent(self.workspace.parentWidget(), Qt.WindowType.Widget)
        dialog.setGeometry(self.workspace.geometry())
        self.workspace.installEventFilter(self)
        self.workspace.setEnabled(False)
        dialog.finished.connect(self._dismiss)
        dialog.show()
        dialog.raise_()
        focus.setFocus()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.workspace and event.type() == QEvent.Type.Resize and self.overlay:
            self.overlay.setGeometry(self.workspace.geometry())
        return super().eventFilter(watched, event)

    def _dismiss(self) -> None:
        self.workspace.removeEventFilter(self)
        self.workspace.setEnabled(True)
        self.overlay.finished.disconnect(self._dismiss)
        self.overlay = None
        if self.opener:
            self.opener.setFocus()
        self.opener = None

    def refresh(self) -> None:
        self.board.refresh()

    def discard_changes(self) -> bool:
        if self.overlay:
            self.overlay.reject()
        return self.overlay is None
