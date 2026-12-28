import os
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from itertools import zip_longest
from pathlib import Path


SCHEMA_VERSION = 3
MEMOS_SCHEMA = """CREATE TABLE memos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    body TEXT NOT NULL,
    scheduled_at TEXT
)"""
NOTEBOOKS_SCHEMA = """CREATE TABLE notebooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT ''
)"""
SCHEMA_STATEMENTS = (
    MEMOS_SCHEMA,
    NOTEBOOKS_SCHEMA,
    """CREATE TABLE documents (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'Uncategorized',
        relative_path TEXT NOT NULL UNIQUE,
        pending_delete INTEGER NOT NULL DEFAULT 0 CHECK (pending_delete IN (0, 1))
    )""",
)


class StorageError(Exception):
    """A storage problem that MyDesk can show to the user."""


class UpgradeRequired(StorageError):
    """The owner must confirm that older MyDesk instances are closed."""


def default_data_directory() -> Path:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local_app_data.is_absolute():
        raise StorageError("Windows did not provide a valid local application data folder.")
    return local_app_data / "MyDesk"


def _check_schema(connection: sqlite3.Connection) -> int:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise StorageError("This database needs a newer version of MyDesk.")
    if version in (1, 2, SCHEMA_VERSION):
        return version

    existing_object = connection.execute(
        "SELECT 1 FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT 1"
    ).fetchone()
    if version != 0 or existing_object is not None:
        raise StorageError("MyDesk could not recognize the existing database schema.")
    return version


def _backup_database(database_path: Path, version: int) -> None:
    # The writer holds a reserved lock. A separate reader can still copy the committed database.
    with tempfile.NamedTemporaryFile(
        dir=database_path.parent, prefix=f"mydesk-v{version}-", suffix=".sqlite3", delete=False
    ) as backup_file:
        backup_path = Path(backup_file.name)

    source_uri = f"{database_path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as source:
        with closing(sqlite3.connect(backup_path)) as backup:
            source.backup(backup)
        with closing(sqlite3.connect(backup_path)) as backup:
            if (
                backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or backup.execute("PRAGMA user_version").fetchone() != (version,)
                or any(a != b for a, b in zip_longest(backup.iterdump(), source.iterdump()))
            ):
                raise StorageError(f"MyDesk could not verify the version {version} database backup.")


def _migrate_memos(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE memos RENAME TO memos_v1")
    connection.execute(MEMOS_SCHEMA)
    connection.execute(
        "INSERT INTO memos (id, body, scheduled_at) SELECT id, body, scheduled_at FROM memos_v1"
    )
    connection.execute("DROP TABLE memos_v1")


def _migrate_notebooks(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE notebooks RENAME TO notebooks_old")
    connection.execute(NOTEBOOKS_SCHEMA)
    connection.execute(
        "INSERT INTO notebooks (id, title, body) SELECT id, title, body FROM notebooks_old"
    )
    connection.execute("DROP TABLE notebooks_old")


def initialize_storage(data_directory: Path, *, allow_upgrade: bool = False) -> Path:
    database_path = data_directory / "mydesk.sqlite3"
    documents_directory = data_directory / "documents"
    try:
        if database_path.exists():
            read_only_uri = f"{database_path.resolve().as_uri()}?mode=ro"
            with closing(sqlite3.connect(read_only_uri, uri=True)) as connection:
                version = _check_schema(connection)
            if version == SCHEMA_VERSION:
                documents_directory.mkdir(exist_ok=True)
                return database_path
            if version in (1, 2) and not allow_upgrade:
                raise UpgradeRequired("Close all older MyDesk instances before upgrading.")

        documents_directory.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database_path, isolation_level=None)) as connection:
            # Serialize first launches and recheck the version after taking the write lock.
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                version = _check_schema(connection)
                if version == 0:
                    for statement in SCHEMA_STATEMENTS:
                        connection.execute(statement)
                elif version in (1, 2):
                    if not allow_upgrade:
                        raise UpgradeRequired("Close all older MyDesk instances before upgrading.")
                    _backup_database(database_path, version)
                    if version == 1:
                        _migrate_memos(connection)
                    _migrate_notebooks(connection)
                if version != SCHEMA_VERSION:
                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    except (OSError, sqlite3.Error) as error:
        raise StorageError(f"MyDesk could not prepare storage at {data_directory}.\n\n{error}") from error

    return database_path


