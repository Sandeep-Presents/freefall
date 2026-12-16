"""Local diagnostics zip for bug reports.

Every entry passes through `redact()` and has typed command text removed
before it is written. Nothing is uploaded.
"""
from __future__ import annotations

import json
import os
import platform
import plistlib
import re
import tempfile
import time
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import __version__
from .redact import MARK, redact

BRAIN_LOG_LINES = 200
NONE_RECORDED = "none recorded\n"

CONTENTS: tuple[tuple[str, str], ...] = (
    ("versions.txt", "app and brain versions, macOS version"),
    ("doctor.txt", "freefall doctor report"),
    ("permissions.txt", "permission states"),
    ("brain.log", f"last {BRAIN_LOG_LINES} lines of the brain log"),
    ("last-run.txt", "timing table from the latest run"),
)
ENTRIES: tuple[str, ...] = tuple(name for name, _ in CONTENTS)

# One quoted string payload, including JSON-escaped quotes, smart quotes, and
# an unclosed quote at the end of a truncated line. The unclosed branch is last
# so complete strings keep the text after them (notes, reasons, status).
_PAYLOAD = (
    r"(?:"
    r'\\?"(?:[^"\\\n]|\\.)*\\?"'
    r"|\\?'(?:[^'\\\n]|\\.)*\\?'"
    r"|“[^”\n]*”"
    r"|‘[^’\n]*’"
    r'|\\?"[^\n]*$'
    r"|\\?'[^\n]*$"
    r")"
)

_PAYLOAD_VERB_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(?P<cmd>\b(?:type|write)\b)(?P<ref>\s*#\d+)?(?P<sep>\s*:?\s*)(?P<payload>" + _PAYLOAD + r")",
        r"(?P<cmd>\b(?:say|note)\b)(?P<sep>\s*:?\s*)(?P<payload>" + _PAYLOAD + r")",
        r"(?P<cmd>\b(?:done|finish)\b)(?P<sep>\s*:?\s*)(?P<payload>" + _PAYLOAD + r")",
        r"(?P<cmd>\bopen\b)(?P<sep>\s*:?\s*)(?P<payload>" + _PAYLOAD + r")",
        r"(?P<cmd>\btask\b)(?P<ref>\s+add)(?P<sep>\s*:?\s*)(?P<payload>" + _PAYLOAD + r")",
        r"(?P<cmd>\bpoint\b)(?P<ref>(?:\s*#\d+|\s+-?\d+(?:\.\d+)?\s+-?\d+(?:\.\d+)?)?)"
        r"(?P<sep>\s*:?\s*)(?P<payload>" + _PAYLOAD + r")",
    )
)

# Unquoted command text is only scrubbed at the start of a command line (also
# after the log prefixes loop.py prints), and only for lowercase verbs, since
# a capitalised sentence like "Type the query..." is prose, not a command.
_UNQUOTED_VERBS = r"(?P<verb>type|write|say|note|done|finish|open|task)"
_UNQUOTED_REF = r"(?P<ref>[ \t]+#\d+|[ \t]+add)?"
_UNQUOTED_PREFIX = (
    r"^(?P<head>[ \t]*(?:\[[^\]\n]*\][ \t]*)?(?:[>$#][ \t]*)?"
    r"(?:cmd[ \t]+\d+\.\d+[ \t]+)?"
    r"(?:(?i:REFUSED|DENIED)[ \t]+|(?i:rejected|ignored after done):[ \t]+)?)"
)
_UNQUOTED_LINE = re.compile(
    _UNQUOTED_PREFIX
    + _UNQUOTED_VERBS
    + _UNQUOTED_REF
    + r"(?P<sep>[ \t]*:?[ \t]+)(?P<rest>[^\n]+)$"
)

_TASK_LINE = re.compile(r"(?i)^(?P<prefix>\s*(?:\[[^\]\n]*\]\s*)?(?:Task|task):\s*).*$")
_PROSE_LINE = re.compile(r"(?i)(?P<prefix>\b(?:model prose \(ignored\)|prose)\s*:\s*).*$")
_JSON_TEXT_FIELD = re.compile(
    r"(?i)(?P<prefix>\"(?:context|instruction|said|summary|prose|text|title|task|notes?|detail|line|raw|command|"
    r"transcript|feedback|confirmed|hints|utterance|prompt)\"\s*:\s*)"
    r"(?P<payload>" + _PAYLOAD + r")"
)

