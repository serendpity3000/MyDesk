import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QInputDialog, QMessageBox, QPushButton

from mydesk.notebook_covers import COVER_COLOR, NOTEBOOK_ID

from mydesk.storage import (
    StorageError,
    create_notebook,
    delete_notebook,
    initialize_storage,
    list_notebook_covers,
    list_notebooks,
    load_notebook,
    rename_notebook,
    save_notebook,
    set_notebook_color,
)
from mydesk.window import MainWindow


class NotebookStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-notebooks-")
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name) / "Notebook data"
        self.path = initialize_storage(self.directory)

    def test_crud_and_persistence(self) -> None:
        first = create_notebook(self.path, "  Study notes  ")
        second = create_notebook(self.path, "Study notes")
        self.assertEqual(list_notebooks(self.path), [(second, "Study notes"), (first, "Study notes")])
        self.assertEqual(load_notebook(self.path, first), ("Study notes", ""))
        body = "  First line\n\n読書 & <notes>\n"
        save_notebook(self.path, first, body)
        rename_notebook(self.path, first, "Revised")
        reopened = initialize_storage(self.directory)
        self.assertEqual(load_notebook(reopened, first), ("Revised", body))
        self.assertEqual(load_notebook(reopened, second), ("Study notes", ""))
        save_notebook(reopened, first, "")
        delete_notebook(reopened, second)
        self.assertEqual(list_notebooks(initialize_storage(self.directory)), [(first, "Revised")])
        self.assertEqual(load_notebook(reopened, first), ("Revised", ""))

    def test_color_validation_and_persistence_are_independent_of_body(self) -> None:
        key = create_notebook(self.path, "Notes")
        body = "  First line\n\n読書 & <notes>\n"
        save_notebook(self.path, key, body)
        set_notebook_color(self.path, key, "#2f55a0")
        for invalid in ("#fff", "black", "123456", "#000000ff", "#zzzzzz", ""):
            with self.subTest(color=invalid), self.assertRaises(ValueError):
                set_notebook_color(self.path, key, invalid)
        reopened = initialize_storage(self.directory)
        cover, = list_notebook_covers(reopened)
        self.assertEqual((cover.id, cover.title, cover.color), (key, "Notes", "#2F55A0"))
        self.assertEqual(load_notebook(reopened, key), ("Notes", body))

    def test_blank_titles_are_rejected_on_create_and_rename(self) -> None:
        notebook_id = create_notebook(self.path, "Original")
        for title in ("", " \t\n", "\u3000"):
            with self.subTest(title=title):
                with self.assertRaisesRegex(ValueError, "notebook title"):
                    create_notebook(self.path, title)
                with self.assertRaisesRegex(ValueError, "notebook title"):
                    rename_notebook(self.path, notebook_id, title)
        self.assertEqual(list_notebooks(self.path), [(notebook_id, "Original")])

    def test_stale_operations_cannot_target_identical_replacement(self) -> None:
        old_id = create_notebook(self.path, "Notes")
        delete_notebook(self.path, old_id)
        replacement = create_notebook(initialize_storage(self.directory), "Notes")
        self.assertNotEqual(old_id, replacement)
        with self.assertRaisesRegex(StorageError, "no longer available"):
            rename_notebook(self.path, old_id, "Wrong title")
        with self.assertRaisesRegex(StorageError, "no longer available"):
            save_notebook(self.path, old_id, "Wrong content")
        with self.assertRaisesRegex(StorageError, "no longer available"):
            delete_notebook(self.path, old_id)
        with self.assertRaisesRegex(StorageError, "no longer available"):
            set_notebook_color(self.path, old_id, "#FFFFFF")
        self.assertEqual(load_notebook(self.path, replacement), ("Notes", ""))


class NotebookWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["notebook-tests", "-platform", "offscreen"])

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-notebook-ui-")
        self.addCleanup(scratch.cleanup)
        self.path = initialize_storage(Path(scratch.name) / "MyDesk")
        self.first = create_notebook(self.path, "First")
        self.second = create_notebook(self.path, "Second")
        self.window = MainWindow(self.path)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.hide)
        self.window.show()
        self.window.navigation_buttons.button(2).click()
        self.view = self.window.notebook_view
        self.view.shelf.setCurrentRow(0)
        self.app.processEvents()
        self.view.editor.insertPlainText("Draft")
        self.buttons = {button.text(): button for button in self.view.findChildren(QPushButton)}

    def assert_draft_preserved(self) -> None:
        self.assertTrue(self.window.isVisible())
        self.assertIs(self.window.pages.currentWidget(), self.view)
        self.assertEqual(self.window.navigation_buttons.checkedId(), 2)
        self.assertEqual(self.view.shelf.currentRow(), 0)
        self.assertEqual(self.view.title.text(), "Second")
        self.assertEqual(self.view.editor.toPlainText(), "Draft")
        self.assertTrue(self.view.editor.document().isModified())
        self.assertTrue(self.view.save_button.isEnabled())

    def test_preset_and_custom_colors_preserve_unsaved_draft(self) -> None:
        view = self.view
        view.color_menu.actions()[1].trigger()
        self.assertEqual(view.shelf.currentItem().data(COVER_COLOR), "#354F70")
        self.assert_draft_preserved()
        with patch.object(QColorDialog, "getColor", return_value=QColor("#cdade8")):
            view.color_menu.actions()[-1].trigger()
        self.assert_draft_preserved()
        self.assertEqual(view.shelf.currentItem().data(COVER_COLOR), "#CDADE8")
        with patch.object(QColorDialog, "getColor", return_value=QColor()):
            view.color_menu.actions()[-1].trigger()
        with (
            patch("mydesk.notebooks.set_notebook_color", side_effect=StorageError("Write failed")),
            patch.object(QMessageBox, "warning") as warning,
        ):
            view.color_menu.actions()[0].trigger()
            warning.assert_called_once()
        self.assert_draft_preserved()
        self.assertEqual(view.shelf.currentItem().data(COVER_COLOR), "#CDADE8")
        self.assertEqual(load_notebook(self.path, self.second), ("Second", ""))
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Save):
            self.window.navigation_buttons.button(0).click()
        stack = self.window.desk.notebook_stack
        self.assertEqual(stack.books[0].cover.color, "#CDADE8")
        stack.books[0].click()
        self.assertEqual(view.editor.toPlainText(), "Draft")
        self.assertEqual(view.shelf.currentItem().data(COVER_COLOR), "#CDADE8")

    def test_stacked_covers_open_each_id_and_full_shelf_scrolls(self) -> None:
        self.view.save_button.click()
        ids = [create_notebook(self.path, "Same title") for _ in range(12)]
        for key in ids:
            save_notebook(self.path, key, f"Body {key}")
        self.window.resize(680, 450)
        self.window.navigation_buttons.button(0).click()
        stack = self.window.desk.notebook_stack
        QTest.qWait(50)
        self.assertEqual([book.cover.id for book in stack.books], ids[-4:][::-1])
        for book in stack.books:
            point = book.mapTo(self.window, QPoint(book.width() // 2, 14))
            self.assertIs(self.window.childAt(point), book)
            QTest.mouseClick(self.window.windowHandle(), Qt.MouseButton.LeftButton, pos=point)
            self.assertEqual(self.view.shelf.currentItem().data(NOTEBOOK_ID), book.cover.id)
            self.assertEqual(self.view.editor.toPlainText(), f"Body {book.cover.id}")
            self.window.navigation_buttons.button(0).click()
        stack.view_all.click()
        QTest.qWait(60)
        shelf = self.view.shelf
        self.assertEqual(shelf.count(), 14)
        self.assertGreater(shelf.verticalScrollBar().maximum(), 0)
        self.assertEqual(shelf.horizontalScrollBar().maximum(), 0)
        shelf.setCurrentRow(shelf.count() - 1)
        self.app.processEvents()
        self.assertEqual(self.view.title.text(), "First")
        self.assertGreater(shelf.verticalScrollBar().value(), 0)
        self.window.resize(1200, 700)
        self.app.processEvents()
        self.assertEqual(shelf.currentItem().data(NOTEBOOK_ID), self.first)
        self.assertEqual(shelf.horizontalScrollBar().maximum(), 0)

    def test_stack_updates_after_creation_rename_and_deletion(self) -> None:
        self.view.save_button.click()
        with patch.object(QInputDialog, "getText", return_value=("Lab", True)):
            self.buttons["New notebook"].click()
        new_id = self.view.shelf.currentItem().data(NOTEBOOK_ID)
        with patch.object(QInputDialog, "getText", return_value=("Lab notes", True)):
            self.view.rename_button.click()
        self.window.navigation_buttons.button(0).click()
        stack = self.window.desk.notebook_stack
        self.assertEqual((stack.books[0].cover.id, stack.books[0].text()), (new_id, "Lab notes"))
        stack.books[0].click()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.view.delete_button.click()
        self.window.navigation_buttons.button(0).click()
        self.assertEqual([book.cover.id for book in stack.books], [self.second, self.first])

    def test_cancel_and_failed_save_block_switch_navigation_and_close(self) -> None:
        for answer in (QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save):
            with (
                patch.object(QMessageBox, "warning", return_value=answer) as warning,
                patch("mydesk.notebooks.save_notebook", side_effect=StorageError("Save failed")) as save,
            ):
                for action in (
                    lambda: self.view.shelf.setCurrentRow(1),
                    self.buttons["New notebook"].click,
                    self.window.navigation_buttons.button(1).click,
                    self.window.close,
                ):
                    warning.reset_mock()
                    save.reset_mock()
                    action()
                    self.app.processEvents()
                    self.assert_draft_preserved()
                    self.assertEqual(warning.call_args_list[0].args[1], "Unsaved notebook")
                    if answer == QMessageBox.StandardButton.Save:
                        save.assert_called_once()
                        self.assertEqual(warning.call_args.args[1], "Could not save notebook")
                    else:
                        save.assert_not_called()
        self.assertEqual(load_notebook(self.path, self.second), ("Second", ""))

    def test_save_on_switch_and_discard_on_navigation(self) -> None:
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Save):
            self.view.shelf.setCurrentRow(1)
            self.app.processEvents()
        self.assertEqual(load_notebook(self.path, self.second), ("Second", "Draft"))
        self.assertEqual(self.view.title.text(), "First")
        self.view.editor.insertPlainText("Discard me")
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
            self.window.navigation_buttons.button(1).click()
        self.assertIs(self.window.pages.currentWidget(), self.window.memo_view)
        self.window.navigation_buttons.button(2).click()
        self.assertEqual(self.view.editor.toPlainText(), "")
        self.assertEqual(load_notebook(self.path, self.first), ("First", ""))

    def test_cancel_new_title_or_delete_preserves_draft(self) -> None:
        with (
            patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard),
            patch.object(QInputDialog, "getText", return_value=("", False)),
        ):
            self.buttons["New notebook"].click()
        self.assert_draft_preserved()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as prompt:
            self.view.delete_button.click()
        self.assertIn("Second", prompt.call_args.args[2])
        self.assert_draft_preserved()
        self.assertEqual(len(list_notebooks(self.path)), 2)

    def test_stale_save_keeps_draft_and_reports_error(self) -> None:
        delete_notebook(self.path, self.second)
        replacement = create_notebook(self.path, "Second")
        with patch.object(QMessageBox, "warning") as warning:
            self.view.save_button.click()
        self.assertIn("no longer available", warning.call_args.args[2])
        self.assert_draft_preserved()
        self.assertEqual(load_notebook(self.path, replacement), ("Second", ""))
