"""Synthetic tests for scripts/prepare_vendor_tree.py.

Builds a mini upstream repo and a two-patch stack where the second
patch only applies after the first (its context anchor is a function
the first patch adds, the same shape as a reviewed-domains patch
anchoring on a helper an earlier patch introduced). No network.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "prepare_vendor_tree.py"
spec = importlib.util.spec_from_file_location("prepare_vendor_tree", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

BASE_LOADER = '''import json


def _load_json(path, default=None):
    try:
        with open(path) as fh:
            return json.load(fh)
    except OSError:
        return default
'''

HELPER = '''

def load_dedupe_held(out_dir):
    return []
'''

LOADER = '''

def _load_reviewed_domains(root):
    return {}


def _reviewed_domain_for(reviewed, exam, bare, default):
    return reviewed.get(bare, default)
'''


def git(repo, *args):
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "Synthetic", "GIT_AUTHOR_EMAIL": "synthetic@example.invalid",
        "GIT_COMMITTER_NAME": "Synthetic", "GIT_COMMITTER_EMAIL": "synthetic@example.invalid",
    })
    out = subprocess.run(["git", "-C", str(repo), *args],
                         capture_output=True, text=True, env=env, timeout=60)
    if out.returncode != 0:
        raise AssertionError(f"git {args} failed: {out.stderr}")
    return out.stdout


class PrepareVendorTreeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="prepare-vendor-")
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        # Mini upstream at a pinned commit.
        self.upstream = base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        loader = self.upstream / "scripts" / "build_technical_export.py"
        loader.write_text(BASE_LOADER)
        git(self.upstream, "init", "-q")
        git(self.upstream, "add", "-A")
        git(self.upstream, "commit", "-q", "-m", "base")
        self.pin = git(self.upstream, "rev-parse", "HEAD").strip()
        # Skill checkout holding the synthetic patch stack.
        self.skill = base / "skill"
        patch_dir = self.skill / "patches" / "upstream"
        patch_dir.mkdir(parents=True)
        # Generate the two patches from a work clone so they are real
        # git diffs: p001 adds the helper, p002 anchors on it.
        work = base / "work"
        subprocess.run(["git", "clone", "-q", "--no-hardlinks",
                        str(self.upstream), str(work)],
                       check=True, capture_output=True, timeout=60)
        work_loader = work / "scripts" / "build_technical_export.py"
        work_loader.write_text(BASE_LOADER + HELPER)
        (patch_dir / "v1-p001-helper.patch").write_text(git(work, "diff"))
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "helper")
        work_loader.write_text(BASE_LOADER + HELPER + LOADER)
        (patch_dir / "v1-p002-loader.patch").write_text(git(work, "diff"))
        self.dest = base / "vendor-tree"

    def prepare(self, **kwargs):
        kwargs.setdefault("upstream_source", str(self.upstream))
        kwargs.setdefault("pin", self.pin)
        return tool.prepare(self.dest, self.skill, **kwargs)

    def test_stack_applies_in_name_order_and_loader_imports(self):
        summary = self.prepare()
        self.assertEqual(summary["head"], self.pin)
        self.assertEqual(summary["patches_applied"], 2)
        self.assertEqual(summary["patch_names"],
                         ["v1-p001-helper.patch", "v1-p002-loader.patch"])
        text = (self.dest / "scripts" / "build_technical_export.py").read_text()
        self.assertIn("def load_dedupe_held", text)
        self.assertIn("def _load_reviewed_domains", text)
        self.assertIn("def _reviewed_domain_for", text)

    def test_second_patch_alone_fails_on_pristine_pin(self):
        # The dependency shape: p002 anchors on load_dedupe_held,
        # which only p001 adds, so alone on the pin it cannot apply.
        pristine = Path(self.tmp.name) / "pristine"
        subprocess.run(["git", "clone", "-q", "--no-hardlinks",
                        str(self.upstream), str(pristine)],
                       check=True, capture_output=True, timeout=60)
        git(pristine, "checkout", "-q", "--detach", self.pin)
        patch = self.skill / "patches" / "upstream" / "v1-p002-loader.patch"
        out = subprocess.run(["git", "-C", str(pristine), "apply", "--check", str(patch)],
                             capture_output=True, text=True, timeout=60)
        self.assertNotEqual(out.returncode, 0)
        # In stack order the same patch applies cleanly.
        self.assertEqual(self.prepare()["patches_applied"], 2)

    def test_failing_patch_stops_loudly_and_names_it(self):
        broken = self.skill / "patches" / "upstream" / "v1-p003-broken.patch"
        broken.write_text(
            "diff --git a/scripts/build_technical_export.py b/scripts/build_technical_export.py\n"
            "--- a/scripts/build_technical_export.py\n"
            "+++ b/scripts/build_technical_export.py\n"
            "@@ -1,3 +1,4 @@\n"
            " import json\n"
            "+# synthetic\n"
            " \n"
            "-def _no_such_anchor():\n"
            "+def _still_no_such_anchor():\n"
        )
        with self.assertRaises(tool.PrepareError) as ctx:
            self.prepare()
        self.assertIn("v1-p003-broken.patch", str(ctx.exception))
        # The failed tree is left in place, never deleted.
        self.assertTrue(self.dest.is_dir())

    def test_refuses_to_overwrite_non_empty_destination(self):
        self.dest.mkdir(parents=True)
        (self.dest / "keep.txt").write_text("keep\n")
        with self.assertRaises(tool.PrepareError) as ctx:
            self.prepare()
        self.assertIn("refusing to overwrite", str(ctx.exception))
        self.assertEqual((self.dest / "keep.txt").read_text(), "keep\n")

    def test_wrong_pin_is_refused(self):
        with self.assertRaises(tool.PrepareError):
            self.prepare(pin="0" * 40)


if __name__ == "__main__":
    unittest.main()
