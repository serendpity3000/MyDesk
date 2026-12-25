import os
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import date, datetime, time
from itertools import zip_longest
from pathlib import Path


SCHEMA_VERSION = 2
MEMOS_SCHEMA = """CREATE TABLE memos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    body TEXT NOT NULL,
    scheduled_at TEXT
)"""
SCHEMA_STATEMENTS = (
    MEMOS_SCHEMA,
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
    if version in (1, SCHEMA_VERSION):
        return version

    existing_object = connection.execute(
        "SELECT 1 FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' LIMIT 1"
    ).fetchone()
    if version != 0 or existing_object is not None:
        raise StorageError("MyDesk could not recognize the existing database schema.")
    return version


def _backup_v1(database_path: Path) -> None:
    # The writer holds a reserved lock. A separate reader can still copy the committed database.
    with tempfile.NamedTemporaryFile(
        dir=database_path.parent, prefix="mydesk-v1-", suffix=".sqlite3", delete=False
    ) as backup_file:
        backup_path = Path(backup_file.name)

    source_uri = f"{database_path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as source:
        with closing(sqlite3.connect(backup_path)) as backup:
            source.backup(backup)
        with closing(sqlite3.connect(backup_path)) as backup:
            if (
                backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or backup.execute("PRAGMA user_version").fetchone() != (1,)
                or any(a != b for a, b in zip_longest(backup.iterdump(), source.iterdump()))
            ):
                raise StorageError("MyDesk could not verify the version 1 database backup.")


def _migrate_memos(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE memos RENAME TO memos_v1")
    connection.execute(MEMOS_SCHEMA)
    connection.execute(
        "INSERT INTO memos (id, body, scheduled_at) SELECT id, body, scheduled_at FROM memos_v1"
    )
    connection.execute("DROP TABLE memos_v1")


def initialize_storage(data_directory: Path, *, allow_v1_upgrade: bool = False) -> Path:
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
            if version == 1 and not allow_v1_upgrade:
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
                elif version == 1:
                    if not allow_v1_upgrade:
                        raise UpgradeRequired("Close all older MyDesk instances before upgrading.")
                    _backup_v1(database_path)
                    _migrate_memos(connection)
                if version != SCHEMA_VERSION:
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


def list_schedule_memos(
    database_path: Path, first_day: date, last_day: date
) -> list[tuple[int, str, datetime]]:
    """Return schedule memos between two inclusive local calendar dates."""
    start = first_day.isoformat()
    end = datetime.combine(last_day, time.max).isoformat()
    with _memo_connection(database_path) as connection:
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
    with _memo_connection(database_path) as connection:
        cursor = connection.execute(
            "INSERT INTO memos (body, scheduled_at) VALUES (?, ?)", (body, local_time)
        )
        return cursor.lastrowid


def update_schedule_memo(database_path: Path, memo_id: int, body: str, scheduled_at: datetime) -> None:
    _validate_memo_body(body)
    local_time = _local_schedule_time(scheduled_at)
    with _memo_connection(database_path) as connection:
        updated = connection.execute(
            "UPDATE memos SET body = ?, scheduled_at = ? WHERE id = ? AND scheduled_at IS NOT NULL",
            (body, local_time, memo_id),
        )
        if updated.rowcount == 0:
            raise StorageError("This schedule memo is no longer available.")


def delete_schedule_memo(database_path: Path, memo_id: int) -> None:
    with _memo_connection(database_path) as connection:
        deleted = connection.execute(
            "DELETE FROM memos WHERE id = ? AND scheduled_at IS NOT NULL", (memo_id,)
        )
        if deleted.rowcount == 0:
            raise StorageError("This schedule memo is no longer available.")
