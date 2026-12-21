"""`agatha baseline graph`: a repository's dependency summary (decision 0136).

The scanner's graphs of its fixture repositories are recorded in
fixtures/scanner/ (README there); a test checks them against the scanner's own
golden files, so they change only with the scanner. The CLI runs a stand-in
scanner that prints them; the last test runs the real one where it is built
and its indexers are installed.
"""

import json
import os
import shutil
import stat
from pathlib import Path
from typing import Any

import pytest
from agatha_node import baseline, gates, github
from agatha_node.cli import main
from agatha_node.repos import RepoLink, read_link, write_link
from nodekit import Cassette, found_team, git
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
RECORDED = Path(__file__).parent / "fixtures" / "scanner"
GOLDEN = ROOT / "scanner" / "tests" / "golden"
FIXTURES = ROOT / "scanner" / "tests" / "fixtures"


def recorded(language: str) -> dict[str, Any]:
    graph: dict[str, Any] = json.loads((RECORDED / f"graph-{language}.json").read_text())
    return graph


@pytest.mark.parametrize("language", ["python", "typescript"])
def test_recorded_graphs_are_the_scanners_golden_graphs(language: str) -> None:
    graph = recorded(language)
    golden = (GOLDEN / f"graph-{language}.txt").read_text().splitlines()
    files = [line for line in golden if line.startswith("file ")]
    edges = [line for line in golden if line.startswith("edge ")]
    assert files == [f"file {f['path']} {f['language']}" for f in graph["files"]]
    assert edges == [f"edge {e['from']} -> {e['to']} ({e['references']})" for e in graph["edges"]]


def test_summary_of_the_python_fixture() -> None:
    summary = baseline.summarize(recorded("python"))
    assert summary["files"] == 15
    assert summary["languages"] == {"Python": 15}
    # Every file is under shop/: its subdirectories are the modules, and
    # shop/__init__.py forms the module `shop`. The largest modules come first.
    assert [m["name"] for m in summary["modules"]] == [
        "shop/api", "shop/db", "shop/domain", "shop/inventory",
        "shop/payments", "shop/repo", "shop/services", "shop",
    ]  # fmt: skip
    assert summary["layers"] == [
        ["shop/api"],
        ["shop/services"],
        ["shop/payments", "shop/repo"],
        ["shop/db", "shop/domain"],
    ]
    assert summary["independent"] == ["shop", "shop/inventory"]
    repo = next(m for m in summary["modules"] if m["name"] == "shop/repo")
    assert repo["depends_on"] == [
        {"module": "shop/domain", "references": 4},
        {"module": "shop/db", "references": 3},
    ]
    assert repo["used_by"] == [{"module": "shop/services", "references": 3}]
    assert repo["external"] == ["python-stdlib"]
    assert summary["heaviest"]["modules"][:2] == [
        {"from": "shop/payments", "to": "shop/domain", "references": 4},
        {"from": "shop/repo", "to": "shop/domain", "references": 4},
    ]
    assert summary["heaviest"]["files"][0] == {
        "from": "shop/payments/charge.py", "to": "shop/domain/order.py", "references": 4,
    }  # fmt: skip
    assert summary["cycles"] == {"modules": [], "files": []}
    [stdlib] = summary["external"]
    assert stdlib == {
        "package": "python-stdlib",
        "references": 16,
        "files": 7,
        "modules": [
            "shop/api", "shop/db", "shop/domain", "shop/inventory",
            "shop/payments", "shop/repo", "shop/services",
        ],
    }  # fmt: skip
    assert summary["index_hash"] == recorded("python")["index_hash"]


def test_summary_of_the_typescript_fixture() -> None:
    summary = baseline.summarize(recorded("typescript"))
    assert summary["languages"] == {"TypeScript": 7}
    assert summary["layers"] == [
        ["src/api"],
        ["src/services"],
        ["src/payments", "src/repo"],
        ["src/db", "src/domain"],
    ]
    assert summary["independent"] == ["src/inventory"]
    assert summary["cycles"] == {"modules": [], "files": []}


def graph(edges: list[tuple[str, str, int]], files: list[str] | None = None) -> dict[str, Any]:
    paths = files or sorted({p for a, b, _ in edges for p in (a, b) if ":" not in p})
    return {
        "index_hash": "sha256:" + "0" * 64,
        "files": [{"path": p, "language": "Python"} for p in paths],
        "edges": [{"from": a, "to": b, "references": n} for a, b, n in edges],
        "symbols": [],
    }


