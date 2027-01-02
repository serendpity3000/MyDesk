import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QInputDialog, QMessageBox, QPushButton

from mydesk.notebook_covers import COVER_COLOR, NOTEBOOK_ID
from mydesk.notebook_library import COLLECTION_ID

from mydesk.storage import (
    StorageError,
    create_collection,
    create_notebook,
    delete_collection,
    delete_notebook,
    initialize_storage,
    list_collections,
    list_notebook_covers,
    list_notebooks,
    load_notebook,
    move_notebook,
    record_notebook_open,
    rename_collection,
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

    def test_recent_order_persists_and_unopened_books_use_id_order(self) -> None:
        keys = [create_notebook(self.path, "Notes") for _ in range(6)]
        def recent(path):
            return [c.id for c in list_notebook_covers(path, limit=4, recent_first=True)]

        self.assertEqual(recent(self.path), keys[-4:][::-1])
        record_notebook_open(self.path, keys[0])
        record_notebook_open(self.path, keys[2])
        record_notebook_open(self.path, keys[0])
        self.assertEqual(recent(initialize_storage(self.directory)), [keys[0], keys[2], keys[5], keys[4]])
        self.assertEqual([c.id for c in list_notebook_covers(self.path)], keys[::-1])

    def test_collection_validation_and_persistence(self) -> None:
        group = create_collection(self.path, "  Lab  ")
        other = create_collection(self.path, "Research")
        for name in ("", " \t", "All", " ALL ", "lab"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                create_collection(self.path, name)
            with self.assertRaises(ValueError):
                rename_collection(self.path, other, name)
        key = create_notebook(self.path, "Notes", collection_id=group)
        save_notebook(self.path, key, "Body")
        move_notebook(self.path, key, other)
        rename_collection(self.path, other, "Fieldwork")
        reopened = initialize_storage(self.directory)
        self.assertEqual(list_collections(reopened), [(other, "Fieldwork"), (group, "Lab")])
        self.assertEqual(list_notebook_covers(reopened)[0].collection_id, other)
        delete_collection(reopened, other)
        self.assertIsNone(list_notebook_covers(reopened)[0].collection_id)
        self.assertEqual(load_notebook(reopened, key), ("Notes", "Body"))
        with self.assertRaises(StorageError):
            move_notebook(reopened, key, other)
        self.assertIsNone(list_notebook_covers(reopened)[0].collection_id)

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
        self.view.shelf.itemClicked.emit(self.view.shelf.item(0))
        self.app.processEvents()
        self.view.editor.insertPlainText("Draft")
        self.buttons = {button.text(): button for button in self.view.findChildren(QPushButton)}

    def assert_draft_preserved(self) -> None:
        self.assertTrue(self.window.isVisible())
        self.assertIs(self.window.pages.currentWidget(), self.view)
        self.assertEqual(self.window.navigation_buttons.checkedId(), 2)
        self.assertEqual(self.view.switcher.currentRow(), 0)
        self.assertEqual(self.view.title.text(), "Second")
        self.assertEqual(self.view.editor.toPlainText(), "Draft")
        self.assertTrue(self.view.editor.document().isModified())
        self.assertTrue(self.view.save_button.isEnabled())

    def test_preset_and_custom_colors_from_cover_menu(self) -> None:
        view = self.view
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
            view.back_button.click()
        self.assert_draft_preserved()
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Save):
            view.back_button.click()
        menu = view.library.cover_menu(self.second)
        self.assertEqual([a.text() for a in menu.actions() if not a.isSeparator()],
                         ["Change cover color", "Rename", "Move to collection", "Export as", "Delete notebook"])
        colors = menu.actions()[0].menu()
        colors.actions()[1].trigger()
        self.assertEqual(view.shelf.item(0).data(COVER_COLOR), "#354F70")
        with patch.object(QColorDialog, "getColor", return_value=QColor("#cdade8")):
            colors.actions()[-1].trigger()
        self.assertEqual(view.shelf.item(0).data(COVER_COLOR), "#CDADE8")
        with patch.object(QColorDialog, "getColor", return_value=QColor()):
            colors.actions()[-1].trigger()
        with (
            patch("mydesk.notebook_library.set_notebook_color", side_effect=StorageError("Write failed")),
            patch.object(QMessageBox, "warning") as warning,
        ):
            colors.actions()[0].trigger()
            warning.assert_called_once()
        self.assertEqual(view.shelf.item(0).data(COVER_COLOR), "#CDADE8")
        self.assertEqual(load_notebook(self.path, self.second), ("Second", "Draft"))
        self.window.navigation_buttons.button(0).click()
        stack = self.window.desk.notebook_stack
        self.assertEqual(stack.books[0].cover.color, "#CDADE8")
        stack.books[0].click()
        self.assertEqual(view.editor.toPlainText(), "Draft")
        self.assertEqual(view.switcher.currentItem().data(COVER_COLOR), "#CDADE8")

    def test_stacked_covers_open_each_id_and_full_shelf_scrolls(self) -> None:
        self.view.save_button.click()
        ids = [create_notebook(self.path, "Same title") for _ in range(12)]
        for key in ids:
            save_notebook(self.path, key, f"Body {key}")
        self.window.resize(680, 450)
        self.window.navigation_buttons.button(0).click()
        stack = self.window.desk.notebook_stack
        QTest.qWait(50)
        expected = [self.second, *ids[-3:][::-1]]
        self.assertEqual([book.cover.id for book in stack.books], expected)
        for key in expected:
            book = next(book for book in stack.books if book.cover.id == key)
            point = book.mapTo(self.window, QPoint(book.width() // 2, 14))
            self.assertIs(self.window.childAt(point), book)
            QTest.mouseClick(self.window.windowHandle(), Qt.MouseButton.LeftButton, pos=point)
            self.assertEqual(self.view.switcher.currentItem().data(NOTEBOOK_ID), book.cover.id)
            self.assertEqual(self.view.editor.toPlainText(), "Draft" if key == self.second else f"Body {key}")
            self.window.navigation_buttons.button(0).click()
            self.assertEqual(stack.books[0].cover.id, key)
            self.assertIs(stack.stack.childAt(stack.books[0].geometry().center()), stack.books[0])
        stack.view_all.click()
        QTest.qWait(60)
        shelf = self.view.shelf
        self.assertEqual(shelf.count(), 14)
        self.assertGreater(shelf.verticalScrollBar().maximum(), 0)
        self.assertEqual(shelf.horizontalScrollBar().maximum(), 0)
        shelf.setCurrentRow(shelf.count() - 1)
        self.app.processEvents()
        self.assertIs(self.view.pages.currentWidget(), self.view.library)
        self.assertGreater(shelf.verticalScrollBar().value(), 0)
        QTest.keyClick(shelf, Qt.Key.Key_Return)
        self.assertEqual(self.view.title.text(), "First")
        self.window.resize(1200, 700)
        self.app.processEvents()
        self.assertEqual(shelf.currentItem().data(NOTEBOOK_ID), self.first)
        self.assertEqual(shelf.horizontalScrollBar().maximum(), 0)

    def test_stack_updates_after_creation_rename_and_deletion(self) -> None:
        self.view.save_button.click()
        self.view.back_button.click()
        with patch.object(QInputDialog, "getText", return_value=("Lab", True)):
            self.buttons["New notebook"].click()
        new_id = self.view.switcher.currentItem().data(NOTEBOOK_ID)
        self.view.back_button.click()
        with patch.object(QInputDialog, "getText", return_value=("Lab notes", True)):
            self.view.library.cover_menu(new_id).actions()[1].trigger()
        self.window.navigation_buttons.button(0).click()
        stack = self.window.desk.notebook_stack
        self.assertEqual((stack.books[0].cover.id, stack.books[0].text()), (new_id, "Lab notes"))
        stack.view_all.click()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.view.library.cover_menu(new_id).actions()[-1].trigger()
        self.window.navigation_buttons.button(0).click()
        self.assertEqual([book.cover.id for book in stack.books], [self.second, self.first])

    def test_virtual_all_and_collection_management(self) -> None:
        view = self.view
        view.save_button.click()
        view.back_button.click()
        lib = view.library
        self.assertIs(view.pages.currentWidget(), lib)
        self.assertEqual(lib.collections.currentItem().text(), "All")
        self.assertIsNone(lib.collection_id)
        self.assertIsNone(lib.sidebar.collection_menu(lib.collections.currentItem()))
        self.assertEqual(lib.sidebar.add_button.toolTip(), "New collection")
        self.assertEqual(lib.shelf.count(), 2)
        with (
            patch.object(QInputDialog, "getText", return_value=("  ", True)),
            patch.object(QMessageBox, "warning") as warning,
        ):
            lib.sidebar.add_button.click()
            warning.assert_called_once()
        self.assertEqual(lib.collections.count(), 1)
        with patch.object(QInputDialog, "getText", return_value=("Study", True)):
            lib.sidebar.add_button.click()
        group = lib.collection_id
        self.assertEqual(lib.shelf.count(), 0)
        with patch.object(QInputDialog, "getText", return_value=("Projects", True)):
            lib.sidebar.collection_menu(lib.collections.currentItem()).actions()[0].trigger()
        self.assertEqual(lib.collection_id, group)
        self.assertEqual(lib.collections.currentItem().text(), "Projects")
        with patch.object(QInputDialog, "getText", return_value=("New book", True)):
            lib.new_button.click()
        view.editor.insertPlainText("New text")
        view.save_button.click()
        view.back_button.click()
        self.assertEqual(lib.shelf.count(), 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            lib.sidebar.collection_menu(lib.collections.currentItem()).actions()[1].trigger()
        self.assertEqual(lib.collection_id, group)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            lib.sidebar.collection_menu(lib.collections.currentItem()).actions()[1].trigger()
        self.assertIsNone(lib.collection_id)
        self.assertEqual(lib.shelf.count(), 3)
        self.assertEqual(list_collections(self.path), [])
        self.assertEqual(load_notebook(self.path, lib.shelf.item(0).data(NOTEBOOK_ID)), ("New book", "New text"))

    def test_return_restores_filter_and_scroll_after_switch_and_move(self) -> None:
        view = self.view
        view.save_button.click()
        group = create_collection(self.path, "Course")
        target = create_collection(self.path, "Studio")
        for number in range(30):
            create_notebook(self.path, f"Notes {number}", collection_id=group)
        view.back_button.click()
        self.window.resize(680, 450)
        view.library.collections.setCurrentRow(1)
        QTest.qWait(80)
        shelf = view.shelf
        bar = shelf.verticalScrollBar()
        self.assertGreater(bar.maximum(), 250)
        bar.setValue(250)
        shelf.itemClicked.emit(shelf.item(8))
        self.assertIs(view.pages.currentWidget(), view.editor_page)
        self.assertFalse(view.switcher.isVisible())
        view.sidebar_toggle.click()
        self.assertTrue(view.switcher.isVisible())
        view.switcher.setCurrentRow(10)
        self.app.processEvents()
        key = view.switcher.currentItem().data(NOTEBOOK_ID)
        view.editor.insertPlainText("Unsaved draft")
        self.assertTrue(view.editor.document().isModified())
        self.assertEqual(view.editor.toPlainText(), "Unsaved draft")
        self.assertEqual(load_notebook(self.path, key)[1], "")
        view.sidebar_toggle.click()
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
            view.back_button.click()
        self.assertIs(view.pages.currentWidget(), view.editor_page)
        self.assertEqual(view.editor.toPlainText(), "Unsaved draft")
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Save):
            view.back_button.click()
        QTest.qWait(60)
        self.assertEqual(view.library.collection_id, group)
        self.assertEqual(shelf.count(), 30)
        self.assertEqual(bar.value(), 250)
        view.library.cover_menu(key).actions()[2].menu().actions()[-1].trigger()
        self.assertEqual(next(c.collection_id for c in list_notebook_covers(self.path) if c.id == key), target)
        self.assertEqual(shelf.count(), 29)
        self.assertEqual(bar.value(), 250)
        self.assertEqual(load_notebook(self.path, key)[1], "Unsaved draft")
        view.library.collections.setCurrentRow(2)
        self.assertEqual(shelf.item(0).data(NOTEBOOK_ID), key)
        view.library.collections.setCurrentRow(0)
        self.assertEqual(shelf.count(), 32)

    def test_library_move_menu_uses_ids_and_does_not_open_notebooks(self) -> None:
        self.view.save_button.click()
        self.view.back_button.click()
        lib = self.view.library
        rename_notebook(self.path, self.first, "Second")
        group = create_collection(self.path, "Lab")
        lib.refresh()
        self.assertTrue(lib.move_button.isVisible())
        self.assertEqual(lib.move_button.text(), "Move to Collection")
        lib.move_menu.aboutToShow.emit()
        menus = [action.menu() for action in lib.move_menu.actions()]
        self.assertEqual(len(menus), 2)
        self.assertNotEqual(menus[0].title(), menus[1].title())
        menus[1].actions()[1].trigger()
        self.assertIs(self.view.pages.currentWidget(), lib)
        self.assertEqual(lib.shelf.item(1).data(COLLECTION_ID), group)
        self.assertIn("Lab", lib.shelf.item(1).toolTip())
        self.assertEqual([c.collection_id for c in list_notebook_covers(self.path)], [None, group])
        lib.collections.setCurrentRow(1)
        self.assertEqual(lib.shelf.count(), 1)
        lib.move_menu.aboutToShow.emit()
        lib.move_menu.actions()[0].menu().actions()[0].trigger()
        self.assertEqual(lib.shelf.count(), 0)
        self.assertIsNone(list_notebook_covers(self.path)[1].collection_id)
        self.assertEqual(load_notebook(self.path, self.second), ("Second", "Draft"))
        with patch("mydesk.notebooks.record_notebook_open") as record:
            lib.collections.setCurrentRow(0)
            lib.move_menu.aboutToShow.emit()
            lib.move_menu.actions()[0].menu().actions()[1].trigger()
            record.assert_not_called()

    def test_navigation_icons_and_recent_order_in_all_and_collection(self) -> None:
        view = self.view
        view.save_button.click()
        view.back_button.click()
        group = create_collection(self.path, "Study")
        for key in (self.first, self.second):
            move_notebook(self.path, key, group)
        view.library.refresh(group)
        self.assertEqual(view.shelf.item(0).data(NOTEBOOK_ID), self.second)
        view.shelf.itemClicked.emit(view.shelf.item(1))
        for button in (view.back_button, view.sidebar_toggle):
            self.assertFalse(button.icon().isNull())
            self.assertTrue(button.accessibleName() and button.toolTip())
        QTest.keyClick(view.sidebar_toggle, Qt.Key.Key_Space)
        self.assertTrue(view.switcher.isVisible())
        QTest.keyClick(view.back_button, Qt.Key.Key_Space)
        self.assertEqual(view.library.collection_id, group)
        self.assertEqual(view.shelf.item(0).data(NOTEBOOK_ID), self.first)
        view.library.collections.setCurrentRow(0)
        self.assertEqual(view.shelf.item(0).data(NOTEBOOK_ID), self.first)
        self.window.navigation_buttons.button(0).click()
        self.window.navigation_buttons.button(2).click()
        self.assertEqual(view.shelf.item(0).data(NOTEBOOK_ID), self.first)

        reopened = MainWindow(initialize_storage(self.path.parent))
        self.addCleanup(reopened.deleteLater)
        reopened.navigation_buttons.button(2).click()
        library = reopened.notebook_view.library
        for row in (0, 1):
            library.collections.setCurrentRow(row)
            self.assertEqual(library.shelf.item(0).data(NOTEBOOK_ID), self.first)

    def test_failed_and_canceled_switches_leave_open_order_unchanged(self) -> None:
        with patch("mydesk.notebooks.record_notebook_open") as record:
            with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
                self.view.open_notebook(self.first)
            self.assert_draft_preserved()
            with (
                patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard),
                patch("mydesk.notebooks.load_notebook_page", side_effect=StorageError("Read failed")),
            ):
                self.view.open_notebook(self.first)
            self.assert_draft_preserved()
            record.assert_not_called()
        self.view.save_button.click()
        self.view.open_notebook(self.first)
        self.window.navigation_buttons.button(0).click()
        self.assertEqual(self.window.desk.notebook_stack.books[0].cover.id, self.first)

    def test_cancel_and_failed_save_block_switch_navigation_and_close(self) -> None:
        for answer in (QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save):
            with (
                patch.object(QMessageBox, "warning", return_value=answer) as warning,
                patch("mydesk.notebooks.save_notebook", side_effect=StorageError("Save failed")) as save,
            ):
                for action in (
                    lambda: self.view.switcher.setCurrentRow(1),
                    self.view.back_button.click,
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
            self.view.switcher.setCurrentRow(1)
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
            self.view._new_notebook()
        self.assert_draft_preserved()
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Save):
            self.view.back_button.click()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as prompt:
            self.view.library.cover_menu(self.second).actions()[-1].trigger()
        self.assertIn("Second", prompt.call_args.args[2])
        self.assertEqual(load_notebook(self.path, self.second), ("Second", "Draft"))
        self.assertEqual(len(list_notebooks(self.path)), 2)

    def test_stale_save_keeps_draft_and_reports_error(self) -> None:
        delete_notebook(self.path, self.second)
        replacement = create_notebook(self.path, "Second")
        with patch.object(QMessageBox, "warning") as warning:
            self.view.save_button.click()
        self.assertIn("no longer available", warning.call_args.args[2])
        self.assert_draft_preserved()
        self.assertEqual(load_notebook(self.path, replacement), ("Second", ""))
