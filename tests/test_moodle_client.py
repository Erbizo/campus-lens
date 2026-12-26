from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from campus import moodle_client
from campus.moodle_client import (
    USER_AGENT,
    MoodleClient,
    MoodleError,
    create_http,
    get_public_config,
    read_response,
)

CAMPUS_URL = "https://moodle.example.com"
FILES_URL = f"{CAMPUS_URL}/webservice/pluginfile.php/"


def fake_http(
    response: httpx.Response,
    requests: list[httpx.Request],
    campus_url: str = CAMPUS_URL,
) -> httpx.Client:
    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return response

    return httpx.Client(base_url=campus_url, transport=httpx.MockTransport(respond))


def test_the_client_identifies_itself_and_does_not_follow_redirects() -> None:
    with create_http(CAMPUS_URL) as http:
        assert http.headers["User-Agent"] == USER_AGENT
        assert http.follow_redirects is False
        assert str(http.base_url).startswith(CAMPUS_URL)


def test_the_client_refuses_a_campus_without_https() -> None:
    with pytest.raises(ValueError, match="https"):
        create_http("http://moodle.example.com")


def test_a_campus_in_a_subfolder_works_and_keeps_the_token_inside_it(
    tmp_path: Path,
) -> None:
    requests: list[httpx.Request] = []
    campus_url = "https://example.org/moodle"
    http = fake_http(httpx.Response(200, json={}), requests, campus_url)
    client = MoodleClient(http, "t", pause=0)

    client.call("core_webservice_get_site_info")
    assert str(requests[0].url) == f"{campus_url}/webservice/rest/server.php"
    assert client.files_url == f"{campus_url}/webservice/pluginfile.php/"

    # Same host, but outside the campus folder: the token is not sent.
    with pytest.raises(ValueError):
        client.download(
            "https://example.org/webservice/pluginfile.php/1/a.pdf", tmp_path / "a.pdf"
        )
    assert len(requests) == 1


def test_a_redirect_says_where_it_goes() -> None:
    response = httpx.Response(301, headers={"location": "https://www.example.com/"})
    with pytest.raises(MoodleError) as error:
        get_public_config(fake_http(response, []))
    assert error.value.code == "redirect"
    assert "https://www.example.com/" in str(error.value)


def test_the_token_goes_in_the_body_not_in_the_url() -> None:
    requests: list[httpx.Request] = []
    http = fake_http(httpx.Response(200, json={"release": "4.5"}), requests)

    data = MoodleClient(http, "SECRET").call("core_webservice_get_site_info")

    assert data == {"release": "4.5"}
    assert requests[0].method == "POST"
    assert "SECRET" not in str(requests[0].url)
    assert b"wstoken=SECRET" in requests[0].content


def test_a_function_outside_the_allow_list_never_reaches_the_network() -> None:
    requests: list[httpx.Request] = []
    http = fake_http(httpx.Response(200, json={}), requests)

    with pytest.raises(ValueError):
        MoodleClient(http, "t").call("mod_assign_submit_for_grading")

    assert requests == []


def test_moodle_error_with_http_200() -> None:
    response = httpx.Response(
        200,
        json={"exception": "x", "errorcode": "invalidtoken", "message": "Invalid token"},
    )
    with pytest.raises(MoodleError) as error:
        read_response(response)
    assert error.value.code == "invalidtoken"


def test_an_internal_moodle_error_has_no_errorcode() -> None:
    body = {"exception": "TypeError", "message": "a plugin failed"}
    with pytest.raises(MoodleError) as error:
        read_response(httpx.Response(200, json=body))
    assert error.value.code == "TypeError" and "a plugin failed" in str(error.value)


def test_response_that_is_not_json() -> None:
    with pytest.raises(MoodleError) as error:
        read_response(httpx.Response(403, text="<html>blocked</html>"))
    assert error.value.code == "not_json"


def test_public_config_returns_the_data() -> None:
    body = [{"error": False, "data": {"typeoflogin": 1}}]
    http = fake_http(httpx.Response(200, json=body), [])
    assert get_public_config(http) == {"typeoflogin": 1}


def test_public_config_with_error() -> None:
    body = [
        {
            "error": True,
            "exception": {"errorcode": "servicenotavailable", "message": "No"},
        }
    ]
    http = fake_http(httpx.Response(200, json=body), [])
    with pytest.raises(MoodleError) as error:
        get_public_config(http)
    assert error.value.code == "servicenotavailable"


def test_lists_are_flattened() -> None:
    assert moodle_client.flatten({"courseids": [12, 15], "x": 1}) == {
        "courseids[0]": 12,
        "courseids[1]": 15,
        "x": 1,
    }


def test_requests_are_spaced_but_a_slow_one_adds_no_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = 100.0
    waits: list[float] = []
    durations = [0.05, 0.5, 0.0]

    def sleep(seconds: float) -> None:
        nonlocal clock
        waits.append(round(seconds, 6))
        clock += seconds

    def respond(_: httpx.Request) -> httpx.Response:
        nonlocal clock
        clock += durations.pop(0)
        return httpx.Response(200, json={})

    monkeypatch.setattr(moodle_client.time, "monotonic", lambda: clock)
    monkeypatch.setattr(moodle_client.time, "sleep", sleep)
    http = httpx.Client(base_url=CAMPUS_URL, transport=httpx.MockTransport(respond))
    client = MoodleClient(http, "t", pause=0.2)
    for _ in range(3):
        client.call("core_webservice_get_site_info")
    assert waits == [0.15]  # nothing before the first, nothing after the slow one


