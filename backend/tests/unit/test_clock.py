from datetime import UTC, date, datetime, timedelta

import pytest

from app.domain.clock import FrozenClock, SimulationClock, SystemClock, closed_date_window

DEMO_AS_OF = datetime(2026, 12, 6, 8, tzinfo=UTC)


@pytest.mark.parametrize(
    ("as_of", "zone", "date_closed"),
    [
        (DEMO_AS_OF - timedelta(minutes=1), "America/Los_Angeles", date(2026, 12, 4)),
        (DEMO_AS_OF - timedelta(minutes=1), "Asia/Jerusalem", date(2026, 12, 5)),
        (DEMO_AS_OF, "America/Los_Angeles", date(2026, 12, 5)),
        (DEMO_AS_OF, "Asia/Jerusalem", date(2026, 12, 5)),
        (datetime(2026, 3, 8, 9, 59, tzinfo=UTC), "America/Los_Angeles", date(2026, 3, 7)),
        (datetime(2026, 3, 8, 10, tzinfo=UTC), "America/Los_Angeles", date(2026, 3, 7)),
        (datetime(2026, 11, 1, 8, 59, tzinfo=UTC), "America/Los_Angeles", date(2026, 10, 31)),
        (datetime(2026, 11, 1, 9, tzinfo=UTC), "America/Los_Angeles", date(2026, 10, 31)),
    ],
)
@pytest.mark.parametrize("days", [7, 14, 30, 60])
def test_closed_window_is_calendar_days(as_of, zone, date_closed, days):
    assert closed_date_window(as_of, zone, days) == (
        date_closed - timedelta(days=days - 1),
        date_closed,
    )


def test_technical_deadline_and_demo_age_use_separate_time():
    demo = SimulationClock(DEMO_AS_OF)
    last_refresh = demo.now()
    lease_deadline = DEMO_AS_OF + timedelta(minutes=1)
    technical_now = FrozenClock(DEMO_AS_OF + timedelta(hours=72))
    assert technical_now.now() > lease_deadline
    assert demo.now() - last_refresh <= timedelta(hours=36)
    advanced = SimulationClock(DEMO_AS_OF + timedelta(hours=37))
    assert advanced.now() - last_refresh > timedelta(hours=36)


def test_utc_contract():
    assert SystemClock().now().tzinfo is UTC
    instant = datetime.fromisoformat("2026-12-06T10:00:00+02:00")
    assert FrozenClock(instant).now() == DEMO_AS_OF
    assert FrozenClock(instant).now().tzinfo is UTC
    with pytest.raises(ValueError, match="UTC offset"):
        FrozenClock(datetime(2026, 12, 6))
