"""Campus synchronisation and change detection, without an LLM."""

import hashlib
import re
import shutil
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from html import unescape
from pathlib import Path
from typing import Any

import httpx

from campus import local_database
from campus.models import (
    NO_ONLINE_SUBMISSION,
    STATUS_UNKNOWN,
    Assignment,
    Change,
    Event,
    Grade,
    Material,
)
from campus.moodle_client import TOO_MANY_REQUESTS, MoodleClient, MoodleError

# Forums, chats, wikis, glossaries and workshops are left out: they carry
# data about classmates.
MATERIAL_TYPES = frozenset({"resource", "folder", "page", "book", "url", "label"})
MB = 1024 * 1024
MAX_FILE_SIZE = 50 * MB
# Files are not downloaded if they would leave less than this. A full disk makes the
# whole computer fail, and the database and the text versions need some room too.
MIN_FREE_SPACE = 500 * MB
FOLDER_NAME_LENGTH = 60
# Of a downloaded file, with its folders. Without a special setting, Windows allows 259
# characters (247 for a folder), and the text version adds ".md.part" to the name.
MAX_PATH_LENGTH = 240
STATUS_CHECK_DAYS = 30
EVENTS_PER_PAGE = 50
STATUSES = {"submitted": "submitted", "draft": "draft"}
NOT_SUBMITTED = "not submitted"
# Activities and items the teacher adds by hand (e.g. an exam). Categories and the
# course total are left out: they change with every grade and would only add noise.
GRADE_ITEM_TYPES = frozenset({"mod", "manual"})
# The teacher hides the grade report of the course: normal, not an error.
HIDDEN_GRADES = "nopermissiontoviewgrades"
# What can go wrong with one request. It is recorded and the sync carries on.
FAILURES = (MoodleError, httpx.HTTPError)
# Except these: every other request would fail too, or annoy the campus.
STOP_EVERYTHING = frozenset({"invalidtoken", TOO_MANY_REQUESTS})
# In a row, downloading the files of one course. Each one can take 30 s: without a
# limit, losing the connection with hundreds of files left would mean hours.
MAX_NETWORK_FAILURES = 3
RESERVED_NAMES = re.compile(r"(CON|PRN|AUX|NUL|COM\d|LPT\d)(\..*)?", re.IGNORECASE)


@dataclass
class Result:
    changes: int = 0
    downloaded: int = 0
    no_space: int = 0  # files left for when there is disk space
    errors: list[str] = field(default_factory=list)


# --- From Moodle JSON to our models ---


def read_courses(response: list[dict[str, Any]]) -> dict[int, str]:
    # Moodle sends names as HTML: "R&amp;D".
    return {course["id"]: unescape(course["fullname"]) for course in response}


def read_materials(course_id: int, sections: list[dict[str, Any]]) -> list[Material]:
    materials = []
    for section in sections:
        for module in section["modules"]:
            if module["modname"] not in MATERIAL_TYPES or not module.get(
                "uservisible", True
            ):
                continue
            base = Material(
                id=str(module["id"]),
                course_id=course_id,
                cmid=module["id"],
                section=unescape(section["name"]),
                title=unescape(module["name"]),
                module_type=module["modname"],
            )
            if base.module_type == "label":
                materials.append(replace(base, text=module.get("description") or ""))
            for content in module.get("contents", []):
                # "content" is the index of a book; its chapters come separately.
                if content["type"] != "content":
                    materials.append(_with_file(base, content))
    return materials


def read_attachments(assignment: dict[str, Any]) -> list[Material]:
    """Files of an assignment's description, as one more material."""
    base = Material(
        id="",
        course_id=assignment["course"],
        cmid=assignment["cmid"],
        section="Assignments",
        title=unescape(assignment["name"]),
        module_type="assign",
    )
    return [
        _with_file(base, file, prefix=f"/{field_name}")
        for field_name in ("introfiles", "introattachments", "activityattachments")
        for file in assignment.get(field_name, [])
    ]


def _with_file(base: Material, data: dict[str, Any], prefix: str = "") -> Material:
    """Copies only the fields we want: `author` and `userid` are left out."""
    folder = prefix + (data.get("filepath") or "/")
    filename = data["filename"]
    return replace(
        base,
        id=f"{base.cmid}:{folder}{filename}",
        folder=folder,
        filename=filename,
        url=data.get("fileurl") or "",
        size=data.get("filesize") or 0,
        modified=data.get("timemodified") or 0,
    )


def read_assignment(data: dict[str, Any]) -> Assignment:
    return Assignment(
        id=data["id"],
        course_id=data["course"],
        cmid=data["cmid"],
        title=unescape(data["name"]),
        description=(data.get("intro") or "") + (data.get("activity") or ""),
        opens=data["allowsubmissionsfromdate"],
        due=data["duedate"],
        cutoff=data["cutoffdate"],
        status=NO_ONLINE_SUBMISSION if data["nosubmissions"] else STATUS_UNKNOWN,
    )


