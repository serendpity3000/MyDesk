from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QFont, QImage, QImageReader, QTextCharFormat, QTextCursor, QTextDocument, QTextImageFormat,
    QTextListFormat,
)
from PySide6.QtWidgets import QTextEdit

from .storage import NotebookImage, NotebookPage


MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_EDGE = 8192
PAPER_MARGIN = 24
IMAGE_TYPES = {b"png": "image/png", b"jpeg": "image/jpeg"}
IMAGE_PREFIX = "mydesk-image:"
IMAGE_RESOURCE = QTextDocument.ResourceType.ImageResource


def _valid_size(size: QSize) -> bool:
    return (not size.isEmpty() and max(size.width(), size.height()) <= MAX_EDGE
            and size.width() * size.height() <= MAX_PIXELS)


def decode_image(data: bytes) -> tuple[NotebookImage, QImage]:
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Choose a nonempty image no larger than 10 MiB.")
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    media_type = IMAGE_TYPES.get(bytes(reader.format()))
    if not media_type:
        raise ValueError("Choose a readable PNG or JPEG image.")
    if not _valid_size(reader.size()):
        raise ValueError("Images must be at most 8192 pixels per side and 16 megapixels.")
    image = reader.read()
    if image.isNull() or not _valid_size(image.size()):
        raise ValueError("Could not decode this image within the size limit.")
    return NotebookImage(media_type, data), image


class PaperDocument(QTextDocument):
    def __init__(self) -> None:
        super().__init__()
        self.setDefaultFont(QFont("Segoe UI", 11))
        self.setDocumentMargin(PAPER_MARGIN)
        self.images: dict[str, NotebookImage] = {}
        self.originals: dict[str, QImage] = {}
        self.page_width = 0
        self.page_height = None

    @classmethod
    def from_page(cls, page: NotebookPage | None, width: int, height: int | None = None) -> "PaperDocument":
        document = cls()
        document.page_height = height
        document.fit_images(width)
        if page and page.content_format == "html":
            for key, image in page.images.items():
                if len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
                    raise ValueError("Invalid notebook image ID.")
                checked, decoded = decode_image(image.data)
                if checked.media_type != image.media_type:
                    raise ValueError("The saved image format is inconsistent.")
                document.add_image(key, image, decoded)
            document.setHtml(page.body)
            document.referenced_images()
        else:
            document.setPlainText(page.body if page else "")
        return document

    def loadResource(self, resource_type, name):
        # Only explicitly registered in-memory images are available to Qt.
        return None

    def add_image(self, key: str, image: NotebookImage, decoded: QImage) -> None:
        self.images[key] = image
        self.originals[key] = decoded
        self._register(key, decoded)

    def _register(self, key: str, image: QImage) -> None:
        if self.page_height and image.height() > self.page_height:
            image = image.scaledToHeight(self.page_height, Qt.TransformationMode.SmoothTransformation)
        if image.width() > self.page_width:
            image = image.scaledToWidth(self.page_width, Qt.TransformationMode.SmoothTransformation)
        self.addResource(IMAGE_RESOURCE, QUrl(IMAGE_PREFIX + key), image)

    def fit_images(self, width: int) -> None:
        if width == self.page_width:
            return
        self.page_width = width
        if self.originals:
            for key, image in self.originals.items():
                self._register(key, image)
            # Refresh layout without editing the document or adding an undo command.
            self.markContentsDirty(0, self.characterCount())

    def referenced_images(self) -> dict[str, NotebookImage]:
        used = {}
        block = self.begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fmt = iterator.fragment().charFormat()
                if fmt.isImageFormat():
                    name = fmt.toImageFormat().name()
                    key = name.removeprefix(IMAGE_PREFIX)
                    if not name.startswith(IMAGE_PREFIX) or key not in self.images:
                        raise ValueError("This notebook contains a missing or unsupported image.")
                    used[key] = self.images[key]
                iterator += 1
            block = block.next()
        return used


