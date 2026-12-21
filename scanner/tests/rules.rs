//! `agatha-scan graph` and `agatha-scan eval` (docs/specs/05-scanner-rules-gates.md).
//!
//! The tests marked `#[ignore]` run the real pinned indexers (see
//! `tests/index.rs`); CI runs them with `cargo test -- --include-ignored`.

mod common;

use std::fs;
use std::path::Path;

use agatha_scan::normalize;
use common::*;
use serde_json::{Value, json};

const MUST_NOT_DEPEND: &str =
    "sha256:0000000000000000000000000000000000000000000000000000000000000001";
const ONLY_VIA: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000002";
const LAYERS: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000003";

/// What each fixture overlay breaks (tests/fixtures/README.md).
struct Expected {
    kind: &'static str,
    rule: &'static str,
    from: &'static str,
    to: &'static str,
    /// 1-based line of the first reference (the import).
    line: u64,
    /// The function the overlay calls.
    symbol: &'static str,
    layers: Option<(u64, u64)>,
}

const PYTHON: [Expected; 3] = [
    Expected {
        kind: "must_not_depend",
        rule: MUST_NOT_DEPEND,
        from: "shop/payments/charge.py",
        to: "shop/inventory/stock.py",
        line: 4,
        symbol: "scip-python python . . `shop.inventory.stock`/reserve().",
        layers: None,
    },
    Expected {
        kind: "only_via",
        rule: ONLY_VIA,
        from: "shop/services/ordering.py",
        to: "shop/db/connection.py",
        line: 3,
        symbol: "scip-python python . . `shop.db.connection`/connect().",
        layers: None,
    },
    Expected {
        kind: "layers",
        rule: LAYERS,
        from: "shop/domain/order.py",
        to: "shop/api/orders.py",
        line: 3,
        symbol: "scip-python python . . `shop.api.orders`/post_order().",
        layers: Some((2, 0)),
    },
];

const TYPESCRIPT: [Expected; 3] = [
    Expected {
        kind: "must_not_depend",
        rule: MUST_NOT_DEPEND,
        from: "src/payments/charge.ts",
        to: "src/inventory/stock.ts",
        line: 3,
        symbol: "scip-typescript npm fixture-shop 0.0.0 src/inventory/`stock.ts`/reserve().",
        layers: None,
    },
    Expected {
        kind: "only_via",
        rule: ONLY_VIA,
        from: "src/services/ordering.ts",
        to: "src/db/connection.ts",
        line: 2,
        symbol: "scip-typescript npm fixture-shop 0.0.0 src/db/`connection.ts`/connect().",
        layers: None,
    },
    Expected {
        kind: "layers",
        rule: LAYERS,
        from: "src/domain/order.ts",
        to: "src/api/orders.ts",
        line: 2,
        symbol: "scip-typescript npm fixture-shop 0.0.0 src/api/`orders.ts`/postOrder().",
        layers: Some((2, 0)),
    },
];

/// Indexes the checkout's HEAD into `<indexes>/<commit>` and returns the commit.
fn index_head(repo: &Path, indexes: &Path, cache: &Path) -> String {
    let commit = run_git(repo, &["rev-parse", "HEAD"]);
    let out = indexes.join(&commit);
    if !out.exists() {
        let result = index(repo, &commit, &out, cache);
        assert!(result.status.success(), "{}", stderr(&result));
    }
    commit
}

/// A repository with the clean fixture committed, then `overlays` committed
/// one after the other. Returns the commits, each indexed into `indexes`.
fn commits(
    dir: &Path,
    language: &str,
    overlays: &[&str],
    indexes: &Path,
    cache: &Path,
) -> Vec<String> {
    fixture_repo(dir, &[(&format!("{language}/repo"), "")]);
    let mut commits = vec![index_head(dir, indexes, cache)];
    for overlay in overlays {
        copy_tree(&fixture(&format!("{language}/violations/{overlay}")), dir);
        commit_all(dir, overlay);
        commits.push(index_head(dir, indexes, cache));
    }
    commits
}

