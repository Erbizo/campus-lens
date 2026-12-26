from pathlib import Path

import pytest

from campus import campus_config
from campus.campus_config import NoActiveCampus


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("https://moodle.example.com", "https://moodle.example.com"),
        ("  https://Moodle.Example.com/  ", "https://moodle.example.com"),
        ("https://example.org/moodle/", "https://example.org/moodle"),
        ("HTTPS://example.org:8443/campus", "https://example.org:8443/campus"),
        # The address copied from the browser on the login page or the dashboard.
        ("https://example.org/a/b/login/login.php", "https://example.org/a/b"),
        ("https://moodle.example.com/login/index.php", "https://moodle.example.com"),
        ("https://moodle.example.com/my/courses.php", "https://moodle.example.com"),
        ("https://moodle.example.com/index.php", "https://moodle.example.com"),
    ],
)
def test_valid_addresses_are_normalised(typed: str, stored: str) -> None:
    assert campus_config.normalize_url(typed) == stored


@pytest.mark.parametrize(
    "typed",
    [
        "http://moodle.example.com",
        "moodle.example.com",
        "ftp://moodle.example.com",
        "https://",
        "https://user:password@moodle.example.com",
        "https://moodle.example.com/?lang=en",
        "https://moodle.example.com/#top",
        "https://moodle.example.com/a/../b",
        'https://moodle.example.com/a"b',
        "https://moodle.example.com/a\\b",
        "https://moodle.example.com/a b",
        "https://moodle.example.com//x",
    ],
)
def test_anything_else_is_refused(typed: str) -> None:
    with pytest.raises(ValueError):
        campus_config.normalize_url(typed)


@pytest.mark.parametrize(
    ("url", "folder"),
    [
        ("https://moodle.example.com", "moodle.example.com"),
        ("https://example.org/moodle", "example.org_moodle"),
        ("https://example.org:8443/Campus", "example.org_8443_campus"),
    ],
)
def test_each_campus_gets_its_own_folder_name(url: str, folder: str) -> None:
    assert campus_config.folder_name(url) == folder


def test_without_config_there_is_no_campus_and_it_says_what_to_run() -> None:
    assert campus_config.read_config() == (None, [])
    with pytest.raises(NoActiveCampus, match="setup_campus.py"):
        campus_config.active_campus()


def test_the_config_is_saved_and_read_back(project: Path) -> None:
    known = ["https://moodle.example.com", "https://example.org/moodle"]
    campus_config.save_config(known[1], known)
    assert campus_config.read_config() == (known[1], known)

    campus = campus_config.active_campus()
    assert campus.url == known[1]
    assert campus.folder == project / "campuses" / "example.org_moodle"
    assert campus.folder.is_dir()
    assert campus.database == campus.folder / "state.db"
    assert (campus.files, campus.text) == (campus.folder / "files", campus.folder / "text")


@pytest.mark.parametrize(
    "content",
    [
        'active = "http://moodle.example.com"\n',
        'active = "https://moodle.example.com/?x=1"\n',
        'active = "https://Moodle.example.com"\n',
        'campuses = ["https://ok.example.com", 7]\n',
        "active = [1, 2]\n",
        "this is not toml",
    ],
)
def test_a_config_edited_by_hand_is_checked_again(project: Path, content: str) -> None:
    (project / "config.toml").write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        campus_config.read_config()
    with pytest.raises(NoActiveCampus, match="setup_campus.py"):
        campus_config.active_campus()


def test_paths_are_shown_relative_to_the_project(project: Path) -> None:
    inside = project / "campuses" / "x" / "text" / "a.md"
    assert campus_config.display_path(inside) == "campuses/x/text/a.md"
    outside = project.parent / "elsewhere.md"
    assert campus_config.display_path(outside) == outside.as_posix()
