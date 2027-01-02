import ctypes
import sys
from ctypes import wintypes

from PySide6.QtWidgets import QApplication, QMessageBox

from mydesk.storage import StorageError, UpgradeRequired, default_data_directory, initialize_storage
from mydesk.typography import install_application_font
from mydesk.window import MainWindow


def _other_mydesk_window_open() -> bool:
    if sys.platform != "win32":
        return False
    # Explorer can also have a window titled MyDesk when the project folder is open.
    user32 = ctypes.windll.user32
    user32.FindWindowExW.argtypes = (
        wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR
    )
    user32.FindWindowExW.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    class_name = ctypes.create_unicode_buffer(256)
    window = user32.FindWindowExW(None, None, None, "MyDesk")
    while window:
        if not user32.GetClassNameW(window, class_name, len(class_name)):
            raise StorageError("MyDesk could not check for other open windows. Please retry.")
        if class_name.value.startswith("Qt"):
            return True
        window = user32.FindWindowExW(None, window, None, "MyDesk")
    return False


def _confirm_upgrade() -> bool:
    # An idle older window can still hold a draft even when SQLite has no open connection.
    if _other_mydesk_window_open():
        raise StorageError("Close the other MyDesk window before upgrading the database.")
    answer = QMessageBox.question(
        None,
        "Upgrade MyDesk database",
        "Close all other MyDesk instances before upgrading. MyDesk will create and verify "
        "a backup in the data folder before changing the database.\n\n"
        "Have you closed all other MyDesk instances?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False
    if _other_mydesk_window_open():
        raise StorageError("Close the other MyDesk window before upgrading the database.")
    return True


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("MyDesk")
    install_application_font(app)

    try:
        data_directory = default_data_directory()
        try:
            database_path = initialize_storage(data_directory)
        except UpgradeRequired:
            if not _confirm_upgrade():
                return 1
            database_path = initialize_storage(data_directory, allow_upgrade=True)
    except StorageError as error:
        QMessageBox.critical(None, "MyDesk could not start", str(error))
        return 1

    window = MainWindow(database_path)
    window.show()
    window.document_view.recover()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
