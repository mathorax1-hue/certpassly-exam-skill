#!/usr/bin/env python3
"""Prepare a patched vendor tree from the pinned upstream.

Clones or fetches the pinned upstream revision into a destination
that must not already hold anything, verifies HEAD equals the pin,
then applies every patch in <skill-checkout>/patches/upstream/ in
name order with plain `git apply`, stopping loudly at the first
patch that fails. Finally verifies the reviewed-domain loader
functions are importable from scripts/build_technical_export.py.

Patches are a stack: some patches only apply after earlier patches
have landed (for example a patch whose context anchor is a function
an earlier patch added). Applying one such patch alone to the
pristine pin fails by design; the stack in name order is the
supported route. This script never deletes anything: a refused or
failed destination is left in place for inspection.

Usage:
  python3 scripts/prepare_vendor_tree.py DEST
      [--skill-checkout DIR] [--upstream-source PATH]
      [--upstream-url URL] [--pin SHA]

Exit 0 only when the tree is prepared and the loader imports.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

PIN = "c8d4400598c225c6a32f029f28ca24429649edd6"
DEFAULT_UPSTREAM_URL = "https://github.com/msaqlainhaneef1/certpassly-exam-pipeline.git"
LOADER_FUNCTIONS = ("_load_reviewed_domains", "_reviewed_domain_for")


class PrepareError(RuntimeError):
    """Preparation cannot proceed or a step failed."""


def _git(args, cwd=None):
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", *args],
        cwd=cwd, capture_output=True, text=True, env=env, timeout=600,
    )


def _run_git(args, what, cwd=None):
    out = _git(args, cwd=cwd)
    if out.returncode != 0:
        raise PrepareError(
            f"{what} failed (exit {out.returncode}): {out.stderr.strip() or out.stdout.strip()}"
        )
    return out


def _check_destination(dest):
    if dest.exists():
        if not dest.is_dir():
            raise PrepareError(f"destination exists and is not a directory: {dest}")
        if any(dest.iterdir()):
            raise PrepareError(
                f"refusing to overwrite existing non-empty destination: {dest}"
            )


def _fetch_pinned(dest, pin, upstream_source, upstream_url):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if upstream_source:
        source = Path(upstream_source)
        if source.is_dir():
            _run_git(
                ["clone", "-q", "--no-hardlinks", str(source), str(dest)],
                f"clone of local upstream source {source}",
            )
            _run_git(
                ["-C", str(dest), "checkout", "-q", "--detach", pin],
                f"checkout of pinned revision {pin}",
            )
            return
        origin = str(upstream_source)
    else:
        origin = upstream_url
    dest.mkdir(parents=True, exist_ok=True)
    _run_git(["init", "-q", str(dest)], f"git init {dest}")
    _run_git(["-C", str(dest), "remote", "add", "origin", origin],
             "git remote add origin")
    _run_git(["-C", str(dest), "fetch", "-q", "--depth", "1", "origin", pin],
             f"fetch of pinned revision {pin} from {origin}")
    _run_git(["-C", str(dest), "checkout", "-q", "--detach", "FETCH_HEAD"],
             "checkout of FETCH_HEAD")


def _verify_head(dest, pin):
    out = _run_git(["-C", str(dest), "rev-parse", "HEAD"], "git rev-parse HEAD")
    head = out.stdout.strip()
    if head != pin:
        raise PrepareError(f"prepared tree HEAD is {head}, not the pin {pin}")
    return head


def _apply_patches(dest, skill_checkout):
    patch_dir = Path(skill_checkout) / "patches" / "upstream"
    if not patch_dir.is_dir():
        raise PrepareError(f"no patch directory at {patch_dir}")
    patches = sorted(patch_dir.glob("*.patch"), key=lambda p: p.name)
    if not patches:
        raise PrepareError(f"no patches found in {patch_dir}")
    for patch in patches:
        out = _git(["-C", str(dest), "apply", str(patch.resolve())])
        if out.returncode != 0:
            raise PrepareError(
                f"patch failed to apply: {patch.name} "
                f"(exit {out.returncode}): {out.stderr.strip() or out.stdout.strip()}"
            )
    return [p.name for p in patches]


def _verify_loader(dest):
    script = dest / "scripts" / "build_technical_export.py"
    if not script.is_file():
        raise PrepareError(f"no vendor loader script at {script}")
    scripts_dir = str(script.parent)
    sys.path.insert(0, scripts_dir)
    try:
        spec = importlib.util.spec_from_file_location(
            "prepared_build_technical_export", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:  # import failure is a preparation failure
        raise PrepareError(f"vendor loader does not import: {exc}") from exc
    finally:
        if scripts_dir in sys.path:
            sys.path.remove(scripts_dir)
    missing = [name for name in LOADER_FUNCTIONS
               if not callable(getattr(module, name, None))]
    if missing:
        raise PrepareError(
            f"vendor loader is missing functions: {', '.join(missing)}")
    return list(LOADER_FUNCTIONS)


def prepare(dest, skill_checkout, upstream_source=None,
            upstream_url=DEFAULT_UPSTREAM_URL, pin=PIN):
    """Prepare the vendor tree. Returns a summary dict.

    Raises PrepareError on any failure; the destination is never
    deleted, so a failed tree stays available for inspection.
    """
    dest = Path(dest)
    skill_checkout = Path(skill_checkout)
    _check_destination(dest)
    if not (skill_checkout / "patches" / "upstream").is_dir():
        raise PrepareError(
            f"skill checkout has no patches/upstream directory: {skill_checkout}")
    _fetch_pinned(dest, pin, upstream_source, upstream_url)
    head = _verify_head(dest, pin)
    applied = _apply_patches(dest, skill_checkout)
    loader = _verify_loader(dest)
    return {
        "destination": str(dest),
        "pin": pin,
        "head": head,
        "patches_applied": len(applied),
        "patch_names": applied,
        "loader_functions": loader,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dest", help="destination directory (must be new or empty)")
    parser.add_argument(
        "--skill-checkout",
        default=str(Path(__file__).resolve().parents[1]),
        help="skill checkout holding patches/upstream (default: this script's repo)")
    parser.add_argument(
        "--upstream-source", default=None,
        help="local upstream checkout/path to clone from instead of the network")
    parser.add_argument("--upstream-url", default=DEFAULT_UPSTREAM_URL,
                        help="upstream URL to fetch the pin from")
    parser.add_argument("--pin", default=PIN,
                        help="pinned upstream revision (full SHA)")
    args = parser.parse_args(argv)
    try:
        summary = prepare(
            args.dest, args.skill_checkout,
            upstream_source=args.upstream_source,
            upstream_url=args.upstream_url, pin=args.pin)
    except PrepareError as exc:
        print(f"FAIL prepare vendor tree: {exc}", file=sys.stderr)
        return 1
    print(f"Prepared vendor tree at {summary['destination']}")
    print(f"Pin verified: HEAD {summary['head']}")
    print(f"Patches applied in name order: {summary['patches_applied']}, 0 failures")
    print(f"Loader importable: {', '.join(summary['loader_functions'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
