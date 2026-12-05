import httpx
import pytest

from campus import authentication
from campus.moodle_client import MoodleError

CAMPUS_URL = "https://moodle.example.com"


def http_that_answers(
    body: dict[str, str], requests: list[httpx.Request]
) -> httpx.Client:
    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=body)

    return httpx.Client(base_url=CAMPUS_URL, transport=httpx.MockTransport(respond))


def test_credentials_go_by_post_and_privatetoken_is_discarded() -> None:
    requests: list[httpx.Request] = []
    http = http_that_answers({"token": "T", "privatetoken": "P"}, requests)

    assert authentication.request_token(http, "student", "secret") == "T"

    assert requests[0].method == "POST"
    assert str(requests[0].url) == f"{CAMPUS_URL}/login/token.php"
    assert b"password=secret" in requests[0].content


def test_wrong_login() -> None:
    http = http_that_answers({"error": "Invalid login", "errorcode": "invalidlogin"}, [])
    with pytest.raises(MoodleError) as error:
        authentication.request_token(http, "student", "wrong")
    assert error.value.code == "invalidlogin"


def test_each_campus_has_its_own_token_in_the_keyring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    keyring: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(
        authentication.keyring,
        "set_password",
        lambda s, u, p: keyring.update({(s, u): p}),
    )
    monkeypatch.setattr(
        authentication.keyring, "get_password", lambda s, u: keyring.get((s, u))
    )
    monkeypatch.setattr(
        authentication.keyring, "delete_password", lambda s, u: keyring.pop((s, u))
    )
    other = "https://example.org/moodle"

    authentication.save_token(CAMPUS_URL, "T")
    assert keyring == {("campus-lens", CAMPUS_URL): "T"}
    assert authentication.read_token(CAMPUS_URL) == "T"
    assert authentication.read_token(other) is None
    authentication.delete_token(CAMPUS_URL)
    assert authentication.read_token(CAMPUS_URL) is None
