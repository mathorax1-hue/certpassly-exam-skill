#!/usr/bin/env python3
"""Check a site v2 question file against the live site schemas.

The main schema is the live 04ff67b84 question.schema.json, resolved
through scripts/site_schema.py (resolve_04ff_schema). When the 04ff
file is absent the check FAILS with the missing-file message. It never
passes silently and never falls back to the patched pin schema.
The 29 type files live under
vendor/certpassly-exam-pipeline/reference/site-format/v2/types/.

Validation is standard library only (no jsonschema dependency, so the
check runs in plain CI). The small validator in this file supports the
keywords the site schemas use: $ref (local #/$defs/...), type, enum,
const, required, properties, additionalProperties, items, minItems,
maxItems, minLength, maxLength, minProperties, pattern, minimum,
maximum, anyOf and oneOf.

Failure output lists question ids only, never question text.

Usage:
  python scripts/verify_site_schemas.py --site-file <file.json>
      [--schema <04ff question.schema.json>] [--types-dir <dir>]
      [--allowed-link-host <host>] [--output <report.json>]
Exit codes: 0 pass, 1 fail, 2 usage error.

Link-domain check (ORDER-014 G5): the 04ff site rejects the whole
file when answer.references holds a host that is not on
SITE_FORMAT_LINK_DOMAINS (EXAM-008). The main schema allows any
https URL in answer.references, so this check runs beside the
schema check. By default only certpassly.com hosts are allowed,
matching count_external_references in the vendored exporter. Pass
--allowed-link-host once per extra host to allow more. Official
vendor links belong in the references sidecar built by
scripts/build_references_sidecar.py, not in the v2 file. A failure
names the question key and the host only, never the full URL and
never question text.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent
DEFAULT_TYPES_DIR = (SKILL_ROOT / "vendor" / "certpassly-exam-pipeline"
                     / "reference" / "site-format" / "v2" / "types")

# Fallback copy of the documented 04ff main schema hash. When
# scripts/site_schema.py exists its constant is used instead.
_FALLBACK_SHA256_04FF = (
    "a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d")


def _load_site_schema_module():
    """Load scripts/site_schema.py when it exists, else None.

    site_schema.py is written by a parallel ORDER-009 agent. Until it
    lands, the resolver below raises SiteSchemaMissing, so the check
    fails closed instead of passing silently.
    """
    path = HERE / "site_schema.py"
    if not path.is_file():
        return None
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    try:
        import site_schema
        return site_schema
    except ImportError:
        spec = importlib.util.spec_from_file_location(
            "certpassly_site_schema", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


_SITE_SCHEMA = _load_site_schema_module()

if _SITE_SCHEMA is not None:
    SiteSchemaMissing = _SITE_SCHEMA.SiteSchemaMissing
    SITE_MAIN_SCHEMA_SHA256_04FF = _SITE_SCHEMA.SITE_MAIN_SCHEMA_SHA256_04FF
    _resolve_04ff_schema = _SITE_SCHEMA.resolve_04ff_schema
else:
    class SiteSchemaMissing(Exception):
        """The live 04ff main schema file cannot be found."""

    SITE_MAIN_SCHEMA_SHA256_04FF = _FALLBACK_SHA256_04FF

    def _resolve_04ff_schema(explicit=None):
        if explicit is not None:
            path = Path(explicit)
            if path.is_file():
                return path
            raise SiteSchemaMissing(
                "explicit schema file not found: %s" % path)
        raise SiteSchemaMissing(
            "scripts/site_schema.py is not installed, so the live 04ff "
            "main schema cannot be resolved; the check fails instead of "
            "falling back to the patched pin schema")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Small JSON Schema validator (standard library only).
# Errors name a path and a constraint, never an instance value, so no
# question text can leak into a failure list.
# ---------------------------------------------------------------------------

_JSON_TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "object": dict,
    "array": list,
    "null": type(None),
}


def _type_ok(instance, name: str) -> bool:
    if name == "integer":
        return isinstance(instance, int) and not isinstance(instance, bool)
    if name == "number":
        return (isinstance(instance, (int, float))
                and not isinstance(instance, bool))
    return isinstance(instance, _JSON_TYPES[name])


def _resolve_ref(ref: str, root: dict):
    """Resolve a local #/$defs/<name> reference, else None."""
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return None
    node: object = root
    for part in ref[2:].split("/"):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, dict) else None


