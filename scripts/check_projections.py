#!/usr/bin/env python3
"""Structural checks of the golden projection outputs in vectors/projections.json.

Validates the shape of every SARIF 2.1.0, LSP, LSP code-action and OTLP JSON
logs projection golden without third-party dependencies.

Usage: python3 scripts/check_projections.py [--vectors-dir vectors]
"""

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.request

SARIF_SCHEMA_URL = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_SCHEMA_SHA256 = (
    "c96eb2d311c37b0a38cbd18c52d79a68f778bbd2d831abed7412d9850740f785"
)

HEX64 = re.compile(r"^[0-9a-f]{64}$")
SARIF_LEVELS = {"error", "warning", "note"}


def fail(failures, case_id, message):
    failures.append(f"{case_id}: {message}")


def check_region(failures, case_id, region, where):
    if not isinstance(region, dict):
        fail(failures, case_id, f"{where} must be an object")
        return
    if not region:
        fail(failures, case_id, f"{where} must not be empty")
    for key in ("startLine", "endLine"):
        if key in region and (not isinstance(region[key], int) or isinstance(region[key], bool) or region[key] < 1):
            fail(failures, case_id, f"{where}.{key} must be a positive integer")
    for key in ("startColumn", "endColumn"):
        if key in region and (not isinstance(region[key], int) or isinstance(region[key], bool) or region[key] < 1):
            fail(failures, case_id, f"{where}.{key} must be a positive integer")


def check_sarif(failures, case_id, output):
    if output.get("version") != "2.1.0":
        fail(failures, case_id, "SARIF version must be 2.1.0")
    if output.get("$schema") != "https://json.schemastore.org/sarif-2.1.0.json":
        fail(failures, case_id, "SARIF $schema must be the schemastore SARIF 2.1.0 URL")
    runs = output.get("runs")
    if not isinstance(runs, list) or len(runs) != 1:
        fail(failures, case_id, "SARIF runs must be a one-element array")
        return
    run = runs[0]
    driver = run.get("tool", {}).get("driver", {})
    if driver.get("name") != "precono":
        fail(failures, case_id, "SARIF driver.name must be precono")
    rules = driver.get("rules")
    if not isinstance(rules, list) or not rules:
        fail(failures, case_id, "SARIF driver.rules must be a non-empty array")
    else:
        rule_ids = []
        for index, rule in enumerate(rules):
            if not isinstance(rule, dict) or not isinstance(rule.get("id"), str):
                fail(failures, case_id, f"SARIF rules[{index}].id must be a string")
            else:
                rule_ids.append(rule["id"])
            if not isinstance(rule.get("shortDescription", {}).get("text"), str):
                fail(failures, case_id, f"SARIF rules[{index}].shortDescription.text must be a string")
        if len(rule_ids) != len(set(rule_ids)):
            fail(failures, case_id, "SARIF rules ids must be unique")
    results = run.get("results")
    if not isinstance(results, list):
        fail(failures, case_id, "SARIF results must be an array")
        return
    for index, result in enumerate(results):
        where = f"results[{index}]"
        if not isinstance(result.get("ruleId"), str):
            fail(failures, case_id, f"{where}.ruleId must be a string")
        if result.get("level") not in SARIF_LEVELS:
            fail(failures, case_id, f"{where}.level must be error, warning or note")
        if not isinstance(result.get("message", {}).get("text"), str):
            fail(failures, case_id, f"{where}.message.text must be a string")
        fingerprint = result.get("partialFingerprints", {}).get("precono/v1")
        if not isinstance(fingerprint, str) or not HEX64.match(fingerprint):
            fail(failures, case_id, f"{where}.partialFingerprints['precono/v1'] must be 64 lowercase hex")
        if "locations" in result:
            locations = result["locations"]
            if not isinstance(locations, list) or not locations:
                fail(failures, case_id, f"{where}.locations must be a non-empty array")
            else:
                for loc_index, location in enumerate(locations):
                    physical = location.get("physicalLocation", {}) if isinstance(location, dict) else {}
                    if not isinstance(physical, dict):
                        fail(failures, case_id, f"{where}.locations[{loc_index}].physicalLocation must be an object")
                        continue
                    if "artifactLocation" in physical:
                        uri = physical["artifactLocation"].get("uri")
                        if not isinstance(uri, str):
                            fail(failures, case_id, f"{where}.locations[{loc_index}].artifactLocation.uri must be a string")
                    if "region" in physical:
                        check_region(failures, case_id, physical["region"], f"{where}.locations[{loc_index}].region")
        if "fixes" in result:
            fixes = result["fixes"]
            if not isinstance(fixes, list) or not fixes:
                fail(failures, case_id, f"{where}.fixes must be a non-empty array")
            else:
                for fix_index, fix in enumerate(fixes):
                    changes = fix.get("artifactChanges") if isinstance(fix, dict) else None
                    if not isinstance(changes, list) or not changes:
                        fail(failures, case_id, f"{where}.fixes[{fix_index}].artifactChanges must be a non-empty array")
                        continue
                    for change_index, change in enumerate(changes):
                        if not isinstance(change.get("artifactLocation", {}).get("uri"), str):
                            fail(failures, case_id, f"{where}.fixes[{fix_index}].artifactChanges[{change_index}].artifactLocation.uri must be a string")
                        replacements = change.get("replacements")
                        if not isinstance(replacements, list) or not replacements:
                            fail(failures, case_id, f"{where}.fixes[{fix_index}].artifactChanges[{change_index}].replacements must be a non-empty array")
                            continue
                        for repl_index, replacement in enumerate(replacements):
                            if "deletedRegion" in replacement:
                                check_region(failures, case_id, replacement["deletedRegion"], f"{where}.fixes[{fix_index}].artifactChanges[{change_index}].replacements[{repl_index}].deletedRegion")
                            if not isinstance(replacement.get("insertedContent", {}).get("text"), str):
                                fail(failures, case_id, f"{where}.fixes[{fix_index}].artifactChanges[{change_index}].replacements[{repl_index}].insertedContent.text must be a string")


