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


def test_pause_between_requests_but_not_before_the_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []
    monkeypatch.setattr(moodle_client.time, "sleep", waits.append)
    client = MoodleClient(fake_http(httpx.Response(200, json={}), []), "t")
    for _ in range(3):
        client.call("core_webservice_get_site_info")
    assert waits == [1.0, 1.0]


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
