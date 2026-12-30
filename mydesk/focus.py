import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .focus_timer import FocusTimer, Phase, TimerState
from .theme import TitleLabel


def _local_piano() -> Path | None:
    if getattr(sys, "frozen", False):
        return None
    path = Path(__file__).resolve().parents[1] / ".local-data" / "piano-aria.mp3"
    return path if path.is_file() else None


class LocalAudio(QWidget):
    """Playback is independent of the study and break sessions."""

    def __init__(self) -> None:
        super().__init__()
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.player.setLoops(QMediaPlayer.Loops.Infinite)
        self.player.errorOccurred.connect(self._audio_error)
        self.player.playbackStateChanged.connect(self._playback_changed)

        self.choose_button = QPushButton("Choose track")
        self.choose_button.clicked.connect(self._choose_track)
        self.play_button = QPushButton("Play")
        self.play_button.setEnabled(False)
        self.play_button.clicked.connect(self._toggle_playback)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setAccessibleName("Music volume")
        self.volume.setRange(0, 100)
        self.volume.valueChanged.connect(lambda value: self.output.setVolume(value / 100))
        self.volume.setValue(25)
        self.track = TitleLabel()
        self.track.setText("Choose a local audio file")
        self.status = QLabel()
        self.status.setProperty("role", "status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)

        controls = QHBoxLayout()
        piano = _local_piano()
        if piano:
            self.piano_button = QPushButton("Piano · Aria")
            self.piano_button.setToolTip("Bach · Goldberg Variations · Kimiko Ishizaka")
            self.piano_button.clicked.connect(lambda: self._select_track(piano, "Piano · Aria"))
            controls.addWidget(self.piano_button)
        controls.addWidget(self.choose_button)
        controls.addWidget(self.play_button)
        controls.addWidget(QLabel("Volume"))
        controls.addWidget(self.volume)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.track)
        layout.addLayout(controls)
        layout.addWidget(self.status)
        self.status.hide()

    def set_music_mode(self, enabled: bool) -> None:
        if not enabled:
            self.player.stop()
        self.setEnabled(enabled)
        self.setVisible(enabled)

    def _choose_track(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Choose local music", "", "Audio files (*.wav *.mp3 *.flac *.ogg *.m4a *.aac)"
        )
        if filename:
            self._select_track(Path(filename), Path(filename).name)

    def _select_track(self, path: Path, label: str) -> None:
        if not self.isEnabled():
            return
        if not path.is_file():
            self.status.setText("This audio file is missing or unreadable. Choose another track.")
            self.status.show()
            return
        self.player.stop()
        self.status.clear()
        self.status.hide()
        self.track.setText(label)
        self.play_button.setEnabled(True)
        self.player.setSource(QUrl.fromLocalFile(str(path)))

    def _toggle_playback(self) -> None:
        if not self.isEnabled():
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        elif not Path(self.player.source().toLocalFile()).is_file():
            self.status.setText("This audio file is missing or unreadable. Choose another track.")
            self.status.show()
        elif QMediaDevices.defaultAudioOutput().isNull():
            self.status.setText("No audio output is available. Connect a device and try again.")
            self.status.show()
        else:
            self.status.clear()
            self.status.hide()
            self.player.play()

    def _playback_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        self.play_button.setText({
            QMediaPlayer.PlaybackState.StoppedState: "Play",
            QMediaPlayer.PlaybackState.PlayingState: "Pause",
            QMediaPlayer.PlaybackState.PausedState: "Resume",
        }[state])

    def _audio_error(self, error: QMediaPlayer.Error, message: str) -> None:
        self.play_button.setEnabled(False)
        self.status.setText(f"Cannot play this track. Choose another audio file. {message}")
        self.status.show()


