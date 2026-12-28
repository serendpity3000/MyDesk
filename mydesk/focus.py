from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .focus_timer import FocusTimer, TimerState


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
        self.track = QLabel("Choose a local audio file")
        self.track.setTextFormat(Qt.TextFormat.PlainText)
        self.track.setWordWrap(True)
        self.status = QLabel()
        self.status.setProperty("role", "status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)

        controls = QHBoxLayout()
        controls.addWidget(self.choose_button)
        controls.addWidget(self.play_button)
        controls.addWidget(QLabel("Volume"))
        controls.addWidget(self.volume)
        layout = QVBoxLayout(self)
        layout.addWidget(self.track)
        layout.addLayout(controls)
        layout.addWidget(self.status)

    def _choose_track(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Choose local music", "", "Audio files (*.wav *.mp3 *.flac *.ogg *.m4a *.aac)"
        )
        if not filename:
            return
        path = Path(filename)
        if not path.is_file():
            self.status.setText("This audio file is missing or unreadable. Choose another track.")
            return
        self.player.stop()
        self.status.clear()
        self.track.setText(path.name)
        self.play_button.setEnabled(True)
        self.player.setSource(QUrl.fromLocalFile(str(path)))

    def _toggle_playback(self) -> None:
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        elif QMediaDevices.defaultAudioOutput().isNull():
            self.status.setText("No audio output is available. Connect a device and try again.")
        elif not Path(self.player.source().toLocalFile()).is_file():
            self.status.setText("This audio file is missing or unreadable. Choose another track.")
        else:
            self.status.clear()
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
        font.setPointSize(38)
        font.setBold(True)
        self.countdown.setFont(font)
        self.primary_button = QPushButton()
        self.primary_button.setProperty("role", "primary")
        self.primary_button.clicked.connect(self.toggle_timer)
        self.reset_button = QPushButton("Reset")
        self.reset_button.clicked.connect(self._reset)
        self.study_input = QLineEdit(str(self.timer.study_minutes))
        self.break_input = QLineEdit(str(self.timer.break_minutes))
        self.validation = QLabel()
        self.validation.setProperty("role", "status")
        self.validation.setWordWrap(True)
        self.audio = LocalAudio()

        controls = QHBoxLayout()
        controls.addStretch()
        controls.addWidget(self.primary_button)
        controls.addWidget(self.reset_button)
        controls.addStretch()
        self.primary_button.setMinimumWidth(136)
        self.reset_button.setMinimumWidth(136)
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
        layout.setContentsMargins(40, 12, 40, 12)
        layout.addStretch()
        layout.addWidget(self.phase_label, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.countdown, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(controls)
        layout.addLayout(settings)
        layout.addWidget(self.validation, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addSpacing(18)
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
            self.primary_button.setEnabled(False)
            return
        self.validation.clear()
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