fn assert_violation(out: &Value, expected: &Expected, head: &str) {
    assert_eq!(out["result"], "failed", "{out}");
    let violations = out["violations"].as_array().unwrap();
    assert_eq!(violations.len(), 1, "{} {out}", expected.kind);
    let v = &violations[0];
    assert_eq!(v["rule"], expected.rule);
    assert_eq!(v["kind"], expected.kind);
    assert_eq!(v["reason"], "reference");
    assert_eq!(v["from"], expected.from);
    assert_eq!(v["to"], expected.to);
    assert_eq!(
        v["anchors"][0],
        json!({"kind": "file", "repo": REPO, "path": expected.from, "commit": head, "line": expected.line})
    );
    let symbols: Vec<&Value> = v["anchors"].as_array().unwrap()[1..]
        .iter()
        .map(|a| {
            assert_eq!(a["kind"], "symbol");
            assert_eq!(a["commit"], head);
            assert_eq!(a["repo"], REPO);
            &a["symbol"]
        })
        .collect();
    assert!(symbols.iter().any(|s| *s == expected.symbol), "{symbols:?}");
    match expected.layers {
        Some((from, to)) => {
            assert_eq!(v["from_layer"], from);
            assert_eq!(v["to_layer"], to);
        }
        None => assert!(v.get("from_layer").is_none()),
    }
}

/// Phase 5 acceptance criterion 1 for one fixture language: each rule kind
/// detects its violation and passes on the clean state; a violation the base
/// already has is not reported; two runs give the same bytes.
fn each_rule_kind_detects_its_violation(language: &str, cases: &[Expected]) {
    let cache = installed_cache();
    let tmp = tempfile::tempdir().unwrap();
    let indexes = tmp.path().join("indexes");
    let rules = fixture(&format!("{language}/rules.json"));

    let clean = commits(&tmp.path().join("clean"), language, &[], &indexes, &cache)[0].clone();
    for base in [Some(clean.as_str()), None] {
        let out = json_out(&eval(&indexes, &rules, base, &clean));
        assert_eq!(out["result"], "passed", "{out}");
        assert_eq!(out["violations"], json!([]));
        assert_eq!(
            out["rule_versions"],
            json!([MUST_NOT_DEPEND, ONLY_VIA, LAYERS])
        );
    }

    for expected in cases {
        let dir = tmp.path().join(expected.kind);
        // clean -> violation -> violation with an unrelated change.
        let c = commits(&dir, language, &[expected.kind], &indexes, &cache);
        assert_eq!(c[0], clean);
        let head = &c[1];
        let first = eval(&indexes, &rules, Some(&clean), head);
        assert_violation(&json_out(&first), expected, head);
        let second = eval(&indexes, &rules, Some(&clean), head);
        assert_eq!(first.stdout, second.stdout, "two runs, same bytes");
        // Without a base every violation at head counts: the same one.
        assert_violation(
            &json_out(&eval(&indexes, &rules, None, head)),
            expected,
            head,
        );

        fs::write(dir.join("NOTES.md"), "unrelated\n").unwrap();
        commit_all(&dir, "unrelated");
        let later = index_head(&dir, &indexes, &cache);
        let out = json_out(&eval(&indexes, &rules, Some(head), &later));
        assert_eq!(out["result"], "passed", "already in the base: {out}");
    }
}

#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn python_fixture_each_rule_kind_detects_its_violation() {
    each_rule_kind_detects_its_violation("python", &PYTHON);
}

#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn typescript_fixture_each_rule_kind_detects_its_violation() {
    each_rule_kind_detects_its_violation("typescript", &TYPESCRIPT);
}

/// One line per file edge and symbol edge, for the golden files.
fn graph_summary(graph: &Value) -> String {
    let mut lines = Vec::new();
    for file in graph["files"].as_array().unwrap() {
        lines.push(format!(
            "file {} {}",
            file["path"].as_str().unwrap(),
            file["language"].as_str().unwrap()
        ));
    }
    for edge in graph["edges"].as_array().unwrap() {
        lines.push(format!(
            "edge {} -> {} ({})",
            edge["from"].as_str().unwrap(),
            edge["to"].as_str().unwrap(),
            edge["references"]
        ));
    }
    for edge in graph["symbols"].as_array().unwrap() {
        lines.push(format!(
            "symbol {}: {} -> {} [{}] ({})",
            edge["file"].as_str().unwrap(),
            edge["from"].as_str().unwrap(),
            edge["to"].as_str().unwrap(),
            edge["target"].as_str().unwrap(),
            edge["references"]
        ));
    }
    lines.join("\n") + "\n"
}

