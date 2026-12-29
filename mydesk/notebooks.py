from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .notebook_covers import COVER_COLOR, NOTEBOOK_ID, CoverDelegate
from .storage import (
    DEFAULT_COVER_COLOR,
    StorageError,
    create_notebook,
    delete_notebook,
    list_notebook_covers,
    load_notebook,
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

        self.shelf = WorkspaceList()
        self.shelf.setAccessibleName("Notebooks")
        self.shelf.setViewMode(QListWidget.ViewMode.IconMode)
        self.shelf.setMovement(QListWidget.Movement.Static)
        self.shelf.setWrapping(True)
        self.shelf.setUniformItemSizes(True)
        self.shelf.setItemDelegate(CoverDelegate(self.shelf))
        self.shelf.setMinimumWidth(152)
        # Let Qt finish changing the selection before asking about unsaved edits.
        self.shelf.currentItemChanged.connect(self._select_notebook, Qt.ConnectionType.QueuedConnection)
        new_button = QPushButton("New notebook")
        new_button.setProperty("role", "primary")
        new_button.clicked.connect(self._new_notebook)
        sidebar = QVBoxLayout()
        sidebar.addWidget(new_button)
        sidebar.addWidget(self.shelf)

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
        header = QHBoxLayout()
        header.addWidget(self.title, stretch=1)
        header.addWidget(self.color_button)
        header.addWidget(self.rename_button)
        header.addWidget(self.delete_button)

        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName("Notebook content")
        self.editor.setPlaceholderText("Write your notes here")
        self.editor.document().modificationChanged.connect(self._show_modified)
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
        page.addWidget(self.editor)
        page.addLayout(footer)
        layout = QHBoxLayout(self)
        layout.setSpacing(18)
        layout.addLayout(sidebar, stretch=2)
        layout.addLayout(page, stretch=3)
        self._show_notebook(None, "", "")

    def _show_modified(self, modified: bool) -> None:
        self.status.setText("Unsaved changes" if modified else "")
        self.save_button.setEnabled(modified)

    def refresh(self) -> None:
        try:
            records = list_notebook_covers(self.database_path)
            selected = next((cover.id for cover in records if cover.id == self._notebook_id), None)
            title, body = ("", "") if selected is None else load_notebook(self.database_path, selected)
        except StorageError as error:
            QMessageBox.warning(self, "Could not load notebooks", str(error))
            return

        with QSignalBlocker(self.shelf):
            self.shelf.clear()
            for cover in records:
                self.shelf.addItem(self._shelf_item(cover.id, cover.title, cover.color))
        self._show_notebook(selected, title, body)

    @staticmethod
    def _shelf_item(notebook_id: int, title: str, color: str) -> QListWidgetItem:
        item = QListWidgetItem(title)
        item.setToolTip(escape(title))
        item.setData(NOTEBOOK_ID, notebook_id)
        item.setData(COVER_COLOR, color)
        item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, f"Notebook {notebook_id}")
        return item

    def _restore_selection(self) -> None:
        with QSignalBlocker(self.shelf):
            for row in range(self.shelf.count()):
                if self.shelf.item(row).data(NOTEBOOK_ID) == self._notebook_id:
                    self.shelf.setCurrentRow(row)
                    return
            self.shelf.setCurrentRow(-1)
            self.shelf.clearSelection()

    def _show_notebook(self, notebook_id: int | None, title: str, body: str) -> None:
        self._notebook_id = notebook_id
        self._restore_selection()
        opened = notebook_id is not None
        self.title.setText(title if opened else "Select or create a notebook")
        self.color_button.setEnabled(opened)
        self.rename_button.setEnabled(opened)
        self.delete_button.setEnabled(opened)
        self.editor.setEnabled(opened)
        self.editor.setPlainText(body)
        self.editor.document().setModified(False)
        self._show_modified(False)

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
        item = self.shelf.currentItem()
        if item is None:
            return
        self.open_notebook(item.data(NOTEBOOK_ID))

    def open_notebook(self, notebook_id: int) -> None:
        if notebook_id == self._notebook_id:
            return
        if not self.can_leave():
            self._restore_selection()
            return
        try:
            title, body = load_notebook(self.database_path, notebook_id)
        except StorageError as error:
            self._restore_selection()
            QMessageBox.warning(self, "Could not open notebook", str(error))
            return
        self._show_notebook(notebook_id, title, body)

    def _new_notebook(self) -> None:
        if not self.can_leave():
            return
        title, accepted = QInputDialog.getText(self, "New notebook", "Notebook title")
        if not accepted:
            return
        try:
            notebook_id = create_notebook(self.database_path, title)
        except (ValueError, StorageError) as error:
            QMessageBox.warning(self, "Could not create notebook", str(error))
            return
        title = title.strip()
        self.shelf.insertItem(0, self._shelf_item(notebook_id, title, DEFAULT_COVER_COLOR))
        self._show_notebook(notebook_id, title, "")
        self.editor.setFocus()

    def _custom_color(self) -> None:
        item = self.shelf.currentItem()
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
        for row in range(self.shelf.count()):
            item = self.shelf.item(row)
            if item.data(NOTEBOOK_ID) == self._notebook_id:
                item.setData(COVER_COLOR, color.upper())
                break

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
        self.shelf.currentItem().setText(title)
        self.shelf.currentItem().setToolTip(escape(title))

    def _save(self) -> bool:
        if self._notebook_id is None:
            return False
        try:
            save_notebook(self.database_path, self._notebook_id, self.editor.toPlainText())
        except StorageError as error:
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
        with QSignalBlocker(self.shelf):
            self.shelf.takeItem(self.shelf.currentRow())
        self._show_notebook(None, "", "")
