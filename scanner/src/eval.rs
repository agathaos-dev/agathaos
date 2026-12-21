//! `agatha-scan eval`: the structural rules (`must_not_depend`, `only_via`,
//! `layers`) on the head graph, reporting the violations the head introduces
//! relative to the base (decision 0079; docs/specs/05-scanner-rules-gates.md,
//! "Rules").
//!
//! - `--rules` is a JSON object from rule version to rule, the shape
//!   `agatha_core.rules.rules_in_force` returns. Rules of other kinds
//!   (`requires_evidence`, `threshold`, unknown ones) are core's: they are
//!   listed in `ignored` and not evaluated here.
//! - A reference breaks a rule as follows, `from` and `to` being patterns
//!   (`pattern.rs`) matched against the referencing end (its file and
//!   enclosing symbol) and the referenced end (the target file or package and
//!   the referenced symbol):
//!   - `must_not_depend`: from matches, to matches;
//!   - `only_via`: from matches, to matches, `via` does not match the referencing end;
//!   - `layers`: the referencing end is first matched by layer i, the
//!     referenced one by layer j, and j < i.
//!
//!   A referencing end that `to` matches is inside `to`, and its references
//!   never break `must_not_depend` or `only_via`.
//! - A violation is a dependency `from -> to`: the file (or `symbol:...`, or
//!   `external:...`) as the matching pattern sees it, with all its references.
//!   It is introduced when the base has no violation of the same rule with the
//!   same `from`, `to` and layers.
//! - A structural rule without the fields of its kind gives an `invalid_rule`
//!   violation, which fails the gate whatever the base.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};

use crate::graph::{self, Graph, Reference, Target};
use crate::pattern::{self, End, Pattern};
use crate::{Error, Result, json as canonical, lock, normalize};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Options {
    /// Directory with one index directory per commit, named by its full id.
    pub index: PathBuf,
    pub rules: PathBuf,
    pub base: Option<String>,
    pub head: String,
    /// The repository of the anchors (host/path, lowercase).
    pub repo: String,
}

