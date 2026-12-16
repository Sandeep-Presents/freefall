"""The Windows MSI brain launcher must run bundled Python in isolated mode (-I -B)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

LAUNCHER = Path(__file__).resolve().parents[1] / "clients/windows/packaging/freefall-brain.cmd"


def test_windows_brain_launcher_uses_isolated_python():
    lines = [line.strip() for line in LAUNCHER.read_text(encoding="utf-8").splitlines() if line.strip()]
    cmd_line = next(line for line in lines if "python.exe" in line.lower())
    assert cmd_line == r'"%~dp0brain\python\python.exe" -I -B -m freefall.cli serve %*'


@pytest.mark.skipif(sys.platform != "win32", reason="Windows cmd.exe launcher")
def test_windows_brain_launcher_ignores_cwd_and_pythonpath(tmp_path):
    base_python = Path(sys.base_prefix)
    if not (base_python / "python.exe").is_file():
        pytest.skip("base Python directory has no python.exe")

    install = tmp_path / "install"
    (install / "brain").mkdir(parents=True)
    launcher = install / "freefall-brain.cmd"
    launcher.write_text(LAUNCHER.read_text(encoding="utf-8"), encoding="utf-8")

    # Shadow `freefall` in both the caller's working directory and PYTHONPATH.
    # Without -I, python.exe imports one of these instead of the bundled brain.
    work_dir = tmp_path / "work"
    (work_dir / "freefall").mkdir(parents=True)
    (work_dir / "freefall/__init__.py").write_text(
        'import sys; print("HIJACKED_CWD"); sys.exit(42)\n',
        encoding="utf-8",
    )
    (work_dir / "freefall/cli.py").write_text("", encoding="utf-8")

    env_dir = tmp_path / "envpkg"
    (env_dir / "freefall").mkdir(parents=True)
    (env_dir / "freefall/__init__.py").write_text(
        'import sys; print("HIJACKED_PYTHONPATH"); sys.exit(43)\n',
        encoding="utf-8",
    )
    (env_dir / "freefall/cli.py").write_text("", encoding="utf-8")

    junction = install / "brain/python"
    subprocess.run(
        [os.environ["COMSPEC"], "/d", "/c", "mklink", "/J", str(junction), str(base_python)],
        check=True,
        capture_output=True,
        timeout=10,
    )
    try:
        env = {**os.environ, "PYTHONPATH": str(env_dir)}
        result = subprocess.run(
            [os.environ["COMSPEC"], "/d", "/c", str(launcher), "--help"],
            cwd=work_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
    finally:
        junction.rmdir()

    assert "HIJACKED" not in result.stdout
    assert "HIJACKED" not in result.stderr
    assert result.returncode not in (42, 43)
