from html import escape
from pathlib import Path

from PySide6.QtCore import QFile, QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPen, QShortcut
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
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
from .document_previews import PREVIEW_KEY, DocumentPreviews
from .storage import (
    Document,
    StorageError,
    create_document_collection,
    delete_document_collection,
    document_folders,
    move_document,
    rename_document_collection,
    list_documents,
    mark_document_for_removal,
    update_document,
)
from .theme import TitleLabel, WorkspaceList


class DocumentCover(QStyledItemDelegate):
    def __init__(self, library, previews: DocumentPreviews) -> None:
        super().__init__(library)
        self.previews = previews

    def sizeHint(self, option, index) -> QSize:
        return QSize(134, 174)

    def paint(self, painter, option, index) -> None:
        painter.save()
        rect = QRectF(option.rect).adjusted(4, 4, -4, -4)
        document = index.data(Qt.ItemDataRole.UserRole)
        paper = rect.adjusted(12, 3, -12, -36)
        painter.fillRect(paper.translated(2, 3), QColor("#ded7ca"))
        painter.fillRect(paper, QColor("#ffffff"))
        painter.setPen(QColor("#c4bdb0"))
        painter.drawRect(paper)
        image = self.previews.cache.get(index.data(PREVIEW_KEY))
        if image and not image.isNull():
            size = image.size().scaled(paper.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(0, 0, size.width(), size.height())
            target.moveCenter(paper.center())
            painter.setRenderHint(painter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(target, image)
        else:
            painter.setPen(QColor("#a4402c"))
            painter.drawText(paper, Qt.AlignmentFlag.AlignCenter, "Pending" if document.pending_delete else "PDF")
        painter.setPen(QColor("#233b39"))
        title = option.fontMetrics.elidedText(document.title, Qt.TextElideMode.ElideRight, int(rect.width()) - 8)
        painter.drawText(rect.adjusted(0, rect.height() - 32, 0, 0), Qt.AlignmentFlag.AlignCenter, title)
        if option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus):
            painter.setPen(QPen(QColor("#994818" if option.state & QStyle.StateFlag.State_HasFocus else "#21665f"), 2))
            painter.drawRoundedRect(rect, 5, 5)
        painter.restore()


class DocumentView(QWidget):
    folders_changed = Signal()

    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self._documents: list[Document] = []
        self.groups = []
        self._pdf: QPdfDocument | None = None
        self._device: QFile | None = None

        self.pages = QStackedWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pages)
        self.library_page = self._library_page()
        self.reader_page = self._reader_page()
        self.pages.addWidget(self.library_page)
        self.pages.addWidget(self.reader_page)
        self._update_pages()

    def _library_page(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setSpacing(16)
        side = QVBoxLayout()
        side.addWidget(QLabel("Collections"))
        self.categories = WorkspaceList()
        self.categories.setAccessibleName("Document collections")
        self.categories.setFixedWidth(155)
        self.categories.currentItemChanged.connect(self._filter)
        side.addWidget(self.categories)
        self.new_collection_button = QPushButton("New collection")
        self.new_collection_button.clicked.connect(self._change_collection)
        self.rename_collection_button = QPushButton("Rename")
        self.rename_collection_button.clicked.connect(lambda: self._change_collection(rename=True))
        self.delete_collection_button = QPushButton("Delete")
        self.delete_collection_button.setProperty("role", "danger")
        self.delete_collection_button.clicked.connect(self._delete_collection)
        side.addWidget(self.new_collection_button)
        side.addWidget(self.rename_collection_button)
        side.addWidget(self.delete_collection_button)
        layout.addLayout(side)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by title")
        self.search.setAccessibleName("Search documents by title")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.import_button = QPushButton("Import PDF")
        self.import_button.setProperty("role", "primary")
        self.import_button.clicked.connect(self._import)
        header = QHBoxLayout()
        header.addWidget(self.search, stretch=1)
        header.addWidget(self.import_button)

        self.library = WorkspaceList()
        self.library.setAccessibleName("Documents")
        self.library.setViewMode(QListWidget.ViewMode.IconMode)
        self.library.setMovement(QListWidget.Movement.Static)
        self.library.setWrapping(True)
        self.library.setUniformItemSizes(True)
        self.library.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.previews = DocumentPreviews(self.library, self.database_path)
        self._pending_removal: Document | None = None
        self.previews.released.connect(self._finish_pending_removal)
        self.library.setItemDelegate(DocumentCover(self.library, self.previews))
        self.library.itemClicked.connect(self._open)
        self.library.itemActivated.connect(self._open)
        self.library.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.library.customContextMenuRequested.connect(self._context_menu)
        self.menu_shortcut = QShortcut(QKeySequence("Shift+F10"), self.library)
        self.menu_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.menu_shortcut.activated.connect(self._keyboard_menu)
        self.status = QLabel()
        self.status.setProperty("role", "status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.hide()
        self.empty = QLabel("No matching documents")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content = QVBoxLayout()
        content.addLayout(header)
        content.addWidget(self.status)
        content.addWidget(self.library, stretch=1)
        content.addWidget(self.empty, stretch=1)
        layout.addLayout(content, stretch=1)
        return page

    def _reader_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        self.back_button = QPushButton()
        self.back_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ArrowBack))
        self.back_button.setAccessibleName("Back to document library")
        self.back_button.setToolTip(self.back_button.accessibleName())
        self.back_button.clicked.connect(self.close_reader)
        self.title = TitleLabel()
        toolbar.addWidget(self.back_button)
        toolbar.addWidget(self.title, stretch=1)
        self.previous_button = QPushButton("Previous")
        self.previous_button.clicked.connect(lambda: self._move_page(-1))
        self.next_button = QPushButton("Next")
        self.next_button.clicked.connect(lambda: self._move_page(1))
        self.page_number = QSpinBox()
        self.page_number.setAccessibleName("Page number")
        self.page_number.setKeyboardTracking(False)
        self.page_number.setMinimumSize(64, self.previous_button.sizeHint().height())
        self.page_number.valueChanged.connect(self._jump)
        self.page_label = QLabel()
        toolbar.addWidget(self.previous_button)
        toolbar.addWidget(self.page_number)
        toolbar.addWidget(self.page_label)
        toolbar.addWidget(self.next_button)
        self.zoom_out = QPushButton("−")
        self.zoom_in = QPushButton("+")
        self.fit_button = QPushButton("Fit")
        for button, label in ((self.zoom_out, "Zoom out"), (self.zoom_in, "Zoom in"),
                              (self.fit_button, "Fit page")):
            button.setAccessibleName(label)
            button.setToolTip(label)
            toolbar.addWidget(button)
        self.zoom_out.clicked.connect(lambda: self._zoom(-1))
        self.zoom_in.clicked.connect(lambda: self._zoom(1))
        self.fit_button.clicked.connect(self._fit)
        layout.addLayout(toolbar)
        self.reader = QPdfView()
        self.reader.setPageMode(QPdfView.PageMode.SinglePage)
        self.reader.pageNavigator().currentPageChanged.connect(self._update_pages)
        layout.addWidget(self.reader, stretch=1)
        return page

    def recover(self) -> None:
        try:
            errors = recover_documents(self.database_path)
        except StorageError as error:
            errors = [str(error)]
        if errors:
            QMessageBox.warning(self, "Document recovery pending", "\n\n".join(errors))

    @property
    def collection_key(self) -> int | None:
        item = self.categories.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def open_collection(self, key: int | None) -> None:
        self.search.clear()
        self._select_collection(key)

    def _select_collection(self, key: int | None) -> None:
        for row in range(self.categories.count()):
            if self.categories.item(row).data(Qt.ItemDataRole.UserRole) == key:
                self.categories.setCurrentRow(row)
                return
        self.categories.setCurrentRow(0)

    def refresh(self, selected: Document | None = None) -> None:
        try:
            self._documents = list_documents(self.database_path)
            self.groups = document_folders(self.database_path)
        except StorageError as error:
            QMessageBox.warning(self, "Could not load documents", str(error))
            return
        key = self.collection_key
        if selected:
            self.search.clear()
        with QSignalBlocker(self.categories):
            self.categories.clear()
            for group, name, count in self.groups:
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, group)
                item.setToolTip(escape(f"{name} · {count} active documents"))
                self.categories.addItem(item)
            self._select_collection(key)
        self._filter()
        if selected:
            for row in range(self.library.count()):
                item = self.library.item(row)
                if item.data(Qt.ItemDataRole.UserRole) == selected:
                    self.library.setCurrentItem(item)
                    self.library.scrollToItem(item)
                    break
        self.folders_changed.emit()

    def _change_collection(self, *, rename: bool = False) -> None:
        key = self.collection_key
        title = "Rename collection" if rename else "New collection"
        current = self.categories.currentItem().text() if rename else ""
        name, accepted = QInputDialog.getText(self, title, "Collection name", text=current)
        if not accepted:
            return
        try:
            if rename:
                rename_document_collection(self.database_path, key, name)
            else:
                key = create_document_collection(self.database_path, name)
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, title, str(error))
            return
        self.refresh()
        self.open_collection(key)

    def _delete_collection(self) -> None:
        key = self.collection_key
        if not key:
            return
        name = self.categories.currentItem().text()
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(
            self, "Delete collection", f'Delete "{name}"? Its documents will remain in All and Unfiled.',
            buttons.Yes | buttons.Cancel, buttons.Cancel,
        ) != buttons.Yes:
            return
        try:
            delete_document_collection(self.database_path, key)
        except StorageError as error:
            QMessageBox.warning(self, "Could not delete collection", str(error))
            return
        self.refresh()
        self.open_collection(None)

    def _move(self, document: Document, key: int | None) -> None:
        try:
            move_document(self.database_path, document, key)
        except StorageError as error:
            QMessageBox.warning(self, "Could not move document", str(error))
            return
        self.refresh()

    def _filter(self) -> None:
        key = self.collection_key
        self.rename_collection_button.setEnabled(bool(key))
        self.delete_collection_button.setEnabled(bool(key))
        query = self.search.text().strip().casefold()
        self.status.clear()
        self.status.hide()
        self.library.clear()
        for document in self._documents:
            if key is not None and (document.collection_id or 0) != key:
                continue
            if query not in document.title.casefold():
                continue
            item = QListWidgetItem(document.title)
            item.setData(Qt.ItemDataRole.UserRole, document)
            item.setToolTip(escape(f"{document.title}\n{document.category if document.collection_id else 'Unfiled'}"))
            if document.pending_delete:
                item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, "Removal pending")
            self.library.addItem(item)
        self.empty.setVisible(not self.library.count())
        self.library.setVisible(bool(self.library.count()))
        self.previews.schedule()

    def _keyboard_menu(self) -> None:
        item = self.library.currentItem()
        if item:
            self._context_menu(self.library.visualItemRect(item).center())

    def _context_menu(self, point) -> None:
        item = self.library.itemAt(point)
        if item:
            menu = self.context_menu(item.data(Qt.ItemDataRole.UserRole))
            menu.exec(self.library.viewport().mapToGlobal(point))
            menu.deleteLater()

    def context_menu(self, document: Document) -> QMenu:
        menu = QMenu(self.library)
        if document.pending_delete:
            menu.addAction("Retry removal", lambda: self._remove(document))
        else:
            menu.addAction("Rename", lambda: self._rename_document(document))
            move = menu.addMenu("Move to collection")
            for key, name, _ in self.groups:
                if key is None:
                    continue
                label = name.replace("&", "&&") if key else "No collection"
                action = move.addAction(label)
                action.setEnabled((key or None) != document.collection_id)
                action.triggered.connect(lambda checked=False, group=key: self._move(document, group or None))
            menu.addSeparator()
            menu.addAction("Remove", lambda: self._remove(document))
        return menu

    def _open(self, item: QListWidgetItem) -> None:
        if not self.library.isVisible() or item.listWidget() is not self.library:
            return
        document = item.data(Qt.ItemDataRole.UserRole)
        self.status.clear()
        self.status.hide()
        if document.pending_delete:
            self.status.setText("Removal is pending. Close other PDF viewers and retry from the cover menu.")
            self.status.show()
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
                    self.title.setText(document.title)
                    self.pages.setCurrentWidget(self.reader_page)
                    self._fit()
                    self.reader.pageNavigator().jump(0, QPointF())
                    self._update_pages()
                    return
                except PasswordRequired as error:
                    self.close_reader()
                    password = self._password(str(error))
                    if password is None:
                        self.status.setText("Select the PDF again to enter its password.")
                        self.status.show()
                        return
        except StorageError as error:
            self.close_reader()
            self.status.setText(str(error))
            self.status.show()

    def close_reader(self) -> None:
        if self._pdf is not None:
            self.reader.setDocument(None)
            self._pdf.close()
            self._device.close()
            self._pdf = None
            self._device = None
        self._update_pages()
        if self.pages.currentWidget() is self.reader_page:
            self.pages.setCurrentWidget(self.library_page)
            self.library.setFocus()

    def _update_pages(self) -> None:
        count = self._pdf.pageCount() if self._pdf else 0
        page = self.reader.pageNavigator().currentPage()
        with QSignalBlocker(self.page_number):
            self.page_number.setRange(1, max(1, count))
            self.page_number.setValue(page + 1)
        self.page_number.setEnabled(bool(count))
        self.page_label.setText(f"of {count}" if count else "")
        self.previous_button.setEnabled(count > 0 and page > 0)
        self.next_button.setEnabled(page + 1 < count)

    def _jump(self, number: int) -> None:
        if self._pdf and 1 <= number <= self._pdf.pageCount():
            self.reader.pageNavigator().jump(number - 1, QPointF())

    def _move_page(self, step: int) -> None:
        self._jump(self.reader.pageNavigator().currentPage() + 1 + step)

    def _fit(self) -> None:
        self.reader.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.zoom_out.setEnabled(True)
        self.zoom_in.setEnabled(True)

    def _zoom(self, step: int) -> None:
        if not self._pdf:
            return
        factor = self.reader.zoomFactor()
        if self.reader.zoomMode() == QPdfView.ZoomMode.FitInView:
            # Fit mode does not report its effective scale through zoomFactor().
            page = self._pdf.pagePointSize(self.reader.pageNavigator().currentPage())
            area = self.reader.viewport().rect().marginsRemoved(self.reader.documentMargins())
            if page.isEmpty() or area.isEmpty():
                return
            factor = min(area.width() / page.width(), area.height() / page.height()) * 72 / self.reader.logicalDpiY()
        factor = max(0.05, min(4.0, factor * 1.25 ** step))
        self.reader.setZoomMode(QPdfView.ZoomMode.Custom)
        self.reader.setZoomFactor(factor)
        self.zoom_out.setEnabled(factor > 0.05)
        self.zoom_in.setEnabled(factor < 4.0)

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
                document = import_pdf(
                    self.database_path, Path(filename), password, collection_id=self.collection_key or None
                )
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

    def _rename_document(self, document: Document) -> None:
        value, accepted = QInputDialog.getText(
            self, "Edit document", "Document title", text=document.title
        )
        if not accepted:
            return
        try:
            update_document(self.database_path, document, title=value.strip())
        except (StorageError, ValueError) as error:
            QMessageBox.warning(self, "Could not update document", str(error))
            return
        self.refresh()

    def _remove(self, document: Document) -> None:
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
        if self.previews.active and self.previews.active[:2] == (document.id, document.relative_path):
            # The confirmed removal is already durable. Wait for the worker to close its QFile.
            self._pending_removal = document
            self.refresh()
            return
        self._finish_removal(document)

    def _finish_pending_removal(self) -> None:
        if self._pending_removal:
            document = self._pending_removal
            self._pending_removal = None
            self._finish_removal(document)

    def _finish_removal(self, document: Document) -> None:
        try:
            retry_removal(self.database_path, document)
        except StorageError as error:
            QMessageBox.warning(self, "Removal pending", str(error))
        self.refresh()
