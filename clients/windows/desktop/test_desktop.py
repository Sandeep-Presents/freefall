"""Offline integration tests run with the embedded Windows interpreter."""

import asyncio
import json
import os
import runpy
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch


def worker(**data):
    return subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("bridge.py"))],
        input=json.dumps(data) + "\n",
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )


@unittest.skipUnless(
    sys.platform == "win32" and Path(sys.executable).parents[2].joinpath("bin/freefall-windows.exe").exists(),
    "requires extracted Windows runtime",
)
class DesktopTests(unittest.TestCase):
    def test_codex_rejects_invalid_signature(self):
        bridge = runpy.run_path(str(Path(__file__).with_name("bridge.py")))
        with (
            patch.object(Path, "is_file", return_value=True),
            patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1)),
        ):
            with self.assertRaisesRegex(RuntimeError, "signature"):
                bridge["windows_codex"]()

    def test_codex_model_list_without_capture(self):
        bridge = runpy.run_path(str(Path(__file__).with_name("bridge.py")))
        client = MagicMock()
        client.account = {"type": "chatgpt"}
        client.request = AsyncMock(return_value={"data": [{"model": "demo"}, {"model": "private", "hidden": True}]})
        provider = MagicMock()
        provider._client = AsyncMock(return_value=client)
        run = bridge["run"]
        with (
            patch.dict(os.environ),
            patch.dict(run.__globals__, windows_codex=MagicMock(), get_provider=MagicMock(return_value=provider)),
            patch("builtins.print") as output,
        ):
            asyncio.run(run({"vendor": "chatgpt", "test": True}))
            output.assert_called_with('MODELS=["demo"]')

    def test_demo(self):
        result = worker(vendor="fake", model="demo", task="hi")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("› click", result.stdout)
        self.assertIn("dry run", result.stdout.lower())

    def test_reject_remote_plaintext(self):
        result = worker(vendor="openai-compatible", url="http://example.invalid/v1", model="test", test=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HTTPS", result.stdout)

    def test_custom_endpoint(self):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, self.headers.get("Authorization"), payload["model"]))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b'data: {"choices":[{"delta":{"content":"OK"}}]}\n\ndata: [DONE]\n\n')

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                result = worker(
                    vendor="openai-compatible",
                    url=f"http://127.0.0.1:{server.server_port}/custom/v1/",
                    key="desktop-test-value",
                    model="demo-vision",
                    test=True,
                )
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(received, [("/custom/v1/chat/completions", "Bearer desktop-test-value", "demo-vision")])
        self.assertNotIn("desktop-test-value", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
