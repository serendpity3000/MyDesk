import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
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
            "memos": ["id", "body", "scheduled_at", "color", "posted_on", "removed_at", "intended_on"],
            "notebooks": ["id", "title", "body", "cover_color", "content_format", "collection_id", "last_opened_order"],
            "notebook_collections": ["id", "name"],
            "notebook_images": ["notebook_id", "image_id", "media_type", "data"],
            "document_collections": ["id", "name"],
            "documents": ["id", "title", "category", "relative_path", "pending_delete", "collection_id"],
        }
        with closing(sqlite3.connect(self.database_path)) as database:
            self.assertEqual(SCHEMA_VERSION, 11)
            self.assertEqual(database.execute("PRAGMA user_version").fetchone(), (SCHEMA_VERSION,))
            memo_schema = database.execute("SELECT sql FROM sqlite_schema WHERE name = 'memos'")
            self.assertIn("AUTOINCREMENT", memo_schema.fetchone()[0])
            notebook_schema = database.execute("SELECT sql FROM sqlite_schema WHERE name = 'notebooks'")
            self.assertIn("AUTOINCREMENT", notebook_schema.fetchone()[0])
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

    def _create_legacy_database(self, version: int) -> None:
        self.data_directory.mkdir()
        with closing(sqlite3.connect(self.database_path)) as database, database:
            if version == 1:
                database.execute(
                    "CREATE TABLE memos (id INTEGER PRIMARY KEY, body TEXT NOT NULL, scheduled_at TEXT)"
                )
            elif version >= 6:
                database.execute(storage.MEMOS_SCHEMA)
            elif version == 5:
                database.execute(storage.MEMOS_V5_SCHEMA)
            elif version == 4:
                database.execute(storage.MEMOS_V4_SCHEMA)
            else:
                database.execute(storage.MEMOS_V2_SCHEMA)
            if version >= 9:
                database.execute(storage.COLLECTIONS_SCHEMA)
                database.execute(storage.NOTEBOOKS_SCHEMA if version == 10 else storage.NOTEBOOKS_V9_SCHEMA)
                database.execute(storage.NOTEBOOK_IMAGES_SCHEMA)
            elif version == 8:
                database.execute(storage.NOTEBOOKS_V8_SCHEMA)
                database.execute(storage.NOTEBOOK_IMAGES_SCHEMA)
            elif version == 7:
                database.execute(storage.NOTEBOOKS_V7_SCHEMA)
            elif version >= 3:
                database.execute(storage.NOTEBOOKS_V3_SCHEMA)
            else:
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
            database.execute("INSERT INTO memos (id, body, scheduled_at) VALUES (3, 'Text', NULL)")
            database.execute(
                "INSERT INTO memos (id, body, scheduled_at) VALUES (12, ?, ?)", ("Study\n読書", "2026-12-31T23:59:45")
            )
            if version >= 5:
                database.execute("UPDATE memos SET removed_at = 123456 WHERE id = 3")
            if version >= 4:
                database.execute("UPDATE memos SET color = 'sky', posted_on = '2026-12-20' WHERE id = 12")
            if version >= 6:
                database.execute("UPDATE memos SET intended_on = '2026-12-31' WHERE id = 12")
            database.execute("INSERT INTO notebooks (id, title, body) VALUES (7, 'Notes', 'Saved body')")
            database.execute("INSERT INTO notebooks (id, title, body) VALUES (15, 'Empty', '')")
            database.execute("INSERT INTO documents VALUES (8, 'PDF', 'Class', 'documents/a.pdf', 1)")
            if version >= 2:
                # Deleting a high ID leaves a counter that the upgrade must preserve.
                database.execute("INSERT INTO memos (id, body) VALUES (42, 'Deleted')")
                database.execute("DELETE FROM memos WHERE id = 42")
            if version >= 3:
                database.execute("INSERT INTO notebooks (id, title, body) VALUES (30, 'Deleted', '')")
                database.execute("DELETE FROM notebooks WHERE id = 30")
            if version >= 7:
                database.execute("UPDATE notebooks SET cover_color = '#123ABC' WHERE id = 7")
            if version >= 8:
                database.execute("UPDATE notebooks SET content_format = 'html', body = ? WHERE id = 7",
                                 ('<p>Saved body</p><img src="mydesk-image:' + 'a' * 32 + '">',))
                database.execute("INSERT INTO notebook_images VALUES (7, ?, 'image/png', ?)",
                                 ("a" * 32, b"preserved blob"))
            if version >= 9:
                database.execute("INSERT INTO notebook_collections VALUES (5, 'Research')")
                database.execute("UPDATE notebooks SET collection_id = 5 WHERE id = 7")
            if version == 10:
                database.execute("UPDATE notebooks SET last_opened_order = 17 WHERE id = 7")
            database.execute(f"PRAGMA user_version = {version}")

    def _snapshot(self, path: Path) -> tuple[int, list[str]]:
        with closing(sqlite3.connect(path)) as database:
            version = database.execute("PRAGMA user_version").fetchone()[0]
            return version, list(database.iterdump())

    def test_v1_requires_confirmation_before_backup_or_upgrade(self) -> None:
        self._create_legacy_database(1)
        original = self.database_path.read_bytes()
        with self.assertRaises(UpgradeRequired):
            initialize_storage(self.data_directory)
        self.assertEqual(self.database_path.read_bytes(), original)
        self.assertEqual(list(self.data_directory.glob("mydesk-v1-*.sqlite3")), [])

    def test_v1_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(1)

    def test_v2_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(2)

    def test_v3_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(3)

    def test_v4_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(4)

    def test_v5_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(5)

    def test_v6_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(6)

    def test_v7_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(7)

    def test_v8_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(8)

    def test_v9_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(9)

    def test_v10_upgrade_preserves_records_and_runs_once(self) -> None:
        self._check_upgrade(10)

    def test_v10_preserves_distinct_categories_and_managed_pdf_bytes(self):
        self._create_legacy_database(10)
        categories = ["All", "All (category)", "Unfiled", "Class", "class", "Uncategorized"]
        files = self.data_directory / "documents"
        files.mkdir()
        with closing(sqlite3.connect(self.database_path)) as db, db:
            for number, category in enumerate(categories, start=10):
                path = files / f"{number:032x}.pdf"
                path.write_bytes(f"PDF {number}".encode())
                db.execute("INSERT INTO documents (id, title, category, relative_path) VALUES (?, ?, ?, ?)",
                           (number, "Notes", category, "documents/" + path.name))
        before = {p.name: p.read_bytes() for p in files.iterdir()}
        initialize_storage(self.data_directory, allow_upgrade=True)
        self.assertEqual(before, {p.name: p.read_bytes() for p in files.iterdir()})
        with closing(sqlite3.connect(self.database_path)) as db:
            rows = db.execute("SELECT category, collection_id FROM documents WHERE id >= 10 ORDER BY id").fetchall()
            self.assertEqual([row[0] for row in rows], categories)
            self.assertEqual(len({row[1] for row in rows}), len(categories))
            self.assertIsNone(rows[-1][1])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT pending_delete, collection_id FROM documents WHERE id = 8").fetchone(),
                             (1, rows[3][1]))
        self.assertEqual(storage.document_folders(self.database_path)[0], (None, "All", 6))

    def test_v7_plain_text_survives_v11_byte_for_byte(self) -> None:
        self._create_legacy_database(7)
        body = "  <b>读书 & 日本語</b>\r\n\r\nA\u00a0B\n"
        with closing(sqlite3.connect(self.database_path)) as db, db:
            db.execute("UPDATE notebooks SET body = ? WHERE id = 7", (body,))
        initialize_storage(self.data_directory, allow_upgrade=True)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.assertEqual(db.execute(
                "SELECT CAST(body AS BLOB), content_format, cover_color FROM notebooks WHERE id = 7"
            ).fetchone(), (body.encode("utf-8"), "plain", "#123ABC"))

    def test_v5_intended_dates_use_event_then_posting_without_rewriting_metadata(self) -> None:
        self._create_legacy_database(5)
        with closing(sqlite3.connect(self.database_path)) as db, db:
            db.execute("INSERT INTO memos (body, posted_on) VALUES ('Posted', '2026-10-01')")
            db.execute("INSERT INTO memos (body) VALUES ('Undated')")
        initialize_storage(self.data_directory, allow_upgrade=True)
        self.assertEqual(storage.list_intended_dates(self.database_path, date.min, date.max),
                         [date(2026, 10, 1), date(2026, 12, 31)])
        posted, = storage.list_board_memos(self.database_path, intended_on=date(2026, 10, 1))
        self.assertEqual(posted.intended_date, posted.posted_on)
        event, = storage.list_board_memos(self.database_path, intended_on=date(2026, 12, 31))
        self.assertEqual(event.posted_on, date(2026, 12, 20))
        self.assertEqual(event.scheduled_at.second, 45)
        undated, = storage.list_board_memos(self.database_path, undated=True)
        self.assertEqual(undated.body, "Undated")
        self.assertTrue(all(memo.intended_on is None for memo in (event, posted, undated)))

    def _check_upgrade(self, source_version: int) -> None:
        self._create_legacy_database(source_version)
        original = self._snapshot(self.database_path)
        with self.assertRaises(UpgradeRequired):
            initialize_storage(self.data_directory)
        self.assertEqual(self._snapshot(self.database_path), original)
        initialize_storage(self.data_directory, allow_upgrade=True)
        backups = list(self.data_directory.glob("mydesk-v*.sqlite3"))
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0].name.startswith(f"mydesk-v{source_version}-"))
        self.assertEqual(self._snapshot(backups[0]), original)
        version, upgraded = self._snapshot(self.database_path)
        self.assertEqual(version, 11)
        # Compare the original memo fields separately from the new metadata.
        with closing(sqlite3.connect(self.database_path)) as database:
            self.assertEqual(database.execute(
                "SELECT id, body, scheduled_at, color, posted_on, removed_at, intended_on FROM memos ORDER BY id"
            ).fetchall(), [
                (3, "Text", None, "butter", None, 123456 if source_version >= 5 else None, None),
                (12, "Study\n読書", "2026-12-31T23:59:45",
                 "sky" if source_version >= 4 else "butter",
                 "2026-12-20" if source_version >= 4 else None, None,
                 "2026-12-31" if source_version >= 6 else None),
            ])
            self.assertEqual(database.execute(
                "SELECT id, title, body, cover_color, content_format, collection_id, last_opened_order FROM notebooks ORDER BY id"
            ).fetchall(), [
                (7, "Notes", '<p>Saved body</p><img src="mydesk-image:' + 'a' * 32 + '">' if source_version >= 8
                 else "Saved body", "#123ABC" if source_version >= 7 else "#48776F",
                 "html" if source_version >= 8 else "plain", 5 if source_version >= 9 else None, 17 if source_version == 10 else None),
                (15, "Empty", "", "#48776F", "plain", None, None),
            ])
            groups = [(5, "Research")] if source_version >= 9 else []
            self.assertEqual(database.execute("SELECT * FROM notebook_collections").fetchall(), groups)
            images = [(7, "a" * 32, "image/png", b"preserved blob")] if source_version >= 8 else []
            self.assertEqual(database.execute("SELECT * FROM notebook_images").fetchall(), images)
            self.assertEqual(database.execute(
                "SELECT d.id, d.title, d.category, d.relative_path, d.pending_delete, c.name "
                "FROM documents d JOIN document_collections c ON c.id = d.collection_id"
            ).fetchall(), [(8, "PDF", "Class", "documents/a.pdf", 1, "Class")])
        rebuilt = ("CREATE TABLE notebooks ", 'INSERT INTO "notebooks" ', "CREATE TABLE documents ",
                   'INSERT INTO "documents" ', "CREATE TABLE document_collections ", 'INSERT INTO "document_collections" ')
        if source_version < 9:
            rebuilt += ("CREATE TABLE notebook_collections ",)
        if source_version < 8:
            rebuilt += ("CREATE TABLE notebook_images ",)
        if source_version < 6:
            rebuilt += ("CREATE TABLE memos ", 'INSERT INTO "memos" ')

        def preserved_data(dump: list[str]) -> list[str]:
            return [
                line for line in dump
                if not line.startswith(rebuilt) and "sqlite_sequence" not in line
            ]

        self.assertEqual(preserved_data(upgraded), preserved_data(original[1]))
        with closing(sqlite3.connect(self.database_path)) as database, database:
            database.execute("DELETE FROM memos WHERE id = 12")
            database.execute("DELETE FROM notebooks WHERE id = 15")
        initialize_storage(self.data_directory)
        initialize_storage(self.data_directory, allow_upgrade=True)
        self.assertEqual(list(self.data_directory.glob("mydesk-v*.sqlite3")), backups)
        self.assertEqual(storage.create_text_memo(self.database_path, "New"), 13 if source_version == 1 else 43)
        self.assertEqual(storage.create_notebook(self.database_path, "New"), 31 if source_version >= 3 else 16)

    def test_intended_date_failure_rolls_back_every_upgrade_path(self) -> None:
        self._check_rollback("_add_intended_date", range(1, 6))

    def test_cover_failure_rolls_back_every_upgrade_path(self) -> None:
        self._check_rollback("_add_cover_color", range(1, 7))

    def test_rich_text_failure_rolls_back_every_upgrade_path(self) -> None:
        self._check_rollback("_add_rich_text", range(1, 8))

    def test_collection_failure_rolls_back_every_upgrade_path(self) -> None:
        self._check_rollback("_add_collections", range(1, 9))

    def test_open_order_failure_rolls_back_every_upgrade_path(self) -> None:
        self._check_rollback("_add_open_order", range(1, 10))

    def test_document_collection_failure_rolls_back_every_upgrade_path(self) -> None:
        self._check_rollback("_add_document_collections", range(1, 11))

    def _check_rollback(self, step: str, versions: range) -> None:
        for version in versions:
            with self.subTest(version=version):
                self.data_directory = self.data_directory.parent / f"v{version}"
                self.database_path = self.data_directory / "mydesk.sqlite3"
                self._create_legacy_database(version)
                original = self._snapshot(self.database_path)

                def fail_after_metadata(connection):
                    add_metadata(connection)
                    raise sqlite3.OperationalError("Metadata migration failed")

                add_metadata = getattr(storage, step)
                with patch.object(storage, step, side_effect=fail_after_metadata):
                    with self.assertRaisesRegex(StorageError, "Metadata migration failed"):
                        initialize_storage(self.data_directory, allow_upgrade=True)
                self.assertEqual(self._snapshot(self.database_path), original)
                backup, = self.data_directory.glob(f"mydesk-v{version}-*.sqlite3")
                self.assertEqual(self._snapshot(backup), original)

    def test_failed_migration_rolls_back_schema_and_records(self) -> None:
        self._create_legacy_database(1)
        original = self._snapshot(self.database_path)
        migrate = storage._migrate_memos

        def fail_after_rebuild(connection: sqlite3.Connection) -> None:
            migrate(connection)
            raise sqlite3.OperationalError("Simulated migration failure")

        with patch.object(storage, "_migrate_memos", side_effect=fail_after_rebuild):
            with self.assertRaisesRegex(StorageError, "Simulated migration failure"):
                initialize_storage(self.data_directory, allow_upgrade=True)
        self.assertEqual(self._snapshot(self.database_path), original)
        backup = next(self.data_directory.glob("mydesk-v1-*.sqlite3"))
        self.assertEqual(self._snapshot(backup), original)

    def test_failure_in_second_v1_step_rolls_back_both_table_rebuilds(self) -> None:
        self._create_legacy_database(1)
        original = self._snapshot(self.database_path)
        migrate = storage._migrate_notebooks

        def fail_after_notebook_rebuild(connection: sqlite3.Connection) -> None:
            migrate(connection)
            for table in ("memos", "notebooks"):
                schema = connection.execute(
                    "SELECT sql FROM sqlite_schema WHERE name = ?", (table,)
                ).fetchone()[0]
                self.assertIn("AUTOINCREMENT", schema)
            raise sqlite3.OperationalError("Notebook migration failed")

        with patch.object(storage, "_migrate_notebooks", side_effect=fail_after_notebook_rebuild):
            with self.assertRaisesRegex(StorageError, "Notebook migration failed"):
                initialize_storage(self.data_directory, allow_upgrade=True)
        self.assertEqual(self._snapshot(self.database_path), original)
        backups = list(self.data_directory.glob("mydesk-v*.sqlite3"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(self._snapshot(backups[0]), original)

    def test_failed_backup_verification_blocks_migration(self) -> None:
        self._create_legacy_database(1)
        original = self._snapshot(self.database_path)
        with patch.object(storage, "_backup_database", side_effect=StorageError("Backup verification failed")):
            with self.assertRaisesRegex(StorageError, "Backup verification failed"):
                initialize_storage(self.data_directory, allow_upgrade=True)
        self.assertEqual(self._snapshot(self.database_path), original)
