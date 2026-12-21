"""The agatha-gate GitHub Action: evaluate a team's merge gates on a pull request.

Run by `action.yml` (docs/specs/05-scanner-rules-gates.md, "GitHub Action";
docs/decisions/0092). Standard library only, run with `python3 -I`.

`check` says whether the two secrets are there. Without them the Action does
nothing: a notice, exit 0 (a pull request from a fork gets no secrets).

`plan` reads the pull request from the event and writes the commits to
evaluate: the head, and as base its merge base with the base branch, so only
violations the pull request's own commits introduce count.

`run` makes a temporary node home with the CI node key, joins the team log over
SSH with the deploy key, evaluates each `merge` gate with `agatha gate eval`
(which signs `gate.evaluated` with the CI node key), pushes the log with
`agatha sync`, and reports: a job summary, one annotation per violation, the
outputs `result` and `evaluations`. It exits 1 when a gate fails or cannot be
evaluated. Nothing here computes state: the gates, their rules in force and the
results come from the node and core (CLAUDE.md, invariant 1).

The secrets reach only the processes that need them: the node key goes to
`agatha init` on stdin, the deploy key to a 0600 file that exists only while
`team join` and `sync` run. Every other process, among them the setup command
and the indexers that run in the pull request's checkouts, gets an environment
without them (docs/dogfood/risks.md, R3).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlsplit

TITLE = "agatha-gate"
SECRETS = ("AGATHA_GATE_NODE_KEY", "AGATHA_GATE_DEPLOY_KEY")
# GitHub's published SSH host key (https://api.github.com/meta, `ssh_keys`; fingerprint
# SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU, checked 2026-10-24). OpenSSH
# prefers the host key types it already knows, so the ed25519 key alone is enough.
GITHUB_KNOWN_HOSTS = (
    "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n"
)
MAX_ANNOTATIONS = 10  # error annotations GitHub shows per step; the summary lists them all
SHORT = 8  # hex digits of an id, as the node's CLI shows them


class Problem(Exception):
    """The Action cannot go on; the message says why (an error annotation)."""


def short(event_id: str) -> str:
    return event_id.removeprefix("sha256:")[:SHORT]


# -- workflow commands (https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands)


def escape_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def escape_property(text: str) -> str:
    return escape_data(text).replace(":", "%3A").replace(",", "%2C")


def command(name: str, message: str, **properties: str | int) -> str:
    """A workflow command line, escaped as @actions/core escapes it."""
    props = ",".join(f"{k}={escape_property(str(v))}" for k, v in properties.items())
    return f"::{name}{' ' + props if props else ''}::{escape_data(message)}"


def write_outputs(env: Mapping[str, str], values: Mapping[str, str]) -> None:
    target = env.get("GITHUB_OUTPUT")
    if not target:
        return
    with open(target, "a", encoding="utf-8") as f:
        for name, value in values.items():
            assert "\n" not in value
            f.write(f"{name}={value}\n")


def write_summary(env: Mapping[str, str], markdown: str) -> None:
    target = env.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as f:
            f.write(markdown)


# -- check ---------------------------------------------------------------------------


def check(env: Mapping[str, str], out: TextIO) -> int:
    missing = [name for name in SECRETS if not env.get(name, "").strip()]
    if missing:
        inputs = {"AGATHA_GATE_NODE_KEY": "node-key", "AGATHA_GATE_DEPLOY_KEY": "log-deploy-key"}
        names = " and ".join(inputs[m] for m in missing)
        print(
            command(
                "notice",
                f"No {names}: nothing was evaluated. The repository secrets are missing, "
                "or this pull request comes from a fork, which gets no secrets. "
                "Setup: integrations/github-action/README.md.",
                title=TITLE,
            ),
            file=out,
        )
    write_outputs(env, {"enabled": "false" if missing else "true"})
    return 0


# -- the pull request --------------------------------------------------------------


@dataclass(frozen=True)
class PullRequest:
    number: int
    head: str
    base: str  # the base branch's commit the event names
    base_ref: str


def pull_request(env: Mapping[str, str]) -> PullRequest | None:
    """The pull request of a `pull_request` event, else None."""
    if env.get("GITHUB_EVENT_NAME") not in ("pull_request", "pull_request_target"):
        return None
    path = env.get("GITHUB_EVENT_PATH")
    if not path:
        raise Problem("GITHUB_EVENT_PATH is not set")
    event = json.loads(Path(path).read_text(encoding="utf-8"))
    pr = event.get("pull_request")
    if not isinstance(pr, dict):
        return None
    return PullRequest(
        number=int(pr["number"]),
        head=str(pr["head"]["sha"]),
        base=str(pr["base"]["sha"]),
        base_ref=str(pr["base"]["ref"]),
    )


def git(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise Problem(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def merge_base(path: Path, pr: PullRequest, env: Mapping[str, str]) -> str:
    for sha in (pr.head, pr.base):
        if subprocess.run(
            ["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=path, env=env, check=False,
            capture_output=True,
        ).returncode != 0:  # fmt: skip
            raise Problem(
                f"commit {sha[:12]} is not in {path}: check out the repository with fetch-depth: 0"
            )
    return git(path, "merge-base", pr.base, pr.head, env=env)


def plan(env: Mapping[str, str], out: TextIO) -> int:
    pr = pull_request(env)
    if pr is None:
        print(command("notice", "Not a pull_request event: nothing to evaluate.", title=TITLE),
              file=out)  # fmt: skip
        write_outputs(env, {"pull-request": "false"})
        return 0
    path = Path(env.get("AGATHA_GATE_PATH") or env.get("GITHUB_WORKSPACE") or ".")
    base = merge_base(path, pr, child_env(env))
    write_outputs(
        env, {"pull-request": "true", "number": str(pr.number), "head": pr.head, "base": base}
    )
    return 0


# -- the node ------------------------------------------------------------------------


def child_env(env: Mapping[str, str]) -> dict[str, str]:
    """The environment of every process the Action starts: no secrets, no runner tokens."""
    return {
        k: v
        for k, v in env.items()
        if k not in SECRETS and not k.startswith("ACTIONS_") and k != "GITHUB_TOKEN"
    }


@dataclass
class Settings:
    node_key: str
    deploy_key: str
    log_remote: str
    person: str
    node: str
    repo: str
    path: Path
    work: Path
    agatha: list[str]
    gates: list[str]
    scanner: str | None
    setup: str | None
    bin_dir: str | None
    indexes: str | None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        def need(name: str) -> str:
            value = env.get(name, "").strip()
            if not value:
                raise Problem(f"{name} is not set")
            return value

        temp = need("RUNNER_TEMP")
        return cls(
            node_key=need("AGATHA_GATE_NODE_KEY"),
            deploy_key=need("AGATHA_GATE_DEPLOY_KEY"),
            log_remote=need("AGATHA_GATE_LOG_REMOTE"),
            person=need("AGATHA_GATE_PERSON"),
            node=env.get("AGATHA_GATE_NODE", "").strip() or "n_ci",
            repo=env.get("AGATHA_GATE_REPO", "").strip() or repo_slug(env),
            path=Path(env.get("AGATHA_GATE_PATH") or env.get("GITHUB_WORKSPACE") or "."),
            work=Path(temp) / "agatha-gate",
            agatha=shlex.split(env.get("AGATHA_GATE_AGATHA", "").strip() or "agatha"),
            gates=env.get("AGATHA_GATE_GATES", "").split(),
            scanner=env.get("AGATHA_GATE_SCANNER", "").strip() or None,
            setup=env.get("AGATHA_GATE_SETUP", "").strip() or None,
            bin_dir=env.get("AGATHA_GATE_BIN_DIR", "").strip() or None,
            indexes=env.get("AGATHA_GATE_INDEXES", "").strip() or None,
        )


def repo_slug(env: Mapping[str, str]) -> str:
    """`github.com/<owner>/<name>`, lowercase, as `agatha repo link` writes it."""
    host = urlsplit(env.get("GITHUB_SERVER_URL") or "https://github.com").hostname
    name = env.get("GITHUB_REPOSITORY", "")
    if not host or "/" not in name:
        raise Problem("cannot tell the repository: set the repo input")
    return f"{host}/{name}".lower()


@dataclass
class Node:
    """A temporary node home driven through the `agatha` command line."""

    settings: Settings
    env: dict[str, str]

    @property
    def home(self) -> Path:
        return self.settings.work / "home"

    def run(
        self, *args: str, stdin: str | None = None, extra: Mapping[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        argv = [*self.settings.agatha, "--home", str(self.home), *args]
        return subprocess.run(
            argv, input=stdin, env={**self.env, **(extra or {})}, capture_output=True,
            text=True, check=False,
        )  # fmt: skip

    def must(
        self, *args: str, stdin: str | None = None, extra: Mapping[str, str] | None = None
    ) -> str:
        done = self.run(*args, stdin=stdin, extra=extra)
        if done.returncode != 0:
            said = (done.stderr or done.stdout).strip()
            raise Problem(f"agatha {' '.join(args[:2])} failed: {said}")
        return done.stdout

    def select(self, joined: str) -> None:
        """Act on the team just joined in every later command, whatever project the
        checkout's `.agatha/repo.toml` names (spec 08, "Project selection")."""
        found = re.search(r"^joined team ([^\s;]+)", joined, re.MULTILINE)
        if found is None:
            raise Problem("agatha team join printed no team")
        self.env["AGATHA_PROJECT"] = found.group(1)

    def init(self) -> str:
        """Create the node with the CI node key; its key id."""
        printed = self.must("init", "--node", self.settings.node, "--key-file", "-",
                            stdin=self.settings.node_key)  # fmt: skip
        found = re.search(r"^node key (\S+):", printed, re.MULTILINE)
        if found is None:
            raise Problem("agatha init printed no node key")
        return found.group(1)


