"""Run the optional panel with a private, scripted loopback brain and fake desktop."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from websockets.asyncio.server import serve

from freefall.config import Config
from freefall.server import Hub


async def run(smoke: bool) -> int:
    binaries = Path(__file__).resolve().parents[2] / "target" / "debug"
    with TemporaryDirectory() as data:
        hub = Hub(Config(provider="fake:demo", decider="fake", stt="fake:search", data_dir=data))
        async with serve(hub.websocket, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
            port = str(server.sockets[0].getsockname()[1])
            if smoke:
                child = await asyncio.create_subprocess_exec(
                    binaries / "freefall-windows.exe",
                    "--fake",
                    "--brain",
                    f"ws://127.0.0.1:{port}/v1/session",
                    "--mode",
                    "dry-run",
                    "--private",
                    "FixtureApp",
                    "--text",
                    "向下滚动。",
                )
            else:
                child = await asyncio.create_subprocess_exec(binaries / "FreefallPanel.exe", "--demo", port)
            return await child.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="test the client without opening the panel")
    raise SystemExit(asyncio.run(run(parser.parse_args().smoke)))
