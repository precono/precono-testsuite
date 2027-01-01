#!/usr/bin/env python3
"""Cross-runtime differential fuzz harness.

Generates deterministic pseudo-random Precono inputs, runs them through each
runtime's `precono validate` and `precono canonicalize` CLIs, and compares the
results across runtimes:

- validate: exit status and the normalized set of `(pointer, keyword)` violations
  parsed from `<file>: <pointer> [<keyword>]` stdout lines;
- canonicalize: stdout byte-for-byte.

Runtime commands come from `--ruby/--rs/--py/--ts` or the matching
`PRECONO_*_CLI` environment variables. A command may be prefixed with a working
directory as `DIR::COMMAND` (e.g. `../precono-ts::node dist/cli.js`).

Usage:
    python3 scripts/differential_fuzz.py --seed 20261230 --cases 40 \
        --ruby "../precono-ruby::ruby -Ilib bin/precono" \
        --rs   "../precono-rs::./target/debug/precono" \
        --py   "../precono-python::env PYTHONPATH=src python3 -m precono" \
        --ts   "../precono-ts::node dist/cli.js"
"""

import argparse
import json
import math
import os
import random
import struct
import shlex
import subprocess
import sys
import tempfile

RUNTIMES = ["ruby", "rs", "py", "ts", "go"]
ENV_NAMES = {
    "ruby": "PRECONO_RUBY_CLI",
    "rs": "PRECONO_RS_CLI",
    "py": "PRECONO_PY_CLI",
    "ts": "PRECONO_TS_CLI",
    "go": "PRECONO_GO_CLI",
}

CODES = ["ACME_PARSE_ERROR", "ACME_NOTICE", "EXAMPLE_NOTICE", "STANDOC_38", "ACME_ITEM_NOT_FOUND"]
SEVERITIES = ["error", "warning", "info", "hint"]
LEVELS = ["trace", "debug", "info", "warn", "error", "fatal"]
SOURCES = ["acme", "example", "globex", "metanorma"]
TIMESTAMPS = ["2026-12-29T02:00:00Z", "2026-12-29T10:00:00+08:00", "2026-12-29T02:00:00.250Z"]
ALPHABET = "abcXYZ 0123_-.:/é😀<>"
SCHOLAR = "aZ09_-"


def rand_str(r, max_len=10):
    return "".join(r.choice(ALPHABET) for _ in range(r.randint(0, max_len)))


def rand_word(r):
    return "".join(r.choice(SCHOLAR) for _ in range(r.randint(1, 8)))


def mutate(r, value, depth=0):
    """Return a randomly corrupted copy of a JSON value."""
    if depth > 3:
        return value
    if isinstance(value, dict) and value:
        out = dict(value)
        kind = r.randint(0, 5)
        key = r.choice(list(out.keys()))
        if kind == 0:
            del out[key]
        elif kind == 1:
            out[key] = r.choice([None, True, 42, "x", [], {}, 3.5, -1])
        elif kind == 2:
            out[key] = mutate(r, out[key], depth + 1)
        elif kind == 3:
            out["future_" + rand_word(r)] = {"a": r.randint(0, 9)}
        elif kind == 4:
            out[key] = rand_str(r)
        else:
            out[r.choice(["classification", "schema_version"])] = rand_word(r)
        return out
    if isinstance(value, list) and value:
        out = list(value)
        out[r.randrange(len(out))] = mutate(r, out[r.randrange(len(out))], depth + 1)
        return out
    return r.choice([None, True, False, 0, -1, 1.5, "bogus", [], {}])


