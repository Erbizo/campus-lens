"""Attendance: how much you have attended and how many more hours you can miss.

The data is typed in by the user (total hours of the module, required percentage and
hours missed): standard Moodle does not record absences. The percentage is counted
over all the hours of the module, which is how continuous assessment is usually lost.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Attendance:
    percent: float  # over the total hours of the module
    allowed_hours: float  # absences allowed in the whole module
    remaining_hours: float  # negative: you are over the limit


def calculate(
    total_hours: float, required_percent: float, missed_hours: float
) -> Attendance:
    allowed = total_hours * (100 - required_percent) / 100
    return Attendance(
        percent=(total_hours - missed_hours) / total_hours * 100,
        allowed_hours=allowed,
        remaining_hours=allowed - missed_hours,
    )


def check(total_hours: float, required_percent: float, missed_hours: float) -> None:
    """Raises ValueError with a readable message if the numbers make no sense."""
    if total_hours <= 0:
        raise ValueError("The total hours must be more than 0.")
    if not 0 < required_percent <= 100:
        raise ValueError("The required percentage must be between 0 and 100.")
    if not 0 <= missed_hours <= total_hours:
        raise ValueError("The hours missed must be between 0 and the total hours.")


def describe(result: Attendance) -> str:
    if result.remaining_hours < 0:
        left = f"over the limit by {-result.remaining_hours:g} h"
    else:
        left = f"you can miss {result.remaining_hours:g} h more"
    return (
        f"attendance {result.percent:.1f} % · "
        f"{result.allowed_hours:g} h of absence allowed · {left}"
    )
