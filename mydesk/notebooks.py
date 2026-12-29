from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QTextListFormat
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QStackedWidget,
    QMessageBox,
    QToolButton,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .notebook_covers import NOTEBOOK_ID
from .notebook_editor import PaperEditor
from .notebook_library import NotebookLibrary, notebook_item
from .storage import (
    DEFAULT_COVER_COLOR,
    NotebookCover,
    StorageError,
    create_notebook,
    load_notebook_page,
    record_notebook_open,
    save_notebook,
)
from .theme import TitleLabel, WorkspaceList


def _navigation_button(label: str, *, sidebar: bool = False) -> QToolButton:
    icon = QPixmap(24, 24)
    icon.fill(Qt.GlobalColor.transparent)
    painter = QPainter(icon)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("#233b39"), 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    if sidebar:
        painter.drawRoundedRect(3, 4, 18, 16, 2, 2)
        painter.drawLine(10, 4, 10, 20)
        painter.drawLine(6, 9, 7, 9)
        painter.drawLine(6, 13, 7, 13)
    else:
        painter.drawLine(4, 12, 20, 12)
        painter.drawLine(4, 12, 11, 5)
        painter.drawLine(4, 12, 11, 19)
    painter.end()
    button = QToolButton()
    button.setIcon(QIcon(icon))
    button.setAccessibleName(label)
    button.setToolTip(label)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    button.setFixedSize(36, 34)
    button.setStyleSheet("""
        QToolButton { background: transparent; border: 2px solid transparent; border-radius: 6px; }
        QToolButton:checked, QToolButton:hover { background: #dcebe6; }
        QToolButton:focus { border-color: #994818; }
    """)
    return button


