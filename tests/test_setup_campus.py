import base64
import hashlib
from collections.abc import Callable
from typing import Any

import httpx
import pytest

import setup_campus
from campus import campus_config
from campus.moodle_client import ALLOWED_FUNCTIONS, MoodleError

CAMPUS_URL = "https://moodle.example.com"
OTHER_URL = "https://example.org/moodle"
LAUNCH_URL = f"{CAMPUS_URL}/admin/tool/mobile/launch.php"
CONFIG_OK = {"enablewebservices": 1, "enablemobilewebservice": 1, "typeoflogin": 1}
CONFIG_BUTTONS = {**CONFIG_OK, "wwwroot": CAMPUS_URL, "launchurl": LAUNCH_URL}
CONFIG_BROWSER = {**CONFIG_BUTTONS, "typeoflogin": 3}
OAUTH_BUTTON = {"name": "My University", "url": f"{CAMPUS_URL}/auth/oauth2/login.php?id=7&x=1"}
SAML_BUTTON = {"name": "SAML", "url": f"{CAMPUS_URL}/auth/saml2/login.php?id=8"}
INFO = {
    "release": "4.5",
    "version": "2024100700",
    "fullname": "Private Name",
    "userprivateaccesskey": "KEY",
    "functions": [
        {"name": name, "version": "1"}
        for name in [*ALLOWED_FUNCTIONS, "core_message_send_instant_messages"]
    ],
}


@pytest.mark.parametrize("login_type", [1, 2, 3])
def test_every_login_type_can_be_used(login_type: int) -> None:
    config = {**CONFIG_OK, "typeoflogin": login_type}
    assert setup_campus.reason_campus_unavailable(config) is None


@pytest.mark.parametrize("field", ["enablewebservices", "enablemobilewebservice"])
def test_services_turned_off(field: str) -> None:
    reason = setup_campus.reason_campus_unavailable({**CONFIG_OK, field: 0})
    assert reason is not None and "turned off" in reason


