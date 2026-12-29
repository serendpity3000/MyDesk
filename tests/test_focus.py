import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtMultimedia import QMediaDevices, QMediaPlayer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from mydesk.focus_timer import FocusTimer, Phase, TimerState
from mydesk.storage import initialize_storage
from mydesk.window import MainWindow


class FocusWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["focus-tests", "-platform", "offscreen"])

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory(prefix="mydesk-focus-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.now = 0
        self.timer = FocusTimer(lambda: self.now)
        with patch("mydesk.focus.FocusTimer", return_value=self.timer):
            self.window = MainWindow(initialize_storage(self.root))
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close)
        self.window.show()
        self.window.navigation_buttons.button(4).click()
        self.view = self.window.focus_view
        self.audio = self.view.audio

    def test_duration_validation_and_controls(self) -> None:
        self.assertEqual(self.view.countdown.text(), "25:00")
        for field in (self.view.study_input, self.view.break_input):
            for text in ("", "-1", "0", "1.5", "1441", "abc", "99999"):
                with self.subTest(field=field.accessibleName(), text=text):
                    field.setText(text)
                    self.assertFalse(self.view.primary_button.isEnabled())
                    self.assertTrue(self.view.validation.text())
                    self.view.primary_button.click()
                    self.assertEqual(self.timer.state, TimerState.READY)
            field.setText("1")
        self.assertEqual(self.view.countdown.text(), "01:00")
        self.view.primary_button.click()
        self.assertEqual(self.view.primary_button.text(), "Pause")
        self.assertFalse(self.view.study_input.isEnabled())
        self.assertFalse(self.view.break_input.isEnabled())
        self.now = 15_000_000_000
        self.view.primary_button.click()
        self.assertEqual(self.view.countdown.text(), "00:45")
        self.assertEqual(self.view.primary_button.text(), "Resume")
        self.assertFalse(self.view.study_input.isEnabled())
        self.now += 100_000_000_000
        self.view.primary_button.click()
        self.assertEqual(self.view.countdown.text(), "00:45")
        self.view.reset_button.click()
        self.assertEqual(self.view.countdown.text(), "01:00")
        self.assertTrue(self.view.study_input.isEnabled())
        self.assertTrue(self.view.break_input.isEnabled())
        self.assertFalse(self.view.refresh_timer.isActive())

    def test_completion_in_another_module_preserves_draft_and_notifies_once(self) -> None:
        self.view.study_input.setText("1")
        self.view.break_input.setText("1")
        notices = QSignalSpy(self.view.session_completed)
        self.view.primary_button.click()
        self.window.navigation_buttons.button(1).click()
        board = self.window.memo_view.board
        board.create_button.click()
        dialog = self.window.memo_view.overlay
        editor = dialog.editor
        editor.insertPlainText("Unfinished memo")
        self.now = 65_000_000_000
        QTest.qWait(350)
        self.assertEqual(notices.count(), 1)
        self.assertTrue(self.window.focus_notice.isVisible())
        self.assertEqual(self.window.start_next_button.text(), "Start break")
        self.assertEqual(editor.body(), "Unfinished memo")
        self.assertEqual(self.window.pages.currentWidget(), self.window.memo_view)
        self.assertFalse(self.window.start_next_button.isEnabled())
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
            dialog.cancel.click()
        self.window.start_next_button.click()
        self.assertEqual(self.timer.phase, Phase.BREAK)
        self.assertFalse(self.window.focus_notice.isVisible())
        self.now += 60_000_000_000
        self.view._tick()
        self.assertEqual(notices.count(), 2)
        self.assertEqual(self.window.start_next_button.text(), "Start study")
        self.window.dismiss_button.click()
        self.view._tick()
        self.assertFalse(self.window.focus_notice.isVisible())
        self.assertEqual(notices.count(), 2)
        self.assertEqual(self.view.primary_button.text(), "Start study")
        self.window.navigation_buttons.button(4).click()
        self.view.primary_button.click()
        self.assertEqual(self.timer.phase, Phase.STUDY)
        self.assertEqual(self.timer.state, TimerState.RUNNING)
        self.assertEqual(notices.count(), 2)

    def test_reset_after_deadline_before_refresh_notifies_once(self) -> None:
        self.view.study_input.setText("1")
        notices = QSignalSpy(self.view.session_completed)
        self.view.primary_button.click()
        self.now = 59_999_999_999
        self.view.reset_button.click()
        self.assertEqual(notices.count(), 0)
        self.assertEqual(self.timer.state, TimerState.READY)
        self.assertEqual(self.view.countdown.text(), "01:00")
        self.assertTrue(self.view.study_input.isEnabled())

        self.view.primary_button.click()
        self.now += 60_000_000_001
        self.view.reset_button.click()
        self.view._tick()
        self.assertEqual(notices.count(), 1)
        self.assertTrue(self.window.focus_notice.isVisible())
        self.assertEqual(self.window.start_next_button.text(), "Start break")
        self.assertEqual(self.timer.state, TimerState.COMPLETE)
        self.assertEqual(self.view.countdown.text(), "00:00")
        self.assertFalse(self.view.refresh_timer.isActive())
        self.window.start_next_button.click()
        self.assertEqual(self.timer.phase, Phase.BREAK)
        self.assertEqual(self.timer.state, TimerState.RUNNING)
        self.assertFalse(self.window.focus_notice.isVisible())

    def test_late_pause_notifies_once_and_reset_clears_notice(self) -> None:
        notices = QSignalSpy(self.view.session_completed)
        self.view.primary_button.click()
        self.now = 1500_000_000_000
        self.view.primary_button.click()
        self.view._tick()
        self.assertEqual(notices.count(), 1)
        self.assertTrue(self.window.focus_notice.isVisible())
        self.view.reset_button.click()
        self.assertFalse(self.window.focus_notice.isVisible())
        self.assertEqual(self.view.countdown.text(), "25:00")
        self.assertEqual(self.timer.state, TimerState.READY)

    def test_audio_controls_and_navigation_are_independent_of_timer(self) -> None:
        player = self.audio.player
        path = self.root / "test.wav"
        self.view.primary_button.click()
        with (
            patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")),
            patch.object(Path, "is_file", return_value=True),
            patch.object(player, "setSource") as source,
            patch.object(player, "source", return_value=QUrl.fromLocalFile(str(path))),
            patch.object(QMediaDevices, "defaultAudioOutput") as output,
            patch.object(player, "play") as play,
            patch.object(player, "pause") as pause,
            patch.object(player, "playbackState") as state,
        ):
            output.return_value.isNull.return_value = False
            self.audio.choose_button.click()
            source.assert_called_once_with(QUrl.fromLocalFile(str(path)))
            state.return_value = QMediaPlayer.PlaybackState.StoppedState
            self.audio.play_button.click()
            play.assert_called_once()
            state.return_value = QMediaPlayer.PlaybackState.PlayingState
            player.playbackStateChanged.emit(state.return_value)
            self.assertEqual(self.audio.play_button.text(), "Pause")
            with patch.object(player, "stop") as stop:
                for index in (1, 2, 3, 0, 4):
                    self.window.navigation_buttons.button(index).click()
                self.window.navigation_buttons.button(1).click()
                memos = self.window.memo_view
                memos.board.create_button.click()
                memos.overlay.cancel.click()
                memos.bin_button.click()
                memos.bin.close_button.click()
                self.window.navigation_buttons.button(4).click()
                stop.assert_not_called()
                pause.assert_not_called()
            self.audio.play_button.click()
            pause.assert_called_once()
            state.return_value = QMediaPlayer.PlaybackState.PausedState
            player.playbackStateChanged.emit(state.return_value)
            self.assertEqual(self.audio.play_button.text(), "Resume")
            self.audio.play_button.click()
            self.assertEqual(play.call_count, 2)
            self.audio.volume.setValue(60)
            self.assertAlmostEqual(self.audio.output.volume(), 0.6, places=5)
            self.assertEqual(self.timer.state, TimerState.RUNNING)

    def test_audio_errors_leave_timer_running(self) -> None:
        self.view.study_input.setText("1")
        self.view.primary_button.click()
        path = self.root / "missing.wav"
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.audio.choose_button.click()
        self.assertIn("missing", self.audio.status.text())
        self.assertFalse(self.audio.play_button.isEnabled())
        with (
            patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")),
            patch.object(Path, "is_file", return_value=True),
            patch.object(self.audio.player, "setSource"),
            patch.object(QMediaDevices, "defaultAudioOutput") as output,
        ):
            self.audio.choose_button.click()
            output.return_value.isNull.return_value = True
            self.audio.play_button.click()
            self.assertIn("No audio output", self.audio.status.text())
        self.audio.player.errorOccurred.emit(QMediaPlayer.Error.FormatError, "Unsupported format")
        self.assertIn("Unsupported format", self.audio.status.text())
        self.now = 30_000_000_000
        self.view._tick()
        self.assertEqual(self.view.countdown.text(), "00:30")
        self.assertTrue(self.view.refresh_timer.isActive())
        self.now = 60_000_000_000
        self.view._tick()
        self.assertTrue(self.window.focus_notice.isVisible())

    def test_close_stops_timer_and_audio(self) -> None:
        self.view.primary_button.click()
        with patch.object(self.audio.player, "stop") as stop:
            self.assertTrue(self.window.close())
            stop.assert_called_once()
        self.assertFalse(self.view.refresh_timer.isActive())
