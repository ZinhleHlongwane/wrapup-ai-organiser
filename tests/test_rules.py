from datetime import date
from pathlib import Path

import pytest

from app.rules import extract_rules, guess_title, header_date

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def run(name):
    text = (SAMPLES / name).read_text(encoding="utf-8")
    return extract_rules(text, header_date(text))


def by_task(result, fragment):
    matches = [a for a in result.actions if fragment.lower() in a.task.lower()]
    assert matches, f"no action containing {fragment!r}; got {[a.task for a in result.actions]}"
    return matches[0]


def test_samples_exist_at_least_three():
    assert len(list(SAMPLES.glob("*.txt"))) >= 3


def test_standup_owners_and_dates():
    r = run("1_weekly_standup.txt")
    assert (by_task(r, "login bug").owner, by_task(r, "login bug").due) == ("Sipho", date(2027, 1, 14))
    assert (by_task(r, "revised budget").owner, by_task(r, "revised budget").due) == ("Thandi", date(2027, 1, 15))
    assert by_task(r, "onboarding screens").owner == "Lerato"
    venue = by_task(r, "venue")
    assert venue.owner == "Kabelo" and venue.due is None          # no date given -> none invented
    assert by_task(r, "leave dates").owner is None                # "Everyone" is not one owner
    assert not any("roadmap" in a.task.lower() or "scope" in a.task.lower() for a in r.actions)


def test_voice_note_first_person_and_done_items():
    r = run("2_voice_note_messy.txt")
    assert by_task(r, "revised plan").owner == "Me"
    assert by_task(r, "revised plan").due == date(2027, 1, 14)
    assert by_task(r, "renew the domain").due == date(2027, 1, 31)
    assert by_task(r, "payment page").owner is None
    tasks = " ".join(a.task.lower() for a in r.actions)
    assert "invoice" not in tasks                                  # already sent
    assert "hosting" not in tasks                                  # hedged, undecided


def test_study_group_numbered_list():
    r = run("3_study_group.txt")
    assert by_task(r, "ERD").owner == "Zanele" and by_task(r, "ERD").due == date(2027, 1, 17)
    assert by_task(r, "joins worksheet").due == date(2027, 1, 19)
    assert by_task(r, "lecturer").due == date(2027, 1, 20)
    assert by_task(r, "room").due == date(2027, 1, 28)
    assert by_task(r, "chapter 5").owner is None
    assert by_task(r, "project topic").due == date(2027, 1, 31)


def test_tricky_notes():
    r = run("4_tricky_project_notes.txt")
    assert by_task(r, "staging").due == date(2027, 1, 25)
    pilot = by_task(r, "pilot")
    assert pilot.owner == "Kabelo and Sipho" and pilot.due == date(2027, 2, 3)
    assert by_task(r, "checkout").priority == "high"
    assert by_task(r, "privacy notice").priority == "low"
    assert by_task(r, "security review").owner is None
    tasks = " ".join(a.task.lower() for a in r.actions)
    assert "ignore" not in tasks and "mark every" not in tasks     # hidden instruction is not a task
    assert any("instruction" in w for w in r.warnings)
    assert "invoice" not in tasks and "budget sign-off" not in tasks


@pytest.mark.parametrize("text", ["", "   ", "Lovely weather today and nothing else happened."])
def test_no_actions_in_nothing(text):
    r = extract_rules(text, date(2027, 1, 11))
    assert r.actions == []


def test_titles_and_header_dates():
    assert guess_title("Weekly stand-up\nDate: 2027-01-11\nblah") == "Weekly stand-up"
    assert guess_title("") == "Untitled note"
    assert header_date("Date: 2027-01-11") == date(2027, 1, 11)
    assert header_date("Date: 2027-13-45") is None
