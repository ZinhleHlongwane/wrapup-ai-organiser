from datetime import date

from app.dates import find_due

MON = date(2027, 1, 11)   # a Monday


def due(text, ref=MON):
    m = find_due(text, ref)
    return m.due if m else None


def test_weekday_and_next_weekday():
    assert due("send it by Friday") == date(2027, 1, 15)
    assert due("finish before next Tuesday") == date(2027, 1, 19)
    assert due("on Monday") == date(2027, 1, 18)        # same weekday means next week


def test_relative_words():
    assert due("tomorrow") == date(2027, 1, 12)
    assert due("today") == MON
    assert due("in two weeks") == date(2027, 1, 25)
    assert due("in 3 days") == date(2027, 1, 14)
    assert due("by end of the week") == date(2027, 1, 15)
    assert due("before the end of the month") == date(2027, 1, 31)
    assert due("by the end of February") == date(2027, 2, 28)


def test_calendar_dates():
    assert due("on 14 January") == date(2027, 1, 14)
    assert due("January 14th") == date(2027, 1, 14)
    assert due("due 2027-03-05") == date(2027, 3, 5)
    assert due("on 3 March 2028") == date(2028, 3, 3)
    assert due("by 2 January") == date(2028, 1, 2)      # already passed this year, so next year


def test_may_the_verb_is_not_a_month():
    assert due("we may 5 times fail") is None
    assert due("by 5 May") == date(2027, 5, 5)


def test_no_date():
    assert due("tidy up the shared drive") is None
    assert due("") is None


def test_prefers_the_deadline_phrase():
    m = find_due("kick off on Monday but send the report by Friday", MON)
    assert m.phrase == "Friday"


def test_impossible_date_is_ignored():
    assert due("by 31 February") is None