#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn graphs_of_the_fixtures_are_golden_and_byte_identical() {
    let cache = installed_cache();
    for language in ["python", "typescript"] {
        let tmp = tempfile::tempdir().unwrap();
        let indexes = tmp.path().join("indexes");
        let commit = commits(&tmp.path().join("repo"), language, &[], &indexes, &cache)[0].clone();
        let dir = indexes.join(&commit);
        let first = graph(&dir);
        let second = graph(&dir);
        assert_eq!(first.stdout, second.stdout);
        let value = json_out(&first);
        let hash = fs::read_to_string(dir.join("index.hash")).unwrap();
        assert_eq!(value["index_hash"], hash.trim_end());
        assert_golden(&format!("graph-{language}.txt"), &graph_summary(&value));
    }
}

/// `external:` and `symbol:` patterns on real indexes: a standard library
/// module matches `external:<module>` (scip-python's package is
/// `python-stdlib`), and a symbol glob matches the referenced function.
#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn external_and_symbol_patterns_on_the_python_fixture() {
    let cache = installed_cache();
    let tmp = tempfile::tempdir().unwrap();
    let indexes = tmp.path().join("indexes");
    let repo = tmp.path().join("repo");
    let c = commits(&repo, "python", &["must_not_depend"], &indexes, &cache);
    fs::write(
        repo.join("shop/domain/order.py"),
        "\"\"\"The order entity, now serialized.\"\"\"\n\nimport json\n\n\nclass Order:\n    def __init__(self, order_id: str, amount: int) -> None:\n        self.order_id = order_id\n        self.amount = amount\n\n    def dump(self) -> str:\n        return json.dumps([self.order_id, self.amount])\n",
    )
    .unwrap();
    commit_all(&repo, "json");
    let head = index_head(&repo, &indexes, &cache);
    let rules = tmp.path().join("rules.json");
    fs::write(
        &rules,
        r#"{
          "sha256:a": {"kind": "must_not_depend", "from": "shop/domain/**", "to": "external:json"},
          "sha256:b": {"kind": "must_not_depend", "from": "symbol:*`shop.payments.charge`/charge().", "to": "symbol:*/reserve()."},
          "sha256:c": {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}
        }"#,
    )
    .unwrap();

    let out = json_out(&eval(&indexes, &rules, Some(&c[0]), &head));
    assert_eq!(out["rule_versions"], json!(["sha256:a", "sha256:b"]));
    assert_eq!(
        out["ignored"],
        json!([{"rule": "sha256:c", "kind": "requires_evidence"}])
    );
    let found: Vec<(&str, &str, &str)> = out["violations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| {
            (
                v["rule"].as_str().unwrap(),
                v["from"].as_str().unwrap(),
                v["to"].as_str().unwrap(),
            )
        })
        .collect();
    assert_eq!(
        found,
        [
            ("sha256:a", "shop/domain/order.py", "external:json"),
            (
                "sha256:b",
                "symbol:scip-python python . . `shop.payments.charge`/charge().",
                "symbol:scip-python python . . `shop.inventory.stock`/reserve()."
            ),
        ]
    );
    let json_anchor = out["violations"][0]["anchors"]
        .as_array()
        .unwrap()
        .iter()
        .any(|a| {
            a["symbol"]
                .as_str()
                .is_some_and(|s| s.contains(" python-stdlib ") && s.contains("json/"))
        });
    assert!(json_anchor, "{out}");
}

// Without indexers: usage, errors and synthetic indexes.

#[test]
fn graph_and_eval_need_their_flags() {
    assert_eq!(
        scanner().arg("graph").output().unwrap().status.code(),
        Some(2)
    );
    assert_eq!(
        scanner()
            .args(["eval", "--index", "x", "--rules", "r.json"])
            .output()
            .unwrap()
            .status
            .code(),
        Some(2)
    );
}

/// Writes `index` as `agatha-scan index` would: `<dir>/index.scip` and its hash.
fn write_index(dir: &Path, index: &scip::types::Index) {
    fs::create_dir_all(dir).unwrap();
    let bytes = normalize::encode(index).unwrap();
    fs::write(dir.join("index.scip"), &bytes).unwrap();
    fs::write(
        dir.join("index.hash"),
        format!("{}\n", normalize::index_hash(&bytes)),
    )
    .unwrap();
}

