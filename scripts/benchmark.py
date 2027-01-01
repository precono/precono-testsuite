#!/usr/bin/env python3
"""Cross-runtime benchmark harness with per-invocation time budgets.

Runs `validate` and `canonicalize` through each configured runtime CLI over a
deterministic set of generated documents and reports per-runtime timings. Exits
non-zero when any invocation exceeds the generous per-invocation budget.

Runtime commands use the same `DIR::COMMAND` spec as differential_fuzz.py and
honour the same PRECONO_*_CLI environment variables.

Usage:
  python3 scripts/benchmark.py --cases 20 \
    --ruby "rt-ruby::ruby -Ilib bin/precono" \
    --rs "rt-rs::./target/debug/precono" \
    --py "rt-py::env PYTHONPATH=src python -m precono" \
    --ts "rt-ts::node dist/cli.js" \
    --go "rt-go::./bin/precono"
"""

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time

RUNTIMES = ["ruby", "rs", "py", "ts", "go"]
ENV_NAMES = {
    "ruby": "PRECONO_RUBY_CLI",
    "rs": "PRECONO_RS_CLI",
    "py": "PRECONO_PY_CLI",
    "ts": "PRECONO_TS_CLI",
    "go": "PRECONO_GO_CLI",
}


def parse_runtime_spec(spec):
    cwd = None
    command = spec
    if "::" in spec:
        cwd_part, command = spec.split("::", 1)
        cwd = os.path.abspath(cwd_part)
    return shlex.split(command), cwd


def make_cases(count):
    cases = []
    for index in range(count):
        if index % 2 == 0:
            document = {
                "index": index,
                "unicode": "héllo 😀" * (1 + index % 4),
                "nested": {"values": [index, -index, 1.5, 1e21, True, None]},
                "items": [{"n": n, "s": f"value-{n}-é"} for n in range(1 + index % 8)],
            }
            cases.append(("canonicalize", document))
        else:
            diagnostics = []
            for n in range(1 + index % 10):
                diagnostics.append(
                    {
                        "schema_version": "0.3.0",
                        "code": "ACME_PARSE_ERROR",
                        "severity": "error",
                        "message": f"Unexpected token at line {n + 1} — é😀",
                        "source": "acme",
                        "location": {
                            "artifact": f"sources/file-{n}.adoc",
                            "range": {
                                "start": {"line": n + 1, "column": 1},
                                "end": {"line": n + 1, "column": 5},
                            },
                        },
                    }
                )
            cases.append(("validate", {"schema_version": "0.3.0", "diagnostics": diagnostics}))
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cases", type=int, default=20)
    parser.add_argument("--max-seconds", type=float, default=3.0)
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
            "missing runtime CLI command(s) for: "
            + ", ".join(missing)
            + " (pass --ruby/--rs/--py/--ts/--go or set PRECONO_*_CLI)"
        )

    cases = make_cases(args.cases)
    failures = []
    results = {}
    with tempfile.TemporaryDirectory(prefix="precono-bench-") as tmp:
        path = os.path.join(tmp, "input.json")
        for kind, document in cases:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(document, handle, ensure_ascii=False)
            for name, (argv, cwd) in runtimes.items():
                started = time.perf_counter()
                proc = subprocess.run(
                    argv + [kind, path],
                    cwd=cwd,
                    capture_output=True,
                    text=True,
                    timeout=max(30.0, args.max_seconds * 10),
                )
                elapsed = time.perf_counter() - started
                bucket = results.setdefault(
                    name,
                    {k: {"total": 0.0, "max": 0.0, "count": 0} for k in ("validate", "canonicalize")},
                )[kind]
                bucket["total"] += elapsed
                bucket["max"] = max(bucket["max"], elapsed)
                bucket["count"] += 1
                if proc.returncode != 0:
                    failures.append(f"{name} {kind}: exited {proc.returncode}: {proc.stderr.strip()[:160]}")
                if elapsed > args.max_seconds:
                    failures.append(
                        f"{name} {kind}: {elapsed:.3f}s exceeds budget {args.max_seconds:.1f}s"
                    )

    print(f"{'runtime':8} {'op':12} {'cases':>5} {'total_s':>9} {'mean_s':>9} {'max_s':>9}")
    for name in active:
        for kind in ("validate", "canonicalize"):
            bucket = results[name][kind]
            mean = bucket["total"] / bucket["count"] if bucket["count"] else 0.0
            print(
                f"{name:8} {kind:12} {bucket['count']:5d} "
                f"{bucket['total']:9.3f} {mean:9.3f} {bucket['max']:9.3f}"
            )
    if failures:
        print(f"benchmark.py: {len(failures)} failure(s)")
        for failure in failures[:20]:
            print("  -", failure)
        return 1
    total_invocations = sum(
        results[name][kind]["count"] for name in active for kind in ("validate", "canonicalize")
    )
    print(
        f"benchmark.py: OK ({total_invocations} invocations, "
        f"per-invocation budget {args.max_seconds:.1f}s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
