import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QFont, QImage, QTextCursor, QTextListFormat
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from mydesk.notebook_editor import IMAGE_PREFIX, IMAGE_RESOURCE, MAX_IMAGE_BYTES
from mydesk.storage import (
    NotebookPage, create_collection, create_notebook, delete_collection, initialize_storage,
    load_notebook_page, move_notebook, save_notebook,
)
from mydesk.window import MainWindow


class RichNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["rich-notebooks", "-platform", "offscreen"])

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-paper-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = initialize_storage(self.root)
        self.first = create_notebook(self.db, "First")
        self.second = create_notebook(self.db, "Second")
        self.image_path = self.root / "local.png"
        image = QImage(900, 450, QImage.Format.Format_RGB32)
        image.fill(0xff48776f)
        self.assertTrue(image.save(str(self.image_path)))

    def open_window(self, key):
        window = MainWindow(initialize_storage(self.root))
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        window.show()
        window.navigation_buttons.button(2).click()
        view = window.notebook_view
        view.open_notebook(key)
        QTest.qWait(40)
        return window, view

    def test_plain_text_stays_literal_and_preserves_original_bytes(self) -> None:
        text = "  <b>読書 & 中文</b>\r\n\r\nA\u00a0B\n"
        save_notebook(self.db, self.first, text)
        window, view = self.open_window(self.first)
        self.assertIn("<b>読書 & 中文</b>", view.editor.toPlainText())
        self.assertEqual(view.editor.content(), (text, "plain", {}))
        window.resize(680, 450)
        self.app.processEvents()
        self.assertFalse(view.editor.document().isModified())
        self.assertEqual(load_notebook_page(self.db, self.first).body, text)
        view.editor.selectAll()
        view.emphasis["bold"].click()
        view.save_button.click()
        saved = load_notebook_page(self.db, self.first)
        self.assertEqual(saved.content_format, "html")
        self.assertIn("&lt;b&gt;", saved.body)
        _, other = self.open_window(self.first)
        self.assertEqual(other.editor.toPlainText(), view.editor.toPlainText())
        self.assertEqual(other.editor.document().begin().begin().fragment().charFormat().fontWeight(),
                         QFont.Weight.Bold)

    def test_formatting_lists_and_headings_round_trip(self) -> None:
        _, view = self.open_window(self.first)
        editor = view.editor
        editor.setPlainText("Heading\nEmphasis\nStudy\nReview\nStep one\nStep two")
        doc = editor.document()

        def select(first, last):
            cursor = QTextCursor(doc)
            cursor.setPosition(doc.findBlockByNumber(first).position())
            block = doc.findBlockByNumber(last)
            cursor.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
            editor.setTextCursor(cursor)

        editor.moveCursor(QTextCursor.MoveOperation.Start)
        view.heading.activated.emit(1)
        select(1, 1)
        for button in view.emphasis.values():
            button.click()
        select(2, 3)
        view.lists[QTextListFormat.Style.ListDisc].click()
        select(4, 5)
        view.lists[QTextListFormat.Style.ListDecimal].click()
        self.assertTrue(doc.isModified())
        view.save_button.click()
        _, reopened = self.open_window(self.first)
        doc = reopened.editor.document()
        self.assertEqual(doc.firstBlock().blockFormat().headingLevel(), 1)
        self.assertGreater(doc.firstBlock().begin().fragment().charFormat().fontPointSize(), 11)
        fmt = doc.findBlockByNumber(1).begin().fragment().charFormat()
        self.assertEqual(fmt.fontWeight(), QFont.Weight.Bold)
        self.assertTrue(fmt.fontItalic() and fmt.fontUnderline())
        self.assertEqual(doc.findBlockByNumber(2).textList().format().style(), QTextListFormat.Style.ListDisc)
        self.assertEqual(doc.findBlockByNumber(4).textList().format().style(), QTextListFormat.Style.ListDecimal)
        self.assertEqual(reopened.editor.toPlainText(), editor.toPlainText())

    def test_image_survives_source_move_and_reflows_without_dirtying_document(self) -> None:
        window, view = self.open_window(self.first)
        source = self.image_path.read_bytes()
        view.editor.insertPlainText("Before ")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.image_path), "")):
            view.image_button.click()
        view.editor.insertPlainText(" after")
        view.save_button.click()
        saved = load_notebook_page(self.db, self.first)
        key, = saved.images
        self.assertEqual(saved.images[key].data, source)
        self.assertIn(IMAGE_PREFIX + key, saved.body)
        self.assertNotIn(str(self.image_path), saved.body)
        self.assertEqual(self.image_path.read_bytes(), source)
        self.image_path.rename(self.root / "moved.png")
        window.close()
        window, view = self.open_window(self.first)
        doc = view.editor.document()
        self.assertEqual(view.editor.toPlainText(), "Before \ufffc after")
        widths = []
        for width in (680, 1100, 900):
            window.resize(width, 580)
            QTest.qWait(60)
            image = doc.resource(IMAGE_RESOURCE, QUrl(IMAGE_PREFIX + key))
            self.assertLessEqual(image.width(), view.editor.viewport().width() - 48)
            self.assertLessEqual(abs(image.width() - 2 * image.height()), 1)
            self.assertFalse(doc.isModified())
            widths.append(image.width())
        self.assertGreater(widths[1], widths[0])
        view.editor.selectAll()
        view.editor.insertPlainText("Replaced")
        view.save_button.click()
        self.assertEqual(load_notebook_page(self.db, self.first).images, {})
        view.editor.undo()
        self.assertIn("\ufffc", view.editor.toPlainText())
        view.save_button.click()
        self.assertEqual(load_notebook_page(self.db, self.first).images, saved.images)

    def test_jpeg_retains_original_bytes_and_is_not_upscaled(self) -> None:
        _, view = self.open_window(self.first)
        source = self.root / "small.jpg"
        image = QImage(120, 60, QImage.Format.Format_RGB32)
        image.fill(0xff335566)
        self.assertTrue(image.save(str(source)))
        view.editor.insert_image(source)
        view.save_button.click()
        page = load_notebook_page(self.db, self.first)
        key, = page.images
        self.assertEqual(page.images[key].media_type, "image/jpeg")
        self.assertEqual(page.images[key].data, source.read_bytes())
        _, reopened = self.open_window(self.first)
        rendered = reopened.editor.document().resource(IMAGE_RESOURCE, QUrl(IMAGE_PREFIX + key))
        self.assertEqual(rendered.size(), image.size())

    def test_invalid_images_and_external_references_cannot_replace_a_draft(self) -> None:
        _, view = self.open_window(self.first)
        editor = view.editor
        editor.insertPlainText("Draft")
        invalid = self.root / "broken.jpg"
        invalid.write_bytes(b"not an image")
        oversized = self.root / "oversized.png"
        with oversized.open("wb") as file:
            file.truncate(MAX_IMAGE_BYTES + 1)
        large = self.root / "large.png"
        large_image = QImage(4001, 4000, QImage.Format.Format_Grayscale8)
        large_image.fill(0)
        self.assertTrue(large_image.save(str(large)))
        wide = self.root / "wide.png"
        self.assertTrue(QImage(8193, 1, QImage.Format.Format_RGB32).save(str(wide)))
        for path in (invalid, oversized, wide, large):
            with self.subTest(path=path), self.assertRaises(ValueError):
                editor.insert_image(path)
        for url in (self.image_path.as_uri(), "https://example.invalid/image.png", IMAGE_PREFIX + "a" * 32):
            with self.subTest(url=url):
                self.assertIsNone(editor.document().resource(IMAGE_RESOURCE, QUrl(url)))
                with self.assertRaises(ValueError):
                    editor.load_page(NotebookPage("Bad", f'<img src="{url}">', "html", {}))
        paste = QMimeData()
        paste.setHtml(f'<img src="{self.image_path.as_uri()}">')
        editor.insertFromMimeData(paste)
        self.assertEqual(editor.toPlainText(), "Draft")
        self.assertTrue(editor.document().isModified())
        self.assertEqual(editor.document().images, {})

    def test_transaction_failure_preserves_saved_version_and_retryable_draft(self) -> None:
        window, view = self.open_window(self.first)
        editor = view.editor
        editor.insertPlainText("Saved")
        editor.insert_image(self.image_path)
        view.save_button.click()
        saved = load_notebook_page(self.db, self.first)
        editor.selectAll()
        editor.insertPlainText("New draft")
        editor.insert_image(self.image_path)
        draft = editor.content()
        for table, operation in (("notebooks", "UPDATE"), ("notebook_images", "INSERT")):
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute(f"CREATE TRIGGER reject_save BEFORE {operation} ON {table} "
                           "BEGIN SELECT RAISE(ABORT, 'Write failed'); END")
            with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Save):
                window.navigation_buttons.button(0).click()
            self.assertIs(window.pages.currentWidget(), view)
            self.assertTrue(editor.document().isModified())
            self.assertEqual(editor.content(), draft)
            self.assertEqual(load_notebook_page(self.db, self.first), saved)
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("DROP TRIGGER reject_save")
        view.save_button.click()
        self.assertFalse(editor.document().isModified())
        self.assertEqual(load_notebook_page(self.db, self.first).images, draft[2])

    def test_moving_and_deleting_collections_preserve_rich_pages(self) -> None:
        _, view = self.open_window(self.first)
        view.editor.set_heading(1)
        view.editor.insertPlainText("Heading")
        view.editor.insert_image(self.image_path)
        view.save_button.click()
        saved = load_notebook_page(self.db, self.first)
        group = create_collection(self.db, "Pictures")
        move_notebook(self.db, self.first, group)
        self.assertEqual(load_notebook_page(self.db, self.first), saved)
        delete_collection(self.db, group)
        self.assertEqual(load_notebook_page(initialize_storage(self.root), self.first), saved)
        _, reopened = self.open_window(self.first)
        self.assertEqual(reopened.editor.document().firstBlock().blockFormat().headingLevel(), 1)
        self.assertEqual(reopened.editor.document().images, saved.images)

    def test_confirmed_deletion_removes_only_the_selected_notebooks_images(self) -> None:
        _, view = self.open_window(self.first)
        for key in (self.first, self.second):
            view.open_notebook(key)
            view.editor.insert_image(self.image_path)
            view.save_button.click()
        first_page = load_notebook_page(self.db, self.first)
        view.editor.insertPlainText("Unfinished")
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
            view.back_button.click()
        self.assertTrue(view.editor.document().isModified())
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
            view.back_button.click()
        delete_action = view.library.cover_menu(self.second).actions()[-1]
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            delete_action.trigger()
        self.assertEqual(len(load_notebook_page(self.db, self.second).images), 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            delete_action.trigger()
        self.assertEqual(load_notebook_page(self.db, self.first), first_page)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT notebook_id FROM notebook_images").fetchall(), [(self.first,)])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertTrue(self.image_path.is_file())
