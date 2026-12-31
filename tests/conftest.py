import pytest


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """Every test gets its own database and no AI key unless it sets one."""
    monkeypatch.setenv("WRAPUP_DB", str(tmp_path / "test.db"))
    for var in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        monkeypatch.delenv(var, raising=False)
