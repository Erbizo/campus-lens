"""Minimal client for the Moodle REST API (read only)."""

import time
from pathlib import Path
from typing import Any

import httpx

USER_AGENT = "campus-lens/0.1 personal use"
# Seconds between the start of two requests: 5 per second at most, never two at once.
# Moodle sets no limit, but the firewall of a campus may, and does not say which.
PAUSE = 0.2
TOO_MANY_REQUESTS = "too_many_requests"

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
        "gradereport_user_get_grade_items",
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
    if response.status_code == 429:
        seconds = response.headers.get("retry-after", "")
        wait = f"{seconds} seconds" if seconds.isdigit() else "a few minutes"
        raise MoodleError(
            TOO_MANY_REQUESTS,
            f"The campus asks to go slower. Wait {wait} and try again: what was already "
            "downloaded is kept",
        )
    try:
        data = response.json()
    except ValueError:
        raise MoodleError(
            "not_json",
            f"The campus did not return JSON (HTTP {response.status_code})",
        ) from None
    raise_if_error(data)
    return data


def raise_if_error(data: Any) -> None:
    # An error inside Moodle itself (e.g. in a plugin) has "exception" but no "errorcode".
    code = isinstance(data, dict) and (data.get("errorcode") or data.get("exception"))
    if code:
        message = data.get("message") or data.get("error") or "Moodle error"
        raise MoodleError(code, str(message))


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

    Leaves `pause` seconds between the start of two requests so as not to load the
    campus. A request that takes longer than that adds no wait.
    """

    def __init__(self, http: httpx.Client, token: str, pause: float = PAUSE) -> None:
        self._http = http
        self._token = token
        self._pause = pause
        self._next = 0.0

    @property
    def files_url(self) -> str:
        """Prefix of the campus files. It comes from the HTTP client itself, so the
        token can only go to the campus this client talks to."""
        return str(self._http.base_url).rstrip("/") + "/webservice/pluginfile.php/"

    def _wait(self) -> None:
        wait = self._next - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._next = time.monotonic() + self._pause

    def call(self, function: str, **params: str | int | list[int]) -> Any:
        if function not in ALLOWED_FUNCTIONS:
            raise ValueError(f"Function not allowed: {function}")
        body = {
            **flatten(params),
            "wstoken": self._token,
            "wsfunction": function,
            "moodlewsrestformat": "json",
        }
        try:
            return self._post(body)
        except MoodleError as error:
            if error.code != "accessexception":
                raise
        # An expired token gives `accessexception` only the first time: Moodle then
        # deletes it, and from the next request on it says `invalidtoken`. Asking
        # again tells it apart from a function this campus does not allow.
        return self._post(body)

    def _post(self, body: dict[str, str | int]) -> Any:
        self._wait()
        return read_response(self._http.post("/webservice/rest/server.php", data=body))

    def download(self, url: str, destination: Path) -> None:
        """Downloads a campus file. The token goes in the POST body."""
        if not url.startswith(self.files_url):
            raise ValueError(f"Not a file from the campus: {url}")
        self._wait()
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".part")
        with self._http.stream("POST", url, data={"token": self._token}) as response:
            if response.status_code != 200:
                response.read()
                read_response(response)
                raise MoodleError(
                    "download_failed",
                    f"Could not download (HTTP {response.status_code})",
                )
            if "json" in response.headers.get("content-type", ""):
                # An error of Moodle, or a file that is JSON too (.json, .ipynb).
                response.read()
                try:
                    data = response.json()
                except ValueError:
                    data = None  # a file with mistakes is still a file
                raise_if_error(data)
            try:
                with partial.open("wb") as file:
                    for chunk in response.iter_bytes():
                        file.write(chunk)
                # It only appears under its final name if it arrived complete.
                partial.replace(destination)
            except BaseException:  # no connection, no disk space, Ctrl+C...
                partial.unlink(missing_ok=True)
                raise