/// What the evaluation is about, for the output and the anchors.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Context {
    pub repo: String,
    pub head: String,
    pub base: Option<String>,
    pub scanner_version: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Evaluation {
    /// The canonical JSON line the command prints.
    pub output: String,
    /// Explanations for the person running the scanner.
    pub notes: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum Rule {
    MustNotDepend {
        from: Pattern,
        to: Pattern,
    },
    OnlyVia {
        from: Pattern,
        to: Pattern,
        via: Pattern,
    },
    Layers {
        order: Vec<Pattern>,
    },
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum Parsed {
    Structural(&'static str, Rule),
    Invalid(&'static str, String),
    /// Not a structural rule: its kind, if it has one.
    Ignored(Option<String>),
}

const KINDS: [&str; 3] = ["must_not_depend", "only_via", "layers"];

fn pattern_field(rule: &Map<String, Value>, field: &str) -> std::result::Result<Pattern, String> {
    match rule.get(field) {
        Some(Value::String(text)) => Pattern::parse(text).map_err(|e| format!("{field}: {e}")),
        Some(_) => Err(format!("{field} is not a string")),
        None => Err(format!("{field} is missing")),
    }
}

fn parse_rule(rule: &Value) -> Parsed {
    let Some(object) = rule.as_object() else {
        return Parsed::Ignored(None);
    };
    let kind = match object.get("kind") {
        Some(Value::String(kind)) => kind.as_str(),
        _ => return Parsed::Ignored(None),
    };
    let Some(&kind) = KINDS.iter().find(|k| **k == kind) else {
        return Parsed::Ignored(Some(kind.to_string()));
    };
    let parsed = match kind {
        "must_not_depend" => pattern_field(object, "from").and_then(|from| {
            Ok(Rule::MustNotDepend {
                from,
                to: pattern_field(object, "to")?,
            })
        }),
        "only_via" => pattern_field(object, "from").and_then(|from| {
            Ok(Rule::OnlyVia {
                from,
                to: pattern_field(object, "to")?,
                via: pattern_field(object, "via")?,
            })
        }),
        _ => match object.get("order") {
            Some(Value::Array(items)) if !items.is_empty() => items
                .iter()
                .enumerate()
                .map(|(i, item)| match item {
                    Value::String(text) => {
                        Pattern::parse(text).map_err(|e| format!("order[{i}]: {e}"))
                    }
                    _ => Err(format!("order[{i}] is not a string")),
                })
                .collect::<std::result::Result<Vec<_>, _>>()
                .map(|order| Rule::Layers { order }),
            Some(_) => Err("order is not a non-empty list".to_string()),
            None => Err("order is missing".to_string()),
        },
    };
    match parsed {
        Ok(rule) => Parsed::Structural(kind, rule),
        Err(why) => Parsed::Invalid(kind, why),
    }
}

fn referencing(reference: &Reference) -> End<'_> {
    End {
        file: Some(&reference.file),
        package: None,
        symbol: reference.enclosing.as_deref(),
    }
}

fn referenced(reference: &Reference) -> End<'_> {
    match &reference.target {
        Target::File(path) => End {
            file: Some(path),
            package: None,
            symbol: Some(&reference.symbol),
        },
        Target::External(external) => End {
            file: None,
            package: Some(&external.names),
            symbol: Some(&reference.symbol),
        },
    }
}

/// The referencing end as the pattern that matched it sees it.
fn from_node(pattern: &Pattern, reference: &Reference) -> String {
    match pattern {
        Pattern::Symbol(_) => format!(
            "symbol:{}",
            reference.enclosing.as_deref().unwrap_or_default()
        ),
        _ => reference.file.clone(),
    }
}

/// The referenced end as the pattern that matched it sees it: an
/// `external:` pattern names the package by the name it matched
/// (`external:json` rather than `external:python-stdlib`).
fn to_node(pattern: &Pattern, reference: &Reference) -> String {
    match (pattern, &reference.target) {
        (Pattern::Symbol(_), _) => format!("symbol:{}", reference.symbol),
        (Pattern::External(glob), Target::External(external)) => external
            .names
            .iter()
            .find(|name| pattern::text_matches(glob, name))
            .map_or_else(
                || reference.target.node(),
                |name| format!("external:{name}"),
            ),
        _ => reference.target.node(),
    }
}

/// A violation's identity: `from`, `to` and the layers (`layers` rules).
type Key = (String, String, Option<(usize, usize)>);

/// The dependencies of `graph` that break `rule`, with their references.
fn violations<'g>(graph: &'g Graph, rule: &Rule) -> BTreeMap<Key, Vec<&'g Reference>> {
    let mut found: BTreeMap<Key, Vec<&Reference>> = BTreeMap::new();
    for reference in &graph.references {
        let (source, target) = (referencing(reference), referenced(reference));
        let key = match rule {
            Rule::MustNotDepend { from, to } => {
                (from.matches(&source) && to.matches(&target) && !to.matches(&source))
                    .then(|| (from_node(from, reference), to_node(to, reference), None))
            }
            Rule::OnlyVia { from, to, via } => (from.matches(&source)
                && to.matches(&target)
                && !to.matches(&source)
                && !via.matches(&source))
            .then(|| (from_node(from, reference), to_node(to, reference), None)),
            Rule::Layers { order } => {
                let layer = |end: &End| order.iter().position(|p| p.matches(end));
                match (layer(&source), layer(&target)) {
                    (Some(i), Some(j)) if j < i => Some((
                        from_node(&order[i], reference),
                        to_node(&order[j], reference),
                        Some((i, j)),
                    )),
                    _ => None,
                }
            }
        };
        if let Some(key) = key {
            found.entry(key).or_default().push(reference);
        }
    }
    found
}

/// A violation in the form of SPEC section 8 (`{rule, kind, reason,
/// anchors}`), with `from`, `to`, the number of references and, for
/// `layers`, the layer indexes. Anchors: the referencing file at the line of
/// the first reference (1-based), then each referenced symbol, at head.
fn violation(
    version: &str,
    kind: &str,
    key: &Key,
    references: &[&Reference],
    context: &Context,
) -> Value {
    let (from, to, layers) = key;
    let first = references
        .iter()
        .min()
        .expect("a violation has a reference");
    let mut anchors = vec![json!({
        "kind": "file",
        "repo": context.repo,
        "path": first.file,
        "commit": context.head,
        "line": first.line + 1,
    })];
    let referenced: BTreeSet<&str> = references.iter().map(|r| r.symbol.as_str()).collect();
    anchors.extend(referenced.into_iter().map(|symbol| {
        json!({"kind": "symbol", "repo": context.repo, "symbol": symbol, "commit": context.head})
    }));
    let mut value = json!({
        "rule": version,
        "kind": kind,
        "reason": "reference",
        "from": from,
        "to": to,
        "references": references.len(),
        "anchors": anchors,
    });
    if let Some((from_layer, to_layer)) = layers {
        value["from_layer"] = json!(from_layer);
        value["to_layer"] = json!(to_layer);
    }
    value
}