def _validate(instance, schema, root, path, errors):
    """Append one error per violated constraint to errors."""
    if not isinstance(schema, dict):
        return
    if "$ref" in schema:
        target = _resolve_ref(schema["$ref"], root)
        if target is None:
            errors.append("%s: unknown schema reference %s"
                          % (path, schema["$ref"]))
        else:
            _validate(instance, target, root, path, errors)
    if "anyOf" in schema:
        for sub in schema["anyOf"] or []:
            trial: list[str] = []
            _validate(instance, sub, root, path, trial)
            if not trial:
                break
        else:
            errors.append("%s: does not match any allowed shape" % path)
    if "oneOf" in schema:
        matched = 0
        for sub in schema["oneOf"] or []:
            trial = []
            _validate(instance, sub, root, path, trial)
            if not trial:
                matched += 1
        if matched != 1:
            errors.append("%s: must match exactly one shape, matched %d"
                          % (path, matched))
    if "type" in schema:
        names = schema["type"]
        if isinstance(names, str):
            names = [names]
        if not any(isinstance(n, str) and _type_ok(instance, n)
                   for n in names):
            errors.append("%s: expected type %s"
                          % (path, schema["type"]))
            return
    if "enum" in schema and instance not in (schema["enum"] or []):
        errors.append("%s: value is not one of the allowed values" % path)
    if "const" in schema and instance != schema["const"]:
        errors.append("%s: value does not match the required constant" % path)
    if isinstance(instance, dict):
        for name in schema.get("required") or []:
            if name not in instance:
                errors.append("%s: missing required field %s" % (path, name))
        props = schema.get("properties") or {}
        for name, sub in props.items():
            if name in instance:
                _validate(instance[name], sub, root,
                          "%s.%s" % (path, name), errors)
        if schema.get("additionalProperties") is False:
            for name in instance:
                if name not in props:
                    errors.append("%s: unknown field %s" % (path, name))
        if "minProperties" in schema and len(instance) < schema["minProperties"]:
            errors.append("%s: needs at least %d fields"
                          % (path, schema["minProperties"]))
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append("%s: needs at least %d items"
                          % (path, schema["minItems"]))
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errors.append("%s: needs at most %d items"
                          % (path, schema["maxItems"]))
        items_schema = schema.get("items")
        if isinstance(items_schema, dict):
            for i, item in enumerate(instance):
                _validate(item, items_schema, root,
                          "%s[%d]" % (path, i), errors)
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append("%s: needs at least %d characters"
                          % (path, schema["minLength"]))
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errors.append("%s: needs at most %d characters"
                          % (path, schema["maxLength"]))
        if "pattern" in schema:
            try:
                if not re.search(schema["pattern"], instance):
                    errors.append("%s: does not match the required pattern"
                                  % path)
            except re.error:
                errors.append("%s: schema pattern is not a valid regex" % path)
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append("%s: must be at least %s"
                          % (path, schema["minimum"]))
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append("%s: must be at most %s"
                          % (path, schema["maximum"]))


# ---------------------------------------------------------------------------
# The check.
# ---------------------------------------------------------------------------

def _load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# Hosts the site accepts inside answer.references. An empty
# allowed-hosts list means only these hosts are allowed, matching
# count_external_references in the vendored exporter, whose default
# site_hosts is ('certpassly.com',).
SITE_LINK_HOSTS = ("certpassly.com",)