def gen_location(r, valid=True):
    loc = {}
    if r.random() < 0.8:
        loc["artifact"] = r.choice(
            ["file:///work/doc.adoc", "sources/doc.adoc", "file:///C:/work/doc.adoc",
             "https://example.org/doc.html", "urn:uuid:1234", "doc with space.adoc"]
        )
    if r.random() < 0.6:
        rng = {"start": {}, "end": {}}
        for side in ("start", "end"):
            for coord in ("offset", "line", "column"):
                if r.random() < 0.5:
                    rng[side][coord] = r.randint(0, 5000) if coord == "offset" else r.randint(1, 500)
        loc["range"] = rng
    if r.random() < 0.4:
        loc["pointer"] = r.choice(["/glossary/title", "clause-5", "//para[1]"])
    if r.random() < 0.3:
        loc["pointer_scheme"] = r.choice(["json-pointer", "element-id", "xpath", "custom-scheme"])
    if r.random() < 0.3:
        loc["symbol"] = rand_word(r)
    if r.random() < 0.3:
        loc["context"] = rand_str(r, 20)
    if r.random() < 0.2:
        loc["metanorma.element_id"] = "clause-" + rand_word(r)
    if not valid:
        kind = r.randint(0, 4)
        if kind == 0:
            loc = {}
        elif kind == 1:
            loc["range"] = {"start": {"offset": -3}, "end": {"offset": 1}}
        elif kind == 2:
            loc["range"] = {"start": {"line": 1, "column": 2}}
        elif kind == 3:
            loc["range"] = {"start": {}, "end": {}}
        else:
            loc["artifact"] = 42
    return loc


def gen_fix(r, valid=True):
    fix = {
        "applicability": r.choice(["safe", "unsafe", "manual"]),
        "edits": [
            {
                "location": gen_location(r, True),
                **({"replacement": rand_str(r)} if r.random() < 0.7 else {}),
            }
            for _ in range(r.randint(0, 2))
        ],
    }
    if r.random() < 0.5:
        fix["confidence"] = r.choice([0, 0.25, 0.5, 1])
    if r.random() < 0.5:
        fix["rationale"] = rand_str(r, 20)
    if r.random() < 0.4:
        fix["links"] = ["https://www.precono.org/docs/"]
    if not valid:
        kind = r.randint(0, 4)
        if kind == 0:
            fix["applicability"] = "auto"
        elif kind == 1:
            fix["confidence"] = r.choice([-0.5, 1.5])
        elif kind == 2:
            fix.pop("edits", None)
        elif kind == 3:
            fix["edits"] = [{}]
        else:
            fix["links"] = ["not a uri"]
    return fix


def gen_diagnostic(r, valid=True):
    msg = {
        "code": r.choice(CODES),
        "severity": r.choice(SEVERITIES),
        "message": rand_str(r, 20),
        "source": r.choice(SOURCES),
    }
    if r.random() < 0.5:
        msg["schema_version"] = "0.3.0"
    if r.random() < 0.6:
        msg["location"] = gen_location(r, True)
    if r.random() < 0.3:
        msg["notes"] = [rand_str(r, 10) for _ in range(r.randint(0, 2))]
    if r.random() < 0.3:
        msg["related"] = [{"code": r.choice(CODES), "message": rand_str(r, 8)}]
    if r.random() < 0.3:
        msg["correlation_id"] = rand_str(r, 6)
    if r.random() < 0.4:
        msg["metadata"] = {r.choice(["acme.record_id", "plain_key", "acme.step"]): r.choice([1, "v", True])}
    if r.random() < 0.3:
        msg["classification"] = r.choice(["public", "internal", "private", "secret"])
    if r.random() < 0.3:
        msg["fix"] = gen_fix(r, True)
    if r.random() < 0.2:
        msg["future_field"] = {"x": 1}
    if not valid:
        kind = r.randint(0, 9)
        if kind == 0:
            msg.pop("code", None)
        elif kind == 1:
            msg["severity"] = r.choice(["critical", "Error", ""])
        elif kind == 2:
            msg["code"] = r.choice(["lower_case", "1BAD", "ACME-ERROR"])
        elif kind == 3:
            msg["source"] = r.choice(["Acme", "bad source", ""])
        elif kind == 4:
            msg["classification"] = "confidential"
        elif kind == 5:
            msg["fix"] = gen_fix(r, False)
        elif kind == 6:
            msg["location"] = gen_location(r, False)
        elif kind == 7:
            msg["status"] = "closed"
        elif kind == 8:
            msg["message"] = 42
        else:
            msg["related"] = [{"code": "bad"}]
    return msg


