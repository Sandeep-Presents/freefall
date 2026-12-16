"""Windows doctor probes the input format used by --voice without opening the mic."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from freefall.cli import _perm_checks_windows


def microphone():
    return next(row for row in _perm_checks_windows() if row[0] == "Microphone")


@pytest.mark.parametrize("error", [None, RuntimeError("no default device"), ValueError("unsupported sample rate")])
def test_windows_doctor_checks_the_voice_format_without_recording(monkeypatch, error):
    check = Mock(side_effect=error)
    stream = Mock(side_effect=AssertionError("doctor opened a recording stream"))
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(check_input_settings=check, RawInputStream=stream))

    _, status, hint = microphone()
    check.assert_called_once_with(samplerate=16000, channels=1, dtype="int16")
    stream.assert_not_called()
    if error is None:
        assert status == "ok"
    else:
        assert status == "unavailable"
        assert "default input" in hint and "--voice" in hint
        assert str(error) not in hint


def test_missing_voice_extra_has_install_instructions(monkeypatch):
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    _, status, hint = microphone()
    assert status == "not checked"
    assert "freefall[voice]" in hint