/// Reads the rules file: an object from rule version to rule.
pub fn read_rules(path: &Path) -> Result<BTreeMap<String, Value>> {
    let text = fs::read_to_string(path)
        .map_err(|e| Error::new(format!("cannot read {}: {e}", path.display())))?;
    parse_rules(&text).map_err(|e| Error::new(format!("{}: {e}", path.display())))
}

pub fn parse_rules(text: &str) -> Result<BTreeMap<String, Value>> {
    let value: Value =
        serde_json::from_str(text).map_err(|e| Error::new(format!("not JSON: {e}")))?;
    let Value::Object(rules) = value else {
        return Err(Error::new(
            "the rules are an object from rule version to rule (what agatha_core.rules.rules_in_force returns)",
        ));
    };
    if rules.keys().any(String::is_empty) {
        return Err(Error::new("a rule version is empty"));
    }
    Ok(rules.into_iter().collect())
}

/// Evaluates `rules` on the head graph against the base graph (all head
/// violations count without a base).
pub fn evaluate(
    base: Option<&Graph>,
    head: &Graph,
    rules: &BTreeMap<String, Value>,
    context: &Context,
) -> Result<Evaluation> {
    let mut rule_versions = Vec::new();
    let mut ignored = Vec::new();
    let mut found = Vec::new();
    let mut notes = Vec::new();
    for (version, rule) in rules {
        match parse_rule(rule) {
            Parsed::Structural(kind, rule) => {
                rule_versions.push(version.clone());
                let before: BTreeSet<Key> = base
                    .map(|graph| violations(graph, &rule).into_keys().collect())
                    .unwrap_or_default();
                for (key, references) in violations(head, &rule) {
                    if !before.contains(&key) {
                        found.push(violation(version, kind, &key, &references, context));
                    }
                }
            }
            Parsed::Invalid(kind, why) => {
                rule_versions.push(version.clone());
                notes.push(format!("rule {version} ({kind}) is invalid: {why}"));
                found.push(
                    json!({"rule": version, "kind": kind, "reason": "invalid_rule", "anchors": []}),
                );
            }
            Parsed::Ignored(kind) => {
                let mut entry = json!({"rule": version});
                if let Some(kind) = kind {
                    entry["kind"] = json!(kind);
                }
                ignored.push(entry);
            }
        }
    }
    if !ignored.is_empty() {
        notes.push(format!(
            "{} rule(s) not evaluated: only must_not_depend, only_via and layers are structural; agatha_core.rules evaluates the others",
            ignored.len()
        ));
    }
    let mut keyed = found
        .into_iter()
        .map(|v| Ok((canonical::canonical(&v)?, v)))
        .collect::<Result<Vec<_>>>()?;
    keyed.sort_by(|a, b| a.0.cmp(&b.0));
    let violations: Vec<Value> = keyed.into_iter().map(|(_, v)| v).collect();

    let index_hash = match base {
        Some(base) => {
            normalize::index_hash(format!("{}\n{}\n", base.index_hash, head.index_hash).as_bytes())
        }
        None => head.index_hash.clone(),
    };
    let mut output = json!({
        "head": context.head,
        "head_index_hash": head.index_hash,
        "index_hash": index_hash,
        "repo": context.repo,
        "scanner_version": context.scanner_version,
        "rule_versions": rule_versions,
        "ignored": ignored,
        "result": if violations.is_empty() { "passed" } else { "failed" },
        "violations": violations,
    });
    if let (Some(commit), Some(graph)) = (&context.base, base) {
        output["base"] = json!(commit);
        output["base_index_hash"] = json!(graph.index_hash);
    }
    Ok(Evaluation {
        output: canonical::line(&output)?,
        notes,
    })
}