def test_when_everything_is_ready_it_says_so_and_shows_the_next_steps(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert setup_campus.show_result(INFO) is True
    output = capsys.readouterr().out
    assert "Connection established successfully (Moodle 4.5). Everything OK." in output
    for step in ("claude", "/mcp", "/courses", "/sync", "/due-soon", "courses --follow"):
        assert step in output
    # Neither the list of functions nor the personal data of the response.
    assert "core_" not in output and "mod_" not in output
    assert "Private Name" not in output and "KEY" not in output


def test_when_functions_are_missing_it_only_lists_those(
    capsys: pytest.CaptureFixture[str],
) -> None:
    partial = {**INFO, "functions": [{"name": "core_course_get_contents"}]}
    assert setup_campus.show_result(partial) is False
    output = capsys.readouterr().out
    assert "- mod_assign_get_assignments" in output
    assert "core_course_get_contents" not in output
    assert "Everything OK" not in output and "Next steps" not in output


# --- Login ---


def fake_keyring(
    monkeypatch: pytest.MonkeyPatch, keyring: dict[str, str]
) -> None:
    """Keyring in a dict, keyed by campus address."""
    auth = setup_campus.authentication
    monkeypatch.setattr(setup_campus, "getpass", lambda _: "data")
    monkeypatch.setattr(auth, "read_token", lambda url: keyring.get(url))
    monkeypatch.setattr(auth, "delete_token", lambda url: keyring.pop(url))
    monkeypatch.setattr(auth, "save_token", lambda url, t: keyring.update({url: t}))


def moodle(
    config: dict[str, Any] = CONFIG_OK,
    old_token_error: str = "invalidtoken",
    redirect: str | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Fake Moodle that rejects the OLD token with `old_token_error`."""

    def respond(request: httpx.Request) -> httpx.Response:
        if redirect:
            return httpx.Response(301, headers={"location": redirect})
        if request.url.path.endswith("/service-nologin.php"):
            return httpx.Response(200, json=[{"error": False, "data": config}])
        if request.url.path.endswith("/login/token.php"):
            return httpx.Response(200, json={"token": "NEW", "privatetoken": "P"})
        if b"wstoken=OLD" in request.content:
            return httpx.Response(200, json={"errorcode": old_token_error, "message": "x"})
        return httpx.Response(200, json=INFO)

    return respond


def test_an_expired_token_is_renewed(monkeypatch: pytest.MonkeyPatch) -> None:
    keyring = {CAMPUS_URL: "OLD"}
    fake_keyring(monkeypatch, keyring)
    http = httpx.Client(base_url=CAMPUS_URL, transport=httpx.MockTransport(moodle()))
    assert setup_campus.get_site_info(http, CAMPUS_URL, CONFIG_OK) == INFO
    assert keyring == {CAMPUS_URL: "NEW"}


def test_another_error_does_not_delete_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    keyring = {CAMPUS_URL: "OLD"}
    fake_keyring(monkeypatch, keyring)
    transport = httpx.MockTransport(moodle(old_token_error="sitemaintenance"))
    http = httpx.Client(base_url=CAMPUS_URL, transport=transport)
    with pytest.raises(MoodleError):
        setup_campus.get_site_info(http, CAMPUS_URL, CONFIG_OK)
    assert keyring == {CAMPUS_URL: "OLD"}


# --- Choosing the campus ---


def run(
    monkeypatch: pytest.MonkeyPatch,
    answer: str,
    keyring: dict[str, str],
    respond: Callable[[httpx.Request], httpx.Response] | None = None,
) -> tuple[int, list[str]]:
    """Runs main() typing `answer`. Returns the exit code and the URLs requested."""
    requested: list[str] = []
    handler = respond or moodle()

    def log_and_respond(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return handler(request)

    def create(url: str) -> httpx.Client:
        return httpx.Client(base_url=url, transport=httpx.MockTransport(log_and_respond))

    fake_keyring(monkeypatch, keyring)
    monkeypatch.setattr("builtins.input", lambda _: answer)
    monkeypatch.setattr(setup_campus, "create_http", create)
    return setup_campus.main(), requested


def test_a_new_campus_is_checked_saved_and_made_active(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    keyring: dict[str, str] = {}
    code, requested = run(monkeypatch, "https://Moodle.example.com/", keyring)
    assert code == 0
    assert campus_config.read_config() == (CAMPUS_URL, [CAMPUS_URL])
    assert keyring == {CAMPUS_URL: "NEW"}
    assert all(url.startswith(f"{CAMPUS_URL}/") for url in requested)
    output = capsys.readouterr().out
    assert "campuses/moodle.example.com" in output and "Everything OK" in output


def test_choosing_a_known_campus_by_number_or_enter(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    campus_config.save_config(CAMPUS_URL, [CAMPUS_URL, OTHER_URL])
    keyring = {CAMPUS_URL: "T1", OTHER_URL: "T2"}

    assert run(monkeypatch, "2", keyring)[0] == 0
    assert campus_config.read_config() == (OTHER_URL, [CAMPUS_URL, OTHER_URL])
    output = capsys.readouterr().out
    assert f"1) {CAMPUS_URL}  (active)" in output and f"2) {OTHER_URL}" in output

    code, requested = run(monkeypatch, "", keyring)
    assert code == 0
    assert campus_config.read_config() == (OTHER_URL, [CAMPUS_URL, OTHER_URL])
    assert all(url.startswith(f"{OTHER_URL}/") for url in requested)
    assert keyring == {CAMPUS_URL: "T1", OTHER_URL: "T2"}  # tokens reused as they are


@pytest.mark.parametrize("answer", ["http://moodle.example.com", "", "7", "not a url"])
def test_a_wrong_answer_saves_nothing_and_contacts_nobody(
    monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    code, requested = run(monkeypatch, answer, {})
    assert code == 1 and requested == []
    assert campus_config.read_config() == (None, [])


@pytest.mark.parametrize(
    ("respond", "message"),
    [
        (moodle(config={**CONFIG_OK, "wwwroot": OTHER_URL}), OTHER_URL),
        (moodle(config={**CONFIG_OK, "enablemobilewebservice": 0}), "turned off"),
        (moodle(redirect="https://www.example.com/"), "https://www.example.com/"),
    ],
)
def test_a_campus_that_cannot_be_used_is_not_saved(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    respond: Callable[[httpx.Request], httpx.Response],
    message: str,
) -> None:
    keyring: dict[str, str] = {}
    code, _ = run(monkeypatch, CAMPUS_URL, keyring, respond)
    assert code == 1 and message in capsys.readouterr().out
    assert campus_config.read_config() == (None, [])
    assert keyring == {}


def test_an_address_that_is_not_the_home_page_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def web_page(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    assert run(monkeypatch, f"{CAMPUS_URL}/my", {}, web_page)[0] == 1
    assert "home page" in capsys.readouterr().out
    assert campus_config.read_config() == (None, [])


def test_a_broken_config_file_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    campus_config.CONFIG_FILE.write_text('active = "http://x.com"', encoding="utf-8")
    code, requested = run(monkeypatch, CAMPUS_URL, {})
    assert code == 1 and requested == []
    assert "config.toml" in capsys.readouterr().out


# --- Logging in with the browser ---


def browser_login(
    monkeypatch: pytest.MonkeyPatch, config: dict[str, Any], answers: list[str], pasted: str
) -> tuple[int, dict[str, str], list[str]]:
    """Runs main() pasting `pasted`. Returns exit code, keyring and what was opened."""
    keyring: dict[str, str] = {}
    opened: list[str] = []
    monkeypatch.setattr(setup_campus.secrets, "token_urlsafe", lambda _: "PASS")
    monkeypatch.setattr(setup_campus.webbrowser, "open", opened.append)
    fake_keyring(monkeypatch, keyring)
    monkeypatch.setattr(setup_campus, "getpass", lambda _: pasted)
    monkeypatch.setattr("builtins.input", lambda _: answers.pop(0))
    transport = httpx.MockTransport(moodle(config=config))
    monkeypatch.setattr(
        setup_campus, "create_http", lambda url: httpx.Client(base_url=url, transport=transport)
    )
    return setup_campus.main(), keyring, opened


def link(passport: str = "PASS") -> str:
    signature = hashlib.md5((CAMPUS_URL + passport).encode()).hexdigest()
    return "moodlemobile://token=" + base64.b64encode(f"{signature}:::NEW".encode()).decode()


def test_a_campus_that_asks_for_the_browser_never_asks_for_the_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        setup_campus.authentication, "request_token", lambda *_: pytest.fail("password")
    )
    code, keyring, opened = browser_login(monkeypatch, CONFIG_BROWSER, [CAMPUS_URL], link())
    assert code == 0 and keyring == {CAMPUS_URL: "NEW"}
    assert len(opened) == 1 and opened[0].startswith(f"{LAUNCH_URL}?")
    output = capsys.readouterr().out
    assert opened[0] in output and "not an official tool" in output
    assert "Everything OK" in output and link() not in output


def test_a_link_from_another_attempt_saves_no_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, keyring, _ = browser_login(monkeypatch, CONFIG_BROWSER, [CAMPUS_URL], link("OLD"))
    assert code == 1 and keyring == {}
    assert link("OLD") not in capsys.readouterr().out


def test_the_address_to_open_must_be_of_the_campus(monkeypatch: pytest.MonkeyPatch) -> None:
    config = {**CONFIG_BROWSER, "launchurl": "https://other.example/launch.php"}
    code, keyring, opened = browser_login(monkeypatch, config, [CAMPUS_URL], link())
    assert code == 1 and keyring == {} and opened == []


@pytest.mark.parametrize(("answer", "oauth"), [("1", False), ("2", True)])
def test_with_a_button_it_asks_how_you_log_in(
    monkeypatch: pytest.MonkeyPatch, answer: str, oauth: bool
) -> None:
    config = {**CONFIG_BUTTONS, "identityproviders": [OAUTH_BUTTON]}
    code, keyring, opened = browser_login(monkeypatch, config, [CAMPUS_URL, answer], link())
    assert code == 0 and keyring == {CAMPUS_URL: "NEW"}
    assert ["oauthsso=7" in url for url in opened] == ([True] if oauth else [])


def test_a_rejected_password_explains_the_possible_reason(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With a SAML button there is no browser way: Moodle refuses it."""
    config = {**CONFIG_BUTTONS, "identityproviders": [SAML_BUTTON]}

    def reject(*_: object) -> str:
        raise MoodleError("invalidlogin", "Invalid login, please try again")

    monkeypatch.setattr(setup_campus.authentication, "request_token", reject)
    code, keyring, opened = browser_login(monkeypatch, config, [CAMPUS_URL], "x")
    assert code == 1 and keyring == {} and opened == []
    assert "button" in capsys.readouterr().out
