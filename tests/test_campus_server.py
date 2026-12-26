"""The server is tested with the SDK's in-memory client: no processes, no network."""

import errno
import re
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import Client

from campus import campus_config, local_database
from campus.campus_config import Campus
from campus.models import Assignment, Change, Event, Grade, Material
from mcp_server import campus_server

pytestmark = pytest.mark.anyio
TOKEN = "secret-token"
LONG_COURSE = "Example course with a very long name to check shortened folders. FINAL"
# Paths as Claude sees them: relative to the project.
TEXT = "campuses/moodle.example.com/text"
FILES = "campuses/moodle.example.com/files"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def environment(campus: Campus, monkeypatch: pytest.MonkeyPatch) -> None:
    """An active campus in tmp_path, a fake token and no network."""
    monkeypatch.setattr(campus_server.authentication, "read_token", lambda url: TOKEN)
    monkeypatch.setattr(
        campus_server, "create_http", lambda url: pytest.fail("uses the network")
    )
    monkeypatch.setattr("campus.moodle_client.time.sleep", lambda _: None)

    submitted = Assignment(
        1, 1, 10, "Already done", "", 0, 1_800_000_000, 0, status="submitted"
    )
    pending = Assignment(2, 1, 20, "Lab report", "<p>Use <b>tables</b></p>", 0, 0, 0)
    attachment = Material(
        "20:/a.pdf", 1, 20, "Assignments", "Lab report", "assign", "/", "a.pdf"
    )
    event = Event(3, 1, "Exam", "quiz", 1_800_000_000)
    change = Change("assignment", "new", 1, "Lab report", "")
    grade = Grade(7, 1, 10, "Already done", "assign", "8.50", 10, "<p>Good <b>work</b></p>", 0)
    with closing(local_database.connect(campus.database)) as connection:
        local_database.save_courses(connection, {1: "Biology", 2: LONG_COURSE})
        local_database.follow(connection, [1, 2])
        local_database.save_course_snapshot(
            connection, 1, [attachment], [submitted, pending], [event], [change], 0, [grade]
        )
        local_database.save_local_path(
            connection, attachment.id, "Biology/Assignments/Lab report/a.pdf"
        )


def write(path: str, content: str) -> None:
    file = campus_config.active_campus().text / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")


async def call(tool: str, **arguments: Any) -> tuple[bool, str]:
    """Returns (is_error, text), which is what Claude sees."""
    async with Client(campus_server.mcp) as client:
        result = await client.call_tool(tool, arguments)
    return bool(result.is_error), "\n".join(c.text for c in result.content)


async def test_the_program_is_not_changed_during_a_sync() -> None:
    with campus_server._syncing:
        is_error, text = await call("install_update")
    assert is_error and "A synchronisation is running" in text


async def test_only_the_agreed_tools_exist() -> None:
    async with Client(campus_server.mcp) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == {
        "check_update",
        "install_update",
        "skip_update",
        "sync_campus",
        "list_changes",
        "list_assignments",
        "assignment_details",
        "search_materials",
        "read_material",
        "list_grades",
        "attendance_status",
        "set_attendance",
        "list_courses",
        "follow_courses",
    }


async def test_without_a_campus_every_tool_points_to_setup() -> None:
    campus_config.CONFIG_FILE.unlink()
    for tool, arguments in (
        ("sync_campus", {}),
        ("list_changes", {}),
        ("list_assignments", {}),
        ("assignment_details", {"assignment_id": 2}),
        ("search_materials", {"query": "x"}),
        ("read_material", {"path": f"{TEXT}/a.md"}),
        ("list_grades", {}),
        ("attendance_status", {}),
        ("list_courses", {}),
        ("follow_courses", {"course_ids": [1]}),
        (
            "set_attendance",
            {"course": "bio", "total_hours": 1, "required_percent": 80, "missed_hours": 0},
        ),
    ):
        is_error, text = await call(tool, **arguments)
        assert is_error and "setup_campus.py" in text, tool