class NotebookView(QWidget):
    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self._notebook_id: int | None = None

        self.library = NotebookLibrary(database_path)
        self.library.opened.connect(self.open_notebook)
        self.library.new_requested.connect(self._new_notebook)
        self.shelf = self.library.shelf
        self._library_scroll = 0
        self.switcher = WorkspaceList()
        self.switcher.setAccessibleName("Switch notebooks")
        self.switcher.setFixedWidth(178)
        self.switcher.setWordWrap(True)
        self.switcher.currentItemChanged.connect(self._select_notebook, Qt.ConnectionType.QueuedConnection)
        self.switcher.hide()
        self.sidebar_toggle = _navigation_button("Toggle notebook sidebar", sidebar=True)
        self.sidebar_toggle.setCheckable(True)
        self.sidebar_toggle.toggled.connect(self.switcher.setVisible)
        self.back_button = _navigation_button("Back to notebook library")
        self.back_button.clicked.connect(self.return_to_library)
        self.title = TitleLabel()
        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(self.back_button)
        header.addWidget(self.sidebar_toggle)
        header.addWidget(self.title, stretch=1)

        self.editor = PaperEditor()
        self.editor.modified.connect(self._show_modified)
        self.toolbar = self._format_toolbar()
        self.editor.currentCharFormatChanged.connect(self._sync_toolbar)
        self.editor.cursorPositionChanged.connect(self._sync_toolbar)
        self.status = QLabel()
        self.status.setProperty("role", "status")
        self.save_button = QPushButton("Save")
        self.save_button.setProperty("role", "primary")
        self.save_button.clicked.connect(self._save)
        footer = QHBoxLayout()
        footer.addWidget(self.status, stretch=1)
        footer.addWidget(self.save_button)

        page = QVBoxLayout()
        page.addLayout(header)
        page.addWidget(self.toolbar)
        page.addWidget(self.editor, stretch=1)
        page.addLayout(footer)
        self.editor_page = QWidget()
        layout = QHBoxLayout(self.editor_page)
        layout.setSpacing(12)
        layout.addWidget(self.switcher)
        layout.addLayout(page, stretch=1)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.library)
        self.pages.addWidget(self.editor_page)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.pages)

    def _format_toolbar(self) -> QWidget:
        toolbar = QWidget()
        toolbar.setStyleSheet("""
            QToolButton { background: transparent; color: #233b39; padding: 4px 6px;
                          border: 1px solid transparent; border-radius: 4px; }
            QToolButton:checked, QToolButton:hover { background: #dcebe6; }
            QToolButton:focus { border-color: #994818; }
            QToolButton:disabled { color: #87938f; }
        """)
        layout = QHBoxLayout(toolbar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.heading = QComboBox()
        self.heading.setAccessibleName("Paragraph style")
        self.heading.addItems(["Normal", "Heading 1", "Heading 2"])
        self.heading.activated.connect(self.editor.set_heading)
        layout.addWidget(self.heading)
        self.emphasis = {}
        for name, label in (("bold", "B"), ("italic", "I"), ("underline", "U")):
            button = QToolButton()
            button.setCheckable(True)
            button.setText(label)
            button.setToolTip(name.title())
            button.setAccessibleName(name.title())
            font = button.font()
            font.setBold(name == "bold")
            font.setItalic(name == "italic")
            font.setUnderline(name == "underline")
            button.setFont(font)
            button.clicked.connect(lambda checked, style=name: self.editor.set_emphasis(style, checked))
            layout.addWidget(button)
            self.emphasis[name] = button
        self.lists = {}
        for style, label, name in (
            (QTextListFormat.Style.ListDisc, "• List", "Bullet list"),
            (QTextListFormat.Style.ListDecimal, "1. List", "Numbered list"),
        ):
            button = QToolButton()
            button.setCheckable(True)
            button.setText(label)
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.clicked.connect(lambda checked=False, kind=style: self.editor.toggle_list(kind))
            layout.addWidget(button)
            self.lists[style] = button
        self.image_button = QToolButton()
        self.image_button.setText("Image")
        self.image_button.setAccessibleName("Insert image")
        self.image_button.setToolTip("Insert a local PNG or JPEG image")
        self.image_button.clicked.connect(self._insert_image)
        layout.addWidget(self.image_button)
        layout.addStretch()
        return toolbar

    def _sync_toolbar(self) -> None:
        cursor = self.editor.textCursor()
        self.heading.setCurrentIndex(cursor.blockFormat().headingLevel())
        fmt = self.editor.currentCharFormat()
        self.emphasis["bold"].setChecked(fmt.fontWeight() >= QFont.Weight.Bold)
        self.emphasis["italic"].setChecked(fmt.fontItalic())
        self.emphasis["underline"].setChecked(fmt.fontUnderline())
        current = cursor.currentList()
        for style, button in self.lists.items():
            button.setChecked(bool(current and current.format().style() == style))

    def _insert_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Insert image", "", "Images (*.png *.jpg *.jpeg)")
        if path:
            try:
                self.editor.insert_image(Path(path))
            except (ValueError, OSError) as error:
                QMessageBox.warning(self, "Could not insert image", str(error))

    def _show_modified(self, modified: bool) -> None:
        self.status.setText("Unsaved changes" if modified else "")
        self.save_button.setEnabled(modified)

    def refresh(self) -> None:
        self._close_editor()
        self.library.refresh()

    def _close_editor(self) -> None:
        self.pages.setCurrentWidget(self.library)
        self._notebook_id = None
        self.editor.load_page(None)
        self.sidebar_toggle.setChecked(False)

    def return_to_library(self) -> None:
        if self._notebook_id is None or not self.can_leave():
            return
        self._close_editor()
        self.library.refresh(self.library.collection_id)
        self.shelf.doItemsLayout()
        self.shelf.setFocus()
        self.shelf.verticalScrollBar().setValue(self._library_scroll)

    def _restore_selection(self) -> None:
        with QSignalBlocker(self.switcher):
            for row in range(self.switcher.count()):
                if self.switcher.item(row).data(NOTEBOOK_ID) == self._notebook_id:
                    self.switcher.setCurrentRow(row)
                    return

    def _show_notebook(self, notebook_id: int, title: str) -> None:
        if self._notebook_id is None:
            self._library_scroll = self.shelf.verticalScrollBar().value()
            with QSignalBlocker(self.switcher):
                self.switcher.clear()
                for cover in self.library.covers:
                    self.switcher.addItem(self._switcher_item(cover))
        self._notebook_id = notebook_id
        self._restore_selection()
        self.title.setText(title)
        self._sync_toolbar()
        self.pages.setCurrentWidget(self.editor_page)
        self.editor.setFocus()
        try:
            record_notebook_open(self.database_path, notebook_id)
        except StorageError as error:
            QMessageBox.warning(self, "Could not update recent notebooks", str(error))

    def _switcher_item(self, cover: NotebookCover):
        item = notebook_item(cover)
        self._update_switcher_label(item, cover)
        return item

    def _update_switcher_label(self, item, cover: NotebookCover) -> None:
        name = dict(self.library.groups).get(cover.collection_id, "No collection")
        item.setText(f"{cover.title}\n{name}")
        item.setToolTip(escape(f"{cover.title} · {name}"))

    def can_leave(self) -> bool:
        if not self.editor.document().isModified():
            return True
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.warning(
            self,
            "Unsaved notebook",
            "Save your notebook changes before continuing?",
            buttons.Save | buttons.Discard | buttons.Cancel,
            buttons.Cancel,
        )
        if answer == buttons.Save:
            return self._save()
        return answer == buttons.Discard

    def _select_notebook(self) -> None:
        item = self.switcher.currentItem()
        if self._notebook_id is None or item is None:
            return
        self.open_notebook(item.data(NOTEBOOK_ID))

    def open_notebook(self, notebook_id: int) -> None:
        if notebook_id == self._notebook_id:
            return
        if not self.can_leave():
            self._restore_selection()
            return
        try:
            page = load_notebook_page(self.database_path, notebook_id)
            self.editor.load_page(page)
        except (StorageError, ValueError) as error:
            self._restore_selection()
            QMessageBox.warning(self, "Could not open notebook", str(error))
            return
        self._show_notebook(notebook_id, page.title)

    def _new_notebook(self) -> None:
        if not self.can_leave():
            return
        title, accepted = QInputDialog.getText(self, "New notebook", "Notebook title")
        if not accepted:
            return
        try:
            notebook_id = create_notebook(self.database_path, title, collection_id=self.library.collection_id)
        except (ValueError, StorageError) as error:
            QMessageBox.warning(self, "Could not create notebook", str(error))
            return
        title = title.strip()
        cover = NotebookCover(notebook_id, title, DEFAULT_COVER_COLOR, self.library.collection_id)
        self.library.covers.insert(0, cover)
        if self._notebook_id is not None:
            with QSignalBlocker(self.switcher):
                self.switcher.insertItem(0, self._switcher_item(cover))
        self.editor.load_page(None)
        self._show_notebook(notebook_id, title)

    def _save(self) -> bool:
        if self._notebook_id is None:
            return False
        try:
            body, content_format, images = self.editor.content()
            save_notebook(self.database_path, self._notebook_id, body, content_format=content_format, images=images)
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, "Could not save notebook", str(error))
            return False
        self.editor.document().setModified(False)
        return True
