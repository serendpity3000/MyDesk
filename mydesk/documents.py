from html import escape
from pathlib import Path

from PySide6.QtCore import QFile, QPointF, QSignalBlocker, Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .document_files import (
    PasswordRequired,
    import_pdf,
    managed_path,
    open_pdf,
    recover_documents,
    retry_removal,
)
from .storage import (
    Document,
    StorageError,
    list_documents,
    mark_document_for_removal,
    update_document,
)
from .theme import TitleLabel, WorkspaceList


class DocumentView(QWidget):
    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self._documents: list[Document] = []
        self._selected: Document | None = None
        self._pdf: QPdfDocument | None = None
        self._device: QFile | None = None

        self.import_button = QPushButton("Import PDF")
        self.import_button.setProperty("role", "primary")
        self.import_button.clicked.connect(self._import)
        self.categories = QComboBox()
        self.categories.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.categories.setMinimumContentsLength(10)
        self.categories.setAccessibleName("Category filter")
        self.categories.currentIndexChanged.connect(self._filter)
        self.library = WorkspaceList()
        self.library.setAccessibleName("Documents")
        self.library.currentItemChanged.connect(self._select, Qt.ConnectionType.QueuedConnection)
        self.library.itemClicked.connect(self._retry_open)
        sidebar = QVBoxLayout()
        sidebar.addWidget(self.import_button)
        sidebar.addWidget(QLabel("Category"))
        sidebar.addWidget(self.categories)
        sidebar.addWidget(self.library)

        self.title = TitleLabel()
        self.rename_button = QPushButton("Rename")
        self.rename_button.clicked.connect(self._rename)
        self.category_button = QPushButton("Change category")
        self.category_button.clicked.connect(self._change_category)
        self.remove_button = QPushButton("Remove")
        self.remove_button.setProperty("role", "danger")
        self.remove_button.clicked.connect(self._remove)
        actions = QHBoxLayout()
        actions.addWidget(self.rename_button)
        actions.addWidget(self.category_button)
        actions.addStretch()
        actions.addWidget(self.remove_button)

        self.reader = QPdfView()
        policy = self.reader.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.reader.setSizePolicy(policy)
        self.reader.setPageMode(QPdfView.PageMode.SinglePage)
        self.reader.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.reader.pageNavigator().currentPageChanged.connect(self._update_pages)
        self.previous_button = QPushButton("Previous")
        self.previous_button.clicked.connect(lambda: self._move_page(-1))
        self.next_button = QPushButton("Next")
        self.next_button.clicked.connect(lambda: self._move_page(1))
        self.page_label = QLabel()
        navigation = QHBoxLayout()
        navigation.addWidget(self.previous_button)
        navigation.addWidget(self.page_label, alignment=Qt.AlignmentFlag.AlignCenter)
        navigation.addWidget(self.next_button)
        self.status = QLabel()
        self.status.setProperty("role", "status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)

        panel = QVBoxLayout()
        panel.addWidget(self.title)
        panel.addLayout(actions)
        panel.addWidget(self.status)
        panel.addWidget(self.reader, stretch=1)
        panel.addLayout(navigation)
        layout = QHBoxLayout(self)
        layout.setSpacing(18)
        layout.addLayout(sidebar, stretch=1)
        layout.addLayout(panel, stretch=3)
        self._display(None)

    def recover(self) -> None:
        try:
            errors = recover_documents(self.database_path)
        except StorageError as error:
            errors = [str(error)]
        if errors:
            QMessageBox.warning(self, "Document recovery pending", "\n\n".join(errors))

    def refresh(self, selected: Document | None = None) -> None:
        try:
            self._documents = list_documents(self.database_path)
        except StorageError as error:
            QMessageBox.warning(self, "Could not load documents", str(error))
            return
        category = self.categories.currentData()
        if selected is not None and category is not None:
            category = selected.category
        with QSignalBlocker(self.categories):
            self.categories.clear()
            self.categories.addItem("All", None)
            for name in sorted({doc.category for doc in self._documents}, key=str.casefold):
                self.categories.addItem(name, name)
            self.categories.setCurrentIndex(max(0, self.categories.findData(category)))
        self.categories.setToolTip(escape(self.categories.currentText()))
        self._fill_library(selected or self._selected)

    def _filter(self) -> None:
        self.categories.setToolTip(escape(self.categories.currentText()))
        self._fill_library(self._selected)

    def _fill_library(self, selected: Document | None) -> None:
        category = self.categories.currentData()
        current = None
        with QSignalBlocker(self.library):
            self.library.clear()
            for document in self._documents:
                if category is not None and document.category != category:
                    continue
                label = document.title
                if document.pending_delete:
                    label += " (removal pending)"
                item = QListWidgetItem(label)
                item.setToolTip(escape(label))
                item.setData(Qt.ItemDataRole.UserRole, document)
                self.library.addItem(item)
                if selected and (document.id, document.relative_path) == (selected.id, selected.relative_path):
                    self.library.setCurrentItem(item)
                    current = document
        self._display(current)

    def _select(self) -> None:
        # The queued signal can arrive after navigation or window close releases the reader.
        if not self.isVisible():
            return
        item = self.library.currentItem()
        self._display(item.data(Qt.ItemDataRole.UserRole) if item else None)

    def _retry_open(self, item: QListWidgetItem) -> None:
        if self._pdf is None and item.data(Qt.ItemDataRole.UserRole) == self._selected:
            self._display(self._selected)

    def _display(self, document: Document | None) -> None:
        keep_open = (
            self._pdf is not None and document is not None and not document.pending_delete
            and self._selected is not None
            and (document.id, document.relative_path) == (self._selected.id, self._selected.relative_path)
        )
        if not keep_open:
            self.close_reader()
        self._selected = document
        active = document is not None and not document.pending_delete
        self.rename_button.setEnabled(active)
        self.category_button.setEnabled(active)
        self.remove_button.setEnabled(document is not None)
        self.remove_button.setText("Retry removal" if document and document.pending_delete else "Remove")
        self.title.setText(document.title if document else "Select or import a PDF")
        self.status.clear()
        if document is None or keep_open:
            return
        if document.pending_delete:
            self.status.setText("Removal is pending. Close other PDF viewers and retry.")
            return
        try:
            path = managed_path(self.database_path, document)
            password = ""
            while True:
                self._device = QFile(str(path))
                self._pdf = QPdfDocument()
                try:
                    open_pdf(self._pdf, self._device, password)
                    self.reader.setDocument(self._pdf)
                    self.reader.show()
                    self.reader.pageNavigator().jump(0, QPointF())
                    self._update_pages()
                    return
                except PasswordRequired as error:
                    self.close_reader()
                    password = self._password(str(error))
                    if password is None:
                        self.status.setText("Select the PDF again to enter its password.")
                        return
        except StorageError as error:
            self.close_reader()
            self.status.setText(str(error))

    def close_reader(self) -> None:
        self.reader.hide()
        if self._pdf is not None:
            self.reader.setDocument(None)
            self._pdf.close()
            self._device.close()
            self._pdf = None
            self._device = None
        self._update_pages()

    def _update_pages(self) -> None:
        count = self._pdf.pageCount() if self._pdf else 0
        page = self.reader.pageNavigator().currentPage()
        self.page_label.setText(f"Page {page + 1} of {count}" if count else "")
        self.previous_button.setEnabled(count > 0 and page > 0)
        self.next_button.setEnabled(page + 1 < count)

    def _move_page(self, step: int) -> None:
        navigator = self.reader.pageNavigator()
        target = navigator.currentPage() + step
        if self._pdf and 0 <= target < self._pdf.pageCount():
            navigator.jump(target, QPointF())

    def _password(self, message: str) -> str | None:
        password, accepted = QInputDialog.getText(
            self, "PDF password", message, QLineEdit.EchoMode.Password
        )
        return password if accepted else None

    def _import(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Import PDF", "", "PDF files (*.pdf)")
        if not filename:
            return
        password = ""
        while True:
            try:
                document = import_pdf(self.database_path, Path(filename), password)
            except PasswordRequired as error:
                password = self._password(str(error))
                if password is None:
                    return
            except StorageError as error:
                QMessageBox.warning(self, "PDF import", str(error))
                self.refresh()
                return
            else:
                self.refresh(document)
                return

    def _rename(self) -> None:
        self._edit_metadata("title", self._selected.title)

    def _change_category(self) -> None:
        self._edit_metadata("category", self._selected.category)

    def _edit_metadata(self, field: str, current: str) -> None:
        value, accepted = QInputDialog.getText(
            self, "Edit document", f"Document {field}", text=current
        )
        if not accepted:
            return
        try:
            update_document(self.database_path, self._selected, **{field: value.strip()})
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, "Could not update document", str(error))
            return
        self.refresh()

    def _remove(self) -> None:
        document = self._selected
        if not document:
            return
        if not document.pending_delete:
            buttons = QMessageBox.StandardButton
            answer = QMessageBox.question(
                self, "Remove document", f'Remove the MyDesk copy of "{document.title}"?',
                buttons.Yes | buttons.Cancel, buttons.Cancel,
            )
            if answer != buttons.Yes:
                return
            try:
                managed_path(self.database_path, document)
                mark_document_for_removal(self.database_path, document)
            except StorageError as error:
                QMessageBox.warning(self, "Could not remove document", str(error))
                return
        self.close_reader()
        try:
            retry_removal(self.database_path, document)
        except StorageError as error:
            QMessageBox.warning(self, "Removal pending", str(error))
        self.refresh()