# A typed payload can also sit mid-line after a separator, for example the
# brain's stuck message: "...; type hunter2; press return". Scrub up to the
# next separator and keep the rest of the line.
_MIDLINE_PAYLOAD = re.compile(
    r"(?P<sep>[;:]\s*)(?P<verb>type|write|say|note)(?P<bsp>[ \t]+)(?P<rest>[^;\n]+)", re.IGNORECASE
)
# task_crashed logs "Task failed: <Type>: <message>", and the message can
# carry screen text (window titles, labels). Keep the type, drop the words.
_TASK_FAILED = re.compile(r"(?P<head>Task failed:\s*[A-Za-z_][\w.]*:)\s*.*$")
# Another user's home folder in a path (/Users/alice/, C:\\Users\\alice\\) names
# the account; the bundle only needs to show it was under a home folder.
_HOME_PATH = re.compile(r"(?:/Users/[^/\s'\"]+|/home/[^/\s'\"]+|[A-Za-z]:\\Users\\[^\\\s'\"]+)")
# A bare 40-hex string in a log is a key shape (Deepgram) more often than a
# commit id, and a diagnostics bundle does not need either.
_HEX40 = re.compile(r"\b[0-9a-fA-F]{40}\b")

# JSON keys that hold free text rather than structured status. The whole value
# is replaced so a payload cannot survive in a format we did not anticipate.
_WHOLE_TEXT_KEYS = frozenset({
    "context", "instruction", "said", "summary", "prose", "text", "title",
    "task", "note", "notes", "prompt", "transcript", "feedback", "confirmed",
    "hints", "utterance",
})
_COMMAND_KEYS = frozenset({"line", "raw", "command", "commands", "lines", "steps"})


def app_version() -> str:
    """Version of the Mac app: from the app environment, else its Info.plist."""
    from_env = os.environ.get("FREEFALL_APP_VERSION", "").strip()
    if from_env:
        return from_env
    candidates: list[Path] = []
    bundle = os.environ.get("FREEFALL_APP_BUNDLE", "").strip()
    if bundle:
        candidates.append(Path(bundle) / "Contents/Info.plist")
    here = Path(__file__).resolve()
    if len(here.parents) > 2:
        root = here.parents[2]
        candidates.extend([
            root / "app/Resources/Freefall-Info.plist",
            root / "app/build/Freefall.app/Contents/Info.plist",
        ])
    candidates.extend([
        Path("/Applications/Freefall.app/Contents/Info.plist"),
        Path.home() / "Applications/Freefall.app/Contents/Info.plist",
    ])
    for plist in candidates:
        try:
            with plist.open("rb") as fh:
                data = plistlib.load(fh)
        except Exception:
            continue
        version = data.get("CFBundleShortVersionString") if isinstance(data, dict) else None
        if isinstance(version, str) and version.strip():
            return version.strip()
    return "unknown"


def macos_version() -> str:
    version = platform.mac_ver()[0]
    return version.strip() if isinstance(version, str) and version.strip() else "unknown"


def default_brain_log_path() -> Path:
    return Path.home() / "Library/Logs/Freefall/brain.log"


def default_bundle_filename(now: float | None = None) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    return f"freefall-diagnostics-{stamp}.zip"


def resolve_bundle_path(
    value: str | None, *, cwd: str | Path | None = None, now: float | None = None
) -> Path:
    """Explicit file path, or a timestamped name in cwd when --bundle has no argument."""
    filename = default_bundle_filename(now)
    if value is None or value == "":
        return Path(cwd if cwd is not None else Path.cwd()) / filename
    path = Path(value).expanduser()
    if path.is_dir() or str(value).endswith((os.sep, "/")):
        return path / filename
    return path


