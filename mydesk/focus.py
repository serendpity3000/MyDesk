import sys
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSlider,
    QStyle,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from .focus_timer import FocusTimer, Phase, TimerState
from .theme import TitleLabel, WorkspaceList


TRACK_TITLE = Qt.ItemDataRole.UserRole + 1


def _playlist_icon() -> QIcon:
    pixmap = QPixmap(18, 18)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#233b39"), 2))
    for y in (4, 9, 14):
        painter.drawPoint(2, y)
        painter.drawLine(6, y, 16, y)
    painter.end()
    return QIcon(pixmap)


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

        self.player.mediaStatusChanged.connect(self._media_status)
        self._play_requested = False
        self._row = -1
        self.track = TitleLabel()
        self.track.setText("Select a track")
        self.track.setMinimumWidth(90)
        self.previous_button = self._icon_button("Previous track", QStyle.StandardPixmap.SP_MediaSkipBackward)
        self.next_button = self._icon_button("Next track", QStyle.StandardPixmap.SP_MediaSkipForward)
        self.previous_button.clicked.connect(lambda: self._step(-1))
        self.next_button.clicked.connect(lambda: self._step(1))
        self.play_button = self._icon_button("Play", QStyle.StandardPixmap.SP_MediaPlay)
        self.play_button.setEnabled(False)
        self.play_button.clicked.connect(self._toggle_playback)
        self.repeat_button = self._icon_button("Repeat current track", QStyle.StandardPixmap.SP_BrowserReload)
        self.repeat_button.setCheckable(True)
        self.repeat_button.setChecked(True)
        self.repeat_button.toggled.connect(self._repeat)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setAccessibleName("Music volume")
        self.volume.setToolTip("Volume")
        self.volume.setFixedWidth(86)
        self.volume.setRange(0, 100)
        self.volume.valueChanged.connect(lambda value: self.output.setVolume(value / 100))
        self.volume.setValue(25)
        self.playlist_button = self._icon_button("Playlist", _playlist_icon())
        self.playlist_button.clicked.connect(self._show_playlist)

        bar = QHBoxLayout(self)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addWidget(self.track, stretch=1)
        for control in (self.previous_button, self.play_button, self.next_button, self.repeat_button,
                        self.volume, self.playlist_button):
            bar.addWidget(control)
        self._create_playlist()
        self._update_navigation()

    def _icon_button(self, label: str, icon: QStyle.StandardPixmap | QIcon) -> QPushButton:
        if isinstance(icon, QStyle.StandardPixmap):
            icon = self.style().standardIcon(icon)
        button = QPushButton(icon, "")
        button.setFixedWidth(38)
        button.setAccessibleName(label)
        button.setToolTip(label)
        return button

    def _create_playlist(self) -> None:
        self.popup = QMenu(self)
        panel = QWidget(self.popup)
        layout = QVBoxLayout(panel)
        self.playlist = WorkspaceList()
        self.playlist.setAccessibleName("Local tracks")
        self.playlist.setFixedSize(310, 132)
        self.playlist.currentRowChanged.connect(self._select_row)
        self.playlist.itemActivated.connect(self._play_selected)
        self.choose_button = QPushButton("Add tracks")
        self.choose_button.clicked.connect(self._choose_tracks)
        layout.addWidget(self.playlist)
        layout.addWidget(self.choose_button)
        action = QWidgetAction(self.popup)
        action.setDefaultWidget(panel)
        self.popup.addAction(action)
        piano = _local_piano()
        if piano:
            self._add_track(piano, "Piano · Aria")

    def _show_playlist(self) -> None:
        if self.popup.isVisible():
            self.popup.hide()
            return
        self.popup.popup(self.playlist_button.mapToGlobal(self.playlist_button.rect().bottomRight())
                         - QPoint(self.popup.sizeHint().width(), 0))
        self.playlist.setFocus()

    def set_music_mode(self, enabled: bool) -> None:
        if not enabled:
            self._play_requested = False
            self.popup.hide()
            self.player.stop()
            self._set_play_icon("Play")
        self.setEnabled(enabled)
        self.setVisible(enabled)
        if enabled and self._row < 0 and self.playlist.count():
            self.playlist.setCurrentRow(0)

    def _choose_tracks(self) -> None:
        filenames, _ = QFileDialog.getOpenFileNames(
            self, "Choose local music", "", "Audio files (*.wav *.mp3 *.flac *.ogg *.m4a *.aac)"
        )
        if not filenames:
            return
        first = self.playlist.count()
        for filename in filenames:
            path = Path(filename)
            self._add_track(path, path.stem)
        if not self._play_requested:
            self.playlist.setCurrentRow(first)

    def _add_track(self, path: Path, label: str) -> None:
        item = QListWidgetItem(f"{self.playlist.count() + 1}.  {label}")
        item.setData(TRACK_TITLE, label)
        item.setData(Qt.ItemDataRole.UserRole, str(path))
        item.setToolTip(str(path))
        item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, str(path.parent))
        self.playlist.addItem(item)
        self._update_navigation()

    def _update_navigation(self) -> None:
        self.previous_button.setEnabled(self._row > 0)
        self.next_button.setEnabled(self._row + 1 < self.playlist.count())

    def _select_row(self, row: int) -> None:
        if not self.isEnabled() or row < 0:
            return
        self._play_requested = False
        self.player.stop()
        self._row = row
        item = self.playlist.item(row)
        path = Path(item.data(Qt.ItemDataRole.UserRole))
        self.track.setText(item.data(TRACK_TITLE))
        self._update_navigation()
        self.play_button.setEnabled(path.is_file())
        if not path.is_file():
            self.player.setSource(QUrl())
            self._message("Missing audio file. Choose another track.")
            return
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self._set_play_icon("Play")

    def _step(self, direction: int) -> None:
        target = self._row + direction
        if not self.isEnabled() or not 0 <= target < self.playlist.count():
            return
        playing = self._play_requested
        self.playlist.setCurrentRow(target)
        if playing:
            self._play_selected()

    def _repeat(self, enabled: bool) -> None:
        self.player.setLoops(QMediaPlayer.Loops.Infinite if enabled else QMediaPlayer.Loops.Once)

    def _media_status(self, status: QMediaPlayer.MediaStatus) -> None:
        if (status == QMediaPlayer.MediaStatus.EndOfMedia and self.isEnabled()
                and self._play_requested and not self.repeat_button.isChecked()
                and self.player.mediaStatus() == status):
            if self._row + 1 < self.playlist.count():
                self._step(1)
            else:
                self._play_requested = False

    def _toggle_playback(self) -> None:
        if not self.isEnabled():
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._play_requested = False
            self.player.pause()
        else:
            self._play_selected()

    def start_session_music(self) -> None:
        if self._play_requested or self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            return
        self._play_selected()

    def _play_selected(self) -> None:
        if not self.isEnabled() or not self.play_button.isEnabled():
            return
        if not Path(self.player.source().toLocalFile()).is_file():
            self._message("Missing audio file. Choose another track.")
        elif QMediaDevices.defaultAudioOutput().isNull():
            self._message("No audio output is available. Connect a device and try again.")
        else:
            self.popup.hide()
            self.track.setText(self.playlist.item(self._row).data(TRACK_TITLE))
            self._play_requested = True
            self.player.play()

    def _message(self, message: str) -> None:
        self._play_requested = False
        self.track.setText(message)

    def _playback_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if not self.isEnabled() or (state == QMediaPlayer.PlaybackState.PlayingState and not self._play_requested):
            return
        self._set_play_icon({
            QMediaPlayer.PlaybackState.StoppedState: "Play",
            QMediaPlayer.PlaybackState.PlayingState: "Pause",
            QMediaPlayer.PlaybackState.PausedState: "Resume",
        }[state])

    def _set_play_icon(self, label: str) -> None:
        icon = QStyle.StandardPixmap.SP_MediaPause if label == "Pause" else QStyle.StandardPixmap.SP_MediaPlay
        self.play_button.setIcon(self.style().standardIcon(icon))
        self.play_button.setAccessibleName(label)
        self.play_button.setToolTip(label)

    def _audio_error(self, error: QMediaPlayer.Error, message: str) -> None:
        if self.isEnabled():
            self.play_button.setEnabled(False)
            self._message(f"Cannot play this track. {message}")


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
        layout.addLayout(mode_row)
        layout.addWidget(self.phase_label, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.countdown, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(controls)
        layout.addLayout(settings)
        layout.addWidget(self.validation, alignment=Qt.AlignmentFlag.AlignCenter)
        self.audio.setFixedWidth(520)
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
        new_session = self.timer.state in (TimerState.READY, TimerState.COMPLETE)
        self.clear_notification.emit()
        self.timer.start()
        self.refresh_timer.start()
        self._display()
        if new_session and self.music_button.isChecked():
            self.audio.start_session_music()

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
        self.audio.set_music_mode(False)
        self.audio.player.setSource(QUrl())
