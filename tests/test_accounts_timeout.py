"""Regression test for accounts.run_status timeout handling on Windows."""

from __future__ import annotations

import subprocess

from freefall import accounts


def test_run_status_timeout_without_killpg(monkeypatch):
    killed = []

    class FakeProc:
        pid = 12345
        returncode = 1

        def communicate(self, timeout=None):
            if not killed:
                raise subprocess.TimeoutExpired("dummy", timeout)
            return b"", None

        def kill(self):
            killed.append(True)

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProc())
    monkeypatch.delattr(accounts.os, "killpg", raising=False)
    assert accounts.run_status(["dummy"], {}, ".") is None
    assert killed == [True]