@contextmanager
def deploy_key(work: Path, key: str) -> Iterator[dict[str, str]]:
    """The environment for git over SSH with the deploy key; the key file only meanwhile."""
    ssh = work / "ssh"
    ssh.mkdir(mode=0o700, parents=True, exist_ok=True)
    known = ssh / "known_hosts"
    known.write_text(GITHUB_KNOWN_HOSTS, encoding="ascii")
    path = ssh / "deploy_key"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(key.replace("\r\n", "\n").strip() + "\n")  # OpenSSH wants the final newline
    command_line = " ".join(
        [
            "ssh",
            "-i", shlex.quote(str(path)),
            "-o", "IdentitiesOnly=yes",
            "-o", f"UserKnownHostsFile={shlex.quote(str(known))}",
            "-o", "StrictHostKeyChecking=yes",
            "-o", "BatchMode=yes",
        ]
    )  # fmt: skip
    try:
        yield {"GIT_SSH_COMMAND": command_line}
    finally:
        path.unlink(missing_ok=True)


# -- gates ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Skipped:
    gate: str
    reason: str


def select_gates(
    doc: Mapping[str, Any], wanted: Sequence[str], key: str
) -> tuple[list[str], list[Skipped]]:
    """The gates to evaluate: `wanted` (ids or prefixes), else every `merge` gate.

    A strict gate that does not list this node's key would reject its evaluation
    (decision 0084), and a replaced gate counts at no point: each is skipped, with
    the reason.
    """
    gates: Mapping[str, Any] = doc["gates"]
    if wanted:
        chosen = []
        for text in wanted:
            prefix = text.lower().removeprefix("sha256:")
            found = sorted(g for g in gates if g.removeprefix("sha256:").startswith(prefix))
            if len(found) != 1:
                what = "no gate" if not found else "several gates"
                raise Problem(f"{what} {text} in team {doc.get('team')}")
            chosen.append(found[0])
    else:
        chosen = sorted(g for g, d in gates.items() if d["point"] == "merge")
    selected, skipped = [], []
    for gate in dict.fromkeys(chosen):
        configured = gates[gate]
        if configured.get("replaced_by"):
            # A replaced gate counts at no point (SPEC section 8, "Gates").
            by = ", ".join(g.removeprefix("sha256:")[:12] for g in configured["replaced_by"])
            skipped.append(Skipped(gate, f"replaced by {by}"))
        elif configured["strict"] and key not in configured.get("evaluators", ()):
            skipped.append(Skipped(gate, f"strict gate; {key} is not one of its evaluators"))
        else:
            selected.append(gate)
    return selected, skipped


