import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from docx import Document
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QFontDatabase, QImage, QTextListFormat
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from mydesk.notebook_editor import PaperEditor
from mydesk.notebook_export import export_notebook
from mydesk.storage import NotebookPage, create_notebook, initialize_storage, save_notebook
from mydesk.window import MainWindow


class NotebookExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["export-tests", "-platform", "offscreen"])
        # The Windows offscreen platform does not discover installed fonts.
        if os.name == "nt" and not QFontDatabase.families():
            fonts = Path(os.environ["WINDIR"]) / "Fonts"
            for name in ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"):
                QFontDatabase.addApplicationFont(str(fonts / name))

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-export-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = initialize_storage(self.root)
        self.key = create_notebook(self.db, "Review")
        self.page = NotebookPage("Review", "  <b>读书 & 日本語</b>\r\n\r\nEnd\n", "plain", {})

    def rich_page(self):
        editor = PaperEditor()
        self.addCleanup(editor.deleteLater)
        editor.set_heading(1)
        editor.insertPlainText("Study guide\n")
        editor.set_heading(0)
        for style in ("bold", "italic", "underline"):
            editor.set_emphasis(style, True)
        editor.insertPlainText("Important 中文\n")
        for style in ("bold", "italic", "underline"):
            editor.set_emphasis(style, False)
        for style in (QTextListFormat.Style.ListDisc, QTextListFormat.Style.ListDecimal):
            editor.toggle_list(style)
            editor.insertPlainText("Alpha\nBeta\n")
            editor.toggle_list(style)
        source = self.root / "image.png"
        image = QImage(1200, 600, QImage.Format.Format_RGB32)
        image.fill(QColor("#bc2854"))
        self.assertTrue(image.save(str(source)))
        editor.insertPlainText("Before ")
        editor.insert_image(source)
        editor.insertPlainText(" after")
        source.rename(self.root / "renamed.png")
        return NotebookPage("Review", *editor.content())

    def test_text_keeps_literal_unicode_and_rich_list_markers(self):
        path = self.root / "plain.txt"
        export_notebook(self.page, path)
        self.assertEqual(path.read_bytes(), self.page.body.encode("utf-8"))
        rich = self.root / "rich.txt"
        export_notebook(self.rich_page(), rich)
        text = rich.read_text(encoding="utf-8")
        self.assertIn("• Alpha\n• Beta", text)
        self.assertIn("1. Alpha\n2. Beta", text)
        self.assertIn("Before [Image] after", text)

    def test_word_keeps_legacy_text_literal_with_long_title(self):
        path = self.root / "legacy.docx"
        page = NotebookPage("Study " * 50, self.page.body, "plain", {})
        export_notebook(page, path)
        doc = Document(path)
        self.assertEqual(doc.core_properties.title, page.title[:255])
        self.assertEqual([p.text for p in doc.paragraphs], page.body.replace("\r\n", "\n").split("\n"))

    def test_word_reopens_as_editable_text_with_inline_image(self):
        path = self.root / "review.docx"
        export_notebook(self.rich_page(), path)
        doc = Document(path)
        self.assertEqual(doc.paragraphs[0].style.name, "Heading 1")
        run = doc.paragraphs[1].runs[0]
        self.assertEqual(run.text, "Important 中文")
        self.assertTrue(run.bold and run.italic and run.underline)
        self.assertEqual([p.style.name for p in doc.paragraphs[2:6]],
                         ["List Bullet", "List Bullet", "List Number", "List Number"])
        self.assertEqual(doc.paragraphs[-1].text, "Before  after")
        self.assertEqual(len(doc.inline_shapes), 1)
        image = doc.inline_shapes[0]
        self.assertAlmostEqual(image.width / image.height, 2, places=4)
        self.assertLessEqual(image.width, doc.sections[0].page_width - doc.sections[0].left_margin
                             - doc.sections[0].right_margin)

    def read_pdf(self, path):
        buffer = QBuffer()
        buffer.setData(path.read_bytes())
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        pdf = QPdfDocument()
        pdf.load(buffer)
        self.assertEqual(pdf.status(), QPdfDocument.Status.Ready)
        self.addCleanup(pdf.close)
        return pdf, buffer

    def test_pdf_preserves_text_and_renders_inline_image(self):
        path = self.root / "page.pdf"
        export_notebook(self.rich_page(), path)
        pdf, buffer = self.read_pdf(path)
        text = pdf.getAllText(0).text()
        self.assertIn("Study guide", text)
        self.assertIn("Important", text)
        self.assertIn("Alpha", text)
        image = pdf.render(0, pdf.pagePointSize(0).toSize())
        self.assertTrue(any(image.pixelColor(x, y).red() > 150 and image.pixelColor(x, y).green() < 70
                            for x in range(100, 500, 10) for y in range(100, 700, 10)))
        pdf.close()

    def test_multipage_pdf_keeps_every_line_in_order(self):
        lines = [f"Line {i:04d}" for i in range(250)]
        page = NotebookPage("Long", "\n".join(lines), "plain", {})
        path = self.root / "long.pdf"
        export_notebook(page, path)
        pdf, buffer = self.read_pdf(path)
        self.assertGreater(pdf.pageCount(), 1)
        actual = []
        for index in range(pdf.pageCount()):
            selection = pdf.getAllText(index)
            actual.extend(line for line in selection.text().splitlines() if line.strip())
            bounds = selection.boundingRectangle()
            self.assertGreaterEqual(bounds.top(), 0)
            self.assertLessEqual(bounds.bottom(), pdf.pagePointSize(index).height())
        self.assertEqual(actual, lines)
        pdf.close()

    def test_failed_write_or_publish_preserves_existing_file_and_cleans_staging(self):
        path = self.root / "existing.docx"
        path.write_bytes(b"Original")
        for operation in ("fsync", "replace"):
            with self.subTest(operation=operation), patch(f"mydesk.notebook_export.os.{operation}",
                                                          side_effect=OSError("Failure")):
                with self.assertRaises(OSError):
                    export_notebook(self.page, path, overwrite=True)
                self.assertEqual(path.read_bytes(), b"Original")
                self.assertEqual(list(self.root.glob(".mydesk-*")), [])
        new = self.root / "new.pdf"
        with patch("mydesk.notebook_export.os.fsync", side_effect=OSError("Failure")):
            with self.assertRaises(OSError):
                export_notebook(self.page, new)
        self.assertFalse(new.exists())
        self.assertEqual(list(self.root.glob(".mydesk-*")), [])
        with self.assertRaises(FileExistsError):
            export_notebook(self.page, path)
        self.assertEqual(path.read_bytes(), b"Original")
        self.assertEqual(list(self.root.glob(".mydesk-*")), [])

    def test_export_menu_confirmation_and_saved_snapshot(self):
        save_notebook(self.db, self.key, self.page.body)
        window = MainWindow(self.db)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        window.show()
        window.navigation_buttons.button(2).click()
        view = window.notebook_view
        view.open_notebook(self.key)
        view.editor.insertPlainText("Unsaved draft")
        draft = view.editor.content()
        with closing(sqlite3.connect(self.db)) as db:
            before = db.execute("SELECT * FROM notebooks").fetchall()
        menu = view.library.cover_menu(self.key)
        exports = menu.actions()[3].menu().actions()
        existing = self.root / "saved.txt"
        existing.write_bytes(b"Original")
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            exports[0].trigger()
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(existing), "")):
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as prompt:
                exports[0].trigger()
                prompt.assert_called_once()
                self.assertEqual(existing.read_bytes(), b"Original")
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                exports[0].trigger()
        self.assertEqual(existing.read_bytes(), self.page.body.encode("utf-8"))
        for action, suffix in zip(exports[1:], (".pdf", ".docx")):
            destination = self.root / ("saved" + suffix)
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(destination), "")):
                action.trigger()
            self.assertTrue(destination.is_file())
        self.assertEqual(view.editor.content(), draft)
        self.assertTrue(view.editor.document().isModified())
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT * FROM notebooks").fetchall(), before)
