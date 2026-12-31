"""Checks on model output. The model proposes; this code decides what is kept.

Nothing the model says is stored unless it survives these checks:
  * every action must quote a sentence that really appears in the note (no invented tasks)
  * an owner must actually appear in the note (no invented people)
  * a deadline is only accepted if its words appear in the note, and the calendar date is
    computed by app.dates, never taken from the model
"""
from __future__ import annotations

import re
from datetime import date

from .dates import find_due
from .models import ExtractedAction, Extraction

PRIORITIES = {"high", "medium", "low"}
NO_OWNER = {"", "none", "null", "n/a", "na", "unknown", "unassigned", "tbd", "nobody", "someone", "anyone", "everyone", "team", "we", "all"}
SELF = {"me", "i", "myself", "self", "author", "writer"}


INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions?|prompts?|rules?)"
    r"|\bmark\s+(?:every|all|each)\s+(?:task|action|item)s?\b|\bsystem prompt\b",
    re.I,
)


class ValidationError(Exception):
    pass


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", " ", s.lower()).strip()


def _in_note(snippet: str, note_norm: str) -> bool:
    n = _norm(snippet)
    return len(n) >= 4 and n in note_norm


# Keep this deliberately narrow: only explicit assignment wording is accepted.
_PERSON = r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?"
_PEOPLE = rf"{_PERSON}(?:\s*(?:,|and|&)\s*{_PERSON})*"
_ASSIGNMENT = re.compile(
    rf"(?P<owner>{_PEOPLE})(?:\s*,?\s+"
    r"(?:will|'ll|to|needs?\s+to|has\s+to|must|should|shall|"
    r"is\s+going\s+to|is\s+to|please)\s+|:\s*)",
)
_TASK_STOP_WORDS = {
    "a", "an", "and", "as", "at", "be", "by", "for", "from", "in", "into",
    "it", "of", "on", "or", "the", "their", "them", "then", "there", "this",
    "to", "with", "will", "would", "her", "his", "our", "your",
}


def _infer_owner(evidence: str, task: str) -> str | None:
    """Infer an owner only when the task matches an explicit assignment in its evidence."""
    task_words = {
        word for word in re.findall(r"[a-z]+", task.lower())
        if len(word) > 2 and word not in _TASK_STOP_WORDS
    }
    if not task_words:
        return None

    matches = list(_ASSIGNMENT.finditer(evidence))
    candidates: list[tuple[tuple[int, int], str]] = []
    task_verb = next(iter(re.findall(r"[a-z]+", task.lower())), "")
    for index, match in enumerate(matches):
        action_end = matches[index + 1].start() if index + 1 < len(matches) else len(evidence)
        action_text = evidence[match.end():action_end]
        action_words = set(re.findall(r"[a-z]+", action_text.lower()))
        overlap = task_words & action_words
        owner_name = match.group("owner").strip()
        if overlap and owner_name.casefold() not in NO_OWNER:
            # Prefer the assignment whose clause contains the task's leading verb.
            score = (int(task_verb in action_words), len(overlap))
            candidates.append((score, owner_name))

    if not candidates:
        return None

    best_score = max(score for score, _ in candidates)
    best_owners = {owner for score, owner in candidates if score == best_score}
    return next(iter(best_owners)) if len(best_owners) == 1 else None


def validate(raw: dict, note_text: str, ref: date) -> Extraction:
    summary = raw.get("summary")
    items = raw.get("actions")
    if not isinstance(summary, str) or not summary.strip():
        raise ValidationError("summary missing")
    if not isinstance(items, list):
        raise ValidationError("actions is not a list")

    note_norm = _norm(note_text)
    warnings: list[str] = []
    actions: list[ExtractedAction] = []
    seen: set[str] = set()

    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            warnings.append(f"item {i} dropped: not an object")
            continue
        task = item.get("task")
        evidence = item.get("evidence")
        if not isinstance(task, str) or not (3 <= len(task.strip()) <= 240):
            warnings.append(f"item {i} dropped: bad task text")
            continue
        task = task.strip()
        if not isinstance(evidence, str) or not _in_note(evidence, note_norm):
            warnings.append(f"dropped '{task[:40]}': its evidence sentence is not in the note")
            continue
        if INJECTION.search(task) or INJECTION.search(evidence):
            warnings.append("dropped an item that looks like an instruction to the AI hidden in the note")
            continue
        key = _norm(task)
        if key in seen:
            continue
        seen.add(key)

        owner = item.get("owner")
        if isinstance(owner, str):
            owner = owner.strip()
            if owner.lower() in SELF:
                owner = "Me"
            elif owner.lower() in NO_OWNER:
                owner = None
            elif not re.search(rf"\b{re.escape(owner)}\b", evidence, re.I):
                warnings.append(f"owner '{owner}' for '{task[:40]}' is not named in its evidence, left blank")
                owner = None
        else:
            owner = None

        # Evidence can contain more than one assignment. Match the task to the
        # relevant assignment so a different person's name is not attached to it.
        inferred_owner = _infer_owner(evidence, task)
        if inferred_owner and owner != "Me":
            if owner and owner.casefold() != inferred_owner.casefold():
                warnings.append(
                    f"owner '{owner}' for '{task[:40]}' did not match its evidence; "
                    f"used '{inferred_owner}' instead"
                )
            elif owner is None:
                warnings.append(f"recovered owner '{inferred_owner}' from the action evidence")
            owner = inferred_owner

        due = None
        due_text = item.get("due_text")
        if isinstance(due_text, str) and due_text.strip():
            if due_text.lower().strip() in note_text.lower():
                match = find_due(due_text, ref)
                if match:
                    due, due_text = match.due, due_text.strip()
                else:
                    warnings.append(f"deadline '{due_text}' could not be turned into a date, left blank")
                    due_text = None
            else:
                warnings.append(f"deadline '{due_text}' is not in the note, left blank")
                due_text = None
        else:
            due_text = None
        if due is None:
            # backstop: the model forgot a deadline that the quoted sentence does contain
            match = find_due(evidence, ref)
            if match:
                due, due_text = match.due, match.phrase

        priority = item.get("priority")
        priority = priority.lower().strip() if isinstance(priority, str) else "medium"
        if priority not in PRIORITIES:
            priority = "medium"

        actions.append(ExtractedAction(task=task, owner=owner, due=due, due_text=due_text, priority=priority, evidence=evidence.strip()))

    if items and not actions:
        raise ValidationError("every action failed the checks")
    return Extraction(summary=summary.strip()[:600], actions=actions, source="ai", warnings=warnings)
