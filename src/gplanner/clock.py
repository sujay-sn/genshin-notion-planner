"""Server day, resets and local display times.

All date and time logic in the project lives here (DESIGN.md section 7).
Comparisons happen in UTC or server time; local time is for display only.
The server offset, reset hour and local zone come from ``Settings``.

Every method takes an optional ``now`` so callers and tests can pin the
instant. ``now`` must be timezone-aware.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from gplanner.config import Settings

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def weekday_name(day: date) -> str:
    """The full weekday, e.g. "Thursday". English on every platform, unlike strftime."""
    return WEEKDAYS[day.weekday()]


def weekday_short(day: date) -> str:
    """The short weekday, e.g. "Thu": the form Materials "Farm days" uses."""
    return WEEKDAYS[day.weekday()][:3]


def day_title(day: date) -> str:
    """A Daily Log title, e.g. "Thu 26 Nov"."""
    return f"{weekday_short(day)} {day.day} {MONTHS[day.month - 1]}"


def duration_text(seconds: int) -> str:
    """A rough wait in its largest whole unit: "5 days", "3 hours", "1 minute".

    For waits HoYoLAB reports coarsely (the Parametric Transformer gives only
    days until the last day), so the text stays the same between two runs
    instead of a clock time that drifts with each one.
    """
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            count = seconds // size
            return f"{count} {unit}{'' if count == 1 else 's'}"
    return "under a minute"


def _require_aware(dt: datetime, name: str) -> None:
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(f"{name} must be timezone-aware, got naive {dt!r}")


class Clock:
    def __init__(self, settings: Settings) -> None:
        self.server_tz = timezone(timedelta(hours=settings.server_utc_offset))
        self.local_tz = ZoneInfo(settings.local_tz)
        self.reset_hour = settings.reset_hour

    def _now(self, now: datetime | None) -> datetime:
        if now is None:
            return datetime.now(UTC)
        _require_aware(now, "now")
        return now

    def now_utc(self, now: datetime | None = None) -> datetime:
        """The current instant (or ``now``) in UTC, for timestamps like Last synced."""
        return self._now(now).astimezone(UTC)

    def server_day(self, now: datetime | None = None) -> date:
        """The game day: the date of (server time minus the reset hour)."""
        server_now = self._now(now).astimezone(self.server_tz)
        return (server_now - timedelta(hours=self.reset_hour)).date()

    def is_server_monday(self, now: datetime | None = None) -> bool:
        """True from Monday's reset until Tuesday's reset, in server time."""
        return self.server_day(now).weekday() == 0

    def next_reset_utc(self, now: datetime | None = None) -> datetime:
        """The next daily reset strictly after ``now``, in UTC."""
        server_now = self._now(now).astimezone(self.server_tz)
        reset = server_now.replace(hour=self.reset_hour, minute=0, second=0, microsecond=0)
        if reset <= server_now:
            # The server zone is a fixed offset, so adding a day is always 24 hours.
            reset += timedelta(days=1)
        return reset.astimezone(UTC)

    def next_reset_local(self, now: datetime | None = None) -> datetime:
        """The next daily reset strictly after ``now``, in the local display zone."""
        return self.to_local(self.next_reset_utc(now))

    def seconds_until_reset(self, now: datetime | None = None) -> int:
        """Whole seconds from ``now`` until the next daily reset (never negative)."""
        instant = self._now(now)
        delta = self.next_reset_utc(instant) - self.now_utc(instant)
        return max(int(delta.total_seconds()), 0)

    def to_local(self, dt: datetime) -> datetime:
        """Convert an aware datetime to the local display zone."""
        _require_aware(dt, "dt")
        return dt.astimezone(self.local_tz)

    def in_seconds(self, seconds: int, now: datetime | None = None) -> datetime:
        """The instant ``seconds`` after ``now``, in UTC, rounded to the minute.

        For "Resin full at": rounding keeps the value the same between two runs
        a few seconds apart, so the second run doesn't rewrite it.
        """
        then = self.now_utc(now) + timedelta(seconds=seconds)
        return (then + timedelta(seconds=30)).replace(second=0, microsecond=0)

    def parse(self, value: str) -> datetime:
        """A Notion date value as an aware datetime.

        A date with no time means the start of that day in the local zone,
        the way Notion shows it. A time with no offset is taken as local too.
        """
        if len(value) == 10:
            return datetime.combine(date.fromisoformat(value), time(), tzinfo=self.local_tz)
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=self.local_tz)
        return parsed

    def respawn_at(self, collected_at: str, hours: int) -> datetime:
        """When something gathered at ``collected_at`` (a date value) is back, in UTC."""
        if hours <= 0:
            raise ValueError(f"hours must be positive, got {hours}")
        return (self.parse(collected_at) + timedelta(hours=hours)).astimezone(UTC)

    def display_time(self, dt: datetime, now: datetime | None = None) -> str:
        """Local time for the page: "3:00 PM" today, "Sat 3:00 PM" on another day."""
        local = self.to_local(dt)
        hour = local.hour % 12 or 12
        text = f"{hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
        if local.date() != self.to_local(self.now_utc(now)).date():
            text = f"{weekday_short(local.date())} {text}"
        return text
