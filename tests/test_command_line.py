import sqlite3
from contextlib import closing

import httpx
import pytest

from campus import campus_config, command_line, local_database
from campus.campus_config import Campus
from campus.models import Assignment, Change, Event, Grade, Material


@pytest.fixture(autouse=True)
def environment(campus: Campus, monkeypatch: pytest.MonkeyPatch) -> None:
    """An active campus in tmp_path, a fake token and no pauses."""
    monkeypatch.setattr(command_line.authentication, "read_token", lambda url: "T")
    monkeypatch.setattr("campus.moodle_client.time.sleep", lambda _: None)


def fake_campus(monkeypatch: pytest.MonkeyPatch, error: str | None = None) -> list[str]:
    """Answers like Moodle and returns the list of campuses it was created for."""
    used: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if error:
            return httpx.Response(200, json={"errorcode": error, "message": "x"})
        if b"get_site_info" in request.content:
            return httpx.Response(200, json={"userid": 5})
        assert b"returnusercount=0" in request.content
        courses = [{"id": 1, "fullname": "Biology"}, {"id": 2, "fullname": "History"}]
        return httpx.Response(200, json=courses)

    def create(url: str) -> httpx.Client:
        used.append(url)
        return httpx.Client(base_url=url, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(command_line, "create_http", create)
    return used


def test_list_and_follow_courses(
    campus: Campus, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    used = fake_campus(monkeypatch)
    assert command_line.main(["courses", "--follow", "2"]) == 0
    output = capsys.readouterr().out
    assert f"Campus: {campus.url}" in output
    assert "[ ]      1  Biology" in output
    assert "[x]      2  History" in output
    assert used == [campus.url]
    assert campus.database.exists()
    assert command_line.main(["courses", "--follow", "99"]) == 1
    assert "99" in capsys.readouterr().out


def test_functions_lists_only_the_names(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    info = {
        "username": "PRIVATE USER",
        "fullname": "PRIVATE NAME",
        "functions": [{"name": "mod_b", "version": "1"}, {"name": "core_a"}],
    }

    def create(url: str) -> httpx.Client:
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json=info))
        return httpx.Client(base_url=url, transport=transport)

    monkeypatch.setattr(command_line, "create_http", create)
    assert command_line.main(["functions"]) == 0
    output = capsys.readouterr().out
    assert output.index("core_a") < output.index("mod_b")
    assert "PRIVATE" not in output


def test_without_a_campus_every_command_points_to_setup(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_campus(monkeypatch)
    campus_config.CONFIG_FILE.unlink()
    for command in (["courses"], ["sync"], ["changes"], ["assignments"], ["extract"]):
        assert command_line.main(command) == 1
        assert "setup_campus.py" in capsys.readouterr().out


def test_two_campuses_do_not_mix_their_courses(
    campus: Campus, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    used = fake_campus(monkeypatch)
    assert command_line.main(["courses", "--follow", "1"]) == 0
    other = "https://example.org/moodle"
    campus_config.save_config(other, [campus.url, other])
    capsys.readouterr()

    assert command_line.main(["assignments"]) == 0
    assert command_line.main(["courses"]) == 0
    assert "[ ]      1  Biology" in capsys.readouterr().out  # not followed here
    assert used == [campus.url, other]
    assert (campus_config.CAMPUSES_FOLDER / "example.org_moodle/state.db").exists()


def test_sync_without_chosen_courses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_campus(monkeypatch)
    assert command_line.main(["sync"]) == 1
    assert "--follow" in capsys.readouterr().out


def test_a_full_disk_is_explained(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def full(*_: object) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    fake_campus(monkeypatch)
    monkeypatch.setattr(command_line, "command_courses", full)
    assert command_line.main(["courses"]) == 1
    assert "disk is full" in capsys.readouterr().out


def test_missing_or_expired_token_points_to_setup(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_campus(monkeypatch, error="invalidtoken")
    assert command_line.main(["courses"]) == 1
    assert "setup_campus.py" in capsys.readouterr().out
    monkeypatch.setattr(command_line.authentication, "read_token", lambda url: None)
    assert command_line.main(["courses"]) == 1
    assert "setup_campus.py" in capsys.readouterr().out


def test_cancelling_with_ctrl_c_shows_no_technical_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def cancel(*_: object) -> None:
        raise KeyboardInterrupt

    fake_campus(monkeypatch)
    monkeypatch.setattr(command_line, "command_courses", cancel)
    assert command_line.main(["courses", "--follow", "2"]) == 1
    assert "Cancelled" in capsys.readouterr().out


def test_extract_works_without_a_token_and_summarises(
    campus: Campus, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        command_line.authentication, "read_token", lambda _: pytest.fail("asks for the token")
    )
    assignment = Assignment(1, 1, 1, "Essay", "<p>Do this</p>", 0, 0, 0)
    image = Material("2:/a.png", 1, 2, "", "Photo", "resource", "/", "a.png")
    with closing(local_database.connect(campus.database)) as connection:
        local_database.save_courses(connection, {1: "Biology"})
        local_database.save_course_snapshot(connection, 1, [image], [assignment], [], [], 0)
        local_database.save_local_path(connection, image.id, "Biology/Materials/Photo/a.png")
    original = campus.files / "Biology/Materials/Photo/a.png"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"?")

    assert command_line.main(["extract"]) == 0
    output = capsys.readouterr().out
    assert "Extracted: 2." in output and "1 .png" in output
    assert (campus.text / "Biology/Assignments/Essay/description.md").exists()
    assert command_line.main(["extract"]) == 0
    assert "Extracted: 0." in capsys.readouterr().out
    assert command_line.main(["extract", "--all"]) == 0
    assert "Extracted: 2." in capsys.readouterr().out


def test_sync_extracts_when_it_finishes(
    campus: Campus, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_campus(monkeypatch)
    monkeypatch.setattr(
        command_line.course_sync, "synchronize", lambda *_: command_line.course_sync.Result()
    )
    assignment = Assignment(1, 1, 1, "Essay", "<p>Do this</p>", 0, 0, 0)
    with closing(local_database.connect(campus.database)) as connection:
        local_database.save_courses(connection, {1: "Biology"})
        local_database.follow(connection, [1])
        local_database.save_course_snapshot(connection, 1, [], [assignment], [], [], 0)
    assert command_line.main(["sync"]) == 0
    assert "Extracted: 1." in capsys.readouterr().out


def test_changes_and_assignments_work_without_a_token(
    campus: Campus, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        command_line.authentication, "read_token", lambda _: pytest.fail("asks for the token")
    )
    undated = Assignment(1, 1, 1, "Undated", "", 0, 0, 0)
    dated = Assignment(2, 1, 2, "Dated", "", 0, 1_800_000_000, 0, status="submitted")
    event = Event(3, 1, "Quiz", "quiz", 1_800_000_000)
    change = Change("assignment", "new", 1, "Dated", "detail")
    with closing(local_database.connect(campus.database)) as connection:
        local_database.save_courses(connection, {1: "Biology"})
        local_database.follow(connection, [1])
        local_database.save_course_snapshot(
            connection, 1, [], [undated, dated], [event], [change], 0
        )

    assert command_line.main(["assignments"]) == 0
    output = capsys.readouterr().out
    assert output.index("[submitted] Dated") < output.index("] Undated")
    assert "Quiz · Biology" in output

    assert command_line.main(["changes", "--mark-seen"]) == 0
    assert "[assignment · new] Dated (detail)" in capsys.readouterr().out
    assert command_line.main(["changes"]) == 0
    assert "There are no pending changes" in capsys.readouterr().out


def test_grades_and_attendance_work_without_a_token(
    campus: Campus, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        command_line.authentication, "read_token", lambda _: pytest.fail("asks for the token")
    )
    grade = Grade(50, 1, 20, "Essay", "assign", "8.50", 10, "<p>Good <b>work</b></p>", 0)
    with closing(local_database.connect(campus.database)) as connection:
        local_database.save_courses(connection, {1: "Biology"})
        local_database.follow(connection, [1])
        local_database.save_course_snapshot(connection, 1, [], [], [], [], 0, [grade])

    assert command_line.main(["grades"]) == 0
    output = capsys.readouterr().out
    assert "8.50 / 10" in output and "Essay" in output and "Good **work**" in output

    assert command_line.main(["attendance"]) == 0
    assert "no data, use --course 1" in capsys.readouterr().out
    saving = ["attendance", "--course", "1", "--hours", "160", "--required", "80"]
    assert command_line.main(saving) == 1
    assert command_line.main([*saving, "--missed", "200"]) == 1
    assert command_line.main([*saving, "--missed", "6"]) == 0
    assert "you can miss 26 h more" in capsys.readouterr().out
    assert command_line.main([*saving[:2], "9", *saving[3:], "--missed", "6"]) == 1
    assert "not enrolled in course 9" in capsys.readouterr().out


def test_report_needs_followed_courses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_campus(monkeypatch)
    assert command_line.main(["report"]) == 1
    assert "--follow" in capsys.readouterr().out
