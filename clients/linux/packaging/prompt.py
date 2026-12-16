#!/usr/bin/env python3
"""Freefall prompt window for Linux (GTK 4).

`Freefall.AppImage prompt` runs this with the system Python, which has
PyGObject; the bundled Python does not. AppRun sets FREEFALL_PY (the bundled
brain Python) and FREEFALL_CLIENT (freefall-linux).

The window starts its own brain on a free loopback port with the ChatGPT plan
provider (the user's Codex CLI) and gpt-6-luna: Codex refuses its newest
models (gpt-6.2-astra, gpt-6.3-astra) inside Freefall, and `chatgpt:default`
takes the user's Codex default, which may be one of them. That way it never
meets another brain or a port conflict. The brain exits with the window: it gets FREEFALL_EXIT_WITH_APP=1
and a stdin pipe that closes when this process ends, even on a crash. Each
question is one dry-run, full-screen client run; nothing reaches the screen
before the user asks.
"""

import collections
import os
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path

BRAIN_CODE = "import sys; from freefall.cli import main; sys.argv[0] = 'freefall-brain'; sys.exit(main())"
LOGIN_CODE = (
    "from freefall.config import load_config; from freefall.providers import chatgpt as c; "
    "p = c.find_codex(load_config()); print(c.login_status(p) if p else 'missing')"
)
PROVIDER = "chatgpt:gpt-6-luna"
READY = "brain listening on "
SECONDS = 120  # one question; Codex can take a while to answer

PROVIDER_NOTE = "Screenshots of your full screen go to ChatGPT (OpenAI) through your Codex sign-in."
LOGIN_PROBLEMS = {
    "signed-out": "Codex is not signed in. Run `codex login` in a terminal, then close this window and open Freefall again.",
    "missing": "Freefall needs the Codex CLI. Install it, run `codex login`, then close this window and open Freefall again.",
}
CLOSING = ("stopped: ", "released: ")  # the client's last lines, after the replies
TASK_FAILED = re.compile(r"\btask \S+ [\w-]+: (.+)")  # error, timeout, refused, max_turns, ...


def free_port() -> int:
    """A loopback port nothing listens on right now."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def brain_argv(py: str, port: int) -> list[str]:
    return [py, "-I", "-c", BRAIN_CODE, "serve", "--host", "127.0.0.1", "--port", str(port), "--provider", PROVIDER]


def client_argv(client: str, port: int, text: str) -> list[str]:
    return [client, "--brain", f"ws://127.0.0.1:{port}/v1/session", "--text", text, "--seconds", str(SECONDS)]


def login_problem(state: str) -> str | None:
    """None when Codex can answer, else what the user must do."""
    return LOGIN_PROBLEMS.get(state.strip())


def stopped_by_user(stdout: str) -> bool:
    """The user's stop shortcut (Esc twice) ended the run; the client still exits 0."""
    return any(line.startswith("stopped: ") for line in stdout.splitlines())


def answer_text(stdout: str) -> str:
    """The model's replies. The client prints each reply once after `say: `,
    so a reply with line breaks goes on over lines with no prefix."""
    lines = stdout.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("say: ")), len(lines))
    said = [line[5:] if line.startswith("say: ") else line for line in lines[start:]]
    while said and said[-1].startswith(CLOSING):
        said.pop()
    return "\n".join(said)


def error_text(stderr: str) -> str:
    """The client's `error: ` line, or its last line when it failed early."""
    lines = [line for line in stderr.splitlines() if line.strip()]
    errors = [line[7:] for line in lines if line.startswith("error: ")]
    return errors[-1] if errors else (lines[-1] if lines else "")


def brain_error(lines) -> str:
    """The brain's last failure reason (a refused model, an expired Codex
    sign-in, a time limit), cut short; the client only says the task stopped."""
    for line in reversed(list(lines)):
        if m := TASK_FAILED.search(line):
            return m[1][:300]
        if "error: " in line:
            return line.split("error: ", 1)[1][:300]
    return ""


def child_env() -> dict[str, str]:
    return dict(os.environ, PYTHONNOUSERSITE="1")


class Brain:
    """The window's own brain. `start` blocks until it listens or fails."""

    def __init__(self, py: str):
        self.py = py
        self.port = 0
        self.proc: subprocess.Popen | None = None
        self.lines: collections.deque[str] = collections.deque(maxlen=50)

    def start(self, timeout: float = 30) -> str | None:
        """None when ready, else why it did not start."""
        self.port = free_port()
        env = dict(child_env(), FREEFALL_EXIT_WITH_APP="1")
        self.proc = subprocess.Popen(
            brain_argv(self.py, self.port),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )
        out = self.lines
        ready = threading.Event()

        def read():
            assert self.proc and self.proc.stdout
            for line in self.proc.stdout:
                out.append(line.rstrip())
                if line.startswith(READY):
                    ready.set()
            ready.set()  # exited

        threading.Thread(target=read, daemon=True).start()
        ready.wait(timeout)
        if self.proc.poll() is None and any(line.startswith(READY) for line in out):
            return None
        self.stop()
        return out[-1] if out else "the brain did not start"

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.proc:  # SIGTERM skips the brain's own cleanup of its control socket
            (Path.home() / ".freefall" / f"control-{self.port}.sock").unlink(missing_ok=True)


