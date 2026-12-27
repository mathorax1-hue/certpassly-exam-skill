"""Shared private-storage and policy helpers for automated exam building."""
from __future__ import annotations

import hashlib
import unicodedata
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from canonical_package import strict_loads

POLICY_HOLDS = {
    "300-740": "scope_not_cleared",
    "312-50V13": "offensive_scope_not_cleared",
    "CEH": "practical_and_safety_hold",
    "CY0-001": "scope_not_cleared",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compact(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def objhash(data) -> str:
    return sha(compact(data))


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular non-symlink file")
    return strict_loads(path.read_text(encoding="utf-8"))


def private_path(path) -> Path:
    path = Path(path)
    if path.is_symlink():
        raise ValueError("symlink output rejected")
    resolved = path.resolve()
    if resolved == ROOT or ROOT in resolved.parents:
        raise ValueError("private output must be outside the public builder")
    if any(p.casefold() in {"ready-exams", ".git", ".github"} for p in resolved.parts):
        raise ValueError("protected output location rejected")
    return resolved


def new_dir(path) -> Path:
    p = private_path(path)
    p.mkdir(parents=True, exist_ok=False, mode=0o700)
    os.chmod(p, 0o700)
    return p


def write(path, data) -> str:
    path = private_path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    blob = data if isinstance(data, bytes) else (
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(blob)
    if path.read_bytes() != blob:
        raise ValueError("artifact readback mismatch")
    return sha(blob)


def replace(path, data) -> str:
    """Atomically replace a private checkpoint created by this automation."""
    path = private_path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    blob = (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".checkpoint-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return sha(blob)


def ident(value) -> str:
    return re.sub(r"[\s_]+", "-", str(value or "").strip()).upper()


def policy_reason(*values) -> str | None:
    for value in values:
        s = str(value or "")
        if re.search(r"(?i)(?:^|[^a-z0-9])CKA(?:$|[^a-z0-9])|certified\s+kubernetes\s+administrator", s):
            return "cka_excluded"
        code = ident(s)
        for held, reason in POLICY_HOLDS.items():
            if code == held or code.startswith(held + "-ALT-"):
                return reason
        # Also catch vendor-prefixed and descriptive aliases without matching unrelated words.
        normalized = unicodedata.normalize("NFKC", s).upper()
        patterns = (
            (r"(?<![A-Z0-9])300[-_\s]?740(?![A-Z0-9])", "scope_not_cleared"),
            (r"(?<![A-Z0-9])312[-_\s]?50(?:[-_\s]?V?\d+)?(?![A-Z0-9])", "offensive_scope_not_cleared"),
            (r"(?<![A-Z0-9])CEH(?:[-_\s]?V?\d+)?(?![A-Z0-9])", "practical_and_safety_hold"),
            (r"CERTIFIED[-_\s]+ETHICAL[-_\s]+HACKER", "practical_and_safety_hold"),
            (r"(?<![A-Z0-9])CY0[-_\s]?001(?![A-Z0-9])", "scope_not_cleared"),
            (r"CERTIFIED[-_\s]+KUBERNETES[-_\s]+ADMINISTRATOR", "cka_excluded"),
        )
        for pattern, reason in patterns:
            if re.search(pattern, normalized):
                return reason
    return None


def safe_code(code) -> str:
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", code) or code in (".", ".."):
        raise ValueError("invalid exam code")
    return code


def child_env() -> dict:
    """Do not pass repository credentials or webhook secrets to child processes."""
    blocked = {"PAT", "TOKEN", "SECRET", "PASSWORD", "PRIVATE"}
    result = {}
    for k, v in os.environ.items():
        parts = set(k.upper().split("_"))
        if parts & blocked or "API_KEY" in k.upper() or k.upper().endswith("_TOKEN"):
            continue
        result[k] = v
    return result
