"""Command line of the assistant: uv run -m campus.command_line <command>

Every command works on the active campus, the one chosen with setup_campus.py.
"""

import argparse
import sqlite3
import sys
import time
from collections import Counter
from contextlib import closing
from itertools import groupby
from pathlib import Path

import httpx

from campus import (
    attendance,
    authentication,
    campus_config,
    campus_report,
    course_sync,
    local_database,
    text_extraction,
    updates,
)
from campus.campus_config import Campus, NoActiveCampus
from campus.models import format_date
from campus.moodle_client import MoodleClient, MoodleError, create_http


def command_courses(
    client: MoodleClient, connection: sqlite3.Connection, follow: list[int] | None
) -> None:
    course_sync.update_courses(client, connection)
    if follow is not None:
        local_database.follow(connection, follow)
    for course in local_database.read_courses(connection):
        mark = "x" if course["followed"] else " "
        print(f"[{mark}] {course['id']:>6}  {course['name']}")


def command_functions(client: MoodleClient) -> None:
    """Moodle functions this campus allows to your token. Only the names are shown:
    the rest of the response (your name, username...) is left out."""
    info = client.call("core_webservice_get_site_info")
    for name in sorted(function["name"] for function in info.get("functions", [])):
        print(name)


def command_report(client: MoodleClient, connection: sqlite3.Connection) -> int:
    followed = local_database.read_courses(connection, only_followed=True)
    if not followed:
        print("You do not follow any course. Choose with: courses --follow ID [ID ...]")
        return 1
    print(
        "Only counts: no names of people, courses or files, and no grades. Read it\n"
        "before sharing it.\n"
    )
    print(campus_report.build(client, [c["id"] for c in followed], int(time.time())))
    return 0


def command_sync(
    client: MoodleClient, connection: sqlite3.Connection, campus: Campus
) -> int:
    if not local_database.read_courses(connection, only_followed=True):
        print("You do not follow any course. Choose with: courses --follow ID [ID ...]")
        return 1
    print("Synchronising. The first time it can take several minutes...")
    result = course_sync.synchronize(client, connection, campus.files, int(time.time()))
    print(f"Changes: {result.changes}. Downloaded: {result.downloaded}.")
    for error in result.errors:
        print(f"  Error in {error}")
    code = command_extract(connection, campus, everything=False)
    return 1 if result.errors else code


def command_extract(
    connection: sqlite3.Connection, campus: Campus, everything: bool
) -> int:
    print("Extracting text to Markdown...")
    summary = text_extraction.update(connection, campus.files, campus.text, everything)
    print(f"Extracted: {summary.done}. Deleted as leftovers: {summary.deleted}.")
    for name in summary.low_text:
        print(f"  Almost no text, better open the original: {name}")
    if summary.unsupported:
        formats = Counter(Path(name).suffix.lower() for name in summary.unsupported)
        listing = ", ".join(f"{n} {fmt}" for fmt, n in formats.most_common())
        print(f"  Formats that are not extracted: {listing}")
    for error in summary.errors:
        print(f"  Error in {error}")
    return 1 if summary.errors else 0


def command_changes(connection: sqlite3.Connection, mark_seen: bool) -> None:
    pending = local_database.pending_changes(connection)
    if not pending:
        print("There are no pending changes.")
    for course, rows in groupby(pending, key=lambda c: c["course"]):
        print(f"\n{course}")
        for c in rows:
            detail = f" ({c['detail']})" if c["detail"] else ""
            print(f"  [{c['kind']} · {c['change']}] {c['title']}{detail}")
    if mark_seen:
        local_database.mark_seen(connection, [c["id"] for c in pending])


def command_assignments(connection: sqlite3.Connection) -> None:
    courses = local_database.read_courses(connection, only_followed=True)
    assignments = [
        (a, c["name"])
        for c in courses
        for a in local_database.read_assignments(connection, c["id"])
    ]
    events = [
        (e, c["name"])
        for c in courses
        for e in local_database.read_events(connection, c["id"])
    ]
    print("== Assignments ==")
    # The ones without a date go last.
    for assignment, course in sorted(
        assignments, key=lambda a: (not a[0].effective_due, a[0].effective_due)
    ):
        print(
            f"{format_date(assignment.effective_due):<16}  "
            f"[{assignment.status}] {assignment.title} · {course}"
        )
    print("\n== Other dates ==")
    for event, course in sorted(events, key=lambda e: e[0].date):
        print(f"{format_date(event.date):<16}  {event.title} · {course}")


def command_grades(connection: sqlite3.Connection) -> None:
    for course in local_database.read_courses(connection, only_followed=True):
        grades = local_database.read_grades(connection, course["id"])
        if not grades:
            continue
        print(f"\n{course['name']}")
        for grade in sorted(grades, key=lambda g: g.graded):
            print(f"  {format_date(grade.graded):<16}  {grade.detail:<14} {grade.title}")
            if feedback := text_extraction.html_to_markdown(grade.feedback):
                print("      " + feedback.replace("\n", "\n      "))


