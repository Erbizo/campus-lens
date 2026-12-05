"""Minimal client for the Moodle REST API (read only)."""

import time
from pathlib import Path
from typing import Any

import httpx

USER_AGENT = "campus-lens/0.1 personal use"

# Allow list: the client refuses to call any other function.
# This is how the code enforces the rule "the assistant never submits assignments".
ALLOWED_FUNCTIONS = frozenset(
    {
        "core_webservice_get_site_info",
        "core_enrol_get_users_courses",
        "core_course_get_contents",
        "mod_assign_get_assignments",
        "mod_assign_get_submission_status",
        "core_calendar_get_action_events_by_timesort",
    }
)


class MoodleError(Exception):
    """Error returned by Moodle, with its internal code (e.g. `invalidtoken`)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{message} [{code}]")
        self.code = code


def create_http(campus_url: str) -> httpx.Client:
    """HTTP client bound to one campus.

    httpx does not follow redirects by default, and it must stay that way: it
    prevents sending credentials to another address.
    """
    if not campus_url.startswith("https://"):
        raise ValueError(f"The campus address must use https: {campus_url}")
    return httpx.Client(
        base_url=campus_url, headers={"User-Agent": USER_AGENT}, timeout=30
    )


def read_response(response: httpx.Response) -> Any:
    """Returns the JSON, or raises MoodleError if it contains an error.

    Moodle usually answers HTTP 200 even when it fails, so the body must be checked.
    """
    try:
        data = response.json()
    except ValueError:
        raise MoodleError(
            "not_json",
            f"The campus did not return JSON (HTTP {response.status_code})",
        ) from None
    if isinstance(data, dict) and data.get("errorcode"):
        message = data.get("message") or data.get("error") or "Moodle error"
        raise MoodleError(data["errorcode"], str(message))
    return data


def get_public_config(http: httpx.Client) -> dict[str, Any]:
    """Configuration Moodle publishes for the mobile app. No login needed."""
    request = [{"index": 0, "methodname": "tool_mobile_get_public_config", "args": {}}]
    response = http.post("/lib/ajax/service-nologin.php", json=request)
    if response.is_redirect:
        # Redirects are not followed (see create_http), so say where it goes.
        target = response.headers.get("location", "?")
        raise MoodleError(
            "redirect", f"The campus redirects to {target}: type that address instead"
        )
    data = read_response(response)
    result = data[0]
    if result["error"]:
        error = result["exception"]
        raise MoodleError(error["errorcode"], error["message"])
    return result["data"]


def flatten(params: dict[str, str | int | list[int]]) -> dict[str, str | int]:
    """Moodle expects lists as `courseids[0]=12&courseids[1]=15`."""
    flat: dict[str, str | int] = {}
    for name, value in params.items():
        if isinstance(value, list):
            flat.update({f"{name}[{i}]": v for i, v in enumerate(value)})
        else:
            flat[name] = value
    return flat


class MoodleClient:
    """Calls REST API functions with a token obtained beforehand.

    Waits `pause` seconds between requests so as not to load the campus.
    """

    def __init__(self, http: httpx.Client, token: str, pause: float = 1.0) -> None:
        self._http = http
        self._token = token
        self._pause = pause
        self._first = True

    @property
    def files_url(self) -> str:
        """Prefix of the campus files. It comes from the HTTP client itself, so the
        token can only go to the campus this client talks to."""
        return str(self._http.base_url).rstrip("/") + "/webservice/pluginfile.php/"

    def _wait(self) -> None:
        if not self._first:
            time.sleep(self._pause)
        self._first = False

    def call(self, function: str, **params: str | int | list[int]) -> Any:
        if function not in ALLOWED_FUNCTIONS:
            raise ValueError(f"Function not allowed: {function}")
        self._wait()
        body = {
            **flatten(params),
            "wstoken": self._token,
            "wsfunction": function,
            "moodlewsrestformat": "json",
        }
        return read_response(self._http.post("/webservice/rest/server.php", data=body))

    def download(self, url: str, destination: Path) -> None:
        """Downloads a campus file. The token goes in the POST body."""
        if not url.startswith(self.files_url):
            raise ValueError(f"Not a file from the campus: {url}")
        self._wait()
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".part")
        with self._http.stream("POST", url, data={"token": self._token}) as response:
            content_type = response.headers.get("content-type", "")
            is_json_error = (
                "json" in content_type and destination.suffix.lower() != ".json"
            )
            if response.status_code != 200 or is_json_error:
                response.read()
                read_response(response)
                raise MoodleError(
                    "download_failed",
                    f"Could not download (HTTP {response.status_code})",
                )
            with partial.open("wb") as file:
                for chunk in response.iter_bytes():
                    file.write(chunk)
        # It only appears under its final name if it arrived complete.
        partial.replace(destination)
