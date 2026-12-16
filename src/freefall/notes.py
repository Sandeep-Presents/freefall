"""Markdown meeting/voice notes in ~/.freefall/notes/.

Segments are appended to a `.part` JSONL file as they arrive, so a crash keeps
the data (`NoteWriter.recover()` renders leftovers). `finish()` writes the
Markdown atomically and removes the .part. All text goes through redact().
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .memory import clean
from .redact import redact

_ACTION = re.compile(
    r"\b(todo|to-do|action item|need to|needs to|remember to|follow up|follow-up|i will|i'll|we should)\b", re.I
)
_SENT = re.compile(r"(?<=[.!?])\s+|\n+")
MAX_TEXT = 20000  # per segment / body


@dataclass
class Note:
    title: str
    started: str
    segments: list[tuple[float, str]] = field(default_factory=list)
    context: str = ""
    summary: str = ""
    action_items: list[str] = field(default_factory=list)


def _slug(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    return s or "note"


def _ts(t: float) -> str:
    t = max(0, int(t))
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def extract_action_items(segments: list[tuple[float, str]]) -> list[str]:
    seen: dict[str, None] = {}
    for _, text in segments:
        for sent in _SENT.split(text):
            sent = sent.strip()
            if sent and _ACTION.search(sent):
                seen.setdefault(sent[:300], None)
    return list(seen)


def render(note: Note) -> str:
    items = note.action_items or extract_action_items(note.segments)
    out = [f"# {note.title}", "", f"Date: {note.started}", ""]
    if note.context:
        out += ["> " + ln for ln in note.context.splitlines()] + [""]
    out += ["**Summary**", "", note.summary or "_No summary._", "", "**Action items**", ""]
    out += [f"- [ ] {i}" for i in items] or ["_None found._"]
    out += ["", "**Transcript**", ""]
    out += [f"[{_ts(t)}] {txt}" for t, txt in note.segments] or ["_Empty._"]
    return "\n".join(out) + "\n"


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _ctx_text(context: str | dict | None) -> str:
    if not context:
        return ""
    if isinstance(context, dict):
        context = "\n".join(f"{k}: {v}" for k, v in context.items() if v)
    return clean(context, 2000)


class NoteSession:
    def __init__(self, writer: "NoteWriter", note: Note, part: Path):
        self._w, self.note, self._part = writer, note, part
        self._t0 = time.monotonic()
        self._lock = threading.Lock()
        self.path: Path | None = None

    def _append(self, rec: dict) -> None:
        with open(self._part, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def add_segment(self, text: str, t: float | None = None) -> None:
        text = clean(text, MAX_TEXT)
        if not text:
            return
        with self._lock:
            t = time.monotonic() - self._t0 if t is None else float(t)
            self.note.segments.append((t, text))
            self._append({"t": t, "text": text})

    def set_context(self, context: str | dict | None) -> None:
        with self._lock:
            self.note.context = _ctx_text(context)
            self._append({"context": self.note.context})

    def finish(self, summary: str | None = None) -> Path:
        with self._lock:
            if summary:
                self.note.summary = clean(summary, MAX_TEXT)
            final = self._part.with_suffix(".md")
            _atomic_write(final, render(self.note))
            try:
                self._part.unlink()
            except OSError:
                pass
            self.path = final
            return final


class NoteWriter:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else Path.home() / ".freefall" / "notes"
        self._lock = threading.Lock()

    def _new_part(self, title: str) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        base = f"{time.strftime('%Y-%m-%d-%H%M%S')}-{_slug(title)}"
        with self._lock:
            n = 0
            while True:
                stem = base if n == 0 else f"{base}-{n}"
                part = self.root / f"{stem}.part"
                if not part.exists() and not part.with_suffix(".md").exists():
                    try:
                        with open(part, "x", encoding="utf-8"):
                            pass
                    except FileExistsError:
                        pass
                    else:
                        return part
                n += 1

    def create(self, title: str, context: str | dict | None = None) -> NoteSession:
        title = clean(title, 120) or "Untitled"
        note = Note(title=title, started=time.strftime("%Y-%m-%d %H:%M:%S"), context=_ctx_text(context))
        part = self._new_part(title)
        s = NoteSession(self, note, part)
        s._append({"title": title, "started": note.started, "context": note.context})
        return s

    def recover(self) -> list[Path]:
        """Render notes left behind by a crash; returns the new .md paths."""
        out = []
        for part in sorted(self.root.glob("*.part")) if self.root.is_dir() else []:
            note = Note(title=part.stem, started="")
            for line in part.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue  # torn last line
                if not isinstance(r, dict):
                    continue
                if "text" in r:
                    note.segments.append((float(r.get("t", 0)), str(r["text"])))
                else:
                    note.title = r.get("title", note.title)
                    note.started = r.get("started", note.started)
                    note.context = r.get("context", note.context)
            final = part.with_suffix(".md")
            _atomic_write(final, render(note))
            part.unlink()
            out.append(final)
        return out

    def save_text_note(self, title: str, body: str) -> Path:
        return self.create(title).finish(summary=body)

    def _resolve(self, name: str) -> Path:
        if not name or name != Path(name).name or not name.endswith(".md") or "\x00" in name:
            raise ValueError("invalid note name")
        p = (self.root / name).resolve()
        if p.parent != self.root.resolve():
            raise ValueError("invalid note name")
        return p

    def list_notes(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted((p.name for p in self.root.glob("*.md")), reverse=True)

    def write_note(self, name: str, text: str) -> None:
        """Replace an existing note's text (the app's edit pane)."""
        p = self._resolve(name)
        if not p.is_file():
            raise ValueError("no such note")
        _atomic_write(p, redact(text)[:200_000])

    def read_note(self, name: str) -> str:
        return self._resolve(name).read_text(encoding="utf-8")

    def delete_note(self, name: str) -> bool:
        p = self._resolve(name)
        if not p.is_file():
            return False
        p.unlink()
        return True
