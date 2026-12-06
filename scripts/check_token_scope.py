#!/usr/bin/env python3
"""Check a proposed write against config/token_scopes.yaml (P28).

A worker token can write only worker paths. A supervisor token can
approve pushes and verify runs, but cannot write exam content.
The check refuses a write when the role may not write that path,
when the token secret name does not match the role, or when the
token is expired. Only secret names are used here, never values.

Exit 0 means the write is allowed. Exit 1 means it is refused.
Only paths and secret names are printed, never token values.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _parse_scalar(text):
    """One YAML scalar: int, bool, null, or a plain/quoted string."""
    text = text.strip()
    if text in ("null", "~", ""):
        return None
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("\"", "'"):
        return text[1:-1]
    try:
        return int(text)
    except ValueError:
        return text


def _parse_flow_list(text):
    """A flow list such as ["docs/", "scripts/"]."""
    text = text.strip()
    if not text.startswith("[") or not text.endswith("]"):
        raise ValueError("unsupported YAML value: %r" % text)
    inner = text[1:-1].strip()
    if not inner:
        return []
    return [_parse_scalar(part) for part in inner.split(",")]


def load_config(path):
    """Load token_scopes.yaml.

    A small strict parser for the subset of YAML this config uses:
    nested maps by two-space indent, scalar values, flow lists, and
    full-line comments. Anything else fails loudly instead of being
    misread. No third-party YAML library is needed.
    """
    text = Path(path).read_text(encoding="utf-8")
    root = {}
    stack = [(-1, root)]
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.strip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if indent % 2:
            raise ValueError(
                "config %s: odd indent on line %r" % (path, raw_line))
        line = raw_line.strip()
        if ":" not in line:
            raise ValueError(
                "config %s: no key on line %r" % (path, raw_line))
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if not stack:
            raise ValueError(
                "config %s: bad indent on line %r" % (path, raw_line))
        parent = stack[-1][1]
        if value == "":
            node = {}
            parent[key] = node
            stack.append((indent, node))
        elif value.startswith("["):
            parent[key] = _parse_flow_list(value)
        else:
            parent[key] = _parse_scalar(value)
    return root


def _under(path, prefix):
    """True when path is the prefix itself or lives under it."""
    path = path.strip().lstrip("/")
    prefix = prefix.strip().lstrip("/")
    return path == prefix.rstrip("/") or path.startswith(prefix)


def check(role, path, token, expired, config):
    """Check one proposed write. Returns a result dict.

    Refusal order: unknown role, token name mismatch, expired
    token, never-write path, path outside the role write paths.
    """
    tokens = (config or {}).get("tokens") or {}
    entry = tokens.get(role)
    if not isinstance(entry, dict):
        return {"role": role, "path": path, "token": token,
                "allowed": False, "reason": "unknown_role"}
    if token != entry.get("secret_name"):
        return {"role": role, "path": path, "token": token,
                "allowed": False, "reason": "token_name_mismatch"}
    if expired:
        return {"role": role, "path": path, "token": token,
                "allowed": False, "reason": "token_expired"}
    for denied in entry.get("never_write") or []:
        if _under(path, str(denied)):
            return {"role": role, "path": path, "token": token,
                    "allowed": False, "reason": "never_write_path",
                    "matched": str(denied)}
    for allowed in entry.get("write_paths") or []:
        if _under(path, str(allowed)):
            return {"role": role, "path": path, "token": token,
                    "allowed": True, "reason": "allowed",
                    "matched": str(allowed)}
    return {"role": role, "path": path, "token": token,
            "allowed": False, "reason": "path_not_allowed_for_role"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--role", required=True, choices=["worker", "supervisor"])
    ap.add_argument("--path", required=True,
                    help="proposed write path, repo relative")
    ap.add_argument("--token", required=True,
                    help="token secret NAME only, never the value")
    ap.add_argument("--expired", action="store_true",
                    help="the token is expired")
    ap.add_argument("--config", type=Path, default=None,
                    help="config/token_scopes.yaml (default: next to the skill)")
    args = ap.parse_args(argv)
    config_path = args.config
    if config_path is None:
        config_path = Path(__file__).resolve().parent.parent / "config" / "token_scopes.yaml"
    try:
        config = load_config(config_path)
    except (OSError, ValueError) as exc:
        print("ERROR: cannot load config %s: %s" % (config_path, exc),
              file=sys.stderr)
        return 1
    result = check(args.role, args.path, args.token, args.expired, config)
    print(json.dumps(result, indent=2))
    if result["allowed"]:
        print("PASS: write allowed for role %s" % args.role)
        return 0
    print("REFUSED: %s" % result["reason"], file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