def check_lsp_range(failures, case_id, rng, where):
    if not isinstance(rng, dict):
        fail(failures, case_id, f"{where} must be an object")
        return
    for side in ("start", "end"):
        pos = rng.get(side)
        if not isinstance(pos, dict):
            fail(failures, case_id, f"{where}.{side} must be an object")
            continue
        for key in ("line", "character"):
            value = pos.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                fail(failures, case_id, f"{where}.{side}.{key} must be a non-negative integer")


def check_lsp(failures, case_id, output):
    if not isinstance(output, list):
        fail(failures, case_id, "LSP output must be an array")
        return
    for index, item in enumerate(output):
        where = f"[{index}]"
        check_lsp_range(failures, case_id, item.get("range"), f"{where}.range")
        if item.get("severity") not in (1, 2, 3, 4):
            fail(failures, case_id, f"{where}.severity must be 1-4")
        for key in ("code", "source", "message"):
            if not isinstance(item.get(key), str):
                fail(failures, case_id, f"{where}.{key} must be a string")


def check_lsp_code_actions(failures, case_id, output):
    if not isinstance(output, list):
        fail(failures, case_id, "LSP code actions output must be an array")
        return
    for index, action in enumerate(output):
        where = f"[{index}]"
        if not isinstance(action.get("title"), str) or not action["title"].startswith("Apply fix for "):
            fail(failures, case_id, f"{where}.title must start with 'Apply fix for '")
        if action.get("kind") != "quickfix":
            fail(failures, case_id, f"{where}.kind must be quickfix")
        changes = action.get("edit", {}).get("changes")
        if not isinstance(changes, dict) or not changes:
            fail(failures, case_id, f"{where}.edit.changes must be a non-empty object")
            continue
        for artifact, edits in changes.items():
            if not isinstance(artifact, str):
                fail(failures, case_id, f"{where}.edit.changes keys must be artifact strings")
            if not isinstance(edits, list) or not edits:
                fail(failures, case_id, f"{where}.edit.changes[{artifact}] must be a non-empty array")
                continue
            for edit_index, edit in enumerate(edits):
                check_lsp_range(failures, case_id, edit.get("range"), f"{where}.edit.changes[{artifact}][{edit_index}].range")
                if not isinstance(edit.get("newText"), str):
                    fail(failures, case_id, f"{where}.edit.changes[{artifact}][{edit_index}].newText must be a string")


def check_any_value(failures, case_id, value, where):
    if not isinstance(value, dict):
        fail(failures, case_id, f"{where} must be an anyValue object")
        return
    keys = set(value.keys())
    if len(keys) != 1 or not keys <= {"stringValue", "intValue", "doubleValue", "boolValue"}:
        fail(failures, case_id, f"{where} must carry exactly one anyValue field")
        return
    if "stringValue" in value and not isinstance(value["stringValue"], str):
        fail(failures, case_id, f"{where}.stringValue must be a string")
    if "intValue" in value and not isinstance(value["intValue"], str):
        fail(failures, case_id, f"{where}.intValue must be a JSON string")


