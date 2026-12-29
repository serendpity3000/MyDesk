import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from mydesk.memo_board import MemoDialog
from mydesk.memos import MemoView
from mydesk.__main__ import _confirm_upgrade
from mydesk.window import MainWindow
from mydesk.storage import (
    StorageError,
    create_schedule_memo,
    create_text_memo,
    delete_schedule_memo,
    initialize_storage,
    list_board_memos,
    list_schedule_memos,
    list_text_memos,
    update_schedule_memo,
)


class ScheduleMemoTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-schedule-")
        self.addCleanup(scratch.cleanup)
        self.data_directory = Path(scratch.name) / "Schedule data"
        self.database_path = initialize_storage(self.data_directory)

    def test_schedule_memo_crud_across_reopens(self) -> None:
        original = datetime(2026, 12, 31, 23, 59)
        moved = datetime(2027, 1, 1, 0, 0)
        memo_id = create_schedule_memo(self.database_path, "Study notes", original)
        other_id = create_schedule_memo(self.database_path, "Same day", original)

        update_schedule_memo(self.database_path, memo_id, "Study notes, updated", moved)
        reopened = initialize_storage(self.data_directory)
        self.assertEqual(
            list_schedule_memos(reopened, original.date(), original.date()),
            [(other_id, "Same day", original)],
        )
        self.assertEqual(
            list_schedule_memos(reopened, moved.date(), moved.date()),
            [(memo_id, "Study notes, updated", moved)],
        )

        delete_schedule_memo(reopened, memo_id)
        self.assertEqual(
            list_schedule_memos(initialize_storage(self.data_directory), moved.date(), moved.date()), []
        )
        self.assertEqual(len(list_schedule_memos(reopened, original.date(), original.date())), 1)

    def test_local_time_uses_a_consistent_seconds_format(self) -> None:
        scheduled_at = datetime(2026, 3, 4, 6, 5, 3, 812000)
        memo_id = create_schedule_memo(self.database_path, "Original", scheduled_at)
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute("SELECT scheduled_at FROM memos WHERE id = ?", (memo_id,)).fetchone(),
                ("2026-03-04T06:05:03",),
            )
        update_schedule_memo(self.database_path, memo_id, "Changed", datetime(2026, 3, 4, 10, 0))
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute("SELECT scheduled_at FROM memos WHERE id = ?", (memo_id,)).fetchone(),
                ("2026-03-04T10:00:00",),
            )

    def test_date_ranges_include_midnight_and_the_last_second_of_leap_day(self) -> None:
        before = datetime(2028, 1, 31, 23, 59, 59)
        start = datetime(2028, 2, 1, 0, 0)
        early = datetime(2028, 2, 29, 9, 5)
        end = datetime(2028, 2, 29, 23, 59, 59)
        after = datetime(2028, 3, 1, 0, 0)
        for timestamp in (before, end, after, early, start, early):
            create_schedule_memo(self.database_path, "Memo", timestamp)

        february = list_schedule_memos(self.database_path, start.date(), end.date())
        self.assertEqual([record[2] for record in february], [start, early, early, end])
        self.assertLess(february[1][0], february[2][0])
        leap_day = list_schedule_memos(self.database_path, end.date(), end.date())
        self.assertEqual([record[2] for record in leap_day], [early, early, end])
        self.assertEqual(list_schedule_memos(self.database_path, date(2028, 2, 2), date(2028, 2, 2)), [])

    def test_invalid_input_does_not_replace_a_saved_schedule(self) -> None:
        local = datetime(2026, 12, 28, 14, 0)
        memo_id = create_schedule_memo(self.database_path, "Saved", local)
        invalid_values = (
            (" \n", local),
            ("Changed", None),
            ("Changed", local.replace(tzinfo=timezone.utc)),
        )
        for body, scheduled_at in invalid_values:
            with self.subTest(body=body, scheduled_at=scheduled_at):
                with self.assertRaises(ValueError):
                    create_schedule_memo(self.database_path, body, scheduled_at)
                with self.assertRaises(ValueError):
                    update_schedule_memo(self.database_path, memo_id, body, scheduled_at)
        self.assertEqual(
            list_schedule_memos(self.database_path, local.date(), local.date()), [(memo_id, "Saved", local)]
        )

    def test_schedule_operations_preserve_text_memos_and_report_missing_rows(self) -> None:
        local = datetime(2026, 12, 28, 14, 0)
        text_id = create_text_memo(self.database_path, "Plain text")
        schedule_id = create_schedule_memo(self.database_path, "Scheduled", local)

        for memo_id in (text_id, schedule_id + 1):
            with self.subTest(memo_id=memo_id):
                with self.assertRaisesRegex(StorageError, "no longer available"):
                    update_schedule_memo(self.database_path, memo_id, "Changed", local)
                with self.assertRaisesRegex(StorageError, "no longer available"):
                    delete_schedule_memo(self.database_path, memo_id)

        self.assertEqual(list_text_memos(self.database_path), [(text_id, "Plain text")])
        self.assertEqual(
            list_schedule_memos(self.database_path, local.date(), local.date()),
            [(schedule_id, "Scheduled", local)],
        )


class ScheduleCalendarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["schedule-tests", "-platform", "offscreen"])

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-calendar-")
        self.addCleanup(scratch.cleanup)
        self.database_path = initialize_storage(Path(scratch.name) / "Calendar data")
        self.view = MemoView(self.database_path)
        self.addCleanup(self.view.deleteLater)
        self.board = self.view.board
        self.calendar = self.board.calendar
        self.old_day = QDate(2026, 12, 31)
        self.next_day = QDate(2027, 1, 1)
        self.calendar.setSelectedDate(self.old_day)
        self.view.show()
        self.addCleanup(self.view.hide)

    def dialog(self, memo=None) -> MemoDialog:
        dialog = MemoDialog(self.board, self.database_path, memo)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.hide)
        dialog.show()
        self.app.processEvents()
        return dialog

    def is_marked(self, day: QDate) -> bool:
        return self.calendar.dateTextFormat(day).fontWeight() == QFont.Weight.Bold

    def test_upgrade_requires_confirmation_and_closed_windows(self) -> None:
        with (
            patch("mydesk.__main__._other_mydesk_window_open", return_value=False),
            patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel),
        ):
            self.assertFalse(_confirm_upgrade())
        with (
            patch("mydesk.__main__._other_mydesk_window_open", side_effect=[False, True]),
            patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
        ):
            with self.assertRaisesRegex(StorageError, "Close the other MyDesk window"):
                _confirm_upgrade()

    def test_resizing_preserves_schedule_selection_and_unsaved_fields(self) -> None:
        create_schedule_memo(self.database_path, "Lab", datetime(2026, 12, 31, 9))
        self.board._pick_date(self.old_day)
        selected = self.board.notes[0]
        dialog = self.dialog(selected.memo)
        dialog.editor.insertPlainText(" draft")
        dialog.date_input.setText("2027-01-01")
        dialog.time_input.setText("10:45")
        dialog.time_input.setFocus()
        draft = dialog.editor.body()
        with patch.object(QMessageBox, "warning") as warning:
            for width, height in ((680, 450), (1200, 760), (680, 450), (900, 580)):
                self.view.resize(width, height)
                dialog.resize(width, height)
                self.app.processEvents()
                self.assertEqual(self.calendar.selectedDate(), self.old_day)
                self.assertTrue(self.is_marked(self.old_day))
                self.assertIs(self.board.notes[0], selected)
                self.assertEqual(dialog.editor.body(), draft)
                self.assertTrue(dialog.editor.document().isModified())
                self.assertEqual(dialog.date_input.text(), "2027-01-01")
                self.assertEqual(dialog.time_input.text(), "10:45")
                self.assertTrue(dialog.time_input.hasFocus())
                self.assertEqual(self.board.scroll.horizontalScrollBar().maximum(), 0)
            warning.assert_not_called()

    def test_saving_moving_and_deleting_updates_marks_and_day_list(self) -> None:
        create_schedule_memo(self.database_path, "Early memo", datetime(2026, 12, 31, 9))
        self.board._pick_date(self.old_day)
        self.assertTrue(self.is_marked(self.old_day))
        dialog = self.dialog()
        dialog.schedule.setChecked(True)
        dialog.date_picker.calendar.clicked.emit(self.old_day)
        dialog.time_input.setText("10:30")
        dialog.editor.insertPlainText("Move this memo")
        dialog.submit.click()
        self.board.refresh()
        self.assertEqual(len(self.board.notes), 2)
        self.assertEqual({n.memo.body for n in self.board.notes}, {"Early memo", "Move this memo"})
        moving = next(n.memo for n in self.board.notes if n.memo.body == "Move this memo")
        dialog = self.dialog(moving)
        dialog.date_input.setText("2027-01-01")
        dialog.submit.click()
        self.calendar.setSelectedDate(self.next_day)
        self.board._pick_date(self.next_day)
        self.assertTrue(self.is_marked(self.next_day))
        self.assertEqual(len(self.board.notes), 1)
        self.assertEqual(self.board.notes[0].memo.scheduled_at, datetime(2027, 1, 1, 10, 30))
        dialog = self.dialog(self.board.notes[0].memo)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            dialog._delete()
        self.assertTrue(dialog.isVisible())
        self.assertTrue(self.is_marked(self.next_day))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            dialog._delete()
        self.board.refresh()
        self.assertFalse(self.is_marked(self.next_day))
        self.assertEqual(self.board.notes, [])
        self.calendar.setSelectedDate(self.old_day)
        self.board._pick_date(self.old_day)
        self.assertTrue(self.is_marked(self.old_day))
        self.assertEqual(len(self.board.notes), 1)
        self.assertEqual(self.board.notes[0].memo.body, "Early memo")

    def test_calendar_change_and_cancel_preserve_a_time_only_draft(self) -> None:
        original = datetime(2026, 12, 31, 9)
        create_schedule_memo(self.database_path, "Early memo", original)
        self.board._pick_date(self.old_day)
        dialog = self.dialog(self.board.notes[0].memo)
        dialog.time_input.setText("11:15")
        dialog.date_picker.calendar.clicked.emit(self.next_day)
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel) as prompt:
            dialog.reject()
        prompt.assert_called_once()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.date_input.text(), "2027-01-01")
        self.assertEqual(dialog.time_input.text(), "11:15")
        self.assertEqual(dialog.editor.body(), "Early memo")
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
            dialog.reject()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(list_board_memos(self.database_path)[0].scheduled_at, original)

    def test_calendar_browsing_preserves_a_text_memo_draft(self) -> None:
        create_text_memo(self.database_path, "Saved text")
        self.board.refresh()
        note = self.board.notes[0]
        dialog = self.dialog(note.memo)
        dialog.editor.insertPlainText("Draft edit")
        dialog.date_picker.calendar.setSelectedDate(self.next_day)
        self.assertTrue(dialog.editor.document().isModified())
        self.assertIn("Draft edit", dialog.editor.body())
        self.assertIs(self.board.notes[0], note)
        self.assertEqual(dialog.date_input.text(), note.memo.intended_date.isoformat())

    def test_date_and_time_controls_reject_impossible_values(self) -> None:
        dialog = self.dialog()
        dialog.schedule.setChecked(True)
        dialog.editor.insertPlainText("Leap day")
        dialog.date_input.setText("2028-02-29")
        for value in ("25:00", "12:70", "9:00", ""):
            with self.subTest(time=value), patch.object(QMessageBox, "warning") as warning:
                dialog.time_input.setText(value)
                dialog.submit.click()
                warning.assert_called_once()
                self.assertIn("valid time", warning.call_args.args[2])
                self.assertEqual(dialog.time_input.text(), value)
                self.assertEqual(dialog.editor.body(), "Leap day")
                self.assertEqual(list_board_memos(self.database_path), [])
        dialog.time_input.setText("09:00")
        dialog.submit.click()
        self.assertEqual(list_board_memos(self.database_path)[0].scheduled_at, datetime(2028, 2, 29, 9))

    def test_closing_with_focused_time_edit_prompts_and_preserves_draft(self) -> None:
        original = datetime(2026, 12, 31, 9, 30)
        create_schedule_memo(self.database_path, "Study", original)
        self.view.hide()
        window = MainWindow(self.database_path)
        self.addCleanup(window.deleteLater)
        window.show()
        self.app.processEvents()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        view.board._pick_date(self.old_day)
        view.board.notes[0].click()
        dialog = view.overlay
        window.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(window, 1000))
        dialog.time_input.setFocus()
        dialog.time_input.selectAll()
        QTest.keyClicks(dialog.time_input, "11:30")
        self.assertTrue(dialog.time_input.hasFocus())
        self.assertEqual(dialog.time_input.text(), "11:30")
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel) as prompt:
            self.assertFalse(window.close())
        prompt.assert_called_once()
        self.assertTrue(window.isVisible())
        self.assertEqual(dialog.time_input.text(), "11:30")
        self.assertEqual(dialog.editor.body(), "Study")
        rows = list_schedule_memos(self.database_path, original.date(), original.date())
        self.assertEqual(rows[0][2], original)
        window.hide()

    def test_invalid_input_blocks_save_and_keeps_draft_for_correction(self) -> None:
        original = datetime(2026, 2, 28, 9, 30)
        memo_id = create_schedule_memo(self.database_path, "Original", original)
        dialog = self.dialog(list_board_memos(self.database_path)[0])
        dialog.editor.setPlainText("Draft")
        field = dialog.date_input
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, "2026-02-30")
        self.assertEqual(field.text(), "2026-02-30")
        with (
            patch.object(QMessageBox, "warning") as warning,
            patch("mydesk.memo_board.edit_board_memo") as write,
        ):
            QTest.mouseClick(dialog.submit, Qt.MouseButton.LeftButton)
        warning.assert_called_once()
        self.assertIn("valid date", warning.call_args.args[2])
        write.assert_not_called()
        self.assertEqual(field.text(), "2026-02-30")
        self.assertEqual(dialog.editor.body(), "Draft")
        rows = list_schedule_memos(self.database_path, original.date(), original.date())
        self.assertEqual(rows, [(memo_id, "Original", original)])
        field.setText("2028-02-29")
        dialog.submit.click()
        self.assertEqual(list_board_memos(self.database_path)[0].scheduled_at, datetime(2028, 2, 29, 9, 30))

    def test_body_only_edit_preserves_seconds_and_picker_changes_the_date(self) -> None:
        original = datetime(2026, 12, 31, 9, 30, 45)
        memo_id = create_schedule_memo(self.database_path, "Study", original, color="sky")
        before = list_board_memos(self.database_path)[0]
        dialog = self.dialog(before)
        dialog.editor.setPlainText("Edited")
        dialog.submit.click()
        rows = list_schedule_memos(self.database_path, original.date(), original.date())
        self.assertEqual(rows, [(memo_id, "Edited", original)])
        dialog = self.dialog(list_board_memos(self.database_path)[0])
        dialog.date_picker.calendar.clicked.emit(self.next_day)
        self.assertEqual(dialog.date_input.text(), "2027-01-01")
        dialog.submit.click()
        moved = list_board_memos(initialize_storage(self.database_path.parent))[0]
        self.assertEqual(moved.scheduled_at, datetime(2027, 1, 1, 9, 30, 45))
        self.assertEqual((moved.posted_on, moved.color), (before.posted_on, "sky"))
        dialog = self.dialog(moved)
        dialog.schedule.setChecked(False)
        dialog.submit.click()
        cleared = list_board_memos(self.database_path)[0]
        self.assertIsNone(cleared.scheduled_at)
        self.assertEqual(cleared.intended_date, date(2027, 1, 1))
        dialog = self.dialog(cleared)
        dialog.schedule.setChecked(True)
        dialog.time_input.setText("00:00")
        dialog.submit.click()
        self.assertEqual(list_board_memos(self.database_path)[0].scheduled_at, datetime(2027, 1, 1))

    def test_stale_window_cannot_edit_or_delete_replacement(self) -> None:
        when = datetime(2026, 12, 31, 9)
        old = create_schedule_memo(self.database_path, "Study", when)
        dialog = self.dialog(list_board_memos(self.database_path)[0])
        delete_schedule_memo(self.database_path, old)
        replacement = create_schedule_memo(self.database_path, "Study", when)
        dialog.editor.insertPlainText("Changed")
        with patch.object(QMessageBox, "warning") as warning:
            dialog.submit.click()
            warning.assert_called_once()
            self.assertIn("no longer available", warning.call_args.args[2])
            self.assertIn("Changed", dialog.editor.body())
            warning.reset_mock()
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                dialog._delete()
            warning.assert_called_once()
            self.assertIn("no longer available", warning.call_args.args[2])
        self.assertNotEqual(replacement, old)
        rows = list_schedule_memos(self.database_path, when.date(), when.date())
        self.assertEqual(rows, [(replacement, "Study", when)])
