import json
import os
import shutil
import subprocess
import time
import zipfile
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from campus import command_line, updates
from campus.updates import Release, UpdateError
from mcp_server import campus_server

OLD, NEW = "0.9.0", "0.10.0"  # as text, "0.10.0" would look older


def pyproject(version: str) -> str:
    return f'[project]\nname = "campus-lens"\nversion = "{version}"\n'


def release_zip(version: str = NEW, **files: str) -> bytes:
    """Like GitHub's: everything inside one folder."""
    memory = BytesIO()
    with zipfile.ZipFile(memory, "w") as archive:
        archive.writestr("campus-lens/", "")
        for name, text in {"pyproject.toml": pyproject(version), **files}.items():
            archive.writestr(f"campus-lens/{name}", text)
    return memory.getvalue()


@pytest.fixture
def copy(project: Path) -> Path:
    """An installed copy, downloaded as a ZIP."""
    (project / "pyproject.toml").write_text(pyproject(OLD), encoding="utf-8")
    (project / "campus").mkdir()
    (project / "campus" / "models.py").write_text("old", encoding="utf-8")
    return project


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> dict:
    """What GitHub answers. `asked` keeps the addresses requested."""
    state = {"tag": f"v{NEW}", "zip": release_zip(), "status": 200, "asked": []}

    def respond(request: httpx.Request) -> httpx.Response:
        state["asked"].append(str(request.url))
        if request.url.host == "api.github.com":
            data = {"tag_name": state["tag"], "body": "Faster sync"}
            return httpx.Response(state["status"], json=data)
        return httpx.Response(200, content=state["zip"])

    monkeypatch.setattr(
        updates,
        "create_http",
        lambda: httpx.Client(transport=httpx.MockTransport(respond)),
    )
    return state


def install(github: dict) -> str:
    with updates.create_http() as http:
        return updates.install(http, Release(github["tag"], ""))


# --- Is there a new one? ---


@pytest.mark.parametrize(
    ("tag", "offered"), [("v0.10.0", True), ("v0.9.0", False), ("v0.8.9", False)]
)
def test_only_newer_versions_are_offered(
    copy: Path, github: dict, tag: str, offered: bool
) -> None:
    github["tag"] = tag
    with updates.create_http() as http:
        assert (updates.newer_release(http) is not None) is offered


def test_nothing_published_yet(copy: Path, github: dict) -> None:
    github["status"] = 404
    assert campus_server.check_update() == "campus-lens 0.9.0 is the latest version."


# --- Notice when a chat opens ---


def test_the_notice_asks_before_installing(
    copy: Path, github: dict, capsys: pytest.CaptureFixture[str]
) -> None:
    updates.main()
    context = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "0.10.0" in context and "0.9.0" in context and "Faster sync" in context
    assert "Install it only if they choose it" in context
    assert updates.installed_version() == OLD
    assert len(github["asked"]) == 1  # only looked, downloaded nothing


def test_it_looks_once_a_day(
    copy: Path, github: dict, capsys: pytest.CaptureFixture[str]
) -> None:
    updates.main()
    capsys.readouterr()
    updates.main()
    assert capsys.readouterr().out == "" and len(github["asked"]) == 1
    yesterday = time.time() - updates.ONE_DAY - 1
    os.utime(copy / "last_update_check", (yesterday, yesterday))
    updates.main()
    assert "0.10.0" in capsys.readouterr().out


def test_a_skipped_version_is_not_offered_but_the_next_one_is(
    copy: Path, github: dict, capsys: pytest.CaptureFixture[str]
) -> None:
    def another_day() -> str:
        yesterday = time.time() - updates.ONE_DAY - 1
        os.utime(copy / "last_update_check", (yesterday, yesterday))
        updates.main()
        return capsys.readouterr().out

    campus_server.skip_update(NEW)
    assert another_day() == "" and another_day() == ""
    assert "0.10.0 is available" in campus_server.check_update()  # if asked, it says so
    github["tag"] = "v0.11.0"
    assert "0.11.0" in another_day()
    with pytest.raises(ToolError, match="not a version"):
        campus_server.skip_update("the last one")


@pytest.mark.parametrize("problem", [{"status": 503}, {"tag": "beta"}])
def test_a_failed_check_is_silent_and_is_repeated(
    copy: Path, github: dict, capsys: pytest.CaptureFixture[str], problem: dict
) -> None:
    github.update(problem)
    updates.main()
    assert capsys.readouterr().out == ""
    assert not (copy / "last_update_check").exists()


# --- Copies downloaded as a ZIP ---