def test_modules_of_one_cycle_share_a_layer_and_cycles_are_listed() -> None:
    summary = baseline.summarize(
        graph(
            [
                ("app/main.py", "lib/a.py", 5),
                ("lib/a.py", "util/b.py", 2),
                ("util/b.py", "lib/c.py", 1),  # lib and util reach each other
                ("lib/c.py", "lib/a.py", 3),  # and lib/a, util/b, lib/c are a cycle
                ("util/b.py", "base/d.py", 1),
                ("setup.py", "external:setuptools", 7),
            ],
            ["app/main.py", "base/d.py", "lib/a.py", "lib/c.py", "setup.py", "util/b.py"],
        )
    )
    assert summary["layers"] == [["app"], ["lib", "util"], ["base"]]
    assert summary["independent"] == ["."]  # setup.py, at the root
    assert summary["cycles"] == {
        "modules": [["lib", "util"]],
        "files": [["lib/a.py", "lib/c.py", "util/b.py"]],
    }
    assert summary["external"] == [
        {"package": "setuptools", "references": 7, "files": 1, "modules": ["."]}
    ]
    markdown = baseline.markdown(summary)
    assert "2. `lib`, `util`" in markdown
    assert "- modules: `lib`, `util`" in markdown
    assert "- files: `lib/a.py`, `lib/c.py`, `util/b.py`" in markdown


def test_the_summary_depends_only_on_the_graph() -> None:
    edges = [(f"m{i % 7}/f{i}.py", f"m{(i * 3) % 7}/f{(i * 5) % 40}.py", i) for i in range(1, 40)]
    shuffled = graph(edges)
    shuffled["edges"].reverse()
    shuffled["files"].reverse()
    first, second = baseline.summarize(graph(edges)), baseline.summarize(shuffled)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert baseline.markdown(first) == baseline.markdown(second)
    assert len(baseline.summarize(graph(edges), top=3)["heaviest"]["files"]) == 3


# -- candidate rules (decision 0138) ----------------------------------------------------


def test_candidate_rules_of_the_python_fixture() -> None:
    summary = baseline.summarize(recorded("python"))
    rules = baseline.candidate_rules(summary)
    layers, *others = rules
    # Modules of one layer never reference each other: each is its own entry, by name.
    assert layers["rule"] == {
        "kind": "layers",
        "order": [
            "shop/api/**", "shop/services/**", "shop/payments/**", "shop/repo/**",
            "shop/db/**", "shop/domain/**",
        ],
    }  # fmt: skip
    assert layers["files"] == [
        "shop/api", "shop/services", "shop/payments", "shop/repo", "shop/db", "shop/domain",
    ]  # fmt: skip
    assert "1. shop/api, 2. shop/services" in layers["rationale"]
    # The other way of each heaviest module dependency, none of which goes back.
    assert [r["rule"] for r in others] == [
        {"kind": "must_not_depend", "from": f"{e['to']}/**", "to": f"{e['from']}/**"}
        for e in summary["heaviest"]["modules"]
    ]
    first = others[0]
    assert first["subject"] == "shop/domain must not depend on shop/payments"
    assert first["rationale"] == (
        "shop/payments depends on shop/domain (4 references); "
        "shop/domain references nothing in shop/payments."
    )
    assert baseline.candidate_rules(summary) == rules  # only the summary


def test_no_layers_rule_with_a_module_cycle_and_no_rule_against_it() -> None:
    summary = baseline.summarize(
        graph(
            [
                ("app/main.py", "lib/a.py", 5),
                ("lib/a.py", "util/b.py", 2),
                ("util/b.py", "lib/c.py", 1),
                ("util/b.py", "base/d.py", 1),
            ]
        )
    )
    assert [r["subject"] for r in baseline.candidate_rules(summary)] == [
        "lib must not depend on app",
        "base must not depend on util",
    ]


def test_a_shared_directory_module_globs_its_own_files_only() -> None:
    names = ["shop", "shop/api", "."]
    assert baseline.module_glob("shop", names) == "shop/*"
    assert baseline.module_glob("shop/api", names) == "shop/api/**"
    assert baseline.module_glob(".", names) == "*"


# -- modules at the depth that names a domain (decision 0187) ---------------------------

