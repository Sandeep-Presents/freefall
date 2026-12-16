"""The Linux prompt window's pure helpers (clients/linux/packaging/prompt.py).
The GTK part needs a desktop; these run anywhere."""

import importlib.util
import socket
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "clients" / "linux" / "packaging" / "prompt.py"
_spec = importlib.util.spec_from_file_location("linux_prompt", SCRIPT)
assert _spec and _spec.loader
prompt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prompt)


def test_free_port_is_bindable():
    port = prompt.free_port()
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))


def test_brain_uses_loopback_and_codex():
    argv = prompt.brain_argv("/app/python3", 5000)
    assert argv[:2] == ["/app/python3", "-I"]
    assert argv[argv.index("--host") + 1] == "127.0.0.1"
    assert argv[argv.index("--port") + 1] == "5000"
    assert argv[argv.index("--provider") + 1] == "chatgpt:gpt-6-luna"


def test_client_is_dry_run_full_screen():
    argv = prompt.client_argv("/app/freefall-linux", 5000, "What text is on this screen?")
    assert argv[argv.index("--brain") + 1] == "ws://127.0.0.1:5000/v1/session"
    assert argv[argv.index("--text") + 1] == "What text is on this screen?"
    assert "--mode" not in argv and "--private" not in argv  # the client defaults: dry-run, full screen


@pytest.mark.parametrize(
    ("state", "ok"),
    [("chatgpt\n", True), ("api-key", True), ("unknown", True), ("signed-out\n", False), ("missing", False)],
)
def test_login_problem(state, ok):
    assert (prompt.login_problem(state) is None) is ok


def test_answer_text_keeps_only_replies():
    out = "session s1 with brain\nc1 ok=true \nsay: The title is Hello.\nsay: Second line.\n"
    assert prompt.answer_text(out) == "The title is Hello.\nSecond line."
    assert prompt.answer_text("session s1 with brain\n") == ""


def test_answer_text_keeps_a_reply_with_line_breaks():
    out = "session s1 with brain\nsay: Two items:\n- one\n- two\nstopped: Esc pressed twice\nreleased: shift\n"
    assert prompt.answer_text(out) == "Two items:\n- one\n- two"


def test_stop_shortcut_counts_as_stopped():
    out = "session s1 with brain\nsay: Half an answer\nstopped: Esc pressed twice\n"
    assert prompt.stopped_by_user(out)
    assert prompt.answer_text(out) == "Half an answer"
    assert not prompt.stopped_by_user("session s1 with brain\nsay: stopped: is just text here\n")


def test_error_text():
    assert prompt.error_text("Freefall is sharing...\nerror: screen permission denied\n") == "screen permission denied"
    assert prompt.error_text("unknown argument --x\n") == "unknown argument --x"
    assert prompt.error_text("") == ""


def test_brain_error_takes_the_last_reason():
    lines = [
        "brain listening on ws://127.0.0.1:5000/v1/session",
        "task 1 error: Model call failed (chatgpt:x): Codex error: not signed in",
        "task 2 done",
    ]
    assert prompt.brain_error(lines) == "Model call failed (chatgpt:x): Codex error: not signed in"
    assert prompt.brain_error(["brain listening on ws://x"]) == ""
    assert prompt.brain_error(["task 3 timeout: Task exceeded its time limit"]) == "Task exceeded its time limit"
    assert prompt.brain_error(["task 4 max_turns: Too many steps"]) == "Too many steps"
    assert len(prompt.brain_error(["error: " + "x" * 900])) == 300


def test_stop_removes_the_control_socket(tmp_path, monkeypatch):
    monkeypatch.setattr(prompt.Path, "home", lambda: tmp_path)  # Windows reads USERPROFILE, not HOME
    sock = tmp_path / ".freefall" / "control-5000.sock"
    sock.parent.mkdir()
    sock.touch()
    brain = prompt.Brain(sys.executable)
    brain.port = 5000
    brain.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    brain.stop()
    assert brain.proc.poll() is not None
    assert not sock.exists()
