import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from mydesk import storage
from mydesk.sticky import PaperPeel
from mydesk.window import MainWindow


class MemoLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-bin-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = storage.initialize_storage(self.root)
        self.now = 1_800_000_000_000_000
        clock = patch("mydesk.storage._now_us", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def test_removed_memos_are_hidden_and_restored_without_metadata_changes(self) -> None:
        event = datetime(2026, 12, 29, 12, 30, 45)
        text = storage.create_text_memo(self.db, "First\n第二行", color="peach")
        scheduled = storage.create_schedule_memo(self.db, "Meeting", event, color="sky")
        original = storage.list_board_memos(self.db)
        storage.delete_text_memo(self.db, text)
        storage.delete_schedule_memo(self.db, scheduled)
        db = storage.initialize_storage(self.root)
        self.assertEqual(storage.memo_count(db), 0)
        self.assertEqual(storage.list_board_memos(db), [])
        self.assertEqual(storage.list_text_memos(db), [])
        self.assertEqual(storage.list_schedule_memos(db, event.date(), event.date()), [])
        self.assertEqual(storage.list_posting_dates(db, date.today(), date.today()), [])
        for entry in storage.list_removed_memos(db):
            self.assertEqual(entry.removed_at, self.now)
            self.assertEqual(entry.expires_at - datetime.fromtimestamp(self.now / 1e6, entry.expires_at.tzinfo),
                             timedelta(days=14))
            storage.restore_memo(db, entry)
        self.assertEqual(storage.list_board_memos(db), original)
        self.assertEqual(storage.list_removed_memos(db), [])

    def test_stale_actions_cannot_extend_retention_or_restore_a_later_removal(self) -> None:
        key = storage.create_text_memo(self.db, "Keep")
        storage.delete_text_memo(self.db, key)
        first, = storage.list_removed_memos(self.db)
        self.now += 1000
        with self.assertRaises(storage.StorageError):
            storage.delete_text_memo(self.db, key)
        with self.assertRaises(storage.StorageError):
            storage.update_text_memo(self.db, key, "Stale")
        self.assertEqual(storage.list_removed_memos(self.db), [first])
        storage.restore_memo(self.db, first)
        storage.delete_text_memo(self.db, key)
        second, = storage.list_removed_memos(self.db)
        self.assertNotEqual(second.removed_at, first.removed_at)
        with self.assertRaises(storage.StorageError):
            storage.restore_memo(self.db, first)
        self.assertEqual(storage.list_removed_memos(self.db), [second])

    def test_exact_deadline_and_purge_never_touch_active_memos(self) -> None:
        active = storage.create_text_memo(self.db, "Active")
        one = storage.create_text_memo(self.db, "Still restorable")
        two = storage.create_text_memo(self.db, "Expiring")
        three = storage.create_text_memo(self.db, "Expiring too")
        for key in (one, two, three):
            storage.delete_text_memo(self.db, key)
        entries = {item.memo.id: item for item in storage.list_removed_memos(self.db)}
        self.now += storage.RETENTION_US - 1
        self.assertEqual(storage.purge_expired_memos(self.db), 0)
        storage.restore_memo(self.db, entries[one])
        self.now += 1
        self.assertEqual(storage.list_removed_memos(self.db), [])
        with self.assertRaises(storage.StorageError):
            storage.restore_memo(self.db, entries[two])
        self.assertEqual(storage.purge_expired_memos(self.db), 0)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT id FROM memos ORDER BY id").fetchall(), [(active,), (one,)])

    def open_window(self) -> MainWindow:
        self.app = QApplication.instance() or QApplication(["bin-tests", "-platform", "offscreen"])
        window = MainWindow(self.db)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.show()
        self.app.processEvents()
        return window

    def test_startup_and_periodic_expiry(self) -> None:
        key = storage.create_text_memo(self.db, "Expired while closed")
        storage.delete_text_memo(self.db, key)
        self.now += storage.RETENTION_US
        window = self.open_window()
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM memos").fetchone(), (0,))
        key = storage.create_text_memo(self.db, "Expired while open")
        storage.delete_text_memo(self.db, key)
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        view.bin_button.click()
        self.assertEqual(len(view.bin.entries), 1)
        self.now += storage.RETENTION_US
        view.expiry_timer.timeout.emit()
        self.assertEqual(view.bin.entries, [])
        self.assertTrue(view.bin.empty.isVisible())
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM memos").fetchone(), (0,))

    def test_failed_removal_never_animates(self) -> None:
        key = storage.create_text_memo(self.db, "Original")
        window = self.open_window()
        corner = window.desk.memo_corner
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("""CREATE TRIGGER fail_removal BEFORE UPDATE OF removed_at ON memos
                            BEGIN SELECT RAISE(ABORT, 'Write failed'); END""")
        with patch.object(QMessageBox, "warning") as warning:
            corner.notes[0].tear_button.click()
            warning.assert_called_once()
        self.assertEqual(corner.findChildren(PaperPeel), [])
        self.assertTrue(corner.notes[0].isVisible())
        self.assertEqual(storage.list_text_memos(self.db), [(key, "Original")])
        self.assertEqual(storage.list_removed_memos(self.db), [])

    def test_tear_off_and_restore_update_both_calendars_and_allow_navigation(self) -> None:
        event = datetime(2026, 12, 29, 14, 30)
        key = storage.create_schedule_memo(self.db, "Room 204", event, color="sage")
        window = self.open_window()
        corner = window.desk.memo_corner
        view = window.memo_view
        window.navigation_buttons.button(1).click()
        view.show_schedule()
        day = QDate(2026, 12, 29)
        view.calendar.setSelectedDate(day)
        self.assertEqual(view.calendar.dateTextFormat(day).fontWeight(), QFont.Weight.Bold)
        window.navigation_buttons.button(0).click()
        corner.notes[0].tear_button.click()
        self.assertEqual(corner.notes, [])
        self.assertIn("14 days", corner.notice.text())
        peel, = corner.findChildren(PaperPeel)
        self.assertTrue(peel.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        window.navigation_buttons.button(1).click()
        self.assertIs(window.pages.currentWidget(), view)
        self.assertEqual(view.board.notes, [])
        self.assertEqual(view.schedule_list.count(), 0)
        self.assertNotEqual(view.calendar.dateTextFormat(day).fontWeight(), QFont.Weight.Bold)
        view.board.calendar.setSelectedDate(QDate.currentDate())
        view.board._mark_dates()
        self.assertNotEqual(view.board.calendar.dateTextFormat(QDate.currentDate()).fontWeight(), QFont.Weight.Bold)
        view.bin_button.click()
        self.assertEqual(view.bin.entries[0].memo.id, key)
        restore, = [button for button in view.bin.findChildren(QPushButton) if button.text() == "Restore"]
        restore.click()
        self.assertEqual(view.bin.entries, [])
        self.assertEqual(view.schedule_list.count(), 1)
        self.assertEqual(view.calendar.dateTextFormat(day).fontWeight(), QFont.Weight.Bold)
        view.board_button.click()
        self.assertEqual(view.board.notes[0].memo.color, "sage")
        view.board.notes[0].tear_button.click()
        self.assertEqual(view.board.notes, [])
        QTest.qWait(360)
        self.assertEqual(view.board.findChildren(PaperPeel), [])
        self.assertEqual(corner.findChildren(PaperPeel), [])