def _host_allowed(host: str, allowed_hosts) -> bool:
    host = (host or "").strip().lower().rstrip(".")
    if not host:
        return False
    allowed = [h.strip().lower().rstrip(".")
               for h in list(SITE_LINK_HOSTS) + list(allowed_hosts or [])]
    return any(host == h or host.endswith("." + h) for h in allowed)


def check_link_domains(questions, allowed_hosts=None) -> dict:
    """Check answer.references hosts against the allowed list.

    Returns {"checked": <reference URL count>, "failures": [...]}.
    One failure per offending URL, naming the question key and the
    host only, never the full URL and never question text.
    """
    failures: list[dict] = []
    checked = 0
    for index, question in enumerate(questions or []):
        key = ""
        if isinstance(question, dict):
            key = str(question.get("question_key") or question.get("id")
                      or "index %d" % index)
        else:
            key = "index %d" % index
        if not isinstance(question, dict):
            continue
        refs = (question.get("answer") or {}).get("references") or []
        if not isinstance(refs, list):
            continue
        for url in refs:
            if not isinstance(url, str):
                continue
            checked += 1
            host = (urlparse(url).hostname or "").lower()
            if not _host_allowed(host, allowed_hosts):
                failures.append({"question_key": key, "host": host})
    return {"checked": checked, "failures": failures}