def command_attendance(connection: sqlite3.Connection, args: argparse.Namespace) -> int:
    values = (args.hours, args.required, args.missed)
    if args.course is not None:
        if None in values:
            print("To save a course give --hours, --required and --missed.")
            return 1
        if args.course not in {c["id"] for c in local_database.read_courses(connection)}:
            print(f"You are not enrolled in course {args.course}.")
            return 1
        attendance.check(*values)  # ValueError is shown by main
        local_database.save_attendance(connection, args.course, *values)
    for course in local_database.read_courses(connection, only_followed=True):
        saved = local_database.read_attendance(connection, course["id"])
        if saved is None:
            print(f"{course['id']:>6}  {course['name']}: no data, use --course {course['id']}")
            continue
        result = attendance.calculate(
            saved["total_hours"], saved["required_percent"], saved["missed_hours"]
        )
        print(
            f"{course['id']:>6}  {course['name']}: {saved['missed_hours']:g} of "
            f"{saved['total_hours']:g} h missed, {saved['required_percent']:g} % "
            f"required · {attendance.describe(result)}"
        )
    return 0


def command_update() -> int:
    try:
        with updates.create_http() as http:
            release = updates.newer_release(http)
            if release is None:
                print(f"campus-lens {updates.installed_version()} is the latest version.")
                return 0
            print(updates.describe(release))
            if input("\nInstall it now? [y/N]: ").strip().lower() not in ("y", "yes"):
                print("Nothing was changed.")
                return 0
            print(updates.install(http, release))
            print("If you installed it with pip, run again: py -m pip install -e .")
            return 0
    except updates.UpdateError as error:
        print(error)
    except httpx.HTTPError as error:
        print(f"Could not get the update from GitHub: {error}")
    except OSError as error:  # e.g. the disk is full or a file is open
        print(f"Could not save the update: {error}. Fix that and run it again.")
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. You can run the command again safely.")
    return 1


def parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="campus.command_line")
    commands = parser.add_subparsers(dest="command", required=True)
    courses = commands.add_parser(
        "courses", help="list your courses and choose which ones to follow"
    )
    courses.add_argument("--follow", type=int, nargs="+", metavar="ID")
    commands.add_parser("sync", help="synchronise the courses you follow")
    commands.add_parser(
        "functions", help="Moodle functions this campus allows (to plan new features)"
    )
    commands.add_parser(
        "report", help="anonymous summary of what your campus uses, to share if you want"
    )
    changes = commands.add_parser("changes", help="changes not seen yet")
    changes.add_argument("--mark-seen", action="store_true")
    commands.add_parser("assignments", help="assignments and other dates")
    commands.add_parser("grades", help="your grades and the teacher's feedback")
    attend = commands.add_parser(
        "attendance", help="attendance and hours you can still miss"
    )
    attend.add_argument("--course", type=int, metavar="ID", help="course to save")
    attend.add_argument("--hours", type=float, help="total hours of the module")
    attend.add_argument("--required", type=float, help="attendance required, in %%")
    attend.add_argument("--missed", type=float, help="hours you have missed")
    extract = commands.add_parser("extract", help="turn course materials into Markdown")
    extract.add_argument("--all", action="store_true", help="redo every .md file")
    commands.add_parser("update", help="look for a new version and install it if you agree")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    if args.command == "update":  # needs no campus
        return command_update()
    try:
        campus = campus_config.active_campus()
    except NoActiveCampus as error:
        print(error)
        return 1
    with closing(local_database.connect(campus.database)) as connection:
        try:
            # These work with what is already saved: no token, no network.
            if args.command == "changes":
                command_changes(connection, args.mark_seen)
                return 0
            if args.command == "assignments":
                command_assignments(connection)
                return 0
            if args.command == "extract":
                return command_extract(connection, campus, args.all)
            if args.command == "grades":
                command_grades(connection)
                return 0
            if args.command == "attendance":
                return command_attendance(connection, args)

            print(f"Campus: {campus.url}")
            token = authentication.read_token(campus.url)
            if not token:
                print("There is no saved token for this campus. Run: uv run setup_campus.py")
                return 1
            with create_http(campus.url) as http:
                client = MoodleClient(http, token)
                if args.command == "sync":
                    return command_sync(client, connection, campus)
                if args.command == "report":
                    return command_report(client, connection)
                if args.command == "functions":
                    command_functions(client)
                    return 0
                command_courses(client, connection, args.follow)
                return 0
        except MoodleError as error:
            print(f"Moodle returned an error: {error}")
            if error.code == "invalidtoken":
                print("The token has expired. Run: uv run setup_campus.py")
        except httpx.HTTPError as error:
            print(f"Could not connect to the campus: {error}")
        except (OSError, sqlite3.OperationalError) as error:  # e.g. the disk is full
            print(f"Could not save on this computer: {error}")
        except ValueError as error:
            print(error)
        except KeyboardInterrupt:
            print("\nCancelled with Ctrl+C. You can run the command again safely.")
        return 1


if __name__ == "__main__":
    # So accents print correctly even when output is redirected on Windows.
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
