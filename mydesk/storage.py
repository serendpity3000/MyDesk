import os
import re
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from itertools import zip_longest
from pathlib import Path
from time import time_ns


SCHEMA_VERSION = 11
DEFAULT_COVER_COLOR = "#48776F"
RETENTION_US = 14 * 24 * 60 * 60 * 1_000_000
MEMO_COLORS = ("butter", "sage", "peach", "sky")
MEMOS_V2_SCHEMA = """CREATE TABLE memos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    body TEXT NOT NULL,
    scheduled_at TEXT
)"""
MEMOS_V4_SCHEMA = """CREATE TABLE memos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    body TEXT NOT NULL,
    scheduled_at TEXT,
    color TEXT NOT NULL DEFAULT 'butter' CHECK (color IN ('butter', 'sage', 'peach', 'sky')),
    posted_on TEXT
)"""
MEMOS_V5_SCHEMA = MEMOS_V4_SCHEMA.replace("posted_on TEXT", "posted_on TEXT,\n    removed_at INTEGER")
MEMOS_SCHEMA = MEMOS_V5_SCHEMA.replace("removed_at INTEGER", "removed_at INTEGER,\n    intended_on TEXT")
NOTEBOOKS_V3_SCHEMA = """CREATE TABLE notebooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT ''
)"""
COVER_COLUMN = f"cover_color TEXT NOT NULL DEFAULT '{DEFAULT_COVER_COLOR}'"
NOTEBOOKS_V7_SCHEMA = NOTEBOOKS_V3_SCHEMA.replace("\n)", f",\n    {COVER_COLUMN}\n)")
FORMAT_COLUMN = "content_format TEXT NOT NULL DEFAULT 'plain' CHECK (content_format IN ('plain', 'html'))"
NOTEBOOKS_V8_SCHEMA = NOTEBOOKS_V7_SCHEMA.replace("\n)", f",\n    {FORMAT_COLUMN}\n)")
COLLECTIONS_SCHEMA = """CREATE TABLE notebook_collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE
)"""
COLLECTION_COLUMN = "collection_id INTEGER REFERENCES notebook_collections(id) ON DELETE SET NULL"
NOTEBOOKS_V9_SCHEMA = NOTEBOOKS_V8_SCHEMA.replace("\n)", f",\n    {COLLECTION_COLUMN}\n)")
OPEN_ORDER_COLUMN = "last_opened_order INTEGER"
NOTEBOOKS_SCHEMA = NOTEBOOKS_V9_SCHEMA.replace("\n)", f",\n    {OPEN_ORDER_COLUMN}\n)")
NOTEBOOK_IMAGES_SCHEMA = """CREATE TABLE notebook_images (
    notebook_id INTEGER NOT NULL REFERENCES notebooks(id) ON DELETE CASCADE,
    image_id TEXT NOT NULL,
    media_type TEXT NOT NULL CHECK (media_type IN ('image/png', 'image/jpeg')),
    data BLOB NOT NULL CHECK (length(data) > 0),
    PRIMARY KEY (notebook_id, image_id)
)"""
DOCUMENT_COLLECTIONS_SCHEMA = """CREATE TABLE document_collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE
)"""
DOCUMENT_COLLECTION_COLUMN = "collection_id INTEGER REFERENCES document_collections(id) ON DELETE SET NULL"
SCHEMA_STATEMENTS = (
    DOCUMENT_COLLECTIONS_SCHEMA,
    MEMOS_SCHEMA,
    COLLECTIONS_SCHEMA,
    NOTEBOOKS_SCHEMA,
    f"""CREATE TABLE documents (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'Uncategorized',
        relative_path TEXT NOT NULL UNIQUE,
        pending_delete INTEGER NOT NULL DEFAULT 0 CHECK (pending_delete IN (0, 1)),
        {DOCUMENT_COLLECTION_COLUMN}
    )""",
    NOTEBOOK_IMAGES_SCHEMA,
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


def _connect(path: str | Path, **options) -> sqlite3.Connection:
    connection = sqlite3.connect(path, **options)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _check_schema(connection: sqlite3.Connection) -> int:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise StorageError("This database needs a newer version of MyDesk.")
    if 1 <= version <= SCHEMA_VERSION:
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
    with closing(_connect(source_uri, uri=True)) as source:
        with closing(_connect(backup_path)) as backup:
            source.backup(backup)
        with closing(_connect(backup_path)) as backup:
            if (
                backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                or backup.execute("PRAGMA user_version").fetchone() != (version,)
                or any(a != b for a, b in zip_longest(backup.iterdump(), source.iterdump()))
            ):
                raise StorageError(f"MyDesk could not verify the version {version} database backup.")


def _migrate_memos(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE memos RENAME TO memos_v1")
    connection.execute(MEMOS_V2_SCHEMA)
    connection.execute(
        "INSERT INTO memos (id, body, scheduled_at) SELECT id, body, scheduled_at FROM memos_v1"
    )
    connection.execute("DROP TABLE memos_v1")


def _migrate_notebooks(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE notebooks RENAME TO notebooks_old")
    connection.execute(NOTEBOOKS_V3_SCHEMA)
    connection.execute(
        "INSERT INTO notebooks (id, title, body) SELECT id, title, body FROM notebooks_old"
    )
    connection.execute("DROP TABLE notebooks_old")


def _add_memo_metadata(connection: sqlite3.Connection) -> None:
    # Only new posts have a known creation date. SQLite keeps existing IDs and sequence counters.
    connection.execute(
        "ALTER TABLE memos ADD COLUMN color TEXT NOT NULL DEFAULT 'butter' "
        "CHECK (color IN ('butter', 'sage', 'peach', 'sky'))"
    )
    connection.execute("ALTER TABLE memos ADD COLUMN posted_on TEXT")


def _add_removal_time(connection: sqlite3.Connection) -> None:
    # UTC microseconds since the Unix epoch. All existing memos are active.
    connection.execute("ALTER TABLE memos ADD COLUMN removed_at INTEGER")


def _add_intended_date(connection: sqlite3.Connection) -> None:
    # A null date preserves legacy records, including undated notes and removed memos.
    connection.execute("ALTER TABLE memos ADD COLUMN intended_on TEXT")


def _add_cover_color(connection: sqlite3.Connection) -> None:
    connection.execute(f"ALTER TABLE notebooks ADD COLUMN {COVER_COLUMN}")


def _add_rich_text(connection: sqlite3.Connection) -> None:
    connection.execute(f"ALTER TABLE notebooks ADD COLUMN {FORMAT_COLUMN}")
    connection.execute(NOTEBOOK_IMAGES_SCHEMA)


def _add_collections(connection: sqlite3.Connection) -> None:
    connection.execute(COLLECTIONS_SCHEMA)
    connection.execute(f"ALTER TABLE notebooks ADD COLUMN {COLLECTION_COLUMN}")


def _add_open_order(connection: sqlite3.Connection) -> None:
    connection.execute(f"ALTER TABLE notebooks ADD COLUMN {OPEN_ORDER_COLUMN}")


def _add_document_collections(connection: sqlite3.Connection) -> None:
    connection.execute(DOCUMENT_COLLECTIONS_SCHEMA)
    connection.execute(f"ALTER TABLE documents ADD COLUMN {DOCUMENT_COLLECTION_COLUMN}")
    categories = connection.execute(
        "SELECT DISTINCT category FROM documents WHERE category <> 'Uncategorized' ORDER BY category"
    ).fetchall()
    used = {"all", "unfiled", "uncategorized"}
    for (category,) in categories:
        name = category.strip() or "Unnamed"
        if name.casefold() in {"all", "unfiled", "uncategorized"}:
            name += " (category)"
        base = name
        number = 2
        while name.casefold() in used:
            name = f"{base} ({number})"
            number += 1
        used.add(name.casefold())
        key = connection.execute("INSERT INTO document_collections (name) VALUES (?)", (name,)).lastrowid
        connection.execute("UPDATE documents SET collection_id = ? WHERE category = ?", (key, category))


def initialize_storage(data_directory: Path, *, allow_upgrade: bool = False) -> Path:
    database_path = data_directory / "mydesk.sqlite3"
    documents_directory = data_directory / "documents"
    try:
        if database_path.exists():
            read_only_uri = f"{database_path.resolve().as_uri()}?mode=ro"
            with closing(_connect(read_only_uri, uri=True)) as connection:
                version = _check_schema(connection)
            if version == SCHEMA_VERSION:
                documents_directory.mkdir(exist_ok=True)
                return database_path
            if version and not allow_upgrade:
                raise UpgradeRequired("Close all older MyDesk instances before upgrading.")

        documents_directory.mkdir(parents=True, exist_ok=True)
        with closing(_connect(database_path, isolation_level=None)) as connection:
            # Serialize first launches and recheck the version after taking the write lock.
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                version = _check_schema(connection)
                if version == 0:
                    for statement in SCHEMA_STATEMENTS:
                        connection.execute(statement)
                elif version < SCHEMA_VERSION:
                    if not allow_upgrade:
                        raise UpgradeRequired("Close all older MyDesk instances before upgrading.")
                    _backup_database(database_path, version)
                    if version == 1:
                        _migrate_memos(connection)
                    if version < 3:
                        _migrate_notebooks(connection)
                    if version < 4:
                        _add_memo_metadata(connection)
                    if version < 5:
                        _add_removal_time(connection)
                    if version < 6:
                        _add_intended_date(connection)
                    if version < 7:
                        _add_cover_color(connection)
                    if version < 8:
                        _add_rich_text(connection)
                    if version < 9:
                        _add_collections(connection)
                    if version < 10:
                        _add_open_order(connection)
                    _add_document_collections(connection)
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
        with closing(_connect(database_uri, uri=True, timeout=timeout)) as connection, connection:
            yield connection
    except (OSError, sqlite3.Error) as error:
        raise StorageError(f"MyDesk could not access the {resource} database.\n\n{error}") from error


@dataclass(frozen=True)
class Memo:
    id: int
    body: str
    scheduled_at: datetime | None = None
    color: str = "butter"
    posted_on: date | None = None
    intended_on: date | None = None

    @property
    def intended_date(self) -> date | None:
        if self.scheduled_at is not None:
            return self.scheduled_at.date()
        return self.intended_on or self.posted_on


_MEMO_FIELDS = "id, body, scheduled_at, color, posted_on, intended_on"
_INTENDED_DATE = "COALESCE(substr(scheduled_at, 1, 10), intended_on, posted_on)"


def _read_memo(row: tuple) -> Memo:
    key, body, event, color, posted, intended = row
    try:
        return Memo(
            key, body, datetime.fromisoformat(event) if event else None, color,
            date.fromisoformat(posted) if posted else None,
            date.fromisoformat(intended) if intended else None,
        )
    except ValueError as error:
        raise StorageError("A saved memo has an invalid date or time.") from error


def list_board_memos(
    database_path: Path, *, intended_on: date | None = None, posted_on: date | None = None,
    undated: bool = False, limit: int = -1
) -> list[Memo]:
    """Use the same effective date for board filtering and calendar markers."""
    day = intended_on.isoformat() if intended_on else None
    posted = posted_on.isoformat() if posted_on else None
    with _data_connection(database_path, "memo") as connection:
        rows = connection.execute(
            f"""SELECT {_MEMO_FIELDS} FROM memos
               WHERE removed_at IS NULL AND (? IS NULL OR posted_on = ?)
               AND (? IS NULL OR {_INTENDED_DATE} = ?) AND (NOT ? OR {_INTENDED_DATE} IS NULL)
               ORDER BY id DESC LIMIT ?""",
            (posted, posted, day, day, undated, limit),
        ).fetchall()
    return [_read_memo(row) for row in rows]


def list_intended_dates(database_path: Path, first_day: date, last_day: date) -> list[date]:
    with _data_connection(database_path, "memo") as connection:
        rows = connection.execute(
            f"""SELECT DISTINCT {_INTENDED_DATE} FROM memos
                WHERE removed_at IS NULL AND {_INTENDED_DATE} BETWEEN ? AND ?
                ORDER BY 1""",
            (first_day.isoformat(), last_day.isoformat()),
        ).fetchall()
    try:
        return [date.fromisoformat(day) for day, in rows]
    except ValueError as error:
        raise StorageError("A saved memo has an invalid intended date.") from error


def list_posting_dates(database_path: Path, first_day: date, last_day: date) -> list[date]:
    with _data_connection(database_path, "memo") as connection:
        rows = connection.execute(
            "SELECT DISTINCT posted_on FROM memos WHERE removed_at IS NULL AND posted_on BETWEEN ? AND ?",
            (first_day.isoformat(), last_day.isoformat()),
        ).fetchall()
    try:
        return [date.fromisoformat(day) for day, in rows]
    except ValueError as error:
        raise StorageError("A saved memo has an invalid posting date.") from error


def memo_count(database_path: Path) -> int:
    with _data_connection(database_path, "memo") as connection:
        return connection.execute("SELECT COUNT(*) FROM memos WHERE removed_at IS NULL").fetchone()[0]


def list_text_memos(database_path: Path) -> list[tuple[int, str]]:
    with _data_connection(database_path, "memo") as connection:
        return connection.execute(
            "SELECT id, body FROM memos WHERE removed_at IS NULL AND scheduled_at IS NULL ORDER BY id DESC"
        ).fetchall()


def _validate_memo_body(body: str) -> None:
    if not body.strip():
        raise ValueError("Enter some memo text before saving.")


def _validate_color(color: str) -> str:
    if color not in MEMO_COLORS:
        raise ValueError("Choose one of the available paper colors.")
    return color


def _create_memo(
    database_path: Path, body: str, scheduled_at: str | None, color: str, intended_on: date | None
) -> int:
    _validate_memo_body(body)
    posted = date.today()
    with _data_connection(database_path, "memo") as connection:
        cursor = connection.execute(
            "INSERT INTO memos (body, scheduled_at, color, posted_on, intended_on) VALUES (?, ?, ?, ?, ?)",
            (body, scheduled_at, _validate_color(color), posted.isoformat(), (intended_on or posted).isoformat()),
        )
        return cursor.lastrowid


def create_text_memo(
    database_path: Path, body: str, *, color: str = "butter", intended_on: date | None = None
) -> int:
    return _create_memo(database_path, body, None, color, intended_on)


def edit_board_memo(
    database_path: Path, memo_id: int, body: str, color: str, intended_on: date | None,
    scheduled_at: datetime | None,
) -> None:
    """Allow adding or clearing an event time without replacing the memo or its posting date."""
    _validate_memo_body(body)
    event = _local_schedule_time(scheduled_at) if scheduled_at is not None else None
    if scheduled_at is not None and scheduled_at.date() != intended_on:
        raise ValueError("The event time must belong to the intended date.")
    with _data_connection(database_path, "memo") as connection:
        updated = connection.execute(
            """UPDATE memos SET body = ?, color = ?, intended_on = ?, scheduled_at = ?
               WHERE id = ? AND removed_at IS NULL""",
            (body, _validate_color(color), intended_on.isoformat() if intended_on else None, event, memo_id),
        )
        if not updated.rowcount:
            raise StorageError("This memo is no longer available.")


def update_text_memo(database_path: Path, memo_id: int, body: str, *, color: str | None = None) -> None:
    _validate_memo_body(body)
    with _data_connection(database_path, "memo") as connection:
        updated = connection.execute(
            """UPDATE memos SET body = ?, color = COALESCE(?, color)
               WHERE id = ? AND removed_at IS NULL AND scheduled_at IS NULL""",
            (body, _validate_color(color) if color is not None else None, memo_id),
        )
        if updated.rowcount == 0:
            raise StorageError("This text memo is no longer available.")


@dataclass(frozen=True)
class RemovedMemo:
    memo: Memo
    removed_at: int

    @property
    def expires_at(self) -> datetime:
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(
            microseconds=self.removed_at + RETENTION_US
        )


def _now_us() -> int:
    return time_ns() // 1000


_EXPIRED_MEMOS = f"removed_at IS NULL AND {_INTENDED_DATE} < ?"


def _expired_ids(connection: sqlite3.Connection, today: date) -> tuple[int, ...]:
    rows = connection.execute(
        f"SELECT id FROM memos WHERE {_EXPIRED_MEMOS} ORDER BY id", (today.isoformat(),)
    )
    return tuple(row[0] for row in rows)


def expired_memo_ids(database_path: Path, today: date) -> tuple[int, ...]:
    with _data_connection(database_path, "memo") as connection:
        return _expired_ids(connection, today)


def clear_expired_memos(database_path: Path, today: date, confirmed_ids: tuple[int, ...]) -> bool:
    """Return False when the user needs to confirm a different set."""
    with _data_connection(database_path, "memo") as connection:
        connection.execute("BEGIN IMMEDIATE")
        if today != date.today() or _expired_ids(connection, today) != confirmed_ids:
            return False
        updated = connection.execute(
            f"UPDATE memos SET removed_at = ? WHERE {_EXPIRED_MEMOS}", (_now_us(), today.isoformat())
        )
        if updated.rowcount != len(confirmed_ids):
            raise StorageError("The expired memos could not all be moved. Please try again.")
        return True


def remove_memo(database_path: Path, memo_id: int, *, scheduled: bool) -> None:
    with _data_connection(database_path, "memo") as connection:
        connection.execute("BEGIN IMMEDIATE")
        updated = connection.execute(
            """UPDATE memos SET removed_at = ?
               WHERE id = ? AND removed_at IS NULL AND (scheduled_at IS NOT NULL) = ?""",
            (_now_us(), memo_id, scheduled),
        )
        if not updated.rowcount:
            raise StorageError("This memo is no longer available. Refresh the board.")


def delete_text_memo(database_path: Path, memo_id: int) -> None:
    remove_memo(database_path, memo_id, scheduled=False)


def list_removed_memos(database_path: Path) -> list[RemovedMemo]:
    with _data_connection(database_path, "memo") as connection:
        rows = connection.execute(
            f"""SELECT {_MEMO_FIELDS}, removed_at FROM memos
               WHERE removed_at > ? ORDER BY removed_at DESC, id DESC""",
            (_now_us() - RETENTION_US,),
        ).fetchall()
    return [RemovedMemo(_read_memo(row[:-1]), row[-1]) for row in rows]


def _purge_expired(connection: sqlite3.Connection, now: int) -> int:
    return connection.execute(
        "DELETE FROM memos WHERE removed_at IS NOT NULL AND removed_at <= ?",
        (now - RETENTION_US,),
    ).rowcount


def purge_expired_memos(database_path: Path) -> int:
    with _data_connection(database_path, "memo") as connection:
        connection.execute("BEGIN IMMEDIATE")
        return _purge_expired(connection, _now_us())


def restore_memo(database_path: Path, entry: RemovedMemo) -> None:
    with _data_connection(database_path, "memo") as connection:
        connection.execute("BEGIN IMMEDIATE")
        now = _now_us()
        _purge_expired(connection, now)
        restored = connection.execute(
            "UPDATE memos SET removed_at = NULL WHERE id = ? AND removed_at = ? AND removed_at > ?",
            (entry.memo.id, entry.removed_at, now - RETENTION_US),
        )
    if not restored.rowcount:
        raise StorageError("This memo has expired or is no longer in the rubbish bin.")


def list_schedule_memos(
    database_path: Path, first_day: date, last_day: date
) -> list[tuple[int, str, datetime]]:
    """Return schedule memos between two inclusive local calendar dates."""
    start = first_day.isoformat()
    end = datetime.combine(last_day, time.max).isoformat()
    with _data_connection(database_path, "memo") as connection:
        rows = connection.execute(
            """SELECT id, body, scheduled_at FROM memos
               WHERE removed_at IS NULL AND scheduled_at BETWEEN ? AND ?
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


def create_schedule_memo(
    database_path: Path, body: str, scheduled_at: datetime, *, color: str = "butter"
) -> int:
    return _create_memo(database_path, body, _local_schedule_time(scheduled_at), color, scheduled_at.date())


def update_schedule_memo(
    database_path: Path, memo_id: int, body: str, scheduled_at: datetime, *, color: str | None = None
) -> None:
    _validate_memo_body(body)
    local_time = _local_schedule_time(scheduled_at)
    with _data_connection(database_path, "memo") as connection:
        updated = connection.execute(
            """UPDATE memos SET body = ?, scheduled_at = ?, intended_on = ?, color = COALESCE(?, color)
               WHERE id = ? AND removed_at IS NULL AND scheduled_at IS NOT NULL""",
            (body, local_time, scheduled_at.date().isoformat(), _validate_color(color) if color is not None else None, memo_id),
        )
        if updated.rowcount == 0:
            raise StorageError("This schedule memo is no longer available.")


def delete_schedule_memo(database_path: Path, memo_id: int) -> None:
    remove_memo(database_path, memo_id, scheduled=True)


@dataclass(frozen=True)
class NotebookCover:
    id: int
    title: str
    color: str
    collection_id: int | None


def list_notebook_covers(
    database_path: Path, *, limit: int = -1, recent_first: bool = False,
) -> list[NotebookCover]:
    order = "last_opened_order DESC, id DESC" if recent_first else "id DESC"
    with _data_connection(database_path, "notebook") as connection:
        rows = connection.execute(
            f"SELECT id, title, cover_color, collection_id FROM notebooks ORDER BY {order} LIMIT ?", (limit,)
        ).fetchall()
    return [NotebookCover(*row) for row in rows]


def record_notebook_open(database_path: Path, notebook_id: int) -> None:
    # Allocate and write the next sequence number in a single SQLite statement.
    with _data_connection(database_path, "notebook") as connection:
        updated = connection.execute(
            """UPDATE notebooks
               SET last_opened_order = (SELECT COALESCE(MAX(last_opened_order), 0) + 1 FROM notebooks)
               WHERE id = ?""",
            (notebook_id,),
        )
        if not updated.rowcount:
            raise StorageError("This notebook is no longer available.")


def list_collections(database_path: Path) -> list[tuple[int, str]]:
    with _data_connection(database_path, "notebook collection") as connection:
        return connection.execute("SELECT id, name FROM notebook_collections ORDER BY name, id").fetchall()


def _collection_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValueError("Enter a collection name.")
    if name.casefold() == "all":
        raise ValueError("All is reserved for the complete library.")
    return name


def create_collection(database_path: Path, name: str) -> int:
    with _data_connection(database_path, "notebook collection") as connection:
        try:
            cursor = connection.execute("INSERT INTO notebook_collections (name) VALUES (?)",
                                        (_collection_name(name),))
        except sqlite3.IntegrityError as error:
            raise ValueError("A collection with this name already exists.") from error
        return cursor.lastrowid


def rename_collection(database_path: Path, collection_id: int, name: str) -> None:
    with _data_connection(database_path, "notebook collection") as connection:
        try:
            updated = connection.execute("UPDATE notebook_collections SET name = ? WHERE id = ?",
                                         (_collection_name(name), collection_id))
        except sqlite3.IntegrityError as error:
            raise ValueError("A collection with this name already exists.") from error
        if not updated.rowcount:
            raise StorageError("This collection is no longer available.")


def delete_collection(database_path: Path, collection_id: int) -> None:
    with _data_connection(database_path, "notebook collection") as connection:
        deleted = connection.execute("DELETE FROM notebook_collections WHERE id = ?", (collection_id,))
        if not deleted.rowcount:
            raise StorageError("This collection is no longer available.")


def move_notebook(database_path: Path, notebook_id: int, collection_id: int | None) -> None:
    with _data_connection(database_path, "notebook") as connection:
        try:
            updated = connection.execute("UPDATE notebooks SET collection_id = ? WHERE id = ?",
                                         (collection_id, notebook_id))
        except sqlite3.IntegrityError as error:
            raise StorageError("This collection is no longer available.") from error
        if not updated.rowcount:
            raise StorageError("This notebook is no longer available.")


def list_notebooks(database_path: Path) -> list[tuple[int, str]]:
    with _data_connection(database_path, "notebook") as connection:
        return connection.execute("SELECT id, title FROM notebooks ORDER BY id DESC").fetchall()


@dataclass(frozen=True)
class NotebookImage:
    media_type: str
    data: bytes


@dataclass(frozen=True)
class NotebookPage:
    title: str
    body: str
    content_format: str
    images: dict[str, NotebookImage]


def load_notebook_page(database_path: Path, notebook_id: int) -> NotebookPage:
    with _data_connection(database_path, "notebook") as connection:
        # Read the body and its images from the same snapshot.
        connection.execute("BEGIN")
        row = connection.execute(
            "SELECT title, body, content_format FROM notebooks WHERE id = ?", (notebook_id,)
        ).fetchone()
        if row is None:
            raise StorageError("This notebook is no longer available.")
        images = connection.execute(
            "SELECT image_id, media_type, data FROM notebook_images WHERE notebook_id = ?", (notebook_id,)
        )
        return NotebookPage(*row, {key: NotebookImage(media, data) for key, media, data in images})


def load_notebook(database_path: Path, notebook_id: int) -> tuple[str, str]:
    page = load_notebook_page(database_path, notebook_id)
    return page.title, page.body


def _notebook_title(title: str) -> str:
    title = title.strip()
    if not title:
        raise ValueError("Enter a notebook title.")
    return title


def create_notebook(database_path: Path, title: str, *, collection_id: int | None = None) -> int:
    with _data_connection(database_path, "notebook") as connection:
        try:
            cursor = connection.execute(
                "INSERT INTO notebooks (title, collection_id) VALUES (?, ?)", (_notebook_title(title), collection_id)
            )
        except sqlite3.IntegrityError as error:
            raise StorageError("This collection is no longer available.") from error
        return cursor.lastrowid


def rename_notebook(database_path: Path, notebook_id: int, title: str) -> None:
    with _data_connection(database_path, "notebook") as connection:
        updated = connection.execute(
            "UPDATE notebooks SET title = ? WHERE id = ?", (_notebook_title(title), notebook_id)
        )
        if updated.rowcount == 0:
            raise StorageError("This notebook is no longer available.")


def set_notebook_color(database_path: Path, notebook_id: int, color: str) -> None:
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("Choose a color in #RRGGBB format.")
    with _data_connection(database_path, "notebook") as connection:
        updated = connection.execute(
            "UPDATE notebooks SET cover_color = ? WHERE id = ?", (color.upper(), notebook_id)
        )
        if updated.rowcount == 0:
            raise StorageError("This notebook is no longer available.")


def save_notebook(
    database_path: Path, notebook_id: int, body: str, *, content_format: str = "plain",
    images: dict[str, NotebookImage] | None = None,
) -> None:
    if content_format not in ("plain", "html") or (content_format == "plain" and images):
        raise ValueError("Invalid notebook content format.")
    with _data_connection(database_path, "notebook") as connection:
        updated = connection.execute(
            "UPDATE notebooks SET body = ?, content_format = ? WHERE id = ?",
            (body, content_format, notebook_id),
        )
        if updated.rowcount == 0:
            raise StorageError("This notebook is no longer available.")
        connection.execute("DELETE FROM notebook_images WHERE notebook_id = ?", (notebook_id,))
        if images:
            connection.executemany(
                "INSERT INTO notebook_images (notebook_id, image_id, media_type, data) VALUES (?, ?, ?, ?)",
                [(notebook_id, key, image.media_type, image.data) for key, image in images.items()],
            )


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
    collection_id: int | None = None


@contextmanager
def document_transaction(database_path: Path) -> Iterator[sqlite3.Connection]:
    """Serialize changes to the library and its files across MyDesk instances."""
    with _data_connection(database_path, "document", timeout=0.2) as connection:
        connection.execute("BEGIN IMMEDIATE")
        yield connection


def document_folders(database_path: Path) -> list[tuple[int | None, str, int]]:
    """All and Unfiled are virtual. Collection IDs are strictly positive."""
    with _data_connection(database_path, "document") as connection:
        counts = dict(connection.execute(
            "SELECT collection_id, COUNT(*) FROM documents WHERE pending_delete = 0 GROUP BY collection_id"
        ))
        groups = connection.execute("SELECT id, name FROM document_collections ORDER BY name, id").fetchall()
    return [
        (None, "All", sum(counts.values())),
        (0, "Unfiled", counts.get(None, 0)),
        *((key, name, counts.get(key, 0)) for key, name in groups),
    ]


def _document_collection_name(name: str) -> str:
    name = _collection_name(name)
    if name.casefold() in ("unfiled", "uncategorized"):
        raise ValueError("Use a different name. Unfiled is reserved for documents without a collection.")
    return name


def create_document_collection(database_path: Path, name: str) -> int:
    with document_transaction(database_path) as connection:
        try:
            return connection.execute(
                "INSERT INTO document_collections (name) VALUES (?)", (_document_collection_name(name),)
            ).lastrowid
        except sqlite3.IntegrityError as error:
            raise ValueError("A collection with this name already exists.") from error


def rename_document_collection(database_path: Path, key: int, name: str) -> None:
    with document_transaction(database_path) as connection:
        try:
            result = connection.execute(
                "UPDATE document_collections SET name = ? WHERE id = ?", (_document_collection_name(name), key)
            )
        except sqlite3.IntegrityError as error:
            raise ValueError("A collection with this name already exists.") from error
        if not result.rowcount:
            raise StorageError("This collection is no longer available.")


def delete_document_collection(database_path: Path, key: int) -> None:
    with document_transaction(database_path) as connection:
        if not connection.execute("DELETE FROM document_collections WHERE id = ?", (key,)).rowcount:
            raise StorageError("This collection is no longer available.")


def _collection_label(connection: sqlite3.Connection, key: int | None) -> str:
    if key is None:
        return "Uncategorized"
    row = connection.execute("SELECT name FROM document_collections WHERE id = ?", (key,)).fetchone()
    if not row:
        raise StorageError("This collection is no longer available.")
    return row[0]


def move_document(database_path: Path, document: Document, collection_id: int | None) -> None:
    with document_transaction(database_path) as connection:
        _move_document(connection, document, collection_id)


def _move_document(connection: sqlite3.Connection, document: Document, key: int | None) -> None:
    _collection_label(connection, key)
    result = connection.execute(
        """UPDATE documents SET collection_id = ?
           WHERE id = ? AND relative_path = ? AND pending_delete = 0""",
        (key, document.id, document.relative_path),
    )
    if not result.rowcount:
        raise StorageError("This document is no longer available. Refresh the library.")


DOCUMENT_QUERY = """SELECT d.id, d.title, COALESCE(c.name, 'Uncategorized'), d.relative_path,
                           d.pending_delete, d.collection_id
                    FROM documents d LEFT JOIN document_collections c ON c.id = d.collection_id"""


def list_documents(database_path: Path) -> list[Document]:
    with _data_connection(database_path, "document") as connection:
        rows = connection.execute(DOCUMENT_QUERY + " ORDER BY d.title COLLATE NOCASE, d.id")
        return [Document(*row) for row in rows]


def add_document(
    connection: sqlite3.Connection, title: str, relative_path: str, collection_id: int | None = None
) -> Document:
    name = _collection_label(connection, collection_id)
    cursor = connection.execute(
        "INSERT INTO documents (title, relative_path, collection_id) VALUES (?, ?, ?)",
        (title, relative_path, collection_id),
    )
    return Document(cursor.lastrowid, title, name, relative_path, collection_id=collection_id)


def update_document(
    database_path: Path, document: Document, *, title: str | None = None, category: str | None = None
) -> None:
    if title is not None and not title.strip():
        raise ValueError("Enter a document title.")
    if category is not None and not category.strip():
        raise ValueError("Enter a category, or use Uncategorized.")
    with document_transaction(database_path) as connection:
        if category is not None:
            # Keep the existing category API for callers using a name.
            name = category.strip()
            key = None
            if name != "Uncategorized":
                if name.casefold() in ("all", "unfiled", "uncategorized"):
                    name += " (category)"
                connection.execute("INSERT OR IGNORE INTO document_collections (name) VALUES (?)", (name,))
                key = connection.execute(
                    "SELECT id FROM document_collections WHERE name = ?", (name,)
                ).fetchone()[0]
            _move_document(connection, document, key)
        updated = connection.execute(
            """UPDATE documents SET title = COALESCE(?, title)
               WHERE id = ? AND relative_path = ? AND pending_delete = 0""",
            (title, document.id, document.relative_path),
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
