import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from mydesk.memos import MemoView
from mydesk.__main__ import _confirm_upgrade
from mydesk.window import MainWindow
from mydesk.storage import (
    StorageError,
    create_schedule_memo,
    create_text_memo,
    delete_schedule_memo,
    initialize_storage,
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
        self.view.show_schedule()
        self.calendar = self.view.calendar
        self.old_day = QDate(2026, 12, 31)
        self.next_day = QDate(2027, 1, 1)
        self.calendar.setSelectedDate(self.old_day)
        self.buttons = {button.text(): button for button in self.view.findChildren(QPushButton)}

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
        window = MainWindow(self.database_path)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        window.show()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        view.show_schedule()
        view.calendar.setSelectedDate(self.old_day)
        view.schedule_list.setCurrentRow(0)
        self.app.processEvents()
        view.editor.insertPlainText(" draft")
        view.date_input.setText("2027-01-01")
        view.time_input.setText("10:45")
        view.time_input.setFocus()
        selected = view.schedule_list.currentItem()
        draft = view.editor.toPlainText()
        with patch.object(QMessageBox, "warning") as warning:
            for width, height in ((680, 450), (1200, 760), (680, 450), (900, 580)):
                window.resize(width, height)
                self.app.processEvents()
                self.assertEqual(view.calendar.selectedDate(), self.old_day)
                self.assertEqual((view.calendar.yearShown(), view.calendar.monthShown()), (2026, 12))
                self.assertEqual(view.calendar.dateTextFormat(self.old_day).fontWeight(), QFont.Weight.Bold)
                self.assertIs(view.schedule_list.currentItem(), selected)
                self.assertEqual(view.editor.toPlainText(), draft)
                self.assertTrue(view.editor.document().isModified())
                self.assertEqual(view.date_input.text(), "2027-01-01")
                self.assertEqual(view.time_input.text(), "10:45")
                self.assertTrue(view.time_input.hasFocus())
                self.assertEqual(view._scroll.horizontalScrollBar().maximum(), 0)
                self.assertEqual(view._scroll.verticalScrollBar().maximum() > 0, width == 680)
            warning.assert_not_called()

    def test_saving_moving_and_deleting_updates_marks_and_day_list(self) -> None:
        create_schedule_memo(self.database_path, "Early memo", datetime(2026, 12, 31, 9))
        self.view.refresh()
        self.assertTrue(self.is_marked(self.old_day))

        self.buttons["New event"].click()
        self.view.schedule_option.setChecked(True)
        self.assertEqual(self.view.date_input.text(), "2026-12-31")
        self.view.time_input.setText("10:30")
        self.view.editor.insertPlainText("Move this memo")
        self.buttons["Save"].click()
        self.assertEqual(self.view.schedule_list.count(), 2)
        self.assertEqual(self.view.schedule_list.item(0).text(), "09:00  Early memo")

        self.view.date_input.setText("2027-01-01")
        self.buttons["Save"].click()
        self.assertEqual(self.calendar.selectedDate(), self.next_day)
        self.assertTrue(self.is_marked(self.next_day))
        self.assertEqual(self.view.schedule_list.item(0).text(), "10:30  Move this memo")
        self.assertEqual(self.view.schedule_list.count(), 1)

        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.buttons["Delete"].click()
        self.assertTrue(self.is_marked(self.next_day))
        self.assertEqual(self.view.schedule_list.count(), 1)

        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.buttons["Delete"].click()
        self.assertFalse(self.is_marked(self.next_day))
        self.assertEqual(self.view.schedule_list.count(), 0)

        self.calendar.setSelectedDate(self.old_day)
        self.assertTrue(self.is_marked(self.old_day))
        self.assertEqual(self.view.schedule_list.count(), 1)
        self.assertEqual(self.view.schedule_list.item(0).text(), "09:00  Early memo")

    def test_canceling_calendar_change_preserves_a_time_only_draft(self) -> None:
        create_schedule_memo(self.database_path, "Early memo", datetime(2026, 12, 31, 9))
        self.view.refresh()
        self.view.schedule_list.setCurrentRow(0)
        self.app.processEvents()
        self.view.time_input.setText("11:15")

        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel) as prompt:
            self.calendar.setSelectedDate(self.next_day)
        prompt.assert_called_once()
        self.assertEqual(self.calendar.selectedDate(), self.old_day)
        self.assertEqual(self.view.time_input.text(), "11:15")
        self.assertEqual(self.view.editor.toPlainText(), "Early memo")
        self.assertEqual(self.view.schedule_list.currentRow(), 0)

        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
            self.calendar.setSelectedDate(self.next_day)
        self.assertEqual(self.calendar.selectedDate(), self.next_day)
        self.assertEqual(self.view.editor.toPlainText(), "")
        self.calendar.setSelectedDate(self.old_day)
        self.assertEqual(self.view.schedule_list.item(0).text(), "09:00  Early memo")

    def test_calendar_browsing_preserves_a_text_memo_draft(self) -> None:
        memo_id = create_text_memo(self.database_path, "Saved text")
        self.view.refresh()
        self.view.show_board()
        note = self.view.board.notes[0]
        self.assertEqual(note.memo.id, memo_id)
        draft = []

        def browse_calendar():
            dialog = self.app.activeModalWidget()
            dialog.editor.insertPlainText("Draft edit")
            self.calendar.setSelectedDate(self.next_day)
            draft.append((dialog.editor.document().isModified(), dialog.editor.body()))
            dialog.reject()

        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
            QTimer.singleShot(0, browse_calendar)
            note.click()
        self.assertTrue(draft[0][0])
        self.assertIn("Draft edit", draft[0][1])
        self.assertIs(self.view.board.notes[0], note)
        self.assertEqual(list_text_memos(self.database_path), [(memo_id, "Saved text")])

    def test_date_and_time_controls_reject_impossible_values(self) -> None:
        self.view.schedule_option.setChecked(True)
        self.view.editor.insertPlainText("Leap day")
        self.view.date_input.setText("2028-02-29")
        for value in ("25:00", "12:70", "9:00", ""):
            with self.subTest(time=value), patch.object(QMessageBox, "warning") as warning:
                self.view.time_input.setText(value)
                self.buttons["Save"].click()
                warning.assert_called_once()
                self.assertIn("valid time", warning.call_args.args[2])
                self.assertEqual(self.view.time_input.text(), value)
                self.assertEqual(self.view.editor.toPlainText(), "Leap day")
                self.assertEqual(list_schedule_memos(self.database_path, date(2028, 2, 29), date(2028, 2, 29)), [])
        self.view.time_input.setText("09:00")
        self.buttons["Save"].click()
        self.assertEqual(self.calendar.selectedDate(), QDate(2028, 2, 29))
        self.assertEqual(self.view.schedule_list.item(0).text(), "09:00  Leap day")

    def test_closing_with_focused_time_edit_prompts_and_preserves_draft(self) -> None:
        original = datetime(2026, 12, 31, 9, 30)
        create_schedule_memo(self.database_path, "Study", original)
        window = MainWindow(self.database_path)
        self.addCleanup(window.deleteLater)
        window.show()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        view.show_schedule()
        view.calendar.setSelectedDate(self.old_day)
        view.schedule_list.setCurrentRow(0)
        self.app.processEvents()
        view.time_input.setFocus()
        view.time_input.selectAll()
        QTest.keyClicks(view.time_input, "11:30")
        self.assertTrue(view.time_input.hasFocus())
        self.assertEqual(view.time_input.text(), "11:30")
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel) as prompt:
            self.assertFalse(window.close())
        prompt.assert_called_once()
        self.assertTrue(window.isVisible())
        self.assertEqual(view.time_input.text(), "11:30")
        self.assertEqual(view.editor.toPlainText(), "Study")
        rows = list_schedule_memos(self.database_path, original.date(), original.date())
        self.assertEqual(rows[0][2], original)
        window.hide()

    def test_invalid_input_blocks_save_and_keeps_draft_for_correction(self) -> None:
        original = datetime(2026, 2, 28, 9, 30)
        memo_id = create_schedule_memo(self.database_path, "Original", original)
        self.view.show()
        self.addCleanup(self.view.hide)
        self.view.calendar.setSelectedDate(QDate(2026, 2, 28))
        self.view.schedule_list.setCurrentRow(0)
        self.app.processEvents()
        self.view.editor.setPlainText("Draft")
        field = self.view.date_input
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, "2026-02-30")
        self.assertEqual(field.text(), "2026-02-30")
        with (
            patch.object(QMessageBox, "warning") as warning,
            patch("mydesk.memos.update_schedule_memo") as write,
        ):
            QTest.mouseClick(self.buttons["Save"], Qt.MouseButton.LeftButton)
        warning.assert_called_once()
        self.assertIn("valid date", warning.call_args.args[2])
        write.assert_not_called()
        self.assertEqual(field.text(), "2026-02-30")
        self.assertEqual(self.view.editor.toPlainText(), "Draft")
        rows = list_schedule_memos(self.database_path, original.date(), original.date())
        self.assertEqual(rows, [(memo_id, "Original", original)])
        field.setText("2028-02-29")
        self.buttons["Save"].click()
        self.assertEqual(self.view.schedule_list.item(0).text(), "09:30  Draft")

    def test_body_only_edit_preserves_seconds_and_picker_changes_the_date(self) -> None:
        original = datetime(2026, 12, 31, 9, 30, 45)
        memo_id = create_schedule_memo(self.database_path, "Study", original)
        self.view.refresh()
        self.view.schedule_list.setCurrentRow(0)
        self.app.processEvents()
        self.view.editor.setPlainText("Edited")
        self.buttons["Save"].click()
        rows = list_schedule_memos(self.database_path, original.date(), original.date())
        self.assertEqual(rows, [(memo_id, "Edited", original)])
        self.view.date_picker.clicked.emit(self.next_day)
        self.assertEqual(self.view.date_input.text(), "2027-01-01")
        self.assertTrue(self.view._has_unsaved_changes())
        self.assertEqual(self.calendar.selectedDate(), self.old_day)

    def test_stale_window_cannot_edit_or_delete_replacement(self) -> None:
        when = datetime(2026, 12, 31, 9)
        old = create_schedule_memo(self.database_path, "Study", when)
        self.view.refresh()
        self.view.schedule_list.setCurrentRow(0)
        self.app.processEvents()
        delete_schedule_memo(self.database_path, old)
        replacement = create_schedule_memo(self.database_path, "Study", when)
        self.view.editor.insertPlainText("Changed")
        with patch.object(QMessageBox, "warning") as warning:
            self.buttons["Save"].click()
            warning.assert_called_once()
            self.assertIn("no longer available", warning.call_args.args[2])
            self.assertIn("Changed", self.view.editor.toPlainText())
            warning.reset_mock()
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                self.buttons["Delete"].click()
            warning.assert_called_once()
            self.assertIn("no longer available", warning.call_args.args[2])
        self.assertNotEqual(replacement, old)
        rows = list_schedule_memos(self.database_path, when.date(), when.date())
        self.assertEqual(rows, [(replacement, "Study", when)])
