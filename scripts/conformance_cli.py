#!/usr/bin/env python3
"""Standalone conformance runner for any Precono-compatible CLI.

Drives a CLI that exposes `validate FILE` (exit 0 valid, 1 invalid, printing
`/pointer [keyword]` violations) and `canonicalize FILE` (printing RFC 8785
canonical JSON). Third-party runtimes can use this to self-certify against the
shared vectors without depending on the first-party runtime test harnesses.

Usage:
  python3 scripts/conformance_cli.py --command "precono" [--testsuite-dir .]
  python3 scripts/conformance_cli.py --command "ruby -Ilib bin/precono" --cwd ../precono-ruby

Checks:
- every `canonical` vector: `canonicalize` output equals the golden output;
- every `valid` vector with a CLI-detectable target: `validate` exits 0;
- every `invalid` vector with a CLI-detectable target: `validate` exits 1 and
  each expected `(pointer, keyword)` pair appears in the output.

Exit codes: 0 all checks passed, 1 failures, 2 usage/setup error.
"""

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile

CLI_TARGETS = {
    "diagnostic",
    "diagnostics",
    "log_event",
    "channel",
    "stream_envelope",
    "provenance",
    "policy",
}
ENVELOPE_EXCLUDED = {"diagnostics", "code", "severity", "name", "level", "source"}
POLICY_KEYS = {"filter", "routing", "escalations", "suppressions", "sampling", "budget"}


def detect_document_target(value):
    """The canonical CLI document target (testsuite README)."""
    if not isinstance(value, dict):
        return None
    if isinstance(value.get("message"), dict) and not (ENVELOPE_EXCLUDED & value.keys()):
        return "stream_envelope"
    if "diagnostics" in value:
        return "diagnostics"
    if "severity" in value or "code" in value:
        return "diagnostic"
    if "channel" in value or "timestamp" in value:
        return "log_event"
    if "name" in value or ("level" in value and "source" in value):
        return "channel"
    if "tool" in value or "input_digest" in value:
        return "provenance"
    if POLICY_KEYS & value.keys():
        return "policy"
    return None


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def run_cli(argv, cwd, subcommand, path, timeout):
    proc = subprocess.run(
        argv + [subcommand, path],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--command", required=True, help="CLI command line (shell-quoted)")
    parser.add_argument("--cwd", default=None, help="working directory for the CLI")
    parser.add_argument("--testsuite-dir", default=None, help="testsuite root (default: repository root)")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()

    root = args.testsuite_dir or os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    manifest = load_json(os.path.join(root, "manifest.json"))
    vectors = {
        kind: load_json(os.path.join(root, relative))
        for kind, relative in manifest["files"].items()
    }
    argv = shlex.split(args.command)
    cwd = args.cwd

    failures = []
    counts = {"canonical": 0, "valid": 0, "invalid": 0, "skipped": 0}
    with tempfile.TemporaryDirectory(prefix="precono-conformance-") as tmp:
        path = os.path.join(tmp, "input.json")

        def write(value):
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False)

        for case in vectors.get("canonical", {}).get("cases", []):
            write(case["input"])
            try:
                code, stdout, stderr = run_cli(argv, cwd, "canonicalize", path, args.timeout)
            except Exception as error:  # noqa: BLE001 - report and continue
                failures.append(f"{case['id']}: canonicalize failed to run: {error}")
                continue
            counts["canonical"] += 1
            if code != 0:
                failures.append(f"{case['id']}: canonicalize exited {code}: {stderr.strip()}")
                continue
            actual = stdout.rstrip("\r\n")
            if actual != case["output"]:
                failures.append(f"{case['id']}: canonicalize output mismatch")

        for kind in ("valid", "invalid"):
            for case in vectors.get(kind, {}).get("cases", []):
                if case.get("target") not in CLI_TARGETS:
                    counts["skipped"] += 1
                    continue
                if detect_document_target(case["input"]) != case["target"]:
                    counts["skipped"] += 1
                    continue
                write(case["input"])
                try:
                    code, stdout, stderr = run_cli(argv, cwd, "validate", path, args.timeout)
                except Exception as error:  # noqa: BLE001
                    failures.append(f"{case['id']}: validate failed to run: {error}")
                    continue
                counts[kind] += 1
                combined = stdout + "\n" + stderr
                if kind == "valid":
                    if code != 0:
                        failures.append(f"{case['id']}: validate exited {code}: {combined.strip()[:200]}")
                else:
                    if code != 1:
                        failures.append(f"{case['id']}: validate exited {code}, expected 1")
                        continue
                    for expected in case["errors"]:
                        needle = f"{expected['pointer']} [{expected['keyword']}]"
                        if needle not in combined:
                            failures.append(f"{case['id']}: missing violation {needle}")

    total = counts["canonical"] + counts["valid"] + counts["invalid"]
    if failures:
        print(f"conformance_cli.py: {len(failures)} failure(s) ({total} cases)")
        for failure in failures[:50]:
            print("  -", failure)
        return 1
    print(
        "conformance_cli.py: OK "
        f"({total} cases: {counts['canonical']} canonical, "
        f"{counts['valid']} valid, {counts['invalid']} invalid; "
        f"{counts['skipped']} skipped as non-CLI-detectable) via {args.command}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
