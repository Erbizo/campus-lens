import sqlite3
from dataclasses import replace

import pytest

from campus import local_database
from campus.models import Assignment, Change, Event, Material

MATERIAL = Material(
    "7:/a.pdf", 1, 7, "Unit 1", "Notes", "resource", "/", "a.pdf", "u", 10, 100
)
ASSIGNMENT = Assignment(3, 1, 8, "Essay", "<p>Do this</p>", 0, 500, 0)
EVENT = Event(4, 1, "Quiz", "quiz", 600)
CHANGE = Change("assignment", "new", 1, "Essay", "x")


@pytest.fixture
def connection() -> sqlite3.Connection:
    connection = local_database.connect(":memory:")
    local_database.save_courses(connection, {1: "Biology", 2: "History"})
    return connection


def test_follow_replaces_the_selection_and_survives_a_rename(
    connection: sqlite3.Connection,
) -> None:
    local_database.follow(connection, [1])
    local_database.follow(connection, [2])
    local_database.save_courses(connection, {2: "Modern history"})
    followed = local_database.read_courses(connection, only_followed=True)
    assert [(c["id"], c["name"]) for c in followed] == [(2, "Modern history")]


def test_following_an_unknown_course_changes_nothing(
    connection: sqlite3.Connection,
) -> None:
    local_database.follow(connection, [1])
    with pytest.raises(ValueError):
        local_database.follow(connection, [2, 99])
    followed = local_database.read_courses(connection, only_followed=True)
    assert [c["id"] for c in followed] == [1]


def test_what_is_saved_reads_back_the_same(connection: sqlite3.Connection) -> None:
    local_database.save_course_snapshot(
        connection, 1, [MATERIAL], [ASSIGNMENT], [EVENT], [], 0
    )
    assert local_database.read_materials(connection, 1) == [MATERIAL]
    assert local_database.read_assignments(connection, 1) == [ASSIGNMENT]
    assert local_database.read_events(connection, 1) == [EVENT]


def test_removed_items_are_marked_but_not_deleted(
    connection: sqlite3.Connection,
) -> None:
    local_database.save_course_snapshot(connection, 1, [MATERIAL], [ASSIGNMENT], [], [], 0)
    local_database.save_course_snapshot(connection, 1, [], [], [], [], 0)
    assert local_database.read_materials(connection, 1) == []
    assert connection.execute("SELECT removed FROM materials").fetchone()[0] == 1
    local_database.save_course_snapshot(connection, 1, [MATERIAL], [], [], [], 0)
    assert local_database.read_materials(connection, 1) == [MATERIAL]


def test_only_a_changed_file_loses_its_path(connection: sqlite3.Connection) -> None:
    local_database.save_course_snapshot(connection, 1, [MATERIAL], [], [], [], 0)
    local_database.save_local_path(connection, MATERIAL.id, "x/a.pdf")
    renamed = replace(MATERIAL, title="Other")
    local_database.save_course_snapshot(connection, 1, [renamed], [], [], [], 0)
    assert local_database.local_paths(connection) == {MATERIAL.id: "x/a.pdf"}
    modified = replace(MATERIAL, modified=200)
    local_database.save_course_snapshot(connection, 1, [modified], [], [], [], 0)
    assert local_database.local_paths(connection) == {}


def test_a_failure_halfway_saves_nothing(connection: sqlite3.Connection) -> None:
    broken = replace(ASSIGNMENT, title=None)  # type: ignore[arg-type]
    with pytest.raises(sqlite3.IntegrityError):
        local_database.save_course_snapshot(
            connection, 1, [MATERIAL], [broken], [], [CHANGE], 0
        )
    assert local_database.read_materials(connection, 1) == []
    assert local_database.pending_changes(connection) == []


def test_changes_stay_pending_until_marked(connection: sqlite3.Connection) -> None:
    local_database.save_course_snapshot(connection, 1, [], [], [], [CHANGE], 0)
    local_database.save_course_snapshot(connection, 1, [], [], [], [], 0)
    pending = local_database.pending_changes(connection)
    assert [(c["title"], c["course"]) for c in pending] == [("Essay", "Biology")]
    local_database.mark_seen(connection, [pending[0]["id"]])
    assert local_database.pending_changes(connection) == []