def _replace_payload(match: re.Match[str]) -> str:
    groups = match.groupdict()
    # The doctor's own fix hints name System Settings panes to open; those
    # targets are not secrets and a reader needs them intact.
    if (groups.get("cmd") or "").lower() == "open" and "x-apple.systempreferences:" in (groups.get("payload") or ""):
        return match.group(0)
    return f"{groups.get('cmd', '')}{groups.get('ref') or ''}{groups.get('sep') or ''}{MARK}"


def _replace_unquoted(match: re.Match[str]) -> str:
    verb = match.group("verb")
    ref = match.group("ref") or ""
    if verb == "task":
        if ref.strip().lower() != "add":
            return match.group(0)
    elif ref:
        if verb not in {"type", "write"}:
            return match.group(0)
    rest = match.group("rest")
    tail = ""
    marker = re.search(r"(\s{2,}\[point \d+\])$", rest)
    if marker:
        rest, tail = rest[:marker.start()], marker.group(1)
    # A printer line like "REFUSED type secret: guide mode" keeps the reason.
    if ": " in rest:
        idx = rest.find(": ")
        rest, suffix = rest[:idx], rest[idx:]
        tail = suffix + tail
    return f"{match.group('head')}{verb}{ref}{match.group('sep')}{MARK}{tail}"


def _scrub_plain_line(line: str) -> str:
    if m := _TASK_FAILED.search(line):
        return line[:m.start()] + m.group("head") + " " + MARK
    line = _TASK_LINE.sub(lambda m: m.group("prefix") + MARK, line, count=1)
    for pattern in _PAYLOAD_VERB_PATTERNS:
        line = pattern.sub(_replace_payload, line)
    line = _MIDLINE_PAYLOAD.sub(
        lambda m: f"{m.group('sep')}{m.group('verb')}{m.group('bsp')}{MARK}", line
    )
    if n := _PROSE_LINE.search(line):
        line = line[:n.start()] + n.group("prefix") + MARK
    return _UNQUOTED_LINE.sub(_replace_unquoted, line, count=1)


def _scrub_json_value(value: Any, key: str | None = None) -> Any:
    lowered = key.lower() if isinstance(key, str) else None
    if isinstance(value, str):
        if lowered in _WHOLE_TEXT_KEYS:
            return MARK
        return _scrub_plain_line(value)
    if isinstance(value, list):
        return [_scrub_json_value(item, lowered) for item in value]
    if isinstance(value, dict):
        return {k: _scrub_json_value(v, k) for k, v in value.items()}
    return value


def _scrub_line(line: str) -> str:
    stripped = line.strip()
    if stripped.startswith("{"):
        try:
            record = json.loads(stripped)
        except (ValueError, TypeError):
            record = None
        if isinstance(record, dict):
            cleaned = _scrub_json_value(record)
            return json.dumps(cleaned, ensure_ascii=False, default=str)
    return _scrub_plain_line(line)


def clean_text(text: str, extra: tuple[str, ...] | list[str] = ()) -> str:
    """Scrub typed command text, home paths and key shapes, then redact()."""
    if not text:
        return text
    text = _HEX40.sub(MARK, text)
    home = str(Path.home())
    if home and home != "/":
        text = text.replace(home, "~")
    text = _HOME_PATH.sub("~", text)
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        out.append(redact(_scrub_line(body), extra) + ending)
    return redact("".join(out), extra)


def versions_text(app_version_value: str | None = None) -> str:
    app = app_version_value if app_version_value is not None else app_version()
    return clean_text(
        f"freefall app: {app}\n"
        f"freefall brain: {__version__}\n"
        f"macOS: {macos_version()}\n"
    )


def permissions_text(perms: list[tuple[str, str, str]]) -> str:
    lines = ["Permissions (granted to the app that runs this terminal):"]
    for name, status, why in perms:
        row = f"  {name:<17} {status:<14} {why}".rstrip()
        lines.append(row)
    return clean_text("\n".join(lines) + "\n")


