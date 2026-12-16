"""Timeout cleanup for agent CLI probes on Windows and POSIX without killpg."""

from __future__ import annotations

import os
import sys
import time

from freefall import accounts


def test_run_status_kills_timed_out_child(tmp_path):
    start = time.monotonic()
    result = accounts.run_status(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        dict(os.environ),
        str(tmp_path),
        timeout=0.1,
    )
    elapsed = time.monotonic() - start
    assert result is None
    assert elapsed < 2.0


def test_run_status_falls_back_to_kill_without_killpg(tmp_path, monkeypatch):
    monkeypatch.delattr(os, "killpg", raising=False)
    start = time.monotonic()
    result = accounts.run_status(
        [sys.executable, "-c", "import time; time.sleep(10)"],
        dict(os.environ),
        str(tmp_path),
        timeout=0.1,
    )
    elapsed = time.monotonic() - start
    assert result is None
    assert elapsed < 2.0
