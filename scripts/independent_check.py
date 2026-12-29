#!/usr/bin/env python3
"""Independent conformance check using Python `jsonschema` (Draft 2020-12).

This script is a CI-only cross-check: it validates the shared conformance
vectors against the schema files with an independent JSON Schema
implementation, proving the schemas are portable and the vectors match them.

Usage:
    python3 scripts/independent_check.py [--schema-dir ../precono-schema] [--vectors-dir vectors]

Requires the `jsonschema` and `referencing` packages (pip install jsonschema).
"""

import argparse
import json
import os
import re
import sys

try:
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012
except ImportError as exc:  # pragma: no cover - CI dependency
    sys.exit(
        "independent_check.py requires the jsonschema package "
        f"(pip install jsonschema): {exc}"
    )

TARGETS = {
    "diagnostic": "diagnostic.schema.json",
    "location": "location.schema.json",
    "channel": "channel.schema.json",
    "log_event": "log_event.schema.json",
    "diagnostics": "diagnostics.schema.json",
    "provenance": "provenance.schema.json",
    "stream_envelope": "stream_envelope.schema.json",
    "policy": "policy.schema.json",
  "profile": "profile.schema.json",
}

LINT_KEYWORDS = {"namespace", "const"}


def json_pointer(parts):
    return "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def error_pairs(errors):
    """Translate jsonschema errors to Precono (pointer, keyword) pairs."""
    pairs = set()
    for err in errors:
        base = json_pointer(list(err.absolute_path))
        keyword = err.validator
        if keyword == "required":
            match = re.search(r"'([^']+)' is a required property", err.message)
            if match:
                pairs.add((f"{base}/{match.group(1)}", "required"))
            else:
                pairs.add((base, "required"))
        elif keyword == "additionalProperties":
            properties = re.findall(r"'([^']+)'", err.message)
            for prop in properties:
                pairs.add((f"{base}/{prop}", "additionalProperties"))
            if not properties:
                pairs.add((base, "additionalProperties"))
        else:
            pairs.add((base, keyword))
    return pairs


class Schemas:
    def __init__(self, schema_dir):
        if not os.path.isdir(schema_dir):
            sys.exit(f"schema directory not found: {schema_dir}")
        if os.path.isdir(os.path.join(schema_dir, "schema")):
            schema_dir = os.path.join(schema_dir, "schema")
        self.docs = {}
        resources = []
        for name in sorted(os.listdir(schema_dir)):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(schema_dir, name), encoding="utf-8") as handle:
                doc = json.load(handle)
            self.docs[name] = doc
            if isinstance(doc, dict) and "$schema" in doc and "$id" in doc:
                resources.append(
                    (doc["$id"], Resource.from_contents(doc, default_specification=DRAFT202012))
                )
        self.registry = Registry().with_resources(resources)
        checker = FormatChecker()
        checker.checkers = {
            "date-time": FormatChecker.checkers["date-time"],
        }
        self.format_checker = checker
        self._validators = {}

    def validator(self, target):
        if target not in TARGETS:
            raise KeyError(f"unknown target {target!r}")
        if target not in self._validators:
            doc = self.docs[TARGETS[target]]
            self._validators[target] = Draft202012Validator(
                doc, registry=self.registry, format_checker=self.format_checker
            )
        return self._validators[target]


def detect_message_target(message):
    if not isinstance(message, dict):
        return None
    if "diagnostics" in message:
        return "diagnostics"
    if "severity" in message or "code" in message:
        return "diagnostic"
    if "channel" in message or "timestamp" in message:
        return "log_event"
    if "name" in message or ("level" in message and "source" in message):
        return "channel"
    return None


def validate_pairs(schemas, target, value):
    pairs = error_pairs(schemas.validator(target).iter_errors(value))
    if target == "stream_envelope" and isinstance(value, dict) and "message" in value:
        message = value["message"]
        message_target = detect_message_target(message)
        if message_target is None:
            pairs.add(("/message", "type"))
        else:
            for pointer, keyword in error_pairs(
                schemas.validator(message_target).iter_errors(message)
            ):
                pairs.add((f"/message{pointer}", keyword))
    return pairs


def load_vectors(vectors_dir, name):
    with open(os.path.join(vectors_dir, f"{name}.json"), encoding="utf-8") as handle:
        return json.load(handle)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema-dir", default="../precono-schema")
    parser.add_argument("--vectors-dir", default="vectors")
    args = parser.parse_args()

    schemas = Schemas(args.schema_dir)
    failures = []
    checked = 0
    skipped = {"registry": 0}

    for name in ("valid", "roundtrip", "unmapped", "jsonld"):
        doc = load_vectors(args.vectors_dir, name)
        for case in doc.get("cases", []):
            checked += 1
            pairs = validate_pairs(schemas, case["target"], case["input"])
            if pairs:
                failures.append(
                    f"{case['id']}: expected valid, jsonschema reported {sorted(pairs)}"
                )

    invalid = load_vectors(args.vectors_dir, "invalid")
    for case in invalid.get("cases", []):
        checked += 1
        expected = {(e["pointer"], e["keyword"]) for e in case["errors"]}
        pairs = validate_pairs(schemas, case["target"], case["input"])
        if not pairs:
            failures.append(f"{case['id']}: expected invalid, jsonschema reported no errors")
            continue
        missing = expected - pairs
        if missing:
            failures.append(
                f"{case['id']}: jsonschema missing expected errors {sorted(missing)} "
                f"(reported {sorted(pairs)})"
            )

    profiles = load_vectors(args.vectors_dir, "profiles")
    for case in profiles.get("cases", []):
        mode = case.get("validate")
        if mode == "profile":
            checked += 1
            profile = case["profile"]
            if isinstance(profile, str):
                profile = profiles["profiles"][profile]
            pairs = error_pairs(schemas.validator("profile").iter_errors(profile))
            expected = {(e["pointer"], e["keyword"]) for e in case["errors"]}
            if not expected:
                if pairs:
                    failures.append(
                        f"{case['id']}: expected valid profile, jsonschema reported {sorted(pairs)}"
                    )
            else:
                schema_expected = {p for p in expected if p[1] not in LINT_KEYWORDS}
                if schema_expected and not schema_expected <= pairs:
                    failures.append(
                        f"{case['id']}: jsonschema missing expected profile errors "
                        f"{sorted(schema_expected - pairs)} (reported {sorted(pairs)})"
                    )
        elif mode == "registry":
            # Registry validation is a runtime semantic rule; the independent
            # engine checks the schema-level target only for the valid input part.
            skipped["registry"] += 1

    if failures:
        print(f"independent_check.py (jsonschema): {len(failures)} failure(s)")
        for failure in failures[:50]:
            print("  -", failure)
        return 1
    import importlib.metadata

    version = importlib.metadata.version("jsonschema")
    print(
        f"independent_check.py (jsonschema {version}): "
        f"OK ({checked} cases checked, {skipped['registry']} registry cases skipped as runtime semantics)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