def check_key(doc: Mapping[str, Any], key: str) -> None:
    """Problem unless the CI node key is registered and not revoked: its events would not count."""
    registered = doc["keys"].get(key)
    if registered is None:
        raise Problem(
            f"the CI node key {key} is not registered in team {doc.get('team')}: "
            "a person signs its key.registered first (integrations/github-action/README.md)"
        )
    if "revoked_by" in registered:
        raise Problem(f"the CI node key {key} was revoked by {short(registered['revoked_by'])}")


@dataclass
class Outcome:
    """One gate's evaluation: what `agatha gate eval --json` said, or why it said nothing."""

    gate: str
    point: str
    result: str  # passed, failed or error
    evaluation: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    signals: list[str] = field(default_factory=list)
    error: str | None = None
    notes: list[str] = field(default_factory=list)


def evaluate(
    node: Node, doc: Mapping[str, Any], gate: str, pr: int, head: str, base: str
) -> Outcome:
    s = node.settings
    argv = [
        "gate", "eval", "--gate", gate, "--pr", str(pr), "--repo", s.repo,
        "--path", str(s.path), "--base", base, "--head", head, "--json",
    ]  # fmt: skip
    for option, value in (
        ("--scanner", s.scanner),
        ("--setup", s.setup),
        ("--bin-dir", s.bin_dir),
        ("--indexes", s.indexes),
    ):
        if value:
            argv += [option, value]
    done = node.run(*argv)
    point = str(doc["gates"][gate]["point"])
    notes = [line for line in done.stderr.splitlines() if line.strip()]
    try:
        shown = json.loads(done.stdout)
    except ValueError:
        shown = None
    if not isinstance(shown, dict) or not isinstance(shown.get("data"), dict):
        said = "\n".join(notes) or f"agatha gate eval exited with {done.returncode}"
        return Outcome(gate, point, "error", error=said)
    data: dict[str, Any] = shown["data"]
    if shown.get("evaluation") is None:
        said = "\n".join(notes) or "the evaluation was not emitted"
        return Outcome(gate, point, "error", data=data, error=said, notes=notes)
    return Outcome(
        gate, point, str(data["result"]), evaluation=str(shown["evaluation"]), data=data,
        signals=list(shown.get("signals", [])), notes=notes,
    )  # fmt: skip


