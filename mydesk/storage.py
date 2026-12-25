import os
import sqlite3
from contextlib import closing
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
    """A storage startup problem that MyDesk can show to the user."""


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