def read_submission_status(response: dict[str, Any]) -> tuple[str, int]:
    """Status of your submission and extension. Grades, comments and group are ignored."""
    attempt = response.get("lastattempt")
    if attempt is None:
        return STATUS_UNKNOWN, 0
    submission = attempt.get("teamsubmission") or attempt.get("submission") or {}
    status = STATUSES.get(submission.get("status", ""), NOT_SUBMITTED)
    return status, attempt.get("extensionduedate") or 0


def read_events(events: list[dict[str, Any]]) -> list[Event]:
    """Course dates that are not assignments (those come through their own function)."""
    return [
        Event(
            e["id"], e["course"]["id"], unescape(e["name"]), e["modulename"], e["timesort"]
        )
        for e in events
        if e.get("course") and e.get("modulename") not in (None, "", "assign")
    ]


def read_grade(item: dict[str, Any]) -> tuple[str, float]:
    """The grade as plain text, and its maximum (0 if it makes no sense).

    Since 4.0 Moodle may put an icon (HTML) before the grade. In a scale ("Pass") the
    maximum is the number of options, so only a number is "out of" something.
    """
    grade = unescape(re.sub(r"<[^>]*>", "", item.get("gradeformatted") or "")).strip()
    is_number = re.fullmatch(r"-?[\d.,\s]+", grade)
    return grade or "-", (item.get("grademax") or 0) if is_number else 0


def read_grades(course_id: int, response: dict[str, Any]) -> list[Grade]:
    """Only the items that already have a grade or feedback: a new one means
    "you have been graded". Class average, rank and number of students are left out."""
    grades = []
    for report in response.get("usergrades", []):
        for item in report.get("gradeitems", []):
            feedback = item.get("feedback") or ""
            if item.get("itemtype") not in GRADE_ITEM_TYPES:
                continue
            if item.get("graderaw") is None and not feedback:
                continue
            grade, maximum = read_grade(item)
            grades.append(
                Grade(
                    id=item["id"],
                    course_id=course_id,
                    cmid=item.get("cmid") or 0,
                    title=unescape(item.get("itemname") or ""),
                    module_type=item.get("itemmodule") or "",
                    grade=grade,
                    maximum=maximum,
                    feedback=feedback,
                    graded=item.get("gradedategraded") or 0,
                )
            )
    return grades


# --- Changes ---


def compare[T: (Material, Assignment, Event, Grade)](
    before: Sequence[T], now: Sequence[T]
) -> list[Change]:
    """Differences between two snapshots of the same course, grouped by activity."""
    previous = {item.id: item for item in before}
    current = {item.id for item in now}
    groups: dict[tuple[str, int], tuple[T, list[str]]] = {}

    def note(change: str, item: T, detail: str) -> None:
        _, details = groups.setdefault((change, item.group), (item, []))
        if detail and detail not in details:
            details.append(detail)

    for item in now:
        old = previous.get(item.id)
        if old is None:
            note("new", item, item.detail)
        elif differences := item.changes(old):
            note("modified", item, differences)
    for item in before:
        if item.id not in current:
            note("removed", item, item.detail)

    return [
        Change(item.kind, change, item.course_id, item.title, _summarize(details))
        for (change, _), (item, details) in groups.items()
    ]


def _summarize(details: list[str], limit: int = 5) -> str:
    text = "; ".join(details[:limit])
    extra = len(details) - limit
    return f"{text}; and {extra} more" if extra > 0 else text


# --- Local files ---


def clean_name(name: str, max_length: int = 80) -> str:
    """A name that is valid on Windows. If it has to change, a hash of the original
    is added so that two different names never end up as the same file."""
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if clean == name and len(name) <= max_length and name:
        if not RESERVED_NAMES.fullmatch(name):
            return name
    mark = hashlib.sha256(name.encode()).hexdigest()[:6]
    # Only ".pdf" and the like: "Unit 2. DATA AND MORE" has no extension.
    found = re.search(r"\.\w{1,9}$", clean)
    extension = found.group() if found else ""
    base = clean.removesuffix(extension)[: max_length - len(extension) - 7].rstrip(" .")
    return f"{base}-{mark}{extension}"


