"""Guards for every test: no real config, keyring or network."""

from pathlib import Path

import httpx
import keyring
import pytest

from campus import campus_config
from campus.campus_config import Campus

CAMPUS_URL = "https://moodle.example.com"


@pytest.fixture(autouse=True)
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """config.toml and campuses/ live in tmp_path, never in the real project."""
    monkeypatch.setattr(campus_config, "PROJECT", tmp_path)
    monkeypatch.setattr(campus_config, "CONFIG_FILE", tmp_path / "config.toml")
    monkeypatch.setattr(campus_config, "CAMPUSES_FOLDER", tmp_path / "campuses")
    return tmp_path


@pytest.fixture(autouse=True)
def no_real_keyring_or_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that needs them must replace them explicitly."""

    def fail(*_: object, **__: object) -> None:
        pytest.fail("a test used the real keyring or network")

    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, name, fail)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fail)


@pytest.fixture
def campus(project: Path) -> Campus:
    """An active campus, as setup_campus.py leaves it."""
    campus_config.save_config(CAMPUS_URL, [CAMPUS_URL])
    return campus_config.active_campus()
