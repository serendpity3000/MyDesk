from collections import Counter
from dataclasses import replace
from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QColorDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from .notebook_covers import COVER_COLOR, NOTEBOOK_ID, CoverDelegate
from .notebook_export import export_notebook
from .storage import (
    NotebookCover, StorageError, create_collection, delete_collection, list_collections,
    DEFAULT_COVER_COLOR, delete_notebook, list_notebook_covers, load_notebook_page, move_notebook,
    rename_collection, rename_notebook, set_notebook_color,
)
from .theme import TitleLabel, WorkspaceList


PRESET_COLORS = {
    "Teal": DEFAULT_COVER_COLOR, "Navy": "#354F70", "Terracotta": "#A64C38",
    "Sage": "#A6BB92", "Honey": "#E5B65A", "Lilac": "#B5A0CE",
}
EXPORT_FORMATS = {
    ".txt": "Plain text (*.txt)", ".pdf": "PDF document (*.pdf)", ".docx": "Word document (*.docx)",
}
COLLECTION_ID = Qt.ItemDataRole.UserRole + 2


def notebook_item(cover: NotebookCover) -> QListWidgetItem:
    item = QListWidgetItem(cover.title)
    item.setToolTip(escape(cover.title))
    item.setData(NOTEBOOK_ID, cover.id)
    item.setData(COVER_COLOR, cover.color)
    item.setData(COLLECTION_ID, cover.collection_id)
    item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, f"Notebook {cover.id}")
    return item