DOMAINS = [
    "src/app/catalog", "src/app/commerce", "src/app/communications", "src/app/mechanics",
    "src/app/users",
]  # fmt: skip


def test_the_modules_of_a_modular_monolith_are_its_domains() -> None:
    # src/ holds only src/app/: a wrapper, so the modules are taken below src/app, whose
    # own files (__init__.py, settings.py) form the module `src/app`.
    summary = baseline.summarize(recorded("domains"))
    names = [m["name"] for m in summary["modules"]]
    assert sorted(names) == sorted(
        [*DOMAINS, "src/app", "tests", "scripts", "front/src", "front/src/features",
         "front/src/lib"]
    )  # fmt: skip
    # The Modules table is sorted by files, the largest first.
    sizes = [m["files"] for m in summary["modules"]]
    assert sizes == sorted(sizes, reverse=True) and names[0] == "src/app/commerce"
    assert summary["cycles"]["modules"] == [["src/app/communications", "src/app/mechanics"]]
    assert summary["cycles"]["files"] == [
        ["src/app/communications/notify.py", "src/app/mechanics/models.py"]
    ]
    markdown = baseline.markdown(summary)
    assert markdown.index("- modules: `src/app/communications`") < markdown.index("- files: ")
    rows = [line for line in markdown.splitlines() if line.startswith("| `")]
    assert rows[0].startswith("| `src/app/commerce` | 3 ")


def test_candidate_rules_between_domains() -> None:
    summary = baseline.summarize(recorded("domains"))
    rules = baseline.candidate_rules(summary)
    layers, *others = rules
    # The modules of the cycle are left out of the layers rule; the others keep their order.
    order = layers["rule"]["order"]
    assert layers["rule"]["kind"] == "layers"
    assert "src/app/mechanics/**" not in order and "src/app/communications/**" not in order
    assert [g for g in order if g.startswith("src/app/")] == [
        "src/app/commerce/**", "src/app/catalog/**", "src/app/users/**",
    ]  # fmt: skip
    assert (
        "Left out, in a cycle: src/app/communications, src/app/mechanics." in (layers["rationale"])
    )
    between = [r["rule"] for r in others]
    for rule in (
        {"kind": "must_not_depend", "from": "src/app/catalog/**", "to": "src/app/commerce/**"},
        {"kind": "must_not_depend", "from": "src/app/users/**", "to": "src/app/commerce/**"},
        {"kind": "must_not_depend", "from": "src/app/users/**", "to": "src/app/communications/**"},
    ):
        assert rule in between
    # `--top` limits the candidate rules too, the layers rule first.
    assert len(rules) == baseline.TOP
    few = baseline.candidate_rules(baseline.summarize(recorded("domains"), top=3))
    assert few == rules[:3]


def test_module_roots_name_the_modules() -> None:
    roots = ["front/src/features/*"]
    summary = baseline.summarize(recorded("domains"), module_roots=roots)
    names = {m["name"] for m in summary["modules"]}
    assert {"front/src/features/cart", "front/src/features/profile"} <= names
    assert "front/src/features" not in names
    assert set(DOMAINS) <= names  # the automatic rule elsewhere
    assert summary["module_roots"] == roots
    # Explicit roots win over the automatic rule: the domains as one module.
    whole = baseline.summarize(recorded("domains"), module_roots=["src/*"])
    assert "src/app" in {m["name"] for m in whole["modules"]}
    assert not set(DOMAINS) & {m["name"] for m in whole["modules"]}


def kinds(paths: list[str], roots: list[str] | None = None) -> dict[str, str]:
    return baseline.module_directories(paths, roots or [])