# -- the report ---------------------------------------------------------------------


def head_file(violation: Mapping[str, Any]) -> tuple[str, int] | None:
    for anchor in violation.get("anchors", []):
        if isinstance(anchor, dict) and anchor.get("kind") == "file" and "path" in anchor:
            return str(anchor["path"]), int(anchor.get("line", 1))
    return None


def describe(violation: Mapping[str, Any]) -> str:
    """One line for a violation: structural ones by their dependency, others by reason."""
    kind = str(violation.get("kind", "rule"))
    if "from" in violation and "to" in violation:
        text = f"{kind}: {violation['from']} -> {violation['to']}"
        if "from_layer" in violation:
            text += f" (layer {violation['from_layer']} -> {violation['to_layer']})"
        return text
    text = f"{kind}: {violation.get('reason', 'violated')}"
    if "found" in violation:
        text += f" (found {violation['found']})"
    return text


def annotation_lines(outcomes: Sequence[Outcome], skipped: Sequence[Skipped]) -> list[str]:
    lines: list[str] = []
    errors: list[str] = []
    for outcome in outcomes:
        if outcome.result == "error":
            errors.append(command("error", f"gate {short(outcome.gate)}: {outcome.error}",
                                  title=f"{TITLE}: not evaluated"))  # fmt: skip
            continue
        for violation in outcome.data.get("violations", []):
            message = (
                f"{describe(violation)} breaks rule {short(str(violation.get('rule', '')))} "
                f"of the {outcome.point} gate {short(outcome.gate)}"
            )
            where = head_file(violation)
            title = f"{TITLE}: {violation.get('kind', 'rule')}"
            if where is None:
                errors.append(command("error", message, title=title))
            else:
                errors.append(command("error", message, file=where[0], line=where[1],
                                      title=title))  # fmt: skip
    if len(errors) > MAX_ANNOTATIONS:
        rest = len(errors) - (MAX_ANNOTATIONS - 1)
        errors = errors[: MAX_ANNOTATIONS - 1]
        errors.append(command("error", f"{rest} more: see the job summary", title=TITLE))
    lines += errors
    for skip in skipped:
        lines.append(command("notice", f"gate {short(skip.gate)} skipped: {skip.reason}",
                             title=TITLE))  # fmt: skip
    return lines


def verdict(outcomes: Sequence[Outcome]) -> str:
    if not outcomes:
        return "skipped"
    if all(o.result == "passed" for o in outcomes):
        return "passed"
    return "failed"


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def summary(
    outcomes: Sequence[Outcome],
    skipped: Sequence[Skipped],
    *,
    pr: int,
    head: str,
    base: str,
    base_ref: str,
    repo: str,
    key: str,
    synced: bool,
) -> str:
    result = verdict(outcomes)
    lines = [
        f"## Agatha gate: {result}",
        "",
        f"Pull request #{pr} of `{repo}` at `{head[:12]}`, against `{base[:12]}` "
        f"(merge base with `{cell(base_ref)}`): only violations its own commits introduce count.",
        "",
    ]
    if outcomes:
        lines += [
            "| Gate | Point | Result | Violations | Evaluation |",
            "| --- | --- | --- | --- | --- |",
        ]
        for o in outcomes:
            count = len(o.data.get("violations", [])) if o.result != "error" else "-"
            evaluation = f"`{short(o.evaluation)}`" if o.evaluation else "not emitted"
            lines.append(f"| `{short(o.gate)}` | {o.point} | {o.result} | {count} | {evaluation} |")
        lines.append("")
    for o in outcomes:
        if o.result == "error":
            lines += [f"### Gate `{short(o.gate)}` not evaluated", "", "```", o.error or "", "```",
                      ""]  # fmt: skip
            continue
        violations = o.data.get("violations", [])
        if not violations:
            continue
        lines += [f"### Violations of gate `{short(o.gate)}`", ""]
        for v in violations:
            where = head_file(v)
            at = f" at `{cell(where[0])}:{where[1]}`" if where else ""
            lines.append(f"- {cell(describe(v))}{at} (rule `{short(str(v.get('rule', '')))}`)")
        lines.append("")
    for skip in skipped:
        lines.append(f"- Gate `{short(skip.gate)}` skipped: {cell(skip.reason)}.")
    if skipped:
        lines.append("")
    emitted = [o for o in outcomes if o.evaluation]
    if emitted:
        signals = [s for o in outcomes for s in o.signals]
        pushed = "pushed to the team log" if synced else "NOT pushed to the team log"
        text = f"Signed by the CI node key `{key}` and {pushed}."
        if signals:
            text += " Dispute signals raised: " + ", ".join(f"`{short(s)}`" for s in signals) + "."
        lines += [text, ""]
    return "\n".join(lines)