class NotebookLibrary(QWidget):
    opened = Signal(int)
    new_requested = Signal()

    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self.covers: list[NotebookCover] = []
        self.groups: list[tuple[int, str]] = []
        self.collections = WorkspaceList()
        self.collections.setAccessibleName("Collections")
        self.collections.currentItemChanged.connect(self._filter)
        self.new_collection = QPushButton("New collection")
        self.new_collection.clicked.connect(self._create_collection)
        self.rename_button = QPushButton("Rename")
        self.rename_button.clicked.connect(self._rename_collection)
        self.delete_button = QPushButton("Delete")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.clicked.connect(self._delete_collection)

        sidebar = QWidget()
        sidebar.setFixedWidth(192)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 0, 0, 0)
        heading = QLabel("Collections")
        heading.setProperty("role", "heading")
        side.addWidget(heading)
        side.addWidget(self.collections)
        side.addWidget(self.new_collection)
        actions = QHBoxLayout()
        actions.setSpacing(4)
        actions.addWidget(self.rename_button)
        actions.addWidget(self.delete_button)
        side.addLayout(actions)

        self.title = TitleLabel()
        self.new_button = QPushButton("New notebook")
        self.new_button.setProperty("role", "primary")
        self.new_button.clicked.connect(self.new_requested)
        header = QHBoxLayout()
        header.addWidget(self.title, stretch=1)
        self.move_button = QPushButton("Move to Collection")
        self.move_menu = QMenu(self.move_button)
        self.move_menu.aboutToShow.connect(self._populate_moves)
        self.move_button.setMenu(self.move_menu)
        header.addWidget(self.move_button)
        header.addWidget(self.new_button)
        self.shelf = WorkspaceList()
        self.shelf.setAccessibleName("Notebooks")
        self.shelf.setViewMode(QListWidget.ViewMode.IconMode)
        self.shelf.setMovement(QListWidget.Movement.Static)
        self.shelf.setWrapping(True)
        self.shelf.setUniformItemSizes(True)
        self.shelf.setItemDelegate(CoverDelegate(self.shelf))
        self.shelf.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.shelf.itemClicked.connect(self._open)
        self.shelf.itemActivated.connect(self._open)
        self.shelf.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.shelf.customContextMenuRequested.connect(self._context_menu)
        self.move_shortcut = QShortcut(QKeySequence("Shift+F10"), self.shelf)
        self.move_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.move_shortcut.activated.connect(self._keyboard_menu)
        self.empty = QLabel("No notebooks here yet")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content = QVBoxLayout()
        content.addLayout(header)
        content.addWidget(self.shelf, stretch=1)
        content.addWidget(self.empty, stretch=1)
        layout = QHBoxLayout(self)
        layout.setSpacing(18)
        layout.addWidget(sidebar)
        layout.addLayout(content, stretch=1)

    @property
    def collection_id(self) -> int | None:
        item = self.collections.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def refresh(self, collection_id: int | None = None) -> None:
        try:
            groups = list_collections(self.database_path)
            covers = list_notebook_covers(self.database_path, recent_first=True)
        except StorageError as error:
            QMessageBox.warning(self, "Could not load library", str(error))
            return
        self.groups, self.covers = groups, covers
        with QSignalBlocker(self.collections):
            self.collections.clear()
            selected = 0
            for row, (key, name) in enumerate([(None, "All"), *groups]):
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setToolTip(escape(name))
                self.collections.addItem(item)
                if key == collection_id:
                    selected = row
            self.collections.setCurrentRow(selected)
        self._filter()

    def _filter(self) -> None:
        key = self.collection_id
        self.rename_button.setEnabled(key is not None)
        self.delete_button.setEnabled(key is not None)
        self.shelf.clear()
        for cover in self.covers:
            if key is None or cover.collection_id == key:
                self.shelf.addItem(self._cover_item(cover))
        count = self.shelf.count()
        self.title.setText(f"{self.collections.currentItem().text()} · {count}")
        self.move_button.setEnabled(count > 0)
        self.empty.setVisible(count == 0)
        self.shelf.setVisible(count > 0)

    def _cover_item(self, cover: NotebookCover) -> QListWidgetItem:
        item = notebook_item(cover)
        name = dict(self.groups).get(cover.collection_id, "No collection")
        item.setToolTip(escape(f"{cover.title} · {name}"))
        return item

    def _populate_moves(self) -> None:
        self.move_menu.clear()
        titles = Counter(self.shelf.item(i).text() for i in range(self.shelf.count()))
        for i in range(self.shelf.count()):
            item = self.shelf.item(i)
            key = item.data(NOTEBOOK_ID)
            title = item.text().replace("&", "&&")
            if titles[item.text()] > 1:
                title = f"{title} · #{key}"
            self.populate_destinations(self.move_menu.addMenu(title), key)

    def _keyboard_menu(self) -> None:
        item = self.shelf.currentItem()
        if item:
            self._context_menu(self.shelf.visualItemRect(item).center())

    def _context_menu(self, point) -> None:
        item = self.shelf.itemAt(point)
        if item is None:
            return
        menu = self.cover_menu(item.data(NOTEBOOK_ID))
        menu.exec(self.shelf.viewport().mapToGlobal(point))
        menu.deleteLater()

    def cover_menu(self, notebook_id: int) -> QMenu:
        cover = next(c for c in self.covers if c.id == notebook_id)
        menu = QMenu(self.shelf)
        colors = menu.addMenu("Change cover color")
        for name, color in PRESET_COLORS.items():
            swatch = QPixmap(20, 20)
            swatch.fill(QColor(color))
            action = colors.addAction(QIcon(swatch), name)
            action.triggered.connect(lambda checked=False, value=color: self._set_color(cover, value))
        colors.addSeparator()
        colors.addAction("Custom color…", lambda: self._custom_color(cover))
        menu.addAction("Rename", lambda: self._rename_notebook(cover))
        self.populate_destinations(menu.addMenu("Move to collection"), notebook_id)
        exports = menu.addMenu("Export as")
        for suffix, label in ((".txt", "TXT"), (".pdf", "PDF"), (".docx", "Word document (DOCX)")):
            action = exports.addAction(label)
            action.triggered.connect(lambda checked=False, ext=suffix: self._export(cover, ext))
        menu.addSeparator()
        menu.addAction("Delete notebook", lambda: self._delete_notebook(cover))
        return menu

    def _refresh_covers(self) -> None:
        scroll = self.shelf.verticalScrollBar().value()
        self.refresh(self.collection_id)
        self.shelf.doItemsLayout()
        self.shelf.verticalScrollBar().setValue(scroll)

    def _custom_color(self, cover: NotebookCover) -> None:
        color = QColorDialog.getColor(
            QColor(cover.color), self, "Notebook cover color", QColorDialog.ColorDialogOption.DontUseNativeDialog,
        )
        if color.isValid():
            self._set_color(cover, color.name())

    def _set_color(self, cover: NotebookCover, color: str) -> None:
        try:
            set_notebook_color(self.database_path, cover.id, color)
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, "Could not change cover color", str(error))
            return
        self._refresh_covers()

    def _rename_notebook(self, cover: NotebookCover) -> None:
        title, accepted = QInputDialog.getText(self, "Rename notebook", "Notebook title", text=cover.title)
        if not accepted:
            return
        try:
            rename_notebook(self.database_path, cover.id, title)
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, "Could not rename notebook", str(error))
            return
        self._refresh_covers()

    def _delete_notebook(self, cover: NotebookCover) -> None:
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(
            self, "Delete notebook", f'Delete "{cover.title}" and all its contents, including images?',
            buttons.Yes | buttons.Cancel, buttons.Cancel,
        ) != buttons.Yes:
            return
        try:
            delete_notebook(self.database_path, cover.id)
        except StorageError as error:
            QMessageBox.warning(self, "Could not delete notebook", str(error))
            return
        self._refresh_covers()

    def _export(self, cover: NotebookCover, suffix: str) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export saved notebook", f"Notebook {cover.id}{suffix}", EXPORT_FORMATS[suffix],
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return
        destination = Path(filename)
        if destination.suffix.lower() != suffix:
            destination = destination.with_name(destination.name + suffix)
        try:
            overwrite = destination.exists()
            if overwrite:
                buttons = QMessageBox.StandardButton
                if QMessageBox.question(
                    self, "Replace file?", f'Replace the existing file "{destination}"?',
                    buttons.Yes | buttons.Cancel, buttons.Cancel,
                ) != buttons.Yes:
                    return
            page = load_notebook_page(self.database_path, cover.id)
            export_notebook(page, destination, overwrite=overwrite)
        except (StorageError, ValueError, OSError, RuntimeError) as error:
            QMessageBox.warning(self, "Could not export notebook", str(error))

    def populate_destinations(self, menu: QMenu, notebook_id: int) -> None:
        menu.clear()
        current = next((c.collection_id for c in self.covers if c.id == notebook_id), None)
        for key, name in [(None, "No collection"), *self.groups]:
            action = menu.addAction(name.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(key == current)
            action.triggered.connect(lambda checked=False, target=key: self._move(notebook_id, target))

    def _move(self, notebook_id: int, collection_id: int | None) -> None:
        try:
            move_notebook(self.database_path, notebook_id, collection_id)
        except StorageError as error:
            QMessageBox.warning(self, "Could not move notebook", str(error))
            return
        for index, cover in enumerate(self.covers):
            if cover.id == notebook_id:
                self.covers[index] = replace(cover, collection_id=collection_id)
                break
        if self.collection_id is not None:
            scroll = self.shelf.verticalScrollBar().value()
            self._filter()
            self.shelf.doItemsLayout()
            self.shelf.verticalScrollBar().setValue(scroll)
        else:
            for row in range(self.shelf.count()):
                item = self.shelf.item(row)
                if item.data(NOTEBOOK_ID) == notebook_id:
                    item.setData(COLLECTION_ID, collection_id)
                    name = dict(self.groups).get(collection_id, "No collection")
                    item.setToolTip(escape(f"{item.text()} · {name}"))
                    break

    def _open(self, item: QListWidgetItem) -> None:
        self.opened.emit(item.data(NOTEBOOK_ID))

    def _create_collection(self) -> None:
        name, accepted = QInputDialog.getText(self, "New collection", "Collection name")
        if not accepted:
            return
        try:
            key = create_collection(self.database_path, name)
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, "Could not create collection", str(error))
            return
        self.refresh(key)

    def _rename_collection(self) -> None:
        key = self.collection_id
        if key is None:
            return
        name, accepted = QInputDialog.getText(
            self, "Rename collection", "Collection name", text=self.collections.currentItem().text()
        )
        if not accepted:
            return
        try:
            rename_collection(self.database_path, key, name)
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, "Could not rename collection", str(error))
            return
        self.refresh(key)

    def _delete_collection(self) -> None:
        key = self.collection_id
        if key is None:
            return
        name = self.collections.currentItem().text()
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(
            self, "Delete collection", f'Delete "{name}"? Its notebooks will remain in All.',
            buttons.Yes | buttons.Cancel, buttons.Cancel,
        ) != buttons.Yes:
            return
        try:
            delete_collection(self.database_path, key)
        except StorageError as error:
            QMessageBox.warning(self, "Could not delete collection", str(error))
            return
        self.refresh()
