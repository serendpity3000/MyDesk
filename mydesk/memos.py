from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from .memo_board import MemoBoard, MemoDialog, RubbishBin
from .storage import StorageError, purge_expired_memos


class MemoView(QWidget):
    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self.board = MemoBoard(database_path)
        self.bin = RubbishBin(database_path)
        self.bin.restored.connect(self.board.refresh)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.board)
        self.pages.addWidget(self.bin)
        self.board_button = QPushButton("Memo board")
        self.bin_button = QPushButton("Rubbish bin")
        tabs = QHBoxLayout()
        self.tabs = QButtonGroup(self)
        for button in (self.board_button, self.bin_button):
            button.setCheckable(True)
            self.tabs.addButton(button)
            tabs.addWidget(button)
        tabs.addStretch()
        self.board_button.setChecked(True)
        self.board_button.clicked.connect(self.show_board)
        self.bin_button.clicked.connect(self.show_bin)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(tabs)
        layout.addWidget(self.pages)
        self.expiry_timer = QTimer(self)
        self.expiry_timer.timeout.connect(self._expire)
        self.expiry_timer.start(60_000)
        self._expire()

    def _expire(self) -> None:
        try:
            deleted = purge_expired_memos(self.database_path)
        except StorageError as error:
            QMessageBox.warning(self, "Could not check the rubbish bin", str(error))
            return
        if deleted and self.pages.currentWidget() is self.bin:
            self.bin.refresh()

    def show_bin(self) -> None:
        self.bin_button.setChecked(True)
        self.pages.setCurrentWidget(self.bin)
        self.bin.refresh()

    def show_board(self) -> None:
        self.board_button.setChecked(True)
        self.pages.setCurrentWidget(self.board)
        self.board.refresh()

    def refresh(self) -> None:
        self.board.refresh()
        if self.pages.currentWidget() is self.bin:
            self.bin.refresh()

    def discard_changes(self) -> bool:
        for dialog in self.board.findChildren(MemoDialog):
            if dialog.isVisible():
                dialog.reject()
                return not dialog.isVisible()
        return True
