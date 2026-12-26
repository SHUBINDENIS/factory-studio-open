"""Small shared helpers: time, hashes, durable writes, redaction and tolerant JSON reading."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

SECRET = re.compile(r"(?i)(sk-[a-z0-9_-]{12,}|bearer\s+[a-z0-9._-]{12,}|(?:anthropic|openai|gh|github|aws)_[a-z0-9_]*\s*=\s*\S+)")
LIMIT = ("rate limit", "rate_limit", "too many requests", "http 429", "status 429", "error 429", "quota", "usage limit", "overloaded", "credit balance",
         "plan's limit", "лимит")  # The last two are Studio's own words in both languages.


class Blocked(RuntimeError):
    """A provider cannot be used now: no access, no sign-in or no quota."""


class ProviderTimeout(Blocked):
    """The provider did not answer in time; whether the call was billed is unknown."""


class ModelMismatch(RuntimeError):
    """Another model answered than the one that was requested."""


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def redact_secrets(text):
    return SECRET.sub("[REDACTED]", text) if text else text


def is_limit_message(text):
    return any(pattern in text.lower() for pattern in LIMIT)


def atomic_write_text(path: Path, content: str):
    """Write next to the target, flush to disk, then replace. Readers never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}")
    try:
        with open(temp, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def atomic_write_json(path: Path, data):
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def strip_json_fence(text):
    lines = text.strip().splitlines()
    fenced = len(lines) >= 3 and lines[0].startswith("```") and lines[-1].strip() == "```"
    return "\n".join(lines[1:-1]).strip() if fenced else text.strip()


def extract_json_object(text):
    """The first JSON object in a model reply, with or without prose around it."""
    cleaned = strip_json_fence(text)
    for candidate in (cleaned, cleaned[cleaned.find("{"):cleaned.rfind("}") + 1]):
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("no JSON object in the reply")


def unique_pairs(items):
    """json object_pairs_hook that refuses repeated keys instead of silently keeping the last one."""
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("repeated key")
        result[key] = value
    return result
