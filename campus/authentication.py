"""Getting the Moodle token and keeping it in the system keyring.

The token is stored under the campus address. A different address, even one typed
by hand into config.toml, finds no token: it is never sent anywhere else.
"""

import httpx
import keyring

from campus.moodle_client import read_response

MOODLE_SERVICE = "moodle_mobile_app"
KEYRING_SERVICE = "campus-lens"


def request_token(http: httpx.Client, username: str, password: str) -> str:
    """Exchanges username and password for a token. The password is not stored.

    Moodle may also return `privatetoken`, which can open a web session.
    We do not need it, so it is discarded.
    """
    response = http.post(
        "/login/token.php",
        data={"username": username, "password": password, "service": MOODLE_SERVICE},
    )
    return read_response(response)["token"]


def save_token(campus_url: str, token: str) -> None:
    keyring.set_password(KEYRING_SERVICE, campus_url, token)


def read_token(campus_url: str) -> str | None:
    return keyring.get_password(KEYRING_SERVICE, campus_url)


def delete_token(campus_url: str) -> None:
    keyring.delete_password(KEYRING_SERVICE, campus_url)
