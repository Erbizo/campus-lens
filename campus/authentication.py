"""Getting the Moodle token and keeping it in the system keyring.

The token is stored under the campus address. A different address, even one typed
by hand into config.toml, finds no token: it is never sent anywhere else.
"""

import base64
import binascii
import hashlib
import hmac
from urllib.parse import urlencode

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


def launch_link(launch_url: str, passport: str, oauth_id: int = 0) -> str:
    """Address to log in with the browser, for campuses with SSO. It is the one the
    official app opens: Moodle ends up showing a link that carries the token.

    `passport` is a random value that comes back signed in that link. `oauth_id` goes
    straight to one login button, which some campuses need.
    """
    query: dict[str, str | int] = {
        "service": MOODLE_SERVICE,
        "passport": passport,
        "urlscheme": "campuslens",
        "confirmed": 1,  # shows the link in a page instead of trying to open an app
    }
    if oauth_id:
        query["oauthsso"] = oauth_id
    return f"{launch_url}?{urlencode(query)}"


def token_from_link(link: str, wwwroot: str, passport: str) -> str:
    """Token inside the link Moodle shows after logging in with the browser.

    The link is `scheme://token=` and, in Base64, `signature:::token[:::privatetoken]`.
    The signature proves that it comes from this campus and from this attempt. The
    scheme is not checked: the campus may force its own. ValueError if it is not valid,
    without repeating the link, because it is as secret as the token.
    """
    _, found, encoded = link.strip().partition("://token=")
    if not found:
        raise ValueError("That is not the link Moodle shows at the end. Try again.")
    try:
        # Some systems and campuses add "/" or "#" at the end.
        data = base64.b64decode(encoded.rstrip("/#"), validate=True).decode("ascii")
    except (binascii.Error, UnicodeDecodeError):
        raise ValueError("The link is incomplete. Copy it whole and try again.") from None
    signature, _, rest = data.partition(":::")
    # MD5 is what Moodle uses here; it is not our choice.
    expected = hashlib.md5((wwwroot + passport).encode(), usedforsecurity=False).hexdigest()
    token = rest.partition(":::")[0]
    if not token or not hmac.compare_digest(signature.encode(), expected.encode()):
        raise ValueError(
            "The link is from another campus or from an earlier attempt. Try again with "
            "the address shown this time."
        )
    return token


def save_token(campus_url: str, token: str) -> None:
    keyring.set_password(KEYRING_SERVICE, campus_url, token)


def read_token(campus_url: str) -> str | None:
    return keyring.get_password(KEYRING_SERVICE, campus_url)


def delete_token(campus_url: str) -> None:
    keyring.delete_password(KEYRING_SERVICE, campus_url)
