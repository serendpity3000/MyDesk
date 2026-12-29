from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap, QTextListFormat
from PySide6.QtWidgets import (
    QBoxLayout,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QStackedWidget,
    QMessageBox,
    QToolButton,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .notebook_covers import COVER_COLOR, NOTEBOOK_ID
from .notebook_editor import PaperEditor
from .notebook_library import NotebookLibrary, notebook_item
from .storage import (
    DEFAULT_COVER_COLOR,
    NotebookCover,
    StorageError,
    create_notebook,
    delete_notebook,
    load_notebook_page,
    record_notebook_open,
    rename_notebook,
    save_notebook,
    set_notebook_color,
)
from .theme import TitleLabel, WorkspaceList


PRESET_COLORS = {
    "Teal": DEFAULT_COVER_COLOR, "Navy": "#354F70", "Terracotta": "#A64C38",
    "Sage": "#A6BB92", "Honey": "#E5B65A", "Lilac": "#B5A0CE",
}


class NotebookView(QWidget):
    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self._notebook_id: int | None = None

        self.library = NotebookLibrary(database_path)
        self.library.opened.connect(self.open_notebook)
        self.library.new_requested.connect(self._new_notebook)
        self.library.moved.connect(self._membership_changed)
        self.shelf = self.library.shelf
        self._library_scroll = 0
        self.switcher = WorkspaceList()
        self.switcher.setAccessibleName("Switch notebooks")
        self.switcher.setFixedWidth(178)
        self.switcher.setWordWrap(True)
        self.switcher.currentItemChanged.connect(self._select_notebook, Qt.ConnectionType.QueuedConnection)
        self.switcher.hide()
        self.sidebar_toggle = QPushButton("Sidebar")
        self.sidebar_toggle.setCheckable(True)
        self.sidebar_toggle.toggled.connect(self.switcher.setVisible)
        self.sidebar_toggle.toggled.connect(self._arrange_header)
        self.back_button = QPushButton("Library")
        self.back_button.clicked.connect(self.return_to_library)
        self.move_button = QPushButton("Move to Collection")
        self.move_menu = QMenu(self.move_button)
        self.move_button.setMenu(self.move_menu)

        self.title = TitleLabel()
        self.color_button = QPushButton("Cover color")
        self.color_menu = QMenu(self.color_button)
        for name, color in PRESET_COLORS.items():
            swatch = QPixmap(20, 20)
            swatch.fill(QColor(color))
            action = self.color_menu.addAction(QIcon(swatch), name)
            action.triggered.connect(lambda checked=False, value=color: self._set_color(value))
        self.color_menu.addSeparator()
        self.color_menu.addAction("Custom color…", self._custom_color)
        self.color_button.setMenu(self.color_menu)
        self.rename_button = QPushButton("Rename")
        self.rename_button.clicked.connect(self._rename_notebook)
        self.delete_button = QPushButton("Delete")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.clicked.connect(self._delete_notebook)
        self.header = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.header.setSpacing(6)
        navigation = QHBoxLayout()
        navigation.setSpacing(6)
        navigation.addWidget(self.back_button)
        navigation.addWidget(self.sidebar_toggle)
        navigation.addWidget(self.title, stretch=1)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(self.move_button)
        actions.addWidget(self.color_button)
        actions.addWidget(self.rename_button)
        actions.addWidget(self.delete_button)
        self.header.addLayout(navigation, stretch=1)
        self.header.addLayout(actions)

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
        page.addLayout(self.header)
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

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange_header()

    def _arrange_header(self) -> None:
        available = self.width() - 18
        if self.sidebar_toggle.isChecked():
            available -= self.switcher.width() + 12
        direction = QBoxLayout.Direction.LeftToRight if available >= 710 else QBoxLayout.Direction.TopToBottom
        if self.header.direction() != direction:
            self.header.setDirection(direction)
            self.header.setStretch(0, int(direction == QBoxLayout.Direction.LeftToRight))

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
        self.library.populate_destinations(self.move_menu, notebook_id)
        self._arrange_header()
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

    def _membership_changed(self, notebook_id: int) -> None:
        if self._notebook_id != notebook_id:
            return
        cover = next(c for c in self.library.covers if c.id == notebook_id)
        for row in range(self.switcher.count()):
            item = self.switcher.item(row)
            if item.data(NOTEBOOK_ID) == notebook_id:
                self._update_switcher_label(item, cover)
                break
        self.library.populate_destinations(self.move_menu, notebook_id)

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

    def _custom_color(self) -> None:
        item = self.switcher.currentItem()
        if item is None:
            return
        color = QColorDialog.getColor(
            QColor(item.data(COVER_COLOR)), self, "Notebook cover color",
            QColorDialog.ColorDialogOption.DontUseNativeDialog,
        )
        if color.isValid():
            self._set_color(color.name())

    def _set_color(self, color: str) -> None:
        if self._notebook_id is None:
            return
        try:
            set_notebook_color(self.database_path, self._notebook_id, color)
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, "Could not change cover color", str(error))
            return
        self.switcher.currentItem().setData(COVER_COLOR, color.upper())

    def _rename_notebook(self) -> None:
        if self._notebook_id is None:
            return
        title, accepted = QInputDialog.getText(
            self, "Rename notebook", "Notebook title", text=self.title.text()
        )
        if not accepted:
            return
        try:
            rename_notebook(self.database_path, self._notebook_id, title)
        except (ValueError, StorageError) as error:
            QMessageBox.warning(self, "Could not rename notebook", str(error))
            return
        title = title.strip()
        self.title.setText(title)
        for index, cover in enumerate(self.library.covers):
            if cover.id == self._notebook_id:
                updated = NotebookCover(cover.id, title, cover.color, cover.collection_id)
                self.library.covers[index] = updated
                self._update_switcher_label(self.switcher.currentItem(), updated)
                break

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

    def _delete_notebook(self) -> None:
        if self._notebook_id is None:
            return
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(
            self,
            "Delete notebook",
            f'Delete "{self.title.text()}" and all its contents, including unsaved changes?',
            buttons.Yes | buttons.Cancel,
            buttons.Cancel,
        )
        if answer != buttons.Yes:
            return
        try:
            delete_notebook(self.database_path, self._notebook_id)
        except StorageError as error:
            QMessageBox.warning(self, "Could not delete notebook", str(error))
            return
        self.editor.document().setModified(False)
        self.return_to_library()