def _tail_lines(path: Path, count: int = BRAIN_LOG_LINES) -> list[str]:
    """Last `count` lines without reading a huge log into memory."""
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            pos = fh.tell()
            block = 8192
            data = b""
            while pos > 0 and data.count(b"\n") <= count:
                step = min(block, pos)
                pos -= step
                fh.seek(pos)
                data = fh.read(step) + data
    except OSError:
        return []
    if pos > 0:
        cut = data.find(b"\n")
        if cut != -1:
            data = data[cut + 1:]
    lines = data.decode("utf-8", errors="replace").splitlines(keepends=True)
    return lines[-count:] if count > 0 else []


def brain_log_text(path: str | Path | None = None) -> str:
    log_path = Path(path) if path is not None else default_brain_log_path()
    lines = _tail_lines(log_path)
    if not lines or not "".join(lines).strip():
        return NONE_RECORDED
    text = "".join(lines)
    if not text.endswith("\n"):
        text += "\n"
    return clean_text(text)


def _latest_run_path(runs_dir: str | Path) -> Path | None:
    directory = Path(runs_dir)
    try:
        files = [entry for entry in directory.glob("*.jsonl") if entry.is_file()]
        if not files:
            return None
        return max(files, key=lambda entry: (entry.stat().st_mtime_ns, entry.name))
    except OSError:
        return None


def latest_run_text(runs_dir: str | Path) -> str:
    """Timing table of the newest JSONL run, with command text scrubbed before truncation."""
    path = _latest_run_path(runs_dir)
    if path is None:
        return NONE_RECORDED
    from .brain import timing_table
    from .clock import ActionTiming
    from .telemetry import RunRecordError, iter_run

    timings: list[ActionTiming] = []
    try:
        for event in iter_run(path):
            if event.get("type") != "timing":
                continue
            command = event.get("command")
            if not isinstance(command, str):
                continue
            fields: dict[str, Any] = {}
            for name in ActionTiming.__dataclass_fields__:
                if name in {"turn", "index", "command", "extra"}:
                    continue
                fields[name] = event.get(name)
            extra = event.get("extra")
            timings.append(ActionTiming(
                turn=int(event.get("turn", 0) or 0),
                index=int(event.get("index", 0) or 0),
                command=command,
                extra=extra if isinstance(extra, dict) else {},
                **fields,
            ))
    except (RunRecordError, OSError, TypeError, ValueError):
        pass
    if not timings:
        return NONE_RECORDED

    safe: list[ActionTiming] = []
    for timing in timings:
        command = clean_text(timing.command.replace("\r", " ").replace("\n", " ")).strip()
        safe.append(replace(timing, command=command))
    try:
        table = timing_table(safe)
    except (AttributeError, TypeError, ValueError):
        return NONE_RECORDED
    return clean_text(table + "\n")


def build_entries(
    doctor_text: str,
    perms: list[tuple[str, str, str]],
    cfg: Any,
    *,
    brain_log_path: str | Path | None = None,
    runs_dir: str | Path | None = None,
    app_version_value: str | None = None,
) -> dict[str, str]:
    doctor = doctor_text if doctor_text.endswith("\n") or not doctor_text else doctor_text + "\n"
    if runs_dir is None:
        runs_dir = getattr(cfg, "runs_dir", "runs")
    return {
        "versions.txt": versions_text(app_version_value),
        "doctor.txt": clean_text(doctor),
        "permissions.txt": permissions_text(perms),
        "brain.log": brain_log_text(brain_log_path),
        "last-run.txt": latest_run_text(runs_dir),
    }


def write_bundle(
    path: str | Path,
    doctor_text: str,
    perms: list[tuple[str, str, str]],
    cfg: Any,
    *,
    brain_log_path: str | Path | None = None,
    runs_dir: str | Path | None = None,
    app_version_value: str | None = None,
) -> Path:
    """Write the fixed-entry diagnostics zip atomically and return its path."""
    out = Path(path).expanduser()
    if out.exists() and out.is_dir():
        raise IsADirectoryError(f"{out} is a directory")
    entries = build_entries(
        doctor_text,
        perms,
        cfg,
        brain_log_path=brain_log_path,
        runs_dir=runs_dir,
        app_version_value=app_version_value,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(out.parent), prefix=out.name + ".", suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name in ENTRIES:
                zf.writestr(name, entries[name])
        os.chmod(tmp, 0o600)
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return out
