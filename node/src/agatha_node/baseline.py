"""`agatha baseline graph`: a repository's dependency summary (decision 0136).

`agatha-scan index` indexes a clean checkout of the repository at a commit and
`agatha-scan graph` prints its file graph (decision 0077). `summarize` turns
that graph into what a person or an agent reads first about a repository: its
top-level modules, candidate layers, the heaviest dependencies, cycles and
external packages. It reads only the graph: the same graph gives the same
summary, byte for byte.

A module is a directory at the depth that names a part of the code (decision
0187, amending 0136): the first directories below the directories every indexed
file shares (`shop/api` when every file is under `shop/`), and below any
wrapper directory among them (`src/` holding only `src/<package>/` and maybe an
`__init__.py`, or a package whose subpackages hold its code, as a Django project
package with `urls.py`, `asgi.py` and `wsgi.py` beside its apps). Files directly in a
directory whose subdirectories are modules form the module named after it (`.`
at the root). `.agatha/baseline.toml`, committed in the repository, may list
`module_roots`: directory globs that are modules, over the automatic rule. The
summary is written as JSON and Markdown, by default to `.agatha/baseline/` in
the repository, where `agatha_repo_summary` reads it for agents.
"""

from __future__ import annotations

import json
import re
import tempfile
import tomllib
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from agatha_node import gates
from agatha_node import scanner as scan
from agatha_node.gitcmd import GitError, git

FORMAT = 1
DIRECTORY = Path(".agatha") / "baseline"
JSON_NAME = "graph.json"
CONFIG = Path(".agatha") / "baseline.toml"
PACKAGE_MARKERS = frozenset({"__init__.py"})
CONCENTRATION = 0.9  # share of a package's files in its subpackages to split it
TOP = 10
EXTERNAL = "external:"


class BaselineError(Exception):
    """The repository could not be indexed or graphed; the message says why."""


# -- the graph ------------------------------------------------------------------------


def graph_at(
    binary: Path, path: Path, commit: str, setup: str | None = None, bin_dir: str | None = None
) -> tuple[dict[str, Any], list[str]]:
    """The scanner's graph of `path` at `commit`, and its notes.

    The commit is indexed in a clean temporary checkout, as gates do
    (`gates.checkouts`), so the developer's checkout may be dirty or elsewhere.
    """
    try:
        with (
            tempfile.TemporaryDirectory(prefix="agatha-baseline-") as tmp,
            gates.checkouts(path, [commit], setup) as trees,
        ):
            tree = trees[commit]
            index = Path(tmp) / "index"
            env = gates.index_env(tree, commit, bin_dir)
            made = scan.run(
                binary, "index", "--repo", str(tree), "--commit", commit, "--out", str(index),
                env=env,
            )  # fmt: skip
            printed = scan.run(binary, "graph", "--index", str(index))
    except (gates.GateError, scan.ScannerError, GitError) as exc:
        raise BaselineError(str(exc)) from exc
    try:
        graph = json.loads(printed.stdout)
    except ValueError as exc:
        raise BaselineError(f"{binary} graph printed no JSON") from exc
    if not isinstance(graph, dict) or not isinstance(graph.get("edges"), list):
        raise BaselineError(f"{binary} graph printed no graph")
    return graph, made.notes + printed.notes


# -- the summary ----------------------------------------------------------------------