def path_for(
    material: Material, course_name: str, max_length: int = MAX_PATH_LENGTH
) -> Path:
    """Path relative to the files folder: course / Assignments or Materials /
    activity / file. The names are shortened only if they do not fit in `max_length`."""
    # The course folder is never shortened further: search_materials looks for it.
    base = Path(
        clean_name(course_name, FOLDER_NAME_LENGTH),
        "Assignments" if material.module_type == "assign" else "Materials",
    )
    folders = [part for part in material.folder.split("/") if part]
    path = base.joinpath(
        clean_name(material.title, FOLDER_NAME_LENGTH),
        *(clean_name(folder, FOLDER_NAME_LENGTH) for folder in folders),
        clean_name(material.filename),
    )
    for length in (40, 28, 18):
        if len(str(path)) <= max_length:
            break
        path = base.joinpath(
            clean_name(material.title, length),
            *([clean_name("/".join(folders), length)] if folders else []),
            clean_name(material.filename, length),
        )
    return path


def free_path(
    material: Material, course_name: str, taken: dict[str, str], root: Path
) -> Path:
    """Like `path_for`, for a file inside `root`, but never overwrites the file of
    another material.

    The activity id is added to its folder only if the path already belongs to
    another one.
    """
    max_length = MAX_PATH_LENGTH - len(str(root.resolve())) - 1
    path = path_for(material, course_name, max_length)
    # On Windows "A.pdf" and "a.pdf" are the same file.
    used = {p.lower() for id_, p in taken.items() if id_ != material.id}
    if path.as_posix().lower() not in used:
        return path
    title = f"{material.title} ({material.cmid})"
    return path_for(replace(material, title=title), course_name, max_length)


def _download_pending(
    client: MoodleClient,
    connection: sqlite3.Connection,
    root: Path,
    course: sqlite3.Row,
    result: Result,
) -> None:
    paths = local_database.local_paths(connection)
    network_failures = 0
    for material in local_database.read_materials(connection, course["id"]):
        local = paths.get(material.id)
        if local and (root / local).exists():
            continue
        # External links and huge files stay as links only.
        if not material.url.startswith(client.files_url) or material.size > MAX_FILE_SIZE:
            continue
        if shutil.disk_usage(root).free - material.size < MIN_FREE_SPACE:
            result.no_space += 1
            continue
        relative = free_path(material, course["name"], paths, root)
        destination = root / relative
        if not destination.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Path outside the files folder: {destination}")
        try:
            client.download(material.url, destination)
        # OSError: e.g. on Windows, the old version is open in another program.
        except (*FAILURES, OSError) as error:
            _record_error(result, material.title, error)
            # A web page instead of the file (not_json): a firewall or maintenance.
            is_network = isinstance(error, httpx.HTTPError) or (
                isinstance(error, MoodleError) and error.code == "not_json"
            )
            network_failures = network_failures + 1 if is_network else 0
            if network_failures == MAX_NETWORK_FAILURES:
                result.errors.append(
                    f"{course['name']}: the connection keeps failing, so its other "
                    "files are left for the next sync"
                )
                return
            continue
        network_failures = 0
        paths[material.id] = relative.as_posix()
        local_database.save_local_path(connection, material.id, paths[material.id])
        result.downloaded += 1


# --- Orchestration ---


def _record_error(
    result: Result, where: str, error: MoodleError | httpx.HTTPError | OSError
) -> None:
    """Records the error and carries on, unless it makes no sense to go on."""
    if isinstance(error, MoodleError) and error.code in STOP_EVERYTHING:
        raise error
    # Some network errors carry no message, only their type.
    result.errors.append(f"{where}: {str(error) or type(error).__name__}")


def update_courses(client: MoodleClient, connection: sqlite3.Connection) -> None:
    """Brings the list of your courses up to date, without changing which ones you follow."""
    user_id = client.call("core_webservice_get_site_info")["userid"]
    # returnusercount=0: we do not need to know how many students there are.
    response = client.call(
        "core_enrol_get_users_courses", userid=user_id, returnusercount=0
    )
    local_database.save_courses(connection, read_courses(response))


def _fetch_events(client: MoodleClient, now: int) -> list[Event]:
    events: list[dict[str, Any]] = []
    last = 0
    while True:
        page = client.call(
            "core_calendar_get_action_events_by_timesort",
            timesortfrom=now,
            aftereventid=last,
            limitnum=EVENTS_PER_PAGE,
        )["events"]
        events.extend(page)
        if len(page) < EVENTS_PER_PAGE:
            return read_events(events)
        last = page[-1]["id"]


def _fetch_assignments(
    client: MoodleClient, course: sqlite3.Row, result: Result
) -> list[dict[str, Any]] | None:
    """None if they cannot be read."""
    try:
        response = client.call("mod_assign_get_assignments", courseids=[course["id"]])
        # Without access, Moodle gives no error: it leaves the course out. That must
        # not be mistaken for "the teacher removed every assignment".
        if not response["courses"]:
            raise MoodleError("no_access", "Moodle does not return the course assignments")
    except FAILURES as error:
        _record_error(result, f"{course['name']} (assignments)", error)
        return None
    return response["courses"][0]["assignments"]