class PaperEditor(QTextEdit):
    modified = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("Notebook content")
        self.setPlaceholderText("Write your notes here")
        self.setAcceptRichText(False)
        self.setAcceptDrops(False)
        self.setTabChangesFocus(True)
        self.setStyleSheet("""
            QTextEdit {
                background: white; color: #233b39; border: 1px solid #ddd9d0;
                selection-background-color: #21665f; selection-color: white;
            }
            QTextEdit:focus { border-color: #9eafa5; }
        """)
        self.load_page(None)

    def _width(self) -> int:
        return max(1, self.viewport().width() - 2 * PAPER_MARGIN - 2)

    def load_page(self, page: NotebookPage | None) -> None:
        document = PaperDocument.from_page(page, self._width())
        self.rich = bool(page and page.content_format == "html")
        self.original_text = page.body if page else ""
        self.initial_text = document.toRawText()
        document.setParent(self)
        self.setDocument(document)
        document.setModified(False)
        document.modificationChanged.connect(self.modified)
        self.modified.emit(False)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        document = self.document()
        if isinstance(document, PaperDocument):
            document.fit_images(self._width())

    def insertFromMimeData(self, source) -> None:
        if source.hasText():
            self.insertPlainText(source.text())

    def insert_image(self, path: Path) -> None:
        with path.open("rb") as source:
            data = source.read(MAX_IMAGE_BYTES + 1)
        image, decoded = decode_image(data)
        key = uuid4().hex
        document = self.document()
        document.fit_images(self._width())
        document.add_image(key, image, decoded)
        fmt = QTextImageFormat()
        fmt.setName(IMAGE_PREFIX + key)
        cursor = self.textCursor()
        cursor.insertImage(fmt)
        self.setTextCursor(cursor)
        self.rich = True
        self.setFocus()

    def content(self) -> tuple[str, str, dict[str, NotebookImage]]:
        document = self.document()
        if self.rich:
            images = document.referenced_images()
            return document.toHtml(), "html", images
        raw = document.toRawText()
        body = self.original_text if raw == self.initial_text else raw.replace("\u2029", "\n")
        return body, "plain", {}

    def set_heading(self, level: int) -> None:
        selection = self.textCursor()
        cursor = QTextCursor(selection)
        if not cursor.hasSelection():
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        block = cursor.blockFormat()
        block.setHeadingLevel(level)
        cursor.mergeBlockFormat(block)
        chars = QTextCharFormat()
        chars.setFontPointSize((11, 19, 15)[level])
        chars.setFontWeight(QFont.Weight.Bold if level else QFont.Weight.Normal)
        cursor.mergeCharFormat(chars)
        cursor.endEditBlock()
        self.setTextCursor(selection)
        if not selection.hasSelection():
            self.mergeCurrentCharFormat(chars)
        self.rich = True
        self.setFocus()

    def set_emphasis(self, style: str, enabled: bool) -> None:
        chars = QTextCharFormat()
        if style == "bold":
            chars.setFontWeight(QFont.Weight.Bold if enabled else QFont.Weight.Normal)
        elif style == "italic":
            chars.setFontItalic(enabled)
        else:
            chars.setFontUnderline(enabled)
        self.mergeCurrentCharFormat(chars)
        self.rich = True
        self.setFocus()

    def toggle_list(self, style: QTextListFormat.Style) -> None:
        cursor = self.textCursor()
        cursor.beginEditBlock()
        current = cursor.currentList()
        if current and current.format().style() == style:
            block = cursor.blockFormat()
            block.setObjectIndex(-1)
            block.setIndent(0)
            cursor.setBlockFormat(block)
        else:
            fmt = QTextListFormat()
            fmt.setStyle(style)
            fmt.setIndent(1)
            cursor.createList(fmt)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.rich = True
        self.setFocus()
