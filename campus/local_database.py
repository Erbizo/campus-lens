"""Local state in SQLite: one `state.db` per campus."""

import sqlite3
from collections.abc import Iterable
from dataclasses import asdict, fields
from pathlib import Path

from campus.models import Assignment, Change, Event, Grade, Material

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    followed INTEGER NOT NULL DEFAULT 0,
    synced INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS materials (
    id TEXT PRIMARY KEY,
    course_id INTEGER NOT NULL,
    cmid INTEGER NOT NULL,
    section TEXT NOT NULL,
    title TEXT NOT NULL,
    module_type TEXT NOT NULL,
    folder TEXT NOT NULL,
    filename TEXT NOT NULL,
    url TEXT NOT NULL,
    size INTEGER NOT NULL,
    modified INTEGER NOT NULL,
    text TEXT NOT NULL,
    local_path TEXT,
    removed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL,
    cmid INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    opens INTEGER NOT NULL,
    due INTEGER NOT NULL,
    cutoff INTEGER NOT NULL,
    extension INTEGER NOT NULL,
    status TEXT NOT NULL,
    removed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    module_type TEXT NOT NULL,
    date INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS grades (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL,
    cmid INTEGER NOT NULL,
    title TEXT NOT NULL,
    module_type TEXT NOT NULL,
    grade TEXT NOT NULL,
    maximum REAL NOT NULL,
    feedback TEXT NOT NULL,
    graded INTEGER NOT NULL
);
-- Typed in by the user: the campus does not give them.
CREATE TABLE IF NOT EXISTS attendance (
    course_id INTEGER PRIMARY KEY,
    total_hours REAL NOT NULL,
    required_percent REAL NOT NULL,
    missed_hours REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY,
    detected INTEGER NOT NULL,
    kind TEXT NOT NULL,
    change TEXT NOT NULL,
    course_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    seen INTEGER NOT NULL DEFAULT 0
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    return connection


# --- Courses ---


def save_courses(connection: sqlite3.Connection, courses: dict[int, str]) -> None:
    """Adds or renames courses without changing which ones you follow."""
    with connection:
        connection.executemany(
            "INSERT INTO courses (id, name) VALUES (?, ?) "
            "ON CONFLICT (id) DO UPDATE SET name = excluded.name",
            courses.items(),
        )


def follow(connection: sqlite3.Connection, ids: list[int]) -> None:
    """Replaces the selection of followed courses."""
    known = {row["id"] for row in connection.execute("SELECT id FROM courses")}
    if unknown := set(ids) - known:
        raise ValueError(f"You are not enrolled in these courses: {sorted(unknown)}")
    with connection:
        connection.execute("UPDATE courses SET followed = 0")
        connection.executemany(
            "UPDATE courses SET followed = 1 WHERE id = ?", [(i,) for i in ids]
        )


def read_courses(
    connection: sqlite3.Connection, only_followed: bool = False
) -> list[sqlite3.Row]:
    condition = "WHERE followed = 1" if only_followed else ""
    return connection.execute(
        f"SELECT * FROM courses {condition} ORDER BY name"
    ).fetchall()


# --- Course content ---


def _read[T: (Material, Assignment, Event, Grade)](
    connection: sqlite3.Connection, model: type[T], query: str, course_id: int
) -> list[T]:
    columns = ", ".join(field.name for field in fields(model))
    rows = connection.execute(f"SELECT {columns} {query}", (course_id,))
    return [model(**dict(row)) for row in rows]


def read_materials(connection: sqlite3.Connection, course_id: int) -> list[Material]:
    query = "FROM materials WHERE course_id = ? AND removed = 0"
    return _read(connection, Material, query, course_id)


def read_assignments(
    connection: sqlite3.Connection, course_id: int
) -> list[Assignment]:
    query = "FROM assignments WHERE course_id = ? AND removed = 0"
    return _read(connection, Assignment, query, course_id)


def read_events(connection: sqlite3.Connection, course_id: int) -> list[Event]:
    return _read(connection, Event, "FROM events WHERE course_id = ?", course_id)


def read_grades(connection: sqlite3.Connection, course_id: int) -> list[Grade]:
    return _read(connection, Grade, "FROM grades WHERE course_id = ?", course_id)


def _save(
    connection: sqlite3.Connection,
    table: str,
    items: Iterable[Material | Assignment | Event | Grade],
) -> None:
    """Inserts or updates. Column names come from our own dataclasses."""
    for item in items:
        data = asdict(item)
        columns = ", ".join(data)
        values = ", ".join(f":{c}" for c in data)
        updates = ", ".join(f"{c} = excluded.{c}" for c in data)
        connection.execute(
            f"INSERT INTO {table} ({columns}) VALUES ({values}) "
            f"ON CONFLICT (id) DO UPDATE SET {updates}",
            data,
        )


def save_course_snapshot(
    connection: sqlite3.Connection,
    course_id: int,
    materials: list[Material],
    assignments: list[Assignment],
    events: list[Event],
    changes: list[Change],
    now: int,
    grades: list[Grade] | None = None,
) -> None:
    """Saves the current snapshot of a course in one transaction: all or nothing.

    `grades=None` means they could not be read: the saved ones are kept.
    """
    with connection:
        # A changed file loses its local path so that it is downloaded again.
        connection.executemany(
            "UPDATE materials SET local_path = NULL "
            "WHERE id = ? AND (size <> ? OR modified <> ?)",
            [(m.id, m.size, m.modified) for m in materials],
        )
        # Everything is marked as removed, then what is still on the campus comes back.
        for table, items in (("materials", materials), ("assignments", assignments)):
            connection.execute(
                f"UPDATE {table} SET removed = 1 WHERE course_id = ?", (course_id,)
            )
            _save(connection, table, items)
            connection.executemany(
                f"UPDATE {table} SET removed = 0 WHERE id = ?",
                [(item.id,) for item in items],
            )
        connection.execute("DELETE FROM events WHERE course_id = ?", (course_id,))
        _save(connection, "events", events)
        if grades is not None:
            connection.execute("DELETE FROM grades WHERE course_id = ?", (course_id,))
            _save(connection, "grades", grades)
        connection.executemany(
            "INSERT INTO changes (detected, kind, change, course_id, title, detail)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [(now, c.kind, c.change, c.course_id, c.title, c.detail) for c in changes],
        )
        connection.execute("UPDATE courses SET synced = 1 WHERE id = ?", (course_id,))


# --- Attendance ---


def save_attendance(
    connection: sqlite3.Connection,
    course_id: int,
    total_hours: float,
    required_percent: float,
    missed_hours: float,
) -> None:
    with connection:
        connection.execute(
            "INSERT OR REPLACE INTO attendance "
            "(course_id, total_hours, required_percent, missed_hours) VALUES (?, ?, ?, ?)",
            (course_id, total_hours, required_percent, missed_hours),
        )


def read_attendance(connection: sqlite3.Connection, course_id: int) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM attendance WHERE course_id = ?", (course_id,)
    ).fetchone()


# --- Downloads ---


def local_paths(connection: sqlite3.Connection) -> dict[str, str]:
    """Local path of every downloaded material, from all courses."""
    rows = connection.execute(
        "SELECT id, local_path FROM materials WHERE local_path IS NOT NULL"
    )
    return {row["id"]: row["local_path"] for row in rows}


def save_local_path(
    connection: sqlite3.Connection, material_id: str, path: str
) -> None:
    with connection:
        connection.execute(
            "UPDATE materials SET local_path = ? WHERE id = ?", (path, material_id)
        )


# --- Changes ---


def pending_changes(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        "SELECT changes.*, courses.name AS course FROM changes "
        "JOIN courses ON courses.id = changes.course_id "
        "WHERE seen = 0 ORDER BY courses.name, changes.id"
    ).fetchall()


def mark_seen(connection: sqlite3.Connection, ids: list[int]) -> None:
    with connection:
        connection.executemany(
            "UPDATE changes SET seen = 1 WHERE id = ?", [(i,) for i in ids]
        )
