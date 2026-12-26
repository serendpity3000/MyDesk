import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton

from mydesk.storage import (
    StorageError,
    create_notebook,
    delete_notebook,
    initialize_storage,
    list_notebooks,
    load_notebook,
    rename_notebook,
    save_notebook,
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
