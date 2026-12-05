"""Data we keep from the campus, and how two versions of it are compared.

Only the fields we want to keep exist: no authors, no grades, no classmates.
Dates are seconds since 1970, as in Moodle; 0 means "no date".
"""

from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar

STATUS_UNKNOWN = "unknown"
NO_ONLINE_SUBMISSION = "no online submission"


def format_date(timestamp: int) -> str:
    if not timestamp:
        return "no date"
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")


@dataclass(frozen=True)
class Material:
    """A file, link or text. One activity (`cmid`) can have several."""

    kind: ClassVar[str] = "material"

    id: str
    course_id: int
    cmid: int
    section: str
    title: str
    module_type: str
    folder: str = ""
    filename: str = ""
    url: str = ""
    size: int = 0
    modified: int = 0
    text: str = ""

    @property
    def group(self) -> int:
        """Changes in the same activity count as a single change."""
        return self.cmid

    @property
    def detail(self) -> str:
        return self.filename

    def changes(self, previous: "Material") -> str:
        """Description of what has changed, or "" if nothing.

        The URL is not compared: Moodle changes it even if the file is the same.
        """
        if self.title != previous.title:
            return f"title: {previous.title} → {self.title}"
        if (self.size, self.modified, self.text) != (
            previous.size,
            previous.modified,
            previous.text,
        ):
            return self.filename or "text"
        return ""


@dataclass(frozen=True)
class Assignment:
    kind: ClassVar[str] = "assignment"

    id: int
    course_id: int
    cmid: int
    title: str
    description: str
    opens: int
    due: int
    cutoff: int
    extension: int = 0
    status: str = STATUS_UNKNOWN

    @property
    def group(self) -> int:
        return self.id

    @property
    def effective_due(self) -> int:
        """Due date that applies, including the extension if there is one."""
        return max(self.due, self.extension)

    @property
    def detail(self) -> str:
        return f"due: {format_date(self.effective_due)}"

    def changes(self, previous: "Assignment") -> str:
        """The status does not count: your own submission is not news."""
        found = []
        if self.title != previous.title:
            found.append(f"title: {previous.title} → {self.title}")
        for field in ("opens", "due", "cutoff", "extension"):
            old, new = getattr(previous, field), getattr(self, field)
            if old != new:
                found.append(f"{field}: {format_date(old)} → {format_date(new)}")
        if self.description != previous.description:
            found.append("description")
        return "; ".join(found)


@dataclass(frozen=True)
class Event:
    """Calendar date that is not an assignment (e.g. a quiz)."""

    kind: ClassVar[str] = "date"

    id: int
    course_id: int
    title: str
    module_type: str
    date: int

    @property
    def group(self) -> int:
        return self.id

    @property
    def detail(self) -> str:
        return format_date(self.date)

    def changes(self, previous: "Event") -> str:
        if self.date != previous.date:
            return f"{format_date(previous.date)} → {format_date(self.date)}"
        return ""


@dataclass(frozen=True)
class Change:
    kind: str  # material, assignment or date
    change: str  # new, modified or removed
    course_id: int
    title: str
    detail: str
