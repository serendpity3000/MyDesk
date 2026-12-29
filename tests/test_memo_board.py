import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QDate, QMimeData, Qt
from PySide6.QtGui import QFont, QFontMetrics, QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from mydesk.memo_board import MemoDialog
from mydesk.sticky import StickyEditor, paper_lines
from mydesk.storage import (
    StorageError, create_schedule_memo, create_text_memo, initialize_storage, list_board_memos,
    delete_text_memo, list_posting_dates, list_schedule_memos, update_schedule_memo, update_text_memo,
)
from mydesk.window import MainWindow


class MemoBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["memo-board", "-platform", "offscreen"])

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-board-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = initialize_storage(self.root)

    def open_window(self) -> MainWindow:
        window = MainWindow(self.db)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.hide)
        window.show()
        self.app.processEvents()
        return window

    def test_posting_date_and_color_survive_edits_and_reopen(self) -> None:
        posted = date(2026, 12, 28)
        event = datetime(2027, 1, 3, 9, 30, 45)
        with patch("mydesk.storage.date") as clock:
            clock.today.return_value = posted
            text = create_text_memo(self.db, "Review", color="sage")
            scheduled = create_schedule_memo(self.db, "Lab", event, color="sky")
        update_text_memo(self.db, text, "Read", color="peach")
        moved = datetime(2027, 1, 4, 10)
        update_schedule_memo(self.db, scheduled, "Lab", moved)
        db = initialize_storage(self.root)
        first, second = list_board_memos(db, posted_on=posted)
        self.assertEqual((first.id, first.color, first.scheduled_at), (scheduled, "sky", moved))
        self.assertEqual((second.id, second.color, second.body), (text, "peach", "Read"))
        self.assertEqual(list_board_memos(db, posted_on=moved.date()), [])
        self.assertEqual(list_posting_dates(db, posted, moved.date()), [posted])
        self.assertEqual(list_schedule_memos(db, moved.date(), moved.date()), [(scheduled, "Lab", moved)])
        with self.assertRaises(ValueError):
            update_text_memo(db, text, "Wrong", color="unknown")
        self.assertEqual(list_board_memos(db, posted_on=posted), [first, second])

    def test_legacy_memo_opens_in_full_editor_and_remains_undated(self) -> None:
        body = "原始内容\n" + "A" * 350 + "\nLast line"
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("INSERT INTO memos (body) VALUES (?)", (body,))
        memo, = list_board_memos(self.db, undated=True)
        dialog = MemoDialog(None, self.db, memo)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.legacy)
        self.assertEqual(dialog.editor.body(), body)
        dialog.editor.moveCursor(dialog.editor.textCursor().MoveOperation.End)
        dialog.editor.insertPlainText("!")
        dialog.submit.click()
        saved, = list_board_memos(initialize_storage(self.root), undated=True)
        self.assertEqual(saved.body, body + "!")
        self.assertIsNone(saved.posted_on)

    def test_graphemes_explicit_breaks_and_exact_limit(self) -> None:
        metrics = QFontMetrics(QFont("Segoe UI", 12))
        def lines(text, width=10000):
            return paper_lines(text, metrics, width)

        self.assertEqual([line.text for line in lines("中" * 40 + "a")], ["中" * 40, "a"])
        self.assertEqual([line.text for line in lines("a" * 39 + "e\u0301😀")], ["a" * 39 + "e\u0301", "😀"])
        self.assertEqual([line.text for line in lines("x" * 40 + "\n\nend\n")], ["x" * 40, "", "end", ""])
        self.assertEqual(len(lines("中" * 280)), 7)
        self.assertEqual(len(lines("中" * 281)), 8)
        width = metrics.horizontalAdvance("Hello world ")
        words = lines("Hello world again", width)
        self.assertEqual([line.text.strip() for line in words], ["Hello world", "again"])
        word = "extraordinary" * 5
        parts = lines(word, width)
        self.assertTrue(all(line.hyphen for line in parts[:-1]))
        self.assertFalse(parts[-1].hyphen)
        self.assertEqual("".join(line.text for line in parts), word)
        for line in parts:
            self.assertLessEqual(metrics.horizontalAdvance(line.text + ("-" if line.hyphen else "")), width)
        self.assertFalse(any(line.hyphen for line in lines("中文输入" * 8, width)))

    def test_editor_preserves_ime_commits_and_pasted_overflow(self) -> None:
        dialog = MemoDialog(None, self.db)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.hide)
        dialog.show()
        self.app.processEvents()
        editor = dialog.editor
        QTest.keyClicks(editor, "abc")
        event = QInputMethodEvent()
        event.setCommitString("中文")
        self.app.sendEvent(editor, event)
        self.assertEqual(editor.toPlainText(), "abc中文")
        self.assertEqual(editor.body(), "abc中文")
        editor.selectAll()
        paste = QMimeData()
        width = editor.viewport().width() - int(2 * editor.document().documentMargin()) - 2
        count = min(40, width // editor.fontMetrics().horizontalAdvance("中"))
        paste.setText("中" * (7 * count + 1))
        editor.insertFromMimeData(paste)
        self.assertFalse(dialog.submit.isEnabled())
        self.assertIn("8 lines", dialog.status.text())
        self.assertEqual(editor.body(), "中" * (7 * count + 1))
        dialog.submit.click()
        self.assertEqual(list_board_memos(self.db), [])
        QTest.keyClick(editor, Qt.Key.Key_Backspace)
        self.assertEqual(editor.body(), "中" * (7 * count))
        self.assertEqual(editor.toPlainText().splitlines(), ["中" * count] * 7)
        self.assertTrue(dialog.submit.isEnabled())
        dialog.submit.click()
        self.assertEqual(list_board_memos(self.db)[0].body, "中" * (7 * count))

    def test_resize_and_visual_hyphens_preserve_original_and_dirty_state(self) -> None:
        editor = StickyEditor()
        self.addCleanup(editor.deleteLater)
        self.addCleanup(editor.hide)
        editor.resize(480, 300)
        editor.show()
        QTest.qWait(50)
        body = "extraordinary" * 6 + "\nSecond word"
        editor.load_body(body)
        self.assertTrue(editor._hyphens)
        self.assertNotIn("-", editor.toPlainText())
        self.assertEqual(editor.body(), body)
        original_count = editor.line_count
        editor.resize(170, 300)
        QTest.qWait(70)
        self.assertGreater(editor.line_count, original_count)
        self.assertEqual(editor.body(), body)
        self.assertFalse(editor.document().isModified())
        editor.moveCursor(editor.textCursor().MoveOperation.End)
        editor.insertPlainText("!")
        editor.resize(490, 300)
        QTest.qWait(70)
        self.assertEqual(editor.body(), body + "!")
        self.assertTrue(editor.document().isModified())

    def test_desk_rollover_keeps_saved_records_and_board_access(self) -> None:
        now = datetime(2026, 12, 31, 23, 59, 59)
        tomorrow = now + timedelta(seconds=1)
        past = create_text_memo(self.db, "Past", intended_on=now.date() - timedelta(days=1))
        today = create_schedule_memo(self.db, "Tonight", now, color="sage")
        future = create_text_memo(self.db, "Tomorrow", intended_on=tomorrow.date(), color="sky")
        removed = create_text_memo(self.db, "Removed", intended_on=tomorrow.date())
        delete_text_memo(self.db, removed)
        with closing(sqlite3.connect(self.db)) as db, db:
            undated = db.execute("INSERT INTO memos (body) VALUES ('Undated')").lastrowid
            before = db.execute("SELECT * FROM memos ORDER BY id").fetchall()

        with patch("mydesk.desk.datetime") as clock:
            clock.now.return_value = now
            window = self.open_window()
            corner = window.desk.memo_corner
            self.assertTrue(corner.refresh_timer.isActive())
            self.assertEqual(corner.refresh_timer.interval(), 30_000)
            self.assertEqual([note.memo.id for note in corner.notes], [today])
            clock.now.return_value = tomorrow
            corner.refresh_timer.timeout.emit()
            self.assertEqual([note.memo.id for note in corner.notes], [future])
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute("SELECT * FROM memos ORDER BY id").fetchall(), before)
            corner.view_all.click()
            self.assertFalse(corner.refresh_timer.isActive())
            board = window.memo_view.board
            self.assertEqual({note.memo.id for note in board.notes}, {past, today, future, undated})
            board.calendar.clicked.emit(QDate(2026, 12, 30))
            self.assertEqual([note.memo.id for note in board.notes], [past])
            clock.now.return_value = tomorrow + timedelta(days=1)
            window.navigation_buttons.button(0).click()
            self.assertTrue(corner.refresh_timer.isActive())
            self.assertEqual(corner.notes, [])
            self.assertTrue(corner.empty.isVisible())
            clock.now.return_value = tomorrow
            reopened = self.open_window()
            self.assertEqual([note.memo.id for note in reopened.desk.memo_corner.notes], [future])

    def test_desk_orders_before_limiting_and_skips_unchanged_updates(self) -> None:
        now = datetime(2026, 12, 29, 12)
        earlier = create_schedule_memo(self.db, "Earlier", now - timedelta(minutes=10))
        later = create_schedule_memo(self.db, "Later", now + timedelta(minutes=10))
        untimed = [create_text_memo(self.db, str(i), intended_on=now.date()) for i in range(5)]
        create_text_memo(self.db, "Future", intended_on=now.date() + timedelta(days=1))
        with patch("mydesk.desk.datetime") as clock:
            clock.now.return_value = now
            window = self.open_window()
            corner = window.desk.memo_corner
            self.assertEqual([n.memo.id for n in corner.notes], [earlier, later, untimed[-1], untimed[-2]])
            self.assertIn("7", corner.view_all.text())
            original = corner.notes.copy()
            original[0].setFocus()
            with patch.object(corner.grid, "removeWidget", wraps=corner.grid.removeWidget) as remove:
                clock.now.return_value = now - timedelta(minutes=1)
                corner.refresh_timer.timeout.emit()
                remove.assert_not_called()
            self.assertEqual(corner.notes, original)
            self.assertTrue(original[0].hasFocus())
            clock.now.return_value = now + timedelta(minutes=1)
            corner.refresh_timer.timeout.emit()
            self.assertEqual(corner.notes, [original[1], original[0], original[2], original[3]])
            self.assertEqual([corner.grid.getItemPosition(corner.grid.indexOf(n))[:2] for n in corner.notes],
                             [(0, 0), (0, 1), (1, 0), (1, 1)])
            update_text_memo(self.db, untimed[-1], "Edited")
            corner.refresh_timer.timeout.emit()
            self.assertEqual(corner.notes[2].memo.body, "Edited")
            self.assertIs(corner.notes[3], original[3])

    def test_desk_limit_grid_and_history_creation(self) -> None:
        for number in range(6):
            create_text_memo(self.db, f"Memo {number}")
        window = self.open_window()
        corner = window.desk.memo_corner
        self.assertEqual([note.memo.body for note in corner.notes], ["Memo 5", "Memo 4", "Memo 3", "Memo 2"])
        self.assertIn("6", corner.view_all.text())
        corner.view_all.click()
        board = window.memo_view.board
        self.assertEqual(len(board.notes), 6)
        for width, height in ((680, 450), (1050, 650), (900, 580)):
            window.resize(width, height)
            self.app.processEvents()
            self.assertTrue(board.create_button.isVisible())
            self.assertEqual(board.scroll.horizontalScrollBar().maximum(), 0)
            self.assertTrue(all(note.height() >= 190 for note in board.notes))
        board.calendar.clicked.emit(QDate(2025, 1, 1))
        self.assertEqual(board.notes, [])

        board.create_button.click()
        dialog = window.memo_view.overlay
        dialog.colors.buttons()[1].click()
        dialog.editor.setPlainText("New memo")
        dialog.submit.click()
        self.app.processEvents()
        self.assertEqual(board.intended_on, date(2025, 1, 1))
        self.assertEqual(board.notes, [])
        self.assertTrue(board.view_button.isVisible())
        board.view_button.click()
        self.assertEqual(board.intended_on, date.today())
        self.assertEqual(board.notes[0].memo.body, "New memo")
        self.assertEqual(board.notes[0].memo.color, "sage")
        self.assertEqual(board.notes[0].memo.posted_on, date.today())
        board.calendar.setSelectedDate(QDate.currentDate())
        board.date_button.mark_dates()
        self.assertEqual(board.calendar.dateTextFormat(QDate.currentDate()).fontWeight(), QFont.Weight.Bold)
        window.navigation_buttons.button(0).click()
        self.assertEqual(corner.notes[0].memo.body, "New memo")

    def test_desk_edit_cancel_and_delete_confirmation(self) -> None:
        create_text_memo(self.db, "Original", color="sky")
        window = self.open_window()
        observed = []

        window.desk.memo_corner.notes[0].click()
        dialog = window.memo_view.overlay
        dialog.editor.setPlainText("Revised")
        with (
            patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel),
            patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel),
        ):
            dialog.reject()
            observed.append(dialog.editor.body())
            dialog._delete()
            observed.append(dialog.editor.body())
            dialog.submit.click()
        self.assertEqual(observed, ["Revised", "Revised"])
        self.assertEqual(list_board_memos(self.db)[0].body, "Revised")
        board = window.memo_view.board
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            board.notes[0].click()
            window.memo_view.overlay._delete()
        self.assertEqual(board.notes, [])
        self.assertEqual(list_board_memos(self.db), [])

    def test_date_only_draft_blocks_navigation(self) -> None:
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        view.board.create_button.click()
        dialog = view.overlay
        dialog.tomorrow_button.click()
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel) as prompt:
            window._show_page(0)
        prompt.assert_called_once()
        self.assertIs(window.pages.currentWidget(), view)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.date_input.text(), (date.today() + timedelta(days=1)).isoformat())

    def test_overlay_blocks_workspace_input_and_preserves_draft_on_resize_and_failure(self) -> None:
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        board = view.board
        board.create_button.click()
        dialog = view.overlay
        self.assertFalse(dialog.isWindow())
        self.assertIs(dialog.window(), window)
        self.assertFalse(window.centralWidget().isEnabled())
        dialog.editor.setPlainText("A draft with a date")
        dialog.tomorrow_button.click()
        dialog.schedule.setChecked(True)
        dialog.time_input.setText("11:30")
        draft = (dialog.editor.body(), dialog.date_input.text(), dialog.time_input.text())
        for width, height in ((680, 450), (1200, 760), (900, 580)):
            window.resize(width, height)
            self.app.processEvents()
            self.assertEqual(dialog.geometry(), window.centralWidget().geometry())
            self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(), 0)
            self.assertEqual((dialog.editor.body(), dialog.date_input.text(), dialog.time_input.text()), draft)
        nav = window.navigation_buttons.button(0)
        QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=nav.mapTo(window, nav.rect().center()))
        self.assertIs(window.pages.currentWidget(), view)
        self.assertIs(view.overlay, dialog)
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel) as warning:
            QTest.keyClick(dialog.editor, Qt.Key.Key_Escape)
            warning.assert_called_once()
            with patch("mydesk.memo_board.create_schedule_memo", side_effect=StorageError("Write failed")):
                dialog.submit.click()
            self.assertEqual(warning.call_count, 2)
        self.assertTrue(dialog.isVisible())
        self.assertEqual((dialog.editor.body(), dialog.date_input.text(), dialog.time_input.text()), draft)
        self.assertEqual(list_board_memos(self.db), [])
        dialog.submit.click()
        self.assertIsNone(view.overlay)
        self.assertTrue(window.centralWidget().isEnabled())
        self.assertEqual(board.notes[0].memo.body, draft[0])

    def test_keyboard_navigation_stays_inside_overlay_and_returns_to_opener(self) -> None:
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        create = view.board.create_button
        create.setFocus()
        QTest.keyClick(create, Qt.Key.Key_Space)
        dialog = view.overlay
        self.assertTrue(dialog.editor.hasFocus())
        QTest.keyClick(dialog.editor, Qt.Key.Key_Tab)
        self.assertTrue(dialog.date_input.hasFocus())
        for _ in range(14):
            QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Tab)
            self.assertTrue(dialog.isAncestorOf(self.app.focusWidget()))
        QTest.keyClick(self.app.focusWidget(), Qt.Key.Key_Escape)
        self.assertIsNone(view.overlay)
        self.assertTrue(create.hasFocus())

    def test_all_keeps_every_active_id_across_insert_edit_and_restart(self) -> None:
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        board = view.board
        self.assertEqual(board.notes, [])
        for i in range(9):
            board.create_button.click()
            dialog = view.overlay
            dialog.editor.setPlainText(f"Memo {i}")
            if i % 2:
                dialog.tomorrow_button.click()
            dialog.submit.click()
            self.assertTrue(board.filter_buttons["All"].isChecked())
            self.assertEqual([note.memo.id for note in board.notes], list(range(i + 1, 0, -1)))
        original = board.notes[-1]
        original.click()
        view.overlay.editor.setPlainText("Edited")
        view.overlay.submit.click()
        self.assertEqual(board.notes[-1].memo.body, "Edited")
        self.assertEqual([note.memo.id for note in board.notes], list(range(9, 0, -1)))
        window.navigation_buttons.button(0).click()
        self.assertEqual(len(window.desk.memo_corner.notes), 4)
        reopened = self.open_window()
        reopened.navigation_buttons.button(1).click()
        self.assertEqual([note.memo.id for note in reopened.memo_view.board.notes], list(range(9, 0, -1)))

    def test_timed_order_recalculates_and_keeps_overdue_and_ties(self) -> None:
        now = datetime(2026, 12, 29, 12)
        ids = [create_schedule_memo(self.db, str(i), now + timedelta(minutes=i))
               for i in (10, -10, 10, 30)]
        untimed = create_text_memo(self.db, "Untimed", intended_on=now.date())
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        board = window.memo_view.board
        with patch("mydesk.memo_board.datetime") as clock:
            clock.now.return_value = now
            board._pick_date(QDate(2026, 12, 29))
            self.assertEqual([n.memo.id for n in board.notes], [ids[1], ids[2], ids[0], ids[3], untimed])
            clock.now.return_value = now + timedelta(minutes=26)
            board.refresh()
            self.assertEqual([n.memo.id for n in board.notes], [ids[3], ids[2], ids[0], ids[1], untimed])

    def test_insert_timed_at_each_priority_and_interrupt_motion(self) -> None:
        now = datetime(2026, 12, 29, 12)
        self.addCleanup(self.app.processEvents)
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        board = view.board
        with patch("mydesk.memo_board.datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            for minute in (20, 40, 10, 30, 50):
                board.create_button.click()
                dialog = view.overlay
                dialog.editor.setPlainText(str(minute))
                dialog.date_input.setText(now.date().isoformat())
                dialog.schedule.setChecked(True)
                dialog.time_input.setText(f"12:{minute}")
                dialog.submit.click()
                self.assertEqual([int(n.memo.body) for n in board.notes],
                                 sorted(int(m.body) for m in list_board_memos(self.db)))
                if minute == 10:
                    QTest.qWait(25)
                    self.assertTrue(board.moves)
                    board.motion.setCurrentTime(60)
                    note, start, end = board.moves[0]
                    self.assertNotIn(note.pos(), (start, end))
                if minute == 30:
                    QTest.qWait(25)
                    self.assertTrue(board.moves)
                    window.resize(680, 450)
                    self.app.processEvents()
                    self.assertFalse(board.moves)
            self.assertEqual([n.memo.body for n in board.notes], ["10", "20", "30", "40", "50"])
            board.create_button.click()
            view.overlay.editor.setPlainText("Untimed")
            view.overlay.submit.click()
            board.create_button.click()
            view.overlay.editor.setPlainText("Newer")
            view.overlay.submit.click()
            QTest.qWait(25)
            self.assertTrue(board.moves)
            window.navigation_buttons.button(0).click()
            self.assertFalse(board.moves)
            window.navigation_buttons.button(1).click()
            self.app.processEvents()
            self.assertEqual([n.memo.body for n in board.notes[-2:]], ["Newer", "Untimed"])
            self.assertEqual(len({n.pos().toTuple() for n in board.notes}), 7)
            self.assertEqual(board.grid.count(), 7)
            self.assertCountEqual([n.memo.id for n in board.notes], [m.id for m in list_board_memos(self.db)])

    def test_moving_memo_keeps_filter_until_view_requested(self) -> None:
        key = create_text_memo(self.db, "Move")
        keep = create_text_memo(self.db, "Keep")
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        board = view.board
        board.filter_buttons["Today"].click()
        board.notes[-1].click()
        view.overlay.tomorrow_button.click()
        view.overlay.submit.click()
        self.assertTrue(board.filter_buttons["Today"].isChecked())
        self.assertEqual([n.memo.id for n in board.notes], [keep])
        board.view_button.click()
        self.assertEqual([n.memo.id for n in board.notes], [key])
        self.assertFalse(board.view_button.isVisible())

    def test_insertion_below_viewport_reveals_the_saved_note(self) -> None:
        for minute in range(12):
            create_schedule_memo(self.db, str(minute), datetime(2026, 12, 29, 12, minute))
        window = self.open_window()
        window.resize(680, 450)
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        board = view.board
        QTest.qWait(50)
        board.create_button.click()
        view.overlay.editor.setPlainText("Last")
        view.overlay.submit.click()
        QTest.qWait(250)
        self.assertEqual(board.notes[-1].memo.body, "Last")
        self.assertGreater(board.scroll.verticalScrollBar().value(), 0)
        self.assertFalse(board.notes[-1].visibleRegion().isEmpty())

    def test_tomorrow_custom_and_undated_filters_and_posting_dates(self) -> None:
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("INSERT INTO memos (body) VALUES ('Undated')")
        historical = date(2020, 2, 29)
        create_text_memo(self.db, "Past", intended_on=historical)
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        board = window.memo_view.board
        board.filter_buttons["Undated"].click()
        self.assertEqual([note.memo.body for note in board.notes], ["Undated"])
        board.calendar.clicked.emit(QDate(2020, 2, 29))
        self.assertEqual([note.memo.body for note in board.notes], ["Past"])

        board.create_button.click()
        dialog = window.memo_view.overlay
        dialog.editor.setPlainText("Tomorrow")
        dialog.tomorrow_button.click()
        dialog.submit.click()
        tomorrow = date.today() + timedelta(days=1)
        self.assertEqual(board.intended_on, historical)
        self.assertEqual([note.memo.body for note in board.notes], ["Past"])
        board.view_button.click()
        self.assertEqual(board.intended_on, tomorrow)
        memo, = list_board_memos(initialize_storage(self.root), intended_on=tomorrow)
        self.assertEqual((memo.posted_on, memo.scheduled_at), (date.today(), None))
        self.assertEqual(board.notes[0].memo, memo)
        board.filter_buttons["Today"].click()
        self.assertEqual(board.notes, [])
        board.filter_buttons["All"].click()
        self.assertEqual(len(board.notes), 3)