def check_otlp(failures, case_id, output):
    resource_logs = output.get("resourceLogs")
    if not isinstance(resource_logs, list) or len(resource_logs) != 1:
        fail(failures, case_id, "OTLP resourceLogs must be a one-element array")
        return
    resource = resource_logs[0].get("resource", {})
    attrs = resource.get("attributes", [])
    if not isinstance(attrs, list):
        fail(failures, case_id, "OTLP resource.attributes must be an array")
    else:
        names = []
        for index, attr in enumerate(attrs):
            if not isinstance(attr, dict) or not isinstance(attr.get("key"), str):
                fail(failures, case_id, f"OTLP resource.attributes[{index}].key must be a string")
                continue
            names.append(attr["key"])
            check_any_value(failures, case_id, attr.get("value"), f"resource.attributes[{index}].value")
        if "service.name" not in names:
            fail(failures, case_id, "OTLP resource.attributes must include service.name")
    scope_logs = resource_logs[0].get("scopeLogs")
    if not isinstance(scope_logs, list) or not scope_logs:
        fail(failures, case_id, "OTLP scopeLogs must be a non-empty array")
        return
    for scope_index, scope_log in enumerate(scope_logs):
        if scope_log.get("scope", {}).get("name") != "precono":
            fail(failures, case_id, f"OTLP scopeLogs[{scope_index}].scope.name must be precono")
        records = scope_log.get("logRecords")
        if not isinstance(records, list):
            fail(failures, case_id, f"OTLP scopeLogs[{scope_index}].logRecords must be an array")
            continue
        for rec_index, record in enumerate(records):
            where = f"scopeLogs[{scope_index}].logRecords[{rec_index}]"
            number = record.get("severityNumber")
            if not isinstance(number, int) or isinstance(number, bool) or not (1 <= number <= 24):
                fail(failures, case_id, f"{where}.severityNumber must be an integer 1-24")
            if not isinstance(record.get("severityText"), str):
                fail(failures, case_id, f"{where}.severityText must be a string")
            if not isinstance(record.get("body", {}).get("stringValue"), str):
                fail(failures, case_id, f"{where}.body.stringValue must be a string")
            attrs = record.get("attributes")
            if not isinstance(attrs, list):
                fail(failures, case_id, f"{where}.attributes must be an array")
                continue
            for attr_index, attr in enumerate(attrs):
                if not isinstance(attr, dict) or not isinstance(attr.get("key"), str):
                    fail(failures, case_id, f"{where}.attributes[{attr_index}].key must be a string")
                    continue
                check_any_value(failures, case_id, attr.get("value"), f"{where}.attributes[{attr_index}].value")


CHECKERS = {
    "sarif": check_sarif,
    "lsp": check_lsp,
    "lsp_code_actions": check_lsp_code_actions,
    "otlp": check_otlp,
}


def load_official_sarif_schema(path):
    if path:
        with open(path, "rb") as handle:
            data = handle.read()
    else:
        with urllib.request.urlopen(SARIF_SCHEMA_URL, timeout=30) as response:
            data = response.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != SARIF_SCHEMA_SHA256:
        raise RuntimeError(f"official SARIF schema checksum mismatch: {digest}")
    return json.loads(data.decode("utf-8"))


def check_sarif_official(failures, cases, sarif_schema_path, require_official):
    sarif_cases = [case for case in cases if case.get("target") == "sarif"]
    if not sarif_cases:
        return 0
    try:
        from jsonschema.validators import validator_for

        schema = load_official_sarif_schema(sarif_schema_path)
        validator = validator_for(schema)(schema)
    except Exception as error:  # noqa: BLE001 - missing package or network
        if require_official:
            fail(failures, "sarif-schema", f"cannot validate against the official SARIF 2.1.0 schema: {error}")
        else:
            print(f"check_projections.py: notice: official SARIF schema check skipped: {error}")
        return 0
    for case in sarif_cases:
        errors = list(validator.iter_errors(case["output"]))
        for error in errors[:5]:
            path = "/".join(str(part) for part in error.absolute_path) or "/"
            fail(failures, case["id"], f"official SARIF schema: {path}: {error.message}")
    return len(sarif_cases)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--vectors-dir", default="vectors")
    parser.add_argument("--sarif-schema", default=None, help="local copy of the official SARIF 2.1.0 schema")
    parser.add_argument(
        "--require-official-sarif",
        action="store_true",
        help="fail when the official SARIF 2.1.0 schema cannot be loaded",
    )
    args = parser.parse_args()
    with open(os.path.join(args.vectors_dir, "projections.json"), encoding="utf-8") as handle:
        doc = json.load(handle)
    failures = []
    cases = doc.get("cases", [])
    for case in cases:
        checker = CHECKERS.get(case.get("target"))
        if checker is None:
            fail(failures, case.get("id", "?"), f"unknown projection target {case.get('target')!r}")
            continue
        checker(failures, case["id"], case["output"])
    sarif_validated = check_sarif_official(
        failures, cases, args.sarif_schema, args.require_official_sarif
    )
    if failures:
        print(f"check_projections.py: {len(failures)} failure(s)")
        for failure in failures[:50]:
            print("  -", failure)
        return 1
    print(
        f"check_projections.py: OK ({len(cases)} projection goldens checked, "
        f"{sarif_validated} SARIF output(s) validated against the official SARIF 2.1.0 schema)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
