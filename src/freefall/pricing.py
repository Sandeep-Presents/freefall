"""Local list-price estimates, not provider invoices."""

from __future__ import annotations

import json
from importlib.resources import files
from urllib.parse import urlsplit

from .config import _is_loopback

PRICES: dict[str, dict[str, float]] = {
    model: row["usd_per_million_tokens"]
    for model, row in json.loads(files("freefall").joinpath("prices.json").read_text(encoding="utf-8")).items()
}


def planner_cost_usd(spec: str, inputs: int | None, outputs: int | None, *, base_url: str = "") -> float | None:
    """Estimate a text/image planner turn only when aggregate counts suffice."""
    vendor, _, model = spec.partition(":")
    if vendor in {"fake", "chatgpt", "codex"}:
        return 0.0
    if vendor in {"ollama", "lmstudio", "vllm"} and not model.endswith(("-cloud", ":cloud")):
        try:
            if _is_loopback(urlsplit(base_url).hostname):
                return 0.0
        except ValueError:
            return None
    # A proxy can serve the same model name at a different price.
    if (vendor, model) not in {
        ("openai", "gpt-6-luna"),
        ("gemini", "gemini-3.5-flash-lite"),
        ("gemini", "gemini-3.1-flash-lite"),
    }:
        return None
    if type(inputs) is not int or type(outputs) is not int or inputs < 0 or outputs < 0:
        return None
    price = PRICES[model]
    if price["in_text"] != price["in_image"]:
        return None
    return round((inputs * price["in_text"] + outputs * price["out_text"]) / 1e6, 9)
