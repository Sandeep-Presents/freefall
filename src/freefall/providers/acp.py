"""ACP agent provider: plans through an agent that speaks the Agent Client Protocol.

`acp:<name>` runs a coding agent the user already installed and signed in to
(for example Claude Code through its ACP adapter, Gemini CLI, OpenCode, or
another agent from https://agentclientprotocol.com/registry) as Freefall's
planner, so people can plan with that agent's sign-in instead of an API key.
The user names the agent in the user config:

    [acp_agents]
    myagent = ["/absolute/path/to/agent", "<its ACP flag>"]

What Freefall does and does not do here (the same boundary as `chatgpt:`):

- The command must start with an absolute path that passes the checks the
  Codex CLI gets (`chatgpt.trusted_executable`). Freefall never installs or
  downloads it, and only the user config or --config can name it, never a
  ./freefall.toml from a cloned repo. It runs with a trimmed environment (no
  API keys) in an empty working folder.
- It never reads, copies or forwards the agent's credentials: the agent signs
  in by itself.
- ACP has no switch that turns an agent's own tools off, so Freefall enforces
  it as the client: it offers no file system and no terminal, passes no MCP
  servers, and stops the step (session/cancel, then ProviderError) as soon as
  the agent starts a tool call or sends any request. A permission request is
  answered with a reject option (or `cancelled`), anything else with "method
  not found".
- The agent writes its command lines as plain text. Every text chunk is
  yielded as it arrives, so they go through the same LineParser, safety gate
  and mode (dry-run, background, drive) as every other provider's.

ACP v1 has no system prompt, so the brain's system prompt leads the prompt.
Each `stream()` call is one new ACP session with one prompt: the brain sends
fresh context every turn. Afterwards the session is closed and then deleted,
as far as the agent supports `session/close` and `session/delete`, so the
agent's session list keeps no copy of the screenshot. One agent process is
shared per event loop and command line.
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Sequence

from .. import __version__
from . import chatgpt
from .base import Frame, Message, ProviderError, StreamTiming, ToolSpec

PROTOCOL_VERSION = 1
NAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
METHOD_NOT_FOUND = -32601
AUTH_REQUIRED = -32000  # ACP's error code for "sign in first"
MAX_COMMAND_ARGS = 32

# session/update kinds that mean the agent ran one of its own tools.
TOOL_UPDATES = {"tool_call", "tool_call_update"}
# Stop reasons that end a turn normally; the text so far is the answer.
STOP_OK = {"end_turn", "max_tokens", "max_turn_requests"}
REJECT_KINDS = ("reject_once", "reject_always")

PREAMBLE = (
    "You are planning for Freefall, which operates the user's computer. Reply with this turn's command lines "
    "only, as plain text, one command per line, in the grammar from the instructions below. Do not use any "
    "tool, do not read or write files and do not run commands: Freefall stops the step if you do. Every line "
    "goes through Freefall's safety gate before anything happens.\n\n"
)

CONFIG_HINT = (
    "Name the agent in your user config (~/.config/freefall/config.toml), for example "
    '[acp_agents] myagent = ["/absolute/path/to/agent", "<its ACP flag>"], then use --provider acp:myagent.'
)


# ------------------------------------------------------------------ finding the agent
def check_agents(value: Any) -> dict[str, list[str]]:
    """The [acp_agents] table: name -> command (a non-empty list of strings)."""
    if not isinstance(value, dict):
        raise ValueError(f"config 'acp_agents' must be a table, got {value!r}")
    out: dict[str, list[str]] = {}
    for name, command in value.items():
        if not isinstance(name, str) or not NAME_PATTERN.match(name):
            raise ValueError(f"config 'acp_agents' has an invalid agent name {name!r} (letters, digits, . _ -)")
        if (
            not isinstance(command, list)
            or not command
            or len(command) > MAX_COMMAND_ARGS
            or not all(isinstance(part, str) and part for part in command)
        ):
            raise ValueError(f"config 'acp_agents.{name}' must be a command: a list of non-empty strings")
        out[name] = list(command)
    return out


def resolve_agent(name: str, config: Any) -> tuple[list[str] | None, str | None]:
    """(argv, None) for a configured agent whose executable is trusted, else
    (None, why) in plain words. Looks only; never installs or runs anything.
    A name missing from the config is reported first, on every platform."""
    agents = getattr(config, "acp_agents", None) or {}
    command = agents.get(name) if isinstance(agents, dict) else None
    if not command:
        return None, f"no ACP agent named {name!r}. {CONFIG_HINT}"
    if chatgpt.ownership_issue():
        return None, (
            "Freefall cannot check file ownership on this platform, so it runs no ACP agent. Choose another provider."
        )
    exe = os.path.expanduser(command[0])
    if not os.path.isabs(exe):
        return None, f"the ACP agent {name!r} must start with the absolute path of its executable. {CONFIG_HINT}"
    trusted = chatgpt.trusted_executable(exe)
    if trusted is None:
        return None, (
            f"the ACP agent {name!r} is not a trusted executable: {exe} must exist, be executable, and be "
            "owned by you or root in a folder nobody else can write to"
        )
    return [trusted, *command[1:]], None


# ------------------------------------------------------------------ JSON-RPC client
_DONE = object()  # queued after the session/prompt answer, behind every update sent before it


class AcpClient:
    """JSON-RPC 2.0 client for one ACP agent process. Routes the agent's
    notifications and requests to the session they belong to."""

    def __init__(self, transport: chatgpt.Transport, label: str = "the ACP agent"):
        self.t = transport
        self.label = label
        self._next = 0
        self._pending: dict[Any, asyncio.Future] = {}
        self._sessions: dict[str, asyncio.Queue] = {}
        self._reader: asyncio.Task | None = None
        self.closed = False
        self.capabilities: dict[str, Any] = {}
        self.loop = asyncio.get_running_loop()

    def _tail(self) -> str:
        tail = self.t.stderr_tail()
        return f": {tail}" if tail else ""

    async def start(self) -> None:
        self._reader = asyncio.create_task(self._read_loop())
        result = await self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                # No file system and no terminal: the agent gets nothing to act with.
                "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                "clientInfo": {"name": "freefall", "title": "Freefall", "version": __version__},
            },
            timeout=30,
        )
        result = result if isinstance(result, dict) else {}
        version = result.get("protocolVersion")
        if type(version) is not int or version != PROTOCOL_VERSION:
            raise ProviderError(
                f"{self.label} speaks ACP version {version!r}, and Freefall speaks version {PROTOCOL_VERSION}"
            )
        caps = result.get("agentCapabilities")
        self.capabilities = caps if isinstance(caps, dict) else {}

    def accepts_images(self) -> bool:
        prompt = self.capabilities.get("promptCapabilities")
        return isinstance(prompt, dict) and prompt.get("image") is True

    def supports(self, session_method: str) -> bool:
        """True when the agent advertises sessionCapabilities.<method> ({} = yes)."""
        sessions = self.capabilities.get("sessionCapabilities")
        return isinstance(sessions, dict) and isinstance(sessions.get(session_method), dict)

    async def end_session(self, session_id: str) -> None:
        """Close the session, then delete it, as far as the agent supports
        either: the session held a screenshot, and is never used again."""
        for method in ("close", "delete"):
            if self.supports(method) and not self.closed:
                try:
                    await self.request(f"session/{method}", {"sessionId": session_id}, timeout=10)
                except ProviderError:
                    pass

    async def _read_loop(self) -> None:
        try:
            while (msg := await self.t.recv()) is not None:
                if isinstance(msg.get("method"), str):
                    params = msg.get("params")
                    sid = params.get("sessionId") if isinstance(params, dict) else None
                    q = self._sessions.get(sid) if isinstance(sid, str) else None
                    if q is not None:
                        q.put_nowait(msg)
                    elif "id" in msg:  # a request outside any session Freefall runs: refuse it
                        await self.reply(msg, error={"code": METHOD_NOT_FOUND, "message": "not supported by Freefall"})
                elif isinstance(msg.get("id"), (int, str)):
                    fut = self._pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        fut.set_result(msg)
        except ProviderError:
            pass
        finally:
            self.closed = True
            gone = ProviderError(f"{self.label} stopped{self._tail()}")
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(gone)
            self._pending.clear()
            for q in self._sessions.values():
                q.put_nowait(None)

    async def request(self, method: str, params: dict, timeout: float | None = 60) -> Any:
        if self.closed:
            raise ProviderError(f"{self.label} is not running")
        self._next += 1
        rid = self._next
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await self.t.send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
            msg = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError as exc:
            raise ProviderError(f"{self.label} did not answer {method} in {timeout:.0f} s") from exc
        finally:
            self._pending.pop(rid, None)
        if "error" in msg:
            err = msg["error"] if isinstance(msg["error"], dict) else {}
            if err.get("code") == AUTH_REQUIRED:
                raise ProviderError(f"{self.label} needs you to sign in: run it once in Terminal, sign in, then retry")
            raise ProviderError(f"{self.label} {method} failed: {str(err.get('message') or 'error')[:200]}")
        return msg.get("result")

    async def notify(self, method: str, params: dict) -> None:
        await self.t.send({"jsonrpc": "2.0", "method": method, "params": params})

    async def reply(self, request: dict, result: Any = None, error: dict | None = None) -> None:
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": request["id"]}
        body.update({"error": error} if error is not None else {"result": result})
        try:
            await self.t.send(body)
        except ProviderError:
            pass

    def subscribe(self, session_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._sessions[session_id] = q
        if self.closed:
            q.put_nowait(None)
        return q

    def unsubscribe(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    async def close(self) -> None:
        self.closed = True
        await self.t.close()
        if self._reader:
            self._reader.cancel()


# One agent process per command line, on the event loop that started it.
_CLIENTS: dict[tuple[str, ...], AcpClient] = {}
_LOCKS: dict[tuple[str, ...], tuple[asyncio.AbstractEventLoop, asyncio.Lock]] = {}
_ENDING: set[asyncio.Future] = set()  # session/close and session/delete still on their way


async def shared_client(
    argv: list[str],
    cwd: str | None,
    label: str = "the ACP agent",
    transport_factory: Callable[[list[str], str | None], chatgpt.Transport] | None = None,
) -> AcpClient:
    loop = asyncio.get_running_loop()
    key = tuple(argv)
    if key not in _LOCKS or _LOCKS[key][0] is not loop:
        _LOCKS[key] = (loop, asyncio.Lock())
    async with _LOCKS[key][1]:
        client = _CLIENTS.get(key)
        if client is not None and not client.closed and client.loop is loop:
            return client
        if transport_factory is not None:
            transport = transport_factory(argv, cwd)
        else:
            transport = chatgpt.ProcessTransport(argv, cwd, label=label)
        if hasattr(transport, "start"):
            await transport.start()
        client = AcpClient(transport, label)
        try:
            await client.start()
        except BaseException:
            await client.close()
            raise
        _CLIENTS[key] = client
        return client


async def close_all(wait_s: float = 2.0) -> None:
    """Stop every agent process this process started (tests, shutdown). Gives
    sessions that just ended up to `wait_s` to be closed and deleted first."""
    loop = asyncio.get_running_loop()
    ending = [f for f in _ENDING if not f.done() and f.get_loop() is loop]
    if ending:
        await asyncio.wait(ending, timeout=wait_s)
    for key, client in list(_CLIENTS.items()):
        _CLIENTS.pop(key, None)
        await client.close()
    _LOCKS.clear()


# ------------------------------------------------------------------------ provider
def build_prompt(messages: Sequence[Message], images: Sequence[Frame]) -> list[dict]:
    """ACP content blocks: the frames inline (never written to disk), then the
    instructions, then the request."""
    system = "\n\n".join(m.content for m in messages if m.role == "system" and m.content)
    convo = [m for m in messages if m.role != "system" and m.content]
    if len(convo) == 1:
        text = convo[0].content
    else:
        text = "\n\n".join(f"[{m.role}]\n{m.content}" for m in convo)
    blocks: list[dict] = [{"type": "image", "mimeType": f.mime, "data": f.b64()} for f in images]
    blocks.append({"type": "text", "text": PREAMBLE + system})
    blocks.append({"type": "text", "text": text or "Look at the screen and choose the next commands."})
    return blocks


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _quietly(task: asyncio.Future) -> None:
    if not task.cancelled():
        task.exception()


def _later(coro: Any, keep: set[asyncio.Future] | None = None) -> None:
    """Fire and forget, so stopping is never held up by the agent. `keep`
    holds the future until it is done (close_all waits for those)."""
    try:
        fut = asyncio.ensure_future(coro)
    except RuntimeError:
        coro.close()  # the event loop is already shutting down
        return
    fut.add_done_callback(_quietly)
    if keep is not None:
        keep.add(fut)
        fut.add_done_callback(keep.discard)


class AcpProvider:
    """Plans with an ACP agent the user installed and signed in to."""

    supports_images = True
    supports_audio_in = False
    coordinate_space = "pixels"

    def __init__(
        self,
        agent: str = "",
        *,
        argv: list[str] | None = None,
        problem: str | None = None,
        workdir: str | None = None,
        transport_factory: Callable[[list[str], str | None], chatgpt.Transport] | None = None,
        turn_timeout_s: float = 90.0,
    ):
        self.agent = agent
        self.name = f"acp:{agent}"
        self.label = f"the ACP agent {agent!r}" if agent else "the ACP agent"
        self._argv = argv
        self.problem = problem
        self.workdir = workdir or str(Path.home() / ".freefall" / "acp-workdir")
        self._factory = transport_factory
        self.turn_timeout_s = turn_timeout_s
        self.timing = StreamTiming()

    async def _client(self) -> AcpClient:
        if self._argv is None:
            raise ProviderError(self.problem or CONFIG_HINT)
        Path(self.workdir).mkdir(mode=0o700, parents=True, exist_ok=True)
        return await shared_client(self._argv, self.workdir, self.label, self._factory)

    async def warm(self) -> None:
        """Start the agent and run `initialize` now (no session, nothing sent
        about the screen), so the first request does not wait for it. A
        failure here changes nothing: the first request reports it."""
        await self._client()

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.timing = StreamTiming()
        client = await self._client()
        if images and not client.accepts_images():
            raise ProviderError(f"{self.label} does not accept images, and Freefall plans from screenshots")
        created = await client.request("session/new", {"cwd": self.workdir, "mcpServers": []})
        session_id = created.get("sessionId") if isinstance(created, dict) else None
        if not isinstance(session_id, str) or not session_id:
            raise ProviderError(f"{self.label} session/new returned no session id")
        queue = client.subscribe(session_id)
        prompt = asyncio.ensure_future(
            client.request(
                "session/prompt", {"sessionId": session_id, "prompt": build_prompt(messages, images)}, timeout=None
            )
        )
        prompt.add_done_callback(_quietly)  # a stopped step never reads its answer
        prompt.add_done_callback(lambda _: queue.put_nowait(_DONE))
        self.timing.mark_headers()
        finished = False
        try:
            # A deadline per read, not asyncio.timeout(): that would span the
            # yields below and could cancel the brain's own task.
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.turn_timeout_s
            while True:
                left = deadline - loop.time()
                if left <= 0:
                    raise TimeoutError
                msg = await asyncio.wait_for(queue.get(), left)
                if msg is None:
                    raise ProviderError(f"{self.label} stopped mid-turn{client._tail()}")
                if msg is _DONE:
                    finished = True
                    self._read_answer(prompt.result())
                    break
                method = msg.get("method")
                if "id" in msg:  # a request from the agent: permission, files, terminal...
                    await self._deny(client, msg)
                    raise ProviderError(
                        f"{self.label} asked for {method or 'something'}, which Freefall does not allow; "
                        "the step was stopped"
                    )
                if method != "session/update":
                    continue
                update = _dict(_dict(msg.get("params")).get("update"))
                kind = update.get("sessionUpdate")
                if kind in TOOL_UPDATES:
                    what = str(update.get("title") or update.get("kind") or "a tool")[:80]
                    raise ProviderError(
                        f"{self.label} started a tool ({what}), which Freefall does not allow; the step was stopped"
                    )
                if kind == "agent_message_chunk":
                    content = _dict(update.get("content"))
                    text = content.get("text")
                    if content.get("type") == "text" and isinstance(text, str) and text:
                        self.timing.mark_token()
                        yield text
        except TimeoutError as exc:
            raise ProviderError(f"the ACP turn took longer than {self.turn_timeout_s:.0f} s") from exc
        finally:
            client.unsubscribe(session_id)
            if not finished:
                # Stopped (Esc twice, a new utterance, an error): stop the agent too.
                prompt.cancel()
                if not client.closed:
                    _later(client.notify("session/cancel", {"sessionId": session_id}))
            _later(client.end_session(session_id), keep=_ENDING)
            self.timing.mark_done()

    def _read_answer(self, result: Any) -> None:
        result = _dict(result)
        usage = result.get("usage")
        if isinstance(usage, dict):
            for field, attr in (("inputTokens", "input_tokens"), ("outputTokens", "output_tokens")):
                value = usage.get(field)
                if type(value) is int:
                    setattr(self.timing, attr, value)
        reason = result.get("stopReason")
        if reason == "refusal":
            raise ProviderError(f"{self.label} refused this turn")
        if reason == "cancelled":
            raise ProviderError(f"{self.label} cancelled the turn")
        # end_turn, max_tokens, max_turn_requests, or a newer reason: the text so far stands.

    @staticmethod
    async def _deny(client: AcpClient, msg: dict) -> None:
        if msg.get("method") == "session/request_permission":
            options = _dict(msg.get("params")).get("options")
            options = options if isinstance(options, list) else []
            reject = next(
                (
                    o["optionId"]
                    for kind in REJECT_KINDS
                    for o in options
                    if isinstance(o, dict) and o.get("kind") == kind and isinstance(o.get("optionId"), str)
                ),
                None,
            )
            outcome = {"outcome": "selected", "optionId": reject} if reject else {"outcome": "cancelled"}
            await client.reply(msg, {"outcome": outcome})
        else:
            await client.reply(msg, error={"code": METHOD_NOT_FOUND, "message": "not supported by Freefall"})


def create(model: str, config: Any) -> AcpProvider:
    data_dir = Path(getattr(config, "data_dir", "") or Path.home() / ".freefall").expanduser()
    argv, problem = resolve_agent(model, config)
    return AcpProvider(model, argv=argv, problem=problem, workdir=str(data_dir / "acp-workdir"))
