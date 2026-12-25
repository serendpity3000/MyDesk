from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)


MODULE_TITLES = ("Memos and Schedule", "Notebooks", "Documents", "Focus")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MyDesk")
        self.resize(900, 580)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 20, 24, 24)

        self.navigation = QWidget()
        navigation_layout = QHBoxLayout(self.navigation)
        navigation_layout.setContentsMargins(0, 0, 0, 0)
        self.navigation_buttons = QButtonGroup(self)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._make_desk())

        for index, title in enumerate(("Desk", *MODULE_TITLES)):
            button = QPushButton(title)
            button.setCheckable(True)
            self.navigation_buttons.addButton(button, index)
            navigation_layout.addWidget(button)
            if index:
                self.pages.addWidget(self._make_placeholder(title))

        navigation_layout.addStretch()
        self.navigation_buttons.idClicked.connect(self._show_page)

        layout.addWidget(self.navigation)
        layout.addWidget(self.pages, stretch=1)
        self.setCentralWidget(central)
        self._show_page(0)

    def _make_desk(self) -> QWidget:
        desk = QWidget()
        desk.setObjectName("desk")
        desk.setStyleSheet("#desk { background-color: #f5ede1; } #desk QLabel { color: #26221c; }")
        layout = QVBoxLayout(desk)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(self._heading("MyDesk"))

        tiles = QGridLayout()
        tiles.setSpacing(16)
        for position, title in enumerate(MODULE_TITLES):
            button = QPushButton(title)
            button.setMinimumHeight(64)
            button.clicked.connect(lambda _checked=False, page=position + 1: self._show_page(page))
            row, column = divmod(position, 2)
            tiles.addWidget(button, row, column)

        layout.addLayout(tiles)
        layout.addStretch()
        return desk

    @staticmethod
    def _make_placeholder(title: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(MainWindow._heading(title))
        layout.addWidget(QLabel("This module is under development."))
        layout.addStretch()
        return page

    @staticmethod
    def _heading(text: str) -> QLabel:
        label = QLabel(text)
        font = label.font()
        font.setPointSize(20)
        font.setBold(True)
        label.setFont(font)
        return label

    def _show_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        self.navigation.setVisible(index != 0)
        self.navigation_buttons.button(index).setChecked(True)