/// A full commit id (40 or 64 hexadecimal digits), lowercased.
fn full_commit(flag: &str, commit: &str) -> Result<String> {
    let commit = commit.to_ascii_lowercase();
    if !matches!(commit.len(), 40 | 64) || !commit.chars().all(|c| c.is_ascii_hexdigit()) {
        return Err(Error::new(format!(
            "{flag} must be a full commit id (40 or 64 hexadecimal digits), not `{commit}`"
        )));
    }
    Ok(commit)
}

/// The repository as SPEC section 7 writes it: host plus path, lowercase,
/// without scheme or `.git`.
fn check_repo(repo: &str) -> Result<()> {
    if repo != repo.to_lowercase()
        || repo.contains("://")
        || repo.ends_with(".git")
        || !repo.contains('/')
    {
        return Err(Error::new(format!(
            "--repo must be host/path, lowercase, without scheme or .git (github.com/org/api), not `{repo}`"
        )));
    }
    Ok(())
}

fn graph_of(index: &Path, flag: &str, commit: &str) -> Result<Graph> {
    let dir = index.join(commit);
    if !dir.is_dir() {
        return Err(Error::new(format!(
            "no index for {flag} {commit}: {} is not a directory (agatha-scan index --commit {commit} --out {})",
            dir.display(),
            dir.display()
        )));
    }
    let loaded = graph::load(&dir)?;
    graph::build(&loaded.index, &loaded.hash)
}

