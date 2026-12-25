import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from mydesk.storage import SCHEMA_VERSION, StorageError, initialize_storage


class StorageInitializationTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_directory = tempfile.TemporaryDirectory(prefix="mydesk-storage-")
        self.addCleanup(temp_directory.cleanup)
        self.data_directory = Path(temp_directory.name) / "Local data & library"
        self.database_path = self.data_directory / "mydesk.sqlite3"

    def test_first_launch_creates_the_approved_schema(self) -> None:
        self.assertEqual(initialize_storage(self.data_directory), self.database_path)
        self.assertTrue((self.data_directory / "documents").is_dir())

        expected_columns = {
            "memos": ["id", "body", "scheduled_at"],
            "notebooks": ["id", "title", "body"],
            "documents": ["id", "title", "category", "relative_path", "pending_delete"],
        }
        with closing(sqlite3.connect(self.database_path)) as database:
            self.assertEqual(database.execute("PRAGMA user_version").fetchone(), (SCHEMA_VERSION,))
            for table, columns in expected_columns.items():
                with self.subTest(table=table):
                    schema = database.execute("SELECT name FROM pragma_table_info(?)", (table,))
                    self.assertEqual([column[0] for column in schema], columns)

            with database:
                database.execute(
                    "INSERT INTO documents (title, relative_path) VALUES (?, ?)",
                    ("Handout", "documents/handout.pdf"),
                )
            self.assertEqual(
                database.execute("SELECT category, pending_delete FROM documents").fetchone(),
                ("Uncategorized", 0),
            )
            with self.assertRaises(sqlite3.IntegrityError), database:
                database.execute(
                    "INSERT INTO documents (title, relative_path) VALUES (?, ?)",
                    ("Duplicate", "documents/handout.pdf"),
                )

    def test_repeated_launch_preserves_records_and_document_files(self) -> None:
        initialize_storage(self.data_directory)
        document = self.data_directory / "documents" / "saved.pdf"
        document.write_bytes(b"managed document fixture")
        with closing(sqlite3.connect(self.database_path)) as database, database:
            database.execute("INSERT INTO memos (body) VALUES (?)", ("Saved memo",))
            database.execute(
                "INSERT INTO notebooks (title, body) VALUES (?, ?)", ("Notebook", "Saved text")
            )
            database.execute(
                "INSERT INTO documents (title, relative_path) VALUES (?, ?)",
                ("Document", "documents/saved.pdf"),
            )

        self.assertEqual(initialize_storage(self.data_directory), self.database_path)
        self.assertEqual(document.read_bytes(), b"managed document fixture")
        with closing(sqlite3.connect(self.database_path)) as database:
            self.assertEqual(database.execute("SELECT body FROM memos").fetchall(), [("Saved memo",)])
            self.assertEqual(
                database.execute("SELECT title, body FROM notebooks").fetchall(),
                [("Notebook", "Saved text")],
            )
            self.assertEqual(
                database.execute("SELECT title, relative_path FROM documents").fetchall(),
                [("Document", "documents/saved.pdf")],
            )

    def test_newer_schema_is_rejected_without_changes(self) -> None:
        self.data_directory.mkdir()
        with closing(sqlite3.connect(self.database_path)) as database:
            database.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        original_bytes = self.database_path.read_bytes()

        with self.assertRaisesRegex(StorageError, "newer version of MyDesk"):
            initialize_storage(self.data_directory)

        self.assertEqual(self.database_path.read_bytes(), original_bytes)
        self.assertFalse((self.data_directory / "documents").exists())

    def test_unrecognized_database_is_preserved(self) -> None:
        self.data_directory.mkdir()
        with closing(sqlite3.connect(self.database_path)) as database:
            database.execute("CREATE TABLE existing_data (body TEXT)")
        original_bytes = self.database_path.read_bytes()

        with self.assertRaisesRegex(StorageError, "could not recognize"):
            initialize_storage(self.data_directory)

        self.assertEqual(self.database_path.read_bytes(), original_bytes)

    def test_invalid_data_directory_reports_a_storage_error(self) -> None:
        self.data_directory.write_text("existing file", encoding="utf-8")

        with self.assertRaisesRegex(StorageError, "could not prepare storage"):
            initialize_storage(self.data_directory)

        self.assertEqual(self.data_directory.read_text(encoding="utf-8"), "existing file")