def test_wrappers_are_descended_and_other_directories_are_not() -> None:
    def modules(paths: list[str], roots: list[str] | None = None) -> list[str]:
        found = kinds(paths, roots)
        return sorted({baseline.module_of(p, found) for p in paths})

    # A package root with only __init__.py and subpackages, at the top.
    assert modules(["proj/__init__.py", "proj/a/x.py", "proj/b/y.py", "manage.py"]) == [
        ".", "proj", "proj/a", "proj/b",
    ]  # fmt: skip
    # A domain's own subpackages are not descended: its parent is a package.
    assert modules(
        ["src/p/__init__.py", "src/p/shop/__init__.py", "src/p/shop/models/a.py",
         "src/p/shop/views/b.py", "src/p/users/c.py", "tests/t.py"]
    ) == ["src/p", "src/p/shop", "src/p/users", "tests"]  # fmt: skip
    # A directory with several subdirectories and no files is a module (agathaOS's core).
    assert modules(["core/src/a.py", "core/tests/b.py", "node/src/c.py", "node/tests/d.py"]) == [
        "core", "node",
    ]  # fmt: skip
    # A chain of single subdirectories is followed, then split.
    assert modules(["x/y/z/a/1.py", "x/y/z/b/2.py", "other.py"]) == [
        ".", "x/y/z/a", "x/y/z/b",
    ]  # fmt: skip
    # Explicit roots: the outermost match; the directories above one are split.
    assert modules(
        ["web/src/f/a/1.ts", "web/src/f/b/2.ts", "web/src/main.ts", "web/src/lib/x.ts",
         "web/vite.config.ts"],
        ["web/src/f/*", "web/src/f/a/*"],
    ) == ["web", "web/src", "web/src/f/a", "web/src/f/b", "web/src/lib"]  # fmt: skip


def test_the_modules_of_a_django_project_are_its_apps() -> None:
    # src/__init__.py does not stop the chain src -> src/app; src/app's own files
    # (__init__, asgi, urls, wsgi) form `src/app`; commerce/models/ stays in commerce.
    summary = baseline.summarize(recorded("django"))
    assert [m["name"] for m in summary["modules"]] == [
        "src/app/commerce", "src/app", "src/app/catalog", "src/app/users", "src", "tests",
    ]  # fmt: skip
    rules = [r["rule"] for r in baseline.candidate_rules(summary)]
    assert {"kind": "must_not_depend", "from": "src/app/users/**", "to": "src/app/commerce/**"} in (
        rules
    )
    assert rules[0]["order"][-3:] == [
        "src/app/commerce/**", "src/app/catalog/**", "src/app/users/**",
    ]  # fmt: skip


def project(glue: list[str], apps: dict[str, int], top: str = "proj") -> list[str]:
    """A Django project package `top` with its own files and `apps` of n files each."""
    paths = [f"{top}/__init__.py", *(f"{top}/{name}" for name in glue)]
    for app, n in apps.items():
        paths += [f"{top}/{app}/__init__.py"]
        paths += [f"{top}/{app}/m{i}.py" for i in range(n - 1)]
    return [*paths, "manage.py", "docs/conf.py"]


def modules_of(paths: list[str]) -> list[str]:
    found = baseline.module_directories(paths)
    return sorted({baseline.module_of(p, found) for p in paths})


def test_a_package_whose_apps_hold_its_code_is_split() -> None:
    glue = ["asgi.py", "urls.py", "wsgi.py", "settings.py"]
    # 5 own files of 50: 90 % in two or more subpackages, so they are the modules.
    split = modules_of(project(glue, {"accounting": 15, "commerce": 15, "pim": 15}))
    assert split == [".", "docs", "proj", "proj/accounting", "proj/commerce", "proj/pim"]
    # Below 90 %, or a single subpackage, the package stays one module.
    assert "proj" in modules_of(project(glue, {"a": 10, "b": 10}))
    assert "proj/a" not in modules_of(project(glue, {"a": 10, "b": 10}))
    assert "proj/a" not in modules_of(project(glue, {"a": 60}))
    # A split app's own subpackages are not split, however much they hold.
    paths = project(glue, {"commerce": 40, "pim": 10})
    paths += ["proj/commerce/models/__init__.py", "proj/commerce/views/__init__.py"]
    paths += [f"proj/commerce/{s}/x{i}.py" for s in ("models", "views") for i in range(30)]
    assert "proj/commerce" in modules_of(paths)
    assert "proj/commerce/models" not in modules_of(paths)


@pytest.mark.parametrize(
    ("glob", "path", "expected"),
    [
        ("src/app/commerce/**", "src/app/commerce/models.py", True),
        ("src/app/commerce/**", "src/app/commerce/a/b.py", True),
        ("src/app/commerce/**", "src/app/commerce_x/a.py", False),
        ("front/src/*", "front/src/main.ts", True),
        ("front/src/*", "front/src/lib/api.ts", False),
        ("src/*/*", "src/app/users", True),
        ("src/*/*", "src/app", False),
        ("**/features/*", "front/src/features/cart", True),
        ("src/[a]", "src/a", False),
    ],
)
def test_globs_match_as_the_scanner_reads_them(glob: str, path: str, expected: bool) -> None:
    # The same cases as `deeper_module_globs` in scanner/src/pattern.rs.
    assert baseline.matches(glob, path) is expected


