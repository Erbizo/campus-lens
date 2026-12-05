import copy
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from campus import course_sync, local_database
from campus.models import Material
from campus.moodle_client import MoodleError

FILES_URL = "https://moodle.example.com/webservice/pluginfile.php/"
NOW = 1_800_000_000
DAY = 86400


def file(name: str, **extra: Any) -> dict[str, Any]:
    return {
        "type": "file",
        "filename": name,
        "filepath": "/",
        "filesize": 10,
        "fileurl": f"{FILES_URL}5/{name}",
        "timemodified": 100,
        "userid": 987654,
        "author": "PRIVATE TEACHER",
        **extra,
    }


def module(id_: int, module_type: str, *contents: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": id_,
        "name": f"Module {id_}",
        "modname": module_type,
        "uservisible": True,
        "description": "DESCRIPTION",
        "contents": list(contents),
    }


class FakeCampus:
    """Plays the part of MoodleClient with one made-up course (id 1)."""

    files_url = FILES_URL

    def __init__(self) -> None:
        self.modules = [
            module(10, "resource", file("unit1.pdf")),
            module(11, "forum", file("forum.pdf")),
            module(12, "label"),
            module(13, "url", file("w", type="url", fileurl="https://example.org")),
        ]
        self.assignments: list[dict[str, Any]] = [
            {
                "id": 30,
                "cmid": 20,
                "course": 1,
                "name": "Essay 1",
                "intro": "<p>Do this</p>",
                "nosubmissions": 0,
                "allowsubmissionsfromdate": 0,
                "duedate": NOW + DAY,
                "cutoffdate": 0,
                "introattachments": [file("brief.pdf")],
            }
        ]
        self.events: list[dict[str, Any]] = [
            {
                "id": 40,
                "name": "Quiz closes",
                "modulename": "quiz",
                "timesort": NOW + DAY,
                "course": {"id": 1},
            },
            {
                "id": 41,
                "name": "Essay 1 is due",
                "modulename": "assign",
                "timesort": NOW + DAY,
                "course": {"id": 1},
            },
        ]
        self.status: dict[str, Any] = {
            "lastattempt": {
                "submission": {"status": "submitted", "userid": 111222},
                "submissiongroupmemberswhoneedtosubmit": [333444],
                "extensionduedate": None,
            },
            "feedback": {"gradefordisplay": "PRIVATE GRADE"},
        }
        self.failing: dict[str, str] = {}
        self.calls: list[str] = []
        self.downloads: list[str] = []

    def call(self, function: str, **params: Any) -> Any:
        self.calls.append(function)
        if function in self.failing:
            raise MoodleError(self.failing[function], "failure")
        responses = {
            "core_course_get_contents": [{"name": "Unit 1", "modules": self.modules}],
            "mod_assign_get_assignments": {
                "courses": [{"id": 1, "assignments": self.assignments}]
            },
            "mod_assign_get_submission_status": self.status,
            "core_calendar_get_action_events_by_timesort": {"events": self.events},
        }
        return copy.deepcopy(responses[function])

    def download(self, url: str, destination: Path) -> None:
        self.downloads.append(url)
        if "download" in self.failing:
            raise MoodleError(self.failing["download"], "failure")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"x")


@pytest.fixture
def campus() -> FakeCampus:
    return FakeCampus()


@pytest.fixture
def connection() -> sqlite3.Connection:
    connection = local_database.connect(":memory:")
    local_database.save_courses(connection, {1: "Biology"})
    local_database.follow(connection, [1])
    return connection


def run(
    campus: FakeCampus, connection: sqlite3.Connection, root: Path, now: int = NOW
) -> course_sync.Result:
    return course_sync.synchronize(campus, connection, root, now)  # type: ignore[arg-type]


def changes(connection: sqlite3.Connection) -> list[tuple[str, str, str, str]]:
    return [
        (c["kind"], c["change"], c["title"], c["detail"])
        for c in local_database.pending_changes(connection)
    ]


