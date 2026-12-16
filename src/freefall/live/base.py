"""Shared types for always-on live sessions.

A live backend is one persistent realtime session with a multimodal model:
mic audio and screen frames go in continuously, and events come out (user and
agent transcripts, agent audio, function calls, barge-in, usage). The
`LiveAgent` (agent.py) turns function calls into Freefall line commands.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Protocol, Sequence

from ..pricing import PRICES as PRICES
from ..types import Frame, ToolSpec

DECISIONS_PER_M_INPUT = 0.10  # OpenAI Decisions API, output free
STT_PER_MIN = {"gpt-4o-mini-transcribe": 0.003, "gpt-4o-transcribe": 0.006}


@dataclass
class Usage:
    """Token counts by modality, summed over a session."""

    in_text: int = 0
    in_audio: int = 0
    in_image: int = 0
    out_text: int = 0
    out_audio: int = 0

    def add(self, other: "Usage") -> None:
        for k in self.__dataclass_fields__:
            setattr(self, k, getattr(self, k) + getattr(other, k))

    def cost(self, model: str) -> float:
        p = PRICES.get(model)
        if p is None:
            return 0.0
        return sum(getattr(self, k) * p[k] for k in p) / 1e6

    def total(self) -> int:
        return sum(getattr(self, k) for k in self.__dataclass_fields__)


@dataclass
class LiveEvent:
    """One thing that happened in the live session.

    kind: transcript_in | transcript_out | audio_out | tool_call | tool_cancel |
          interrupted | activity | turn_complete | usage | error | closed
    """

    kind: str
    text: str = ""
    final: bool = False
    call_id: str = ""
    name: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    audio: bytes = b""
    active: bool = False
    usage: Usage | None = None


class LiveBackend(Protocol):
    name: str  # "gemini-live:gemini-4-live"
    model: str
    max_fps: float  # frames per second the provider accepts
    audio_rate: int  # PCM16 sample rate the provider wants (we resample if needed)
    prefers_crops: bool  # each image is a separate, costly item: send changed regions

    async def connect(self, system: str, tools: Sequence[ToolSpec]) -> None: ...
    async def send_audio(self, pcm: bytes, rate: int) -> None: ...
    async def send_frame(self, frame: Frame, note: str = "") -> bool: ...
    async def send_text(self, text: str) -> None: ...
    async def send_tool_result(self, call_id: str, name: str, result: dict) -> None: ...
    def events(self) -> AsyncIterator[LiveEvent]: ...
    async def close(self) -> None: ...


def resample_pcm16(pcm: bytes, src: int, dst: int) -> bytes:
    """Linear resample of mono PCM16LE. Cheap and good enough for speech."""
    if src == dst or not pcm:
        return pcm
    import array

    a = array.array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    n = len(a)
    m = max(1, int(n * dst / src))
    out = array.array("h", bytes(2 * m))
    ratio = src / dst
    for i in range(m):
        x = i * ratio
        j = int(x)
        f = x - j
        s0 = a[j] if j < n else a[-1]
        s1 = a[j + 1] if j + 1 < n else s0
        out[i] = int(s0 + (s1 - s0) * f)
    return out.tobytes()