# -- run -----------------------------------------------------------------------------


def run(env: Mapping[str, str], out: TextIO) -> int:
    try:
        return _run(env, out)
    except Problem as exc:
        print(command("error", str(exc), title=TITLE), file=out)
        write_outputs(env, {"result": "error", "evaluations": ""})
        return 1


def _run(env: Mapping[str, str], out: TextIO) -> int:
    missing = [name for name in SECRETS if not env.get(name, "").strip()]
    if missing:
        return check(env, out)
    pr = pull_request(env)
    if pr is None:
        return plan(env, out)
    settings = Settings.from_env(env)
    clean = child_env(env)
    base = merge_base(settings.path, pr, clean)
    if settings.work.exists():
        shutil.rmtree(settings.work)
    settings.work.mkdir(parents=True)
    node = Node(settings, clean)
    try:
        key = node.init()
        with deploy_key(settings.work, settings.deploy_key) as ssh:
            joined = node.must("team", "join", "--log-remote", settings.log_remote,
                               "--person", settings.person, extra=ssh)  # fmt: skip
        node.select(joined)
        doc = json.loads(node.must("state"))
        selected, skipped = select_gates(doc, settings.gates, key)
        if not selected:
            message = "No merge gate to evaluate in team " + str(doc.get("team"))
            print(command("notice", message + ".", title=TITLE), file=out)
            print("\n".join(annotation_lines([], skipped)), file=out)
            write_summary(env, summary([], skipped, pr=pr.number, head=pr.head, base=base,
                                       base_ref=pr.base_ref, repo=settings.repo, key=key,
                                       synced=False))  # fmt: skip
            write_outputs(env, {"result": "skipped", "evaluations": ""})
            return 0
        check_key(doc, key)
        outcomes = [evaluate(node, doc, g, pr.number, pr.head, base) for g in selected]
        synced = False
        if any(o.evaluation for o in outcomes):
            with deploy_key(settings.work, settings.deploy_key) as ssh:
                done = node.run("sync", extra=ssh)
            synced = done.returncode == 0
            if not synced:
                said = (done.stderr or done.stdout).strip()
                print(command("error", f"agatha sync failed: {said}", title=TITLE), file=out)
        for o in outcomes:
            for note in o.notes:
                print(note, file=out)
        lines = annotation_lines(outcomes, skipped)
        if lines:
            print("\n".join(lines), file=out)
        write_summary(env, summary(outcomes, skipped, pr=pr.number, head=pr.head, base=base,
                                   base_ref=pr.base_ref, repo=settings.repo, key=key,
                                   synced=synced))  # fmt: skip
        result = verdict(outcomes) if synced else "failed"
        evaluations = " ".join(o.evaluation for o in outcomes if o.evaluation)
        write_outputs(env, {"result": result, "evaluations": evaluations})
        return 0 if result == "passed" else 1
    finally:
        shutil.rmtree(settings.work, ignore_errors=True)


def main(argv: Sequence[str], env: Mapping[str, str], out: TextIO = sys.stdout) -> int:
    commands = {"check": check, "plan": plan, "run": run}
    if len(argv) != 1 or argv[0] not in commands:
        print(f"usage: agatha_gate.py {{{'|'.join(commands)}}}", file=sys.stderr)
        return 2
    try:
        return commands[argv[0]](env, out)
    except Problem as exc:
        print(command("error", str(exc), title=TITLE), file=out)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
