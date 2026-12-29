import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QDate, QPoint, Qt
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
        self.assertEqual(storage.list_intended_dates(db, date.min, date.max), [])
        self.assertEqual(storage.list_board_memos(db, intended_on=event.date()), [])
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

    def test_bin_preserves_filter_calendar_scroll_and_focus(self) -> None:
        for number in range(18):
            storage.create_text_memo(self.db, f"Memo {number}")
        key = storage.create_text_memo(self.db, "Removed")
        storage.delete_text_memo(self.db, key)
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        board = view.board
        board.filter_buttons["Today"].click()
        QTest.qWait(80)
        bar = board.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(100)
        previous = (board.intended_on, board.calendar.selectedDate(), bar.value())
        view.bin_button.setFocus()
        QTest.keyClick(view.bin_button, Qt.Key.Key_Space)
        self.assertIs(view.overlay, view.bin)
        self.assertTrue(view.bin.close_button.hasFocus())
        QTest.keyClick(view.bin.close_button, Qt.Key.Key_Escape)
        self.assertIsNone(view.overlay)
        self.assertTrue(view.bin_button.hasFocus())
        self.assertEqual((board.intended_on, board.calendar.selectedDate(), bar.value()), previous)
        view.bin_button.click()
        view.bin._restore(view.bin.entries[0])
        view.bin.close_button.click()
        self.app.processEvents()
        self.assertEqual((board.intended_on, board.calendar.selectedDate(), bar.value()), previous)
        self.assertEqual(board.notes[0].memo.id, key)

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

    def test_tear_off_and_restore_update_calendar_and_allow_navigation(self) -> None:
        event = datetime.combine(date.today(), time(14, 30))
        key = storage.create_schedule_memo(self.db, "Room 204", event, color="sage")
        window = self.open_window()
        corner = window.desk.memo_corner
        view = window.memo_view
        window.navigation_buttons.button(1).click()
        day = QDate(event.year, event.month, event.day)
        view.board.calendar.setSelectedDate(day)
        view.board._pick_date(day)
        self.assertEqual(view.board.calendar.dateTextFormat(day).fontWeight(), QFont.Weight.Bold)
        window.navigation_buttons.button(0).click()
        corner.notes[0].tear_button.click()
        self.assertEqual(corner.notes, [])
        self.assertIn("14 days", corner.notice.text())
        peel, = corner.findChildren(PaperPeel)
        self.assertTrue(peel.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        window.navigation_buttons.button(1).click()
        self.assertIs(window.pages.currentWidget(), view)
        self.assertEqual(view.board.notes, [])
        self.assertNotEqual(view.board.calendar.dateTextFormat(day).fontWeight(), QFont.Weight.Bold)
        view.board.calendar.setSelectedDate(QDate.currentDate())
        view.board.date_button.mark_dates()
        self.assertNotEqual(view.board.calendar.dateTextFormat(QDate.currentDate()).fontWeight(), QFont.Weight.Bold)
        view.bin_button.click()
        self.assertEqual(view.bin.entries[0].memo.id, key)
        restore, = [button for button in view.bin.findChildren(QPushButton) if button.text() == "Restore"]
        restore.click()
        self.assertEqual(view.bin.entries, [])
        self.assertEqual(len(view.board.notes), 1)
        view.board.calendar.setSelectedDate(day)
        self.assertEqual(view.board.calendar.dateTextFormat(day).fontWeight(), QFont.Weight.Bold)
        view.bin.close_button.click()
        self.assertEqual(view.board.notes[0].memo.color, "sage")
        self.assertEqual(view.board.notes[0].memo.scheduled_at, event)
        view.board.notes[0].tear_button.click()
        self.assertEqual(view.board.notes, [])
        QTest.qWait(360)
        self.assertEqual(view.board.findChildren(PaperPeel), [])
        self.assertEqual(corner.findChildren(PaperPeel), [])

    def test_hover_lifts_the_corner_and_leaving_restores_it(self) -> None:
        storage.create_text_memo(self.db, "Hover")
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        board = window.memo_view.board
        note = board.notes[0]
        button = board.create_button
        QTest.mouseMove(window.windowHandle(), button.mapTo(window, button.rect().center()))
        QTest.qWait(30)
        resting = note.grab().toImage()
        QTest.mouseMove(window.windowHandle(), note.mapTo(window, note.rect().center()))
        QTest.qWait(30)
        self.assertTrue(note.underMouse())
        self.assertNotEqual(note.grab().toImage(), resting)
        QTest.mouseMove(window.windowHandle(), button.mapTo(window, button.rect().center()))
        QTest.qWait(30)
        self.assertEqual(note.grab().toImage(), resting)

    def test_paper_corner_has_separate_keyboard_and_mouse_actions(self) -> None:
        first = storage.create_text_memo(self.db, "First")
        second = storage.create_text_memo(self.db, "Second")
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        board = window.memo_view.board
        note = board.notes[0]
        corner = note.tear_button
        self.assertEqual(corner.text(), "")
        self.assertTrue(corner.accessibleName())
        self.assertIn("14 days", corner.toolTip())
        self.assertIs(note.childAt(corner.geometry().center()), corner)
        with patch.object(board, "open_memo") as edit:
            QTest.mouseClick(note, Qt.MouseButton.LeftButton, pos=note.rect().center())
            edit.assert_called_once_with(note.memo)
            edit.reset_mock()
            QTest.mousePress(corner, Qt.MouseButton.LeftButton)
            QTest.mouseRelease(corner, Qt.MouseButton.LeftButton, pos=QPoint(-1, -1))
            self.assertEqual(len(board.notes), 2)
            QTest.mouseClick(corner, Qt.MouseButton.LeftButton)
            self.assertEqual([item.memo.id for item in board.notes], [first])
            board.notes[0].tear_button.click()
            self.assertEqual(len(board.notes), 1)
            edit.assert_not_called()
        QTest.qWait(360)
        remaining = board.notes[0]
        remaining.setFocus()
        QTest.keyClick(remaining, Qt.Key.Key_Tab)
        self.assertTrue(remaining.tear_button.hasFocus())
        QTest.keyClick(remaining.tear_button, Qt.Key.Key_Space)
        self.assertEqual(board.notes, [])
        self.assertEqual({entry.memo.id for entry in storage.list_removed_memos(self.db)}, {first, second})
