from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db
from .config import ROOT, llm_settings
from .extract import extract
from .rules import guess_title, header_date

STATIC = Path(__file__).parent / "static"
SAMPLES = ROOT / "samples"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    yield


app = FastAPI(title="Wrapup", description="Turn messy notes into a summary and tracked action items.", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)
    title: Optional[str] = Field(default=None, max_length=120)
    note_date: Optional[date] = None


class ActionPatch(BaseModel):
    task: Optional[str] = Field(default=None, min_length=1, max_length=240)
    owner: Optional[str] = Field(default=None, max_length=80)
    due: Optional[date] = None
    priority: Optional[Literal["high", "medium", "low"]] = None
    status: Optional[Literal["todo", "done"]] = None


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    s = llm_settings()
    return {"ok": True, "ai_enabled": s.enabled, "model": s.model if s.enabled else None}


@app.get("/api/samples")
def samples():
    return [
        {"name": p.stem.replace("_", " "), "text": p.read_text(encoding="utf-8")}
        for p in sorted(SAMPLES.glob("*.txt"))
    ]


@app.post("/api/notes", status_code=201)
def create_note(payload: NoteIn):
    text = payload.text.strip()
    if not text:
        raise HTTPException(422, "Note text is empty.")
    note_date = payload.note_date or header_date(text) or date.today()
    title = (payload.title or "").strip() or guess_title(text)
    result = extract(text, note_date)
    note_id = db.create_note(title, text, note_date, result)
    return db.get_note(note_id)


@app.get("/api/notes")
def notes():
    return db.list_notes()


@app.get("/api/notes/{note_id}")
def note(note_id: int):
    found = db.get_note(note_id)
    if not found:
        raise HTTPException(404, "Note not found.")
    return found


@app.delete("/api/notes/{note_id}", status_code=204)
def remove_note(note_id: int):
    if not db.delete_note(note_id):
        raise HTTPException(404, "Note not found.")


@app.get("/api/actions")
def actions(status: Optional[Literal["todo", "done"]] = None, owner: Optional[str] = Query(default=None)):
    return db.list_actions(status, owner)


@app.patch("/api/actions/{action_id}")
def patch_action(action_id: int, patch: ActionPatch):
    updated = db.update_action(action_id, patch.model_dump(exclude_unset=True))
    if not updated:
        raise HTTPException(404, "Action not found.")
    return updated


@app.delete("/api/actions/{action_id}", status_code=204)
def remove_action(action_id: int):
    if not db.delete_action(action_id):
        raise HTTPException(404, "Action not found.")