@pytest.mark.parametrize(
    ("headers", "expected"),
    [({"retry-after": "120"}, "120 seconds"), ({}, "a few minutes")],
)
def test_a_campus_that_asks_to_go_slower_is_understood(
    headers: dict[str, str], expected: str, tmp_path: Path
) -> None:
    response = httpx.Response(429, text="<html>", headers=headers)
    client = MoodleClient(fake_http(response, []), "t", pause=0)
    for use in (
        lambda: client.call("core_webservice_get_site_info"),
        lambda: client.download(f"{FILES_URL}1/a.pdf", tmp_path / "a.pdf"),
    ):
        with pytest.raises(MoodleError, match=expected) as error:
            use()
        assert error.value.code == moodle_client.TOO_MANY_REQUESTS


def test_download_keeps_the_token_out_of_the_url(tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    http = fake_http(httpx.Response(200, content=b"%PDF"), requests)
    destination = tmp_path / "sub" / "unit.pdf"

    MoodleClient(http, "SECRET").download(f"{FILES_URL}1/unit.pdf", destination)

    assert destination.read_bytes() == b"%PDF"
    assert [f.name for f in destination.parent.iterdir()] == ["unit.pdf"]
    assert requests[0].method == "POST"
    assert "SECRET" not in str(requests[0].url)
    assert requests[0].content == b"token=SECRET"


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example/webservice/pluginfile.php/1/a.pdf",
        "https://moodle.example.com.other.example/webservice/pluginfile.php/1/a.pdf",
        "http://moodle.example.com/webservice/pluginfile.php/1/a.pdf",
    ],
)
def test_the_token_is_never_sent_to_another_address(url: str, tmp_path: Path) -> None:
    requests: list[httpx.Request] = []
    http = fake_http(httpx.Response(200), requests)
    with pytest.raises(ValueError):
        MoodleClient(http, "t").download(url, tmp_path / "a.pdf")
    assert requests == []


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(200, json={"errorcode": "invalidtoken"}), "invalidtoken"),
        (httpx.Response(404, json={"error": "not here"}), "download_failed"),
        (httpx.Response(303, headers={"location": "/login"}), "not_json"),
    ],
)
def test_a_failed_download_leaves_no_file(
    response: httpx.Response, code: str, tmp_path: Path
) -> None:
    http = fake_http(response, [])
    with pytest.raises(MoodleError) as error:
        MoodleClient(http, "t").download(f"{FILES_URL}1/a.pdf", tmp_path / "a.pdf")
    assert error.value.code == code
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("lab.ipynb", b'{"cells": [], "nbformat": 4}'),
        ("list.json", b"[1, 2]"),
        ("broken.json", b"{not json"),
    ],
)
def test_files_that_are_json_are_downloaded(name: str, content: bytes, tmp_path: Path) -> None:
    """Moodle serves notebooks as application/json, the same type as its errors."""
    response = httpx.Response(
        200, content=content, headers={"content-type": "application/json"}
    )
    client = MoodleClient(fake_http(response, []), "t")
    client.download(f"{FILES_URL}1/{name}", tmp_path / name)
    assert (tmp_path / name).read_bytes() == content


def test_an_error_is_not_saved_as_if_it_were_the_json_file(tmp_path: Path) -> None:
    response = httpx.Response(200, json={"error": "x", "errorcode": "invalidtoken"})
    with pytest.raises(MoodleError) as error:
        MoodleClient(fake_http(response, []), "t").download(
            f"{FILES_URL}1/a.json", tmp_path / "a.json"
        )
    assert error.value.code == "invalidtoken"
    assert list(tmp_path.iterdir()) == []


def test_a_download_cut_halfway_leaves_nothing_behind(tmp_path: Path) -> None:
    def half() -> Iterator[bytes]:
        yield b"%PDF"
        raise httpx.ReadError("cut")

    response = httpx.Response(200, content=half())
    with pytest.raises(httpx.ReadError):
        MoodleClient(fake_http(response, []), "t").download(
            f"{FILES_URL}1/a.pdf", tmp_path / "a.pdf"
        )
    assert list(tmp_path.iterdir()) == []


def answers(*bodies: dict[str, str]) -> tuple[httpx.Client, list[httpx.Request]]:
    """Gives one answer per request, in order."""
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=bodies[len(requests) - 1])

    http = httpx.Client(base_url=CAMPUS_URL, transport=httpx.MockTransport(respond))
    return http, requests


def test_an_expired_token_is_recognised_the_first_time() -> None:
    """Moodle answers `accessexception` and deletes the token; only the next request
    says `invalidtoken`, which is what the rest of the code understands."""
    http, requests = answers(
        {"errorcode": "accessexception", "message": "Access control exception"},
        {"errorcode": "invalidtoken", "message": "Invalid token"},
    )
    with pytest.raises(MoodleError) as error:
        MoodleClient(http, "t", pause=0).call("core_webservice_get_site_info")
    assert error.value.code == "invalidtoken" and len(requests) == 2


def test_a_function_the_campus_does_not_allow_is_not_an_expired_token() -> None:
    denied = {"errorcode": "accessexception", "message": "Access control exception"}
    http, requests = answers(denied, denied)
    with pytest.raises(MoodleError) as error:
        MoodleClient(http, "t", pause=0).call("core_webservice_get_site_info")
    assert error.value.code == "accessexception" and len(requests) == 2
