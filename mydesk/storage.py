import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


SCHEMA_VERSION = 1
SCHEMA_STATEMENTS = (
    """CREATE TABLE memos (
        id INTEGER PRIMARY KEY,
        body TEXT NOT NULL,
        scheduled_at TEXT
    )""",
    """CREATE TABLE notebooks (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT ''
    )""",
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


def default_data_directory() -> Path:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local_app_data.is_absolute():
        raise StorageError("Windows did not provide a valid local application data folder.")
    return local_app_data / "MyDesk"


def _check_schema(connection: sqlite3.Connection) -> int:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise StorageError("This database needs a newer version of MyDesk.")
    if version == SCHEMA_VERSION:
        return version

    existing_object = connection.execute(
        "SELECT 1 FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT 1"
    ).fetchone()
    if version != 0 or existing_object is not None:
        raise StorageError("MyDesk could not recognize the existing database schema.")
    return version


def initialize_storage(data_directory: Path) -> Path:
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

        documents_directory.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database_path, isolation_level=None)) as connection:
            # Serialize first launches and recheck the version after taking the write lock.
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                if _check_schema(connection) == 0:
                    for statement in SCHEMA_STATEMENTS:
                        connection.execute(statement)
                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    except (OSError, sqlite3.Error) as error:
        raise StorageError(f"MyDesk could not prepare storage at {data_directory}.\n\n{error}") from error

    return database_path


@contextmanager
def _memo_connection(database_path: Path) -> Iterator[sqlite3.Connection]:
    try:
        database_uri = f"{database_path.resolve().as_uri()}?mode=rw"
        with closing(sqlite3.connect(database_uri, uri=True)) as connection, connection:
            yield connection
    except (OSError, sqlite3.Error) as error:
        raise StorageError(f"MyDesk could not access the memo database.\n\n{error}") from error


def list_text_memos(database_path: Path) -> list[tuple[int, str]]:
    with _memo_connection(database_path) as connection:
        return connection.execute(
            "SELECT id, body FROM memos WHERE scheduled_at IS NULL ORDER BY id DESC"
        ).fetchall()


def _validate_memo_body(body: str) -> None:
    if not body.strip():
        raise ValueError("Enter some memo text before saving.")


def create_text_memo(database_path: Path, body: str) -> int:
    _validate_memo_body(body)
    with _memo_connection(database_path) as connection:
        cursor = connection.execute("INSERT INTO memos (body) VALUES (?)", (body,))
        return cursor.lastrowid


def update_text_memo(database_path: Path, memo_id: int, body: str) -> None:
    _validate_memo_body(body)
    with _memo_connection(database_path) as connection:
        updated = connection.execute(
            "UPDATE memos SET body = ? WHERE id = ? AND scheduled_at IS NULL", (body, memo_id)
        )
        if updated.rowcount == 0:
            raise StorageError("This text memo is no longer available.")


def delete_text_memo(database_path: Path, memo_id: int) -> None:
    with _memo_connection(database_path) as connection:
        deleted = connection.execute(
            "DELETE FROM memos WHERE id = ? AND scheduled_at IS NULL", (memo_id,)
        )
        if deleted.rowcount == 0:
            raise StorageError("This text memo is no longer available.")
