from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .storage import (
    StorageError,
    create_text_memo,
    delete_text_memo,
    list_text_memos,
    update_text_memo,
)


MEMO_ID_ROLE = Qt.ItemDataRole.UserRole
MEMO_BODY_ROLE = MEMO_ID_ROLE + 1


class MemoView(QWidget):
    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self._loaded_item: QListWidgetItem | None = None

        self.memo_list = QListWidget()
        self.memo_list.setAccessibleName("Saved memos")
        # Wait for Qt to finish the selection before opening a modal dialog.
        self.memo_list.currentItemChanged.connect(self._select_memo, Qt.ConnectionType.QueuedConnection)

        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName("Memo text")
        self.editor.setPlaceholderText("Enter memo text")

        new_button = QPushButton("New memo")
        new_button.clicked.connect(self._new_memo)
        save_button = QPushButton("Save")
        save_button.clicked.connect(self._save_memo)
        cancel_button = QPushButton("Cancel")
        cancel_button.clicked.connect(self.discard_changes)
        self.delete_button = QPushButton("Delete")
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(self._delete_memo)

        sidebar = QVBoxLayout()
        sidebar.addWidget(new_button)
        sidebar.addWidget(QLabel("Saved memos"))
        sidebar.addWidget(self.memo_list)

        actions = QHBoxLayout()
        actions.addWidget(save_button)
        actions.addWidget(cancel_button)
        actions.addStretch()
        actions.addWidget(self.delete_button)

        form = QVBoxLayout()
        form.addWidget(QLabel("Memo text"))
        form.addWidget(self.editor)
        form.addLayout(actions)

        layout = QHBoxLayout(self)
        layout.addLayout(sidebar, stretch=1)
        layout.addLayout(form, stretch=2)

    def refresh(self) -> None:
        try:
            memos = list_text_memos(self.database_path)
        except StorageError as error:
            QMessageBox.warning(self, "Could not load memos", str(error))
            return

        selected = self._loaded_item
        selected_id = selected.data(MEMO_ID_ROLE) if selected is not None else None
        with QSignalBlocker(self.memo_list):
            self.memo_list.clear()
            for row, (memo_id, body) in enumerate(memos):
                item = QListWidgetItem()
                item.setData(MEMO_ID_ROLE, memo_id)
                self._set_item_body(item, body)
                self.memo_list.addItem(item)
                if memo_id == selected_id:
                    self.memo_list.setCurrentRow(row)
        self._load_item(self.memo_list.currentItem())

    def discard_changes(self) -> bool:
        if not self._confirm_discard():
            return False
        if self.editor.document().isModified():
            self._load_item(self._loaded_item)
        return True

    def _confirm_discard(self) -> bool:
        if not self.editor.document().isModified():
            return True

        answer = QMessageBox.warning(
            self,
            "Unsaved memo",
            "Discard your unsaved memo changes?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Discard

    def _select_memo(self) -> None:
        current = self.memo_list.currentItem()
        if current is self._loaded_item:
            return
        if not self._confirm_discard():
            self._set_list_selection(self._loaded_item)
            return
        self._load_item(current)

    def _new_memo(self) -> None:
        if self._confirm_discard():
            self._set_list_selection(None)
            self._load_item(None)
            self.editor.setFocus()

    def _set_list_selection(self, item: QListWidgetItem | None) -> None:
        with QSignalBlocker(self.memo_list):
            if item is None:
                self.memo_list.setCurrentRow(-1)
                self.memo_list.clearSelection()
            else:
                self.memo_list.setCurrentItem(item)

    def _load_item(self, item: QListWidgetItem | None) -> None:
        self._loaded_item = item
        self.editor.setPlainText(item.data(MEMO_BODY_ROLE) if item is not None else "")
        self.editor.document().setModified(False)
        self.delete_button.setEnabled(item is not None)

    @staticmethod
    def _set_item_body(item: QListWidgetItem, body: str) -> None:
        preview = " ".join(body.split())
        item.setText(preview if len(preview) <= 72 else preview[:69] + "...")
        item.setData(MEMO_BODY_ROLE, body)

    def _save_memo(self) -> None:
        body = self.editor.toPlainText()
        item = self._loaded_item
        try:
            if item is None:
                memo_id = create_text_memo(self.database_path, body)
            else:
                update_text_memo(self.database_path, item.data(MEMO_ID_ROLE), body)
        except (ValueError, StorageError) as error:
            QMessageBox.warning(self, "Could not save memo", str(error))
            self.editor.setFocus()
            return

        if item is None:
            item = QListWidgetItem()
            item.setData(MEMO_ID_ROLE, memo_id)
            self._set_item_body(item, body)
            with QSignalBlocker(self.memo_list):
                self.memo_list.insertItem(0, item)
                self.memo_list.setCurrentItem(item)
        else:
            self._set_item_body(item, body)

        self._loaded_item = item
        self.editor.document().setModified(False)
        self.delete_button.setEnabled(True)

    def _delete_memo(self) -> None:
        item = self._loaded_item
        if item is None:
            return

        answer = QMessageBox.question(
            self,
            "Delete memo",
            "Delete this memo and any unsaved changes to it?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            delete_text_memo(self.database_path, item.data(MEMO_ID_ROLE))
        except StorageError as error:
            QMessageBox.warning(self, "Could not delete memo", str(error))
            return

        with QSignalBlocker(self.memo_list):
            self.memo_list.takeItem(self.memo_list.row(item))
        self._set_list_selection(None)
        self._load_item(None)
