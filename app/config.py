"""Settings read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path | None = None) -> None:
    """Tiny .env loader so the project needs no extra dependency."""
    path = path or ROOT / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_dotenv()


@dataclass(frozen=True)
class LLMSettings:
    api_key: str
    base_url: str
    model: str
    timeout: float = 30.0

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)


def llm_settings() -> LLMSettings:
    """Read at call time so tests (and users) can change the environment."""
    return LLMSettings(
        api_key=os.environ.get("LLM_API_KEY", "").strip(),
        base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
        model=os.environ.get("LLM_MODEL", "gpt-4o-mini").strip(),
    )


def db_path() -> Path:
    return Path(os.environ.get("WRAPUP_DB", ROOT / "data" / "wrapup.db"))
