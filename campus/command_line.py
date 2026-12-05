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
    authentication,
    campus_config,
    course_sync,
    local_database,
    text_extraction,
)
from campus.campus_config import Campus, NoActiveCampus
from campus.models import format_date
from campus.moodle_client import MoodleClient, MoodleError, create_http


def command_courses(
    client: MoodleClient, connection: sqlite3.Connection, follow: list[int] | None
) -> None:
    user_id = client.call("core_webservice_get_site_info")["userid"]
    # returnusercount=0: we do not need to know how many students there are.
    response = client.call(
        "core_enrol_get_users_courses", userid=user_id, returnusercount=0
    )
    local_database.save_courses(connection, course_sync.read_courses(response))
    if follow is not None:
        local_database.follow(connection, follow)
    for course in local_database.read_courses(connection):
        mark = "x" if course["followed"] else " "
        print(f"[{mark}] {course['id']:>6}  {course['name']}")


def command_sync(
    client: MoodleClient, connection: sqlite3.Connection, campus: Campus
) -> int:
    if not local_database.read_courses(connection, only_followed=True):
        print("You do not follow any course. Choose with: courses --follow ID [ID ...]")
        return 1
    print("Synchronising, with a 1 s pause between requests...")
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


def parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="campus.command_line")
    commands = parser.add_subparsers(dest="command", required=True)
    courses = commands.add_parser(
        "courses", help="list your courses and choose which ones to follow"
    )
    courses.add_argument("--follow", type=int, nargs="+", metavar="ID")
    commands.add_parser("sync", help="synchronise the courses you follow")
    changes = commands.add_parser("changes", help="changes not seen yet")
    changes.add_argument("--mark-seen", action="store_true")
    commands.add_parser("assignments", help="assignments and other dates")
    extract = commands.add_parser("extract", help="turn course materials into Markdown")
    extract.add_argument("--all", action="store_true", help="redo every .md file")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    try:
        campus = campus_config.active_campus()
    except NoActiveCampus as error:
        print(error)
        return 1
    with closing(local_database.connect(campus.database)) as connection:
        try:
            # These three work with what is already synchronised: no token, no network.
            if args.command == "changes":
                command_changes(connection, args.mark_seen)
                return 0
            if args.command == "assignments":
                command_assignments(connection)
                return 0
            if args.command == "extract":
                return command_extract(connection, campus, args.all)

            print(f"Campus: {campus.url}")
            token = authentication.read_token(campus.url)
            if not token:
                print("There is no saved token for this campus. Run: uv run setup_campus.py")
                return 1
            with create_http(campus.url) as http:
                client = MoodleClient(http, token)
                if args.command == "sync":
                    return command_sync(client, connection, campus)
                command_courses(client, connection, args.follow)
                return 0
        except MoodleError as error:
            print(f"Moodle returned an error: {error}")
            if error.code == "invalidtoken":
                print("The token has expired. Run: uv run setup_campus.py")
        except httpx.HTTPError as error:
            print(f"Could not connect to the campus: {error}")
        except ValueError as error:
            print(error)
        except KeyboardInterrupt:
            print("\nCancelled with Ctrl+C. You can run the command again safely.")
        return 1


if __name__ == "__main__":
    # So accents print correctly even when output is redirected on Windows.
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
