"""Run the jonq CLI on local exports. See CONTRIBUTIONS.md for input commands."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]


def run(path, query, *options):
    return subprocess.run(
        [sys.executable, "-m", "jonq", str(path), query, *options],
        cwd=ROOT, capture_output=True, timeout=90,
    )


def check_rows(path, query, expected, *, stream=False):
    """Check every output row, including order and JSON types such as false vs 0."""
    options = ("--stream", "--format", "jsonl") if stream else ()
    result = run(path, query, *options)
    if result.returncode or result.stderr:
        raise RuntimeError(f"{result.args!r} exited {result.returncode}: {result.stderr.decode()}")
    if stream:
        actual = [json.loads(line) for line in result.stdout.splitlines()]
    else:
        actual = json.loads(result.stdout)
    if not isinstance(actual, list) or len(actual) != len(expected):
        raise AssertionError(f"{query}: expected {len(expected)} rows, got {len(actual)}")
    for i, (got, want) in enumerate(zip(actual, expected)):
        if json.dumps(got, sort_keys=True) != json.dumps(want, sort_keys=True):
            raise AssertionError(f"{query} row {i}: expected {want!r}, got {got!r}")
    print(f"Matched {len(actual)} rows ({'stream' if stream else 'batch'})  {query}")


def check_packages(catalog):
    """Compare an entire Homebrew formula catalog with its source records."""
    formulae = json.loads(catalog["payload"])["formulae"]
    commands = []
    licenses = []
    for key, entry in formulae.items():
        commands.extend({"package": key, "command": cmd} for cmd in entry.get("executables", []))
        license_info = entry["license"]
        choices = license_info.get(":any_of", []) if isinstance(license_info, dict) else []
        licenses.append({"key": key, "first": choices[0] if choices else None})

    if not commands or all(f.get("executables") for f in formulae.values()):
        raise ValueError("Need formulae both with and without executables")
    if not any(r["first"] is not None for r in licenses) or not any(
        isinstance(f["license"], str) for f in formulae.values()
    ):
        raise ValueError("Need both string licenses and licenses with alternatives")

    with TemporaryDirectory() as directory:
        source = Path(directory) / "formulae.json"
        # Only wrap the map entries as rows. Keep all original fields and types.
        rows = [{"key": key, "value": value} for key, value in formulae.items()]
        source.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        for stream in (False, True):
            check_rows(
                source, "select key as package, value.executables[] as command from []",
                commands, stream=stream,
            )
            check_rows(
                source, 'select key, value.license.":any_of"[0] as first',
                licenses, stream=stream,
            )

        # Interrupt the same file just before its closing bracket, after many valid chunks.
        with source.open("r+b") as fp:
            fp.truncate(source.stat().st_size - 1)
        export = Path(directory) / "results.json"
        export.write_bytes(b"previous export\n")
        for options in (("--limit", "1"), ("--out", str(export))):
            result = run(source, "select key", "--stream", *options)
            if result.returncode == 0 or b"Invalid JSON" not in result.stderr or result.stdout:
                raise AssertionError(f"Expected a clean input error: {result.stderr!r}")
            if export.read_bytes() != b"previous export\n":
                raise AssertionError("Interrupted input overwrote an existing export")
        print("Rejected the truncated catalog without publishing partial results")


def check_pulls(path, pulls):
    """Use GitHub's author and merge timestamps to compute the summary directly."""
    groups = defaultdict(list)
    for pr in pulls:
        groups[pr["user"]["login"]].append(pr)
    expected = [
        {
            "author": login,
            "opened": len(group),
            "merged": sum(pr.get("merged_at") is not None for pr in group),
            "latest": max(pr["created_at"] for pr in group),
        }
        for login, group in sorted(groups.items())
    ]
    check_rows(
        path, "select user.login as author, count(*) as opened, count(merged_at) as merged, "
        "max(created_at) as latest group by user.login sort author", expected,
    )
    check_rows(path, "select id, user.id", [
        {"id": pr["id"], "user.id": pr["user"]["id"]} for pr in pulls
    ], stream=True)


def check_pip(path, report):
    metadata = [r["metadata"] for r in report["installed"]]
    check_rows(
        path, "select metadata.name from installed where metadata.classifier[] contains 'Python'",
        [{"name": m["name"]} for m in metadata if any("Python" in c for c in m.get("classifier", []))],
    )
    check_rows(
        path, "select metadata.name, metadata.requires_dist[] as dependency from installed",
        [{"name": m["name"], "dependency": d} for m in metadata for d in m.get("requires_dist", [])],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=["packages", "pulls", "pip"])
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    path = args.source.resolve()
    raw = path.read_bytes()
    print(f"{path.name}  sha256={hashlib.sha256(raw).hexdigest()}")
    data = json.loads(raw)
    if args.kind == "packages":
        check_packages(data)
    elif args.kind == "pulls":
        check_pulls(path, data)
    else:
        check_pip(path, data)


if __name__ == "__main__":
    main()
