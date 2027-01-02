import os
import re
import shutil
import sqlite3
import stat
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from PySide6.QtCore import QFile, QIODevice
from PySide6.QtPdf import QPdfDocument

from .storage import (
    DOCUMENT_QUERY,
    Document,
    StorageError,
    add_document,
    check_pending_removal,
    document_transaction,
    finish_document_removal,
    list_documents,
)


class PasswordRequired(StorageError):
    """Qt PDF needs a password to open this document."""


def _managed_directory(database_path: Path) -> Path:
    try:
        directory = database_path.parent.resolve(strict=True) / "documents"
        if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
            raise StorageError("MyDesk needs a local documents folder without links or junctions.")
        if directory.resolve(strict=True) != directory:
            raise StorageError("MyDesk could not verify the managed documents folder.")
    except OSError as error:
        raise StorageError(f"Could not access the documents folder.\n\n{error}") from error
    return directory


def _check_file(path: Path) -> os.stat_result | None:
    """Check the directory entry itself before reading or removing a managed file."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or path.resolve(strict=True).parent != path.parent
    ):
        raise StorageError("MyDesk refused to use a linked or unsafe document file.")
    return info


def _file_identity(info: os.stat_result | None) -> tuple[int, int]:
    volume = getattr(info, "st_dev", None)
    file_id = getattr(info, "st_ino", None)
    if type(volume) is not int or type(file_id) is not int or volume <= 0 or file_id <= 0:
        raise StorageError("MyDesk could not verify the file identity. Files were preserved.")
    return volume, file_id


def _read_marker(marker: Path) -> tuple[str, tuple[int, int]]:
    name = re.fullmatch(r"\.mydesk-([0-9a-f]{32})\.import", marker.name)
    info = _check_file(marker)
    if name and info is not None and info.st_size <= 128:
        with marker.open("rb") as receipt:
            if _file_identity(os.fstat(receipt.fileno())) == _file_identity(info):
                record = re.fullmatch(
                    rb"v1:([0-9a-f]{32}):([1-9][0-9]{0,38}):([1-9][0-9]{0,38})\n",
                    receipt.read(129),
                )
                if record and record[1].decode("ascii") == name[1]:
                    return name[1], (int(record[2]), int(record[3]))
    raise StorageError(f"Invalid or legacy import marker {marker.name}. Files were preserved for inspection.")


def managed_path(database_path: Path, document: Document) -> Path:
    if not re.fullmatch(r"documents/[0-9a-f]{32}\.pdf", document.relative_path):
        raise StorageError("This document has an unsafe managed path.")
    path = _managed_directory(database_path) / Path(document.relative_path).name
    try:
        _check_file(path)
    except OSError as error:
        raise StorageError(f"Could not inspect the managed PDF.\n\n{error}") from error
    return path


def open_pdf(pdf: QPdfDocument, device: QFile, password: str = "") -> None:
    if not device.open(QIODevice.OpenModeFlag.ReadOnly):
        raise StorageError("The PDF is missing or cannot be read.")
    pdf.setPassword(password)
    pdf.load(device)
    result = pdf.error()
    if result == QPdfDocument.Error.IncorrectPassword:
        raise PasswordRequired("The PDF requires a password." if not password else "Incorrect PDF password.")
    if result == QPdfDocument.Error.FileNotFound:
        raise StorageError("The PDF is missing or cannot be read.")
    if pdf.status() != QPdfDocument.Status.Ready or pdf.pageCount() < 1:
        raise StorageError("This PDF is invalid, damaged, or unsupported.")


def _copy_and_validate(source: Path, temporary: Path, password: str, receipt: BinaryIO, token: str) -> None:
    try:
        with source.open("rb") as original, temporary.open("xb") as copy:
            # Record the identity of the open file before copying any bytes. Rename preserves it.
            volume, file_id = _file_identity(os.fstat(copy.fileno()))
            receipt.write(f"v1:{token}:{volume}:{file_id}\n".encode("ascii"))
            receipt.flush()
            os.fsync(receipt.fileno())
            shutil.copyfileobj(original, copy)
            copy.flush()
            os.fsync(copy.fileno())
    except OSError as error:
        raise StorageError(f"Could not copy the PDF. Check the file and available disk space.\n\n{error}") from error
    device = QFile(str(temporary))
    pdf = QPdfDocument()
    try:
        open_pdf(pdf, device, password)
    finally:
        pdf.close()
        device.close()


def _recover_import(
    connection: sqlite3.Connection, marker: Path, *, staging_only: bool = False
) -> Document | None:
    token, identity = _read_marker(marker)
    relative_path = f"documents/{token}.pdf"
    committed = connection.execute(
        DOCUMENT_QUERY + " WHERE d.relative_path = ?",
        (relative_path,),
    ).fetchone()
    temporary = marker.with_suffix(".part")
    final = marker.parent / f"{token}.pdf"
    staged = _check_file(temporary)
    saved = _check_file(final)
    # A crash can leave the copy under either name. Check both entries before any cleanup.
    if staged is not None and committed is None and (saved is None or staging_only):
        owned = temporary
        info = staged
    elif not staging_only and staged is None and saved is not None:
        owned = final
        info = saved
    else:
        raise StorageError(f"Cannot verify the import for {marker.name}. Files were preserved for inspection.")
    if _file_identity(info) != identity:
        raise StorageError(f"File identity mismatch for {marker.name}. Files were preserved for inspection.")
    if committed is None:
        owned.unlink()
    marker.unlink()
    return Document(*committed) if committed else None


def import_pdf(
    database_path: Path, source: Path, password: str = "", *, collection_id: int | None = None
) -> Document:
    directory = _managed_directory(database_path)
    if source.suffix.lower() != ".pdf":
        raise StorageError("Choose a PDF file with a .pdf extension.")
    try:
        if not source.is_file():
            raise StorageError("The source PDF is missing or cannot be read.")
        if source.resolve(strict=True).is_relative_to(directory):
            raise StorageError("Choose an original PDF outside the managed documents folder.")
    except OSError as error:
        raise StorageError(f"Could not read the source PDF.\n\n{error}") from error

    token = uuid4().hex
    marker = directory / f".mydesk-{token}.import"
    temporary = marker.with_suffix(".part")
    final = directory / f"{token}.pdf"
    marked = False
    renamed = False
    try:
        with document_transaction(database_path) as connection:
            relative_path = f"documents/{final.name}"
            reserved = connection.execute(
                "SELECT 1 FROM documents WHERE relative_path = ?", (relative_path,)
            ).fetchone()
            if reserved or final.exists(follow_symlinks=False) or temporary.exists(follow_symlinks=False):
                raise StorageError("The generated document name is already in use. Try again.")
            with marker.open("xb") as receipt:
                marked = True
                _copy_and_validate(source, temporary, password, receipt, token)
            try:
                temporary.rename(final)
                renamed = True
            except OSError as error:
                raise StorageError(f"Could not save the managed PDF.\n\n{error}") from error
            document = add_document(connection, source.stem.strip() or source.name, relative_path, collection_id)
    except StorageError as error:
        if marked:
            # A failed commit can have an uncertain outcome. Recheck under a fresh lock.
            try:
                with document_transaction(database_path) as connection:
                    committed = _recover_import(connection, marker, staging_only=not renamed)
                if committed is not None:
                    return committed
            except StorageError as recovery_error:
                raise StorageError(
                    f"{error}\n\nCheck the library before retrying. Import recovery is pending.\n{recovery_error}"
                ) from recovery_error
        raise

    try:
        # After a successful commit, only the marker can be removed.
        if marker.exists(follow_symlinks=False):
            if _read_marker(marker) != (token, _file_identity(_check_file(final))):
                raise StorageError("The import marker does not match the saved PDF. Files were preserved.")
            marker.unlink(missing_ok=True)
    except (OSError, StorageError) as error:
        raise StorageError(f"The PDF was imported. Cleanup is pending.\n\n{error}") from error
    return document


def _finish_removal(connection: sqlite3.Connection, database_path: Path, document: Document) -> None:
    check_pending_removal(connection, document)
    path = managed_path(database_path, document)
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        raise StorageError(f"Could not remove the PDF. Close any other viewer and retry.\n\n{error}") from error
    finish_document_removal(connection, document)


def retry_removal(database_path: Path, document: Document) -> None:
    with document_transaction(database_path) as connection:
        _finish_removal(connection, database_path, document)


def recover_documents(database_path: Path) -> list[str]:
    """Retry only recorded work. A busy database leaves active imports untouched."""
    errors = []
    directory = _managed_directory(database_path)
    with document_transaction(database_path) as connection:
        for marker in directory.iterdir():
            if not marker.name.startswith(".mydesk-") or marker.suffix != ".import":
                continue
            try:
                _recover_import(connection, marker)
            except (OSError, StorageError) as error:
                errors.append(f"Import cleanup is pending. {error}")
    for document in list_documents(database_path):
        if document.pending_delete:
            try:
                retry_removal(database_path, document)
            except StorageError as error:
                errors.append(f"Removal of {document.title} is pending. {error}")
    return errors
