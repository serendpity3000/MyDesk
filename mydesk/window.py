from pathlib import Path

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .documents import DocumentView
from .memos import MemoView
from .notebooks import NotebookView


MODULE_TITLES = ("Memos and Schedule", "Notebooks", "Documents", "Focus")


class MainWindow(QMainWindow):
    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.setWindowTitle("MyDesk")
        self.resize(900, 580)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 20, 24, 24)

        self.navigation = QWidget()
        navigation_layout = QHBoxLayout(self.navigation)
        navigation_layout.setContentsMargins(0, 0, 0, 0)
        self.navigation_buttons = QButtonGroup(self)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._make_desk())
        self.memo_view = MemoView(database_path)
        self.pages.addWidget(self.memo_view)
        self.notebook_view = NotebookView(database_path)
        self.pages.addWidget(self.notebook_view)
        self.document_view = DocumentView(database_path)
        self.pages.addWidget(self.document_view)
        self.pages.addWidget(self._make_placeholder(MODULE_TITLES[3]))

        for index, title in enumerate(("Desk", *MODULE_TITLES)):
            button = QPushButton(title)
            button.setCheckable(True)
            self.navigation_buttons.addButton(button, index)
            navigation_layout.addWidget(button)

        navigation_layout.addStretch()
        self.navigation_buttons.idClicked.connect(self._show_page)

        layout.addWidget(self.navigation)
        layout.addWidget(self.pages, stretch=1)
        self.setCentralWidget(central)
        self._show_page(0)

    def _make_desk(self) -> QWidget:
        desk = QWidget()
        desk.setObjectName("desk")
        desk.setStyleSheet("#desk { background-color: #f5ede1; } #desk QLabel { color: #26221c; }")
        layout = QVBoxLayout(desk)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(self._heading("MyDesk"))

        tiles = QGridLayout()
        tiles.setSpacing(16)
        for position, title in enumerate(MODULE_TITLES):
            button = QPushButton(title)
            button.setMinimumHeight(64)
            button.clicked.connect(lambda _checked=False, page=position + 1: self._show_page(page))
            row, column = divmod(position, 2)
            tiles.addWidget(button, row, column)

        layout.addLayout(tiles)
        layout.addStretch()
        return desk

    @staticmethod
    def _make_placeholder(title: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(MainWindow._heading(title))
        layout.addWidget(QLabel("This module is under development."))
        layout.addStretch()
        return page

    @staticmethod
    def _heading(text: str) -> QLabel:
        label = QLabel(text)
        font = label.font()
        font.setPointSize(20)
        font.setBold(True)
        label.setFont(font)
        return label

    def _can_leave_page(self) -> bool:
        current = self.pages.currentWidget()
        if current is self.memo_view:
            return self.memo_view.discard_changes()
        if current is self.notebook_view:
            return self.notebook_view.can_leave()
        return True

    def _show_page(self, index: int) -> None:
        current_page = self.pages.currentWidget()
        target_page = self.pages.widget(index)
        if current_page is not target_page and not self._can_leave_page():
            self.navigation_buttons.button(self.pages.currentIndex()).setChecked(True)
            return

        self.pages.setCurrentIndex(index)
        self.navigation.setVisible(index != 0)
        self.navigation_buttons.button(index).setChecked(True)
        if current_page is not target_page:
            if current_page is self.document_view:
                self.document_view.close_reader()
            if target_page in (self.memo_view, self.notebook_view, self.document_view):
                target_page.refresh()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._can_leave_page():
            event.ignore()
            return
        self.document_view.close_reader()
        super().closeEvent(event)
