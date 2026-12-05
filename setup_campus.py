"""Chooses the campus, checks that it can be used, and logs in.

Usage: uv run setup_campus.py

1. Pick a known campus by number, or type the address of a new one (https only).
2. Asks Moodle, without logging in, whether the mobile API is on and the login
   works without SSO. Only then is the campus saved and made active.
3. Uses the token in the keyring or asks for the credentials (with getpass: they
   are not shown and the password is never stored).
4. Checks that the campus offers every function the assistant needs, and shows the
   next steps.
"""

import sys
from getpass import getpass
from typing import Any

import httpx

from campus import authentication, campus_config
from campus.moodle_client import (
    ALLOWED_FUNCTIONS,
    MoodleClient,
    MoodleError,
    create_http,
    get_public_config,
)


def choose_campus(active: str | None, known: list[str]) -> str:
    """Asks which campus to use: a number from the list or a new address."""
    if known:
        print("== Known campuses ==")
        for number, url in enumerate(known, start=1):
            print(f"  {number}) {url}{'  (active)' if url == active else ''}")
        question = "Number of a campus above, or the address of a new one"
    else:
        question = "Address of your Moodle campus, e.g. https://moodle.example.com"
    if active:
        question += " [Enter = active]"
    answer = input(f"{question}: ").strip()
    if not answer and active:
        return active
    if answer.isdigit() and 1 <= int(answer) <= len(known):
        return known[int(answer) - 1]
    return campus_config.normalize_url(answer)


def show_config(config: dict[str, Any]) -> None:
    print("\n== Public configuration ==")
    for field in ("enablewebservices", "enablemobilewebservice", "typeoflogin"):
        print(f"{field}: {config.get(field)}")
    providers = [p["name"] for p in config.get("identityproviders", [])]
    print(f"identityproviders: {', '.join(providers) or 'none'}")


def reason_token_login_unavailable(config: dict[str, Any]) -> str | None:
    """None if login/token.php works; otherwise, the explanation."""
    if not config.get("enablewebservices") or not config.get("enablemobilewebservice"):
        return "The campus has access through the mobile API turned off."
    if config.get("typeoflogin") != 1:
        # 2 = external browser, 3 = browser embedded in the app
        return "The campus requires logging in through the browser: that is SSO."
    return None


def get_site_info(http: httpx.Client, campus_url: str) -> dict[str, Any]:
    """Site info, with the token from the keyring or asking for credentials."""
    token = authentication.read_token(campus_url)
    if token:
        try:
            info = MoodleClient(http, token).call("core_webservice_get_site_info")
            print("Token in the keyring: valid.")
            return info
        except MoodleError as error:
            if error.code != "invalidtoken":
                raise
            print("The saved token is no longer valid. Deleting it and asking for a new one.")
            authentication.delete_token(campus_url)

    print("Type your campus credentials (they will not show while typing).")
    token = authentication.request_token(http, getpass("Username: "), getpass("Password: "))
    authentication.save_token(campus_url, token)
    print("Token saved in the system keyring.")
    return MoodleClient(http, token).call("core_webservice_get_site_info")


NEXT_STEPS = """
== Next steps ==
1. Choose the courses to follow:
     uv run -m campus.command_line courses
     uv run -m campus.command_line courses --follow ID [ID ...]
2. Open Claude Code in this folder (run `claude` here). The first time, accept
   the `campus` MCP server when it asks; /mcp shows whether it is connected.
3. Type /sync to download your courses. It takes a few minutes.
4. Then ask: /due-soon, /whats-new, /assignments, or anything in your own words."""


def show_result(info: dict[str, Any]) -> bool:
    """Says whether everything is ready. True if the campus offers every function
    the assistant needs. The response also carries personal data: it is not shown."""
    available = {f["name"] for f in info["functions"]}
    missing = sorted(ALLOWED_FUNCTIONS - available)
    if missing:
        print("\nConnected, but the campus does not offer these functions the assistant needs:")
        for name in missing:
            print(f"  - {name}")
        print("Part of the assistant will not work with this campus.")
        return False
    print(f"\nConnection established successfully (Moodle {info['release']}). Everything OK.")
    print(NEXT_STEPS)
    return True


def main() -> int:
    try:
        active, known = campus_config.read_config()
    except ValueError as error:
        print(f"{error}\nFix or delete {campus_config.CONFIG_FILE.name} and run this again.")
        return 1
    try:
        url = choose_campus(active, known)
        with create_http(url) as http:
            config = get_public_config(http)
            show_config(config)
            reason = reason_token_login_unavailable(config)
            if reason:
                print(f"\nlogin/token.php cannot be used. {reason}")
                return 1
            print("\nlogin/token.php can be used; no SSO needed.")
            campus_config.save_config(url, known if url in known else [*known, url])
            folder = campus_config.CAMPUSES_FOLDER / campus_config.folder_name(url)
            print(f"Active campus: {url}")
            print(f"Its data is kept in: {campus_config.display_path(folder)}")
            if not show_result(get_site_info(http, url)):
                return 1
    except ValueError as error:
        print(error)
        return 1
    except MoodleError as error:
        print(f"\nMoodle returned an error: {error}")
        return 1
    except httpx.HTTPError as error:
        print(f"\nCould not connect to the campus: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
