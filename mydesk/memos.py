from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from html import escape
from pathlib import Path

from PySide6.QtCore import QDate, QSignalBlocker, QTime, Qt
from PySide6.QtGui import QColor, QFont, QTextCharFormat
from PySide6.QtWidgets import (
    QBoxLayout,
    QCalendarWidget,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from .storage import (
    StorageError,
    create_schedule_memo,
    create_text_memo,
    delete_schedule_memo,
    delete_text_memo,
    list_schedule_memos,
    list_text_memos,
    update_schedule_memo,
    update_text_memo,
)
from .theme import WorkspaceList


MEMO_ROLE = Qt.ItemDataRole.UserRole


@dataclass(frozen=True)
class Memo:
    id: int
    body: str
    scheduled_at: datetime | None = None


class MemoView(QWidget):
    def __init__(self, database_path: Path) -> None:
        super().__init__()
        self.database_path = database_path
        self._loaded_memo: Memo | None = None

        self.memo_list = WorkspaceList()
        self.memo_list.setAccessibleName("Saved memos")
        self.schedule_list = WorkspaceList()
        self.schedule_list.setAccessibleName("Schedule memos for selected date")
        # Wait for Qt to finish the selection before opening a modal dialog.
        self.memo_list.currentItemChanged.connect(
            lambda: self._select_memo(self.memo_list), Qt.ConnectionType.QueuedConnection
        )
        self.schedule_list.currentItemChanged.connect(
            lambda: self._select_memo(self.schedule_list), Qt.ConnectionType.QueuedConnection
        )

        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName("Memo text")
        self.editor.setPlaceholderText("Enter memo text")

        self.schedule_option = QCheckBox("Schedule")
        self.date_input = QLineEdit()
        self.date_input.setAccessibleName("Scheduled date")
        self.date_input.setPlaceholderText("YYYY-MM-DD")
        self.date_input.setToolTip("Date (YYYY-MM-DD)")
        self.time_input = QLineEdit()
        self.time_input.setAccessibleName("Scheduled time")
        self.time_input.setPlaceholderText("HH:mm")
        self.time_input.setToolTip("Time (HH:mm, 24-hour clock)")

        self.date_button = QToolButton()
        self.date_button.setObjectName("pickDate")
        self.date_button.setText("Date")
        self.date_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        date_menu = QMenu(self.date_button)
        self.date_picker = QCalendarWidget()
        picker_action = QWidgetAction(date_menu)
        picker_action.setDefaultWidget(self.date_picker)
        date_menu.addAction(picker_action)
        self.date_button.setMenu(date_menu)
        date_menu.aboutToShow.connect(self._prepare_date_picker)
        self.date_picker.clicked.connect(self._pick_date)
        self.date_picker.activated.connect(self._pick_date)

        schedule_fields = QWidget()
        fields_layout = QHBoxLayout(schedule_fields)
        fields_layout.setContentsMargins(0, 0, 0, 0)
        fields_layout.addWidget(self.date_input)
        fields_layout.addWidget(self.date_button)
        fields_layout.addWidget(self.time_input)
        self.schedule_option.toggled.connect(schedule_fields.setVisible)
        schedule_fields.hide()

        self.calendar = QCalendarWidget()
        self.calendar.setAccessibleName("Schedule calendar")
        self.calendar.setDateRange(QDate(1752, 9, 14), QDate(9999, 12, 31))
        self.date_picker.setDateRange(self.calendar.minimumDate(), self.calendar.maximumDate())
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        weekend = QTextCharFormat()
        weekend.setForeground(QColor("#98432f"))
        for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            self.calendar.setWeekdayTextFormat(day, weekend)
        self._selected_day = self.calendar.selectedDate()
        self._day_heading = QLabel()
        self.calendar.currentPageChanged.connect(self._refresh_schedule)
        self.calendar.selectionChanged.connect(self._change_calendar_date)

        new_button = QPushButton("New memo")
        new_button.setProperty("role", "primary")
        new_button.clicked.connect(self._new_memo)
        save_button = QPushButton("Save")
        save_button.setProperty("role", "primary")
        save_button.clicked.connect(self._save_memo)
        cancel_button = QPushButton("Cancel")
        cancel_button.clicked.connect(self.discard_changes)
        self.delete_button = QPushButton("Delete")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.clicked.connect(self._delete_memo)

        sidebar = QVBoxLayout()
        sidebar.addWidget(new_button)
        saved_heading = QLabel("Saved memos")
        saved_heading.setProperty("role", "heading")
        sidebar.addWidget(saved_heading)
        sidebar.addWidget(self.memo_list)

        actions = QHBoxLayout()
        actions.addWidget(save_button)
        actions.addWidget(cancel_button)
        actions.addStretch()
        actions.addWidget(self.delete_button)

        form = QVBoxLayout()
        editor_heading = QLabel("Memo text")
        editor_heading.setProperty("role", "heading")
        form.addWidget(editor_heading)
        form.addWidget(self.editor)
        form.addWidget(self.schedule_option)
        form.addWidget(schedule_fields)
        form.addLayout(actions)

        schedule = QVBoxLayout()
        calendar_hint = QLabel("Bold dates have schedule memos.")
        calendar_hint.setWordWrap(True)
        schedule.addWidget(calendar_hint)
        self._day_heading.setProperty("role", "heading")
        self._day_heading.setWordWrap(True)
        schedule.addWidget(self._day_heading)
        schedule.addWidget(self.schedule_list)

        editors = QHBoxLayout()
        editors.setSpacing(16)
        editors.addLayout(sidebar, stretch=1)
        editors.addLayout(form, stretch=2)
        self._calendar_panel = QVBoxLayout()
        self._calendar_panel.addWidget(self.calendar)
        self._calendar_panel.addLayout(schedule, stretch=1)
        self._panels = QHBoxLayout()
        self._panels.setSpacing(16)
        self._panels.addLayout(editors, stretch=3)
        self._panels.addLayout(self._calendar_panel, stretch=2)

        self._content = QWidget()
        self._content.setObjectName("memoContent")
        self._content.setLayout(self._panels)
        self._scroll = QScrollArea()
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setWidget(self._content)
        self._scroll.viewport().setAutoFillBackground(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._scroll)
        self._load_memo(None)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Change layout directions in place. Rebuilding the lists would reload the draft.
        narrow = event.size().width() < 790
        direction = QBoxLayout.Direction
        panels = direction.TopToBottom if narrow else direction.LeftToRight
        if self._panels.direction() == panels:
            return
        self._panels.setDirection(panels)
        self._calendar_panel.setDirection(direction.LeftToRight if narrow else direction.TopToBottom)
        self._content.setMinimumHeight(540 if narrow else 0)

    def refresh(self) -> None:
        self._refresh_text_memos()
        self._refresh_schedule()
        if self._loaded_memo is not None:
            memo_list = self.schedule_list if self._loaded_memo.scheduled_at else self.memo_list
            item = memo_list.currentItem()
            self._load_memo(item.data(MEMO_ROLE) if item is not None else None)

    def _refresh_text_memos(self) -> None:
        try:
            memos = list_text_memos(self.database_path)
        except StorageError as error:
            QMessageBox.warning(self, "Could not load memos", str(error))
            return
        self._fill_list(self.memo_list, (Memo(*record) for record in memos))

    def _refresh_schedule(self) -> None:
        year, month = self.calendar.yearShown(), self.calendar.monthShown()
        first_day = date(year, month, 1)
        last_day = date(year, month, monthrange(year, month)[1])
        selected = self._selected_day.toPython()
        self._day_heading.setText(f"Schedule for {selected.isoformat()}")
        try:
            month_memos = list_schedule_memos(self.database_path, first_day, last_day)
            if first_day <= selected <= last_day:
                day_memos = [record for record in month_memos if record[2].date() == selected]
            else:
                day_memos = list_schedule_memos(self.database_path, selected, selected)
        except StorageError as error:
            self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
            self._fill_list(self.schedule_list, ())
            QMessageBox.warning(self, "Could not load schedule memos", str(error))
            return

        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        marker = QTextCharFormat()
        marker.setFontWeight(QFont.Weight.Bold)
        marker.setToolTip("Has schedule memos")
        for scheduled_day in {record[2].date() for record in month_memos}:
            self.calendar.setDateTextFormat(self._qt_date(scheduled_day), marker)
        self._fill_list(self.schedule_list, (Memo(*record) for record in day_memos))

    @staticmethod
    def _qt_date(day: date) -> QDate:
        return QDate(day.year, day.month, day.day)

    def _prepare_date_picker(self) -> None:
        day = QDate.fromString(self.date_input.text(), "yyyy-MM-dd")
        self.date_picker.setSelectedDate(day if day.isValid() else self._selected_day)

    def _pick_date(self, day: QDate) -> None:
        self.date_input.setText(day.toString("yyyy-MM-dd"))
        self.date_button.menu().close()

    def _fill_list(self, memo_list: QListWidget, memos: Iterable[Memo]) -> None:
        with QSignalBlocker(memo_list):
            memo_list.clear()
            for memo in memos:
                item = QListWidgetItem()
                self._set_item_memo(item, memo)
                memo_list.addItem(item)
            self._restore_list_selection(memo_list)

    @staticmethod
    def _set_item_memo(item: QListWidgetItem, memo: Memo) -> None:
        preview = " ".join(memo.body.split())
        if len(preview) > 72:
            preview = preview[:69] + "..."
        if memo.scheduled_at is not None:
            preview = f"{memo.scheduled_at:%H:%M}  {preview}"
        item.setText(preview)
        item.setToolTip(escape(preview))
        item.setData(MEMO_ROLE, memo)

    def _loaded_row(self, memo_list: QListWidget) -> int:
        if self._loaded_memo is not None:
            for row in range(memo_list.count()):
                if memo_list.item(row).data(MEMO_ROLE).id == self._loaded_memo.id:
                    return row
        return -1

    def _restore_list_selection(self, memo_list: QListWidget) -> None:
        with QSignalBlocker(memo_list):
            row = self._loaded_row(memo_list)
            memo_list.setCurrentRow(row)
            if row == -1:
                memo_list.clearSelection()

    def _change_calendar_date(self) -> None:
        new_day = self.calendar.selectedDate()
        if new_day == self._selected_day:
            return

        scheduled = self.schedule_option.isChecked()
        if scheduled and not self._confirm_discard():
            with QSignalBlocker(self.calendar):
                self.calendar.setSelectedDate(self._selected_day)
            self._refresh_schedule()
            return

        self._selected_day = new_day
        if scheduled:
            self._load_memo(None)
        else:
            self.date_input.setText(new_day.toString("yyyy-MM-dd"))
        self._refresh_schedule()

    def _schedule_value(self) -> datetime | None:
        if not self.schedule_option.isChecked():
            return None
        date_text = self.date_input.text()
        day = QDate.fromString(date_text, "yyyy-MM-dd")
        if (
            not day.isValid()
            or day.toString("yyyy-MM-dd") != date_text
            or not self.calendar.minimumDate() <= day <= self.calendar.maximumDate()
        ):
            raise ValueError("Enter a valid date in YYYY-MM-DD format.")

        time_text = self.time_input.text()
        clock = QTime.fromString(time_text, "HH:mm")
        if not clock.isValid() or clock.toString("HH:mm") != time_text:
            raise ValueError("Enter a valid time in 24-hour HH:mm format.")

        saved = self._loaded_memo.scheduled_at if self._loaded_memo else None
        if saved and saved.strftime("%Y-%m-%d %H:%M") == f"{date_text} {time_text}":
            return saved
        return datetime.combine(day.toPython(), clock.toPython())

    def _has_unsaved_changes(self) -> bool:
        if self.editor.document().isModified():
            return True
        saved = self._loaded_memo.scheduled_at if self._loaded_memo else None
        if saved is None:
            return self.schedule_option.isChecked()
        return (
            self.date_input.text() != saved.date().isoformat()
            or self.time_input.text() != saved.strftime("%H:%M")
        )

    def discard_changes(self) -> bool:
        if not self._confirm_discard():
            return False
        if self._has_unsaved_changes():
            self._load_memo(self._loaded_memo)
        return True

    def _confirm_discard(self) -> bool:
        if not self._has_unsaved_changes():
            return True
        answer = QMessageBox.warning(
            self,
            "Unsaved memo",
            "Discard your unsaved memo changes?",
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Discard

    def _select_memo(self, memo_list: QListWidget) -> None:
        item = memo_list.currentItem()
        if item is None or item.data(MEMO_ROLE) == self._loaded_memo:
            return
        if self._confirm_discard():
            self._load_memo(item.data(MEMO_ROLE))
        else:
            self._restore_list_selection(memo_list)

    def _new_memo(self) -> None:
        if self._confirm_discard():
            self._load_memo(None)
            self.editor.setFocus()

    def _load_memo(self, memo: Memo | None) -> None:
        self._loaded_memo = memo
        self.editor.setPlainText(memo.body if memo is not None else "")
        self.editor.document().setModified(False)
        scheduled_at = memo.scheduled_at if memo is not None else None
        self.schedule_option.setEnabled(memo is None)
        self.schedule_option.setChecked(scheduled_at is not None)
        if scheduled_at is not None:
            self.date_input.setText(scheduled_at.date().isoformat())
            self.time_input.setText(scheduled_at.strftime("%H:%M"))
        else:
            self.date_input.setText(self._selected_day.toString("yyyy-MM-dd"))
            self.time_input.setText(QTime.currentTime().toString("HH:mm"))
        self.delete_button.setEnabled(memo is not None)
        self._restore_list_selection(self.memo_list)
        self._restore_list_selection(self.schedule_list)

    def _save_memo(self) -> None:
        body = self.editor.toPlainText()
        memo = self._loaded_memo
        try:
            scheduled_at = self._schedule_value()
            if scheduled_at is None:
                if memo is None:
                    memo_id = create_text_memo(self.database_path, body)
                else:
                    memo_id = memo.id
                    update_text_memo(self.database_path, memo_id, body)
            elif memo is None:
                memo_id = create_schedule_memo(self.database_path, body, scheduled_at)
            else:
                memo_id = memo.id
                update_schedule_memo(self.database_path, memo_id, body, scheduled_at)
        except (ValueError, StorageError) as error:
            QMessageBox.warning(self, "Could not save memo", str(error))
            self.editor.setFocus()
            return

        saved = Memo(memo_id, body, scheduled_at)
        self._loaded_memo = saved
        self.editor.document().setModified(False)
        self.schedule_option.setEnabled(False)
        self.delete_button.setEnabled(True)
        if scheduled_at is None:
            row = self._loaded_row(self.memo_list)
            item = self.memo_list.item(row) if row >= 0 else QListWidgetItem()
            self._set_item_memo(item, saved)
            if row == -1:
                with QSignalBlocker(self.memo_list):
                    self.memo_list.insertItem(0, item)
            self._restore_list_selection(self.memo_list)
        else:
            self._selected_day = self._qt_date(scheduled_at.date())
            with QSignalBlocker(self.calendar):
                self.calendar.setSelectedDate(self._selected_day)
                self.calendar.setCurrentPage(scheduled_at.year, scheduled_at.month)
            self._refresh_schedule()

    def _delete_memo(self) -> None:
        memo = self._loaded_memo
        if memo is None:
            return

        answer = QMessageBox.question(
            self,
            "Delete memo",
            "Delete this memo and any unsaved changes to it?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            if memo.scheduled_at is None:
                delete_text_memo(self.database_path, memo.id)
            else:
                delete_schedule_memo(self.database_path, memo.id)
        except StorageError as error:
            QMessageBox.warning(self, "Could not delete memo", str(error))
            return

        if memo.scheduled_at is None:
            row = self._loaded_row(self.memo_list)
            if row >= 0:
                with QSignalBlocker(self.memo_list):
                    self.memo_list.takeItem(row)
        self._load_memo(None)
        if memo.scheduled_at is not None:
            self._refresh_schedule()