def check(site_file: Path, schema_path: Path | None = None,
          types_dir: Path | None = None,
          allowed_link_hosts=None) -> dict:
    """Check one site file. Returns the report dict."""
    types_dir = Path(types_dir) if types_dir else DEFAULT_TYPES_DIR
    report: dict = {
        "schema_version": 1,
        "status": "failed",
        "main_schema": "",
        "main_schema_sha256": "",
        "main_schema_matches_04ff": False,
        "types_dir": str(types_dir),
        "question_count": 0,
        "checked_count": 0,
        "failed_count": 0,
        "failures": [],
        "schema_errors": [],
        "link_domain_checked": 0,
        "link_domain_failures": [],
    }
    if schema_path is not None:
        # An explicit --schema path is the operator's statement that
        # this file IS the 04ff main schema. It is used as given, and
        # the report records its sha256 and whether it matches the
        # live 04ff hash, so a wrong explicit file is visible, never
        # silent. (Tests construct such a file with the documented
        # 04ff constraints.)
        main_path = Path(schema_path)
        if not main_path.is_file():
            report["error"] = ("site_schema_missing: explicit schema "
                               "file not found: %s" % main_path)
            return report
    else:
        # No explicit path: resolve through scripts/site_schema.py.
        # When the 04ff file is absent this raises SiteSchemaMissing
        # and the check FAILS; it never falls back to the patched
        # pin schema.
        try:
            main_path = Path(_resolve_04ff_schema())
        except SiteSchemaMissing as exc:
            report["error"] = "site_schema_missing: %s" % exc
            return report
    report["main_schema"] = str(main_path)
    report["main_schema_sha256"] = _sha256(main_path)
    report["main_schema_matches_04ff"] = (
        report["main_schema_sha256"] == SITE_MAIN_SCHEMA_SHA256_04FF)
    if not types_dir.is_dir():
        report["error"] = "types dir not found: %s" % types_dir
        return report
    try:
        main_schema = _load_json(main_path)
        from canonical_package import canonical_site, strict_loads
        site = strict_loads(Path(site_file).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report["error"] = "cannot read input: %s" % exc
        return report
    if not isinstance(main_schema, dict):
        report["error"] = "main schema is not a JSON object"
        return report
    if not isinstance(site, dict):
        report["error"] = "site file is not a JSON object"
        return report
    questions = site.get("questions")
    if not isinstance(questions, list):
        report["error"] = "site file has no questions list"
        return report
    report["question_count"] = len(questions)

    # Whole document against the live main schema.
    doc_errors: list[str] = []
    _validate(site, main_schema, main_schema, "$", doc_errors)
    if not canonical_site(site):
        doc_errors.append("missing or ambiguous canonical metadata")
    report["schema_errors"] = doc_errors

    # Each question against its type file. The type files reference
    # #/$defs/... which live in the main schema, so the main schema's
    # $defs are injected into a copy of each type schema.
    type_schemas: dict[str, dict] = {}
    failures: list[dict] = []
    for index, question in enumerate(questions):
        key = ""
        if isinstance(question, dict):
            key = str(question.get("question_key") or question.get("id")
                      or "index %d" % index)
        else:
            key = "index %d" % index
        errors: list[str] = []
        if not isinstance(question, dict):
            errors.append("question is not an object")
        else:
            typ = question.get("type")
            if not isinstance(typ, str) or not typ:
                errors.append("unknown_type: missing question type")
            else:
                if typ not in type_schemas:
                    type_path = types_dir / ("%s.json" % typ)
                    if not type_path.is_file():
                        type_schemas[typ] = {}
                    else:
                        try:
                            type_schemas[typ] = _load_json(type_path)
                        except (OSError, ValueError):
                            type_schemas[typ] = {}
                type_schema = type_schemas[typ]
                if not type_schema:
                    errors.append("type_schema_missing: %s" % typ)
                else:
                    merged = copy.deepcopy(type_schema)
                    merged["$defs"] = copy.deepcopy(
                        main_schema.get("$defs") or {})
                    _validate(question, merged, merged,
                              "questions[%d]" % index, errors)
        report["checked_count"] += 1
        if errors:
            failures.append({"question_key": key, "errors": errors})
    report["failures"] = failures
    report["failed_count"] = len(failures)
    # Link-domain check (ORDER-014 G5). Runs beside the schema
    # check: the 04ff schema allows any https URL in
    # answer.references, but the site rejects a host outside
    # SITE_FORMAT_LINK_DOMAINS. A vendor link here fails the gate
    # even when every schema check passes.
    link = check_link_domains(questions, allowed_link_hosts)
    report["link_domain_checked"] = link["checked"]
    report["link_domain_failures"] = link["failures"]
    report["status"] = ("passed"
                        if not doc_errors and not failures
                        and not link["failures"] else "failed")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", type=Path, default=None,
                    help="site v2 import file (JSON)")
    ap.add_argument("--questions", type=Path, default=None,
                    help="alias for --site-file")
    ap.add_argument("--schema", type=Path, default=None,
                    help="explicit 04ff main schema path (default: "
                         "resolve through scripts/site_schema.py)")
    ap.add_argument("--types-dir", type=Path, default=None,
                    help="dir with the 29 type files (default: the "
                         "vendored types dir)")
    ap.add_argument("--allowed-link-host", action="append", default=None,
                    help="extra host allowed in answer.references; "
                         "repeatable (default: only certpassly.com)")
    ap.add_argument("--output", type=Path, default=None,
                    help="write the JSON report to this path")
    args = ap.parse_args(argv)
    site_file = args.site_file or args.questions
    if site_file is None:
        print("ERROR: --site-file is required", file=sys.stderr)
        return 2
    if not site_file.is_file():
        print("ERROR: site file not found: %s" % site_file, file=sys.stderr)
        return 2
    report = check(site_file, schema_path=args.schema,
                   types_dir=args.types_dir,
                   allowed_link_hosts=args.allowed_link_host)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "main_schema_matches_04ff": report["main_schema_matches_04ff"],
        "question_count": report["question_count"],
        "checked_count": report["checked_count"],
        "failed_count": report["failed_count"],
        "failed_question_keys": [f["question_key"]
                                 for f in report["failures"]],
        "link_domain_checked": report["link_domain_checked"],
        "link_domain_failures": report["link_domain_failures"],
        "error": report.get("error", ""),
        "output": str(args.output) if args.output else "",
    }))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