fn synthetic(references: &[(&str, &str)]) -> scip::types::Index {
    use scip::types::occurrence::Typed_range;
    use scip::types::{Document, Occurrence, SingleLineRange};
    let occurrence = |symbol: &str, line: i32, roles: i32| {
        let mut o = Occurrence::new();
        o.symbol = symbol.to_string();
        o.symbol_roles = roles;
        let mut r = SingleLineRange::new();
        r.line = line;
        r.end_character = 1;
        o.typed_range = Some(Typed_range::SingleLineRange(r));
        o
    };
    let symbol = |path: &str| format!("scip-typescript npm app 1.0 `{path}`/f().");
    let mut paths: Vec<&str> = references.iter().flat_map(|(a, b)| [*a, *b]).collect();
    paths.sort();
    paths.dedup();
    let mut index = scip::types::Index::new();
    for path in paths {
        let mut document = Document::new();
        document.relative_path = path.to_string();
        document.language = "TypeScript".to_string();
        document.occurrences.push(occurrence(&symbol(path), 0, 1));
        for (line, (from, to)) in references.iter().enumerate() {
            if *from == path {
                document
                    .occurrences
                    .push(occurrence(&symbol(to), line as i32 + 1, 0));
            }
        }
        index.documents.push(document);
    }
    index
}

const BASE: &str = "1111111111111111111111111111111111111111";
const HEAD: &str = "2222222222222222222222222222222222222222";

#[test]
fn eval_on_synthetic_indexes_reports_what_head_adds() {
    let tmp = tempfile::tempdir().unwrap();
    let indexes = tmp.path().join("indexes");
    write_index(
        &indexes.join(BASE),
        &synthetic(&[("src/a/x.ts", "src/b/y.ts")]),
    );
    write_index(
        &indexes.join(HEAD),
        &synthetic(&[("src/a/x.ts", "src/b/y.ts"), ("src/a/z.ts", "src/b/y.ts")]),
    );
    let rules = tmp.path().join("rules.json");
    fs::write(
        &rules,
        r#"{"sha256:r": {"kind": "must_not_depend", "from": "src/a/**", "to": "src/b/**"}}"#,
    )
    .unwrap();

    let first = eval(&indexes, &rules, Some(BASE), HEAD);
    let out = json_out(&first);
    let violations = out["violations"].as_array().unwrap();
    assert_eq!(violations.len(), 1, "{out}");
    assert_eq!(violations[0]["from"], "src/a/z.ts");
    assert_eq!(violations[0]["anchors"][0]["line"], 3);
    assert_eq!(out["base"], BASE);
    assert_eq!(out["head"], HEAD);
    assert_eq!(out["repo"], REPO);
    assert_eq!(out["scanner_version"], agatha_scan::lock::scanner_version());
    // Canonical JSON on one line, and the same bytes on a second run.
    let text = String::from_utf8(first.stdout.clone()).unwrap();
    assert_eq!(text, agatha_scan::json::line(&out).unwrap());
    assert_eq!(
        first.stdout,
        eval(&indexes, &rules, Some(BASE), HEAD).stdout
    );

    let graph_out = json_out(&graph(&indexes.join(HEAD)));
    assert_eq!(
        graph_out["edges"],
        json!([
            {"from": "src/a/x.ts", "to": "src/b/y.ts", "references": 1},
            {"from": "src/a/z.ts", "to": "src/b/y.ts", "references": 1},
        ])
    );
}

#[test]
fn a_missing_or_altered_index_is_a_clear_error() {
    let tmp = tempfile::tempdir().unwrap();
    let indexes = tmp.path().join("indexes");
    let rules = tmp.path().join("rules.json");
    fs::write(&rules, "{}").unwrap();

    let out = eval(&indexes, &rules, None, HEAD);
    assert_eq!(out.status.code(), Some(1));
    assert!(
        stderr(&out).contains("no index for --head"),
        "{}",
        stderr(&out)
    );

    write_index(&indexes.join(HEAD), &synthetic(&[("a.ts", "b.ts")]));
    fs::write(indexes.join(HEAD).join("index.hash"), "sha256:00\n").unwrap();
    let out = graph(&indexes.join(HEAD));
    assert_eq!(out.status.code(), Some(1));
    assert!(stderr(&out).contains("does not match"), "{}", stderr(&out));

    let out = graph(&tmp.path().join("nowhere"));
    assert_eq!(out.status.code(), Some(1));
    assert!(stderr(&out).contains("index.scip"), "{}", stderr(&out));
}

