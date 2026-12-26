import pytest

from campus import attendance


def test_hours_left() -> None:
    result = attendance.calculate(160, 80, 6)
    assert result == attendance.Attendance(96.25, 32, 26)
    assert attendance.describe(result) == (
        "attendance 96.2 % · 32 h of absence allowed · you can miss 26 h more"
    )


def test_over_the_limit() -> None:
    result = attendance.calculate(100, 85, 20)
    assert result.remaining_hours == pytest.approx(-5)
    assert "over the limit by 5 h" in attendance.describe(result)


def test_full_attendance_required() -> None:
    result = attendance.calculate(50, 100, 0)
    assert (result.percent, result.allowed_hours, result.remaining_hours) == (100, 0, 0)


@pytest.mark.parametrize(
    ("hours", "required", "missed"),
    [(0, 80, 0), (100, 0, 0), (100, 101, 0), (100, 80, -1), (100, 80, 101)],
)
def test_nonsense_is_refused(hours: float, required: float, missed: float) -> None:
    with pytest.raises(ValueError):
        attendance.check(hours, required, missed)