def test_a_zip_copy_is_updated_and_keeps_what_belongs_to_the_user(
    copy: Path, github: dict
) -> None:
    mine = {
        "config.toml": "my campus",
        "campuses/c/state.db": "my data",
        ".claude/skills/notes/SKILL.md": "my skill",
    }
    for name, text in mine.items():
        (copy / name).parent.mkdir(parents=True, exist_ok=True)
        (copy / name).write_text(text, encoding="utf-8")
    github["zip"] = release_zip(**{"campus/models.py": "new", "campus/extra/a.py": "a"})

    message = install(github)

    assert updates.installed_version() == NEW
    assert (copy / "campus/models.py").read_text(encoding="utf-8") == "new"
    assert (copy / "campus/extra/a.py").exists()
    for name, text in mine.items():
        assert (copy / name).read_text(encoding="utf-8") == text
    assert "previous_versions/0.9.0.zip" in message
    with zipfile.ZipFile(copy / "previous_versions/0.9.0.zip") as backup:
        assert backup.read("campus/models.py") == b"old"
    assert not list(copy.glob("update-*"))


def test_an_update_cut_short_can_be_repeated(
    copy: Path, github: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file open in another program: the version stays old, so it is offered again."""
    github["zip"] = release_zip(**{"campus/a.py": "new", "campus/models.py": "new"})
    real = Path.replace

    def locked(self: Path, target: Path) -> Path:
        if self.name == "models.py":
            raise PermissionError("[WinError 5]")
        return real(self, target)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "replace", locked)
        with pytest.raises(ToolError, match="install it again"):
            campus_server.install_update()
    assert updates.installed_version() == OLD

    assert "0.10.0 is installed" in campus_server.install_update()
    assert updates.installed_version() == NEW
    with zipfile.ZipFile(copy / "previous_versions/0.9.0.zip") as backup:
        assert backup.read("campus/models.py") == b"old"


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (release_zip(OLD), "contains 0.9.0"),
        (b"not a zip", "damaged"),
        (release_zip(**{"../outside.txt": "x"}), "Unexpected path"),
    ],
)
def test_a_wrong_download_changes_nothing(
    copy: Path, github: dict, data: bytes, reason: str
) -> None:
    github["zip"] = data
    before = sorted(copy.rglob("*"))
    with pytest.raises(UpdateError, match=reason):
        install(github)
    assert sorted(copy.rglob("*")) == before and updates.installed_version() == OLD


# --- Copies made with git clone ---


def git(folder: Path, *arguments: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(folder), *identity, *arguments], check=True)


@pytest.fixture
def clone(
    project: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """The project cloned at OLD, when the author has already published NEW."""
    if not shutil.which("git"):
        pytest.skip("needs Git")
    author = tmp_path_factory.mktemp("author")
    git(author, "init", "-q")
    for version in (OLD, NEW):
        (author / "pyproject.toml").write_text(pyproject(version), encoding="utf-8")
        (author / "code.py").write_text(version, encoding="utf-8")
        git(author, "add", ".")
        git(author, "commit", "-qm", version)
        git(author, "tag", f"v{version}")
        if version == OLD:
            git(project, "clone", "-q", str(author), ".")
    monkeypatch.setattr(updates, "GIT_URL", str(author))
    return project


def test_a_clone_moves_forward_with_git(clone: Path, github: dict) -> None:
    assert "0.10.0 is installed" in install(github)
    assert (clone / "code.py").read_text(encoding="utf-8") == NEW
    assert not (clone / "previous_versions").exists()


def test_git_never_overwrites_the_users_changes(clone: Path, github: dict) -> None:
    (clone / "code.py").write_text("mine", encoding="utf-8")
    with pytest.raises(UpdateError, match="nothing was changed"):
        install(github)
    assert (clone / "code.py").read_text(encoding="utf-8") == "mine"
    assert updates.installed_version() == OLD


def test_a_mislabelled_release_is_not_merged(clone: Path, github: dict) -> None:
    git(Path(updates.GIT_URL), "tag", "v0.11.0")  # the version was not raised
    github["tag"] = "v0.11.0"
    with pytest.raises(UpdateError, match="contains 0.10.0"):
        install(github)
    assert updates.installed_version() == OLD


# --- From the terminal ---


@pytest.mark.parametrize(("answer", "version"), [("", OLD), ("n", OLD), ("y", NEW)])
def test_the_terminal_asks_first(
    copy: Path,
    github: dict,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    answer: str,
    version: str,
) -> None:
    monkeypatch.setattr("builtins.input", lambda _: answer)
    assert command_line.main(["update"]) == 0
    assert updates.installed_version() == version
    assert "Faster sync" in capsys.readouterr().out
