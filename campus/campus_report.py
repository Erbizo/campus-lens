"""Anonymous summary of what a campus uses, to know what the assistant still misses.

Only counts: no names of people, courses or files, no addresses and no grades. The user
reads it and decides whether to share it.
"""

from collections import Counter
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from campus.course_sync import FAILURES, HIDDEN_GRADES, MATERIAL_TYPES, MAX_FILE_SIZE, read_grade
from campus.moodle_client import MoodleClient, MoodleError

SERVICES = (
    "google.com", "youtube.com", "youtu.be", "sharepoint.com", "onedrive.live.com",
    "dropbox.com", "zoom.us", "teams.microsoft.com", "panopto", "kaltura",
)
# Read-only functions that would allow new features, if the campus offers them.
USEFUL_FUNCTIONS = (
    "core_calendar_get_calendar_events",
    "mod_quiz_get_quizzes_by_courses",
    "mod_page_get_pages_by_courses",
)


def _list(counter: Counter[str]) -> str:
    return ", ".join(f"{name} {n}" for name, n in counter.most_common()) or "none"


def build(client: MoodleClient, course_ids: list[int], now: int) -> str:
    """Asks for the followed courses and returns the summary."""
    info = client.call("core_webservice_get_site_info")
    courses = client.call(
        "core_enrol_get_users_courses", userid=info["userid"], returnusercount=0
    )
    sections: list[dict[str, Any]] = []
    assignments: list[dict[str, Any]] = []
    grades: list[dict[str, Any]] = []
    problems: Counter[str] = Counter()

    def ask(function: str, **params: Any) -> Any:
        try:
            return client.call(function, **params)
        except FAILURES as error:
            code = error.code if isinstance(error, MoodleError) else type(error).__name__
            problems[code] += 1
            return None

    for id_ in course_ids:
        sections += ask("core_course_get_contents", courseid=id_) or []
        found = ask("mod_assign_get_assignments", courseids=[id_]) or {"courses": []}
        assignments += [a for course in found["courses"] for a in course["assignments"]]
        report = ask("gradereport_user_get_grade_items", courseid=id_, userid=info["userid"])
        grades += [i for u in (report or {}).get("usergrades", []) for i in u["gradeitems"]]

    hidden_grades = problems.pop(HIDDEN_GRADES, 0)
    offered = {function["name"] for function in info["functions"]}
    return "\n".join(
        [
            f"Moodle {info.get('release', '?')} · language {info.get('lang', '?')} · "
            f"downloads {'on' if info.get('downloadfiles', 1) else 'OFF'}",
            "Useful functions: "
            + ", ".join(f"{f} {'yes' if f in offered else 'NO'}" for f in USEFUL_FUNCTIONS),
            _courses(courses, now),
            f"Looked inside {len(course_ids)} courses:",
            *_contents(sections),
            _assignments(assignments),
            *_grades(grades, hidden_grades),
            f"Problems: {_list(problems)}",
        ]
    )


def _courses(courses: list[dict[str, Any]], now: int) -> str:
    ended = sum(0 < (c.get("enddate") or 0) < now for c in courses)
    no_end = sum(not c.get("enddate") for c in courses)
    hidden = sum(bool(c.get("hidden")) for c in courses)
    return (
        f"Courses: {len(courses)} · finished {ended} · without an end date {no_end} · "
        f"hidden by you {hidden}"
    )


def _contents(sections: list[dict[str, Any]]) -> list[str]:
    modules = [m for s in sections for m in s["modules"]]
    kinds = Counter(m["modname"] for m in modules)
    files = [c for m in modules for c in m.get("contents", []) if c["type"] == "file"]
    formats = Counter(PurePosixPath(f["filename"]).suffix.lower() or "none" for f in files)
    links: Counter[str] = Counter()
    for module in modules:
        for content in module.get("contents", []):
            if content["type"] == "url":
                host = urlsplit(content.get("fileurl") or "").netloc.lower()
                links[next((s for s in SERVICES if s in host), "other sites")] += 1
    sizes = [f.get("filesize") or 0 for f in files]
    others = Counter({k: n for k, n in kinds.items() if k not in MATERIAL_TYPES | {"assign"}})
    return [
        f"- Activities that are read: {_list(kinds - others)}",
        f"- Activities that are NOT read: {_list(others)}",
        f"- Locked for you: {sum(not m.get('uservisible', True) for m in modules)}",
        f"- Topics: {len(sections)} · with text of their own "
        f"{sum(bool(s.get('summary')) for s in sections)}",
        f"- Files: {_list(formats)}",
        f"- Size: {sum(sizes) / 1024**2:.0f} MB in all · too big to download "
        f"{sum(size > MAX_FILE_SIZE for size in sizes)}",
        f"- Links: {_list(links)}",
    ]


def _assignments(assignments: list[dict[str, Any]]) -> str:
    return (
        f"- Assignments: {len(assignments)} · in groups "
        f"{sum(bool(a.get('teamsubmission')) for a in assignments)} · without a due date "
        f"{sum(not a.get('duedate') for a in assignments)} · not submitted online "
        f"{sum(bool(a.get('nosubmissions')) for a in assignments)}"
    )


def _grades(items: list[dict[str, Any]], hidden: int) -> list[str]:
    """Only how the grades are written ("out of 10", words), never which ones."""
    scales: Counter[str] = Counter()
    for item in items:
        if item.get("graderaw") is not None:
            _, maximum = read_grade(item)
            scales[f"out of {maximum:g}" if maximum else "words or %"] += 1
    kinds = Counter(item.get("itemtype") or "?" for item in items)
    return [
        f"- Courses that hide the grades: {hidden}",
        f"- Grade items: {_list(kinds)}",
        f"- Grades already given, by scale: {_list(scales)}",
    ]