def gen_log_event(r, valid=True):
    msg = {
        "timestamp": r.choice(TIMESTAMPS),
        "channel": r.choice(["acme.parse", "metanorma.compile", "globex.emit"]),
        "level": r.choice(LEVELS),
    }
    if r.random() < 0.5:
        msg["message"] = rand_str(r, 15)
    if r.random() < 0.3:
        msg["attributes"] = {"k": r.choice([1, "v", True])}
    if r.random() < 0.3:
        msg["correlation_id"] = rand_str(r, 5)
    if r.random() < 0.3:
        msg["classification"] = r.choice(["public", "internal"])
    if r.random() < 0.2:
        msg["schema_version"] = "0.3.0"
    if not valid:
        kind = r.randint(0, 4)
        if kind == 0:
            msg["timestamp"] = "yesterday"
        elif kind == 1:
            msg["channel"] = "single"
        elif kind == 2:
            msg["level"] = "verbose"
        elif kind == 3:
            msg.pop("timestamp", None)
        else:
            msg["classification"] = "top-secret"
    return msg


def gen_channel(r, valid=True):
    msg = {"name": r.choice(["acme.compile", "metanorma.validate"]), "level": r.choice(LEVELS), "source": r.choice(SOURCES)}
    if r.random() < 0.5:
        msg["description"] = rand_str(r, 20)
    if r.random() < 0.3:
        msg["classification"] = r.choice(["public", "internal", "private", "secret"])
    if not valid:
        kind = r.randint(0, 2)
        if kind == 0:
            msg["name"] = "nodots"
        elif kind == 1:
            msg["level"] = "heading"
        else:
            msg["source"] = "Bad Source"
    return msg


def gen_diagnostics(r, valid=True):
    msg = {"diagnostics": [gen_diagnostic(r, True) for _ in range(r.randint(0, 3))]}
    if r.random() < 0.4:
        msg["schema_version"] = "0.3.0"
    if r.random() < 0.3 and msg["diagnostics"]:
        msg["diagnostics"][0] = gen_diagnostic(r, False)
    if r.random() < 0.3:
        msg["provenance"] = {
            "tool": {"name": "acme", "version": "1.2.3"},
            "schema_version": "0.3.0",
            "input_digest": {"algorithm": "sha256", "value": "a" * 64},
        }
    if not valid:
        kind = r.randint(0, 2)
        if kind == 0:
            msg["diagnostics"] = "none"
        elif kind == 1:
            msg["provenance"] = {"tool": {"name": "acme"}, "schema_version": "0.3.0", "input_digest": {"algorithm": "md5", "value": "a" * 64}}
        else:
            msg["provenance"] = {"tool": {}, "schema_version": "0.3.0", "input_digest": {"algorithm": "sha256", "value": "abc"}}
    return msg


def gen_provenance(r, valid=True):
    msg = {"tool": {"name": "acme"}, "schema_version": "0.3.0", "input_digest": {"algorithm": "sha256", "value": "b" * 64}}
    if r.random() < 0.4:
        msg["tool"]["version"] = "1.0.0"
    if r.random() < 0.3:
        msg["produced_at"] = r.choice(TIMESTAMPS)
    if r.random() < 0.3:
        msg["correlation_id"] = rand_str(r, 6)
    if not valid:
        msg["input_digest"] = r.choice([{"algorithm": "sha256", "value": "nothex"}, {"algorithm": "md5", "value": "b" * 64}, {"algorithm": "sha256"}])
    return msg


