"""Campus synchronisation and change detection, without an LLM."""

import hashlib
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from campus import local_database
from campus.models import (
    NO_ONLINE_SUBMISSION,
    STATUS_UNKNOWN,
    Assignment,
    Change,
    Event,
    Material,
)
from campus.moodle_client import MoodleClient, MoodleError

# Forums, chats, wikis, glossaries and workshops are left out: they carry
# data about classmates.
MATERIAL_TYPES = frozenset({"resource", "folder", "page", "book", "url", "label"})
MAX_FILE_SIZE = 50 * 1024 * 1024
FOLDER_NAME_LENGTH = 60
STATUS_CHECK_DAYS = 30
EVENTS_PER_PAGE = 50
STATUSES = {"submitted": "submitted", "draft": "draft"}
NOT_SUBMITTED = "not submitted"
RESERVED_NAMES = re.compile(r"(CON|PRN|AUX|NUL|COM\d|LPT\d)(\..*)?", re.IGNORECASE)


@dataclass
class Result:
    changes: int = 0
    downloaded: int = 0
    errors: list[str] = field(default_factory=list)


# --- From Moodle JSON to our models ---


def read_courses(response: list[dict[str, Any]]) -> dict[int, str]:
    return {course["id"]: course["fullname"] for course in response}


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
                section=section["name"],
                title=module["name"],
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
        title=assignment["name"],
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
        title=data["name"],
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
        Event(e["id"], e["course"]["id"], e["name"], e["modulename"], e["timesort"])
        for e in events
        if e.get("course") and e.get("modulename") not in (None, "", "assign")
    ]


# --- Changes ---


def compare[T: (Material, Assignment, Event)](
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


def path_for(material: Material, course_name: str) -> Path:
    """Path relative to the files folder: course / Assignments or Materials /
    activity / file."""
    folders = [part for part in material.folder.split("/") if part]
    return Path(
        clean_name(course_name, FOLDER_NAME_LENGTH),
        "Assignments" if material.module_type == "assign" else "Materials",
        clean_name(material.title, FOLDER_NAME_LENGTH),
        *(clean_name(folder, FOLDER_NAME_LENGTH) for folder in folders),
        clean_name(material.filename),
    )


def free_path(material: Material, course_name: str, taken: dict[str, str]) -> Path:
    """Like `path_for`, but never overwrites the file of another material.

    The activity id is added to its folder only if the path already belongs to
    another one.
    """
    path = path_for(material, course_name)
    # On Windows "A.pdf" and "a.pdf" are the same file.
    used = {p.lower() for id_, p in taken.items() if id_ != material.id}
    if path.as_posix().lower() not in used:
        return path
    title = f"{material.title} ({material.cmid})"
    return path_for(replace(material, title=title), course_name)


def _download_pending(
    client: MoodleClient,
    connection: sqlite3.Connection,
    root: Path,
    course: sqlite3.Row,
    result: Result,
) -> None:
    paths = local_database.local_paths(connection)
    for material in local_database.read_materials(connection, course["id"]):
        local = paths.get(material.id)
        if local and (root / local).exists():
            continue
        # External links and huge files stay as links only.
        if not material.url.startswith(client.files_url) or material.size > MAX_FILE_SIZE:
            continue
        relative = free_path(material, course["name"], paths)
        destination = root / relative
        if not destination.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Path outside the files folder: {destination}")
        try:
            client.download(material.url, destination)
        except MoodleError as error:
            _record_error(result, material.title, error)
            continue
        paths[material.id] = relative.as_posix()
        local_database.save_local_path(connection, material.id, paths[material.id])
        result.downloaded += 1


# --- Orchestration ---


def _record_error(result: Result, where: str, error: MoodleError) -> None:
    """Records the error and carries on, unless the token is no longer valid."""
    if error.code == "invalidtoken":
        raise error
    result.errors.append(f"{where}: {error}")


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


def _fetch_assignments(client: MoodleClient, course_id: int) -> list[dict[str, Any]]:
    response = client.call("mod_assign_get_assignments", courseids=[course_id])
    # Without access, Moodle gives no error: it leaves the course out. That must not
    # be mistaken for "the teacher removed every assignment".
    if not response["courses"]:
        raise MoodleError("no_access", "Moodle does not return the course assignments")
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
    except MoodleError as error:
        _record_error(result, assignment.title, error)
        return assignment
    status, extension = read_submission_status(response)
    return replace(assignment, status=status, extension=extension)


def _sync_course(
    client: MoodleClient,
    connection: sqlite3.Connection,
    course: sqlite3.Row,
    events: list[Event],
    now: int,
    result: Result,
) -> None:
    course_id = course["id"]
    sections = client.call("core_course_get_contents", courseid=course_id)
    if not sections:
        raise MoodleError("empty_course", "Moodle returns no sections")
    assignment_data = _fetch_assignments(client, course_id)

    materials = read_materials(course_id, sections)
    for data in assignment_data:
        materials.extend(read_attachments(data))
    assignments_before = local_database.read_assignments(connection, course_id)
    previous = {a.id: a for a in assignments_before}
    assignments = [
        _with_status(client, assignment, previous.get(assignment.id), now, result)
        for assignment in map(read_assignment, assignment_data)
    ]

    changes: list[Change] = []
    if course["synced"]:  # the first time everything would be "new"
        changes += compare(local_database.read_materials(connection, course_id), materials)
        changes += compare(assignments_before, assignments)
        # An event disappears when its date passes or it is completed: not news.
        event_changes = compare(local_database.read_events(connection, course_id), events)
        changes += [c for c in event_changes if c.change != "removed"]

    local_database.save_course_snapshot(
        connection, course_id, materials, assignments, events, changes, now
    )
    result.changes += len(changes)


def synchronize(
    client: MoodleClient, connection: sqlite3.Connection, root: Path, now: int
) -> Result:
    """Synchronises the followed courses. If one fails, it carries on with the rest."""
    result = Result()
    courses = local_database.read_courses(connection, only_followed=True)
    events = _fetch_events(client, now)
    for course in courses:
        own_events = [e for e in events if e.course_id == course["id"]]
        try:
            _sync_course(client, connection, course, own_events, now, result)
        except MoodleError as error:
            _record_error(result, course["name"], error)
            continue
        _download_pending(client, connection, root, course, result)
    return result
