"""Interpret a commitment description locally into an editable draft."""

from datetime import date, datetime, time, timedelta
import re
from zoneinfo import ZoneInfo

from . import engine


_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DAY_NAMES = "|".join(_WEEKDAYS)
_DATE_END = re.compile(
    rf"(?:^|\s+)(?:(?:by|on)\s+)?(?P<day>\d{{4}}-\d{{2}}-\d{{2}}|today|tomorrow|"
    rf"(?:(?:next|this)\s+)?(?:{_DAY_NAMES})|in\s+\d{{1,5}}\s+days?)$",
    re.I,
)
_TIME_END = re.compile(
    r"(?:^|\s+(?:(?:at|by)\s+)?|(?<=\d)T)(?P<time>"
    r"noon|midnight|\d{1,2}(?::\d{2})?(?:\s*[ap]\.?m\.?)?)$",
    re.I,
)
_STAKE_END = re.compile(r"(?:^|[\s,(]+)(?:with\s+)?stake\s*[:=]?\s*(\w+)\)?$", re.I)
_UNCERTAIN_END = re.compile(r"\b(?:after|before|around|about|or|between|and)\s*$", re.I)
_TIME_PREFIX = re.compile(r"\b(?:at|by|around|about|before|after|between|or)\s*$", re.I)


def _date_for(expression, today):
    expression = expression.lower()
    if expression[0].isdigit():
        return date.fromisoformat(expression)
    words = expression.split()
    if words[0] == "today":
        return today
    if words[0] == "tomorrow":
        return today + timedelta(days=1)
    if words[0] == "in":
        return today + timedelta(days=int(words[1]))
    offset = _WEEKDAYS.index(words[-1]) - today.weekday()
    if words[0] == "next":
        offset += 7
    elif words[0] != "this":
        offset %= 7
    return today + timedelta(days=offset)


def _time_for(expression):
    value = re.sub(r"[\s.]", "", expression.lower())
    if value in ("noon", "midnight"):
        return time(12 if value == "noon" else 0)
    meridiem = value[-2:] if value.endswith(("am", "pm")) else None
    hours, separator, minutes = (value[:-2] if meridiem else value).partition(":")
    hour = int(hours)
    if meridiem:
        if not 1 <= hour <= 12:
            raise ValueError("Use an hour from 1 to 12 with am or pm.")
        hour = hour % 12 + (12 if meridiem == "pm" else 0)
    elif not separator or len(hours) == 1:
        raise ValueError("Specify am or pm, or use 24-hour time with two hour digits.")
    if hour >= 24 or (minutes and int(minutes) >= 60):
        raise ValueError("Choose a valid deadline time.")
    return time(hour, int(minutes or 0))


def _time_suffix(text):
    found = _TIME_END.search(text)
    # A bare number can be part of the title ("Chapter 3 tomorrow").
    if found and (not found["time"].isdigit() or _TIME_PREFIX.search(text[:found.start("time")])):
        return found
    return None


def _suffixes(text):
    """Find a date and time at the end, in either order."""
    found_day = _DATE_END.search(text)
    if found_day:
        prefix = text[:found_day.start()].rstrip(", ")
        found_time = _time_suffix(prefix)
        if found_time:
            prefix = prefix[:found_time.start()].rstrip(", ")
        return prefix, found_day["day"], found_time["time"] if found_time else None
    found_time = _time_suffix(text)
    if found_time:
        prefix = text[:found_time.start()].rstrip(", ")
        found_day = _DATE_END.search(prefix)
        if found_day:
            prefix = prefix[:found_day.start()].rstrip(", ")
        return prefix, found_day["day"] if found_day else None, found_time["time"]
    return text, None, None


def preview_commitment(text, timezone=engine.TIMEZONE, now=None):
    """Resolve supported relative dates in the game zone and report missing fields."""
    text = engine._text(text, "Commitment description", 1000)
    current = engine._clock(now, timezone).astimezone(ZoneInfo(timezone))
    body = text.rstrip(".,!? ")
    stake = 1
    needs_review = []
    stated_stake = _STAKE_END.search(body)
    if stated_stake:
        body = body[:stated_stake.start()].rstrip(", ")
        raw_stake = stated_stake[1]
        stake = int(raw_stake) if raw_stake in ("1", "2", "3") else None
        if stake is None:
            needs_review.append("Choose a stake from 1 to 3.")
    title, date_expression, time_expression = _suffixes(body)
    deadline = None
    if _UNCERTAIN_END.search(title):
        title = body
        needs_review.append("Choose a single exact date and time.")
    elif not date_expression or not time_expression:
        if not date_expression:
            needs_review.append("Choose the exact deadline date.")
        if not time_expression:
            needs_review.append("Choose the deadline time. Include am or pm when using a 12-hour time.")
    else:
        try:
            day = _date_for(date_expression, current.date())
        except (ValueError, OverflowError):
            needs_review.append("Choose a valid deadline date.")
        else:
            try:
                clock = _time_for(time_expression)
                local = datetime.combine(day, clock)
                engine._commitment_datetime(local.isoformat(), timezone)
                deadline = local.isoformat(timespec="minutes")
                if local < current.replace(tzinfo=None):
                    needs_review.append("The interpreted deadline has already passed. Review the date and time.")
            except (ValueError, OverflowError) as error:
                needs_review.append(str(error))
    if not title or len(title) > 300:
        needs_review.append("Enter a commitment title of 1 to 300 characters.")
    return {"title": title, "deadline": deadline, "timezone": timezone, "stake": stake, "needs_review": needs_review}
