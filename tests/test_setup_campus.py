from collections.abc import Callable
from typing import Any

import httpx
import pytest

import setup_campus
from campus import campus_config
from campus.moodle_client import ALLOWED_FUNCTIONS, MoodleError

CAMPUS_URL = "https://moodle.example.com"
OTHER_URL = "https://example.org/moodle"
CONFIG_OK = {"enablewebservices": 1, "enablemobilewebservice": 1, "typeoflogin": 1}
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


def test_with_typeoflogin_1_the_token_can_be_used() -> None:
    assert setup_campus.reason_token_login_unavailable(CONFIG_OK) is None


@pytest.mark.parametrize("login_type", [2, 3])
def test_other_login_types_need_sso(login_type: int) -> None:
    reason = setup_campus.reason_token_login_unavailable(
        {**CONFIG_OK, "typeoflogin": login_type}
    )
    assert reason is not None and "SSO" in reason


@pytest.mark.parametrize("field", ["enablewebservices", "enablemobilewebservice"])
def test_services_turned_off(field: str) -> None:
    reason = setup_campus.reason_token_login_unavailable({**CONFIG_OK, field: 0})
    assert reason is not None and "turned off" in reason


def test_when_everything_is_ready_it_says_so_and_shows_the_next_steps(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert setup_campus.show_result(INFO) is True
    output = capsys.readouterr().out
    assert "Connection established successfully (Moodle 4.5). Everything OK." in output
    for step in ("courses --follow", "claude", "/mcp", "/sync", "/due-soon"):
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
    assert setup_campus.get_site_info(http, CAMPUS_URL) == INFO
    assert keyring == {CAMPUS_URL: "NEW"}


def test_another_error_does_not_delete_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    keyring = {CAMPUS_URL: "OLD"}
    fake_keyring(monkeypatch, keyring)
    transport = httpx.MockTransport(moodle(old_token_error="sitemaintenance"))
    http = httpx.Client(base_url=CAMPUS_URL, transport=transport)
    with pytest.raises(MoodleError):
        setup_campus.get_site_info(http, CAMPUS_URL)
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
        (moodle(config={**CONFIG_OK, "typeoflogin": 2}), "SSO"),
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


def test_a_broken_config_file_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    campus_config.CONFIG_FILE.write_text('active = "http://x.com"', encoding="utf-8")
    code, requested = run(monkeypatch, CAMPUS_URL, {})
    assert code == 1 and requested == []
    assert "config.toml" in capsys.readouterr().out
