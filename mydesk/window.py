from pathlib import Path

from PySide6.QtGui import QCloseEvent, QColor, QPalette
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .desk import Desk
from .documents import DocumentView
from .focus import FocusView
from .memos import MemoView
from .notebooks import NotebookView
from .storage import Memo
from .theme import WORKSPACE_STYLE


MODULE_TITLES = ("Memos and Schedule", "Notebooks", "Documents", "Focus")


class MainWindow(QMainWindow):
    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.setWindowTitle("MyDesk")
        self.setMinimumSize(680, 450)
        self.resize(900, 580)

        central = QWidget()
        central.setObjectName("workspace")
        palette = central.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#5e6963"))
        central.setPalette(palette)
        central.setStyleSheet(WORKSPACE_STYLE)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self.navigation = QWidget()
        navigation_layout = QHBoxLayout(self.navigation)
        navigation_layout.setContentsMargins(0, 0, 0, 0)
        self.navigation_buttons = QButtonGroup(self)

        self.pages = QStackedWidget()
        self.desk = Desk(MODULE_TITLES, self._show_page, database_path, self._open_memos, self._open_notebook, self._open_collection)
        self.pages.addWidget(self.desk)
        self.memo_view = MemoView(database_path, central)
        self.desk.memo_corner.removed.connect(self.memo_view.refresh)
        self.memo_view.board.bulk_removed.connect(self.desk.memo_corner.refresh)
        self.pages.addWidget(self.memo_view)
        self.notebook_view = NotebookView(database_path)
        self.pages.addWidget(self.notebook_view)
        self.document_view = DocumentView(database_path)
        self.document_view.folders_changed.connect(self.desk.folder_strip.refresh)
        self.pages.addWidget(self.document_view)
        self.focus_view = FocusView()
        self.pages.addWidget(self.focus_view)

        for index, title in enumerate(("Desk", *MODULE_TITLES)):
            button = QPushButton(title)
            button.setCheckable(True)
            self.navigation_buttons.addButton(button, index)
            navigation_layout.addWidget(button)

        navigation_layout.addStretch()
        self.navigation_buttons.idClicked.connect(self._show_page)

        layout.addWidget(self.navigation)
        self.focus_notice = QWidget()
        self.focus_notice.setObjectName("focusNotice")
        notice_layout = QHBoxLayout(self.focus_notice)
        self.focus_message = QLabel()
        self.start_next_button = QPushButton()
        self.start_next_button.setProperty("role", "primary")
        self.start_next_button.clicked.connect(self.focus_view.toggle_timer)
        self.dismiss_button = QPushButton("Dismiss")
        self.dismiss_button.clicked.connect(self.focus_notice.hide)
        notice_layout.addWidget(self.focus_message, stretch=1)
        notice_layout.addWidget(self.start_next_button)
        notice_layout.addWidget(self.dismiss_button)
        self.focus_notice.hide()
        self.focus_view.session_completed.connect(self._show_focus_notice)
        self.focus_view.clear_notification.connect(self.focus_notice.hide)
        layout.addWidget(self.focus_notice)
        layout.addWidget(self.pages, stretch=1)
        self.setCentralWidget(central)
        self._show_page(0)

    def _show_focus_notice(self, message: str, action: str) -> None:
        self.focus_message.setText(message)
        self.start_next_button.setText(action)
        self.focus_notice.show()

    def _open_memos(self, memo: Memo | None) -> None:
        self._show_page(1)
        self.memo_view.board.filter_buttons["All"].click()
        if memo is not None:
            for note in self.memo_view.board.notes:
                if note.memo.id == memo.id:
                    self.memo_view.board.open_memo(note.memo)
                    break

    def _open_notebook(self, notebook_id: int | None) -> None:
        self._show_page(2)
        if notebook_id is not None:
            self.notebook_view.open_notebook(notebook_id)

    def _open_collection(self, key: int | None) -> None:
        self._show_page(3)
        self.document_view.open_collection(key)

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
        if current_page is target_page is self.notebook_view:
            self.notebook_view.return_to_library()
            return
        if current_page is not target_page and not self._can_leave_page():
            self.navigation_buttons.button(self.pages.currentIndex()).setChecked(True)
            return

        self.pages.setCurrentIndex(index)
        self.navigation.setVisible(index != 0)
        self.navigation_buttons.button(index).setChecked(True)
        if target_page is self.desk:
            self.desk.memo_corner.refresh()
            self.desk.notebook_stack.refresh()
            self.desk.folder_strip.refresh()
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
        self.document_view.previews.shutdown()
        self.focus_view.shutdown()
        super().closeEvent(event)
