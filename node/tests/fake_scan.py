"""A stand-in for `agatha-scan index` and `agatha-scan eval` (node gate tests).

The real scanner indexes code with SCIP; this one reads the dependencies a
test commits in `deps.json` (a list of `[from, to]` paths) and evaluates
`must_not_depend` on them, with the real scanner's interface and output shape
(docs/specs/05-scanner-rules-gates.md, decisions 0079 and 0080):

- `index --repo DIR --commit SHA --out DIR` refuses a checkout that is not at
  the commit or has changes or untracked files, writes `index.scip` and
  `index.hash`, and prints the hash.
- `eval --index DIR --rules FILE --head SHA [--base SHA] --repo REPO` prints
  canonical JSON; a dependency counts when the base lacks it.

Every call is appended to the JSON lines file `$FAKE_SCAN_LOG` when it is set,
with the checkout's untracked files and the first directory on PATH (where the
real indexers find `python3`), so tests can see what was indexed and how.
"""

import fnmatch
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "0.1.0+lock.fake"
STRUCTURAL = ("must_not_depend", "only_via", "layers")


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def option(args: list[str], name: str) -> str | None:
    return args[args.index(name) + 1] if name in args else None


def git(cwd: str, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def log(entry: dict[str, Any]) -> None:
    path = os.environ.get("FAKE_SCAN_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def index(args: list[str]) -> int:
    repo, commit, out = option(args, "--repo"), option(args, "--commit"), option(args, "--out")
    assert repo and commit and out
    if git(repo, "rev-parse", "HEAD") != commit:
        print(f"agatha-scan: error: {repo} is not at {commit}", file=sys.stderr)
        return 1
    status = git(repo, "status", "--porcelain", "--untracked-files=all")
    first_on_path = os.environ.get("PATH", "").split(os.pathsep)[0]
    entry = {
        "command": "index",
        "repo": repo,
        "commit": commit,
        "status": status,
        "first_on_path": first_on_path,
    }
    if status:
        log(entry)
        print(f"agatha-scan: error: {repo} has changes or untracked files", file=sys.stderr)
        return 1
    deps_file = Path(repo) / "deps.json"
    deps = json.loads(deps_file.read_text()) if deps_file.exists() else []
    body = canonical(sorted(deps)).encode()
    target = Path(out)
    target.mkdir(parents=True)
    (target / "index.scip").write_bytes(body)
    digest = "sha256:" + hashlib.sha256(body).hexdigest()
    (target / "index.hash").write_text(digest + "\n")
    log({**entry, "hash": digest})
    print(digest)
    return 0


def read(index_dir: Path, commit: str) -> tuple[list[list[str]], str]:
    root = index_dir / commit
    deps = json.loads((root / "index.scip").read_text())
    return deps, (root / "index.hash").read_text().strip()


def evaluate(args: list[str]) -> int:
    index_dir = Path(option(args, "--index") or "")
    rules = json.loads(Path(option(args, "--rules") or "").read_text())
    head, base, repo = option(args, "--head"), option(args, "--base"), option(args, "--repo")
    assert head and repo
    log({"command": "eval", "head": head, "base": base, "rules": rules})
    head_deps, head_hash = read(index_dir, head)
    base_deps, base_hash = read(index_dir, base) if base else ([], "")
    output: dict[str, Any] = {"head": head, "head_index_hash": head_hash, "repo": repo}
    if base:
        output["base"] = base
        output["base_index_hash"] = base_hash
        both = f"{base_hash}\n{head_hash}\n".encode()
        output["index_hash"] = "sha256:" + hashlib.sha256(both).hexdigest()
    else:
        output["index_hash"] = head_hash
    violations = []
    versions = []
    ignored = []
    for version, rule in sorted(rules.items()):
        if rule.get("kind") not in STRUCTURAL:
            ignored.append({"rule": version, **({"kind": rule["kind"]} if "kind" in rule else {})})
            continue
        versions.append(version)
        if rule["kind"] != "must_not_depend":
            continue
        for source, target in head_deps:
            if [source, target] in base_deps:
                continue
            if fnmatch.fnmatch(source, rule["from"]) and fnmatch.fnmatch(target, rule["to"]):
                anchor = {"kind": "file", "repo": repo, "path": source, "commit": head, "line": 1}
                violations.append(
                    {
                        "rule": version,
                        "kind": "must_not_depend",
                        "reason": "reference",
                        "from": source,
                        "to": target,
                        "references": 1,
                        "anchors": [anchor],
                    }
                )
    output.update(
        scanner_version=VERSION,
        rule_versions=versions,
        ignored=ignored,
        result="failed" if violations else "passed",
        violations=sorted(violations, key=canonical),
    )
    print(canonical(output))
    return 0


def main(args: list[str]) -> int:
    if args == ["--version"]:
        print(f"agatha-scan {VERSION}")
        return 0
    if args and args[0] == "index":
        return index(args[1:])
    if args and args[0] == "eval":
        return evaluate(args[1:])
    print(f"agatha-scan: error: unexpected arguments {args}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