def test_module_roots_come_from_the_committed_toml(tmp_path: Path) -> None:
    path, head = fixture_repo(tmp_path, "domains")
    assert baseline.module_roots_at(path, head) == []
    config = path / ".agatha" / "baseline.toml"
    config.parent.mkdir()
    config.write_text('module_roots = ["front/src/features/*"]\n')
    assert baseline.module_roots_at(path, head) == []  # not committed: not read
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "roots")
    head = git(path, "rev-parse", "HEAD")
    assert baseline.module_roots_at(path, head) == ["front/src/features/*"]
    for text, message in (
        ("module_roots = [", "is not TOML"),
        ("module_roots = [1]", "not a list of directory globs"),
        ('module_roots = ["../x/*"]', "not a glob relative"),
    ):
        config.write_text(text + "\n")
        git(path, "commit", "-q", "-am", "bad")
        with pytest.raises(baseline.BaselineError, match=message):
            baseline.module_roots_at(path, git(path, "rev-parse", "HEAD"))


def test_baseline_graph_uses_the_committed_module_roots(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path, _ = fixture_repo(tmp_path, "domains")
    config = path / ".agatha" / "baseline.toml"
    config.parent.mkdir()
    config.write_text('module_roots = ["front/src/features/*"]\n')
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "roots")
    argv = ["--home", str(tmp_path / "home"), "baseline", "graph", "--repo", str(path)]
    assert main([*argv, "--scanner", str(stand_in(tmp_path, "domains")), "--json"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["module_roots"] == ["front/src/features/*"]
    assert "front/src/features/cart" in {m["name"] for m in summary["modules"]}
    config.write_text("module_roots = [\n")
    git(path, "commit", "-q", "-am", "bad")
    assert main([*argv, "--scanner", str(stand_in(tmp_path, "domains"))]) == 1
    assert "is not TOML" in capsys.readouterr().err


# -- the command ----------------------------------------------------------------------


def stand_in(tmp_path: Path, language: str) -> Path:
    """An agatha-scan that records its arguments and prints the recorded graph."""
    script = tmp_path / "agatha-scan"
    calls = tmp_path / "calls"
    graph_file = RECORDED / f"graph-{language}.json"
    script.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{calls}"\n'
        'case "$1" in\n'
        "  index)\n"
        '    while [ $# -gt 0 ]; do [ "$1" = --out ] && out="$2"; shift; done\n'
        '    mkdir -p "$out" && : > "$out/index.scip" && echo sha256:x > "$out/index.hash"\n'
        '    echo "agatha-scan: indexed" >&2 ;;\n'
        f'  graph) cat "{graph_file}" ;;\n'
        "  *) exit 2 ;;\n"
        "esac\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def fixture_repo(tmp_path: Path, language: str) -> tuple[Path, str]:
    path = tmp_path / language
    shutil.copytree(FIXTURES / language / "repo", path)
    git(path, "init", "-q", "--initial-branch=main")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "fixture")
    return path, git(path, "rev-parse", "HEAD")


def test_baseline_graph_writes_json_and_markdown_in_the_repository(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path, head = fixture_repo(tmp_path, "python")
    (path / "shop" / "api" / "orders.py").write_text("# a dirty checkout\n")
    scanner = stand_in(tmp_path, "python")
    home = tmp_path / "home"

    argv = ["--home", str(home), "baseline", "graph", "--repo", str(path)]
    argv += ["--scanner", str(scanner)]
    assert main(argv) == 0
    out, err = capsys.readouterr()
    assert out.startswith(f"# Dependency summary of python\n\nCommit `{head[:12]}`")
    assert "1. `shop/api`" in out
    assert "agatha-scan: indexed" in err
    written = path / ".agatha" / "baseline"
    summary = json.loads((written / "graph.json").read_text())
    assert summary == {
        **baseline.summarize(recorded("python")), "repo": "python", "commit": head,
    }  # fmt: skip
    assert (written / "graph.md").read_text() == out  # print adds the final newline
    assert git(path, "status", "--porcelain") == "M shop/api/orders.py"  # nothing new to commit
    # The commit is indexed in a clean temporary checkout, not in the dirty one.
    index_call = (tmp_path / "calls").read_text().splitlines()[0].split()
    assert index_call[:2] == ["index", "--repo"] and index_call[2] != str(path)
    assert index_call[3:5] == ["--commit", head]
    assert git(path, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert baseline.read(path) == summary

    assert main([*argv, "--json", "--out", str(tmp_path / "out" / "g.json")]) == 0
    out, _ = capsys.readouterr()
    assert json.loads(out) == summary
    assert json.loads((tmp_path / "out" / "g.json").read_text()) == summary
    assert (tmp_path / "out" / "g.md").exists()
    assert not (tmp_path / "out" / ".gitignore").exists()


def test_baseline_graph_fails_when_the_scanner_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path, _ = fixture_repo(tmp_path, "python")
    broken = tmp_path / "broken"
    broken.write_text("#!/bin/sh\necho 'agatha-scan: no indexers installed' >&2\nexit 1\n")
    broken.chmod(broken.stat().st_mode | stat.S_IXUSR)
    argv = ["baseline", "graph", "--repo", str(path), "--scanner", str(broken)]
    assert main(["--home", str(tmp_path / "home"), *argv]) == 1
    assert "no indexers installed" in capsys.readouterr().err
    assert baseline.read(path) is None
    assert main(["--home", str(tmp_path / "home"), *argv, "--commit", "nope"]) == 2


def test_a_summary_of_another_format_is_refused(tmp_path: Path) -> None:
    target = baseline.default_out(tmp_path)
    target.parent.mkdir(parents=True)
    target.write_text('{"format": 0}')
    with pytest.raises(baseline.BaselineError, match="format 1"):
        baseline.read(tmp_path)


BUILT = ROOT / "scanner/target/debug/agatha-scan"
SCANNER = os.environ.get("AGATHA_SCAN") or (str(BUILT) if BUILT.exists() else None)
MISSING = SCANNER is None or not os.environ.get("AGATHA_SCAN_CACHE")


@pytest.mark.skipif(
    MISSING and not os.environ.get("AGATHA_SCAN_REQUIRED"),
    reason="needs agatha-scan and its installed indexers ($AGATHA_SCAN_CACHE)",
)
@pytest.mark.parametrize("language", ["python", "typescript", "domains", "django"])
def test_baseline_graph_with_the_real_scanner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], language: str
) -> None:
    assert not MISSING and SCANNER is not None, "agatha-scan or $AGATHA_SCAN_CACHE missing"
    path, head = fixture_repo(tmp_path, language)
    argv = ["baseline", "graph", "--repo", str(path), "--scanner", SCANNER, "--json"]
    assert main(["--home", str(tmp_path / "home"), *argv]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary == {
        **baseline.summarize(recorded(language)), "repo": language, "commit": head,
    }  # fmt: skip


# -- `agatha baseline`: the pilot's baseline in one command (decision 0138) -------------

HISTORY = "since_history.json"  # acme/api around 2026-10-20, fixtures/github/README.md


def test_baseline_links_imports_summarizes_and_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet = found_team(tmp_path / "fleet", nodes={"n_luis_mac": "p_luis"})
    home = fleet.homes["n_luis_mac"].root
    path, head = fixture_repo(tmp_path, "python")
    git(path, "remote", "add", "origin", "git@github.com:acme/api.git")
    monkeypatch.setattr(github, "make_client", Cassette(HISTORY).client)
    out_dir = tmp_path / "pilot"

    argv = ["--home", str(home), "baseline", "--repo", str(path), "--since", "2026-10-20"]
    argv += [
        "--to",
        "2026-10-27",
        "--out",
        str(out_dir),
        "--scanner",
        str(stand_in(tmp_path, "python")),
    ]
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert f"linked {path} as github.com/acme/api" in out
    assert read_link(path).repo == "github.com/acme/api"
    assert "Git and pull requests: emitted " in out and "2 pr_opened" in out
    assert "CI: emitted 1 ci" in out
    assert "1 changes merged from 2026-10-20 to 2026-10-27" in out
    assert "/mcp__agatha__propose_baseline_rules" in out

    # The summary agatha_repo_summary reads, of the checkout's HEAD.
    summary = baseline.read(path)
    assert summary is not None and summary["commit"] == head
    assert summary["repo"] == "github.com/acme/api"

    doc = json.loads((out_dir / "baseline.json").read_text())
    assert doc["summary"] == summary
    assert doc["rules"] == baseline.candidate_rules(summary)
    assert doc["changes"]["summary"]["facts"]["without_task"] == 1
    assert doc["changes"]["repos"] == ["github.com/acme/api"]
    md = (out_dir / "baseline.md").read_text()
    assert md == baseline.document_markdown(doc)
    assert md.startswith("# Baseline of github.com/acme/api\n")
    for section in (
        "## History imported", "## Dependency summary of github.com/acme/api",
        "### Candidate layers", "## Candidate rules", "## Next step",
        "## Changes from 2026-10-20 to 2026-10-27", "### Summary",
    ):  # fmt: skip
        assert f"\n{section}\n" in md, section
    assert "1. **Layers shop/api, shop/services" in md
    assert "#### github.com/acme/api#39: change without a task" in md
    pdf = (out_dir / "baseline.pdf").read_bytes()
    assert pdf.startswith(b"%PDF") and pdf == baseline.document_pdf(doc)
    text = "".join(page.extract_text() for page in PdfReader(out_dir / "baseline.pdf").pages)
    assert "Baseline of github.com/acme/api" in text
    assert "shop/domain must not depend on shop/payments" in text
    assert "github.com/acme/api#39: change without a task" in text

    # Again: the link is kept and the history is in the log already.
    monkeypatch.setattr(github, "make_client", Cassette(HISTORY).client)
    assert main(argv) == 0
    out = capsys.readouterr().out
    assert "linked" not in out and "emitted nothing new" in out
    assert json.loads((out_dir / "baseline.json").read_text())["changes"] == doc["changes"]


def test_baseline_needs_its_options_and_keeps_another_teams_link(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet = found_team(tmp_path / "fleet", nodes={"n_luis_mac": "p_luis"})
    home = str(fleet.homes["n_luis_mac"].root)
    path, _ = fixture_repo(tmp_path, "python")
    scanner = str(stand_in(tmp_path, "python"))
    common = ["--home", home, "baseline", "--repo", str(path), "--scanner", scanner]
    assert main([*common, "--out", str(tmp_path / "o")]) == 2
    assert "needs --repo, --since DATE and --out DIR" in capsys.readouterr().err
    assert main([*common, "--since", "2 weeks ago", "--out", str(tmp_path / "o")]) == 2
    since = ["--since", "2026-10-20", "--out", str(tmp_path / "o")]
    assert main([*common, *since, "--to", "2026-10-19"]) == 2
    write_link(path, RepoLink(team="tm_other", repo="github.com/acme/api"))
    assert main([*common, *since, "--no-forge"]) == 2
    assert "is linked to team tm_other" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


@pytest.mark.skipif(
    MISSING and not os.environ.get("AGATHA_SCAN_REQUIRED"),
    reason="needs agatha-scan and its installed indexers ($AGATHA_SCAN_CACHE)",
)
def test_candidate_rules_between_domains_are_enforced_by_the_scanner(tmp_path: Path) -> None:
    # The deeper module globs (`src/app/users/**`) as gates evaluate them: the clean
    # fixture breaks no candidate rule; the overlay, where users imports commerce,
    # breaks the layers rule and `users must not depend on commerce`, and nothing else.
    assert not MISSING and SCANNER is not None, "agatha-scan or $AGATHA_SCAN_CACHE missing"
    path, base = fixture_repo(tmp_path, "domains")
    shutil.copytree(FIXTURES / "domains" / "violations", path, dirs_exist_ok=True)
    git(path, "commit", "-q", "-am", "users reaches up into commerce")
    head = git(path, "rev-parse", "HEAD")
    rules = baseline.candidate_rules(baseline.summarize(recorded("domains"), top=100))
    enforced = {f"sha256:{i:064x}": r["rule"] for i, r in enumerate(rules, 1)}
    clean, _ = gates.run_scanner(
        Path(SCANNER), path, "github.com/acme/domains", base, None, enforced, None
    )
    assert clean["violations"] == []
    output, _ = gates.run_scanner(
        Path(SCANNER), path, "github.com/acme/domains", head, base, enforced, None
    )
    broken = {enforced[v["rule"]]["kind"]: v for v in output["violations"]}
    assert set(broken) == {"layers", "must_not_depend"}
    assert enforced[broken["must_not_depend"]["rule"]] == {
        "kind": "must_not_depend", "from": "src/app/users/**", "to": "src/app/commerce/**",
    }  # fmt: skip
    assert {v["from"] for v in output["violations"]} == {"src/app/users/models.py"}