def gen_envelope(r, valid=True):
    inner_kind = r.choice(["diagnostic", "log_event", "channel", "diagnostics"])
    inner = {
        "diagnostic": gen_diagnostic,
        "log_event": gen_log_event,
        "channel": gen_channel,
        "diagnostics": gen_diagnostics,
    }[inner_kind](r, r.random() < 0.85)
    msg = {"schema_version": "0.3.0", "message": inner}
    if r.random() < 0.6:
        msg["seq"] = r.randint(0, 100)
    if r.random() < 0.6:
        msg["timestamp"] = r.choice(TIMESTAMPS)
    if r.random() < 0.4:
        msg["correlation_id"] = rand_str(r, 6)
    if r.random() < 0.4:
        msg["process"] = {"pid": r.randint(0, 9999), "runtime": "ruby", "command": "acme build"}
    if not valid:
        kind = r.randint(0, 4)
        if kind == 0:
            msg.pop("message", None)
        elif kind == 1:
            msg["seq"] = -1
        elif kind == 2:
            msg["message"] = {"foo": "bar"}
        elif kind == 3:
            msg["process"] = {"pid": "42"}
        else:
            msg["message"] = r.choice([42, "text", None, []])
    return msg


def gen_policy(r, valid=True):
    msg = {"schema_version": "0.3.0"}
    if r.random() < 0.6:
        msg["filter"] = r.choice(["acme=warn", "acme.compile=debug", "*=error", "relaton.*=warn,metanorma.compile=debug"])
    if r.random() < 0.6:
        msg["routing"] = r.choice(["*=otlp://", "metanorma.validate=>sarif://,*=>otlp://"])
    if r.random() < 0.4:
        msg["escalations"] = [{"selector": r.choice(["acme", "*"]), "severity": r.choice(SEVERITIES)}]
    if r.random() < 0.4:
        msg["suppressions"] = [{"selector": r.choice(CODES), "owner": "ronald", "expires": r.choice(TIMESTAMPS)}]
    if r.random() < 0.4:
        msg["sampling"] = {"rate": r.choice([0, 0.25, 0.5, 1])}
    if r.random() < 0.4:
        msg["budget"] = {"max": r.randint(0, 100)}
    if not valid:
        kind = r.randint(0, 5)
        if kind == 0:
            msg["unknown_field"] = 1
        elif kind == 1:
            msg["sampling"] = {"rate": 2}
        elif kind == 2:
            msg["budget"] = {"max": -1}
        elif kind == 3:
            msg["escalations"] = [{"selector": "acme", "severity": "warn"}]
        elif kind == 4:
            msg["suppressions"] = [{"selector": "X", "owner": "r"}]
        else:
            msg["filter"] = ""
    return msg


GENERATORS = [gen_diagnostic, gen_log_event, gen_channel, gen_diagnostics, gen_provenance, gen_envelope, gen_policy]


def random_float(r):
    while True:
        value = struct.unpack(">d", r.getrandbits(64).to_bytes(8, "big"))[0]
        if math.isfinite(value):
            return value


def random_json(r, depth=0):
    if depth > 3:
        return r.choice([None, True, False, 0, 1, -1, 1.5, 1e21, 1e-7, 0.000001, random_float(r), "", rand_str(r, 8)])
    kind = r.randint(0, 7)
    if kind == 7:
        return random_float(r)
    if kind == 0:
        return {rand_word(r): random_json(r, depth + 1) for _ in range(r.randint(0, 4))}
    if kind == 1:
        return [random_json(r, depth + 1) for _ in range(r.randint(0, 4))]
    if kind == 2:
        return r.choice([0, -0.0, 1, -1, 1.5, 1e21, 1e-7, 0.000001, 2**53, -2**53 - 1, 12345678901234567890])
    if kind == 3:
        return r.choice([None, True, False])
    return "".join(r.choice(ALPHABET + "\"\\\n\t\x01") for _ in range(r.randint(0, 10)))


