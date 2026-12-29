"""Export saved notebook snapshots without opening them in the editor."""

import os
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from docx import Document
from docx.shared import Inches, Pt
from PySide6.QtCore import QBuffer, QIODevice, QMarginsF, QSizeF
from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextListFormat

from .notebook_editor import IMAGE_PREFIX, PAPER_MARGIN, PaperDocument
from .storage import NotebookPage


def _blocks(document: PaperDocument):
    block = document.begin()
    while block.isValid():
        yield block
        block = block.next()


def _plain_text(page: NotebookPage) -> bytes:
    if page.content_format == "plain":
        return page.body.encode("utf-8")
    document = PaperDocument.from_page(page, 640)
    lines = []
    for block in _blocks(document):
        text = block.text().replace("\ufffc", "[Image]").replace("\u2028", "\n")
        listing = block.textList()
        if listing:
            marker = f"{listing.itemNumber(block) + 1}." if listing.format().style() == QTextListFormat.Style.ListDecimal else "•"
            text = f"{marker} {text}"
        lines.append(text)
    return "\n".join(lines).encode("utf-8")


def _pdf(page: NotebookPage) -> bytes:
    output = QBuffer()
    output.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QPdfWriter(output)
    writer.setResolution(96)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter)
    writer.setTitle(page.title)
    # Match the document layout to the printable rectangle, including the paper margins.
    document = PaperDocument.from_page(
        page, writer.width() - 2 * PAPER_MARGIN - 2, writer.height() - 2 * PAPER_MARGIN - 2
    )
    document.setPageSize(QSizeF(writer.width(), writer.height()))
    document.print_(writer)
    del writer
    data = bytes(output.data())
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise OSError("Could not finish writing the PDF.")
    return data


def _word(page: NotebookPage) -> bytes:
    document = PaperDocument.from_page(page, 640)
    result = Document()
    # Word's core properties limit titles to 255 characters.
    result.core_properties.title = page.title[:255]
    section = result.sections[0]
    max_width = section.page_width - section.left_margin - section.right_margin
    max_height = section.page_height - section.top_margin - section.bottom_margin - Inches(0.25)
    for block in _blocks(document):
        heading = block.blockFormat().headingLevel()
        listing = block.textList()
        style = f"Heading {heading}" if heading else "Normal"
        if listing:
            style = "List Number" if listing.format().style() == QTextListFormat.Style.ListDecimal else "List Bullet"
        paragraph = result.add_paragraph(style=style)
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            fmt = fragment.charFormat()
            if fmt.isImageFormat():
                key = fmt.toImageFormat().name().removeprefix(IMAGE_PREFIX)
                image = document.originals[key]
                # Use the decoded orientation and retain the image's position in the paragraph.
                buffer = QBuffer()
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                if not image.save(buffer, "PNG"):
                    raise OSError("Could not encode an image for Word.")
                width = min(Inches(image.width() / 96), max_width, max_height * image.width() / image.height())
                paragraph.add_run().add_picture(BytesIO(bytes(buffer.data())), width=int(width))
            else:
                run = paragraph.add_run(fragment.text().replace("\u2028", "\n"))
                run.bold = fmt.fontWeight() >= QFont.Weight.Bold
                run.italic = fmt.fontItalic()
                run.underline = fmt.fontUnderline()
                if fmt.fontPointSize() > 0:
                    run.font.size = Pt(fmt.fontPointSize())
            iterator += 1
    output = BytesIO()
    result.save(output)
    return output.getvalue()


def export_notebook(page: NotebookPage, destination: Path, *, overwrite: bool = False) -> None:
    writers = {".txt": _plain_text, ".pdf": _pdf, ".docx": _word}
    writer = writers.get(destination.suffix.lower())
    if writer is None:
        raise ValueError("Choose a TXT, PDF or DOCX file.")
    payload = writer(page)
    # Publish only a complete, closed file, on the same volume as its destination.
    temporary = NamedTemporaryFile(dir=destination.parent, prefix=".mydesk-", suffix=".tmp", delete=False)
    staging = Path(temporary.name)
    try:
        with temporary:
            if temporary.write(payload) != len(payload):
                raise OSError("The export could not be written completely.")
            temporary.flush()
            os.fsync(temporary.fileno())
        if overwrite:
            os.replace(staging, destination)
        elif os.name == "nt":
            # Windows rename fails if a destination appeared after the save dialog.
            os.rename(staging, destination)
        else:
            os.link(staging, destination)
    finally:
        staging.unlink(missing_ok=True)
