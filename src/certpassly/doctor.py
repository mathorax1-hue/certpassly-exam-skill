"""Environment readiness check. Missing optional tools never look like passing requirements."""
from __future__ import annotations

import shutil
import sys

TOOLS = {
    "git": "Required for GitHub source versioning",
    "uv": "Recommended for locked dependency installation",
    "docker": "Recommended for reproducible environments",
    "gh": "Optional GitHub Actions CLI control",
    "pdftoppm": "PDF page rendering (Poppler)",
    "pdfinfo": "PDF metadata (Poppler)",
    "tesseract": "OCR fallback for image-only sources",
    "node": "Browser and UI test tooling",
}

# Required Python packages (ORDER-017 T1). jsonschema is required, not
# optional: without it the type schema check silently degrades to a
# per-question hold (the owner-corrections rows are not applied and
# the OCR hold stays), so a missing jsonschema is a loud failure.
REQUIRED_PACKAGES = {
    "jsonschema": "Required for type schema validation (validate_question_v2, schema_errors_for_question)",
}


def _package_status(name: str) -> dict:
    try:
        __import__(name)
    except ImportError:
        return {"installed": False, "version": "", "ready": False,
                "use": REQUIRED_PACKAGES[name]}
    try:
        from importlib.metadata import version as _pkg_version
        version = _pkg_version(name)
    except Exception:
        version = ""
    return {"installed": True, "version": version, "ready": True,
            "use": REQUIRED_PACKAGES[name]}


def inspect() -> dict:
    return {"python": {"version": sys.version.split()[0], "ready": sys.version_info >= (3, 11)},
            "packages": {name: _package_status(name) for name in REQUIRED_PACKAGES},
            "tools": {name: {"installed": bool(shutil.which(name)), "path": shutil.which(name),
                             "use": description} for name, description in TOOLS.items()}}
