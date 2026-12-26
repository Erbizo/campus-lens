import copy
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from campus import campus_report, course_sync, local_database
from campus.models import Material
from campus.moodle_client import TOO_MANY_REQUESTS, MoodleError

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


def grade_item(id_: int, item_type: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": id_,
        "itemname": f"Item {id_}",
        "itemtype": item_type,
        "itemmodule": "assign" if item_type == "mod" else None,
        "cmid": 20,
        "graderaw": None,
        "gradeformatted": "-",
        "grademax": 10,
        "gradedategraded": None,
        "feedback": "",
        "averageformatted": "CLASS AVERAGE",
        "rank": 777777,
        "numusers": 888888,
        **extra,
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
        self.grade_items: list[dict[str, Any]] = [
            grade_item(50, "mod", graderaw=8.5, gradeformatted="8.50", feedback="<p>Good</p>"),
            grade_item(51, "mod"),  # not graded yet
            grade_item(52, "category", graderaw=8.5),
            grade_item(53, "course", graderaw=8.5),
        ]
        self.failing: dict[str, str] = {}
        self.calls: list[str] = []
        self.downloads: list[str] = []

    def call(self, function: str, **params: Any) -> Any:
        self.calls.append(function)
        if function in self.failing:
            raise MoodleError(self.failing[function], "failure")
        responses = {
            "core_webservice_get_site_info": {"userid": 5, "fullname": "PRIVATE NAME"},
            "gradereport_user_get_grade_items": {
                "usergrades": [{"courseid": 1, "userid": 5, "gradeitems": self.grade_items}]
            },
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
    private_values = ("TEACHER", "987654", "GRADE", "111222", "333444", "forum.pdf")
    private_values += ("PRIVATE NAME", "CLASS AVERAGE", "777777", "888888")
    for private in private_values:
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


def long_material(id_: str, title: str, filename: str) -> Material:
    return Material(id_, 1, int(id_), "s", title, "resource", "/a folder/another/", filename, "u")


# 105 is a real case: a project on the desktop and a campus with a long address.
@pytest.mark.parametrize("root_length", [40, 105])
def test_long_paths_are_shortened_to_what_windows_allows(root_length: int) -> None:
    """Windows refuses paths over 259 characters, and the text version adds ".md.part"."""
    root = Path(Path.cwd().anchor, "r" * root_length)
    course = "Computer networks " * 5
    names = [("1", "Unit " * 20, "x" * 90 + " 1.pdf"), ("2", "Unit " * 20, "x" * 90 + " 2.pdf")]
    taken: dict[str, str] = {}
    for id_, title, filename in names:
        path = course_sync.free_path(long_material(id_, title, filename), course, taken, root)
        assert len(str(root / path)) <= course_sync.MAX_PATH_LENGTH
        assert path.suffix == ".pdf"
        # search_materials looks for the course folder by this name.
        assert path.parts[0] == course_sync.clean_name(course, course_sync.FOLDER_NAME_LENGTH)
        taken[id_] = path.as_posix()
    assert len(set(taken.values())) == 2


def test_two_long_activities_with_the_same_names_do_not_collide() -> None:
    root = Path(Path.cwd().anchor, "r" * 110)
    taken: dict[str, str] = {}
    for id_ in ("1", "2"):
        material = long_material(id_, "Unit " * 20, "x" * 90 + ".pdf")
        taken[id_] = course_sync.free_path(material, "Networks", taken, root).as_posix()
    assert taken["1"] != taken["2"]


def test_paths_that_fit_do_not_change() -> None:
    material = long_material("1", "Unit 1", "notes.pdf")
    path = course_sync.free_path(material, "Biology", {}, Path(Path.cwd().anchor, "r" * 110))
    assert path.as_posix() == "Biology/Materials/Unit 1/a folder/another/notes.pdf"


def test_without_disk_space_the_dates_still_arrive_and_the_files_wait(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    free = course_sync.MIN_FREE_SPACE + 5  # the files of the fake campus take 10
    monkeypatch.setattr(
        course_sync.shutil, "disk_usage", lambda _: SimpleNamespace(free=free)
    )
    result = run(campus, connection, tmp_path)
    assert campus.downloads == [] and result.downloaded == 0
    assert len(result.errors) == 1 and "2 files were not downloaded" in result.errors[0]
    assert len(local_database.read_assignments(connection, 1)) == 1
    assert len(local_database.read_grades(connection, 1)) == 1

    free += 100
    result = run(campus, connection, tmp_path)
    assert (result.downloaded, result.errors) == (2, [])


def test_a_file_that_cannot_be_written_does_not_stop_the_rest(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    """On Windows, a document that is open in another program cannot be replaced."""
    original = campus.download

    def locked(url: str, destination: Path) -> None:
        if "unit1.pdf" in url:
            raise PermissionError("in use")
        original(url, destination)

    campus.download = locked  # type: ignore[method-assign]
    result = run(campus, connection, tmp_path)
    assert (result.downloaded, result.errors) == (1, ["Module 10: in use"])


def test_only_graded_activities_are_kept(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    grades = local_database.read_grades(connection, 1)
    assert [(g.id, g.grade, g.feedback) for g in grades] == [(50, "8.50", "<p>Good</p>")]
    assert grades[0].detail == "8.50 / 10"


def test_a_new_or_changed_grade_is_news(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    campus.grade_items[0].update(graderaw=9, gradeformatted="9.00", feedback="<p>Better</p>")
    campus.grade_items[1].update(graderaw=5, gradeformatted="5.00")
    run(campus, connection, tmp_path)
    assert sorted(c for c in changes(connection) if c[0] == "grade") == [
        ("grade", "modified", "Item 50", "8.50 → 9.00; feedback"),
        ("grade", "new", "Item 51", "5.00 / 10"),
    ]


def test_hidden_grade_report_keeps_the_saved_grades(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    campus.failing["gradereport_user_get_grade_items"] = "nopermissions"
    result = run(campus, connection, tmp_path)
    assert result.errors == ["Biology (grades): failure [nopermissions]"]
    assert result.changes == 0
    assert len(local_database.read_grades(connection, 1)) == 1
    assert len(local_database.read_materials(connection, 1)) == 4


def test_a_slow_file_does_not_stop_the_rest_and_is_retried(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    original = campus.download

    def slow(url: str, destination: Path) -> None:
        if "unit1.pdf" in url:
            raise httpx.ReadTimeout("")  # httpx may give no message
        original(url, destination)

    campus.download = slow  # type: ignore[method-assign]
    result = run(campus, connection, tmp_path)
    assert (result.downloaded, result.errors) == (1, ["Module 10: ReadTimeout"])
    campus.download = original  # type: ignore[method-assign]
    assert run(campus, connection, tmp_path).downloaded == 1


def test_a_network_failure_in_a_course_does_not_stop_the_next_one(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    local_database.save_courses(connection, {1: "Biology", 2: "History"})
    local_database.follow(connection, [1, 2])
    original = campus.call

    def fail_in_biology(function: str, **params: Any) -> Any:
        if function == "core_course_get_contents" and params["courseid"] == 1:
            raise httpx.ReadTimeout("slow")
        return original(function, **params)

    campus.call = fail_in_biology  # type: ignore[method-assign]
    assert run(campus, connection, tmp_path).errors == ["Biology: slow"]
    synced = {c["name"]: c["synced"] for c in local_database.read_courses(connection)}
    assert synced == {"Biology": 0, "History": 1}


def test_without_network_it_does_not_try_every_file(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    """Each attempt can take 30 s: with hundreds of files it would be hours."""
    campus.modules = [module(10, "folder", *(file(f"{i}.pdf") for i in range(20)))]
    tried: list[str] = []

    def no_network(url: str, destination: Path) -> None:
        tried.append(url)
        raise httpx.ConnectError("no network")

    campus.download = no_network  # type: ignore[method-assign]
    result = run(campus, connection, tmp_path)
    assert len(tried) == course_sync.MAX_NETWORK_FAILURES
    assert "next sync" in result.errors[-1]


def test_when_the_campus_asks_to_go_slower_it_stops_at_once(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.modules = [module(10, "folder", *(file(f"{i}.pdf") for i in range(20)))]
    campus.failing["download"] = TOO_MANY_REQUESTS
    with pytest.raises(MoodleError):
        run(campus, connection, tmp_path)
    assert len(campus.downloads) == 1
    campus.failing.clear()
    assert run(campus, connection, tmp_path).downloaded == 21  # and the attachment


def test_a_firewall_that_blocks_the_files_is_not_insisted_on(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    campus.modules = [module(10, "folder", *(file(f"{i}.pdf") for i in range(20)))]
    campus.failing["download"] = "not_json"
    result = run(campus, connection, tmp_path)
    assert len(campus.downloads) == course_sync.MAX_NETWORK_FAILURES
    assert "next sync" in result.errors[-1]


def test_a_failing_calendar_does_not_stop_the_courses(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    campus.failing["core_calendar_get_action_events_by_timesort"] = "boom"
    campus.modules.append(module(14, "resource", file("unit2.pdf")))
    result = run(campus, connection, tmp_path)
    assert result.errors == ["Calendar: failure [boom]"]
    assert result.downloaded == 1
    assert changes(connection) == [("material", "new", "Module 14", "unit2.pdf")]
    assert [e.id for e in local_database.read_events(connection, 1)] == [40]


def test_failing_assignments_do_not_lose_the_files_of_the_course(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    before = local_database.read_assignments(connection, 1)
    campus.failing["mod_assign_get_assignments"] = "boom"
    campus.modules.append(module(14, "resource", file("unit2.pdf")))
    result = run(campus, connection, tmp_path)
    assert result.errors == ["Biology (assignments): failure [boom]"]
    assert result.downloaded == 1
    # Nothing is "removed": neither the assignment nor its attachment.
    assert changes(connection) == [("material", "new", "Module 14", "unit2.pdf")]
    assert local_database.read_assignments(connection, 1) == before
    names = {m.filename for m in local_database.read_materials(connection, 1)}
    assert {"brief.pdf", "unit2.pdf"} <= names


@pytest.mark.parametrize(
    ("formatted", "detail"),
    [
        ('<i class="icon fa fa-xmark" title="Fail"></i>7.00', "7.00 / 10"),
        ("7,50", "7,50 / 10"),
        ("Present", "Present"),  # a scale: its maximum is the number of options
        ("R&amp;D", "R&D"),
        ("79.09 %", "79.09 %"),
        ("-", "-"),
    ],
)
def test_grades_are_readable(formatted: str, detail: str) -> None:
    item = grade_item(50, "mod", graderaw=7, gradeformatted=formatted)
    grades = course_sync.read_grades(1, {"usergrades": [{"gradeitems": [item]}]})
    assert [g.detail for g in grades] == [detail]


def test_names_do_not_carry_html_entities(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    assert course_sync.read_courses([{"id": 1, "fullname": "R&amp;D"}]) == {1: "R&D"}
    campus.modules[0]["name"] = campus.assignments[0]["name"] = "Q &amp; A"
    campus.events[0]["name"] = campus.grade_items[0]["itemname"] = "Q &amp; A"
    run(campus, connection, tmp_path)
    assert "&amp;" not in "\n".join(connection.iterdump())


def test_a_course_that_hides_the_grades_is_not_an_error(
    campus: FakeCampus, connection: sqlite3.Connection, tmp_path: Path
) -> None:
    run(campus, connection, tmp_path)
    campus.failing["gradereport_user_get_grade_items"] = course_sync.HIDDEN_GRADES
    assert run(campus, connection, tmp_path).errors == []
    assert len(local_database.read_grades(connection, 1)) == 1


def test_the_report_counts_without_revealing_anything(campus: FakeCampus) -> None:
    secret = "PRIVATE"
    campus.modules += [
        module(14, "lti"),
        module(15, "resource", file(f"{secret}.PDF", filesize=60 * 1024**2)),
        module(16, "url", file(secret, type="url", fileurl="https://drive.google.com/PRIVATE")),
        {**module(17, "quiz"), "uservisible": False},
    ]
    campus.assignments[0].update(name=secret, teamsubmission=1)
    campus.grade_items[1].update(graderaw=2, gradeformatted=secret)
    original = campus.call

    def call(function: str, **params: Any) -> Any:
        if function == "core_webservice_get_site_info":
            return {"userid": 5, "fullname": secret, "release": "4.5", "functions": []}
        if function == "core_enrol_get_users_courses":
            return [{"id": 1, "fullname": secret, "enddate": 1}, {"id": 2, "fullname": secret}]
        if params.get("courseid") == 2 and function.startswith("gradereport"):
            raise MoodleError(course_sync.HIDDEN_GRADES, secret)
        if params.get("courseid") == 2 and function == "core_course_get_contents":
            raise httpx.ReadTimeout(secret)
        return original(function, **params)

    campus.call = call  # type: ignore[method-assign]
    text = campus_report.build(campus, [1, 2], NOW)  # type: ignore[arg-type]
    assert secret not in text and "example" not in text and "8.50" not in text
    for expected in (
        "Courses: 2 · finished 1 · without an end date 1",
        "NOT read: forum 1, lti 1, quiz 1",
        "Locked for you: 1",
        "Files: .pdf 3",
        "too big to download 1",
        "google.com 1",
        "in groups 2",  # the fake campus gives the same assignment in both courses
        "hide the grades: 1",
        "out of 10 1",
        "Problems: ReadTimeout 1",
    ):
        assert expected in text, expected
