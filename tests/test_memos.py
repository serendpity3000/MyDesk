import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from mydesk.storage import (
    StorageError,
    create_text_memo,
    delete_text_memo,
    initialize_storage,
    list_text_memos,
    update_text_memo,
)


class TextMemoTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-memos-")
        self.addCleanup(scratch.cleanup)
        self.data_directory = Path(scratch.name) / "Local data & library"
        self.database_path = initialize_storage(self.data_directory)

    def test_create_read_edit_and_delete_across_reopens(self) -> None:
        original = "  Start here\nFinish the second chapter: 読む.  "
        first_memo_id = create_text_memo(self.database_path, original)
        second_memo_id = create_text_memo(self.database_path, original)
        self.assertNotEqual(first_memo_id, second_memo_id)
        self.assertEqual(
            list_text_memos(self.database_path),
            [(second_memo_id, original), (first_memo_id, original)],
        )

        updated = "Updated memo\nwith two lines"
        update_text_memo(self.database_path, first_memo_id, updated)
        reopened = initialize_storage(self.data_directory)
        self.assertEqual(
            list_text_memos(reopened), [(second_memo_id, original), (first_memo_id, updated)]
        )

        delete_text_memo(reopened, first_memo_id)
        self.assertEqual(
            list_text_memos(initialize_storage(self.data_directory)), [(second_memo_id, original)]
        )

    def test_blank_create_and_update_are_rejected(self) -> None:
        memo_id = create_text_memo(self.database_path, "Saved before invalid edit")
        for body in ("", " \t\n", "\u3000"):
            with self.subTest(body=body):
                with self.assertRaisesRegex(ValueError, "Enter some memo text"):
                    create_text_memo(self.database_path, body)
                with self.assertRaisesRegex(ValueError, "Enter some memo text"):
                    update_text_memo(self.database_path, memo_id, body)
        self.assertEqual(
            list_text_memos(self.database_path), [(memo_id, "Saved before invalid edit")]
        )

    def test_scheduled_rows_are_excluded_from_text_memo_operations(self) -> None:
        scheduled_at = "2026-12-28T14:00:00"
        with closing(sqlite3.connect(self.database_path)) as connection, connection:
            scheduled = connection.execute(
                "INSERT INTO memos (body, scheduled_at) VALUES (?, ?)", ("Lab meeting", scheduled_at)
            )
            scheduled_id = scheduled.lastrowid

        self.assertEqual(list_text_memos(self.database_path), [])
        with self.assertRaisesRegex(StorageError, "no longer available"):
            update_text_memo(self.database_path, scheduled_id, "Changed")
        with self.assertRaisesRegex(StorageError, "no longer available"):
            delete_text_memo(self.database_path, scheduled_id)

        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute("SELECT id, body, scheduled_at FROM memos").fetchall(),
                [(scheduled_id, "Lab meeting", scheduled_at)],
            )

    def test_editing_or_deleting_a_missing_memo_reports_an_error(self) -> None:
        with self.assertRaisesRegex(StorageError, "no longer available"):
            update_text_memo(self.database_path, 1, "Changed")
        with self.assertRaisesRegex(StorageError, "no longer available"):
            delete_text_memo(self.database_path, 1)
        self.assertEqual(list_text_memos(self.database_path), [])

    def test_missing_database_is_reported_without_creating_it(self) -> None:
        missing_path = self.data_directory / "missing.sqlite3"
        with self.assertRaisesRegex(StorageError, "could not access the memo database"):
            create_text_memo(missing_path, "Unsaved")
        self.assertFalse(missing_path.exists())

    def test_stale_text_id_cannot_change_or_delete_identical_replacement(self) -> None:
        stale_id = create_text_memo(self.database_path, "Original")
        delete_text_memo(self.database_path, stale_id)
        replacement = create_text_memo(self.database_path, "Original")
        self.assertNotEqual(replacement, stale_id)
        with self.assertRaisesRegex(StorageError, "no longer available"):
            update_text_memo(self.database_path, stale_id, "Stale edit")
        with self.assertRaisesRegex(StorageError, "no longer available"):
            delete_text_memo(self.database_path, stale_id)
        self.assertEqual(list_text_memos(self.database_path), [(replacement, "Original")])