#[test]
fn eval_checks_its_arguments_before_reading_indexes() {
    let tmp = tempfile::tempdir().unwrap();
    let rules = tmp.path().join("rules.json");
    fs::write(&rules, r#"[{"kind": "layers", "order": ["a/**"]}]"#).unwrap();
    let out = eval(tmp.path(), &rules, None, HEAD);
    assert_eq!(out.status.code(), Some(1));
    assert!(stderr(&out).contains("rule version"), "{}", stderr(&out));

    let out = eval(tmp.path(), &rules, None, "abc1234");
    assert!(stderr(&out).contains("full commit id"), "{}", stderr(&out));

    let out = scanner()
        .args(["eval", "--index", "x", "--rules", "r.json", "--head", HEAD])
        .args(["--repo", "https://github.com/org/api"])
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(1));
    assert!(stderr(&out).contains("--repo"), "{}", stderr(&out));
}

#[test]
fn eval_notes_the_rules_it_leaves_to_core() {
    let tmp = tempfile::tempdir().unwrap();
    let indexes = tmp.path().join("indexes");
    write_index(&indexes.join(HEAD), &synthetic(&[("a/x.ts", "b/y.ts")]));
    let rules = tmp.path().join("rules.json");
    fs::write(
        &rules,
        r#"{"sha256:t": {"kind": "threshold", "source": "semgrep", "metric": "error", "op": "<=", "value": 0}}"#,
    )
    .unwrap();
    let out = eval(&indexes, &rules, None, HEAD);
    let value = json_out(&out);
    assert_eq!(value["result"], "passed");
    assert_eq!(
        value["ignored"],
        json!([{"rule": "sha256:t", "kind": "threshold"}])
    );
    assert!(
        stderr(&out).contains("agatha_core.rules"),
        "{}",
        stderr(&out)
    );
}

/// TypeScript without a tsconfig.json has no SCIP indexer: `index` reads its
/// imports with tree-sitter, without Node or the indexers, and `graph` and
/// `eval` see them (decision 0078).
#[test]
fn typescript_without_a_tsconfig_is_indexed_with_tree_sitter() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let files = [
        (
            "src/payments/charge.ts",
            "import { reserve } from \"../inventory/stock\";\nimport axios from \"axios\";\nexport const charge = () => reserve();\n",
        ),
        (
            "src/inventory/stock.ts",
            "export function reserve(): boolean {\n  return true;\n}\n",
        ),
    ];
    for (path, text) in files {
        fs::create_dir_all(repo.join(path).parent().unwrap()).unwrap();
        fs::write(repo.join(path), text).unwrap();
    }
    let commit = commit_all(&repo, "no tsconfig");
    let indexes = tmp.path().join("indexes");
    let empty_cache = tmp.path().join("cache");

    let result = index(&repo, &commit, &indexes.join(&commit), &empty_cache);
    assert!(result.status.success(), "{}", stderr(&result));
    assert!(
        stderr(&result).contains("tree-sitter"),
        "{}",
        stderr(&result)
    );
    let first = fs::read(indexes.join(&commit).join("index.scip")).unwrap();
    let again = tmp.path().join("again");
    assert!(index(&repo, &commit, &again, &empty_cache).status.success());
    assert_eq!(first, fs::read(again.join("index.scip")).unwrap());

    let indexed = read_index(&indexes.join(&commit));
    let tool = indexed.metadata.tool_info.as_ref().unwrap();
    assert_eq!(tool.arguments, [agatha_scan::fallback::TYPESCRIPT_GRAMMAR]);
    let value = json_out(&graph(&indexes.join(&commit)));
    assert_eq!(
        value["edges"],
        json!([
            {"from": "src/payments/charge.ts", "to": "external:axios", "references": 1},
            {"from": "src/payments/charge.ts", "to": "src/inventory/stock.ts", "references": 1},
        ])
    );

    let rules = tmp.path().join("rules.json");
    fs::write(
        &rules,
        r#"{"sha256:r": {"kind": "must_not_depend", "from": "src/payments/**", "to": "src/inventory/**"},
            "sha256:x": {"kind": "only_via", "from": "src/**", "to": "external:axios", "via": "src/http/**"}}"#,
    )
    .unwrap();
    let out = json_out(&eval(&indexes, &rules, None, &commit));
    let found: Vec<(&str, &str, u64)> = out["violations"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| {
            (
                v["rule"].as_str().unwrap(),
                v["to"].as_str().unwrap(),
                v["anchors"][0]["line"].as_u64().unwrap(),
            )
        })
        .collect();
    assert_eq!(
        found,
        [
            ("sha256:r", "src/inventory/stock.ts", 1),
            ("sha256:x", "external:axios", 2)
        ]
    );
}
