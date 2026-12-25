import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from .storage import StorageError, default_data_directory, initialize_storage
from .window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("MyDesk")

    try:
        database_path = initialize_storage(default_data_directory())
    except StorageError as error:
        QMessageBox.critical(None, "MyDesk could not start", str(error))
        return 1

    window = MainWindow(database_path)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
