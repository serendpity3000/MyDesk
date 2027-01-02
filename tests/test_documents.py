import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPdfWriter
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from mydesk import document_files, document_previews
from mydesk.document_files import import_pdf, managed_path, recover_documents, retry_removal
from mydesk.storage import (
    StorageError,
    create_document_collection,
    document_folders,
    move_document,
    initialize_storage,
    list_documents,
    mark_document_for_removal,
    update_document,
)
from mydesk.window import MainWindow


def make_pdf(path: Path) -> None:
    writer = QPdfWriter(str(path))
    writer.setResolution(72)
    painter = QPainter(writer)
    painter.fillRect(20, 20, 300, 200, QColor("red"))
    writer.newPage()
    painter.fillRect(20, 20, 300, 200, QColor("blue"))
    painter.end()


class DocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["document-tests", "-platform", "offscreen"])

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-documents-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = initialize_storage(self.root / "Local data & library")
        self.folder = self.db.parent / "documents"
        self.source = self.root / "Study notes.pdf"
        make_pdf(self.source)

    def test_import_metadata_persistence_and_original_file_safety(self) -> None:
        original = self.source.read_bytes()
        document = import_pdf(self.db, self.source)
        self.assertEqual(document.category, "Uncategorized")
        copy = managed_path(self.db, document)
        self.assertEqual(copy.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [copy])
        self.assertNotEqual(copy, self.source)
        moved = self.source.rename(self.root / "Moved.pdf")
        update_document(self.db, document, title="Renamed")
        update_document(self.db, document, category="Course")
        reopened = initialize_storage(self.db.parent)
        saved, = list_documents(reopened)
        self.assertEqual((saved.title, saved.category), ("Renamed", "Course"))
        self.assertEqual(managed_path(reopened, saved).read_bytes(), original)
        mark_document_for_removal(reopened, saved)
        retry_removal(reopened, saved)
        self.assertEqual(list_documents(reopened), [])
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(moved.read_bytes(), original)

    def test_invalid_inputs_and_missing_source_leave_no_files_or_rows(self) -> None:
        invalid = self.root / "Invalid.pdf"
        invalid.write_bytes(b"%PDF-1.7\ntruncated")
        for source in (invalid, self.root / "Missing.pdf", self.root / "Unsupported.txt"):
            with self.subTest(source=source), self.assertRaises(StorageError):
                import_pdf(self.db, source)
            self.assertEqual(list_documents(self.db), [])
            self.assertEqual(list(self.folder.iterdir()), [])
        document = import_pdf(self.db, self.source)
        with self.assertRaises(ValueError):
            update_document(self.db, document, title=" ")
        with self.assertRaises(ValueError):
            update_document(self.db, document, category="\t")
        self.assertEqual(list_documents(self.db), [document])

    def test_partial_copy_and_metadata_failure_clean_up(self) -> None:
        def partial_copy(source, destination):
            destination.write(source.read(32))
            raise OSError("Disk full")

        with patch("mydesk.document_files.shutil.copyfileobj", side_effect=partial_copy):
            with self.assertRaisesRegex(StorageError, "copy"):
                import_pdf(self.db, self.source)
        self.assertEqual(list(self.folder.iterdir()), [])
        with patch.object(Path, "rename", side_effect=OSError("Rename failed")):
            with self.assertRaisesRegex(StorageError, "save the managed PDF"):
                import_pdf(self.db, self.source)
        self.assertEqual(list(self.folder.iterdir()), [])
        with closing(sqlite3.connect(self.db)) as connection:
            connection.execute(
                """CREATE TRIGGER fail_import BEFORE INSERT ON documents
                   BEGIN SELECT RAISE(ABORT, 'Insert failed'); END"""
            )
        with self.assertRaisesRegex(StorageError, "Insert failed"):
            import_pdf(self.db, self.source)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(list_documents(self.db), [])
        self.assertTrue(self.source.exists())

    def test_recovery_cannot_interfere_with_an_active_import(self) -> None:
        insert = document_files.add_document

        def check_while_locked(connection, title, relative_path, collection_id):
            path = self.db.parent / relative_path
            self.assertTrue(path.is_file())
            with self.assertRaises(StorageError):
                recover_documents(self.db)
            self.assertTrue(path.is_file())
            self.assertEqual(len(list(self.folder.glob("*.import"))), 1)
            return insert(connection, title, relative_path, collection_id)

        with patch("mydesk.document_files.add_document", side_effect=check_while_locked):
            document = import_pdf(self.db, self.source)
        self.assertEqual(recover_documents(self.db), [])
        self.assertEqual(list(self.folder.iterdir()), [managed_path(self.db, document)])

    def test_failed_commit_cleans_up_after_rechecking_the_database(self) -> None:
        with closing(sqlite3.connect(self.db)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM documents").fetchall()
            with self.assertRaisesRegex(StorageError, "locked"):
                import_pdf(self.db, self.source)
            self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(list_documents(self.db), [])
        self.assertTrue(self.source.exists())

    def test_generated_path_cannot_replace_an_existing_file_or_missing_copy(self) -> None:
        token = uuid4()
        existing = self.folder / f"{token.hex}.pdf"
        existing.write_bytes(b"protected")
        with patch("mydesk.document_files.uuid4", return_value=token):
            with self.assertRaises(StorageError):
                import_pdf(self.db, self.source)
            self.assertEqual(existing.read_bytes(), b"protected")
            existing.unlink()
            original = import_pdf(self.db, self.source)
            existing.unlink()
            with self.assertRaises(StorageError):
                import_pdf(self.db, self.source)
        self.assertEqual(list_documents(self.db), [original])
        self.assertEqual(list(self.folder.iterdir()), [])

    @unittest.skipUnless(sys.platform == "win32", "Windows rename refuses an existing destination")
    def test_destination_created_during_import_survives_rename_failure(self) -> None:
        original = self.source.read_bytes()
        token = uuid4()
        destination = self.folder / f"{token.hex}.pdf"
        rename = Path.rename

        def collide(temporary, final):
            final.write_bytes(original)
            return rename(temporary, final)

        with patch("mydesk.document_files.uuid4", return_value=token), patch.object(Path, "rename", collide):
            with self.assertRaisesRegex(StorageError, "save the managed PDF"):
                import_pdf(self.db, self.source)
        self.assertEqual(recover_documents(self.db), [])
        self.assertEqual(destination.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [destination])
        self.assertEqual(list_documents(self.db), [])
        self.assertEqual(self.source.read_bytes(), original)

    def test_malformed_and_legacy_markers_preserve_all_files_and_warn(self) -> None:
        token = uuid4().hex
        marker = self.folder / f".mydesk-{token}.import"
        partial = marker.with_suffix(".part")
        final = self.folder / f"{token}.pdf"
        partial.write_bytes(b"partial")
        final.write_bytes(self.source.read_bytes())
        info = final.stat()
        for content in (
            b"", b"unrelated", b"invalid\xff",
            f"v2:{token}:{info.st_dev}:{info.st_ino}\n".encode(),
            f"v1:{uuid4().hex}:{info.st_dev}:{info.st_ino}\n".encode(),
            f"v1:{token}:{info.st_dev}:0\n".encode(),
            f"v1:{token}:0:{info.st_ino}\n".encode(),
            f"v1:{token}:{info.st_dev}\n".encode(),
            f"v1:{token}:{info.st_dev}:{info.st_ino}".encode(),
        ):
            with self.subTest(content=content):
                marker.write_bytes(content)
                errors = recover_documents(self.db)
                self.assertEqual(len(errors), 1)
                self.assertIn("marker", errors[0])
                self.assertEqual(marker.read_bytes(), content)
                self.assertEqual(partial.read_bytes(), b"partial")
                self.assertEqual(final.read_bytes(), self.source.read_bytes())
        self.assertEqual(list_documents(self.db), [])

    def test_recovery_distinguishes_interrupted_and_committed_imports(self) -> None:
        with patch.object(Path, "unlink", side_effect=PermissionError("Marker locked")):
            with self.assertRaisesRegex(StorageError, "imported"):
                import_pdf(self.db, self.source)
        document, = list_documents(self.db)
        saved = managed_path(self.db, document)
        self.assertTrue((self.folder / f".mydesk-{saved.stem}.import").exists())
        for stage in ("shutil.copyfileobj", "add_document"):
            with patch(f"mydesk.document_files.{stage}", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    import_pdf(self.db, self.source)
        self.assertEqual(len(list(self.folder.glob("*.import"))), 3)
        self.assertEqual(len(list(self.folder.glob("*.part"))), 1)
        self.assertEqual(len(list(self.folder.glob("*.pdf"))), 2)
        unrelated = self.folder / f"{uuid4().hex}.pdf"
        unrelated.write_bytes(b"unrelated")
        self.assertEqual(recover_documents(self.db), [])
        self.assertCountEqual(self.folder.iterdir(), [saved, unrelated])
        self.assertEqual(saved.read_bytes(), self.source.read_bytes())
        self.assertEqual(list_documents(self.db), [document])
        self.assertEqual(recover_documents(self.db), [])

    def test_recovery_preserves_replacement_with_identical_contents(self) -> None:
        with patch("mydesk.document_files.add_document", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                import_pdf(self.db, self.source)
        marker, = self.folder.glob("*.import")
        copy, = self.folder.glob("*.pdf")
        original = copy.rename(self.root / "displaced.pdf")
        copy.write_bytes(original.read_bytes())
        errors = recover_documents(self.db)
        self.assertEqual(len(errors), 1)
        self.assertIn("identity mismatch", errors[0])
        self.assertEqual(copy.read_bytes(), original.read_bytes())
        self.assertTrue(marker.exists())
        self.assertEqual(list_documents(self.db), [])

    def test_unverifiable_identity_preserves_files(self) -> None:
        with patch("mydesk.document_files.add_document", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                import_pdf(self.db, self.source)
        marker, = self.folder.glob("*.import")
        copy, = self.folder.glob("*.pdf")
        check_file = document_files._check_file
        for identity in (
            SimpleNamespace(st_dev=1), SimpleNamespace(st_dev=1, st_ino=0),
            SimpleNamespace(st_dev=0, st_ino=1), SimpleNamespace(st_dev=1, st_ino=-1),
        ):
            with self.subTest(identity=identity):
                with patch.object(document_files, "_check_file", side_effect=lambda path: (
                    identity if path == copy else check_file(path)
                )):
                    errors = recover_documents(self.db)
                self.assertEqual(len(errors), 1)
                self.assertIn("identity", errors[0])
                self.assertTrue(marker.exists())
                self.assertEqual(copy.read_bytes(), self.source.read_bytes())
        self.assertEqual(recover_documents(self.db), [])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_ambiguous_interruption_preserves_both_copies(self) -> None:
        with patch("mydesk.document_files.shutil.copyfileobj", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                import_pdf(self.db, self.source)
        marker, = self.folder.glob("*.import")
        partial = marker.with_suffix(".part")
        final = self.folder / f"{marker.stem.removeprefix('.mydesk-')}.pdf"
        final.write_bytes(self.source.read_bytes())
        errors = recover_documents(self.db)
        self.assertEqual(len(errors), 1)
        self.assertIn("preserved", errors[0])
        self.assertCountEqual(self.folder.iterdir(), [marker, partial, final])
        self.assertEqual(final.read_bytes(), self.source.read_bytes())

    def test_database_unavailable_preserves_interrupted_import(self) -> None:
        with patch("mydesk.document_files.add_document", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                import_pdf(self.db, self.source)
        marker, = self.folder.glob("*.import")
        copy, = self.folder.glob("*.pdf")
        with self.assertRaises(StorageError):
            recover_documents(self.db.parent / "missing.sqlite3")
        self.assertTrue(marker.exists())
        self.assertTrue(copy.exists())

    def test_stale_id_does_not_change_or_remove_replacement(self) -> None:
        previous = import_pdf(self.db, self.source)
        mark_document_for_removal(self.db, previous)
        retry_removal(self.db, previous)
        replacement = import_pdf(self.db, self.source)
        self.assertEqual(replacement.id, previous.id)
        self.assertNotEqual(replacement.relative_path, previous.relative_path)
        with self.assertRaises(StorageError):
            update_document(self.db, previous, title="Stale")
        with self.assertRaises(StorageError):
            update_document(self.db, previous, category="Stale")
        with self.assertRaises(StorageError):
            mark_document_for_removal(self.db, previous)
        mark_document_for_removal(self.db, replacement)
        with self.assertRaises(StorageError):
            retry_removal(self.db, previous)
        self.assertTrue(managed_path(self.db, replacement).is_file())
        self.assertEqual(list_documents(self.db)[0].title, replacement.title)

    def test_recovery_rejects_unsafe_paths_and_links(self) -> None:
        linked = self.folder / f"{uuid4().hex}.pdf"
        linked.hardlink_to(self.source)
        paths = (
            str(self.source), "../Study notes.pdf", "documents/../Study notes.pdf",
            "documents/personal.pdf", f"documents/{linked.name}",
        )
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.executemany(
                "INSERT INTO documents (title, relative_path, pending_delete) VALUES ('Unsafe', ?, 1)",
                [(path,) for path in paths],
            )
        self.assertEqual(len(recover_documents(self.db)), len(paths))
        self.assertTrue(self.source.is_file())
        self.assertTrue(linked.is_file())
        self.assertEqual(len(list_documents(self.db)), len(paths))

    @unittest.skipUnless(sys.platform == "win32", "Windows file sharing behavior")
    def test_locked_pdf_is_retryable_after_release(self) -> None:
        document = import_pdf(self.db, self.source)
        path = managed_path(self.db, document)
        mark_document_for_removal(self.db, document)
        with path.open("rb"):
            self.assertRaises(StorageError, retry_removal, self.db, document)
            self.assertTrue(list_documents(self.db)[0].pending_delete)
            self.assertTrue(path.is_file())
        self.assertEqual(recover_documents(initialize_storage(self.db.parent)), [])
        self.assertFalse(path.exists())
        self.assertEqual(list_documents(self.db), [])
        self.assertTrue(self.source.is_file())

    def test_interrupted_deletion_and_failed_final_write_are_retryable(self) -> None:
        first = import_pdf(self.db, self.source)
        second = import_pdf(self.db, self.source)
        mark_document_for_removal(self.db, first)
        mark_document_for_removal(self.db, second)
        with closing(sqlite3.connect(self.db)) as connection:
            connection.execute(
                """CREATE TRIGGER fail_delete BEFORE DELETE ON documents
                   BEGIN SELECT RAISE(ABORT, 'Delete failed'); END"""
            )
            with self.assertRaisesRegex(StorageError, "Delete failed"):
                retry_removal(self.db, first)
            self.assertFalse(managed_path(self.db, first).exists())
            self.assertTrue(managed_path(self.db, second).exists())
            self.assertTrue(all(doc.pending_delete for doc in list_documents(self.db)))
            connection.execute("DROP TRIGGER fail_delete")
        self.assertEqual(recover_documents(initialize_storage(self.db.parent)), [])
        self.assertEqual(list_documents(self.db), [])
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertTrue(self.source.is_file())

    def open_library(self):
        window = MainWindow(self.db)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.show()
        window.desk.folder_strip.folders[None].click()
        view = window.document_view
        self.assertIs(view.pages.currentWidget(), view.library_page)
        return window, view

    def wait_until(self, condition):
        deadline = monotonic() + 4
        while not condition():
            self.assertLess(monotonic(), deadline, "Timed out waiting for document preview")
            self.app.processEvents()
            sleep(0.01)

    def test_collection_management_keeps_documents_and_files(self):
        window, view = self.open_library()
        with patch.object(QInputDialog, "getText", return_value=("  Course  ", True)):
            view.sidebar.add_button.click()
        group = view.collection_key
        self.assertGreater(group, 0)
        self.assertEqual(window.desk.folder_strip.folders[group].count, 0)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.source), "")):
            view.import_button.click()
        doc, = list_documents(self.db)
        self.assertEqual(doc.collection_id, group)
        path = managed_path(self.db, doc)
        original = path.read_bytes()
        with patch.object(QInputDialog, "getText", return_value=("Science", True)):
            view.sidebar.collection_menu(view.categories.currentItem()).actions()[0].trigger()
        self.assertEqual(view.collection_key, group)
        self.assertEqual(view.categories.currentItem().text(), "Science")
        self.assertEqual(window.desk.folder_strip.folders[group].count, 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            view.sidebar.collection_menu(view.categories.currentItem()).actions()[1].trigger()
        self.assertEqual(list_documents(self.db)[0].collection_id, group)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            view.sidebar.collection_menu(view.categories.currentItem()).actions()[1].trigger()
        self.assertIsNone(view.collection_key)
        self.assertEqual(view.library.count(), 1)
        self.assertIsNone(view.sidebar.collection_menu(view.categories.currentItem()))
        self.assertNotIn(group, window.desk.folder_strip.folders)
        self.assertNotIn(0, window.desk.folder_strip.folders)
        self.assertEqual(window.desk.folder_strip.folders[None].count, 1)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertIsNone(list_documents(initialize_storage(self.db.parent))[0].collection_id)
        view.categories.setCurrentRow(1)
        self.assertEqual(view.categories.currentItem().text(), "Unfiled")
        self.assertEqual(view.library.count(), 1)
        self.assertIsNone(view.sidebar.collection_menu(view.categories.currentItem()))

    def test_collection_validation_and_stale_moves(self):
        group = create_document_collection(self.db, "Course")
        for name in ("   ", "ALL", "unfiled", "course"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                create_document_collection(self.db, name)
        doc = import_pdf(self.db, self.source, collection_id=group)
        move_document(self.db, doc, None)
        self.assertIsNone(list_documents(self.db)[0].collection_id)
        move_document(self.db, doc, group)
        self.assertEqual(list_documents(self.db)[0].collection_id, group)
        mark_document_for_removal(self.db, doc)
        self.assertEqual(document_folders(self.db), [(None, "All", 0), (0, "Unfiled", 0), (group, "Course", 0)])
        with self.assertRaises(StorageError):
            move_document(self.db, doc, None)
        retry_removal(self.db, doc)
        replacement = import_pdf(self.db, self.source)
        self.assertEqual(replacement.id, doc.id)
        with self.assertRaises(StorageError):
            move_document(self.db, doc, group)
        self.assertEqual(list_documents(self.db), [replacement])

    def test_scroll_to_folder_and_open_with_search_cleared(self):
        groups = [create_document_collection(self.db, f"Class {n}") for n in range(8)]
        doc = import_pdf(self.db, self.source, collection_id=groups[-1])
        window, view = self.open_library()
        view.search.setText("No match")
        window.navigation_buttons.button(0).click()
        window.resize(680, 450)
        self.app.processEvents()
        strip = window.desk.folder_strip
        self.assertGreater(strip.horizontalScrollBar().maximum(), 0)
        self.assertEqual(strip.verticalScrollBar().maximum(), 0)
        self.assertEqual(strip.folders[groups[0]].count, 0)
        strip.ensureWidgetVisible(strip.folders[groups[-1]])
        self.assertGreater(strip.horizontalScrollBar().value(), 0)
        strip.folders[groups[-1]].click()
        self.assertEqual(view.collection_key, groups[-1])
        self.assertEqual(view.search.text(), "")
        self.assertEqual(view.library.count(), 1)
        self.assertEqual(view.library.item(0).data(Qt.ItemDataRole.UserRole), doc)
        view.context_menu(doc).actions()[1].menu().actions()[0].trigger()
        self.assertEqual(view.library.count(), 0)
        window.navigation_buttons.button(0).click()
        self.assertEqual(strip.folders[groups[-1]].count, 0)
        self.assertNotIn(0, strip.folders)
        strip.folders[None].click()
        self.assertEqual(view.library.count(), 1)
        self.assertIsNone(view.collection_key)
        self.assertEqual(view.library.item(0).data(Qt.ItemDataRole.UserRole).id, doc.id)
        self.assertEqual(document_folders(initialize_storage(self.db.parent)), document_folders(self.db))

    def test_window_import_navigation_filter_and_confirmed_removal(self) -> None:
        window, view = self.open_library()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.source), "")):
            view.import_button.click()
        self.assertEqual(view.library.count(), 1)
        self.assertIsNone(view.reader.document())
        view.library.itemClicked.emit(view.library.item(0))
        self.assertEqual((view.page_number.value(), view.page_label.text()), (1, "of 2"))
        self.assertFalse(view.previous_button.isEnabled())
        pdf = view.reader.document()
        first = pdf.render(0, QSize(200, 250))
        second = pdf.render(1, QSize(200, 250))
        self.assertFalse(first.isNull() or second.isNull())
        self.assertNotEqual(first, second)
        view.next_button.click()
        self.assertEqual(view.page_number.value(), 2)
        self.assertFalse(view.next_button.isEnabled())
        view.previous_button.click()
        self.assertEqual(view.page_number.value(), 1)
        view.page_number.setValue(2)
        self.assertEqual(view.reader.pageNavigator().currentPage(), 1)
        view.zoom_in.click()
        enlarged = view.reader.zoomFactor()
        view.zoom_out.click()
        self.assertLess(view.reader.zoomFactor(), enlarged)
        view.zoom_in.click()
        self.assertAlmostEqual(view.reader.zoomFactor(), enlarged)
        view.fit_button.click()
        self.assertEqual(view.reader.zoomMode(), view.reader.ZoomMode.FitInView)
        self.assertEqual(view.page_number.value(), 2)
        view.back_button.click()
        self.assertIsNone(view.reader.document())
        with patch.object(QInputDialog, "getText", return_value=("Course", True)):
            view.sidebar.add_button.click()
        view.categories.setCurrentRow(0)
        view.context_menu(list_documents(self.db)[0]).actions()[1].menu().actions()[1].trigger()
        view.categories.setCurrentRow(2)
        self.assertEqual(view.categories.currentItem().text(), "Course")
        self.assertEqual(view.library.count(), 1)
        with patch.object(QInputDialog, "getText", return_value=("New title", True)):
            view.context_menu(list_documents(self.db)[0]).actions()[0].trigger()
        self.assertEqual(view.library.item(0).text(), "New title")
        menu = view.context_menu(list_documents(self.db)[0])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            menu.actions()[-1].trigger()
        self.assertEqual(view.library.count(), 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            menu.actions()[-1].trigger()
        self.assertEqual(view.library.count(), 0)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertTrue(self.source.is_file())
        window.navigation_buttons.button(0).click()
        self.assertEqual(window.desk.folder_strip.folders[None].count, 0)

    def test_queued_selection_cannot_reopen_reader_after_navigation(self) -> None:
        document = import_pdf(self.db, self.source)
        path = managed_path(self.db, document)
        window, view = self.open_library()
        view.library.setCurrentRow(0)
        window.navigation_buttons.button(2).click()
        self.app.processEvents()
        self.assertIsNone(view.reader.document())
        path.rename(path.with_suffix(".moved")).rename(path)
        window.navigation_buttons.button(3).click()
        view.library.setCurrentRow(0)
        self.app.processEvents()
        self.assertIsNone(view.reader.document())
        view.library.itemActivated.emit(view.library.item(0))
        self.assertEqual(view.page_number.value(), 1)
        window.navigation_buttons.button(1).click()
        self.app.processEvents()
        self.assertIsNone(view.reader.document())
        path.rename(path.with_suffix(".moved")).rename(path)
        window.navigation_buttons.button(3).click()
        view.library.itemClicked.emit(view.library.item(0))
        window.close()
        path.rename(path.with_suffix(".moved")).rename(path)

    def test_missing_copy_keeps_readable_metadata_and_disables_navigation(self) -> None:
        document = import_pdf(self.db, self.source)
        managed_path(self.db, document).unlink()
        window, view = self.open_library()
        view.library.itemClicked.emit(view.library.item(0))
        self.app.processEvents()
        self.assertIn("missing", view.status.text())
        self.assertFalse(view.next_button.isEnabled())
        self.assertEqual(list_documents(self.db), [document])

    def test_folder_search_categories_and_return_preserve_identity(self):
        first = import_pdf(self.db, self.source)
        second = import_pdf(self.db, self.source)
        update_document(self.db, second, category="All")
        for index in range(8):
            doc = import_pdf(self.db, self.source)
            update_document(self.db, doc, title=f"Lecture {index}", category="Course")
        with patch("mydesk.document_previews._render") as render:
            window, view = self.open_library()
            window.navigation_buttons.button(0).click()
            window.desk.folder_strip.refresh()
            self.app.processEvents()
            render.assert_not_called()
            self.assertEqual(window.desk.folder_strip.folders[None].text(), "All (10)")
        window.desk.folder_strip.folders[None].click()
        view.search.setText("STUDY")
        self.assertEqual(view.library.count(), 2)
        view.categories.setCurrentRow(2)
        self.assertEqual(view.categories.currentItem().text(), "All (category)")
        self.assertEqual(view.library.count(), 1)
        self.assertEqual(view.library.item(0).data(Qt.ItemDataRole.UserRole).id, second.id)
        view.categories.setCurrentRow(0)
        menu = view.context_menu(first)
        with patch.object(QInputDialog, "getText", return_value=("Renamed", True)):
            menu.actions()[0].trigger()
        self.assertEqual(view.library.count(), 1)
        self.assertEqual(view.library.item(0).text(), second.title)
        self.assertIsNone(view.reader.document())
        view.categories.setCurrentRow(3)
        view.search.setText("lecture")
        window.resize(680, 450)
        self.app.processEvents()
        view.library.scrollToBottom()
        scroll = view.library.verticalScrollBar().value()
        self.assertGreater(scroll, 0)
        view.library.itemClicked.emit(view.library.item(7))
        view.back_button.click()
        self.app.processEvents()
        self.assertEqual(view.categories.currentItem().text(), "Course")
        self.assertEqual(view.search.text(), "lecture")
        self.assertEqual(view.library.verticalScrollBar().value(), scroll)

    def test_previews_render_visible_first_pages_and_reuse_cached_images(self):
        for index in range(18):
            doc = import_pdf(self.db, self.source)
            update_document(self.db, doc, title=f"Page {index:02d}")
        window, view = self.open_library()
        window.resize(680, 450)
        self.wait_until(lambda: view.previews.cache and view.previews.active is None and
                        not view.previews.timer.isActive())
        initial = len(view.previews.cache)
        self.assertLess(initial, view.library.count())
        image = next(iter(view.previews.cache.values()))
        self.assertFalse(image.isNull())
        self.assertGreater(image.pixelColor(35, 35).red(), image.pixelColor(35, 35).blue())
        with patch("mydesk.document_previews._render") as render:
            view.search.setText("Page 00")
            self.app.processEvents()
            render.assert_not_called()
        view.search.clear()
        view.library.scrollToBottom()
        self.wait_until(lambda: len(view.previews.cache) > initial and view.previews.active is None)
        self.assertIsNone(view.reader.document())

    def test_removal_during_preview_waits_for_release_and_preserves_original(self):
        doc = import_pdf(self.db, self.source)
        path = managed_path(self.db, doc)
        started, release = Event(), Event()

        def held_preview(database_path, document):
            with managed_path(database_path, document).open("rb"):
                started.set()
                release.wait(4)
            return QImage()

        with patch("mydesk.document_previews._render", held_preview):
            window, view = self.open_library()
            try:
                self.wait_until(started.is_set)
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    view.context_menu(doc).actions()[-1].trigger()
                self.assertTrue(path.exists())
                self.assertTrue(list_documents(self.db)[0].pending_delete)
                self.assertEqual(view.context_menu(list_documents(self.db)[0]).actions()[0].text(), "Retry removal")
                window.navigation_buttons.button(0).click()
                self.assertEqual(window.desk.folder_strip.folders[None].count, 0)
            finally:
                release.set()
            self.wait_until(lambda: not list_documents(self.db))
            self.assertFalse(path.exists())
            self.assertTrue(self.source.exists())

    def test_late_preview_cannot_replace_cover_with_reused_id(self):
        previous = import_pdf(self.db, self.source)
        started, release = Event(), Event()
        render = document_previews._render

        def delayed_preview(database_path, document):
            image = render(database_path, document)
            if document == previous:
                started.set()
                release.wait(4)
                image.fill(QColor("blue"))
            return image

        with patch("mydesk.document_previews._render", delayed_preview):
            window, view = self.open_library()
            try:
                self.wait_until(started.is_set)
                mark_document_for_removal(self.db, previous)
                retry_removal(self.db, previous)
                replacement = import_pdf(self.db, self.source)
                self.assertEqual(previous.id, replacement.id)
                view.refresh()
            finally:
                release.set()
            self.wait_until(lambda: len(view.previews.cache) == 2 and view.previews.active is None)
            key = view.library.item(0).data(document_previews.PREVIEW_KEY)
            self.assertEqual(key[1], replacement.relative_path)
            image = view.previews.cache[key]
            self.assertGreater(image.pixelColor(35, 35).red(), image.pixelColor(35, 35).blue())
            self.assertIsNone(view.reader.document())

    def test_protected_cover_does_not_prompt_until_opened(self):
        import_pdf(self.db, self.source)
        error = document_files.PasswordRequired("Password required")
        with (patch("mydesk.document_previews.open_pdf", side_effect=error),
              patch.object(QInputDialog, "getText", return_value=("", False)) as prompt):
            window, view = self.open_library()
            self.wait_until(lambda: bool(view.previews.cache))
            self.assertTrue(next(iter(view.previews.cache.values())).isNull())
            prompt.assert_not_called()
            with patch("mydesk.documents.open_pdf", side_effect=error):
                view.library.itemClicked.emit(view.library.item(0))
            prompt.assert_called_once()
            self.assertIsNone(view.reader.document())
            self.assertTrue(view.status.isVisible())

    @unittest.skipUnless(sys.platform == "win32", "Windows file sharing behavior")
    def test_locked_copy_remains_retryable_from_library(self):
        doc = import_pdf(self.db, self.source)
        path = managed_path(self.db, doc)
        window, view = self.open_library()
        with path.open("rb"), patch.object(QMessageBox, "warning") as warning:
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                view.context_menu(doc).actions()[-1].trigger()
            warning.assert_called_once()
            self.assertTrue(path.exists())
            self.assertTrue(list_documents(self.db)[0].pending_delete)
        view.context_menu(list_documents(self.db)[0]).actions()[0].trigger()
        self.assertFalse(path.exists())
        self.assertEqual(list_documents(self.db), [])
        self.assertTrue(self.source.is_file())