@contextmanager
def _data_connection(
    database_path: Path, resource: str, *, timeout: float = 5.0
) -> Iterator[sqlite3.Connection]:
    try:
        database_uri = f"{database_path.resolve().as_uri()}?mode=rw"
        with closing(sqlite3.connect(database_uri, uri=True, timeout=timeout)) as connection, connection:
            yield connection
    except (OSError, sqlite3.Error) as error:
        raise StorageError(f"MyDesk could not access the {resource} database.\n\n{error}") from error


def list_text_memos(database_path: Path) -> list[tuple[int, str]]:
    with _data_connection(database_path, "memo") as connection:
        return connection.execute(
            "SELECT id, body FROM memos WHERE scheduled_at IS NULL ORDER BY id DESC"
        ).fetchall()


def _validate_memo_body(body: str) -> None:
    if not body.strip():
        raise ValueError("Enter some memo text before saving.")


def create_text_memo(database_path: Path, body: str) -> int:
    _validate_memo_body(body)
    with _data_connection(database_path, "memo") as connection:
        cursor = connection.execute("INSERT INTO memos (body) VALUES (?)", (body,))
        return cursor.lastrowid


def update_text_memo(database_path: Path, memo_id: int, body: str) -> None:
    _validate_memo_body(body)
    with _data_connection(database_path, "memo") as connection:
        updated = connection.execute(
            "UPDATE memos SET body = ? WHERE id = ? AND scheduled_at IS NULL", (body, memo_id)
        )
        if updated.rowcount == 0:
            raise StorageError("This text memo is no longer available.")


def delete_text_memo(database_path: Path, memo_id: int) -> None:
    with _data_connection(database_path, "memo") as connection:
        deleted = connection.execute(
            "DELETE FROM memos WHERE id = ? AND scheduled_at IS NULL", (memo_id,)
        )
        if deleted.rowcount == 0:
            raise StorageError("This text memo is no longer available.")


def list_schedule_memos(
    database_path: Path, first_day: date, last_day: date
) -> list[tuple[int, str, datetime]]:
    """Return schedule memos between two inclusive local calendar dates."""
    start = first_day.isoformat()
    end = datetime.combine(last_day, time.max).isoformat()
    with _data_connection(database_path, "memo") as connection:
        rows = connection.execute(
            """SELECT id, body, scheduled_at FROM memos
               WHERE scheduled_at BETWEEN ? AND ?
               ORDER BY scheduled_at, id""",
            (start, end),
        ).fetchall()
    try:
        return [
            (memo_id, body, datetime.fromisoformat(scheduled_at))
            for memo_id, body, scheduled_at in rows
        ]
    except ValueError as error:
        raise StorageError("A saved schedule memo has an invalid date or time.") from error


def _local_schedule_time(scheduled_at: datetime) -> str:
    if not isinstance(scheduled_at, datetime) or scheduled_at.tzinfo is not None:
        raise ValueError("Choose a valid local date and time for this memo.")
    return scheduled_at.isoformat(timespec="seconds")


def create_schedule_memo(database_path: Path, body: str, scheduled_at: datetime) -> int:
    _validate_memo_body(body)
    local_time = _local_schedule_time(scheduled_at)
    with _data_connection(database_path, "memo") as connection:
        cursor = connection.execute(
            "INSERT INTO memos (body, scheduled_at) VALUES (?, ?)", (body, local_time)
        )
        return cursor.lastrowid


def update_schedule_memo(database_path: Path, memo_id: int, body: str, scheduled_at: datetime) -> None:
    _validate_memo_body(body)
    local_time = _local_schedule_time(scheduled_at)
    with _data_connection(database_path, "memo") as connection:
        updated = connection.execute(
            "UPDATE memos SET body = ?, scheduled_at = ? WHERE id = ? AND scheduled_at IS NOT NULL",
            (body, local_time, memo_id),
        )
        if updated.rowcount == 0:
            raise StorageError("This schedule memo is no longer available.")


def delete_schedule_memo(database_path: Path, memo_id: int) -> None:
    with _data_connection(database_path, "memo") as connection:
        deleted = connection.execute(
            "DELETE FROM memos WHERE id = ? AND scheduled_at IS NOT NULL", (memo_id,)
        )
        if deleted.rowcount == 0:
            raise StorageError("This schedule memo is no longer available.")


def list_notebooks(database_path: Path) -> list[tuple[int, str]]:
    with _data_connection(database_path, "notebook") as connection:
        return connection.execute("SELECT id, title FROM notebooks ORDER BY id DESC").fetchall()


