"""Single-task desktop worker. Only the parent UI supplies configuration, over stdin."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from freefall.config import Config
from freefall.providers import chatgpt, get_provider
from freefall.providers.base import Message
from freefall.server import Hub, listen

ROOT = Path(sys.executable).parents[2]
LOCAL = Path(os.environ["LOCALAPPDATA"]) / "FreefallDesk"


def windows_codex() -> None:
    """Bind the provider to the signed npm CLI only inside this short-lived worker."""
    path = (
        Path(os.environ["APPDATA"])
        / r"npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\bin\codex.exe"
    )
    if not path.is_file():
        raise RuntimeError("Windows x64 Codex CLI not found under npm")
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = {
        k: os.environ[k]
        for k in (
            "APPDATA",
            "LOCALAPPDATA",
            "USERPROFILE",
            "SYSTEMROOT",
            "TEMP",
            "TMP",
            "CODEX_HOME",
            "HTTPS_PROXY",
            "HTTP_PROXY",
            "NO_PROXY",
        )
        if k in os.environ
    }
    env["PATH"] = os.pathsep.join([str(system), str(path.parent)])
    check = r"""$s=Get-AuthenticodeSignature -LiteralPath $env:CHECK_FILE
if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notlike 'CN="OpenAI OpCo, LLC",*') {exit 1}"""
    result = subprocess.run(
        [system / r"WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-NonInteractive", "-Command", check],
        env=dict(env, CHECK_FILE=str(path)),
        capture_output=True,
        timeout=25,
    )
    if result.returncode:
        raise RuntimeError("Codex OpenAI signature validation failed")
    chatgpt.child_env = lambda *args, **kw: env.copy()
    chatgpt.find_codex = lambda config: str(path)


class PreviewSocket:
    """Surface the planned lines on the way to the native dry-run client."""

    def __init__(self, socket):
        self.socket = socket

    def __getattr__(self, name):
        return getattr(self.socket, name)

    def __aiter__(self):
        return self.socket.__aiter__()

    async def send(self, raw):
        packet = json.loads(raw)
        if packet.get("type") == "computer.commands":
            for cmd in packet["data"]["cmds"]:
                line = cmd.get("line", "")
                if not line.startswith("say "):
                    print("› " + line, flush=True)
        await self.socket.send(raw)


async def run(data: dict) -> None:
    zh = data.get("zh", False)
    vendor, model, url, key = [data.get(k, "").strip() for k in ("vendor", "model", "url", "key")]
    cfg = Config(provider=vendor + ":" + model, decider="local", data_dir=str(LOCAL), log_sessions=False)
    for name in list(os.environ):
        if name.startswith("FREEFALL_") or any(name in a for a in cfg.key_envs.values()):
            os.environ.pop(name)
    if vendor == "chatgpt":
        windows_codex()
        cli = get_provider(cfg.provider, cfg)
        client = await cli._client()
        if client.account.get("type") not in ("chatgpt", "chatgptAuthTokens"):
            raise RuntimeError("Sign in to Codex with ChatGPT")
        print("已连接 Codex · 当前账户授权有效" if zh else "Codex connected via ChatGPT", flush=True)
        if data.get("test"):
            models = await client.request("model/list", {"limit": 100})
            print("MODELS=" + json.dumps([m["model"] for m in models["data"] if not m.get("hidden")]))
            return
    elif vendor != "fake":
        u = urlsplit(url)
        if (
            not u.hostname
            or u.username is not None
            or u.query
            or u.fragment
            or "\\" in url
            or not (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")))
        ):
            raise ValueError(
                "请使用 HTTPS 或本机 HTTP 地址，勿附带密钥或查询参数"
                if zh
                else "Use HTTPS or loopback HTTP without credentials or query strings"
            )
        if not model:
            raise ValueError("请填写模型 ID" if zh else "Enter a model ID")
        cfg.base_urls[vendor] = url.rstrip("/")
        cfg.base_url(vendor)
        if key:
            os.environ[cfg.key_envs[vendor][0]] = key
        if data.get("test"):
            provider = get_provider(cfg.provider, cfg)
            chunks = [x async for x in provider.stream([Message("user", "Reply OK")], max_tokens=32)]
            if not "".join(chunks).strip():
                raise RuntimeError("模型未返回文本，请检查模型 ID" if zh else "No text response. Check the model ID.")
            print("连接成功 · 模型已回复" if zh else "Model replied")
            return
    hub = Hub(cfg)
    claimed = False

    async def accept(socket):
        nonlocal claimed
        if claimed:
            await socket.close(1008, "Single session only")
            return
        claimed = True
        await hub.websocket(PreviewSocket(socket))

    async with listen(accept, "127.0.0.1", 0, max_size=8 << 20, origins=[None]) as server:
        port = server.sockets[0].getsockname()[1]
        args = [
            str(ROOT / "bin" / "freefall-windows.exe"),
            "--brain",
            f"ws://127.0.0.1:{port}/v1/session",
            "--seconds",
            "120",
            "--mode",
            "dry-run",
            "--text",
            data.get("task") or "hi",
        ]
        if vendor == "fake":
            args.append("--fake")
        elif data.get("app"):
            args.extend(["--private", data["app"]])
        print("正在处理任务…" if zh else "Planning…", flush=True)
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={k: v for k, v in os.environ.items() if k not in sum(cfg.key_envs.values(), [])},
        )
        async for line in proc.stdout:
            s = line.decode("utf-8", "replace").strip()
            if s.startswith(("Freefall is sharing", "session ")):
                continue
            if key:
                s = s.replace(key, "***")
            if " ok=true" in s:
                continue
            print(s.removeprefix("say: "), flush=True)
        if await proc.wait():
            raise RuntimeError(
                "任务未完成，请检查模型和目标窗口" if zh else "Task failed. Check the model and target window."
            )


async def main(data: dict) -> None:
    try:
        await asyncio.wait_for(run(data), 160)
    finally:
        await chatgpt.close_all()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    data = json.loads(sys.stdin.buffer.readline().decode("utf-8-sig"))
    try:
        asyncio.run(main(data))
    except Exception as e:
        error = str(e) or type(e).__name__
        if data.get("key"):
            error = error.replace(data["key"], "***")
        print(("错误 · " if data.get("zh") else "Error · ") + error[:500])
        sys.exit(1)
