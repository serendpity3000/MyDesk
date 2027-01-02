"""Render visible PDF covers with one short-lived file handle at a time."""

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QEvent, QFile, QObject, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtPdf import QPdfDocument

from .document_files import managed_path, open_pdf
from .storage import Document, StorageError

PREVIEW_KEY = Qt.ItemDataRole.UserRole + 1


def _render(database_path: Path, document: Document) -> QImage:
    device = QFile(str(managed_path(database_path, document)))
    pdf = QPdfDocument()
    try:
        open_pdf(pdf, device)
        size = pdf.pagePointSize(0).toSize().scaled(204, 254, Qt.AspectRatioMode.KeepAspectRatio)
        return pdf.render(0, size) if not size.isEmpty() else QImage()
    finally:
        pdf.close()
        device.close()


class _PreviewTask(QRunnable):
    def __init__(self, database_path, document, key, finished):
        super().__init__()
        self.database_path = database_path
        self.document = document
        self.key = key
        self.finished = finished

    def run(self) -> None:
        image = QImage()
        try:
            image = _render(self.database_path, self.document)
        except StorageError:
            # Missing, damaged and password-protected PDFs use the generic cover.
            pass
        finally:
            self.finished.emit(self.key, image)


class DocumentPreviews(QObject):
    finished = Signal(object, QImage)
    released = Signal()

    def __init__(self, library, database_path: Path) -> None:
        super().__init__(library)
        self.library = library
        self.database_path = database_path
        self.cache = OrderedDict()
        self.active = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.finished.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._next)
        library.verticalScrollBar().valueChanged.connect(self.schedule)
        library.viewport().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Resize):
            self.schedule()
        return False

    def schedule(self) -> None:
        self.timer.start(0)

    def _next(self) -> None:
        if self.active is not None or not self.library.isVisible():
            return
        viewport = self.library.viewport().rect()
        for row in range(self.library.count()):
            item = self.library.item(row)
            rect = self.library.visualItemRect(item)
            if rect.top() > viewport.bottom():
                break
            if not viewport.intersects(rect):
                continue
            document = item.data(Qt.ItemDataRole.UserRole)
            if document.pending_delete:
                continue
            key = item.data(PREVIEW_KEY)
            if key is None:
                try:
                    info = managed_path(self.database_path, document).stat()
                    key = (document.id, document.relative_path, info.st_ino, info.st_size, info.st_mtime_ns)
                except (StorageError, OSError):
                    continue
                item.setData(PREVIEW_KEY, key)
            if key in self.cache:
                self.cache.move_to_end(key)
                continue
            self.active = key
            self.pool.start(_PreviewTask(self.database_path, document, key, self.finished))
            return

    def _complete(self, key, image: QImage) -> None:
        self.active = None
        self.cache[key] = image
        # A large viewport may show more than the usual cache capacity. Keep at
        # least one full screen of covers to avoid cycling through evictions.
        area = self.library.viewport().size()
        cell = self.library.sizeHintForIndex(self.library.model().index(0, 0))
        capacity = 96
        if not cell.isEmpty():
            capacity = max(capacity, (area.width() // cell.width() + 1) * (area.height() // cell.height() + 1))
        if len(self.cache) > capacity:
            self.cache.popitem(last=False)
        self.library.viewport().update()
        self.released.emit()
        self.schedule()

    def shutdown(self) -> None:
        self.timer.stop()
        self.pool.waitForDone()
