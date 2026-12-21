//! `agatha-scan graph --index DIR`: the dependency graph of a normalized index
//! (decision 0077).
//!
//! Every occurrence that is not a definition, of a global symbol, is a
//! reference from its document. Its target is:
//!
//! - the files that define the symbol (a definition occurrence in a document);
//! - the file a tree-sitter fallback symbol names (`symbols::file_of`);
//! - otherwise a third-party package, `external:<package>`: the package of the
//!   symbol. A Python symbol that names no package (scip-python puts some
//!   symbols of imported packages in the repository's `. .`; the fallback
//!   knows only the module) takes the package other symbols of the index give
//!   its top-level module, else the module. A symbol of the repository's own
//!   package that nothing defines (a namespace package, a JSON module) is no
//!   dependency.
//!
//! References inside one file are not dependencies. A reference's enclosing
//! symbol is the innermost definition whose enclosing range holds it, else
//! the file's module symbol (the definition at 0:0-0:0). The output is the
//! canonical JSON of files, file edges and symbol edges, all sorted.

use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::Path;

use scip::types::{Index, Occurrence, SymbolRole};
use serde_json::{Value, json};

use crate::normalize::{self, Range};
use crate::symbols;
use crate::{Error, Result};

/// Where both indexers put a file's module definition.
const MODULE_RANGE: Range = Range {
    start_line: 0,
    start_character: 0,
    end_line: 0,
    end_character: 0,
};

/// A third-party package a reference reaches.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct External {
    /// The graph node's name: `external:<package>`.
    pub package: String,
    /// The names `external:<name>` patterns match: the package, its PEP 503
    /// form and top-level module for Python, the package of `@types/<name>`.
    pub names: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub enum Target {
    File(String),
    External(External),
}

impl Target {
    /// The graph node: a repository path or `external:<package>`.
    pub fn node(&self) -> String {
        match self {
            Target::File(path) => path.clone(),
            Target::External(external) => format!("external:{}", external.package),
        }
    }
}

