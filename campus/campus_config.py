"""Which campuses are known, which one is active, and where each keeps its data.

`config.toml` sits next to the code and is ignored by git. `setup_campus.py` writes it:

    active = "https://moodle.example.com"
    campuses = ["https://moodle.example.com", "https://example.org/moodle"]

Each campus keeps its own data in `campuses/<folder>/`: `state.db`, `files/` and
`text/`. That way two campuses never mix their courses.
"""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

PROJECT = Path(__file__).resolve().parents[1]
CONFIG_FILE = PROJECT / "config.toml"
CAMPUSES_FOLDER = PROJECT / "campuses"
SETUP_HINT = "Run: uv run setup_campus.py"

# Lowercase host, optional port, and a path made of plain segments. Nothing else:
# no user, no query, no quotes. That also makes the URL safe to write in TOML.
SAFE_URL = re.compile(r"https://[a-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~%-]+)*")


class NoActiveCampus(Exception):
    """There is no usable campus configuration. The message says what to run."""


@dataclass(frozen=True)
class Campus:
    url: str
    folder: Path

    @property
    def database(self) -> Path:
        return self.folder / "state.db"

    @property
    def files(self) -> Path:
        """Original files downloaded from the campus."""
        return self.folder / "files"

    @property
    def text(self) -> Path:
        """The same files turned into Markdown."""
        return self.folder / "text"


def normalize_url(text: str) -> str:
    """The campus address as it is stored, or ValueError explaining what is wrong."""
    parts = urlsplit(text.strip())
    if parts.scheme.lower() != "https":
        raise ValueError("The address must start with https://")
    # A page copied from the browser, such as /login/index.php, is not part of the address.
    path = re.sub(r"(/(login|my))?/[^/]+\.php$", "", parts.path).rstrip("/")
    url = f"https://{parts.netloc.lower()}{path}"
    if (
        parts.query
        or parts.fragment
        or "@" in parts.netloc
        or not SAFE_URL.fullmatch(url)
        or any(segment in (".", "..") for segment in path.split("/"))
    ):
        raise ValueError(
            "Type only the address of the campus home page, "
            "e.g. https://moodle.example.com"
        )
    return url


def folder_name(url: str) -> str:
    """`https://example.org/moodle` → `example.org_moodle`."""
    name = url.removeprefix("https://").lower()
    return re.sub(r"[^a-z0-9.-]+", "_", name).strip("._-")


def read_config() -> tuple[str | None, list[str]]:
    """Active campus and known campuses. ValueError if the file is not valid."""
    if not CONFIG_FILE.exists():
        return None, []
    try:
        data = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{CONFIG_FILE.name} is not valid TOML: {error}") from None
    active = data.get("active")
    known = data.get("campuses", [])
    if not isinstance(known, list) or not isinstance(active, str | None):
        raise ValueError(f"{CONFIG_FILE.name} does not have the expected fields")
    # The file can be edited by hand: what was checked when it was saved is
    # checked again (https only, and nothing but the address).
    for url in [*known, *([active] if active else [])]:
        if not isinstance(url, str) or _is_not_normal(url):
            raise ValueError(f"{CONFIG_FILE.name} has an address that is not valid: {url}")
    return active, known


def _is_not_normal(url: str) -> bool:
    try:
        return normalize_url(url) != url
    except ValueError:
        return True


def save_config(active: str, known: list[str]) -> None:
    # Written by hand because tomllib only reads. The addresses went through
    # normalize_url, so they contain no quotes or backslashes.
    lines = [f'active = "{active}"', "campuses = [", *(f'    "{u}",' for u in known), "]"]
    CONFIG_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def active_campus() -> Campus:
    """The campus to work with. Creates its folder if it does not exist yet."""
    try:
        active, _ = read_config()
    except ValueError as error:
        raise NoActiveCampus(f"{error}. {SETUP_HINT}") from None
    if active is None:
        raise NoActiveCampus(f"No campus is configured yet. {SETUP_HINT}")
    campus = Campus(active, CAMPUSES_FOLDER / folder_name(active))
    campus.folder.mkdir(parents=True, exist_ok=True)
    return campus


def display_path(path: Path) -> str:
    """A path as Claude and the user see it: relative to the project when possible."""
    try:
        return path.resolve().relative_to(PROJECT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()