def test_first_and_second_sync_without_changes(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    first = run(campus, connection, tmp_path)
    second = run(campus, connection, tmp_path)
    assert (first.changes, first.downloaded, first.errors) == (0, 2, [])
    assert (second.changes, second.downloaded, second.errors) == (0, 0, [])
    types = {m.module_type for m in local_database.read_materials(connection, 1)}
    assert types == {"resource", "label", "url", "assign"}
    assert [e.id for e in local_database.read_events(connection, 1)] == [40]


def test_detects_new_modified_and_removed(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    campus.modules[0]["contents"][0]["timemodified"] = 200
    campus.modules.append(module(14, "folder", file("a.sql"), file("b.sql")))
    campus.assignments[0]["duedate"] += DAY
    campus.events[0]["timesort"] += DAY

    result = run(campus, connection, tmp_path)

    found = changes(connection)
    assert result.changes == len(found) == 4
    assert ("material", "modified", "Module 10", "unit1.pdf") in found
    assert ("material", "new", "Module 14", "a.sql; b.sql") in found
    assignment = next(c for c in found if c[0] == "assignment")
    assert assignment[1] == "modified" and assignment[3].startswith("due: ")
    assert any(c[:2] == ("date", "modified") for c in found)
    assert result.downloaded == 3  # the modified one and the two new ones

    local_database.mark_seen(
        connection, [c["id"] for c in local_database.pending_changes(connection)]
    )
    campus.assignments.clear()
    campus.events.clear()
    run(campus, connection, tmp_path)
    assert {c[:3] for c in changes(connection)} == {
        ("material", "removed", "Essay 1"),
        ("assignment", "removed", "Essay 1"),
    }


def test_no_personal_data_is_saved(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    dump = "\n".join(connection.iterdump())
    assert "unit1.pdf" in dump and "submitted" in dump
    for private in ("TEACHER", "987654", "GRADE", "111222", "333444", "forum.pdf"):
        assert private not in dump


def test_an_extension_is_news_but_submitting_is_not(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.status["lastattempt"]["submission"]["status"] = "new"
    run(campus, connection, tmp_path)
    assert local_database.read_assignments(connection, 1)[0].status == "not submitted"
    campus.status["lastattempt"]["submission"]["status"] = "submitted"
    assert run(campus, connection, tmp_path).changes == 0
    assert local_database.read_assignments(connection, 1)[0].status == "submitted"
    campus.status["lastattempt"]["extensionduedate"] = NOW + 3 * DAY
    run(campus, connection, tmp_path)
    assert changes(connection)[0][3].startswith("extension: no date → ")


def test_old_assignments_are_not_checked_and_keep_their_status(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    campus.calls.clear()
    run(campus, connection, tmp_path, now=NOW + 60 * DAY)
    assert "mod_assign_get_submission_status" not in campus.calls
    assert local_database.read_assignments(connection, 1)[0].status == "submitted"


def test_an_old_assignment_is_checked_once_if_its_status_is_unknown(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    for _ in range(2):
        run(campus, connection, tmp_path, now=NOW + 60 * DAY)
    assert local_database.read_assignments(connection, 1)[0].status == "submitted"
    assert campus.calls.count("mod_assign_get_submission_status") == 1


def test_an_old_assignment_without_cutoff_detects_a_late_submission(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.status["lastattempt"]["submission"]["status"] = "new"
    run(campus, connection, tmp_path)
    campus.status["lastattempt"]["submission"]["status"] = "submitted"
    run(campus, connection, tmp_path, now=NOW + 60 * DAY)
    assert local_database.read_assignments(connection, 1)[0].status == "submitted"


def test_an_old_closed_assignment_is_not_checked(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.assignments[0]["cutoffdate"] = NOW + 2 * DAY
    campus.status["lastattempt"]["submission"]["status"] = "new"
    run(campus, connection, tmp_path)
    campus.calls.clear()
    run(campus, connection, tmp_path, now=NOW + 60 * DAY)
    assert "mod_assign_get_submission_status" not in campus.calls
    assert local_database.read_assignments(connection, 1)[0].status == "not submitted"


def test_a_failed_download_is_retried(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.failing["download"] = "download_failed"
    first = run(campus, connection, tmp_path)
    assert (first.downloaded, len(first.errors)) == (0, 2)
    campus.failing.clear()
    assert run(campus, connection, tmp_path).downloaded == 2


def test_huge_files_and_external_links_are_not_downloaded(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.assignments.clear()
    campus.modules[0]["contents"][0]["filesize"] = course_sync.MAX_FILE_SIZE + 1
    run(campus, connection, tmp_path)
    assert campus.downloads == []


def test_a_failing_course_does_not_stop_the_rest_or_remove_anything(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    campus.failing["core_course_get_contents"] = "nopermissions"
    result = run(campus, connection, tmp_path)
    assert len(result.errors) == 1 and result.changes == 0
    assert len(local_database.read_materials(connection, 1)) == 4


def test_no_access_to_assignments_does_not_mark_them_removed(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    original = campus.call

    def without_courses(function: str, **params: Any) -> Any:
        if function == "mod_assign_get_assignments":
            return {"courses": [], "warnings": [{"warningcode": "2"}]}
        return original(function, **params)

    campus.call = without_courses  # type: ignore[method-assign]
    assert len(run(campus, connection, tmp_path).errors) == 1
    assert len(local_database.read_assignments(connection, 1)) == 1


def test_an_invalid_token_stops_everything(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.failing["core_course_get_contents"] = "invalidtoken"
    with pytest.raises(MoodleError):
        run(campus, connection, tmp_path)


def test_the_calendar_is_paged() -> None:
    pages = [
        [
            {
                "id": i,
                "name": "x",
                "modulename": "quiz",
                "timesort": 1,
                "course": {"id": 1},
            }
            for i in ids
        ]
        for ids in (range(1, 51), range(51, 54))
    ]
    asked: list[int] = []

    class Client:
        def call(self, function: str, **params: int) -> Any:
            asked.append(params["aftereventid"])
            return {"events": pages[len(asked) - 1]}

    events = course_sync._fetch_events(Client(), NOW)  # type: ignore[arg-type]
    assert len(events) == 53
    assert asked == [0, 50]


@pytest.mark.parametrize(
    "name", [r"..\..\x.pdf", "..", "", "CON", "nul.txt", "a:b.pdf", "end.", "x" * 200]
)
def test_dangerous_names(name: str, tmp_path: Path) -> None:
    clean = course_sync.clean_name(name)
    assert clean == Path(clean).name and len(clean) <= 80
    assert not course_sync.RESERVED_NAMES.fullmatch(clean)
    material = Material("1", 1, 2, "s", name, "resource", "/../../", name, "u")
    destination = (tmp_path / course_sync.path_for(material, name)).resolve()
    assert destination.is_relative_to(tmp_path.resolve())


@pytest.mark.parametrize(
    "name",
    [
        "Unit 2. DATA STRUCTURES AND MANY MORE THINGS TO STUDY",
        "Unit 1. Introduction: conceptual. A . B . C . D . E . F",
    ],
)
def test_a_dot_in_the_middle_is_not_an_extension(name: str, tmp_path: Path) -> None:
    """Windows drops trailing spaces and dots: the folder would not be found."""
    clean = course_sync.clean_name(name, 40)
    assert clean == clean.rstrip(" .")
    (tmp_path / clean / "inside").mkdir(parents=True)


def test_assignments_and_materials_in_separate_folders_without_ids(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    files = {
        p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()
    }
    assert files == {
        "Biology/Materials/Module 10/unit1.pdf",
        "Biology/Assignments/Essay 1/introattachments/brief.pdf",
    }


def test_two_activities_with_the_same_name_do_not_overwrite_each_other(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.modules = [
        module(10, "resource", file("guide.pdf")),
        module(15, "resource", file("GUIDE.pdf")),
    ]
    campus.assignments.clear()
    for m in campus.modules:
        m["name"] = "Guía"
    run(campus, connection, tmp_path)
    expected = {
        "10:/guide.pdf": "Biology/Materials/Guía/guide.pdf",
        "15:/GUIDE.pdf": "Biology/Materials/Guía (15)/GUIDE.pdf",
    }
    assert local_database.local_paths(connection) == expected
    # When they change, each one goes back to its own place.
    for m in campus.modules:
        m["contents"][0]["timemodified"] = 200
    assert run(campus, connection, tmp_path).downloaded == 2
    assert local_database.local_paths(connection) == expected


def test_normal_names_do_not_change_and_similar_ones_do_not_collide() -> None:
    assert course_sync.clean_name("Unit 1 - Introducción.pdf") == (
        "Unit 1 - Introducción.pdf"
    )
    long = "Unit " + "x" * 100
    one, two = (course_sync.clean_name(f"{long} {i}.pdf") for i in (1, 2))
    assert one != two and one.endswith(".pdf")
