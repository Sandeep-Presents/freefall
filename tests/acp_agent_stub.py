"""A stand-in for an ACP agent, for tests only. No model, no network.

Speaks the Agent Client Protocol over stdio (JSON-RPC 2.0, one JSON object
per line): initialize, session/new, session/prompt, session/cancel,
session/close and session/delete. It plans "open a new Safari tab" by writing command lines as
agent text, in chunks that split lines in odd places.

Environment:
  ACP_STUB_LOG   JSONL file: argv, environment names and every message received
  ACP_STUB_MODE  lines (default) | tool | permission | fs | refusal | exit | hang |
                 no-image | auth | old-protocol
"""

import json
import os
import sys

MODE = os.environ.get("ACP_STUB_MODE", "lines")
LOG = os.environ.get("ACP_STUB_LOG")
CHUNKS = ["press cm", "d+t\ndone ", '"opened a new Safari tab"', "\n"]


def log(entry: dict) -> None:
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def out(msg: dict) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **msg}) + "\n")
    sys.stdout.flush()


def read() -> dict | None:
    line = sys.stdin.readline()
    if not line:
        return None
    msg = json.loads(line)
    log({"in": msg})
    return msg


def update(sid: str, body: dict) -> None:
    out({"method": "session/update", "params": {"sessionId": sid, "update": body}})


def text(sid: str, chunk: str) -> None:
    update(sid, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": chunk}})


def wait_for_cancel(sid: str, rid) -> None:
    """Hold the prompt until the client cancels it, then end it as ACP says."""
    while (msg := read()) is not None:
        if msg.get("method") == "session/cancel":
            out({"id": rid, "result": {"stopReason": "cancelled"}})
            return


def prompt(sid: str, rid) -> None:
    update(sid, {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "thinking"}})
    update(sid, {"sessionUpdate": "plan", "entries": []})
    if MODE == "tool":
        text(sid, "press cmd+t\n")
        update(sid, {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "Run ls", "kind": "execute"})
        wait_for_cancel(sid, rid)
        return
    if MODE in ("permission", "fs"):
        if MODE == "permission":
            request = {
                "method": "session/request_permission",
                "params": {
                    "sessionId": sid,
                    "toolCall": {"toolCallId": "t1", "title": "Run rm"},
                    "options": [
                        {"optionId": "yes", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "no", "name": "Reject", "kind": "reject_once"},
                    ],
                },
            }
        else:
            request = {"method": "fs/read_text_file", "params": {"sessionId": sid, "path": "/etc/hosts"}}
        out({"id": "agent-1", **request})
        while (msg := read()) is not None:
            if msg.get("id") == "agent-1" and "method" not in msg:
                break
        wait_for_cancel(sid, rid)
        return
    if MODE == "hang":
        wait_for_cancel(sid, rid)
        return
    if MODE == "exit":
        text(sid, "press cmd+t\n")
        sys.exit(3)
    if MODE == "refusal":
        out({"id": rid, "result": {"stopReason": "refusal"}})
        return
    for chunk in CHUNKS:
        text(sid, chunk)
    out({"id": rid, "result": {"stopReason": "end_turn", "usage": {"inputTokens": 900, "outputTokens": 20}}})


def main() -> int:
    log({"argv": sys.argv[1:], "env": sorted(os.environ), "cwd": os.getcwd()})
    sessions = 0
    while (msg := read()) is not None:
        method, rid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if method == "initialize":
            out(
                {
                    "id": rid,
                    "result": {
                        "protocolVersion": 2 if MODE == "old-protocol" else 1,
                        "agentCapabilities": {
                            "loadSession": False,
                            "promptCapabilities": {"image": MODE != "no-image", "embeddedContext": False},
                            "sessionCapabilities": {"close": {}, "delete": {}},
                        },
                        "authMethods": [],
                    },
                }
            )
        elif method == "session/new":
            if MODE == "auth":
                out({"id": rid, "error": {"code": -32000, "message": "Authentication required"}})
                continue
            sessions += 1
            out({"id": rid, "result": {"sessionId": f"s{sessions}"}})
        elif method == "session/prompt":
            prompt(params["sessionId"], rid)
        elif method in ("session/close", "session/delete"):
            out({"id": rid, "result": {}})
        elif method == "session/cancel":
            pass  # a notification: nothing is running
        elif rid is not None:
            out({"id": rid, "error": {"code": -32601, "message": f"stub: {method} not supported"}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
