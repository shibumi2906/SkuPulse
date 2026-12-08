from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo


def utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("A timestamp with a UTC offset is required")
    return value.astimezone(UTC)


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


@dataclass(frozen=True)
class FrozenClock:
    instant: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "instant", utc(self.instant))

    def now(self) -> datetime:
        return self.instant


@dataclass(frozen=True)
class SimulationClock(FrozenClock):
    """A run snapshot constructed from the persisted workspace demo_as_of."""


def last_closed_date(as_of: datetime, timezone: str) -> date:
    return utc(as_of).astimezone(ZoneInfo(timezone)).date() - timedelta(days=1)


def closed_date_window(as_of: datetime, timezone: str, days: int) -> tuple[date, date]:
    if days < 1:
        raise ValueError("The window must contain at least one day")
    end = last_closed_date(as_of, timezone)
    return end - timedelta(days=days - 1), end