def load_notebook(database_path: Path, notebook_id: int) -> tuple[str, str]:
    with _data_connection(database_path, "notebook") as connection:
        row = connection.execute(
            "SELECT title, body FROM notebooks WHERE id = ?", (notebook_id,)
        ).fetchone()
        if row is None:
            raise StorageError("This notebook is no longer available.")
        return row


def _notebook_title(title: str) -> str:
    title = title.strip()
    if not title:
        raise ValueError("Enter a notebook title.")
    return title


def create_notebook(database_path: Path, title: str) -> int:
    with _data_connection(database_path, "notebook") as connection:
        cursor = connection.execute(
            "INSERT INTO notebooks (title) VALUES (?)", (_notebook_title(title),)
        )
        return cursor.lastrowid


def rename_notebook(database_path: Path, notebook_id: int, title: str) -> None:
    with _data_connection(database_path, "notebook") as connection:
        updated = connection.execute(
            "UPDATE notebooks SET title = ? WHERE id = ?", (_notebook_title(title), notebook_id)
        )
        if updated.rowcount == 0:
            raise StorageError("This notebook is no longer available.")


def save_notebook(database_path: Path, notebook_id: int, body: str) -> None:
    with _data_connection(database_path, "notebook") as connection:
        updated = connection.execute(
            "UPDATE notebooks SET body = ? WHERE id = ?", (body, notebook_id)
        )
        if updated.rowcount == 0:
            raise StorageError("This notebook is no longer available.")


def delete_notebook(database_path: Path, notebook_id: int) -> None:
    with _data_connection(database_path, "notebook") as connection:
        deleted = connection.execute("DELETE FROM notebooks WHERE id = ?", (notebook_id,))
        if deleted.rowcount == 0:
            raise StorageError("This notebook is no longer available.")


@dataclass(frozen=True)
class Document:
    id: int
    title: str
    category: str
    relative_path: str
    pending_delete: bool = False


@contextmanager
def document_transaction(database_path: Path) -> Iterator[sqlite3.Connection]:
    """Serialize changes to the library and its files across MyDesk instances."""
    with _data_connection(database_path, "document", timeout=0.2) as connection:
        connection.execute("BEGIN IMMEDIATE")
        yield connection


def list_documents(database_path: Path) -> list[Document]:
    with _data_connection(database_path, "document") as connection:
        rows = connection.execute(
            """SELECT id, title, category, relative_path, pending_delete
               FROM documents ORDER BY title COLLATE NOCASE, id"""
        )
        return [Document(*row) for row in rows]


def add_document(connection: sqlite3.Connection, title: str, relative_path: str) -> Document:
    cursor = connection.execute(
        "INSERT INTO documents (title, relative_path) VALUES (?, ?)", (title, relative_path)
    )
    return Document(cursor.lastrowid, title, "Uncategorized", relative_path)


def update_document(
    database_path: Path, document: Document, *, title: str | None = None, category: str | None = None
) -> None:
    if title is not None and not title.strip():
        raise ValueError("Enter a document title.")
    if category is not None and not category.strip():
        raise ValueError("Enter a category, or use Uncategorized.")
    with document_transaction(database_path) as connection:
        updated = connection.execute(
            """UPDATE documents SET title = COALESCE(?, title), category = COALESCE(?, category)
               WHERE id = ? AND relative_path = ? AND pending_delete = 0""",
            (title, category, document.id, document.relative_path),
        )
        if not updated.rowcount:
            raise StorageError("This document is no longer available. Refresh the library.")


def mark_document_for_removal(database_path: Path, document: Document) -> None:
    with document_transaction(database_path) as connection:
        updated = connection.execute(
            """UPDATE documents SET pending_delete = 1
               WHERE id = ? AND relative_path = ? AND pending_delete = 0""",
            (document.id, document.relative_path),
        )
        if not updated.rowcount:
            raise StorageError("This document is no longer available. Refresh the library.")


def check_pending_removal(connection: sqlite3.Connection, document: Document) -> None:
    row = connection.execute(
        "SELECT 1 FROM documents WHERE id = ? AND relative_path = ? AND pending_delete = 1",
        (document.id, document.relative_path),
    ).fetchone()
    if row is None:
        raise StorageError("This document is no longer pending removal. Refresh the library.")


def finish_document_removal(connection: sqlite3.Connection, document: Document) -> None:
    connection.execute(
        "DELETE FROM documents WHERE id = ? AND relative_path = ? AND pending_delete = 1",
        (document.id, document.relative_path),
    )