def _segment(glob: str) -> re.Pattern[str]:
    return re.compile(
        "".join("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c) for c in glob)
    )


def matches(glob: str, path: str) -> bool:
    """Whether the `/`-separated `path` matches a path glob as the scanner reads it
    (`scanner/src/pattern.rs`): `*` and `?` stay in one segment, a `**` segment
    matches zero or more segments, everything else is literal."""

    def match(g: Sequence[str], p: Sequence[str]) -> bool:
        if not g:
            return not p
        if g[0] == "**":
            return any(match(g[1:], p[skip:]) for skip in range(len(p) + 1))
        return bool(p) and _segment(g[0]).fullmatch(p[0]) is not None and match(g[1:], p[1:])

    return match(glob.split("/"), path.split("/"))


class _Tree:
    """The directories of the indexed files: each one's files and subdirectories."""

    def __init__(self, paths: Iterable[str]) -> None:
        self.files: dict[str, set[str]] = defaultdict(set)
        self.children: dict[str, set[str]] = defaultdict(set)
        self.count: Counter[str] = Counter()  # indexed files at any depth below
        for path in paths:
            parts = path.split("/")
            self.files["/".join(parts[:-1])].add(parts[-1])
            for n in range(len(parts)):
                self.count["/".join(parts[:n])] += 1
            for n in range(len(parts) - 1):
                self.children["/".join(parts[:n])].add("/".join(parts[: n + 1]))

    def directories(self) -> set[str]:
        return (
            set(self.files) | set(self.children) | {c for cs in self.children.values() for c in cs}
        )

    def is_package(self, directory: str) -> bool:
        return bool(self.files.get(directory, set()) & PACKAGE_MARKERS)

    def passes_through(self, directory: str) -> bool:
        """Whether a chain goes on below `directory`: its own files are package markers
        at most (`src/__init__.py`), and it has one subdirectory."""
        files = self.files.get(directory, set())
        return files <= PACKAGE_MARKERS and len(self.children.get(directory, ())) == 1

    def concentrates(self, directory: str) -> bool:
        """Whether a package's subpackages hold its code: two or more of them, with at
        least `CONCENTRATION` of its files (a Django project package: `urls.py`,
        `asgi.py`, `wsgi.py` beside its apps)."""
        if not self.is_package(directory):
            return False
        packages = [c for c in self.children.get(directory, ()) if self.is_package(c)]
        inside = sum(self.count[c] for c in packages)
        return len(packages) >= 2 and inside >= CONCENTRATION * self.count[directory]

    def is_wrapper(self, directory: str, below_package: bool) -> bool:
        """Whether a directory's modules are taken below it: a chain goes on below it;
        or, when no package above it was split already (a domain's own subpackages
        stay in the domain), it is a package with only `__init__.py` and
        subdirectories, or one whose subpackages hold its code."""
        if self.passes_through(directory):
            return True
        if below_package:
            return False
        files = self.files.get(directory, set())
        only_markers = bool(files) and files <= PACKAGE_MARKERS and bool(self.children[directory])
        return only_markers or self.concentrates(directory)


def module_directories(paths: Iterable[str], roots: Sequence[str] = ()) -> dict[str, str]:
    """Each directory that is a module, and the directory whose subdirectories are
    modules ("split"), as `{directory: "module" | "split"}`.

    The root is split after the directories every file shares; a subdirectory of a
    split directory is a module unless it is a wrapper, which is split after its
    chain of single subdirectories. Directories of a chain with their own files
    (`src/__init__.py`) are split too: those files form their module. A directory
    matching one of `roots` (the outermost) is a module, and every directory above
    one is split.
    """
    tree = _Tree(paths)
    dirs = tree.directories()
    matched = {d for d in dirs if d and any(matches(g, d) for g in roots)}
    above = {d.rsplit("/", n)[0] for d in matched for n in range(1, d.count("/") + 1)}
    above |= {""} if matched else set()
    kinds: dict[str, str] = {}

    def chain_end(directory: str) -> str:
        while tree.passes_through(directory):
            [child] = tree.children[directory]
            if child in matched:
                break
            if tree.files.get(directory):
                kinds[directory] = "split"
            directory = child
        return directory

    def place(directory: str, split: bool, below_package: bool) -> None:
        if not split:
            kinds[directory] = "module"
            return
        end = chain_end(directory)
        kinds[end] = "split"
        below = below_package or tree.is_package(end)
        for child in sorted(tree.children.get(end, ())):
            if child in matched:
                kinds[child] = "module"
            else:
                place(child, child in above or tree.is_wrapper(child, below), below)

    place("", True, False)
    return kinds


def module_of(path: str, kinds: Mapping[str, str]) -> str:
    """The module of a file: its deepest directory that is a module or split."""
    parts = path.split("/")
    for n in range(len(parts) - 1, -1, -1):
        directory = "/".join(parts[:n])
        if directory in kinds:
            return directory or "."
    return "."


def module_roots_at(path: Path, commit: str) -> list[str]:
    """`module_roots` of `.agatha/baseline.toml` at `commit`; none without the file."""
    try:
        text = git(path, "show", f"{commit}:{CONFIG.as_posix()}")
    except GitError:
        return []
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise BaselineError(f"{CONFIG} at {commit[:12]} is not TOML: {exc}") from exc
    roots = doc.get("module_roots", [])
    if not isinstance(roots, list) or not all(isinstance(r, str) and r for r in roots):
        raise BaselineError(f"{CONFIG}: module_roots is not a list of directory globs")
    for root in roots:
        if (
            root.startswith("/")
            or "\\" in root
            or any(s in ("", ".", "..") for s in root.split("/"))
        ):
            raise BaselineError(
                f"{CONFIG}: module_roots `{root}` is not a glob relative to the repository root"
            )
    return list(roots)


def components(nodes: Iterable[str], edges: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """Strongly connected components (Tarjan, iterative), each sorted, in reverse
    topological order: a component comes after every component it reaches."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    found: list[list[str]] = []
    counter = 0
    for root in sorted(nodes):
        if root in index:
            continue
        work: list[tuple[str, Iterable[str]]] = [(root, iter(sorted(edges.get(root, ()))))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, successors = work[-1]
            advanced = False
            for succ in successors:
                if succ not in index:
                    index[succ] = low[succ] = counter
                    counter += 1
                    stack.append(succ)
                    on_stack.add(succ)
                    work.append((succ, iter(sorted(edges.get(succ, ())))))
                    advanced = True
                    break
                if succ in on_stack:
                    low[node] = min(low[node], index[succ])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                found.append(sorted(component))
    return found


def layers(modules: Iterable[str], edges: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """Candidate layers, top first: each module depends only on modules of later
    layers, or of its own layer when they are in one cycle. A module's layer is the
    longest chain of dependencies below it; the modules of a cycle share one."""
    found = components(modules, edges)
    of = {member: i for i, component in enumerate(found) for member in component}
    height: dict[int, int] = {}
    for i, component in enumerate(found):  # every component it reaches comes first
        below = {of[s] for m in component for s in edges.get(m, ())} - {i}
        height[i] = 1 + max((height[j] for j in below), default=-1)
    levels: dict[int, list[str]] = defaultdict(list)
    for i, component in enumerate(found):
        levels[height[i]] += component
    return [sorted(levels[h]) for h in sorted(levels, reverse=True)]


def _ranked(counts: Mapping[tuple[str, str], int], top: int) -> list[dict[str, Any]]:
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [{"from": a, "to": b, "references": n} for (a, b), n in ordered[:top]]


def summarize(
    graph: Mapping[str, Any], top: int = TOP, module_roots: Sequence[str] = ()
) -> dict[str, Any]:
    """The dependency summary of an `agatha-scan graph` output, with the modules
    `module_roots` names (`.agatha/baseline.toml`) over the automatic rule."""
    files = {str(f["path"]): str(f["language"]) for f in graph["files"]}
    kinds = module_directories(files, module_roots)
    module = {path: module_of(path, kinds) for path in files}
    languages: dict[str, Counter[str]] = defaultdict(Counter)
    for path, language in files.items():
        languages[module[path]][language] += 1

    file_edges: dict[tuple[str, str], int] = {}
    module_edges: Counter[tuple[str, str]] = Counter()
    external_refs: Counter[str] = Counter()
    external_files: dict[str, set[str]] = defaultdict(set)
    module_external: dict[str, set[str]] = defaultdict(set)
    for edge in graph["edges"]:
        source, target, n = str(edge["from"]), str(edge["to"]), int(edge["references"])
        if target.startswith(EXTERNAL):
            package = target.removeprefix(EXTERNAL)
            external_refs[package] += n
            external_files[package].add(source)
            module_external[module[source]].add(package)
            continue
        file_edges[(source, target)] = n
        if module[source] != module[target]:
            module_edges[(module[source], module[target])] += n

    depends: dict[str, set[str]] = defaultdict(set)
    for a, b in module_edges:
        depends[a].add(b)
    connected = {m for pair in module_edges for m in pair}
    file_depends: dict[str, set[str]] = defaultdict(set)
    for a, b in file_edges:
        file_depends[a].add(b)

    def edges_of(m: str, side: int) -> list[dict[str, Any]]:
        other = 1 - side
        mine = [(pair[other], n) for pair, n in module_edges.items() if pair[side] == m]
        mine.sort(key=lambda x: (-x[1], x[0]))
        return [{"module": o, "references": n} for o, n in mine]

    names = sorted(languages)
    by_size = sorted(names, key=lambda m: (-sum(languages[m].values()), m))
    return {
        "format": FORMAT,
        "index_hash": graph.get("index_hash"),
        "module_roots": list(module_roots),
        "top": top,
        "files": len(files),
        "languages": dict(sorted(Counter(files.values()).items())),
        "modules": [
            {
                "name": m,
                "files": sum(languages[m].values()),
                "languages": dict(sorted(languages[m].items())),
                "depends_on": edges_of(m, 0),
                "used_by": edges_of(m, 1),
                "external": sorted(module_external[m]),
            }
            for m in by_size
        ],
        "layers": layers(connected, depends),
        "independent": sorted(set(names) - connected),
        "heaviest": {
            "modules": _ranked(module_edges, top),
            "files": _ranked(file_edges, top),
        },
        "cycles": {
            "modules": [c for c in components(names, depends) if len(c) > 1],
            "files": [c for c in components(files, file_depends) if len(c) > 1],
        },
        "external": [
            {
                "package": p,
                "references": n,
                "files": len(external_files[p]),
                "modules": sorted({module[f] for f in external_files[p]}),
            }
            for p, n in sorted(external_refs.items(), key=lambda item: (-item[1], item[0]))
        ],
    }


# -- candidate rules ------------------------------------------------------------------


def module_glob(name: str, names: Collection[str]) -> str:
    """The path glob of a module's files: `m/**`, or `m/*` (`*` at the root) for the
    files directly in a shared directory, whose subdirectories are other modules."""
    if name == ".":
        return "*"
    if any(other.startswith(name + "/") for other in names):
        return f"{name}/*"
    return f"{name}/**"


def candidate_rules(summary: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Rules that hold on the summarized commit, for an agent to propose as decisions.

    - `layers` over the candidate layers, top first, when two or more remain without
      the modules of a cycle and one of them references another (decision 0187): a
      rule never orders two modules that reference each other. Modules of one layer
      reference each other nowhere, so they are listed in name order, each its own
      entry of `order`.
    - `must_not_depend` the other way of each of the heaviest module dependencies
      that has no reference back.

    At most the summary's `top` rules (`--top`), the layers rule first, then the
    heaviest dependencies. Facts of the graph, not intents: the agent keeps those
    that state an intent and a person signs them (decision 0138). Depends only on
    the summary.
    """
    names = [m["name"] for m in summary["modules"]]
    depends = {m["name"]: {d["module"] for d in m["depends_on"]} for m in summary["modules"]}
    found: list[dict[str, Any]] = []
    cyclic = {module for cycle in summary["cycles"]["modules"] for module in cycle}
    kept = [[m for m in layer if m not in cyclic] for layer in summary["layers"]]
    kept = [layer for layer in kept if layer]
    order = [module for layer in kept for module in layer]
    if len(kept) > 1 and any(depends.get(m, set()) & set(order) for m in order):
        layered = enumerate(kept, 1)
        listed = ", ".join(f"{i}. {', '.join(layer)}" for i, layer in layered)
        found.append(
            {
                "subject": f"Layers {', '.join(order)}: each module references only the "
                "modules listed after it",
                "rule": {"kind": "layers", "order": [module_glob(m, names) for m in order]},
                "rationale": f"The candidate layers of the dependency summary, top first: "
                f"{listed}. No reference goes from a module to one listed before it."
                + (f" Left out, in a cycle: {', '.join(sorted(cyclic))}." if cyclic else ""),
                "files": order,
            }
        )
    for edge in summary["heaviest"]["modules"]:
        user, used = edge["from"], edge["to"]
        if user in depends.get(used, set()):
            continue
        found.append(
            {
                "subject": f"{used} must not depend on {user}",
                "rule": {
                    "kind": "must_not_depend",
                    "from": module_glob(used, names),
                    "to": module_glob(user, names),
                },
                "rationale": f"{user} depends on {used} ({edge['references']} references); "
                f"{used} references nothing in {user}.",
                "files": [used, user],
            }
        )
    return found[: int(summary.get("top", TOP))]


# -- Markdown -------------------------------------------------------------------------


def _code(names: Iterable[str]) -> str:
    return ", ".join(f"`{n}`" for n in names) or "none"


def _counts(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in counts.items())


def markdown(summary: Mapping[str, Any], level: int = 1) -> str:
    """The summary as Markdown, for a person; its title a heading of `level`."""
    h = "#" * level
    title = summary.get("repo") or "a repository"
    lines = [f"{h} Dependency summary of {title}", ""]
    where = []
    if summary.get("commit"):
        where.append(f"Commit `{str(summary['commit'])[:12]}`")
    if summary.get("index_hash"):
        where.append(f"index `{summary['index_hash']}`")
    modules = summary["modules"]
    lines.append(
        (", ".join(where) + ": " if where else "")
        + f"{summary['files']} files ({_counts(summary['languages']) or 'none'}) "
        f"in {len(modules)} modules."
    )
    lines += ["", f"{h}# Candidate layers", ""]
    if summary["layers"]:
        lines.append(
            "Top first: each layer depends only on the layers below it "
            "(modules of one cycle share a layer)."
        )
        lines.append("")
        lines += [f"{i}. {_code(layer)}" for i, layer in enumerate(summary["layers"], 1)]
    else:
        lines.append("No module depends on another.")
    if summary["independent"]:
        lines += [
            "",
            "No dependency to or from another module: " + _code(summary["independent"]) + ".",
        ]

    lines += ["", f"{h}# Modules", "", "| Module | Files | Depends on | Used by | External |"]
    lines.append("|---|---|---|---|---|")
    for m in modules:
        depends = ", ".join(f"`{d['module']}` ({d['references']})" for d in m["depends_on"])
        used = ", ".join(f"`{d['module']}` ({d['references']})" for d in m["used_by"])
        lines.append(
            f"| `{m['name']}` | {m['files']} ({_counts(m['languages'])}) | {depends or '-'} | "
            f"{used or '-'} | {', '.join(m['external']) or '-'} |"
        )

    lines += ["", f"{h}# Heaviest dependencies", ""]
    for kind, label in (("modules", "Between modules"), ("files", "Between files")):
        ranked = summary["heaviest"][kind]
        lines.append(f"{label}:")
        lines.append("")
        if not ranked:
            lines += ["none", ""]
            continue
        lines += ["| From | To | References |", "|---|---|---|"]
        lines += [f"| `{e['from']}` | `{e['to']}` | {e['references']} |" for e in ranked]
        lines.append("")

    lines += [f"{h}# Cycles", ""]
    cycles = summary["cycles"]
    if not cycles["modules"] and not cycles["files"]:
        lines += ["None.", ""]
    for kind in ("modules", "files"):
        for cycle in cycles[kind]:
            lines.append(f"- {kind}: {_code(cycle)}")
    if cycles["modules"] or cycles["files"]:
        lines.append("")

    lines += [f"{h}# External packages", ""]
    if summary["external"]:
        lines += ["| Package | References | Files | Modules |", "|---|---|---|---|"]
        lines += [
            f"| {e['package']} | {e['references']} | {e['files']} | {_code(e['modules'])} |"
            for e in summary["external"]
        ]
    else:
        lines.append("None.")
    return "\n".join(lines) + "\n"


# -- files ----------------------------------------------------------------------------


def default_out(root: Path) -> Path:
    return root / DIRECTORY / JSON_NAME


def write(summary: Mapping[str, Any], out: Path) -> Path:
    """Write the summary as JSON at `out` and as Markdown next to it (`.md`).

    In the repository's `.agatha/baseline/`, a `.gitignore` keeps both out of git.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.parent.name == DIRECTORY.name and out.parent.parent.name == DIRECTORY.parent.name:
        ignore = out.parent / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md = out.with_suffix(".md")
    md.write_text(markdown(summary), encoding="utf-8")
    return md


def read(root: Path) -> dict[str, Any] | None:
    """The summary `agatha baseline graph` wrote in the repository at `root`, if any."""
    path = default_out(root)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError as exc:
        raise BaselineError(f"{path} is not JSON: run `agatha baseline graph` again") from exc
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise BaselineError(f"{path} is not a summary of format {FORMAT}: run it again")
    return doc


# -- the pilot's baseline (`agatha baseline`) ------------------------------------------

PROMPT = "propose_baseline_rules"
NEXT_STEP = (
    "Next: propose architecture rules as Agatha decisions. In an agent session in this "
    f"repository, use the MCP prompt `{PROMPT}` of the `agatha` server (in Claude Code, "
    f"`/mcp__agatha__{PROMPT}`). The agent reads `agatha_repo_summary`, keeps the "
    "candidate rules that state an intent and proposes each with `agatha_propose_decision`. "
    "A person signs them in the Agatha inbox; nothing is enforced until then."
)


def document(
    *,
    repo: str,
    team: str,
    since: str,
    imported: Sequence[tuple[str, str]],
    summary: Mapping[str, Any],
    changes: Mapping[str, Any],
) -> dict[str, Any]:
    """What `agatha baseline` writes: history imported, dependency summary, candidate
    rules and the change report of the period."""
    return {
        "format": FORMAT,
        "repo": repo,
        "team": team,
        "since": since,
        "imported": [{"source": source, "result": result} for source, result in imported],
        "summary": dict(summary),
        "rules": candidate_rules(summary),
        "changes": dict(changes),
        "next": NEXT_STEP,
    }


def _rule_text(rule: Mapping[str, Any]) -> str:
    return json.dumps(rule, sort_keys=True)


def _period(doc: Mapping[str, Any]) -> str:
    window = doc["changes"]["window"]
    commit = str(doc["summary"].get("commit") or "")[:12]
    return (
        f"Team `{doc['team']}`. History imported since {doc['since']}; changes merged from "
        f"{window['from']} to {window['to']} (days at UTC{window['utc_offset']}); code at "
        f"commit `{commit}`. Written by `agatha baseline`."
    )


def document_markdown(doc: Mapping[str, Any]) -> str:
    from agatha_node import report

    window = doc["changes"]["window"]
    lines = [f"# Baseline of {doc['repo']}", "", _period(doc), "", "## History imported", ""]
    lines += [f"- {i['source']}: {i['result']}" for i in doc["imported"]]
    lines += ["", markdown(doc["summary"], level=2).rstrip("\n"), "", "## Candidate rules", ""]
    if not doc["rules"]:
        lines.append("None: no module depends on another.")
    for i, rule in enumerate(doc["rules"], 1):
        rule_text = _rule_text(rule["rule"])
        lines.append(f"{i}. **{rule['subject']}**: `{rule_text}`. {rule['rationale']}")
    lines += ["", "## Next step", "", doc["next"], ""]
    lines += [f"## Changes from {window['from']} to {window['to']}", ""]
    lines += [report.intro(doc["changes"]), ""]
    lines += report.markdown_body(doc["changes"], level=3)
    return "\n".join(lines).rstrip("\n") + "\n"


def document_pdf(doc: Mapping[str, Any]) -> bytes:
    """The baseline as a PDF; the same document gives the same bytes (its creation date
    is the end of the period)."""
    from agatha_node import report

    summary, window = doc["summary"], doc["changes"]["window"]
    names = [m["name"] for m in summary["modules"]]
    w = report.Pdf(f"Baseline of {doc['repo']}", "agatha baseline", window["to"])
    w.paragraph(_period(doc).replace("`", ""))
    w.heading("History imported", 0, 13)
    w.fields([(i["source"], i["result"]) for i in doc["imported"]])

    w.heading("Dependencies", 0, 13)
    w.paragraph(
        f"{summary['files']} files ({_counts(summary['languages']) or 'none'}) "
        f"in {len(names)} modules."
    )
    w.heading("Candidate layers", 1, 11)
    for i, layer in enumerate(summary["layers"], 1):
        w.paragraph(f"{i}. {', '.join(layer)}")
    if not summary["layers"]:
        w.paragraph("No module depends on another.")
    if summary["independent"]:
        w.paragraph(
            "No dependency to or from another module: " + ", ".join(summary["independent"]) + "."
        )
    w.heading("Modules", 1, 11)

    def refs(items: Iterable[Mapping[str, Any]]) -> str:
        return ", ".join(f"{d['module']} ({d['references']})" for d in items) or "-"

    w.fields(
        [
            (
                m["name"],
                f"{m['files']} files ({_counts(m['languages'])}); depends on "
                f"{refs(m['depends_on'])}; used by {refs(m['used_by'])}; external: "
                f"{', '.join(m['external']) or '-'}",
            )
            for m in summary["modules"]
        ]
    )
    w.heading("Heaviest dependencies", 1, 11)
    for kind in ("modules", "files"):
        edges = summary["heaviest"][kind]
        w.paragraph(
            f"Between {kind}: "
            + ("; ".join(f"{e['from']} -> {e['to']} ({e['references']})" for e in edges) or "none")
        )
    w.heading("Cycles", 1, 11)
    cycles = [
        f"{kind}: {', '.join(c)}" for kind in ("modules", "files") for c in summary["cycles"][kind]
    ]
    w.paragraph("; ".join(cycles) or "None.")
    w.heading("External packages", 1, 11)
    w.paragraph(
        "; ".join(
            f"{e['package']}: {e['references']} references in {e['files']} files "
            f"({', '.join(e['modules'])})"
            for e in summary["external"]
        )
        or "None."
    )

    w.heading("Candidate rules", 0, 13)
    if not doc["rules"]:
        w.paragraph("None: no module depends on another.")
    for i, rule in enumerate(doc["rules"], 1):
        w.paragraph(f"{i}. {rule['subject']}", "B")
        w.paragraph(f"{_rule_text(rule['rule'])}. {rule['rationale']}")
    w.heading("Next step", 0, 13)
    w.paragraph(doc["next"].replace("`", ""))

    w.heading(f"Changes from {window['from']} to {window['to']}", 0, 13)
    w.paragraph(report.intro(doc["changes"]))
    report.pdf_body(w, doc["changes"], level=1)
    return w.bytes()


def write_document(doc: Mapping[str, Any], out: Path) -> list[Path]:
    """`baseline.md`, `baseline.pdf` and `baseline.json` in the directory `out`."""
    out.mkdir(parents=True, exist_ok=True)
    md, pdf, data = out / "baseline.md", out / "baseline.pdf", out / "baseline.json"
    md.write_text(document_markdown(doc), encoding="utf-8")
    pdf.write_bytes(document_pdf(doc))
    data.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return [md, pdf, data]
