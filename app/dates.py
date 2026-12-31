"""Deterministic date-phrase resolution.

The AI is only ever asked to copy the words that give a deadline ("by Friday").
Turning those words into a calendar date is done here, in plain code, so a model
can never invent or miscalculate a date.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4,
    "saturday": 5, "sunday": 6, "mon": 0, "tues": 1, "tue": 1, "thurs": 3,
    "thur": 3, "thu": 3, "fri": 4,
}
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12, "jan": 1, "feb": 2, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sept": 9, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}

_MON = "|".join(sorted(MONTHS, key=len, reverse=True))
_WD = "|".join(sorted(WEEKDAYS, key=len, reverse=True))

ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?\s+({_MON})\b\.?(?:,?\s+(\d{{4}}))?", re.I)
MONTH_DAY = re.compile(rf"\b({_MON})\b\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", re.I)
KEYWORD = re.compile(
    r"\b(day after tomorrow|tomorrow|today|tonight|end of (?:the )?(?:day|week|month)|eod|eow|next week|this week)\b",
    re.I,
)
END_OF_MONTH_NAME = re.compile(rf"\bend of (?:the )?(?:month of )?({_MON})\b", re.I)
RELATIVE = re.compile(r"\bin (\d+|a|an|one|two|three|four|five|six) (day|week)s?\b", re.I)
WEEKDAY = re.compile(rf"\b(?:(next|this|coming)\s+)?({_WD})\b", re.I)
STRONG_PREFIX = re.compile(r"(?:\bby|\bbefore|\bdue|\buntil|\bno later than)\s*(?:the\s+)?$", re.I)
ON_PREFIX = re.compile(r"\bon\s+(?:the\s+)?$", re.I)


@dataclass(frozen=True)
class DueMatch:
    due: date
    phrase: str
    start: int
    end: int


def _week_monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _friday_of_week(d: date) -> date:
    """Friday of d's week; from a weekend, the coming Friday."""
    if d.weekday() >= 5:
        return d + timedelta(days=(4 - d.weekday()) % 7)
    return _week_monday(d) + timedelta(days=4)


def _resolve_keyword(word: str, ref: date) -> date:
    word = word.lower()
    if word in ("today", "tonight", "eod", "end of day", "end of the day"):
        return ref
    if word == "tomorrow":
        return ref + timedelta(days=1)
    if word == "day after tomorrow":
        return ref + timedelta(days=2)
    if word in ("end of week", "end of the week", "eow", "this week"):
        return _friday_of_week(ref)
    if word == "next week":
        return _week_monday(ref) + timedelta(days=7 + 4)
    # end of (the) month
    return date(ref.year, ref.month, calendar.monthrange(ref.year, ref.month)[1])


def _resolve_weekday(name: str, modifier: str | None, ref: date) -> date:
    target = WEEKDAYS[name.lower()]
    modifier = (modifier or "").lower()
    if modifier == "next":
        return _week_monday(ref) + timedelta(days=7 + target)
    if modifier == "this":
        d = _week_monday(ref) + timedelta(days=target)
        return d if d >= ref else d + timedelta(days=7)
    delta = (target - ref.weekday()) % 7
    return ref + timedelta(days=delta or 7)


def _from_day_month(day: int, month_name: str, year: str | None, ref: date) -> date | None:
    month = MONTHS[month_name.lower()]
    try:
        if year:
            return date(int(year), month, day)
        candidate = date(ref.year, month, day)
        return candidate if candidate >= ref else date(ref.year + 1, month, day)
    except ValueError:
        return None


def _month_ok(token: str) -> bool:
    # "may" is far more often a verb than a month: only accept "May".
    return token.lower() != "may" or token[0].isupper()


def find_all(text: str, ref: date) -> list[DueMatch]:
    found: list[DueMatch] = []
    text = text  # phrases below are trimmed of a trailing full stop

    for m in ISO.finditer(text):
        try:
            found.append(DueMatch(date(int(m[1]), int(m[2]), int(m[3])), m[0], m.start(), m.end()))
        except ValueError:
            pass
    for m in DAY_MONTH.finditer(text):
        if _month_ok(m[2]):
            d = _from_day_month(int(m[1]), m[2], m[3], ref)
            if d:
                found.append(DueMatch(d, m[0], m.start(), m.end()))
    for m in MONTH_DAY.finditer(text):
        if _month_ok(m[1]):
            d = _from_day_month(int(m[2]), m[1], m[3], ref)
            if d:
                found.append(DueMatch(d, m[0], m.start(), m.end()))
    for m in KEYWORD.finditer(text):
        found.append(DueMatch(_resolve_keyword(m[1], ref), m[0], m.start(), m.end()))
    for m in END_OF_MONTH_NAME.finditer(text):
        if _month_ok(m[1]):
            month = MONTHS[m[1].lower()]
            year = ref.year if date(ref.year, month, calendar.monthrange(ref.year, month)[1]) >= ref else ref.year + 1
            found.append(DueMatch(date(year, month, calendar.monthrange(year, month)[1]), m[0], m.start(), m.end()))
    for m in RELATIVE.finditer(text):
        n = NUMBER_WORDS.get(m[1].lower()) or int(m[1])
        days = n * (7 if m[2].lower() == "week" else 1)
        found.append(DueMatch(ref + timedelta(days=days), m[0], m.start(), m.end()))
    for m in WEEKDAY.finditer(text):
        found.append(DueMatch(_resolve_weekday(m[2], m[1], ref), m[0], m.start(), m.end()))

    found = [DueMatch(d.due, d.phrase.rstrip('.,'), d.start, d.end - (len(d.phrase) - len(d.phrase.rstrip('.,')))) for d in found]

    # drop matches swallowed by a longer one (e.g. "Friday" inside "next Friday")
    found.sort(key=lambda d: (d.start, -(d.end - d.start)))
    kept: list[DueMatch] = []
    for d in found:
        if not any(k.start <= d.start and d.end <= k.end for k in kept):
            kept.append(d)
    return kept


def find_due(text: str, ref: date) -> DueMatch | None:
    """Pick the date that reads like a deadline ("by Friday") else the first one."""
    matches = find_all(text, ref)
    if not matches:
        return None
    for prefix in (STRONG_PREFIX, ON_PREFIX):
        for m in matches:
            if prefix.search(text[max(0, m.start - 16): m.start]):
                return m
    return matches[0]
