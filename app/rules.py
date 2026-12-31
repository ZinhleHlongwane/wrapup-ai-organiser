"""Rule-based extractor: the fallback when no AI key is set or the AI output fails checks.

It is deliberately conservative: it only reports things the text states outright,
leaves owner / due date empty when the text does not give them, and never guesses.
"""
from __future__ import annotations

import re
from datetime import date

from .dates import find_due
from .models import ExtractedAction, Extraction
from .validate import INJECTION

NAME = r"[A-Z][a-z]+(?:\s[A-Z][a-z]+)?"
NAMES = rf"{NAME}(?:\s*(?:,|and|&)\s*{NAME})*"

STOP_OWNERS = {
    "the", "this", "that", "these", "those", "it", "he", "she", "they", "we", "you", "i", "there",
    "then", "also", "after", "before", "please", "next", "today", "tomorrow", "action", "actions",
    "decision", "note", "notes", "summary", "agenda", "discussion", "todo", "update", "reminder",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "who", "what",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "meeting", "budget", "project", "plan", "task", "tasks",
    "everyone", "someone", "anyone", "nobody", "team", "all", "both", "each", "and", "but", "so",
    "oh", "ok", "okay", "right", "well", "anyway", "open", "present", "next",
}
TEAM_WORDS = {"everyone", "someone", "anyone", "nobody", "team", "all", "we"}

HEADER = re.compile(
    r"^\s*(attendees?|present|apologies|agenda|date|subject|title|meeting|location|time|venue|minutes|participants?)\s*:",
    re.I,
)
ACTION_SECTION = re.compile(r"^\s*(action items?|actions|next steps|to[- ]?do|todo|follow[- ]ups?)\s*:?\s*$", re.I)
OTHER_SECTION = re.compile(r"^\s*[A-Z][A-Za-z /&-]{2,40}:\s*$")
BULLET = re.compile(r"^\s*(?:[-*\u2022\u2013]|\d+[.)]|\[\s?[xX ]?\s?\])\s+")
LABEL = re.compile(r"^\s*(?:action(?:\s*items?)?|todo|to-do|ai|task)\s*[:\-]\s*", re.I)
DONE = re.compile(
    r"\balready\b|\b(?:has|have|had)\s+(?:been\s+)?(?:sent|done|completed|submitted|paid|booked|finished|fixed)\b"
    r"|\bwas\s+(?:sent|done|completed|submitted|paid|booked|finished|fixed)\b|\bis\s+done\b|\bdone and dusted\b",
    re.I,
)
HEDGE = re.compile(r"\b(not sure|whether|maybe|perhaps|might|possibly|no rush|undecided|did not decide|didn'?t decide)\b", re.I)
CUE = re.compile(
    r"(?<![\w])(?:will|must|should|shall|please|going to|gonna|need(?:s)? to|has to|have to|"
    r"remember to|don'?t forget|do not forget|make sure|follow up|can you|could you|let'?s|let us|let me|"
    r"remind me to|is to|are to)(?![\w])|'ll(?![\w])",
    re.I,
)
VERBS = set(
    "send email call book review prepare update finish submit draft fix check share confirm schedule write "
    "create build set arrange follow order pay collect contact ask find organise organize plan test deploy "
    "upload print buy make add remove clean read study revise research finalise finalize sort post publish "
    "reply respond invite raise speak talk meet look pick bring get take complete do ping chase remind "
    "decide start stop pack renew cancel register apply".split()
)
FILLER = re.compile(r"^(?:(?:ok(?:ay)?|so|oh|and|um+|uh+|also|right|anyway|well|then|but)\b[,\s]*)+", re.I)
CLAUSE_SPLIT = re.compile(
    r",?\s+(?:and|but|then|so)\s+(?=(?:I|We|we)\b[' ]|[A-Z][a-z]+\s+(?:will|'ll|to|needs? to|has to|must|should)\b)"
    r"|,\s+(?=I'll\b|I will\b|we'll\b)"
)
TRAILING_CLAUSE = re.compile(
    r",\s+(?:it|they|this|that|which|so|because|since|but|nice to have)\b|\s+(?:because|since|so that)\b|,\s+but\b", re.I
)
FIRST_PERSON = re.compile(
    r"(?<![\w'])(?P<who>I|We)\s*(?:'ll|will|need to|have to|should|must|am going to|'m going to|are going to|'re going to)\s+(?P<rest>.+)$"
)
LET = re.compile(r"(?:^|[,.]\s*)(?P<who>let me|let'?s|remind me to)\s+(?P<rest>.+)$", re.I)
TEAM_LEAD = re.compile(
    r"(?:^|[,.…]\s+)(?:someone|everyone|everybody|anyone|all of us|all of you|the team|the group|we|they)\s+"
    r"(?:will|should|needs? to|must|has to|have to|can)\s+(?P<rest>.+)$",
    re.I,
)
NAMED = re.compile(
    rf"(?P<owner>{NAMES})\s*,?\s+(?:will|'ll|to|needs? to|has to|must|should|shall|is going to|is to|please)\s+(?!be\b|not\b|being\b)(?P<rest>.+)$"
)
LABELLED = re.compile(rf"^(?P<owner>{NAMES})\s*:\s*(?P<rest>.+)$")
HIGH = re.compile(r"\b(urgent(?:ly)?|asap|critical|blocker|top priority|high priority|important|immediately|as soon as possible)\b", re.I)
LOW = re.compile(r"\b(nice to have|if (?:we )?(?:have |get )?time|when (?:you )?(?:can|possible)|low priority|eventually|someday)\b", re.I)
HEADER_DATE = re.compile(r"(?im)^\s*(?:meeting\s+)?date\s*:\s*(\d{4}-\d{2}-\d{2})")