pub fn run(options: &Options) -> Result<Evaluation> {
    check_repo(&options.repo)?;
    let head = full_commit("--head", &options.head)?;
    let base = options
        .base
        .as_deref()
        .map(|b| full_commit("--base", b))
        .transpose()?;
    let rules = read_rules(&options.rules)?;
    let head_graph = graph_of(&options.index, "--head", &head)?;
    let base_graph = base
        .as_deref()
        .map(|b| graph_of(&options.index, "--base", b))
        .transpose()?;
    let context = Context {
        repo: options.repo.clone(),
        head,
        base,
        scanner_version: lock::scanner_version(),
    };
    evaluate(base_graph.as_ref(), &head_graph, &rules, &context)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::graph::tests::{doc, index, module, occ, py, scope};
    use crate::graph::{External, build};

    const V1: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000001";
    const V2: &str = "sha256:0000000000000000000000000000000000000000000000000000000000000002";
    const HEAD: &str = "1111111111111111111111111111111111111111";
    const BASE: &str = "2222222222222222222222222222222222222222";

    fn context(base: bool) -> Context {
        Context {
            repo: "github.com/org/shop".to_string(),
            head: HEAD.to_string(),
            base: base.then(|| BASE.to_string()),
            scanner_version: "0.1.0+lock.x".to_string(),
        }
    }

    fn rules(rules: &[(&str, Value)]) -> BTreeMap<String, Value> {
        rules
            .iter()
            .map(|(v, r)| (v.to_string(), r.clone()))
            .collect()
    }

    fn output(evaluation: &Evaluation) -> Value {
        serde_json::from_str(&evaluation.output).unwrap()
    }

    /// The fixture shop as a synthetic index: `calls` are (file, line,
    /// function symbol) references added to the clean state.
    fn shop(calls: &[(&str, i32, &str)]) -> Graph {
        let f = |m: &str, d: &str| py(m, d);
        let mut files: BTreeMap<&str, Vec<scip::types::Occurrence>> = BTreeMap::new();
        let defs = [
            ("shop/api/orders.py", "shop.api.orders", "post_order()."),
            (
                "shop/services/ordering.py",
                "shop.services.ordering",
                "place().",
            ),
            ("shop/domain/order.py", "shop.domain.order", "Order#"),
            ("shop/repo/orders.py", "shop.repo.orders", "save()."),
            ("shop/db/connection.py", "shop.db.connection", "connect()."),
            (
                "shop/payments/charge.py",
                "shop.payments.charge",
                "charge().",
            ),
            (
                "shop/inventory/stock.py",
                "shop.inventory.stock",
                "reserve().",
            ),
            (
                "shop/inventory/stock.py",
                "shop.inventory.stock",
                "release().",
            ),
        ];
        for (path, m, d) in defs {
            files
                .entry(path)
                .or_default()
                .extend([module(&f(m, "__init__:")), scope(&f(m, d), 5, 5, 20)]);
        }
        let mut add = |path: &'static str, line: i32, symbol: String| {
            files.get_mut(path).unwrap().push(occ(&symbol, line, 8, 8));
        };
        // The clean state: every reference goes down, the db only via repo.
        add(
            "shop/api/orders.py",
            2,
            f("shop.services.ordering", "place()."),
        );
        add(
            "shop/services/ordering.py",
            2,
            f("shop.domain.order", "Order#"),
        );
        add(
            "shop/services/ordering.py",
            3,
            f("shop.repo.orders", "save()."),
        );
        add(
            "shop/repo/orders.py",
            2,
            f("shop.db.connection", "connect()."),
        );
        add(
            "shop/payments/charge.py",
            2,
            f("shop.domain.order", "Order#"),
        );
        for (path, line, symbol) in calls {
            let path: &'static str = defs.iter().find(|d| d.0 == *path).unwrap().0;
            add(path, *line, symbol.to_string());
        }
        build(
            &index(files.into_iter().map(|(p, o)| doc(p, o)).collect()),
            "sha256:shop",
        )
        .unwrap()
    }

    fn fixture_rules() -> BTreeMap<String, Value> {
        rules(&[
            (
                V1,
                json!({"kind": "must_not_depend", "from": "shop/payments/**", "to": "shop/inventory/**"}),
            ),
            (
                V2,
                json!({"kind": "only_via", "from": "shop/**", "to": "shop/db/**", "via": "shop/repo/**"}),
            ),
            (
                "sha256:0000000000000000000000000000000000000000000000000000000000000003",
                json!({"kind": "layers", "order": ["shop/api/**", "shop/services/**", "shop/domain/**"]}),
            ),
        ])
    }

    #[test]
    fn the_clean_state_passes_every_rule() {
        let clean = shop(&[]);
        let evaluation = evaluate(Some(&clean), &clean, &fixture_rules(), &context(true)).unwrap();
        let out = output(&evaluation);
        assert_eq!(out["result"], "passed");
        assert_eq!(out["violations"], json!([]));
        assert_eq!(out["rule_versions"].as_array().unwrap().len(), 3);
        assert_eq!(out["ignored"], json!([]));
        // Without a base, the clean state passes too.
        let alone = evaluate(None, &clean, &fixture_rules(), &context(false)).unwrap();
        assert_eq!(output(&alone)["result"], "passed");
    }

    #[test]
    fn must_not_depend_reports_the_new_dependency_with_anchors() {
        let base = shop(&[]);
        let reserve = py("shop.inventory.stock", "reserve().");
        let head = shop(&[
            (
                "shop/payments/charge.py",
                3,
                &py("shop.inventory.stock", "__init__:"),
            ),
            ("shop/payments/charge.py", 3, &reserve),
            ("shop/payments/charge.py", 7, &reserve),
        ]);
        let out = output(&evaluate(Some(&base), &head, &fixture_rules(), &context(true)).unwrap());
        assert_eq!(out["result"], "failed");
        assert_eq!(
            out["violations"],
            json!([{
                "rule": V1,
                "kind": "must_not_depend",
                "reason": "reference",
                "from": "shop/payments/charge.py",
                "to": "shop/inventory/stock.py",
                "references": 3,
                "anchors": [
                    {"kind": "file", "repo": "github.com/org/shop", "path": "shop/payments/charge.py", "commit": HEAD, "line": 4},
                    {"kind": "symbol", "repo": "github.com/org/shop", "symbol": py("shop.inventory.stock", "__init__:"), "commit": HEAD},
                    {"kind": "symbol", "repo": "github.com/org/shop", "symbol": reserve, "commit": HEAD},
                ],
            }])
        );
    }

    #[test]
    fn only_via_reports_access_outside_via_and_allows_via_and_the_target_itself() {
        let connect = py("shop.db.connection", "connect().");
        let head = shop(&[("shop/services/ordering.py", 8, &connect)]);
        let out =
            output(&evaluate(Some(&shop(&[])), &head, &fixture_rules(), &context(true)).unwrap());
        let violations = out["violations"].as_array().unwrap();
        assert_eq!(violations.len(), 1, "{violations:?}");
        assert_eq!(violations[0]["kind"], "only_via");
        assert_eq!(violations[0]["rule"], V2);
        assert_eq!(violations[0]["from"], "shop/services/ordering.py");
        assert_eq!(violations[0]["to"], "shop/db/connection.py");
        assert_eq!(violations[0]["anchors"][0]["line"], 9);

        // shop/db referencing itself across files is inside `to`.
        let mut graph = shop(&[]);
        graph.references.push(Reference {
            file: "shop/db/pool.py".to_string(),
            line: 1,
            character: 0,
            symbol: connect.clone(),
            enclosing: None,
            target: Target::File("shop/db/connection.py".to_string()),
        });
        let out = output(&evaluate(None, &graph, &fixture_rules(), &context(false)).unwrap());
        assert_eq!(out["result"], "passed");
    }

    #[test]
    fn layers_report_a_reference_up_with_both_layers() {
        let head = shop(&[(
            "shop/domain/order.py",
            11,
            &py("shop.api.orders", "post_order()."),
        )]);
        let out =
            output(&evaluate(Some(&shop(&[])), &head, &fixture_rules(), &context(true)).unwrap());
        let violations = out["violations"].as_array().unwrap();
        assert_eq!(violations.len(), 1, "{violations:?}");
        assert_eq!(violations[0]["kind"], "layers");
        assert_eq!(violations[0]["from"], "shop/domain/order.py");
        assert_eq!(violations[0]["to"], "shop/api/orders.py");
        assert_eq!(violations[0]["from_layer"], 2);
        assert_eq!(violations[0]["to_layer"], 0);
        assert_eq!(violations[0]["anchors"][0]["line"], 12);
    }

    #[test]
    fn layers_ignore_files_outside_every_layer_and_take_the_first_match() {
        let order = json!({"kind": "layers", "order": ["src/api/**", "src/**"]});
        let graph = Graph {
            index_hash: "h".into(),
            files: vec![],
            references: vec![
                reference("src/core/a.py", "src/api/b.py"), // layer 1 -> 0: up
                reference("src/api/b.py", "src/core/a.py"), // 0 -> 1: down
                reference("tools/x.py", "src/api/b.py"),    // outside: free
                reference("src/api/b.py", "tools/x.py"),    // to outside: free
            ],
        };
        let out = output(&evaluate(None, &graph, &rules(&[(V1, order)]), &context(false)).unwrap());
        let violations = out["violations"].as_array().unwrap();
        assert_eq!(violations.len(), 1, "{violations:?}");
        assert_eq!(violations[0]["from"], "src/core/a.py");
    }

    fn reference(from: &str, to: &str) -> Reference {
        Reference {
            file: from.to_string(),
            line: 0,
            character: 0,
            symbol: format!("scip-python python . . `{to}`/f()."),
            enclosing: Some(format!("scip-python python . . `{from}`/g().")),
            target: Target::File(to.to_string()),
        }
    }

    fn external(from: &str, package: &str, symbol: &str) -> Reference {
        Reference {
            file: from.to_string(),
            line: 2,
            character: 0,
            symbol: symbol.to_string(),
            enclosing: None,
            target: Target::External(External {
                package: package.to_string(),
                names: vec![package.to_string()],
            }),
        }
    }

    #[test]
    fn external_patterns_match_packages() {
        let graph = Graph {
            index_hash: "h".into(),
            files: vec![],
            references: vec![
                external(
                    "src/api/a.py",
                    "httpx",
                    "scip-python python httpx 0.28.1 httpx/get().",
                ),
                external(
                    "src/http_client/c.py",
                    "httpx",
                    "scip-python python httpx 0.28.1 httpx/get().",
                ),
                external(
                    "src/api/a.py",
                    "requests",
                    "scip-python python requests 2.0 requests/get().",
                ),
            ],
        };
        let rule = json!({"kind": "only_via", "from": "src/**", "to": "external:httpx", "via": "src/http_client/**"});
        let out = output(&evaluate(None, &graph, &rules(&[(V1, rule)]), &context(false)).unwrap());
        let violations = out["violations"].as_array().unwrap();
        assert_eq!(violations.len(), 1, "{violations:?}");
        assert_eq!(violations[0]["from"], "src/api/a.py");
        assert_eq!(violations[0]["to"], "external:httpx");

        let glob = json!({"kind": "must_not_depend", "from": "src/api/**", "to": "external:re*"});
        let out = output(&evaluate(None, &graph, &rules(&[(V1, glob)]), &context(false)).unwrap());
        assert_eq!(out["violations"][0]["to"], "external:requests");
    }

    #[test]
    fn an_external_violation_names_the_package_as_the_rule_does() {
        let mut stdlib = external(
            "core/a.py",
            "python-stdlib",
            "scip-python python python-stdlib 3.11 subprocess/run().",
        );
        if let Target::External(e) = &mut stdlib.target {
            e.names = vec!["python-stdlib".to_string(), "subprocess".to_string()];
        }
        let graph = Graph {
            index_hash: "h".into(),
            files: vec![],
            references: vec![stdlib],
        };
        let rule =
            json!({"kind": "must_not_depend", "from": "core/**", "to": "external:subprocess"});
        let out = output(&evaluate(None, &graph, &rules(&[(V1, rule)]), &context(false)).unwrap());
        assert_eq!(out["violations"][0]["to"], "external:subprocess");
    }

    #[test]
    fn symbol_patterns_match_referenced_and_enclosing_symbols() {
        let reserve = py("shop.inventory.stock", "reserve().");
        let head = shop(&[("shop/payments/charge.py", 7, &reserve)]);
        let to_symbol = json!({"kind": "must_not_depend", "from": "shop/payments/**", "to": "symbol:*`shop.inventory.stock`/reserve()."});
        let out =
            output(&evaluate(None, &head, &rules(&[(V1, to_symbol)]), &context(false)).unwrap());
        assert_eq!(out["violations"][0]["to"], format!("symbol:{reserve}"));
        assert_eq!(out["violations"][0]["from"], "shop/payments/charge.py");

        let from_symbol = json!({"kind": "must_not_depend", "from": "symbol:*/charge().", "to": "shop/inventory/**"});
        let out =
            output(&evaluate(None, &head, &rules(&[(V1, from_symbol)]), &context(false)).unwrap());
        assert_eq!(
            out["violations"][0]["from"],
            format!("symbol:{}", py("shop.payments.charge", "charge()."))
        );

        let other = json!({"kind": "must_not_depend", "from": "symbol:*/refund().", "to": "shop/inventory/**"});
        let out = output(&evaluate(None, &head, &rules(&[(V1, other)]), &context(false)).unwrap());
        assert_eq!(out["result"], "passed");
    }

    #[test]
    fn violations_already_in_the_base_are_not_reported() {
        let reserve = py("shop.inventory.stock", "reserve().");
        let base = shop(&[("shop/payments/charge.py", 3, &reserve)]);
        // The head moves the call and calls another function of the same module.
        let head = shop(&[
            ("shop/payments/charge.py", 9, &reserve),
            (
                "shop/payments/charge.py",
                10,
                &py("shop.inventory.stock", "release()."),
            ),
        ]);
        let out = output(&evaluate(Some(&base), &head, &fixture_rules(), &context(true)).unwrap());
        assert_eq!(out["result"], "passed", "{out}");
        // Without the base, the same head fails.
        let out = output(&evaluate(None, &head, &fixture_rules(), &context(false)).unwrap());
        assert_eq!(out["result"], "failed");
    }

    #[test]
    fn evidence_and_unknown_rules_are_ignored_and_listed() {
        let rules = rules(&[
            (
                V1,
                json!({"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}),
            ),
            (
                V2,
                json!({"kind": "threshold", "source": "semgrep", "metric": "error", "op": "<=", "value": 0}),
            ),
            ("sha256:3", json!({"kind": "no_such_kind"})),
            ("sha256:4", json!({"no": "kind"})),
            ("sha256:5", json!("not an object")),
        ]);
        let evaluation = evaluate(None, &shop(&[]), &rules, &context(false)).unwrap();
        let out = output(&evaluation);
        assert_eq!(out["result"], "passed");
        assert_eq!(out["rule_versions"], json!([]));
        assert_eq!(
            out["ignored"],
            json!([
                {"rule": V1, "kind": "requires_evidence"},
                {"rule": V2, "kind": "threshold"},
                {"rule": "sha256:3", "kind": "no_such_kind"},
                {"rule": "sha256:4"},
                {"rule": "sha256:5"},
            ])
        );
        assert!(
            evaluation
                .notes
                .iter()
                .any(|n| n.contains("5 rule(s) not evaluated"))
        );
    }

    #[test]
    fn a_structural_rule_without_its_fields_is_an_invalid_rule_violation() {
        let rules = rules(&[
            (V1, json!({"kind": "must_not_depend", "from": "src/**"})),
            (
                V2,
                json!({"kind": "only_via", "from": "src/**", "to": "external:", "via": "x/**"}),
            ),
            ("sha256:3", json!({"kind": "layers", "order": []})),
            ("sha256:4", json!({"kind": "layers", "order": ["a/**", 3]})),
            (
                "sha256:5",
                json!({"kind": "must_not_depend", "from": "/abs/**", "to": "b/**"}),
            ),
        ]);
        let clean = shop(&[]);
        let evaluation = evaluate(Some(&clean), &clean, &rules, &context(true)).unwrap();
        let out = output(&evaluation);
        assert_eq!(out["result"], "failed");
        let reasons: Vec<(&str, &str)> = out["violations"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| (v["rule"].as_str().unwrap(), v["reason"].as_str().unwrap()))
            .collect();
        assert_eq!(reasons.len(), 5);
        assert!(reasons.iter().all(|(_, reason)| *reason == "invalid_rule"));
        assert_eq!(out["violations"][0]["anchors"], json!([]));
        assert_eq!(out["rule_versions"].as_array().unwrap().len(), 5);
        assert_eq!(evaluation.notes.len(), 5);
        assert!(
            evaluation.notes[0].contains("to is missing"),
            "{:?}",
            evaluation.notes
        );
    }

    #[test]
    fn output_names_commits_hashes_and_sorts_everything() {
        let base = shop(&[]);
        let mut head = shop(&[
            (
                "shop/payments/charge.py",
                3,
                &py("shop.inventory.stock", "reserve()."),
            ),
            (
                "shop/domain/order.py",
                11,
                &py("shop.api.orders", "post_order()."),
            ),
            (
                "shop/services/ordering.py",
                8,
                &py("shop.db.connection", "connect()."),
            ),
        ]);
        head.index_hash = "sha256:head".to_string();
        let first = evaluate(Some(&base), &head, &fixture_rules(), &context(true)).unwrap();
        let again = evaluate(Some(&base), &head, &fixture_rules(), &context(true)).unwrap();
        assert_eq!(first.output, again.output);
        assert!(first.output.ends_with("}\n") && !first.output.contains(": "));
        let out = output(&first);
        assert_eq!(out["base"], BASE);
        assert_eq!(out["head"], HEAD);
        assert_eq!(out["base_index_hash"], "sha256:shop");
        assert_eq!(out["head_index_hash"], "sha256:head");
        assert_eq!(
            out["index_hash"],
            normalize::index_hash(b"sha256:shop\nsha256:head\n")
        );
        assert_eq!(out["scanner_version"], "0.1.0+lock.x");
        let kinds: Vec<&str> = out["violations"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v["kind"].as_str().unwrap())
            .collect();
        assert_eq!(kinds.len(), 3);
        let texts: Vec<String> = out["violations"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| canonical::canonical(v).unwrap())
            .collect();
        let mut sorted = texts.clone();
        sorted.sort();
        assert_eq!(texts, sorted);
        // Without a base: the head's hash, no base fields.
        let alone = output(&evaluate(None, &head, &fixture_rules(), &context(false)).unwrap());
        assert_eq!(alone["index_hash"], "sha256:head");
        assert!(alone.get("base").is_none() && alone.get("base_index_hash").is_none());
    }

    #[test]
    fn rules_files_are_objects_from_version_to_rule() {
        assert_eq!(
            parse_rules(r#"{"v": {"kind": "layers"}}"#).unwrap().len(),
            1
        );
        assert!(parse_rules(r#"[{"kind": "layers"}]"#).is_err());
        assert!(parse_rules(r#"{"": {}}"#).is_err());
        assert!(parse_rules("not json").is_err());
    }

    #[test]
    fn commits_and_repos_are_checked() {
        assert!(full_commit("--head", &"A".repeat(40)).is_ok());
        assert!(full_commit("--head", &"a".repeat(64)).is_ok());
        assert!(full_commit("--head", "abc1234").is_err());
        assert!(full_commit("--head", &"g".repeat(40)).is_err());
        assert!(check_repo("github.com/org/api").is_ok());
        for bad in [
            "GitHub.com/org/api",
            "https://github.com/org/api",
            "github.com/org/api.git",
            "api",
        ] {
            assert!(check_repo(bad).is_err(), "{bad}");
        }
    }
}
