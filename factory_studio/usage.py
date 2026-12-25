"""Token usage as reported by the CLIs. Unknown stays unknown and is never shown as zero."""
from __future__ import annotations

import json
import math
import re

ACCESS = re.compile(r"(?i)not supported|does not exist|not found|no access|unauthori[sz]ed|forbidden|\b40[134]\b|log ?in|sign ?in|auth|expired|model")


def number(*values, integer=False):
    kinds = (int,) if integer else (int, float)
    return next((v for v in values if type(v) in kinds and 0 <= v < 1e15 and math.isfinite(v)), None)


def meter(provider, report):
    raw = report.get("usage") or report.get("usageMetadata") or {}
    raw = raw if isinstance(raw, dict) else {}
    pick = lambda *keys: number(*(raw.get(k) for k in keys), integer=True)  # noqa: E731
    given, made = pick("input_tokens", "promptTokenCount"), pick("output_tokens", "candidatesTokenCount")
    cached, written = pick("cached_input_tokens", "cache_read_input_tokens", "cachedContentTokenCount"), pick("cache_creation_input_tokens")
    if provider == "claude" and given is not None:
        given += (cached or 0) + (written or 0)
    total = pick("total_tokens", "totalTokenCount")
    if total is None and None not in (given, made):
        total = given + made
    model = report.get("model") or report.get("modelVersion")
    if not isinstance(model, str) or not re.fullmatch(r"(?:gpt-|o[1-9]|codex|claude-|gemini-)[a-zA-Z0-9._:-]{0,80}", model):
        model = None
    return dict(agent=provider, model=model, input=given, output=made, tokens=total, usd=number(report.get("total_cost_usd"), raw.get("cost_usd")))


def events(stdout):
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def codex_events(stdout):
    """(usage, final text) from `codex exec --json`."""
    turns, text, model = [], "", None
    for event in events(stdout):
        model = event.get("model") or model
        if event.get("type") == "turn.completed":
            turns.append(meter("codex", event))
        item = event.get("item")
        if isinstance(item, dict) and item.get("type") == "agent_message":
            text = item.get("text", "")
    summary = meter("codex", {"model": model})
    for key in ("input", "output", "tokens", "usd"):
        if turns and all(t[key] is not None for t in turns):
            summary[key] = sum(t[key] for t in turns)
    return summary, text


def codex_error(stdout, stderr=""):
    """The provider's own reason; empty when it gave none."""
    found = ""
    for event in events(stdout):
        if event.get("type") in ("error", "turn.failed"):
            error = event.get("error")
            text = event.get("message") or (error.get("message") if isinstance(error, dict) else error)
            found = text if isinstance(text, str) and text.strip() else found
    try:
        inner = json.loads(found)
        found = inner.get("detail") or (inner.get("error") or {}).get("message") or found
    except (ValueError, AttributeError):
        pass
    return " ".join(str(found or stderr).split())[:300]


def confirmed_model(row):
    """The model named by the provider itself, not the one that was asked for."""
    return row.get("model") if row else None


def money(steps):
    """Sum of prices the providers reported, and how many calls had one."""
    known = [s["usage"]["usd"] for s in steps if (s.get("usage") or {}).get("usd") is not None]
    return dict(amount=sum(known) if steps and len(known) == len(steps) else None, partial=sum(known) if known else None, known=len(known), count=len(steps))
