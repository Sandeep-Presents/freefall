"""Check benchmark report output with synthetic audio and no native client."""

import asyncio
import json
import wave
from types import SimpleNamespace

import pytest

from freefall import bench_live
from freefall.cli import build_parser
from freefall.config import Config


@pytest.mark.parametrize("destination", ["same-file", "same-directory", "separate-file"])
def test_bench_live_export_accepts_an_already_written_destination(monkeypatch, tmp_path, destination):
    out_dir = tmp_path / "bench"
    result = out_dir / "results.json"
    export_path = {
        "same-file": result,
        "same-directory": out_dir,
        "separate-file": tmp_path / "export.json",
    }[destination]
    client = tmp_path / "client"
    fixture = tmp_path / "FixtureApp.app"
    client.touch()
    fixture.mkdir()
    wav_path = tmp_path / "synthetic.wav"
    with wave.open(str(wav_path), "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(960))

    class StubBench:
        def __init__(self, *_args, **_kwargs):
            self.server = SimpleNamespace(close=lambda: None)

        async def start_brain(self):
            pass

        async def run_one(self, mode, run, *_args, **_kwargs):
            return bench_live.RunResult(mode, run, ok=True)

    monkeypatch.setattr(bench_live, "Bench", StubBench)
    monkeypatch.setattr(bench_live.subprocess, "run", lambda *_args, **_kwargs: None)
    args = build_parser().parse_args([
        "bench", "live", "--freefall", str(client), "--fixture", str(fixture),
        "--out-dir", str(out_dir), "--wav", str(wav_path), "--runs", "1", "--pause", "0",
        "--modes", "live", "--json", str(export_path),
    ])

    assert asyncio.run(bench_live.bench_live(args, Config())) == 0
    assert json.loads(result.read_text(encoding="utf-8"))
    if destination == "separate-file":
        assert export_path.read_bytes() == result.read_bytes()
