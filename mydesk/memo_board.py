from calendar import monthrange
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QDate, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QFont, QTextCharFormat
from PySide6.QtWidgets import (
    QButtonGroup, QCalendarWidget, QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
    QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from .sticky import LINE_WIDTH, MAX_LINES, PAPER, PaperPeel, StickyEditor, StickyNote
from .storage import (
    Memo, StorageError, create_schedule_memo, create_text_memo, delete_schedule_memo,
    delete_text_memo, list_board_memos, list_posting_dates, list_removed_memos, remove_memo,
    restore_memo, update_schedule_memo, update_text_memo,
)


def tear_off(database_path: Path, note: StickyNote, surface: QWidget) -> PaperPeel | None:
    """Commit before taking the snapshot. A failed removal leaves the live note alone."""
    try:
        remove_memo(database_path, note.memo.id, scheduled=note.memo.scheduled_at is not None)
    except StorageError as error:
        QMessageBox.warning(note, "Could not tear off memo", str(error))
        return None
    return PaperPeel(note, surface)


def event_time(day: str, clock: str, saved: datetime | None) -> datetime:
    try:
        value = date.fromisoformat(day)
        if day != value.isoformat() or value < date(1752, 9, 14):
            raise ValueError
    except ValueError as error:
        raise ValueError("Enter a valid date in YYYY-MM-DD format.") from error
    try:
        time = datetime.strptime(clock, "%H:%M").time()
        if clock != time.strftime("%H:%M"):
            raise ValueError
    except ValueError as error:
        raise ValueError("Enter a valid time in 24-hour HH:MM format.") from error
    if saved and saved.date() == value and saved.strftime("%H:%M") == clock:
        return saved
    return datetime.combine(value, time)


class MemoDialog(QDialog):
    def __init__(self, parent: QWidget, database_path: Path, memo: Memo | None = None) -> None:
        super().__init__(parent)
        self.database_path = database_path
        self.memo = memo
        self.saved_id = None
        self.setWindowTitle("Edit Memo" if memo else "Create Memo")
        self.setStyleSheet("""
            QDialog { background: #f6f2e9; color: #233b39; }
            QPushButton { background: #fffdf8; color: #233b39; border: 2px solid #b6bdb4;
                          border-radius: 5px; padding: 6px 14px; }
            QPushButton:focus { border-color: #994818; }
        """)
        self.setFont(QFont("Segoe UI", 10))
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
        self.editor.setMinimumSize(400, 250 if self.editor.legacy else 236)
        self.editor.setAccessibleName("Memo text")
        self.schedule = QCheckBox("Schedule an event")
        event = memo.scheduled_at if memo else None
        self.schedule.setChecked(event is not None)
        self.schedule.setEnabled(memo is None)
        self.schedule.setVisible(memo is None or event is not None)
        self.date_input = QLineEdit((event or datetime.now()).strftime("%Y-%m-%d"))
        self.time_input = QLineEdit((event or datetime.now()).strftime("%H:%M"))
        self.date_input.setAccessibleName("Event date")
        self.time_input.setAccessibleName("Event time")
        fields = QWidget()
        row = QHBoxLayout(fields)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Event date"))
        row.addWidget(self.date_input)
        row.addWidget(QLabel("Time"))
        row.addWidget(self.time_input)
        self.schedule.toggled.connect(fields.setVisible)
        fields.setVisible(event is not None)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(36)
        self.submit = QPushButton("Save" if memo else "Create")
        self.submit.setStyleSheet(
            "QPushButton {background: #21665f; color: white; padding: 8px 18px; border-radius: 5px;}"
            "QPushButton:disabled {background: #e1e3da; color: #616960;}"
            "QPushButton:focus {border: 2px solid #b46220;}"
        )
        self.submit.clicked.connect(self._save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        actions = QHBoxLayout()
        if memo:
            delete = QPushButton("Delete")
            delete.clicked.connect(self._delete)
            actions.addWidget(delete)
        actions.addStretch()
        actions.addWidget(cancel)
        actions.addWidget(self.submit)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.addLayout(swatches)
        layout.addWidget(self.editor)
        layout.addWidget(self.status)
        layout.addWidget(self.schedule)
        layout.addWidget(fields)
        layout.addLayout(actions)
        self.colors.buttonToggled.connect(self._change_paper)
        self.editor.layout_changed.connect(self._validate)
        self._change_paper()
        self._validate()
        self.editor.setFocus()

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
        self.status.setStyleSheet("color: #914126;" if lines > MAX_LINES and not self.legacy else "color: #425e58;")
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
            event = None
            if self.schedule.isChecked():
                event = event_time(self.date_input.text(), self.time_input.text(),
                                   self.memo.scheduled_at if self.memo else None)
            if self.memo:
                if event:
                    update_schedule_memo(self.database_path, self.memo.id, body, event, color=color)
                else:
                    update_text_memo(self.database_path, self.memo.id, body, color=color)
                self.saved_id = self.memo.id
            elif event:
                self.saved_id = create_schedule_memo(self.database_path, body, event, color=color)
            else:
                self.saved_id = create_text_memo(self.database_path, body, color=color)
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
        if self.memo and self.memo.scheduled_at:
            event = self.memo.scheduled_at
            changed |= self.date_input.text() != event.date().isoformat() or self.time_input.text() != event.strftime("%H:%M")
        if changed:
            buttons = QMessageBox.StandardButton
            if QMessageBox.warning(self, "Unsaved memo", "Discard your unsaved memo changes?",
                                   buttons.Discard | buttons.Cancel, buttons.Cancel) != buttons.Discard:
                return
        super().reject()


class MemoBoard(QWidget):
    changed = Signal()

    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self.posted_on = None
        self.undated = False
        self.notes = []
        self.date_button = QToolButton()
        self.date_button.setObjectName("pickDate")
        self.date_button.setText("Posting date")
        self.date_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.calendar = QCalendarWidget()
        self.calendar.setAccessibleName("Posting dates")
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        menu = QMenu(self.date_button)
        action = QWidgetAction(menu)
        action.setDefaultWidget(self.calendar)
        menu.addAction(action)
        self.date_button.setMenu(menu)
        menu.aboutToShow.connect(self._mark_dates)
        self.calendar.currentPageChanged.connect(self._mark_dates)
        self.calendar.clicked.connect(self._pick_date)
        self.calendar.activated.connect(self._pick_date)

        filters = QHBoxLayout()
        filters.addWidget(self.date_button)
        self.filters = QButtonGroup(self)
        self.filter_buttons = {}
        for label in ("All", "Today", "Undated"):
            button = QPushButton(label)
            self.filter_buttons[label] = button
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, name=label: self._filter(name))
            self.filters.addButton(button)
            filters.addWidget(button)
            if label == "All":
                button.setChecked(True)
        filters.addStretch()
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
        self.notice = QLabel()
        footer = QHBoxLayout()
        footer.addWidget(self.notice, stretch=1)
        footer.addWidget(self.create_button)
        layout = QVBoxLayout(self)
        layout.addLayout(filters)
        layout.addWidget(self.empty, stretch=1)
        layout.addWidget(self.scroll, stretch=1)
        layout.addLayout(footer)

    def _mark_dates(self) -> None:
        year, month = self.calendar.yearShown(), self.calendar.monthShown()
        try:
            days = list_posting_dates(self.database_path, date(year, month, 1),
                                      date(year, month, monthrange(year, month)[1]))
        except StorageError as error:
            QMessageBox.warning(self, "Could not read posting dates", str(error))
            return
        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        marker = QTextCharFormat()
        marker.setFontWeight(QFont.Weight.Bold)
        marker.setForeground(QColor("#21665f"))
        marker.setToolTip("Memos posted on this date")
        for day in days:
            self.calendar.setDateTextFormat(QDate(day.year, day.month, day.day), marker)

    def _pick_date(self, day: QDate) -> None:
        self.date_button.menu().close()
        self.posted_on = day.toPython()
        self.undated = False
        self.date_button.setText(day.toString("yyyy-MM-dd"))
        self.filters.setExclusive(False)
        if self.filters.checkedButton():
            self.filters.checkedButton().setChecked(False)
        self.filters.setExclusive(True)
        self.refresh()

    def _filter(self, name: str) -> None:
        self.posted_on = date.today() if name == "Today" else None
        self.undated = name == "Undated"
        self.date_button.setText("Posting date")
        self.refresh()

    def refresh(self) -> None:
        try:
            memos = list_board_memos(self.database_path, posted_on=self.posted_on, undated=self.undated)
        except StorageError as error:
            QMessageBox.warning(self, "Could not load memos", str(error))
            return
        for note in self.notes:
            self.grid.removeWidget(note)
            note.hide()
            note.deleteLater()
        self.notes = []
        for memo in memos:
            note = StickyNote(memo, tear_off=self.tear_off)
            note.clicked.connect(lambda checked=False, item=memo: self.open_memo(item))
            self.notes.append(note)
        self.empty.setText("No memos for this date" if self.posted_on else "No memos here yet")
        self.empty.setVisible(not memos)
        self.scroll.setVisible(bool(memos))
        self._arrange()
        self.grid.activate()
        self.scroll.verticalScrollBar().setValue(0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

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
            self.changed.emit()
            peel.raise_()

    def open_memo(self, memo: Memo | None = None) -> None:
        dialog = MemoDialog(self, self.database_path, memo)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if memo is None:
                self.filter_buttons["Today"].click()
            else:
                self.refresh()
                if dialog.saved_id is None:
                    self.notice.setText("Restore from the rubbish bin within 14 days.")
            self.changed.emit()
            for note in self.notes:
                if note.memo.id == dialog.saved_id:
                    note.setFocus()
                    self.scroll.ensureWidgetVisible(note)
                    break
        dialog.deleteLater()


class RubbishBin(QWidget):
    restored = Signal()

    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.empty = QLabel("The rubbish bin is empty.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Restore a memo within 14 days of removal. Expired memos are permanently deleted."))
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
            row.addWidget(QLabel(f"Expires {expires}"), stretch=1)
            restore = QPushButton("Restore")
            restore.setProperty("role", "primary")
            restore.clicked.connect(lambda checked=False, item=entry: self._restore(item))
            row.addWidget(restore)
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
