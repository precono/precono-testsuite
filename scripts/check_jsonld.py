#!/usr/bin/env python3
"""JSON-LD expansion check for the 0.3.0 context and a sample message.

Uses a JSON-LD processor (pyld, CI-only) to expand a sample Diagnostic document
with vocabulary/context.jsonld from the precono-schema checkout and asserts
enum coercion, @type expansion and prefix expansion.

Usage: python3 scripts/check_jsonld.py [--schema-dir ../precono-schema]
"""

import argparse
import json
import os
import sys

try:
    from pyld import jsonld
except ImportError as exc:  # pragma: no cover - CI dependency
    sys.exit(f"check_jsonld.py requires pyld (pip install pyld): {exc}")

NS = "https://precono.org/ns/0.3#"


def ids(values):
    return [value.get("@id") for value in values or []]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema-dir", default="../precono-schema")
    args = parser.parse_args()

    context_path = os.path.join(args.schema_dir, "vocabulary", "context.jsonld")
    with open(context_path, encoding="utf-8") as handle:
        context_doc = json.load(handle)
    context = context_doc["@context"]

    failures = []

    def check(condition, message):
        if not condition:
            failures.append(message)

    check(context.get("@vocab") == NS, f"context @vocab must be {NS}")
    check(context.get("precono") == NS, f"context precono prefix must be {NS}")
    for term in ("severity", "level", "status", "classification", "applicability"):
        entry = context.get(term)
        check(
            isinstance(entry, dict) and entry.get("@type") == "@vocab",
            f"context {term} must be coerced with @type: @vocab",
        )

    document = {
        "@context": context,
        "@type": "precono:Diagnostic",
        "code": "ACME_PARSE_ERROR",
        "severity": "error",
        "classification": "internal",
        "source": "acme",
        "message": "Unexpected token",
        "metadata": {"acme.record_id": "REC-1"},
        "fix": {"applicability": "safe", "edits": []},
    }
    expanded = jsonld.expand(document)
    if not isinstance(expanded, list) or len(expanded) != 1:
        failures.append("expansion must return one node")
    else:
        node = expanded[0]
        check(f"{NS}Diagnostic" in (node.get("@type") or []), "@type precono:Diagnostic must expand to the class IRI")
        check(ids(node.get(f"{NS}severity")) == [f"{NS}error"], "severity must expand to the enum IRI")
        check(ids(node.get(f"{NS}classification")) == [f"{NS}internal"], "classification must expand to the enum IRI")
        check(
            [v.get("@value") for v in node.get(f"{NS}code", [])] == ["ACME_PARSE_ERROR"],
            "code must expand to the precono:code property",
        )
        fix_nodes = node.get(f"{NS}fix") or []
        check(
            len(fix_nodes) == 1 and ids(fix_nodes[0].get(f"{NS}applicability")) == [f"{NS}safe"],
            "fix.applicability must expand to the enum IRI inside the fix node",
        )
        metadata_nodes = node.get(f"{NS}metadata") or []
        check(
            len(metadata_nodes) == 1
            and f"{NS}acme.record_id" in metadata_nodes[0],
            "metadata keys must expand under the precono namespace",
        )

    if failures:
        print(f"check_jsonld.py: {len(failures)} failure(s)")
        for failure in failures:
            print("  -", failure)
        return 1
    print("check_jsonld.py: OK (context coercion, @type and prefix expansion verified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