class FocusView(QWidget):
    session_completed = Signal(str, str)
    clear_notification = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.timer = FocusTimer()
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(200)
        self.refresh_timer.timeout.connect(self._tick)

        self.phase_label = QLabel()
        self.phase_label.setProperty("role", "heading")
        self.countdown = QLabel()
        font = self.countdown.font()
        font.setPointSize(56)
        font.setBold(True)
        self.countdown.setFont(font)
        self.primary_button = QPushButton()
        self.primary_button.setProperty("role", "primary")
        self.primary_button.clicked.connect(self.toggle_timer)
        self.reset_button = QPushButton("Reset")
        self.reset_button.clicked.connect(self._reset)
        self.skip_button = QPushButton("Skip Break")
        self.skip_button.clicked.connect(lambda: self._restart_cycle(skip_break=True))
        self.restart_button = QPushButton("Restart Cycle")
        self.restart_button.clicked.connect(self._restart_cycle)
        self.study_input = QLineEdit(str(self.timer.study_minutes))
        self.break_input = QLineEdit(str(self.timer.break_minutes))
        self.validation = QLabel()
        self.validation.setProperty("role", "status")
        self.validation.setWordWrap(True)
        self.audio = LocalAudio()
        self.silent_button = QPushButton("Silent")
        self.music_button = QPushButton("Music")
        self.modes = QButtonGroup(self)
        mode_row = QHBoxLayout()
        mode_row.addStretch()
        for button in (self.silent_button, self.music_button):
            button.setCheckable(True)
            button.setMinimumWidth(96)
            self.modes.addButton(button)
            mode_row.addWidget(button)
        mode_row.addStretch()
        self.silent_button.setChecked(True)
        self.audio.set_music_mode(False)
        self.music_button.toggled.connect(self.audio.set_music_mode)

        controls = QHBoxLayout()
        controls.addStretch()
        controls.addWidget(self.primary_button)
        controls.addWidget(self.reset_button)
        controls.addWidget(self.skip_button)
        controls.addWidget(self.restart_button)
        controls.addStretch()
        self.primary_button.setMinimumWidth(112)
        settings = QHBoxLayout()
        settings.addStretch()
        for name, field in (("Study", self.study_input), ("Break", self.break_input)):
            field.setAccessibleName(f"{name} minutes")
            field.setMaximumWidth(80)
            field.textChanged.connect(self._configure)
            settings.addWidget(QLabel(name))
            settings.addWidget(field)
            settings.addWidget(QLabel("min"))
            if field is self.study_input:
                settings.addSpacing(24)
        settings.addStretch()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.addStretch()
        layout.addWidget(self.phase_label, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.countdown, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(controls)
        layout.addLayout(settings)
        layout.addWidget(self.validation, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(mode_row)
        self.audio.setMaximumWidth(540)
        layout.addWidget(self.audio, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()
        self._display()

    @staticmethod
    def _minutes(field: QLineEdit) -> int:
        text = field.text().strip()
        # Pass invalid input to the timer's range check for a consistent message.
        return int(text) if text.isdecimal() and len(text) <= 4 else 0

    def _configure(self) -> None:
        if self.timer.state is not TimerState.READY:
            return
        try:
            self.timer.configure(self._minutes(self.study_input), self._minutes(self.break_input))
        except ValueError as error:
            self.validation.setText(str(error))
            self.validation.show()
            self.primary_button.setEnabled(False)
            return
        self.validation.clear()
        self.validation.hide()
        self.primary_button.setEnabled(True)
        self._display()

    def toggle_timer(self) -> None:
        if self.timer.state is TimerState.RUNNING:
            self.refresh_timer.stop()
            self._display(self.timer.pause())
            return
        if not self.primary_button.isEnabled():
            return
        self.clear_notification.emit()
        self.timer.start()
        self.refresh_timer.start()
        self._display()

    def _reset(self) -> None:
        # A delayed refresh may leave an expired session marked as running.
        if self.timer.tick():
            self._display(completed=True)
            return
        self.refresh_timer.stop()
        self.clear_notification.emit()
        self.timer.reset()
        self._configure()

    def _restart_cycle(self, *, skip_break: bool = False) -> None:
        if skip_break:
            if not self.timer.skip_break():
                return
        else:
            self.timer.restart_cycle()
        self.refresh_timer.stop()
        self.clear_notification.emit()
        self._configure()

    def _tick(self) -> None:
        if self.timer.tick():
            self._display(completed=True)
        else:
            self._update_countdown()

    def _update_countdown(self) -> None:
        minutes, seconds = divmod(self.timer.remaining_seconds, 60)
        self.countdown.setText(f"{minutes:02d}:{seconds:02d}")

    def _display(self, completed: bool = False) -> None:
        state = self.timer.state
        self._update_countdown()
        self.phase_label.setText(f"{self.timer.phase.value} session")
        self.skip_button.setVisible(self.timer.phase is Phase.BREAK and state in (TimerState.RUNNING, TimerState.PAUSED))
        self.study_input.setEnabled(state is TimerState.READY)
        self.break_input.setEnabled(state is TimerState.READY)
        self.primary_button.setText({
            TimerState.READY: "Start",
            TimerState.RUNNING: "Pause",
            TimerState.PAUSED: "Resume",
            TimerState.COMPLETE: f"Start {self.timer.phase.next.value.lower()}",
        }[state])
        if completed:
            self.refresh_timer.stop()
            self.session_completed.emit(
                f"{self.timer.phase.value} session complete.", self.primary_button.text()
            )

    def shutdown(self) -> None:
        self.refresh_timer.stop()
        self.audio.player.stop()
