"""Paced reader with durable checkpoint (t183 Builder, Main spec).

One paced reader per shared credential. Reads are batched with pauses,
results are cached locally, and progress is checkpointed after every
batch so a stopped run resumes without refetching. HTTP 429 is a hard
stop: no retry, no tool switch, no delegation around it. The caller
resumes only when the owner explicitly says so, by calling again with
the same checkpoint; completed keys are never refetched.

Transport is injected: fetch(key) returns (status, payload_bytes).
This module makes no network calls itself.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path


class RateLimitStop(Exception):
    """Raised on HTTP 429. Hard stop, checkpoint already saved."""


class FetchFailure(Exception):
    """Raised on a non-200, non-429 status. Checkpoint saved."""


def _load_checkpoint(path: Path) -> dict:
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != 1:
            raise ValueError("checkpoint has unknown schema: %s" % path)
        return data
    return {"schema": 1, "done": {}, "calls": 0}


def _save_checkpoint(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n",
                   encoding="utf-8")
    tmp.replace(path)  # atomic on same filesystem


def paced_fetch(keys, fetch, checkpoint_path, cache_dir,
                batch_size=5, pause_seconds=5.0, sleep=time.sleep,
                max_calls=None):
    """Fetch every key once, in order, batched with pauses.

    Returns {key: payload_bytes}. Raises RateLimitStop on 429 and
    FetchFailure on other non-200; in both cases the checkpoint holds
    every completed key, so a later call with the same checkpoint
    resumes exactly where this one stopped.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    keys = list(keys)
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate keys are not allowed")
    checkpoint_path = Path(checkpoint_path)
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    state = _load_checkpoint(checkpoint_path)
    results = {}
    pending = []
    for key in keys:
        record = state["done"].get(key)
        if record is not None:
            payload = (cache_dir / record["file"]).read_bytes()
            if hashlib.sha256(payload).hexdigest() != record["sha256"]:
                raise ValueError("cache tamper detected for key %s" % key)
            results[key] = payload
        else:
            pending.append(key)
    for start in range(0, len(pending), batch_size):
        batch = pending[start:start + batch_size]
        for key in batch:
            if max_calls is not None and state["calls"] >= max_calls:
                _save_checkpoint(checkpoint_path, state)
                raise FetchFailure(
                    "call budget %d reached before key %s" % (max_calls, key))
            status, payload = fetch(key)
            state["calls"] += 1
            if status == 429:
                _save_checkpoint(checkpoint_path, state)
                raise RateLimitStop(
                    "HTTP 429 on key %s; hard stop, %d of %d done"
                    % (key, len(state["done"]), len(keys)))
            if status != 200:
                _save_checkpoint(checkpoint_path, state)
                raise FetchFailure(
                    "HTTP %s on key %s; stopped, checkpoint saved"
                    % (status, key))
            name = hashlib.sha256(key.encode("utf-8")).hexdigest() + ".bin"
            (cache_dir / name).write_bytes(payload)
            state["done"][key] = {
                "file": name,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
            results[key] = payload
        _save_checkpoint(checkpoint_path, state)
        if start + batch_size < len(pending) and pause_seconds > 0:
            sleep(pause_seconds)
    return results
