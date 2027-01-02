"""Shared Qt styles for the workspace. Native dialogs keep their system appearance."""

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)


class WorkspaceList(QListWidget):
    """Fit previews to the sidebar as it changes width."""

    def __init__(self) -> None:
        super().__init__()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)


class CollectionSidebar(QWidget):
    """Shared collection controls. Virtual rows have no management actions."""

    create_requested = Signal(str)
    rename_requested = Signal(int, str)
    delete_requested = Signal(int)

    def __init__(self, contents: str) -> None:
        super().__init__()
        self.contents = contents
        self.items = WorkspaceList()
        self.items.setAccessibleName(f"{contents.capitalize()} collections")
        self.items.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.items.customContextMenuRequested.connect(self._show_menu)
        self.shortcut = QShortcut(QKeySequence("Shift+F10"), self.items)
        self.shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.shortcut.activated.connect(self._keyboard_menu)
        plus = QPixmap(18, 18)
        plus.fill(Qt.GlobalColor.transparent)
        painter = QPainter(plus)
        painter.setPen(QPen(QColor("#233b39"), 2))
        painter.drawLine(3, 9, 15, 9)
        painter.drawLine(9, 3, 9, 15)
        painter.end()
        self.add_button = QPushButton(QIcon(plus), "")
        self.add_button.setFixedSize(34, 34)
        self.add_button.setAccessibleName("New collection")
        self.add_button.setToolTip("New collection")
        self.add_button.clicked.connect(self._create)
        heading = QLabel("Collections")
        heading.setProperty("role", "heading")
        header = QHBoxLayout()
        header.addWidget(heading, stretch=1)
        header.addWidget(self.add_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addWidget(self.items)

    def _create(self) -> None:
        name, accepted = QInputDialog.getText(self, "New collection", "Collection name")
        if accepted:
            self.create_requested.emit(name)

    def _keyboard_menu(self) -> None:
        item = self.items.currentItem()
        if item:
            self._show_menu(self.items.visualItemRect(item).center())

    def _show_menu(self, point) -> None:
        item = self.items.itemAt(point)
        if item:
            menu = self.collection_menu(item)
            if menu:
                menu.exec(self.items.viewport().mapToGlobal(point))
                menu.deleteLater()

    def collection_menu(self, item: QListWidgetItem) -> QMenu | None:
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key:
            return None
        name = item.text()
        menu = QMenu(self.items)
        menu.addAction("Rename", lambda: self._rename(key, name))
        menu.addAction("Delete", lambda: self._delete(key, name))
        return menu

    def _rename(self, key: int, name: str) -> None:
        value, accepted = QInputDialog.getText(self, "Rename collection", "Collection name", text=name)
        if accepted:
            self.rename_requested.emit(key, value)

    def _delete(self, key: int, name: str) -> None:
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(
            self, "Delete collection", f'Delete "{name}"? Its {self.contents} will remain in All.',
            buttons.Yes | buttons.Cancel, buttons.Cancel,
        ) == buttons.Yes:
            self.delete_requested.emit(key)


class TitleLabel(QLabel):
    """Keep long user titles from pushing actions out of the window."""

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "heading")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(escape(text))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, text)


WORKSPACE_STYLE = """
QWidget#workspace {
    background: #f6f2e9;
    color: #233b39;
}
#workspace QLabel, #workspace QCheckBox {
    color: #233b39;
}
#workspace QScrollArea, #workspace QWidget#memoContent {
    background: #f6f2e9;
}
#workspace QLabel[role="heading"] {
    font-size: 12pt;
    font-weight: 600;
}
#workspace QLabel[role="status"] {
    color: #914126;
}
#workspace QPushButton {
    background: #fffdf8;
    color: #233b39;
    border: 2px solid #b6bdb4;
    border-radius: 7px;
    padding: 5px 12px;
    min-height: 20px;
    font-weight: 600;
}
#workspace QPushButton:hover {
    border-color: #347c74;
    background: #e2efe9;
}
#workspace QPushButton:pressed {
    background: #c9e3dc;
}
#workspace QPushButton[role="primary"], #workspace QPushButton:checked {
    background: #21665f;
    color: #ffffff;
    border-color: #21665f;
}
#workspace QPushButton[role="primary"]:hover, #workspace QPushButton:checked:hover {
    background: #18534e;
}
#workspace QPushButton[role="danger"] {
    color: #943f2d;
    border-color: #d5b2a3;
}
#workspace QPushButton[role="danger"]:hover {
    background: #fbe7df;
}
#workspace QPushButton:disabled, #workspace QLineEdit:disabled, #workspace QPlainTextEdit:disabled {
    background: #ebe9e2;
    color: #626960;
    border-color: #d5d5cc;
}
#workspace QPlainTextEdit, #workspace QLineEdit, #workspace QListWidget, #workspace QComboBox {
    background: #fffdf8;
    color: #233b39;
    border: 2px solid #c6ccc1;
    border-radius: 6px;
    padding: 5px;
    selection-background-color: #21665f;
    selection-color: #ffffff;
}
#workspace QLineEdit, #workspace QComboBox {
    min-height: 20px;
}
#workspace QToolButton#pickDate {
    background: #fffdf8;
    color: #233b39;
    border: 2px solid #b6bdb4;
    border-radius: 6px;
    padding: 5px 16px 5px 9px;
    min-height: 20px;
}
#workspace QToolButton#pickDate:hover {
    background: #e2efe9;
}
#workspace QToolButton#pickDate::menu-indicator {
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 5px;
}
#workspace QListWidget::item {
    padding: 7px 6px;
    margin: 2px;
    border-radius: 4px;
}
#workspace QListWidget#shelf::item {
    border-left: 5px solid #ad7146;
}
#workspace QListWidget::item:hover {
    background: #eee9de;
}
#workspace QListWidget::item:selected {
    background: #21665f;
    color: #ffffff;
}
#workspace QPushButton:focus, #workspace QLineEdit:focus, #workspace QPlainTextEdit:focus,
#workspace QListWidget:focus, #workspace QComboBox:focus, #workspace QToolButton#pickDate:focus {
    border: 2px solid #994818;
}
#workspace QPushButton[role="primary"]:focus, #workspace QPushButton:checked:focus {
    border: 2px solid #f2bd58;
}
#workspace QCalendarWidget QAbstractItemView {
    background: #fffdf8;
    color: #233b39;
    selection-background-color: #21665f;
    selection-color: #ffffff;
}
#workspace QCalendarWidget QWidget#qt_calendar_navigationbar {
    background: #d4e7df;
}
#workspace QCalendarWidget QToolButton {
    color: #233b39;
    background: transparent;
    padding: 3px;
}
#workspace QCalendarWidget QToolButton:hover {
    background: #b8d8ce;
}
#workspace QCalendarWidget QToolButton:focus {
    background: #b8d8ce;
    border: 2px solid #155a55;
}
#workspace QSlider::groove:horizontal {
    height: 6px;
    background: #d2d7cc;
    border-radius: 3px;
}
#workspace QSlider::sub-page:horizontal {
    background: #347c74;
    border-radius: 3px;
}
#workspace QSlider::handle:horizontal {
    background: #21665f;
    width: 16px;
    margin: -6px 0;
    border-radius: 8px;
}
#workspace QSlider:focus {
    border: 2px solid #994818;
    border-radius: 6px;
}
#workspace QSlider {
    min-height: 24px;
    border: 2px solid transparent;
}
#workspace QWidget#focusNotice {
    background: #dcebe2;
    border-radius: 8px;
}
"""