/// A reference from one file to another file or to a package.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct Reference {
    /// The referencing file.
    pub file: String,
    /// Zero-based start of the occurrence.
    pub line: i32,
    pub character: i32,
    /// The referenced symbol.
    pub symbol: String,
    /// The definition enclosing the reference, when the index tells.
    pub enclosing: Option<String>,
    pub target: Target,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct File {
    pub path: String,
    pub language: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Graph {
    /// `sha256:<hex>` of the index the graph comes from.
    pub index_hash: String,
    /// The index's documents, in path order.
    pub files: Vec<File>,
    /// References between different files, sorted.
    pub references: Vec<Reference>,
}

/// A normalized index read from a directory written by `agatha-scan index`.
#[derive(Debug, Clone)]
pub struct Loaded {
    pub index: Index,
    pub hash: String,
}

/// Reads `index.scip` and `index.hash` from `dir` and checks that the hash is
/// the index's.
pub fn load(dir: &Path) -> Result<Loaded> {
    let scip = dir.join("index.scip");
    let bytes = fs::read(&scip).map_err(|e| {
        Error::new(format!(
            "cannot read {}: {e} (agatha-scan index --out writes it)",
            scip.display()
        ))
    })?;
    let hash_file = dir.join("index.hash");
    let recorded = fs::read_to_string(&hash_file)
        .map_err(|e| Error::new(format!("cannot read {}: {e}", hash_file.display())))?;
    let hash = normalize::index_hash(&bytes);
    if recorded.trim_end_matches('\n') != hash {
        return Err(Error::new(format!(
            "{} does not match {} ({hash}): the index changed after it was written",
            hash_file.display(),
            scip.display()
        )));
    }
    let index =
        normalize::read(&bytes).map_err(|e| Error::new(format!("{}: {e}", scip.display())))?;
    // An index written before the check, or by another tool, is refused too.
    normalize::check_nfc(&index).map_err(|e| Error::new(format!("{}: {e}", scip.display())))?;
    Ok(Loaded { index, hash })
}

/// The canonical JSON line of the graph of the index in `dir`.
pub fn run(dir: &Path) -> Result<String> {
    let loaded = load(dir)?;
    crate::json::line(&build(&loaded.index, &loaded.hash)?.to_json())
}

fn is_definition(occurrence: &Occurrence) -> bool {
    occurrence.symbol_roles & SymbolRole::Definition as i32 != 0
}

fn contains(outer: &Range, inner: &Range) -> bool {
    (outer.start_line, outer.start_character) <= (inner.start_line, inner.start_character)
        && (inner.end_line, inner.end_character) <= (outer.end_line, outer.end_character)
}

/// PEP 503 normalized name: lowercase, runs of `-`, `_` and `.` as one `-`.
fn pep503(name: &str) -> String {
    let mut out = String::new();
    let mut separator = false;
    for c in name.chars() {
        if matches!(c, '-' | '_' | '.') {
            separator = true;
            continue;
        }
        if separator && !out.is_empty() {
            out.push('-');
        }
        separator = false;
        out.extend(c.to_lowercase());
    }
    out
}

/// The package of `@types/<name>`: `name`, or `@scope/name` for `scope__name`.
fn typed_package(name: &str) -> Option<String> {
    let typed = name.strip_prefix("@types/")?;
    Some(match typed.split_once("__") {
        Some((scope, rest)) => format!("@{scope}/{rest}"),
        None => typed.to_string(),
    })
}

/// Whether a Python module (`a.b`) names a directory or file of the
/// repository: a namespace package has no definition but is not external.
fn repo_module(module: &str, paths: &BTreeSet<String>) -> bool {
    let dir = module.replace('.', "/");
    paths.iter().any(|path| {
        path.starts_with(&format!("{dir}/"))
            || path.contains(&format!("/{dir}/"))
            || path.starts_with(&format!("{dir}."))
            || path.contains(&format!("/{dir}."))
    })
}

/// What the index tells about packages, to name the package of a symbol
/// nothing in it defines.
struct Packages {
    /// The index's documents.
    paths: BTreeSet<String>,
    /// Top-level Python module -> the packages scip-python names it with.
    modules: BTreeMap<String, BTreeSet<String>>,
    /// `(manager, name)` of the packages that define symbols in the index.
    own: BTreeSet<(String, String)>,
}

/// The top-level module of a symbol's first namespace (`a` for `` `a.b`/ ``).
fn top_module(descriptors: &str) -> Option<String> {
    let module = symbols::first_namespace(descriptors)?;
    Some(module.split('.').next().unwrap_or(&module).to_string())
}

impl Packages {
    fn of(index: &Index, defined: &BTreeMap<&str, BTreeSet<&str>>) -> Packages {
        let mut modules: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
        let all = index
            .documents
            .iter()
            .flat_map(|d| d.occurrences.iter().map(|o| o.symbol.as_str()))
            .chain(index.external_symbols.iter().map(|s| s.symbol.as_str()));
        for symbol in all {
            if let Some(parsed) = symbols::parse(symbol)
                && parsed.scheme != symbols::SCHEME
                && parsed.manager == "python"
                && parsed.name != "."
                && let Some(top) = top_module(parsed.descriptors)
            {
                modules.entry(top).or_default().insert(parsed.name);
            }
        }
        let own = defined
            .keys()
            .filter_map(|symbol| symbols::parse(symbol))
            .filter(|parsed| parsed.scheme != symbols::SCHEME)
            .map(|parsed| (parsed.manager, parsed.name))
            .collect();
        Packages {
            paths: index
                .documents
                .iter()
                .map(|d| d.relative_path.clone())
                .collect(),
            modules,
            own,
        }
    }

    /// A Python import of top-level module `top` that names no package: the
    /// packages other symbols of the index give that module, else the module.
    fn python_module(&self, top: &str, names: &mut BTreeSet<String>) -> String {
        names.insert(top.to_string());
        match self.modules.get(top) {
            Some(packages) => {
                for package in packages {
                    names.insert(package.clone());
                    names.insert(pep503(package));
                }
                packages.first().cloned().unwrap_or_default()
            }
            None => top.to_string(),
        }
    }

    /// The package of a symbol nothing in the index defines. `None` for a
    /// malformed symbol, and for one of the repository itself (a namespace
    /// package, a JSON module of its own npm package).
    fn external(&self, symbol: &str) -> Option<External> {
        let parsed = symbols::parse(symbol)?;
        let top = top_module(parsed.descriptors);
        let mut names = BTreeSet::new();
        let package = if parsed.manager == "python" && parsed.name == "." {
            // scip-python names some symbols of imported packages this way.
            let module = symbols::first_namespace(parsed.descriptors)?;
            if repo_module(&module, &self.paths) {
                return None;
            }
            self.python_module(top.as_deref()?, &mut names)
        } else if parsed.manager == "python" && parsed.scheme == symbols::SCHEME {
            // The fallback names the package by its top-level module.
            self.python_module(&parsed.name, &mut names)
        } else if parsed.manager == "python" {
            names.insert(pep503(&parsed.name));
            names.extend(top);
            parsed.name.clone()
        } else {
            if parsed.scheme != symbols::SCHEME
                && self
                    .own
                    .contains(&(parsed.manager.clone(), parsed.name.clone()))
            {
                return None;
            }
            names.extend(typed_package(&parsed.name));
            parsed.name.clone()
        };
        if package.is_empty() || package == "." {
            return None;
        }
        names.insert(package.clone());
        Some(External {
            package,
            names: names.into_iter().collect(),
        })
    }
}

/// One document's definitions with an enclosing range, and its module symbol.
struct Enclosing {
    module: Option<String>,
    scopes: Vec<(Range, String)>,
}

impl Enclosing {
    fn of(&self, range: &Range) -> Option<String> {
        self.scopes
            .iter()
            .filter(|(scope, _)| contains(scope, range))
            // Innermost: the latest start, then the earliest end.
            .max_by_key(|(scope, symbol)| {
                (
                    (scope.start_line, scope.start_character),
                    Reverse((scope.end_line, scope.end_character)),
                    Reverse(symbol.as_str()),
                )
            })
            .map(|(_, symbol)| symbol.clone())
            .or_else(|| self.module.clone())
    }
}

pub fn build(index: &Index, index_hash: &str) -> Result<Graph> {
    let mut defined: BTreeMap<&str, BTreeSet<&str>> = BTreeMap::new();
    for document in &index.documents {
        for occurrence in &document.occurrences {
            if is_definition(occurrence) && !symbols::is_local(&occurrence.symbol) {
                defined
                    .entry(occurrence.symbol.as_str())
                    .or_default()
                    .insert(document.relative_path.as_str());
            }
        }
    }

    let packages = Packages::of(index, &defined);

    let mut references = BTreeSet::new();
    let mut files = Vec::new();
    for document in &index.documents {
        let path = document.relative_path.as_str();
        files.push(File {
            path: path.to_string(),
            language: document.language.clone(),
        });
        let mut enclosing = Enclosing {
            module: None,
            scopes: Vec::new(),
        };
        for occurrence in &document.occurrences {
            if !is_definition(occurrence) || symbols::is_local(&occurrence.symbol) {
                continue;
            }
            let range = normalize::range(occurrence)?;
            if range == Some(MODULE_RANGE) && enclosing.module.is_none() {
                enclosing.module = Some(occurrence.symbol.clone());
            }
            if let Some(scope) = normalize::enclosing_range(occurrence)? {
                enclosing.scopes.push((scope, occurrence.symbol.clone()));
            }
        }
        for occurrence in &document.occurrences {
            let symbol = occurrence.symbol.as_str();
            if is_definition(occurrence) || symbol.is_empty() || symbols::is_local(symbol) {
                continue;
            }
            let Some(range) = normalize::range(occurrence)? else {
                continue;
            };
            let targets: Vec<Target> = match defined.get(symbol) {
                Some(files) => files.iter().map(|f| Target::File(f.to_string())).collect(),
                None => match symbols::file_of(symbol) {
                    Some(file) => vec![Target::File(file)],
                    None => packages
                        .external(symbol)
                        .map(Target::External)
                        .into_iter()
                        .collect(),
                },
            };
            for target in targets {
                if target == Target::File(path.to_string()) {
                    continue;
                }
                references.insert(Reference {
                    file: path.to_string(),
                    line: range.start_line,
                    character: range.start_character,
                    symbol: symbol.to_string(),
                    enclosing: enclosing.of(&range),
                    target,
                });
            }
        }
    }
    Ok(Graph {
        index_hash: index_hash.to_string(),
        files,
        references: references.into_iter().collect(),
    })
}

impl Graph {
    /// `{index_hash, files, edges, symbols}`: file edges `{from, to,
    /// references}` and symbol edges `{file, from, to, target, references}`
    /// (from the enclosing symbol), each counting the references they stand for.
    pub fn to_json(&self) -> Value {
        let mut edges: BTreeMap<(String, String), u64> = BTreeMap::new();
        let mut symbol_edges: BTreeMap<(String, String, String, String), u64> = BTreeMap::new();
        for reference in &self.references {
            let node = reference.target.node();
            *edges
                .entry((reference.file.clone(), node.clone()))
                .or_default() += 1;
            if let Some(enclosing) = &reference.enclosing {
                *symbol_edges
                    .entry((
                        reference.file.clone(),
                        enclosing.clone(),
                        reference.symbol.clone(),
                        node,
                    ))
                    .or_default() += 1;
            }
        }
        json!({
            "index_hash": self.index_hash,
            "files": self.files.iter().map(|f| json!({"path": f.path, "language": f.language})).collect::<Vec<_>>(),
            "edges": edges.into_iter().map(|((from, to), n)| json!({"from": from, "to": to, "references": n})).collect::<Vec<_>>(),
            "symbols": symbol_edges.into_iter().map(|((file, from, to, target), n)| {
                json!({"file": file, "from": from, "to": to, "target": target, "references": n})
            }).collect::<Vec<_>>(),
        })
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use scip::types::occurrence::{Typed_enclosing_range, Typed_range};
    use scip::types::{Document, MultiLineRange, SingleLineRange};

    pub(crate) const DEFINITION: i32 = SymbolRole::Definition as i32;

    pub(crate) fn occ(symbol: &str, line: i32, character: i32, roles: i32) -> Occurrence {
        let mut o = Occurrence::new();
        o.symbol = symbol.to_string();
        o.symbol_roles = roles;
        let mut r = SingleLineRange::new();
        r.line = line;
        r.start_character = character;
        r.end_character = character + 1;
        o.typed_range = Some(Typed_range::SingleLineRange(r));
        o
    }

    /// A definition enclosing lines `from..=to`.
    pub(crate) fn scope(symbol: &str, line: i32, from: i32, to: i32) -> Occurrence {
        let mut o = occ(symbol, line, 4, DEFINITION);
        let mut r = MultiLineRange::new();
        r.start_line = from;
        r.end_line = to;
        r.end_character = 80;
        o.typed_enclosing_range = Some(Typed_enclosing_range::MultiLineEnclosingRange(r));
        o
    }

    /// The module definition at 0:0-0:0.
    pub(crate) fn module(symbol: &str) -> Occurrence {
        let mut o = Occurrence::new();
        o.symbol = symbol.to_string();
        o.symbol_roles = DEFINITION;
        o.typed_range = Some(Typed_range::SingleLineRange(SingleLineRange::new()));
        o
    }

    pub(crate) fn doc(path: &str, occurrences: Vec<Occurrence>) -> Document {
        let mut d = Document::new();
        d.relative_path = path.to_string();
        d.language = "Python".to_string();
        d.occurrences = occurrences;
        d
    }

    pub(crate) fn index(documents: Vec<Document>) -> Index {
        let mut index = Index::new();
        index.documents = documents;
        index
    }

    pub(crate) fn py(module: &str, descriptor: &str) -> String {
        format!("scip-python python . . `{module}`/{descriptor}")
    }

    fn file(path: &str) -> Target {
        Target::File(path.to_string())
    }

    fn targets(graph: &Graph) -> Vec<(String, String)> {
        graph
            .references
            .iter()
            .map(|r| (r.file.clone(), r.target.node()))
            .collect()
    }

    #[test]
    fn a_reference_points_to_the_file_defining_its_symbol() {
        let connect = py("shop.db.connection", "connect().");
        let index = index(vec![
            doc(
                "shop/db/connection.py",
                vec![
                    module(&py("shop.db.connection", "__init__:")),
                    scope(&connect, 3, 3, 4),
                ],
            ),
            doc(
                "shop/repo/orders.py",
                vec![
                    module(&py("shop.repo.orders", "__init__:")),
                    occ(&py("shop.db.connection", "__init__:"), 2, 5, 8),
                    occ(&connect, 2, 31, 8),
                    scope(&py("shop.repo.orders", "save()."), 6, 6, 8),
                    occ(&connect, 7, 17, 8),
                ],
            ),
        ]);
        let graph = build(&index, "sha256:x").unwrap();
        assert_eq!(graph.references.len(), 3);
        assert!(
            graph
                .references
                .iter()
                .all(|r| r.file == "shop/repo/orders.py"
                    && r.target == file("shop/db/connection.py"))
        );
        // Imports belong to the module; the call to the function around it.
        let enclosing: Vec<_> = graph
            .references
            .iter()
            .map(|r| (r.line, r.enclosing.clone().unwrap()))
            .collect();
        assert_eq!(
            enclosing,
            [
                (2, py("shop.repo.orders", "__init__:")),
                (2, py("shop.repo.orders", "__init__:")),
                (7, py("shop.repo.orders", "save().")),
            ]
        );
    }

    #[test]
    fn references_inside_a_file_and_to_locals_are_not_edges() {
        let f = py("a", "f().");
        let index = index(vec![doc(
            "a.py",
            vec![
                module(&py("a", "__init__:")),
                scope(&f, 1, 1, 3),
                occ(&f, 5, 0, 8),
                occ("local 0", 2, 4, DEFINITION),
                occ("local 0", 3, 4, 8),
            ],
        )]);
        assert!(build(&index, "h").unwrap().references.is_empty());
    }

    #[test]
    fn the_innermost_enclosing_definition_wins() {
        let class = py("m", "C#");
        let method = py("m", "C#run().");
        let index = index(vec![
            doc(
                "m.py",
                vec![
                    scope(&class, 1, 1, 9),
                    scope(&method, 2, 2, 5),
                    occ(&py("n", "g()."), 3, 8, 8),
                    occ(&py("n", "g()."), 7, 8, 8),
                ],
            ),
            doc("n.py", vec![occ(&py("n", "g()."), 0, 4, DEFINITION)]),
        ]);
        let graph = build(&index, "h").unwrap();
        let enclosing: Vec<_> = graph
            .references
            .iter()
            .map(|r| r.enclosing.clone())
            .collect();
        assert_eq!(enclosing, [Some(method), Some(class)]);
    }

    #[test]
    fn without_scopes_or_module_the_enclosing_symbol_is_unknown() {
        let index = index(vec![
            doc("a.py", vec![occ(&py("b", "f()."), 3, 0, 8)]),
            doc("b.py", vec![occ(&py("b", "f()."), 0, 4, DEFINITION)]),
        ]);
        let graph = build(&index, "h").unwrap();
        assert_eq!(graph.references[0].enclosing, None);
        assert_eq!(graph.to_json()["symbols"], json!([]));
        assert_eq!(graph.to_json()["edges"][0]["to"], "b.py");
    }

    #[test]
    fn third_party_symbols_are_external_packages() {
        let index = index(vec![doc(
            "app.py",
            vec![
                occ("scip-python python httpx 0.28.1 httpx/__init__:", 0, 7, 8),
                occ(
                    "scip-python python PyYAML 6.0.2 `yaml.loader`/Loader#",
                    1,
                    0,
                    8,
                ),
                occ(
                    "scip-python python python-stdlib 3.11 builtins/str#",
                    2,
                    0,
                    8,
                ),
                // scip-python quirk: an imported package's symbol in the `. .` package.
                occ(
                    "scip-python python . . `anyio._core._synchronization`/Event#",
                    3,
                    0,
                    8,
                ),
                occ(
                    "scip-typescript npm @types/node 22.0.0 `fs.d.ts`/readFile().",
                    4,
                    0,
                    0,
                ),
                occ(
                    "scip-typescript npm @types/babel__core 7.0.0 `index.d.ts`/x.",
                    5,
                    0,
                    0,
                ),
            ],
        )]);
        let graph = build(&index, "h").unwrap();
        let externals: Vec<(String, Vec<String>)> = graph
            .references
            .iter()
            .map(|r| match &r.target {
                Target::External(e) => (r.target.node(), e.names.clone()),
                Target::File(f) => panic!("{f}"),
            })
            .collect();
        let names = |v: &[&str]| v.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        assert_eq!(
            externals,
            [
                ("external:httpx".to_string(), names(&["httpx"])),
                (
                    "external:PyYAML".to_string(),
                    names(&["PyYAML", "pyyaml", "yaml"])
                ),
                (
                    "external:python-stdlib".to_string(),
                    names(&["builtins", "python-stdlib"])
                ),
                ("external:anyio".to_string(), names(&["anyio"])),
                (
                    "external:@types/node".to_string(),
                    names(&["@types/node", "node"])
                ),
                (
                    "external:@types/babel__core".to_string(),
                    names(&["@babel/core", "@types/babel__core"])
                ),
            ]
        );
    }

    fn external_of(graph: &Graph, line: i32) -> (String, Vec<String>) {
        let reference = graph.references.iter().find(|r| r.line == line).unwrap();
        match &reference.target {
            Target::External(e) => (reference.target.node(), e.names.clone()),
            Target::File(f) => panic!("{f}"),
        }
    }

    #[test]
    fn python_symbols_without_a_package_take_the_package_of_their_module() {
        let index = index(vec![doc(
            "app.py",
            vec![
                occ(
                    "scip-python python mcp-types 2.3.0 mcp_types/__init__:",
                    0,
                    0,
                    8,
                ),
                occ(
                    "scip-python python . . `mcp_types._types`/InputRequiredResult#",
                    1,
                    0,
                    8,
                ),
                occ(
                    "scip-python python python-stdlib 3.11 builtins/str#",
                    2,
                    0,
                    8,
                ),
                occ("scip-python python . . builtins/IPPROTO_IPV6#", 3, 0, 8),
                occ(
                    &symbols::external_symbol("python", "builtins", "builtins"),
                    4,
                    0,
                    2,
                ),
                occ(
                    &symbols::external_symbol("python", "httpx2", "httpx2.client"),
                    5,
                    0,
                    2,
                ),
            ],
        )]);
        let graph = build(&index, "h").unwrap();
        let names = |v: &[&str]| v.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        let mcp = (
            "external:mcp-types".to_string(),
            names(&["mcp-types", "mcp_types"]),
        );
        let stdlib = (
            "external:python-stdlib".to_string(),
            names(&["builtins", "python-stdlib"]),
        );
        assert_eq!(external_of(&graph, 0), mcp);
        assert_eq!(external_of(&graph, 1), mcp);
        assert_eq!(external_of(&graph, 2), stdlib);
        assert_eq!(external_of(&graph, 3), stdlib);
        assert_eq!(external_of(&graph, 4), stdlib);
        assert_eq!(
            external_of(&graph, 5),
            ("external:httpx2".to_string(), names(&["httpx2"]))
        );
    }

    #[test]
    fn undefined_symbols_of_an_own_npm_package_are_not_dependencies() {
        // web/src/version.test.ts imports ../package.json, which is no document.
        let index = index(vec![doc(
            "web/src/version.test.ts",
            vec![
                occ(
                    "scip-typescript npm @agathaos/web 0.0.0 src/`version.test.ts`/",
                    0,
                    0,
                    DEFINITION,
                ),
                occ(
                    "scip-typescript npm @agathaos/web 0.0.0 `package.json`/",
                    1,
                    0,
                    0,
                ),
                occ(
                    "scip-typescript npm vitest 4.0.0 `index.d.ts`/expect.",
                    2,
                    0,
                    0,
                ),
            ],
        )]);
        let graph = build(&index, "h").unwrap();
        assert_eq!(
            targets(&graph),
            [(
                "web/src/version.test.ts".to_string(),
                "external:vitest".to_string()
            )]
        );
    }

    #[test]
    fn an_undefined_symbol_of_a_repository_module_is_not_external() {
        // A namespace package (no __init__.py) has no definition.
        let index = index(vec![
            doc("app.py", vec![occ(&py("pkg", "__init__:"), 0, 7, 8)]),
            doc("pkg/sub.py", vec![]),
        ]);
        assert!(build(&index, "h").unwrap().references.is_empty());
    }

    #[test]
    fn fallback_file_symbols_point_to_their_file() {
        let index = index(vec![
            doc(
                "web/vite.config.ts",
                vec![
                    module(&symbols::file_symbol("web/vite.config.ts")),
                    occ(&symbols::file_symbol("web/src/env.ts"), 1, 20, 0),
                    occ(&symbols::external_symbol("npm", "vite", "vite"), 0, 20, 0),
                ],
            ),
            doc("web/src/env.ts", vec![]),
        ]);
        let graph = build(&index, "h").unwrap();
        assert_eq!(
            targets(&graph),
            [
                (
                    "web/vite.config.ts".to_string(),
                    "external:vite".to_string()
                ),
                (
                    "web/vite.config.ts".to_string(),
                    "web/src/env.ts".to_string()
                ),
            ]
        );
    }

    #[test]
    fn a_symbol_defined_in_several_files_points_to_each_other_one() {
        let merged = "scip-typescript npm app 1.0 src/`types.ts`/Config#";
        let index = index(vec![
            doc(
                "src/a.ts",
                vec![occ(merged, 0, 0, DEFINITION), occ(merged, 3, 0, 0)],
            ),
            doc("src/b.ts", vec![occ(merged, 0, 0, DEFINITION)]),
        ]);
        assert_eq!(
            targets(&build(&index, "h").unwrap()),
            [("src/a.ts".to_string(), "src/b.ts".to_string())]
        );
    }

    #[test]
    fn the_json_counts_references_per_edge_in_canonical_order() {
        let g = py("b", "g().");
        let index = index(vec![
            doc(
                "a.py",
                vec![
                    module(&py("a", "__init__:")),
                    occ(&g, 1, 0, 8),
                    occ(&g, 4, 0, 8),
                    occ("scip-python python httpx 0.28.1 httpx/get().", 5, 0, 8),
                ],
            ),
            doc("b.py", vec![occ(&g, 0, 4, DEFINITION)]),
        ]);
        let value = build(&index, "sha256:abc").unwrap().to_json();
        assert_eq!(
            crate::json::canonical(&value).unwrap(),
            crate::json::canonical(&json!({
                "index_hash": "sha256:abc",
                "files": [{"path": "a.py", "language": "Python"}, {"path": "b.py", "language": "Python"}],
                "edges": [
                    {"from": "a.py", "to": "b.py", "references": 2},
                    {"from": "a.py", "to": "external:httpx", "references": 1},
                ],
                "symbols": [
                    {"file": "a.py", "from": py("a", "__init__:"), "to": g, "target": "b.py", "references": 2},
                    {"file": "a.py", "from": py("a", "__init__:"), "to": "scip-python python httpx 0.28.1 httpx/get().", "target": "external:httpx", "references": 1},
                ],
            }))
            .unwrap()
        );
    }

    #[test]
    fn pep503_names() {
        assert_eq!(pep503("PyYAML"), "pyyaml");
        assert_eq!(pep503("zope.interface"), "zope-interface");
        assert_eq!(pep503("a__b-_c"), "a-b-c");
    }
}
