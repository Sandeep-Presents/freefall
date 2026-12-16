"""Issue #153: the diagnostics zip has exactly the listed parts, and neither
a canary key nor canary typed text survives in any entry. Offline only."""

import json
import zipfile
from pathlib import Path

import pytest

from freefall import diagnostics
from freefall.cli import main
from freefall.config import Config
from freefall.redact import MARK

CANARY_KEY = "CANARY-KEY-" + "a1" * 10
CANARY_TYPED = "CANARY-TYPED-TEXT-9876"


@pytest.fixture
def canary_env(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", CANARY_KEY)
    return CANARY_KEY


def _zip_texts(path):
    with zipfile.ZipFile(path) as zf:
        return {name: zf.read(name).decode("utf-8") for name in zf.namelist()}


def test_bundle_has_exactly_the_listed_parts_and_no_canaries(canary_env, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    log_dir = tmp_path / "Library" / "Logs" / "Freefall"
    log_dir.mkdir(parents=True)
    lines = [
        f"provider=fake:demo key={CANARY_KEY}",
        f'| type "{CANARY_TYPED}"',
        "> type #3 " + f'"{CANARY_TYPED}"',
        f'say "{CANARY_TYPED}"',
    ]
    # 245 numbered lines after the head: only the last 200 lines overall are kept.
    lines += [f"line {i}" for i in range(245)]
    lines.append("brain ready")
    (log_dir / "brain.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    runs = tmp_path / "runs"
    runs.mkdir()
    timing = {
        "t": 0.1,
        "type": "timing",
        "turn": 1,
        "index": 0,
        "command": f'type "{CANARY_TYPED}"',
        "frame_t": 0.0,
        "request_t": 0.1,
        "headers_t": 0.11,
        "line_start_t": 0.2,
        "line_done_t": 0.3,
        "dispatched_t": 0.31,
        "app_response_t": 0.4,
        "feedback_t": 0.5,
        "extra": {"verdict": "allow"},
    }
    (runs / "session.jsonl").write_text(json.dumps(timing) + "\n", encoding="utf-8")

    out = tmp_path / "bundle.zip"
    cfg = Config(runs_dir=str(runs))
    diagnostics.write_bundle(
        out,
        doctor_text=f"freefall doctor\nkey {CANARY_KEY}\nAll good.\n",
        perms=[("Screen Recording", "ok", "capture")],
        cfg=cfg,
    )
    texts = _zip_texts(out)
    assert list(texts) == list(diagnostics.ENTRIES)
    assert set(texts) == {"versions.txt", "doctor.txt", "permissions.txt", "brain.log", "last-run.txt"}
    blob = "\n".join(texts.values())
    assert CANARY_KEY not in blob
    assert CANARY_TYPED not in blob
    assert MARK in blob
    assert "freefall brain:" in texts["versions.txt"]
    assert "macOS:" in texts["versions.txt"]
    assert "All good." in texts["doctor.txt"]
    assert "Screen Recording" in texts["permissions.txt"] and "ok" in texts["permissions.txt"]
    assert "brain ready" in texts["brain.log"]
    assert "line 0" not in texts["brain.log"] and "line 244" in texts["brain.log"]
    assert "command" in texts["last-run.txt"] and "obs" in texts["last-run.txt"]


def test_bundle_without_logs_or_runs_says_none_recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    out = tmp_path / "bundle.zip"
    diagnostics.write_bundle(out, "doctor\n", [("Microphone", "ok", "--voice")], Config(runs_dir=str(tmp_path / "no-runs")))
    texts = _zip_texts(out)
    assert texts["brain.log"] == diagnostics.NONE_RECORDED
    assert texts["last-run.txt"] == diagnostics.NONE_RECORDED


def test_clean_text_scrubs_payloads_and_keeps_status(canary_env):
    samples = [
        f'cmd 1.2 type "{CANARY_TYPED}"',
        f"REFUSED type {CANARY_TYPED}: guide mode",
        f'type "{CANARY_TYPED}"',
        f"[2026-01-01] > type \"{CANARY_TYPED}\"",
        f'type #2 "{CANARY_TYPED}"',
        f'say "{CANARY_TYPED}"',
        f'note "{CANARY_TYPED}"',
        f'done "{CANARY_TYPED}"',
        f'open "{CANARY_TYPED}"',
        f'task add "{CANARY_TYPED}"',
        json.dumps({"type": "turn", "context": f"Task: type \"{CANARY_TYPED}\"", "text": CANARY_TYPED}),
        json.dumps({"type": "timing", "command": f'type "{CANARY_TYPED}"', "extra": {"error": CANARY_KEY}}),
        f"Authorization: Bearer {CANARY_KEY}",
        "Task: do the thing",
        "model prose (ignored): " + f'type "{CANARY_TYPED}"',
    ]
    out = diagnostics.clean_text("\n".join(samples) + "\n")
    assert CANARY_TYPED not in out
    assert CANARY_KEY not in out
    assert "guide mode" in out
    assert "Task:" in out and MARK in out


def test_resolve_bundle_path_defaults_and_directories(tmp_path):
    named = diagnostics.resolve_bundle_path(None, cwd=tmp_path, now=1_700_000_000)
    assert named.parent == tmp_path
    assert named.name.startswith("freefall-diagnostics-") and named.name.endswith(".zip")
    inside = diagnostics.resolve_bundle_path(str(tmp_path), cwd=Path.cwd(), now=1_700_000_000)
    assert inside.parent == tmp_path
    explicit = diagnostics.resolve_bundle_path("~/somewhere/out.zip", cwd=tmp_path)
    assert explicit.name == "out.zip"


def test_doctor_bundle_flag_writes_zip_and_prints_contents(canary_env, tmp_path, monkeypatch, capsys):
    import freefall.cli as cli

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    log_dir = tmp_path / "Library" / "Logs" / "Freefall"
    log_dir.mkdir(parents=True)
    (log_dir / "brain.log").write_text(f'| type "{CANARY_TYPED}" key={CANARY_KEY}\n', encoding="utf-8")

    async def no_servers(cfg):
        return []

    monkeypatch.setattr(cli, "_perm_checks", lambda: [("Screen Recording", "ok", "capture")])
    monkeypatch.setattr(cli, "_local_servers", no_servers)
    monkeypatch.setattr(cli, "app_selection", lambda: (None, None))
    monkeypatch.setattr(cli, "pointer_check", lambda cfg: ("off", None))
    monkeypatch.setattr(cli, "chatgpt_plan_check", lambda cfg: ("not checked", None))
    monkeypatch.setattr(cli, "_port_open", lambda host, port: False)

    out = tmp_path / "from-cli.zip"
    assert main(["doctor", "--bundle", str(out)]) == 0
    printed = capsys.readouterr().out
    assert str(out) in printed
    for name, _what in diagnostics.CONTENTS:
        assert name in printed
    texts = _zip_texts(out)
    blob = "\n".join(texts.values())
    assert CANARY_KEY not in blob and CANARY_TYPED not in blob
    assert "Screen Recording" in texts["doctor.txt"]


def test_doctor_without_bundle_still_prints(monkeypatch, capsys):
    import freefall.cli as cli

    async def no_servers(cfg):
        return []

    monkeypatch.setattr(cli, "_perm_checks", lambda: [("Microphone", "ok", "--voice")])
    monkeypatch.setattr(cli, "_local_servers", no_servers)
    monkeypatch.setattr(cli, "app_selection", lambda: (None, None))
    monkeypatch.setattr(cli, "pointer_check", lambda cfg: ("off", None))
    monkeypatch.setattr(cli, "chatgpt_plan_check", lambda cfg: ("not checked", None))
    monkeypatch.setattr(cli, "_port_open", lambda host, port: False)
    assert main(["doctor"]) == 0
    out_text = capsys.readouterr().out
    assert "freefall" in out_text and "doctor" in out_text


def test_bundle_scrubs_url_passwords_home_paths_and_unseen_key_shapes(canary_env, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    log_dir = tmp_path / "Library" / "Logs" / "Freefall"
    log_dir.mkdir(parents=True)
    (log_dir / "brain.log").write_text(
        "HTTPS_PROXY=http://user:CANARYPASS@proxy:8080\n"
        '  File "/Users/alicecanary/Documents/x.py", line 3\n'
        "gsk_" + "canarykey123456789" + "\n"
        + "0123456789abcdef" * 2 + "01234567" + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "bundle.zip"
    diagnostics.write_bundle(out, "doctor\n", [("Microphone", "ok", "--voice")],
                             Config(runs_dir=str(tmp_path / "runs")))
    blob = "\n".join(_zip_texts(out).values())
    for canary in ("CANARYPASS", "alicecanary", "canarykey123456789", "0123456789abcdef" * 2 + "01234567"):
        assert canary not in blob
    assert "[redacted]@proxy:8080" in blob
    assert "~/Documents/x.py" in blob


def test_clean_text_scrubs_midline_typed_text_and_exception_messages():
    stuck = diagnostics.clean_text("task 3 stuck: click 10 10; type hunter2canary; press return\n")
    assert "hunter2canary" not in stuck
    assert "click 10 10" in stuck and "press return" in stuck
    failed = diagnostics.clean_text("task 2 failed: Task failed: ValueError: CANARYTITLE window\n")
    assert "CANARYTITLE" not in failed
    assert "ValueError:" in failed and MARK in failed


def test_doctor_entry_keeps_system_settings_shortcut_targets():
    out = diagnostics.clean_text(
        "Shortcut: open 'x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'\n"
    )
    assert "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture" in out
    # An ordinary open payload is still scrubbed.
    assert CANARY_TYPED not in diagnostics.clean_text(f'open "{CANARY_TYPED}"\n')


def test_doctor_bundle_reads_runs_from_runs_dir_outside_cwd(canary_env, tmp_path, monkeypatch):
    import freefall.cli as cli

    monkeypatch.setenv("HOME", str(tmp_path))
    elsewhere = tmp_path / "elsewhere"
    runs = tmp_path / "shared-runs"
    elsewhere.mkdir()
    runs.mkdir()
    (runs / "session.jsonl").write_text(
        json.dumps({
            "t": 0.1, "type": "timing", "turn": 1, "index": 0,
            "command": f'type "{CANARY_TYPED}"',
            "frame_t": 0.0, "request_t": 0.1, "headers_t": 0.11, "line_start_t": 0.2,
            "line_done_t": 0.3, "dispatched_t": 0.31, "app_response_t": 0.4,
            "feedback_t": 0.5, "extra": {"verdict": "allow"},
        }) + "\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(elsewhere)

    async def no_servers(cfg):
        return []

    monkeypatch.setattr(cli, "_perm_checks", lambda: [("Microphone", "ok", "--voice")])
    monkeypatch.setattr(cli, "_local_servers", no_servers)
    monkeypatch.setattr(cli, "app_selection", lambda: (None, None))
    monkeypatch.setattr(cli, "pointer_check", lambda cfg: ("off", None))
    monkeypatch.setattr(cli, "chatgpt_plan_check", lambda cfg: ("not checked", None))
    monkeypatch.setattr(cli, "_port_open", lambda host, port: False)

    out = tmp_path / "from-cli.zip"
    assert main(["doctor", "--bundle", str(out), "--runs-dir", str(runs)]) == 0
    texts = _zip_texts(out)
    assert "command" in texts["last-run.txt"]
    assert CANARY_TYPED not in texts["last-run.txt"]
