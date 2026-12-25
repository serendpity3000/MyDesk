import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from mydesk import storage
from mydesk.storage import SCHEMA_VERSION, StorageError, UpgradeRequired, initialize_storage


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
            self.assertEqual(SCHEMA_VERSION, 2)
            self.assertEqual(database.execute("PRAGMA user_version").fetchone(), (SCHEMA_VERSION,))
            memo_schema = database.execute("SELECT sql FROM sqlite_schema WHERE name = 'memos'")
            self.assertIn("AUTOINCREMENT", memo_schema.fetchone()[0])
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

    def _create_v1(self) -> None:
        self.data_directory.mkdir()
        with closing(sqlite3.connect(self.database_path)) as database, database:
            database.execute(
                "CREATE TABLE memos (id INTEGER PRIMARY KEY, body TEXT NOT NULL, scheduled_at TEXT)"
            )
            database.execute(
                "CREATE TABLE notebooks (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
                "body TEXT NOT NULL DEFAULT '')"
            )
            database.execute(
                """CREATE TABLE documents (
                    id INTEGER PRIMARY KEY, title TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'Uncategorized', relative_path TEXT NOT NULL UNIQUE,
                    pending_delete INTEGER NOT NULL DEFAULT 0 CHECK (pending_delete IN (0, 1))
                )"""
            )
            database.execute("INSERT INTO memos VALUES (3, 'Text', NULL)")
            database.execute(
                "INSERT INTO memos VALUES (12, ?, ?)", ("Study\n読書", "2026-12-31T23:59:45")
            )
            database.execute("INSERT INTO notebooks VALUES (7, 'Notes', 'Saved body')")
            database.execute("INSERT INTO documents VALUES (8, 'PDF', 'Class', 'documents/a.pdf', 1)")
            database.execute("PRAGMA user_version = 1")

    def _snapshot(self, path: Path) -> tuple[int, list[str]]:
        with closing(sqlite3.connect(path)) as database:
            version = database.execute("PRAGMA user_version").fetchone()[0]
            return version, list(database.iterdump())

    def test_v1_requires_confirmation_before_backup_or_upgrade(self) -> None:
        self._create_v1()
        original = self.database_path.read_bytes()
        with self.assertRaises(UpgradeRequired):
            initialize_storage(self.data_directory)
        self.assertEqual(self.database_path.read_bytes(), original)
        self.assertEqual(list(self.data_directory.glob("mydesk-v1-*.sqlite3")), [])

    def test_v1_upgrade_preserves_records_and_runs_once(self) -> None:
        self._create_v1()
        original = self._snapshot(self.database_path)
        initialize_storage(self.data_directory, allow_v1_upgrade=True)
        backups = list(self.data_directory.glob("mydesk-v1-*.sqlite3"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(self._snapshot(backups[0]), original)
        version, upgraded = self._snapshot(self.database_path)
        self.assertEqual(version, 2)
        # Only the memo table definition and SQLite's ID counter may differ.
        def preserved_data(dump: list[str]) -> list[str]:
            return [
                line for line in dump
                if not line.startswith("CREATE TABLE memos ") and "sqlite_sequence" not in line
            ]

        self.assertEqual(preserved_data(upgraded), preserved_data(original[1]))
        with closing(sqlite3.connect(self.database_path)) as database, database:
            database.execute("DELETE FROM memos WHERE id = 12")
        initialize_storage(self.data_directory)
        initialize_storage(self.data_directory, allow_v1_upgrade=True)
        self.assertEqual(list(self.data_directory.glob("mydesk-v1-*.sqlite3")), backups)
        self.assertEqual(storage.create_text_memo(self.database_path, "New"), 13)

    def test_failed_migration_rolls_back_schema_and_records(self) -> None:
        self._create_v1()
        original = self._snapshot(self.database_path)
        migrate = storage._migrate_memos

        def fail_after_rebuild(connection: sqlite3.Connection) -> None:
            migrate(connection)
            raise sqlite3.OperationalError("Simulated migration failure")

        with patch.object(storage, "_migrate_memos", side_effect=fail_after_rebuild):
            with self.assertRaisesRegex(StorageError, "Simulated migration failure"):
                initialize_storage(self.data_directory, allow_v1_upgrade=True)
        self.assertEqual(self._snapshot(self.database_path), original)
        backup = next(self.data_directory.glob("mydesk-v1-*.sqlite3"))
        self.assertEqual(self._snapshot(backup), original)

    def test_failed_backup_verification_blocks_migration(self) -> None:
        self._create_v1()
        original = self._snapshot(self.database_path)
        with patch.object(storage, "_backup_v1", side_effect=StorageError("Backup verification failed")):
            with self.assertRaisesRegex(StorageError, "Backup verification failed"):
                initialize_storage(self.data_directory, allow_v1_upgrade=True)
        self.assertEqual(self._snapshot(self.database_path), original)