def main() -> int:
    py, client = os.environ.get("FREEFALL_PY"), os.environ.get("FREEFALL_CLIENT")
    if not py or not client:
        print("run this through the AppImage: Freefall.AppImage prompt", file=sys.stderr)
        return 2
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import GLib, Gtk
    except (ImportError, ValueError):
        print("the prompt window needs GTK 4 and PyGObject (Arch: pacman -S gtk4 python-gobject)", file=sys.stderr)
        return 1

    brain = Brain(py)
    state = {"run": None, "ready": False, "login_ok": False}
    app = Gtk.Application(application_id="dev.freefall.Prompt")

    def activate(app):
        if app.get_active_window():  # launched again: one window, one brain
            app.get_active_window().present()
            return
        win = Gtk.ApplicationWindow(application=app, title="Freefall", default_width=520, default_height=420)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(12)
        note = Gtk.Label(label=PROVIDER_NOTE, wrap=True, xalign=0)
        entry = Gtk.Entry(placeholder_text="Ask about your screen", sensitive=False)
        ask = Gtk.Button(label="Ask", sensitive=False)
        stop = Gtk.Button(label="Stop", sensitive=False)
        row = Gtk.Box(spacing=8)
        entry.set_hexpand(True)
        for w in (entry, ask, stop):
            row.append(w)
        spinner = Gtk.Spinner()
        status = Gtk.Label(label="Starting Freefall…", wrap=True, xalign=0, hexpand=True)
        status_row = Gtk.Box(spacing=8)
        status_row.append(spinner)
        status_row.append(status)
        answer = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        scroll = Gtk.ScrolledWindow(vexpand=True, child=answer)
        for w in (note, row, status_row, scroll):
            box.append(w)
        win.set_child(box)

        def idle(ready_to_ask: bool, text: str):
            spinner.stop()
            status.set_label(text)
            entry.set_sensitive(ready_to_ask)
            ask.set_sensitive(ready_to_ask)
            stop.set_sensitive(False)
            if ready_to_ask:
                entry.grab_focus()

        def check_ready():
            if state["ready"] and state["login_ok"]:
                idle(True, "Ready. Source: full screen. Freefall looks only after you ask.")

        def on_login(problem):
            if problem:
                idle(False, problem)
            else:
                state["login_ok"] = True
                check_ready()

        def on_brain(problem):
            if problem:
                idle(False, f"Freefall could not start: {problem}")
            else:
                state["ready"] = True
                check_ready()

        def startup():
            r = subprocess.run([py, "-I", "-c", LOGIN_CODE], capture_output=True, text=True, env=child_env())
            problem = login_problem(r.stdout) if r.returncode == 0 else "could not check the Codex sign-in"
            GLib.idle_add(on_login, problem)
            if not problem:
                GLib.idle_add(on_brain, brain.start())

        def on_done(stdout, stderr, code, stopped):
            text = answer_text(stdout)
            if stopped or stopped_by_user(stdout):
                idle(True, "Stopped.")
            elif code == 0:
                idle(True, "Done. Ask another question.")
            else:
                why = brain_error(brain.lines) or error_text(stderr) or "the client stopped"
                idle(True, f"Failed: {why}")
            answer.get_buffer().set_text(text or "No answer.")

        def run(text):
            proc = subprocess.Popen(
                client_argv(client, brain.port, text),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=child_env(),
            )
            state["run"] = proc
            stdout, stderr = proc.communicate()
            stopped = state["run"] is None
            state["run"] = None
            GLib.idle_add(on_done, stdout, stderr, proc.returncode, stopped)

        def on_ask(*_):
            text = entry.get_text().strip()
            if not text or not ask.get_sensitive():
                return
            entry.set_sensitive(False)
            ask.set_sensitive(False)
            stop.set_sensitive(True)
            spinner.start()
            status.set_label("Working… If a screen popup opens, pick your screen and click Allow.")
            answer.get_buffer().set_text("")
            brain.lines.clear()  # errors from an earlier question are not this one's
            threading.Thread(target=run, args=(text,), daemon=True).start()

        def on_stop(*_):
            proc, state["run"] = state["run"], None
            if proc and proc.poll() is None:
                proc.terminate()

        entry.connect("activate", on_ask)
        ask.connect("clicked", on_ask)
        stop.connect("clicked", on_stop)
        spinner.start()
        threading.Thread(target=startup, daemon=True).start()
        win.present()

    app.connect("activate", activate)
    try:
        return app.run([sys.argv[0]])
    finally:
        on_quit = state["run"]
        if on_quit and on_quit.poll() is None:
            on_quit.terminate()
        brain.stop()


if __name__ == "__main__":
    sys.exit(main())