def parse_runtime_spec(spec):
    cwd = None
    command = spec
    if "::" in spec:
        cwd_part, command = spec.split("::", 1)
        cwd = os.path.abspath(cwd_part)
    return shlex.split(command), cwd


def run_cli(runtime, subcommand, file_path):
    argv, cwd = runtime
    proc = subprocess.run(
        argv + [subcommand, file_path],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return proc.returncode, proc.stdout, proc.stderr


def parse_violations(stdout, file_path):
    pairs = set()
    prefix = f"{file_path}: "
    for line in stdout.splitlines():
        if not line.startswith(prefix):
            continue
        rest = line[len(prefix):]
        if " [" not in rest:
            continue
        pointer, tail = rest.split(" [", 1)
        if "]" not in tail:
            continue
        keyword = tail.split("]", 1)[0]
        if pointer == "/":
            pointer = ""
        pairs.add((pointer, keyword))
    return pairs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20261230)
    parser.add_argument("--cases", type=int, default=40)
    parser.add_argument("--only", action="append", choices=RUNTIMES, default=None)
    for name in RUNTIMES:
        parser.add_argument(f"--{name}", default=os.environ.get(ENV_NAMES[name]))
    args = parser.parse_args()

    active = [name for name in RUNTIMES if (not args.only or name in args.only)]
    runtimes = {}
    missing = []
    for name in active:
        spec = getattr(args, name) or os.environ.get(ENV_NAMES[name])
        if not spec:
            missing.append(name)
        else:
            runtimes[name] = parse_runtime_spec(spec)
    if missing:
        sys.exit(
            "missing runtime CLI command(s) for: " + ", ".join(missing)
            + " (pass --ruby/--rs/--py/--ts/--go or set PRECONO_*_CLI)"
        )

    r = random.Random(args.seed)
    cases = []
    for index in range(args.cases):
        if index % 4 == 3:
            cases.append(("canonicalize", random_json(r)))
        else:
            gen = r.choice(GENERATORS)
            cases.append(("validate", gen(r, r.random() < 0.55)))

    failures = []
    with tempfile.TemporaryDirectory(prefix="precono-diff-") as tmp:
        path = os.path.join(tmp, "input.json")
        for index, (kind, value) in enumerate(cases):
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(value, handle, ensure_ascii=False)
            results = {}
            for name in active:
                try:
                    results[name] = run_cli(runtimes[name], kind, path)
                except subprocess.TimeoutExpired:
                    failures.append(f"case {index} ({kind}) {name}: timed out")
                    continue
            if len(results) < len(active):
                continue
            if kind == "validate":
                normalized = {
                    name: (code, parse_violations(stdout, path))
                    for name, (code, stdout, _stderr) in results.items()
                }
                reference = normalized[active[0]]
                for name in active[1:]:
                    if normalized[name] != reference:
                        failures.append(
                            f"case {index} validate mismatch between {active[0]} {sorted(reference[1])} (exit {reference[0]}) "
                            f"and {name} {sorted(normalized[name][1])} (exit {normalized[name][0]}); input={json.dumps(value, ensure_ascii=False)[:200]}"
                        )
            else:
                outputs = {name: stdout for name, (_code, stdout, _stderr) in results.items()}
                reference = outputs[active[0]]
                for name in active[1:]:
                    if outputs[name] != reference:
                        failures.append(
                            f"case {index} canonicalize mismatch between {active[0]} and {name}: "
                            f"{reference!r} != {outputs[name]!r}; input={json.dumps(value, ensure_ascii=False)[:200]}"
                        )

    if failures:
        print(f"differential_fuzz.py: {len(failures)} disagreement(s) across {len(cases)} cases")
        for failure in failures[:30]:
            print("  -", failure)
        return 1
    print(f"differential_fuzz.py: OK ({len(cases)} cases, {len(active)} runtime(s): {', '.join(active)}, seed {args.seed}, zero disagreements)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