def header_date(text: str) -> date | None:
    m = HEADER_DATE.search(text)
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def guess_title(text: str) -> str:
    for line in text.splitlines():
        line = BULLET.sub("", line).strip()
        if line and not HEADER.match(line) and not line.endswith(":"):
            return (line[:57] + "...") if len(line) > 60 else line
    return "Untitled note"


def _sentences(text: str):
    """Yield (sentence, in_action_section, from_bullet) for each sentence-like unit."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    # a short first line with no full stop is a title, not content
    if len(lines) > 1 and len(lines[0]) <= 70 and not re.search(r"[.!?]$", lines[0]) and not BULLET.match(lines[0]):
        lines = lines[1:]
    in_actions = False
    for line in lines:
        if ACTION_SECTION.match(line):
            in_actions = True
            continue
        if OTHER_SECTION.match(line):
            in_actions = False
            continue
        if HEADER.match(line):
            continue
        from_bullet = bool(BULLET.match(line))
        line = BULLET.sub("", line).strip()
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'])", line):
            carry = ""
            for clause in CLAUSE_SPLIT.split(part):
                clause = (carry + clause).strip()
                carry = ""
                if re.fullmatch(NAMES, clause):           # "Kabelo" | "Sipho will ..." was one subject
                    carry = clause + " and "
                    continue
                if clause:
                    yield clause, in_actions, from_bullet


def _clean_task(rest: str, phrase: str | None) -> str:
    task = TRAILING_CLAUSE.split(rest, maxsplit=1)[0]
    if phrase:
        task = re.sub(
            rf"[\s,]*(?:\(\s*)?(?:\b(?:by|before|on|until|due|no later than)\s+)?(?:the\s+)?{re.escape(phrase)}(?:\s*\))?",
            "",
            task,
            count=1,
            flags=re.I,
        )
    task = FILLER.sub("", task.strip())
    task = re.sub(r"^(?:to|remember to|don'?t forget to)\s+", "", task, flags=re.I)
    task = re.sub(r",?\s*(?:probably|maybe)$", "", task.strip(" ,;:-.!"), flags=re.I).strip(" ,;:-.!")
    return (task[0].upper() + task[1:]) if task else task


def _priority(sentence: str, due: date | None, ref: date) -> str:
    if HIGH.search(sentence):
        return "high"
    if LOW.search(sentence):
        return "low"
    if due is not None and (due - ref).days <= 2:
        return "high"
    return "medium"


def _owner_from(sentence: str, in_actions: bool, from_bullet: bool):
    """Return (owner, rest), or None if the sentence is not an action."""
    s = FILLER.sub("", LABEL.sub("", sentence))
    labelled = s != sentence.strip() and bool(LABEL.match(sentence))

    for pattern in (FIRST_PERSON, LET):
        m = pattern.search(s)
        if m:
            return ("Me" if m["who"].lower() in ("i", "let me", "remind me to") else None), m["rest"]

    for m in NAMED.finditer(s):
        owner = m["owner"]
        if owner.split()[0].lower() in STOP_OWNERS:
            continue
        return owner, m["rest"]

    m = LABELLED.match(s)
    if m and (from_bullet or in_actions) and m["owner"].split()[0].lower() not in STOP_OWNERS:
        rest = m["rest"]
        if rest.split()[0].lower() in VERBS:
            return m["owner"], rest

    m = TEAM_LEAD.search(s)
    if m:
        return None, m["rest"]
    if CUE.search(s):
        return None, s
    if (in_actions or labelled) and s.split()[0].lower() in VERBS:
        return None, s
    return None


def _is_question(sentence: str) -> bool:
    return sentence.endswith("?") and not re.match(r"(?:can|could|will|would) you\b", sentence, re.I)


def extract_rules(text: str, ref: date) -> Extraction:
    actions: list[ExtractedAction] = []
    others: list[str] = []
    warnings: list[str] = []
    index: dict[str, ExtractedAction] = {}

    for sentence, in_actions, from_bullet in _sentences(text):
        if INJECTION.search(sentence):
            warnings.append("ignored a line that looks like an instruction to the AI hidden in the note")
            continue
        found = None
        if not (_is_question(sentence) or DONE.search(sentence) or HEDGE.search(sentence)):
            found = _owner_from(sentence, in_actions, from_bullet)
        if found is None:
            if len(sentence) > 25:
                others.append(sentence)
            continue

        owner, rest = found
        if owner and owner.split()[0].lower() in TEAM_WORDS:
            owner = None
        match = find_due(rest, ref)
        task = _clean_task(rest, match.phrase if match else None)
        if len(task) < 3:
            continue
        key = re.sub(r"\W+", " ", task.lower()).strip()
        due = match.due if match else None
        priority = _priority(sentence, due, ref)
        if key in index:                      # same task mentioned twice: keep the richer record
            prev = index[key]
            prev.owner = prev.owner or owner
            if prev.due is None and due:
                prev.due, prev.due_text = due, match.phrase
            if prev.priority == "medium":
                prev.priority = priority
            continue
        action = ExtractedAction(
            task=task, owner=owner, due=due, due_text=match.phrase if match else None,
            priority=priority, evidence=sentence,
        )
        index[key] = action
        actions.append(action)

    cleaned = [FILLER.sub("", o) for o in others]
    cleaned = [c[0].upper() + c[1:] for c in cleaned if len(c) > 25]
    summary = " ".join(cleaned[:3])[:400]
    if not summary:
        n = len(actions)
        summary = f"{n} action item{'s' if n != 1 else ''} found." if n else "No clear summary or action items found."
    return Extraction(summary=summary, actions=actions, source="rules", warnings=warnings)