def _with_status(
    client: MoodleClient,
    assignment: Assignment,
    previous: Assignment | None,
    now: int,
    result: Result,
) -> Assignment:
    """Adds status and extension; if they are not checked, keeps the known ones."""
    if assignment.status == NO_ONLINE_SUBMISSION:
        return assignment
    if previous:
        assignment = replace(
            assignment, status=previous.status, extension=previous.extension
        )
    old = (
        assignment.effective_due
        and assignment.effective_due < now - STATUS_CHECK_DAYS * 86400
    )
    closed = assignment.cutoff and assignment.cutoff < now
    known = assignment.status != STATUS_UNKNOWN
    if old and known and (assignment.status == "submitted" or closed):
        return assignment
    try:
        response = client.call(
            "mod_assign_get_submission_status", assignid=assignment.id
        )
    except FAILURES as error:
        _record_error(result, assignment.title, error)
        return assignment
    status, extension = read_submission_status(response)
    return replace(assignment, status=status, extension=extension)


def _fetch_grades(
    client: MoodleClient, course: sqlite3.Row, user_id: int, result: Result
) -> list[Grade] | None:
    """None if they cannot be read (e.g. the course hides the grade report)."""
    try:
        response = client.call(
            "gradereport_user_get_grade_items", courseid=course["id"], userid=user_id
        )
    except FAILURES as error:
        if not (isinstance(error, MoodleError) and error.code == HIDDEN_GRADES):
            _record_error(result, f"{course['name']} (grades)", error)
        return None
    return read_grades(course["id"], response)


def _sync_course(
    client: MoodleClient,
    connection: sqlite3.Connection,
    course: sqlite3.Row,
    events: list[Event] | None,
    user_id: int,
    now: int,
    result: Result,
) -> None:
    course_id = course["id"]
    sections = client.call("core_course_get_contents", courseid=course_id)
    if not sections:
        raise MoodleError("empty_course", "Moodle returns no sections")
    assignment_data = _fetch_assignments(client, course, result)

    materials_before = local_database.read_materials(connection, course_id)
    assignments_before = local_database.read_assignments(connection, course_id)
    events_before = local_database.read_events(connection, course_id)
    materials = read_materials(course_id, sections)
    # What could not be read stays as it was saved: it has not been removed.
    if events is None:
        events = events_before
    if assignment_data is None:
        assignments = assignments_before
        materials.extend(m for m in materials_before if m.module_type == "assign")
    else:
        for data in assignment_data:
            materials.extend(read_attachments(data))
        previous = {a.id: a for a in assignments_before}
        assignments = [
            _with_status(client, assignment, previous.get(assignment.id), now, result)
            for assignment in map(read_assignment, assignment_data)
        ]
    grades = _fetch_grades(client, course, user_id, result)

    changes: list[Change] = []
    if course["synced"]:  # the first time everything would be "new"
        changes += compare(materials_before, materials)
        changes += compare(assignments_before, assignments)
        # An event disappears when its date passes or it is completed: not news.
        event_changes = compare(events_before, events)
        changes += [c for c in event_changes if c.change != "removed"]
        if grades is not None:
            grade_changes = compare(local_database.read_grades(connection, course_id), grades)
            changes += [c for c in grade_changes if c.change != "removed"]

    local_database.save_course_snapshot(
        connection, course_id, materials, assignments, events, changes, now, grades
    )
    result.changes += len(changes)


def synchronize(
    client: MoodleClient, connection: sqlite3.Connection, root: Path, now: int
) -> Result:
    """Synchronises the followed courses. If one fails, it carries on with the rest."""
    result = Result()
    root.mkdir(parents=True, exist_ok=True)
    courses = local_database.read_courses(connection, only_followed=True)
    user_id = client.call("core_webservice_get_site_info")["userid"]
    events: list[Event] | None = None  # None = the calendar could not be read
    try:
        events = _fetch_events(client, now)
    except FAILURES as error:
        _record_error(result, "Calendar", error)
    for course in courses:
        own_events = None
        if events is not None:
            own_events = [e for e in events if e.course_id == course["id"]]
        try:
            _sync_course(client, connection, course, own_events, user_id, now, result)
        except FAILURES as error:
            _record_error(result, course["name"], error)
            continue
        _download_pending(client, connection, root, course, result)
    if result.no_space:
        free = shutil.disk_usage(root).free // MB
        result.errors.append(
            f"Disk space: {result.no_space} files were not downloaded, because only "
            f"{free} MB are free and {MIN_FREE_SPACE // MB} MB are always left. Dates and "
            "grades are up to date. Free some space and synchronise again to get them"
        )
    return result