async def test_switching_campus_needs_no_restart(
    campus: Campus, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = "https://example.org/moodle"
    campus_config.save_config(other, [campus.url, other])
    for tool in ("list_assignments", "sync_campus"):  # no course is followed there yet
        monkeypatch.setattr(campus_server, "create_http", lambda url: httpx.Client())
        is_error, text = await call(tool)
        assert is_error and "/courses" in text
    campus_config.save_config(campus.url, [campus.url, other])
    is_error, text = await call("list_assignments")
    assert not is_error and "Lab report" in text


async def test_changes_are_only_marked_seen_on_request() -> None:
    for mark in (False, True):
        _, text = await call("list_changes", mark_seen=mark)
        assert text == "[assignment · new] Lab report · Biology"
    assert await call("list_changes") == (False, "There are no pending changes.")


async def test_list_grades_gives_grade_and_feedback() -> None:
    is_error, text = await call("list_grades", course="biology")
    assert not is_error
    assert "== Biology: 1 graded ==" in text
    assert "8.50 / 10 · Already done" in text and "Feedback: Good **work**" in text


async def test_attendance_is_saved_and_calculated() -> None:
    _, text = await call("attendance_status", course="biology")
    assert "no data" in text
    is_error, text = await call(
        "set_attendance", course="o", total_hours=160, required_percent=80, missed_hours=6
    )
    assert is_error and "several courses" in text
    is_error, text = await call(
        "set_attendance", course="bio", total_hours=160, required_percent=120, missed_hours=6
    )
    assert is_error and "percentage" in text
    is_error, text = await call(
        "set_attendance", course="bio", total_hours=160, required_percent=80, missed_hours=6
    )
    assert not is_error and "you can miss 26 h more" in text
    _, text = await call("attendance_status", course="biology")
    assert "6 of 160 h missed, 80 % required" in text


async def test_list_assignments_hides_submitted_ones_unless_asked() -> None:
    _, text = await call("list_assignments", course="biology")
    assert "id 2 · no date" in text and "Exam" in text
    assert "Already done" not in text
    _, text = await call("list_assignments", only_pending=False)
    assert text.index("Already done") < text.index("Lab report")  # no date, last
    is_error, text = await call("list_assignments", course="Physics")
    assert is_error and "Biology" in text


async def test_list_assignments_says_what_time_it_is() -> None:
    """/due-soon needs it, and the `date` command does not work in every terminal."""
    _, text = await call("list_assignments")
    assert re.match(r"Now: [A-Z][a-z]+day \d{4}-\d\d-\d\d \d\d:\d\d\n", text)


async def test_assignment_details_gives_description_and_attachments() -> None:
    _, text = await call("assignment_details", assignment_id=2)
    assert "Use **tables**" in text
    assert f"- {FILES}/Biology/Assignments/Lab report/a.pdf (no Markdown" in text
    write("Biology/Assignments/Lab report/a.pdf.md", "x")
    _, text = await call("assignment_details", assignment_id=2)
    assert f"- {TEXT}/Biology/Assignments/Lab report/a.pdf.md (original: {FILES}/" in text
    is_error, text = await call("assignment_details", assignment_id=99)
    assert is_error and "99" in text


async def test_search_joins_lines_of_one_page_but_not_pages() -> None:
    write(
        "Biology/Materials/U1/u1.pdf.md",
        "- Course: Biology\n\n## Page 1\nFOTOSÍNTESIS\nen la célula\n"
        "## Page 2\nfotosíntesis sola\n## Page 3\ncélula sola",
    )
    is_error, text = await call("search_materials", query="fotosintesis celula")
    assert not is_error and "Pages found: 1." in text
    assert f"{TEXT}/Biology/Materials/U1/u1.pdf.md · Page 1" in text
    assert "  4: FOTOSÍNTESIS\n  5: en la célula" in text


async def test_search_cites_the_file_inside_a_zip() -> None:
    write(
        "Biology/Materials/U1/u.zip.md",
        "## File: a.pdf\n### Page 2\nhello\n## File: b.txt\nadiós",
    )
    _, text = await call("search_materials", query="hello")
    assert "u.zip.md · File: a.pdf, Page 2" in text
    _, text = await call("search_materials", query="adios")
    assert "u.zip.md · File: b.txt\n" in text


async def test_search_puts_materials_first_and_ignores_the_course_name() -> None:
    write("Biology/Assignments/A/a.md", "cell cell cell")
    write("Biology/Materials/Z/z.md", "- Course: Biology\ncell")
    _, text = await call("search_materials", query="cell")
    assert text.index("Materials/Z") < text.index("Assignments/A")
    is_error, text = await call("search_materials", query="biology")
    assert not is_error and "synonyms" in text


async def test_search_filters_by_course_even_if_the_folder_is_shortened() -> None:
    folder = campus_server.course_sync.clean_name(
        LONG_COURSE, campus_server.course_sync.FOLDER_NAME_LENGTH
    )
    assert "FINAL" not in folder
    write(f"{folder}/Materials/T/t.md", "activity")
    write("Biology/Materials/T/t.md", "activity")
    _, text = await call("search_materials", query="activity", course="final")
    assert "Pages found: 1." in text and folder in text


async def test_search_finds_a_renamed_course(campus: Campus) -> None:
    """What was already downloaded stays in the folder with the old name."""
    write("Biology/Assignments/Lab report/a.pdf.md", "photosynthesis")
    with closing(local_database.connect(campus.database)) as connection:
        local_database.save_courses(connection, {1: "Biology 2026-27"})
    write("Biology 2026-27/Materials/New/b.pdf.md", "photosynthesis")
    _, text = await call("search_materials", query="photosynthesis", course="2026")
    assert "Pages found: 2." in text


async def test_search_limits_the_results() -> None:
    pages = "\n".join(f"## Page {n}\ncell" for n in range(1, 31))
    write("Biology/Materials/T/t.md", pages)
    _, text = await call("search_materials", query="cell")
    assert "Pages found: 30. Showing 20" in text
    assert text.count("t.md · Page") == 20


async def test_read_material_in_pieces_rebuilds_the_file() -> None:
    content = "\n".join(f"line {n} " + "x" * 90 for n in range(1000))
    write("Biology/Materials/T/t.md", content)
    path = f"{TEXT}/Biology/Materials/T/t.md"
    read: list[str] = []
    while len(read) < 1000:
        is_error, text = await call("read_material", path=path, from_line=len(read) + 1)
        assert not is_error and len(text) < campus_server.MAX_CHARACTERS + 500
        read += [line for line in text.split("\n") if not line.startswith("[")]
    assert "\n".join(read) == content
    is_error, _ = await call("read_material", path=path, from_line=1001)
    assert is_error


async def test_read_material_does_not_leave_the_text_folder(
    campus: Campus, project: Path
) -> None:
    write("Biology/a.md", "fine")
    write("Biology/a.txt", "SECRET")
    campus.files.mkdir()
    (campus.files / "b.md").write_text("SECRET", encoding="utf-8")
    for name in ("outside.md", ".env"):
        (project / name).write_text("SECRET", encoding="utf-8")
    # Another campus is not readable either while it is not the active one.
    other = project / "campuses/example.org_moodle/text/a.md"
    other.parent.mkdir(parents=True)
    other.write_text("SECRET", encoding="utf-8")

    assert "fine" in (await call("read_material", path=f"{TEXT}/Biology/a.md"))[1]
    for path in (
        f"{TEXT}/../../../outside.md",
        "../outside.md",
        "outside.md",
        ".env",
        "config.toml",
        f"{FILES}/b.md",
        "campuses/example.org_moodle/text/a.md",
        f"{TEXT}/Biology/a.txt",
        f"{TEXT}/Biology",
        str(project / "outside.md"),
        str(campus.text / "Biology/a.md"),
        "//server/share/a.md",
    ):
        is_error, text = await call("read_material", path=path)
        assert is_error and "SECRET" not in text, path
        assert "https://" not in text, path  # nothing from config.toml either


def fake_campus(monkeypatch: pytest.MonkeyPatch, response: httpx.Response) -> list[str]:
    used: list[str] = []
    transport = httpx.MockTransport(lambda _: response)

    def create(url: str) -> httpx.Client:
        used.append(url)
        return httpx.Client(base_url=url, transport=transport)

    monkeypatch.setattr(campus_server, "create_http", create)
    return used


async def test_sync_without_or_with_expired_token_points_to_setup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expired = {"errorcode": "invalidtoken", "message": "Invalid token"}
    fake_campus(monkeypatch, httpx.Response(200, json=expired))
    is_error, text = await call("sync_campus")
    assert is_error and "setup_campus.py" in text and TOKEN not in text

    monkeypatch.setattr(campus_server.authentication, "read_token", lambda url: None)
    is_error, text = await call("sync_campus")
    assert is_error and "setup_campus.py" in text


async def test_courses_are_chosen_from_the_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if b"get_site_info" in request.content:
            return httpx.Response(200, json={"userid": 5, "fullname": "PRIVATE NAME"})
        courses = [{"id": 1, "fullname": "Biology"}, {"id": 3, "fullname": "R&amp;D"}]
        return httpx.Response(200, json=courses)

    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(
        campus_server, "create_http", lambda url: httpx.Client(base_url=url, transport=transport)
    )
    is_error, text = await call("list_courses")
    assert not is_error and "PRIVATE" not in text and TOKEN not in text
    assert "id 1 · [followed] Biology" in text and "id 3 · [not followed] R&D" in text

    is_error, text = await call("follow_courses", course_ids=[1, 3])
    assert not is_error and "Followed: Biology; R&D." in text
    assert f"No longer followed: {LONG_COURSE}." in text
    _, text = await call("list_courses")
    assert "id 3 · [followed] R&D" in text


async def test_a_wrong_selection_of_courses_changes_nothing(campus: Campus) -> None:
    for ids in ([1, 99], []):
        is_error, text = await call("follow_courses", course_ids=ids)
        assert is_error, ids
    with closing(local_database.connect(campus.database)) as connection:
        followed = local_database.read_courses(connection, only_followed=True)
    assert [c["id"] for c in followed] == [1, 2]


async def test_list_courses_explains_what_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    expired = {"errorcode": "invalidtoken", "message": "Invalid token"}
    fake_campus(monkeypatch, httpx.Response(200, json=expired))
    is_error, text = await call("list_courses")
    assert is_error and "setup_campus.py" in text and TOKEN not in text


async def test_sync_with_a_full_disk_explains_it(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    fake_campus(monkeypatch, httpx.Response(200))
    monkeypatch.setattr(campus_server.course_sync, "synchronize", fail)
    is_error, text = await call("sync_campus")
    assert is_error and "No space left on device" in text


async def test_sync_without_connection_explains_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_: object) -> None:
        raise httpx.ConnectError("no network")

    fake_campus(monkeypatch, httpx.Response(200))
    monkeypatch.setattr(campus_server.course_sync, "synchronize", fail)
    is_error, text = await call("sync_campus")
    assert is_error and "Could not connect" in text and TOKEN not in text


async def test_sync_summarises_extracts_and_refuses_two_at_once(
    campus: Campus, monkeypatch: pytest.MonkeyPatch
) -> None:
    used = fake_campus(monkeypatch, httpx.Response(200))
    result = campus_server.course_sync.Result(
        changes=2, downloaded=1, errors=["Biology: x"]
    )
    monkeypatch.setattr(campus_server.course_sync, "synchronize", lambda *_: result)
    with campus_server._syncing:
        is_error, text = await call("sync_campus")
        assert is_error and "already running" in text

    is_error, text = await call("sync_campus")  # the lock is free afterwards
    assert not is_error and "Changes: 2. Downloaded: 1." in text
    assert "Error in Biology: x" in text
    assert used == [campus.url]
    assert (campus.text / "Biology/Assignments/Lab report/description.md").exists()
