"""~/.freefall holds the brain's control socket, so it must stay private (0700)."""

import sys

import pytest

from freefall.server import socket_path
from freefall.tasks import TaskStore

if sys.platform == "win32":
    from freefall.private_fs import (
        _inspect_windows_acl,
        apply_sddl_dacl,
        current_user_sid,
        is_owner_only,
    )


def mode(path):
    return path.stat().st_mode & 0o777


def _is_private_dir(path):
    if sys.platform == "win32":
        return is_owner_only(path)
    return mode(path) == 0o700


def _windows_unsafe_sddl(unsafe_mode: int) -> str:
    me = current_user_sid()
    if unsafe_mode == 0o775:
        # BUILTIN\Users has full control (analogous to group-writable 0775).
        return f"D:P(A;OICI;FA;;;{me})(A;OICI;FA;;;S-1-5-32-545)"
    if unsafe_mode == 0o777:
        # Everyone has full control (analogous to world-writable 0777).
        return f"D:P(A;OICI;FA;;;{me})(A;OICI;FA;;;S-1-1-0)"
    # Everyone has write access (analogous to 0757).
    return f"D:P(A;OICI;FA;;;{me})(A;OICI;FW;;;S-1-1-0)"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    if sys.platform == "win32":
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def test_task_store_creates_a_private_data_dir(home):
    TaskStore(home / ".freefall" / "tasks.sqlite").close()
    assert _is_private_dir(home / ".freefall")


def test_cli_then_brain_works_on_a_fresh_home(home):
    TaskStore(home / ".freefall" / "tasks.sqlite").close()
    expected = "control-8765.json" if sys.platform == "win32" else "control-8765.sock"
    assert socket_path(8765) == home / ".freefall" / expected


def test_brain_tightens_a_dir_others_could_only_read(home):
    data_dir = home / ".freefall"
    if sys.platform == "win32":
        data_dir.mkdir()
        me = current_user_sid()
        # BUILTIN\Users can read/execute, but cannot write.
        apply_sddl_dacl(data_dir, f"D:P(A;OICI;FA;;;{me})(A;OICI;FRFX;;;S-1-5-32-545)")
        assert not is_owner_only(data_dir)
        socket_path(8765)
        assert is_owner_only(data_dir)
        return
    data_dir.mkdir(mode=0o755)
    data_dir.chmod(0o755)
    socket_path(8765)
    assert mode(data_dir) == 0o700


@pytest.mark.parametrize("unsafe", [0o775, 0o777, 0o757])
def test_brain_still_refuses_a_dir_others_could_write(home, unsafe):
    data_dir = home / ".freefall"
    data_dir.mkdir()
    if sys.platform == "win32":
        apply_sddl_dacl(data_dir, _windows_unsafe_sddl(unsafe))
        before = _inspect_windows_acl(data_dir)
        with pytest.raises(PermissionError):
            socket_path(8765)
        assert _inspect_windows_acl(data_dir) == before
        return
    data_dir.chmod(unsafe)
    with pytest.raises(PermissionError):
        socket_path(8765)
    assert mode(data_dir) == unsafe
