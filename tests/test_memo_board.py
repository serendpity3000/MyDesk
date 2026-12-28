import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QDate, QMimeData, QTimer, Qt
from PySide6.QtGui import QFont, QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from mydesk.memo_board import MemoDialog
from mydesk.sticky import wrapped_lines
from mydesk.storage import (
    create_schedule_memo, create_text_memo, initialize_storage, list_board_memos,
    list_posting_dates, list_schedule_memos, update_schedule_memo, update_text_memo,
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
        body = "原始内容\n" + "A" * 115 + "\nLast line"
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("INSERT INTO memos (body) VALUES (?)", (body,))
        memo, = list_board_memos(self.db, undated=True)
        dialog = MemoDialog(None, self.db, memo)
        self.addCleanup(dialog.deleteLater)
        self.assertTrue(dialog.legacy)
        self.assertEqual(dialog.editor.toPlainText(), body)
        dialog.editor.moveCursor(dialog.editor.textCursor().MoveOperation.End)
        dialog.editor.insertPlainText("!")
        dialog.submit.click()
        saved, = list_board_memos(initialize_storage(self.root), undated=True)
        self.assertEqual(saved.body, body + "!")
        self.assertIsNone(saved.posted_on)

    def test_graphemes_explicit_breaks_and_exact_limit(self) -> None:
        self.assertEqual(wrapped_lines("中" * 12 + "a"), ["中" * 12, "a"])
        self.assertEqual(wrapped_lines("a" * 11 + "e\u0301😀"), ["a" * 11 + "e\u0301", "😀"])
        self.assertEqual(wrapped_lines("x" * 12 + "\n\nend\n"), ["x" * 12, "", "end", ""])
        self.assertEqual(len(wrapped_lines("中" * 84)), 7)
        self.assertEqual(len(wrapped_lines("中" * 85)), 8)

    def test_editor_preserves_ime_commits_and_pasted_overflow(self) -> None:
        dialog = MemoDialog(None, self.db)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.hide)
        dialog.show()
        self.app.processEvents()
        editor = dialog.editor
        QTest.keyClicks(editor, "abcdefghijk")
        event = QInputMethodEvent()
        event.setCommitString("中文")
        self.app.sendEvent(editor, event)
        self.assertEqual(editor.toPlainText(), "abcdefghijk中\n文")
        self.assertEqual(editor.body(), "abcdefghijk中文")
        editor.selectAll()
        paste = QMimeData()
        paste.setText("中" * 85)
        editor.insertFromMimeData(paste)
        self.assertFalse(dialog.submit.isEnabled())
        self.assertIn("8 lines", dialog.status.text())
        self.assertEqual(editor.body(), "中" * 85)
        dialog.submit.click()
        self.assertEqual(list_board_memos(self.db), [])
        QTest.keyClick(editor, Qt.Key.Key_Backspace)
        self.assertEqual(editor.body(), "中" * 84)
        self.assertEqual(editor.toPlainText().splitlines(), ["中" * 12] * 7)
        self.assertTrue(dialog.submit.isEnabled())
        dialog.submit.click()
        self.assertEqual(list_board_memos(self.db)[0].body, "中" * 84)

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

        def create():
            dialog = self.app.activeModalWidget()
            dialog.colors.buttons()[1].click()
            dialog.editor.setPlainText("New memo")
            dialog.submit.click()

        QTimer.singleShot(0, create)
        board.create_button.click()
        self.app.processEvents()
        self.assertEqual(board.posted_on, date.today())
        self.assertTrue(board.filter_buttons["Today"].isChecked())
        self.assertEqual(board.notes[0].memo.body, "New memo")
        self.assertEqual(board.notes[0].memo.color, "sage")
        self.assertEqual(board.notes[0].memo.posted_on, date.today())
        board.calendar.setSelectedDate(QDate.currentDate())
        board._mark_dates()
        self.assertEqual(board.calendar.dateTextFormat(QDate.currentDate()).fontWeight(), QFont.Weight.Bold)
        window.navigation_buttons.button(0).click()
        self.assertEqual(corner.notes[0].memo.body, "New memo")

    def test_desk_edit_cancel_and_delete_confirmation(self) -> None:
        create_text_memo(self.db, "Original", color="sky")
        window = self.open_window()
        observed = []

        def edit():
            dialog = self.app.activeModalWidget()
            dialog.editor.setPlainText("Revised")
            dialog.reject()
            observed.append(dialog.editor.body())
            dialog._delete()
            observed.append(dialog.editor.body())
            dialog.submit.click()

        with (
            patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel),
            patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel),
        ):
            QTimer.singleShot(0, edit)
            window.desk.memo_corner.notes[0].click()
        self.assertEqual(observed, ["Revised", "Revised"])
        self.assertEqual(list_board_memos(self.db)[0].body, "Revised")
        board = window.memo_view.board
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            QTimer.singleShot(0, lambda: self.app.activeModalWidget()._delete())
            board.notes[0].click()
        self.assertEqual(board.notes, [])
        self.assertEqual(list_board_memos(self.db), [])

    def test_schedule_draft_blocks_switch_to_board(self) -> None:
        window = self.open_window()
        window.navigation_buttons.button(1).click()
        view = window.memo_view
        view.show_schedule()
        view.schedule_option.setChecked(True)
        view.editor.insertPlainText("Pending")
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
            view.board_button.click()
        self.assertTrue(view.schedule_button.isChecked())
        self.assertEqual(view.editor.body(), "Pending")
        self.assertTrue(view.editor.document().isModified())
        self.assertEqual(list_board_memos(self.db), [])
