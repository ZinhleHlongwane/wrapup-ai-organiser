from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class ExtractedAction:
    task: str
    owner: str | None = None
    due: date | None = None
    due_text: str | None = None
    priority: str = "medium"
    evidence: str = ""


@dataclass
class Extraction:
    summary: str
    actions: list[ExtractedAction]
    source: str                      # "ai" or "rules"
    warnings: list[str] = field(default_factory=list)
    ai_error: str | None = None
