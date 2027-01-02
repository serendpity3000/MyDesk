from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QEasingCurve, Qt, QTimer, Signal, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QTextCharFormat
from PySide6.QtWidgets import (
    QButtonGroup, QCalendarWidget, QCheckBox, QDialog, QFrame, QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
    QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from .sticky import LINE_WIDTH, MAX_LINES, PAPER, PaperPeel, StickyEditor, StickyNote
from .theme import WORKSPACE_STYLE
from .typography import ui_font
from .storage import (
    Memo, StorageError, clear_expired_memos, create_schedule_memo, create_text_memo, delete_schedule_memo,
    delete_text_memo, edit_board_memo, list_board_memos, list_intended_dates, list_removed_memos,
    expired_memo_ids, remove_memo, restore_memo,
)


def tear_off(database_path: Path, note: StickyNote, surface: QWidget) -> PaperPeel | None:
    """Commit before taking the snapshot. A failed removal leaves the live note alone."""
    if not note.isEnabled() or surface.findChild(PaperPeel):
        return None
    try:
        remove_memo(database_path, note.memo.id, scheduled=note.memo.scheduled_at is not None)
    except StorageError as error:
        QMessageBox.warning(note, "Could not tear off memo", str(error))
        return None
    peel = PaperPeel(note, surface)
    note.setEnabled(False)
    return peel


def intended_date(day: str) -> date:
    try:
        value = date.fromisoformat(day)
        if day != value.isoformat() or value < date(1752, 9, 14):
            raise ValueError
    except ValueError as error:
        raise ValueError("Enter a valid date in YYYY-MM-DD format.") from error
    return value


def event_time(day: date, clock: str, saved: datetime | None) -> datetime:
    try:
        time = datetime.strptime(clock, "%H:%M").time()
        if clock != time.strftime("%H:%M"):
            raise ValueError
    except ValueError as error:
        raise ValueError("Enter a valid time in 24-hour HH:MM format.") from error
    if saved and saved.strftime("%H:%M") == clock:
        time = saved.time()
    return datetime.combine(day, time)


class DatePicker(QToolButton):
    picked = Signal(QDate)

    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self.setObjectName("pickDate")
        self.setText("Calendar")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.calendar = QCalendarWidget()
        self.calendar.setAccessibleName("Intended dates")
        self.calendar.setDateRange(QDate(1752, 9, 14), QDate(9999, 12, 31))
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        menu = QMenu(self)
        action = QWidgetAction(menu)
        action.setDefaultWidget(self.calendar)
        menu.addAction(action)
        self.setMenu(menu)
        menu.aboutToShow.connect(self.mark_dates)
        self.calendar.currentPageChanged.connect(self.mark_dates)
        self.calendar.clicked.connect(self._pick)
        self.calendar.activated.connect(self._pick)

    def _pick(self, day: QDate) -> None:
        self.menu().close()
        self.picked.emit(day)

    def mark_dates(self) -> None:
        year, month = self.calendar.yearShown(), self.calendar.monthShown()
        try:
            days = list_intended_dates(
                self.database_path, date(year, month, 1), date(year, month, monthrange(year, month)[1])
            )
        except StorageError as error:
            QMessageBox.warning(self, "Could not read intended dates", str(error))
            return
        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        marker = QTextCharFormat()
        marker.setFontWeight(QFont.Weight.Bold)
        marker.setForeground(QColor("#21665f"))
        marker.setToolTip("Memos for this date")
        for day in days:
            self.calendar.setDateTextFormat(QDate(day.year, day.month, day.day), marker)


class MemoDialog(QDialog):
    def __init__(self, parent: QWidget, database_path: Path, memo: Memo | None = None) -> None:
        super().__init__(parent)
        self.database_path = database_path
        self.memo = memo
        self.saved_id = None
        self.saved_day = None
        self.setAccessibleName("Edit Memo" if memo else "Create Memo")
        self.setObjectName("memoOverlay")
        self.setStyleSheet("""
            #memoOverlay { background: rgba(16, 27, 27, 183); }
            #editorScroll, #paperLayout { background: transparent; border: none; }
            QLabel, QCheckBox { color: #fffdf6; }
            QPushButton, QToolButton, QLineEdit {
                background: #fffdf6; color: #233b39; border: 2px solid transparent;
                border-radius: 6px; padding: 5px 9px;
            }
            QPushButton:hover, QToolButton:hover { background: #e2efe9; }
            QPushButton:focus, QToolButton:focus, QLineEdit:focus { border-color: #be712d; }
            QCheckBox:focus { color: #ffda8d; }
        """)
        self.setFont(ui_font(10))
        self.colors = QButtonGroup(self)
        swatches = QHBoxLayout()
        for name, color in PAPER.items():
            button = QPushButton(name.title())
            button.setCheckable(True)
            button.setStyleSheet(
                f"QPushButton {{background: {color}; color: #303c35; border: 2px solid transparent; padding: 6px;}}"
                "QPushButton:checked {border-color: #276864; font-weight: bold;}"
                "QPushButton:focus {border-color: #994818;}"
            )
            self.colors.addButton(button)
            swatches.addWidget(button)
            if name == (memo.color if memo else "butter"):
                button.setChecked(True)

        self.editor = StickyEditor()
        self.editor.load_body(memo.body if memo else "")
        self.editor.setMinimumSize(400, 250 if self.editor.legacy else 228)
        self.editor.setAccessibleName("Memo text")
        self.editor.setTabChangesFocus(True)
        shadow = QGraphicsDropShadowEffect(self.editor)
        shadow.setBlurRadius(28)
        shadow.setOffset(2, 7)
        shadow.setColor(QColor(12, 20, 19, 120))
        self.editor.setGraphicsEffect(shadow)
        event = memo.scheduled_at if memo else None
        day = memo.intended_date if memo else date.today()
        self.original_day = day.isoformat() if day else ""
        self.date_input = QLineEdit(self.original_day)
        self.date_input.setPlaceholderText("Undated" if not day else "YYYY-MM-DD")
        self.date_input.setAccessibleName("Intended date")
        self.date_picker = DatePicker(database_path)
        self.date_picker.picked.connect(lambda selected: self.date_input.setText(selected.toPython().isoformat()))
        self.date_picker.menu().aboutToShow.connect(self._sync_picker)
        dates = QHBoxLayout()
        dates.addWidget(QLabel("For"))
        dates.addWidget(self.date_input, stretch=1)
        self.today_button = QPushButton("Today")
        self.tomorrow_button = QPushButton("Tomorrow")
        for offset, button in enumerate((self.today_button, self.tomorrow_button)):
            button.clicked.connect(lambda checked=False, days=offset: self._set_day(days))
            dates.addWidget(button)
        dates.addWidget(self.date_picker)

        self.schedule = QCheckBox("Event time")
        self.schedule.setChecked(event is not None)
        self.time_input = QLineEdit((event or datetime.now()).strftime("%H:%M"))
        self.time_input.setAccessibleName("Event time")
        self.time_input.setPlaceholderText("HH:MM")
        self.time_input.setFixedWidth(94)
        self.time_input.setVisible(event is not None)
        self.schedule.toggled.connect(self.time_input.setVisible)
        time_row = QHBoxLayout()
        time_row.addWidget(self.schedule)
        time_row.addWidget(self.time_input)
        time_row.addStretch()

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(20)
        self.submit = QPushButton("Save" if memo else "Create")
        self.submit.setStyleSheet("""
            QPushButton { background: #d7efdd; color: #173b34; padding: 6px 18px; }
            QPushButton:hover { background: #b5e4cf; }
            QPushButton:disabled { background: #d1d3ce; color: #555f5c; }
            QPushButton:focus { border-color: #be712d; }
        """)
        self.submit.clicked.connect(self._save)
        self.cancel = QPushButton("Cancel")
        self.cancel.setStyleSheet("""
            QPushButton { background: transparent; color: white; }
            QPushButton:hover { background: #384b48; }
            QPushButton:focus { border-color: #ffda8d; }
        """)
        self.cancel.clicked.connect(self.reject)
        actions = QHBoxLayout()
        if memo:
            delete = QPushButton("Delete")
            delete.clicked.connect(self._delete)
            actions.addWidget(delete)
        actions.addStretch()
        actions.addWidget(self.cancel)
        actions.addWidget(self.submit)
        paper = QWidget()
        paper.setObjectName("paperLayout")
        paper.setMaximumSize(526, 530)
        layout = QVBoxLayout(paper)
        layout.setContentsMargins(22, 14, 22, 14)
        layout.setSpacing(8)
        layout.addLayout(swatches)
        layout.addWidget(self.editor)
        layout.addWidget(self.status)
        layout.addLayout(dates)
        layout.addLayout(time_row)
        layout.addLayout(actions)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("editorScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(paper)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        overlay = QVBoxLayout(self)
        overlay.setContentsMargins(0, 0, 0, 0)
        overlay.addWidget(self.scroll)
        self.colors.buttonToggled.connect(self._change_paper)
        self.editor.layout_changed.connect(self._validate)
        self._change_paper()
        self._validate()
        self.editor.setFocus()

    def _set_day(self, offset: int) -> None:
        self.date_input.setText((date.today() + timedelta(days=offset)).isoformat())

    def _sync_picker(self) -> None:
        try:
            day = intended_date(self.date_input.text())
        except ValueError:
            return
        self.date_picker.calendar.setSelectedDate(QDate(day.year, day.month, day.day))

    @property
    def legacy(self) -> bool:
        return self.editor.legacy

    def _color(self) -> str:
        return self.colors.checkedButton().text().lower()

    def _change_paper(self) -> None:
        self.editor.setStyleSheet(
            f"background: {PAPER[self._color()]}; color: #303c35; padding: 12px;"
            "border: none; border-top: 8px solid rgba(82, 53, 22, 18);"
        )

    def _body(self) -> str:
        return self.editor.body()

    def _validate(self) -> None:
        body = self._body()
        lines = self.editor.line_count
        valid = bool(body.strip()) and (self.legacy or lines <= MAX_LINES)
        self.submit.setEnabled(valid)
        self.status.setStyleSheet("color: #ffda8d;" if lines > MAX_LINES and not self.legacy else "color: #fffdf6;")
        if self.legacy:
            self.status.setText("Existing long memo · Full text preserved")
        elif lines > MAX_LINES:
            self.status.setText(f"{lines} lines · Shorten to 7 lines to save. All text is still here.")
        else:
            self.status.setText(f"{lines} of 7 lines · Up to {LINE_WIDTH} characters per line")

    def _save(self) -> None:
        if not self.submit.isEnabled():
            return
        body, color = self._body(), self._color()
        try:
            day = None
            if self.original_day or self.date_input.text() or self.schedule.isChecked():
                day = intended_date(self.date_input.text())
            event = None
            if day and self.schedule.isChecked():
                event = event_time(day, self.time_input.text(), self.memo.scheduled_at if self.memo else None)
            if self.memo:
                edit_board_memo(self.database_path, self.memo.id, body, color, day, event)
                self.saved_id = self.memo.id
            elif event:
                self.saved_id = create_schedule_memo(self.database_path, body, event, color=color)
            else:
                self.saved_id = create_text_memo(self.database_path, body, color=color, intended_on=day)
            self.saved_day = day
        except (ValueError, StorageError) as error:
            QMessageBox.warning(self, "Could not save memo", str(error))
            return
        self.accept()

    def _delete(self) -> None:
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(self, "Delete memo", "Move this memo to the rubbish bin? "
                                "You can restore the saved memo for 14 days. Unsaved edits will be discarded.",
                                buttons.Yes | buttons.Cancel, buttons.Cancel) != buttons.Yes:
            return
        try:
            remove = delete_schedule_memo if self.memo.scheduled_at else delete_text_memo
            remove(self.database_path, self.memo.id)
        except StorageError as error:
            QMessageBox.warning(self, "Could not delete memo", str(error))
            return
        self.accept()

    def reject(self) -> None:
        changed = self.editor.document().isModified() or self.schedule.isChecked() != bool(
            self.memo and self.memo.scheduled_at
        ) or self._color() != (self.memo.color if self.memo else "butter")
        changed |= self.date_input.text() != self.original_day
        if self.memo and self.memo.scheduled_at:
            changed |= self.time_input.text() != self.memo.scheduled_at.strftime("%H:%M")
        if changed:
            buttons = QMessageBox.StandardButton
            if QMessageBox.warning(self, "Unsaved memo", "Discard your unsaved memo changes?",
                                   buttons.Discard | buttons.Cancel, buttons.Cancel) != buttons.Discard:
                return
        super().reject()


def board_order(memos: list[Memo], now: datetime) -> list[Memo]:
    timed = [memo for memo in memos if memo.scheduled_at is not None]
    untimed = [memo for memo in memos if memo.scheduled_at is None]
    timed.sort(key=lambda memo: (abs(memo.scheduled_at - now), memo.scheduled_at, -memo.id))
    untimed.sort(key=lambda memo: memo.id, reverse=True)
    return timed + untimed


class MemoBoard(QWidget):
    bulk_removed = Signal()

    def __init__(self, database_path: Path, show_overlay, bin_button: QToolButton) -> None:
        super().__init__()
        self.database_path = database_path
        self.show_overlay = show_overlay
        self.intended_on = None
        self.undated = False
        self.notes = []
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(180)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(1.0)
        self.motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.motion.valueChanged.connect(self._move_notes)
        self.motion.finished.connect(self._finish_motion)
        self.moves = []
        self.previous_positions = {}
        self.start_motion = QTimer(self)
        self.start_motion.setSingleShot(True)
        self.start_motion.timeout.connect(self._animate_insertion)
        self.date_button = DatePicker(database_path)
        self.calendar = self.date_button.calendar
        self.date_button.picked.connect(self._pick_date)

        filters = QHBoxLayout()
        filters.addWidget(self.date_button)
        self.filters = QButtonGroup(self)
        self.filter_buttons = {}
        for label in ("All", "Today", "Tomorrow", "Undated"):
            button = QPushButton(label)
            self.filter_buttons[label] = button
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, name=label: self._filter(name))
            self.filters.addButton(button)
            filters.addWidget(button)
            if label == "All":
                button.setChecked(True)
        filters.addStretch()
        filters.addWidget(bin_button)
        self.grid = QGridLayout()
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.grid.setSpacing(8)
        self.paper = QWidget()
        self.paper.setLayout(self.grid)
        self.paper.setObjectName("memoPaper")
        self.paper.setStyleSheet("#memoPaper { background: #f6f2e9; }")
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.paper)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.create_button = QPushButton("Create Memo")
        self.create_button.setProperty("role", "primary")
        self.create_button.clicked.connect(lambda: self.open_memo())
        self.notice = QLabel("Peel a corner to remove a memo. Restore within 14 days.")
        self.notice.setWordWrap(True)
        self.view_button = QPushButton("View Memo")
        self.view_button.hide()
        self.view_button.clicked.connect(self._view_saved)
        self.saved_target = None
        self.clear_expired_button = QPushButton("Clear Expired Memos (0)")
        self.clear_expired_button.setProperty("role", "danger")
        self.clear_expired_button.setToolTip("Move past memos across all dates to the rubbish bin")
        self.clear_expired_button.setEnabled(False)
        self.clear_expired_button.clicked.connect(self._clear_expired)
        self._board_day = None
        footer = QHBoxLayout()
        footer.addWidget(self.notice, stretch=1)
        footer.addWidget(self.view_button)
        footer.addWidget(self.clear_expired_button)
        footer.addWidget(self.create_button)
        layout = QVBoxLayout(self)
        layout.addLayout(filters)
        layout.addWidget(self.empty, stretch=1)
        layout.addWidget(self.scroll, stretch=1)
        layout.addLayout(footer)

    def _pick_date(self, day: QDate) -> None:
        self._clear_target()
        self.calendar.setSelectedDate(day)
        self.intended_on = day.toPython()
        self.undated = False
        self.date_button.setText(day.toString("yyyy-MM-dd"))
        self.filters.setExclusive(False)
        if self.filters.checkedButton():
            self.filters.checkedButton().setChecked(False)
        self.filters.setExclusive(True)
        self.refresh()

    def _filter(self, name: str) -> None:
        self._clear_target()
        self.intended_on = None
        if name in ("Today", "Tomorrow"):
            self.intended_on = date.today() + timedelta(days=1 if name == "Tomorrow" else 0)
            self.calendar.setSelectedDate(QDate.fromString(self.intended_on.isoformat(), "yyyy-MM-dd"))
        self.undated = name == "Undated"
        self.date_button.setText("Calendar")
        self.refresh()

    def _expired_snapshot(self) -> tuple[date, tuple[int, ...]]:
        today = date.today()
        ids = expired_memo_ids(self.database_path, today)
        self.clear_expired_button.setText(f"Clear Expired Memos ({len(ids)})")
        self.clear_expired_button.setEnabled(bool(ids))
        return today, ids

    def refresh_date(self) -> None:
        if not self.isVisible() or self._board_day == date.today():
            return
        selected = self.filters.checkedButton()
        if selected in (self.filter_buttons["Today"], self.filter_buttons["Tomorrow"]):
            self._filter(selected.text())
        else:
            self.refresh(preserve_scroll=True)

    def _clear_expired(self) -> None:
        buttons = QMessageBox.StandardButton
        prefix = ""
        try:
            while True:
                today, ids = self._expired_snapshot()
                if not ids:
                    self.refresh(preserve_scroll=True)
                    return
                message = (
                    f"{prefix}Move {len(ids)} expired memos to the rubbish bin?\n\n"
                    f"This includes all active memos dated before {today.isoformat()} across all dates, "
                    "regardless of the current filter. You can restore them within 14 days."
                )
                answer = QMessageBox.question(
                    self, "Clear Expired Memos", message, buttons.Yes | buttons.Cancel, buttons.Cancel
                )
                if answer != buttons.Yes:
                    self.refresh_date()
                    return
                if clear_expired_memos(self.database_path, today, ids):
                    break
                prefix = "The eligible memos have changed. Please confirm the updated selection.\n\n"
        except StorageError as error:
            QMessageBox.warning(self, "Could not clear expired memos", str(error))
            return
        if self.saved_target and self.saved_target[0] in ids:
            self._clear_target()
        self.refresh_date()
        self.refresh(preserve_scroll=True)
        self.bulk_removed.emit()

    def refresh(self, *, preserve_scroll: bool = False) -> None:
        self._finish_motion()
        bar = self.scroll.verticalScrollBar()
        position = bar.value() if preserve_scroll else 0
        try:
            memos = list_board_memos(self.database_path, intended_on=self.intended_on, undated=self.undated)
            self._board_day, _ = self._expired_snapshot()
        except StorageError as error:
            self.clear_expired_button.setEnabled(False)
            QMessageBox.warning(self, "Could not load memos", str(error))
            return
        self.date_button.mark_dates()
        previous = {note.memo.id: note for note in self.notes}
        for note in self.notes:
            self.grid.removeWidget(note)
        self.notes = []
        for memo in board_order(memos, datetime.now()):
            note = previous.get(memo.id)
            if note is None or note.memo != memo:
                note = StickyNote(memo, tear_off=self.tear_off)
                note.clicked.connect(lambda checked=False, item=memo: self.open_memo(item))
            else:
                del previous[memo.id]
            self.notes.append(note)
        for note in previous.values():
            note.hide()
            note.deleteLater()
        self.empty.setText("No memos for this date" if self.intended_on else "No memos here yet")
        self.empty.setVisible(not memos)
        self.scroll.setVisible(bool(memos))
        self._arrange()
        self.grid.activate()
        bar.setValue(position)

    def resizeEvent(self, event) -> None:
        self._finish_motion()
        super().resizeEvent(event)
        self._arrange()

    def hideEvent(self, event) -> None:
        self._finish_motion()
        super().hideEvent(event)

    def _animate_insertion(self) -> None:
        previous = self.previous_positions
        self.previous_positions = {}
        self.moves = [(note, previous[note], note.pos()) for note in self.notes
                      if note in previous and previous[note] != note.pos()]
        if self.moves:
            self._move_notes(0.0)
            self.motion.start()

    def _move_notes(self, progress: float) -> None:
        for note, start, end in self.moves:
            note.move(start + (end - start) * progress)

    def _finish_motion(self) -> None:
        self.start_motion.stop()
        self.previous_positions.clear()
        self.motion.stop()
        self._move_notes(1.0)
        self.moves.clear()

    def _arrange(self) -> None:
        columns = max(1, (self.width() - 48) // 204)
        for index, note in enumerate(self.notes):
            self.grid.addWidget(note, *divmod(index, columns))

    def tear_off(self, note: StickyNote) -> None:
        peel = tear_off(self.database_path, note, self)
        if peel is not None:
            viewport = self.scroll.viewport()
            origin = viewport.mapTo(self, viewport.rect().topLeft())
            peel.setMask(viewport.rect().translated(origin - peel.pos()))
            self.notice.setText("Restore from the rubbish bin within 14 days.")
            self.refresh()
            peel.raise_()

    def open_memo(self, memo: Memo | None = None) -> None:
        self._finish_motion()
        dialog = MemoDialog(self, self.database_path, memo)
        self.show_overlay(dialog, dialog.editor, self.sender() or self.create_button)
        dialog.finished.connect(lambda result: self._saved(dialog) if result == QDialog.DialogCode.Accepted else None)
        dialog.finished.connect(dialog.deleteLater)

    def _saved(self, dialog: MemoDialog) -> None:
        self._clear_target()
        previous = {note: note.pos() for note in self.notes} if dialog.memo is None else {}
        self.refresh()
        if dialog.saved_id is None:
            self.notice.setText("Restore from the rubbish bin within 14 days.")
        elif self._focus_note(dialog.saved_id):
            # Qt assigns new grid positions on the next layout pass.
            self.previous_positions = previous
            self.start_motion.start(0)
        elif dialog.saved_day:
            self.saved_target = (dialog.saved_id, dialog.saved_day)
            self.notice.setText(f"Saved for {dialog.saved_day.isoformat()}")
            self.view_button.show()

    def _clear_target(self) -> None:
        if self.saved_target is not None:
            self.saved_target = None
            self.view_button.hide()
            self.notice.setText("Peel a corner to remove a memo. Restore within 14 days.")

    def _view_saved(self) -> None:
        if self.saved_target is None:
            return
        memo_id, day = self.saved_target
        self._pick_date(QDate(day.year, day.month, day.day))
        if not self._focus_note(memo_id):
            self.notice.setText("This memo is no longer available on this date.")

    def _focus_note(self, memo_id: int) -> bool:
        for note in self.notes:
            if note.memo.id == memo_id:
                note.setFocus()
                # New notes may still be at (0, 0) until Qt lays out the grid.
                QTimer.singleShot(0, note, lambda: self._reveal_note(note))
                return True
        return False

    def _reveal_note(self, note: StickyNote) -> None:
        if note in self.notes and note.hasFocus():
            self.scroll.ensureWidgetVisible(note)


class RubbishBin(QDialog):
    restored = Signal()

    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.empty = QLabel("The rubbish bin is empty.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAccessibleName("Rubbish bin")
        self.setObjectName("binOverlay")
        self.setStyleSheet(WORKSPACE_STYLE + "#binOverlay { background: rgba(19, 34, 33, 108); }")
        panel = QWidget()
        panel.setObjectName("workspace")
        panel.setFixedWidth(422)
        overlay = QHBoxLayout(self)
        overlay.setContentsMargins(0, 0, 0, 0)
        overlay.addStretch()
        overlay.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        header = QHBoxLayout()
        title = QLabel("Rubbish bin")
        title.setProperty("role", "heading")
        header.addWidget(title, stretch=1)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        header.addWidget(self.close_button)
        layout.addLayout(header)
        hint = QLabel("Restore a memo within 14 days of removal. Expired memos are permanently deleted.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(self.empty, stretch=1)
        layout.addWidget(self.scroll, stretch=1)
        self.entries = []

    def refresh(self) -> None:
        try:
            self.entries = list_removed_memos(self.database_path)
        except StorageError as error:
            QMessageBox.warning(self, "Could not load rubbish bin", str(error))
            return
        paper = QWidget()
        paper.setObjectName("memoContent")
        rows = QVBoxLayout(paper)
        rows.setAlignment(Qt.AlignmentFlag.AlignTop)
        for entry in self.entries:
            row = QHBoxLayout()
            note = StickyNote(entry.memo)
            note.setEnabled(False)
            row.addWidget(note)
            expires = entry.expires_at.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            details = QVBoxLayout()
            details.addWidget(QLabel(f"Expires\n{expires}"))
            restore = QPushButton("Restore")
            restore.setProperty("role", "primary")
            restore.clicked.connect(lambda checked=False, item=entry: self._restore(item))
            details.addWidget(restore)
            row.addLayout(details, stretch=1)
            rows.addLayout(row)
        self.scroll.setWidget(paper)
        self.scroll.setVisible(bool(self.entries))
        self.empty.setVisible(not self.entries)

    def _restore(self, entry) -> None:
        try:
            restore_memo(self.database_path, entry)
        except StorageError as error:
            QMessageBox.warning(self, "Could not restore memo", str(error))
        else:
            self.restored.emit()
        self.refresh()
