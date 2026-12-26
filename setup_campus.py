"""Chooses the campus, checks that it can be used, and logs in.

Usage: uv run setup_campus.py

1. Pick a known campus by number, or type the address of a new one (https only).
2. Asks Moodle, without logging in, whether the mobile API is on and how you log
   in. Only then is the campus saved and made active.
3. Uses the token in the keyring or gets a new one: with your credentials (getpass:
   they are not shown and the password is never stored) or, if the campus has SSO,
   with your own browser, without this program ever seeing the password.
4. Checks that the campus offers every function the assistant needs, and shows the
   next steps.
"""

import secrets
import sys
import webbrowser
from getpass import getpass
from typing import Any
from urllib.parse import parse_qs, urlsplit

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


def reason_campus_unavailable(config: dict[str, Any]) -> str | None:
    """None if the campus gives tokens; otherwise, the explanation."""
    if not config.get("enablewebservices") or not config.get("enablemobilewebservice"):
        return "The campus has access through the mobile API turned off."
    return None


def check_official_address(campus_url: str, config: dict[str, Any]) -> None:
    """ValueError if Moodle says its address is another one: its files would come from
    there, and the token is only sent to the address that was typed."""
    official = config.get("wwwroot") or campus_url
    if campus_config.normalize_url(official) != campus_url:
        raise ValueError(f"The campus says its address is {official}: type that one instead")


def choose_login(config: dict[str, Any]) -> int | None:
    """How to get the token: None with the password; with the browser, the id of the
    login button (0 = the campus decides)."""
    if config.get("typeoflogin") != 1:
        # 2 = external browser, 3 = browser embedded in the app. Moodle might accept a
        # password too, but that would skip the two-step verification of the campus.
        return 0
    # In a campus of type 1, Moodle only allows the browser with OAuth2 buttons.
    prefix = f"{config.get('wwwroot')}/auth/oauth2/"
    buttons = [p for p in config.get("identityproviders", []) if p["url"].startswith(prefix)]
    if not buttons:
        return None
    print("\nHow do you log in on the campus website?")
    print("  1) Typing a username and a password on the campus page")
    for number, button in enumerate(buttons, start=2):
        print(f"  {number}) With the button «{button['name']}»")
    answer = input("Number [1]: ").strip() or "1"
    if not answer.isdigit() or not 1 <= int(answer) <= len(buttons) + 1:
        raise ValueError("Type one of the numbers in the list.")
    if answer == "1":
        return None
    query = parse_qs(urlsplit(buttons[int(answer) - 2]["url"]).query)
    return int(query["id"][0])


BROWSER_STEPS = """
== Log in with your browser ==
Your password is never typed here: only your browser sees it.
This uses the same way in as the official Moodle app, but campus-lens is
not an official tool. If you are not sure your school allows it, ask before going on.

1. Open this address (it may have opened by itself):

{link}

2. Log in as you always do.
3. You will see a page with a link such as "Click here if the app does not open
   automatically". If the browser offers to open an app, cancel.
4. Right click that link, copy its address and paste it here with a right click. It will
   not show. It works like a password: do not send it to anyone."""


def token_from_browser(campus_url: str, config: dict[str, Any], oauth_id: int) -> str:
    launch_url = config["launchurl"]
    if not launch_url.startswith(f"{campus_url}/"):
        raise ValueError(f"The campus gives a login address that is not its own: {launch_url}")
    passport = secrets.token_urlsafe(24)
    link = authentication.launch_link(launch_url, passport, oauth_id)
    print(BROWSER_STEPS.format(link=link))
    webbrowser.open(link)
    return authentication.token_from_link(getpass("Link: "), config["wwwroot"], passport)


def get_site_info(
    http: httpx.Client, campus_url: str, config: dict[str, Any]
) -> dict[str, Any]:
    """Site info, with the token from the keyring or getting a new one."""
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

    oauth_id = choose_login(config)
    if oauth_id is None:
        print("Type your campus credentials (they will not show while typing).")
        token = authentication.request_token(
            http, getpass("Username: "), getpass("Password: ")
        )
    else:
        token = token_from_browser(campus_url, config, oauth_id)
    authentication.save_token(campus_url, token)
    print("Token saved in the system keyring.")
    return MoodleClient(http, token).call("core_webservice_get_site_info")


NEXT_STEPS = """
== Next steps ==
1. Open Claude Code in this folder (run `claude` here). The first time, accept
   the `campus` MCP server when it asks; /mcp shows whether it is connected.
2. Type /courses to choose the courses to follow.
3. Type /sync to download them. It takes a few minutes.
4. Then ask: /due-soon, /whats-new, /assignments, or anything in your own words.

Without Claude, the courses are chosen here in the terminal:
     uv run -m campus.command_line courses
     uv run -m campus.command_line courses --follow ID [ID ...]"""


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
            reason = reason_campus_unavailable(config)
            if reason:
                print(f"\nThis campus cannot be used. {reason}")
                return 1
            check_official_address(url, config)
            print("\nThis campus can be used.")
            campus_config.save_config(url, known if url in known else [*known, url])
            folder = campus_config.CAMPUSES_FOLDER / campus_config.folder_name(url)
            print(f"Active campus: {url}")
            print(f"Its data is kept in: {campus_config.display_path(folder)}")
            if not show_result(get_site_info(http, url, config)):
                return 1
    except ValueError as error:
        print(error)
        return 1
    except MoodleError as error:
        print(f"\nMoodle returned an error: {error}")
        if error.code == "invalidlogin":
            print(
                "If you log in on the website with a button (your university, Google, "
                "Microsoft...), your account may have no Moodle password.\n"
                "Do not keep trying: some campuses lock the account."
            )
        if error.code == "not_json":
            print("Is that the address of the campus home page? Type it without /login or /my.")
        return 1
    except httpx.HTTPError as error:
        print(f"\nCould not connect to the campus: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
