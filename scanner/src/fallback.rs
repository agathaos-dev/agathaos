//! The tree-sitter fallback of `agatha-scan index` (decision 0078): Python and
//! TypeScript files that no SCIP indexer covered (TypeScript without a
//! `tsconfig.json`, files an indexer excludes) get a SCIP document with their
//! imports only.
//!
//! Each document defines its module symbol (`symbols::file_symbol`) at
//! 0:0-0:0 and has one `Import` occurrence per import, at the module name or
//! specifier: a file symbol when the import resolves to a tracked file, else
//! `symbols::external_symbol` for a third-party package. Imports that resolve
//! to nothing (a relative path to an untracked file) are left out. Tracked
//! symlinks are not read.
//!
//! - Python: `import a.b`, `from a.b import c` (the submodule `a/b/c.py` when
//!   it exists), relative imports. Absolute modules are looked up under the
//!   root, `src/`, and each directory with a tracked `pyproject.toml` or
//!   `setup.py` and its `src/`; otherwise the package is the top-level module.
//! - TypeScript: `import`/`export ... from`, `import x = require()`,
//!   `import()` and `require()` with a string. Relative specifiers resolve as
//!   TypeScript does without path mapping (extensions, `index`, `.js` written
//!   for `.ts`); bare ones name a package (`@scope/name`, `name`; `node:` is
//!   `node`).

use std::collections::BTreeSet;
use std::fs;
use std::path::Path;

use protobuf::{EnumOrUnknown, MessageField};
use scip::types::occurrence::Typed_range;
use scip::types::symbol_information::Kind;
use scip::types::{
    Document, Index, Metadata, MultiLineRange, Occurrence, PositionEncoding, SingleLineRange,
    SymbolInformation, SymbolRole, TextEncoding,
};
use tree_sitter::{Language, Node, Parser};

use crate::symbols;
use crate::{Error, Result};

/// The grammar crates, as the index's `tool_info.arguments` name them. A test
/// checks them against Cargo.lock.
pub const PYTHON_GRAMMAR: &str = "tree-sitter-python 0.25.0";
pub const TYPESCRIPT_GRAMMAR: &str = "tree-sitter-typescript 0.23.2";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Grammar {
    Python,
    TypeScript,
    Tsx,
}

impl Grammar {
    pub fn of(path: &str) -> Option<Grammar> {
        let name = path.rsplit('/').next().unwrap_or(path);
        let extension = name.rsplit_once('.').map(|(_, e)| e)?;
        match extension {
            "py" | "pyi" => Some(Grammar::Python),
            "ts" | "mts" | "cts" => Some(Grammar::TypeScript),
            "tsx" => Some(Grammar::Tsx),
            _ => None,
        }
    }

    fn language(self) -> Language {
        match self {
            Grammar::Python => tree_sitter_python::LANGUAGE.into(),
            Grammar::TypeScript => tree_sitter_typescript::LANGUAGE_TYPESCRIPT.into(),
            Grammar::Tsx => tree_sitter_typescript::LANGUAGE_TSX.into(),
        }
    }

    /// SCIP's name of the language, as the indexers write it.
    fn scip_language(self) -> &'static str {
        match self {
            Grammar::Python => "Python",
            Grammar::TypeScript => "TypeScript",
            Grammar::Tsx => "TypeScriptReact",
        }
    }

    fn label(self) -> &'static str {
        match self {
            Grammar::Python => PYTHON_GRAMMAR,
            Grammar::TypeScript | Grammar::Tsx => TYPESCRIPT_GRAMMAR,
        }
    }
}

/// The fallback's part of an index, and the grammars it used.
#[derive(Debug, Clone)]
pub struct Fallback {
    pub index: Index,
    /// `tool_info.arguments` labels of the grammars used, sorted.
    pub grammars: Vec<String>,
}

/// Documents for the tracked files with a grammar that `covered` lacks, read
/// from the checkout at `root`.
pub fn index(
    root: &Path,
    files: &BTreeSet<String>,
    covered: &BTreeSet<String>,
) -> Result<Fallback> {
    let mut index = Index::new();
    let mut grammars = BTreeSet::new();
    for path in files.iter().filter(|f| !covered.contains(*f)) {
        let Some(grammar) = Grammar::of(path) else {
            continue;
        };
        let file = root.join(path);
        // A tracked symlink could point outside the checkout, or at a device
        // that never ends: only regular files are read.
        let metadata = fs::symlink_metadata(&file)
            .map_err(|e| Error::new(format!("cannot read {path}: {e}")))?;
        if !metadata.file_type().is_file() {
            continue;
        }
        let source = fs::read(&file).map_err(|e| Error::new(format!("cannot read {path}: {e}")))?;
        index
            .documents
            .push(document(path, grammar, &source, files)?);
        grammars.insert(grammar.label().to_string());
    }
    let mut metadata = Metadata::new();
    metadata.text_document_encoding = EnumOrUnknown::new(TextEncoding::UTF8);
    index.metadata = MessageField::some(metadata);
    Ok(Fallback {
        index,
        grammars: grammars.into_iter().collect(),
    })
}

/// The SCIP document of one file.
pub fn document(
    path: &str,
    grammar: Grammar,
    source: &[u8],
    files: &BTreeSet<String>,
) -> Result<Document> {
    let mut parser = Parser::new();
    parser
        .set_language(&grammar.language())
        .map_err(|e| Error::new(format!("tree-sitter cannot load its grammar: {e}")))?;
    let tree = parser
        .parse(source, None)
        .ok_or_else(|| Error::new(format!("tree-sitter could not parse {path}")))?;

    let module = symbols::file_symbol(path);
    let mut document = Document::new();
    document.relative_path = path.to_string();
    document.language = grammar.scip_language().to_string();
    document.position_encoding =
        EnumOrUnknown::new(PositionEncoding::UTF8CodeUnitOffsetFromLineStart);
    document.occurrences.push(occurrence(
        &module,
        Span::default(),
        SymbolRole::Definition as i32,
    ));
    let mut information = SymbolInformation::new();
    information.symbol = module;
    information.kind = EnumOrUnknown::new(Kind::File);
    document.symbols.push(information);

    let imports = match grammar {
        Grammar::Python => python_imports(tree.root_node(), source, path, files),
        Grammar::TypeScript | Grammar::Tsx => {
            typescript_imports(tree.root_node(), source, path, files)
        }
    };
    for (span, symbol) in imports {
        document
            .occurrences
            .push(occurrence(&symbol, span, SymbolRole::Import as i32));
    }
    Ok(document)
}

/// A node's position: zero-based lines and byte columns.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Span {
    start: (usize, usize),
    end: (usize, usize),
}

impl Span {
    fn of(node: Node) -> Span {
        let (s, e) = (node.start_position(), node.end_position());
        Span {
            start: (s.row, s.column),
            end: (e.row, e.column),
        }
    }
}

fn occurrence(symbol: &str, span: Span, roles: i32) -> Occurrence {
    let int = |n: usize| i32::try_from(n).unwrap_or(i32::MAX);
    let mut o = Occurrence::new();
    o.symbol = symbol.to_string();
    o.symbol_roles = roles;
    o.typed_range = Some(if span.start.0 == span.end.0 {
        let mut r = SingleLineRange::new();
        r.line = int(span.start.0);
        r.start_character = int(span.start.1);
        r.end_character = int(span.end.1);
        Typed_range::SingleLineRange(r)
    } else {
        let mut r = MultiLineRange::new();
        r.start_line = int(span.start.0);
        r.start_character = int(span.start.1);
        r.end_line = int(span.end.0);
        r.end_character = int(span.end.1);
        Typed_range::MultiLineRange(r)
    });
    o
}

fn text<'s>(node: Node, source: &'s [u8]) -> Option<&'s str> {
    node.utf8_text(source).ok()
}

/// Every node of the tree, in document order.
fn walk(root: Node, visit: &mut impl FnMut(Node)) {
    let mut cursor = root.walk();
    let mut stack = vec![root];
    while let Some(node) = stack.pop() {
        visit(node);
        let children: Vec<Node> = node.named_children(&mut cursor).collect();
        stack.extend(children.into_iter().rev());
    }
}

/// `dir/a/b` with `.` and `..` segments resolved; `None` above the root.
fn join(dir: &str, relative: &str) -> Option<String> {
    let mut parts: Vec<&str> = dir.split('/').filter(|s| !s.is_empty()).collect();
    for segment in relative.split('/') {
        match segment {
            "" | "." => {}
            ".." => {
                parts.pop()?;
            }
            other => parts.push(other),
        }
    }
    Some(parts.join("/"))
}

fn parent(path: &str) -> &str {
    path.rsplit_once('/').map_or("", |(dir, _)| dir)
}

// Python.

/// The tracked file of module path `a/b` under `dir`.
fn python_file(dir: &str, module: &str, files: &BTreeSet<String>) -> Option<String> {
    let base = join(dir, module).filter(|base| !base.is_empty())?;
    [
        format!("{base}.py"),
        format!("{base}.pyi"),
        format!("{base}/__init__.py"),
        format!("{base}/__init__.pyi"),
    ]
    .into_iter()
    .find(|candidate| files.contains(candidate))
}

/// Where absolute imports are looked up, in order.
fn python_roots(files: &BTreeSet<String>) -> Vec<String> {
    let mut roots = vec![String::new(), "src".to_string()];
    for file in files {
        let name = file.rsplit('/').next().unwrap_or(file);
        if name == "pyproject.toml" || name == "setup.py" {
            let dir = parent(file);
            if !dir.is_empty() {
                roots.push(dir.to_string());
                roots.push(format!("{dir}/src"));
            }
        }
    }
    let mut seen = BTreeSet::new();
    roots.retain(|root| seen.insert(root.clone()));
    roots
}

/// The symbol a Python module import refers to: `level` leading dots, then
/// the dotted `module` (may be empty for `from . import x`).
fn python_target(
    level: usize,
    module: &str,
    path: &str,
    files: &BTreeSet<String>,
    roots: &[String],
) -> Option<String> {
    let slashed = module.replace('.', "/");
    if level > 0 {
        let mut dir = parent(path).to_string();
        for _ in 1..level {
            if dir.is_empty() {
                return None;
            }
            dir = parent(&dir).to_string();
        }
        let file = if slashed.is_empty() {
            ["__init__.py", "__init__.pyi"]
                .iter()
                .map(|init| join(&dir, init))
                .find_map(|candidate| candidate.filter(|c| files.contains(c)))
        } else {
            python_file(&dir, &slashed, files)
        };
        return file.map(|f| symbols::file_symbol(&f));
    }
    if module.is_empty() {
        return None;
    }
    match roots
        .iter()
        .find_map(|root| python_file(root, &slashed, files))
    {
        Some(file) => Some(symbols::file_symbol(&file)),
        None => {
            let top = module.split('.').next().unwrap_or(module);
            Some(symbols::external_symbol("python", top, module))
        }
    }
}

fn python_imports(
    root: Node,
    source: &[u8],
    path: &str,
    files: &BTreeSet<String>,
) -> Vec<(Span, String)> {
    let roots = python_roots(files);
    let mut found = Vec::new();
    walk(root, &mut |node| match node.kind() {
        "import_statement" => {
            let mut cursor = node.walk();
            for name in node.children_by_field_name("name", &mut cursor) {
                let dotted = if name.kind() == "aliased_import" {
                    name.child_by_field_name("name")
                } else {
                    Some(name)
                };
                if let Some(dotted) = dotted
                    && let Some(module) = text(dotted, source)
                    && let Some(symbol) = python_target(0, module, path, files, &roots)
                {
                    found.push((Span::of(dotted), symbol));
                }
            }
        }
        "import_from_statement" => {
            let Some(module_node) = node.child_by_field_name("module_name") else {
                return;
            };
            let (level, module) = if module_node.kind() == "relative_import" {
                let mut cursor = module_node.walk();
                let mut level = 0;
                let mut module = "";
                for child in module_node.children(&mut cursor) {
                    match child.kind() {
                        "import_prefix" => {
                            level = text(child, source).map_or(0, |dots| dots.trim().len())
                        }
                        "dotted_name" => module = text(child, source).unwrap_or_default(),
                        _ => {}
                    }
                }
                (level, module)
            } else {
                (0, text(module_node, source).unwrap_or_default())
            };
            // `from a import b` imports the submodule a/b when it exists.
            let mut submodules = false;
            let mut cursor = node.walk();
            for name in node.children_by_field_name("name", &mut cursor) {
                let dotted = if name.kind() == "aliased_import" {
                    name.child_by_field_name("name")
                } else {
                    Some(name)
                };
                let Some(dotted) = dotted else { continue };
                let Some(name) = text(dotted, source) else {
                    continue;
                };
                let full = if module.is_empty() {
                    name.to_string()
                } else {
                    format!("{module}.{name}")
                };
                if let Some(symbol) = python_target(level, &full, path, files, &roots)
                    && symbols::file_of(&symbol).is_some()
                {
                    found.push((Span::of(dotted), symbol));
                    submodules = true;
                }
            }
            if !submodules && let Some(symbol) = python_target(level, module, path, files, &roots) {
                found.push((Span::of(module_node), symbol));
            }
        }
        _ => {}
    });
    found
}

// TypeScript.

const TS_EXTENSIONS: [&str; 10] = [
    ".ts", ".tsx", ".d.ts", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".json",
];

fn typescript_file(dir: &str, specifier: &str, files: &BTreeSet<String>) -> Option<String> {
    let base = join(dir, specifier)?;
    let mut candidates = vec![base.clone()];
    // ESM TypeScript imports `./a.js` for `./a.ts`.
    for (js, ts) in [
        (".js", ".ts"),
        (".jsx", ".tsx"),
        (".mjs", ".mts"),
        (".cjs", ".cts"),
    ] {
        if let Some(stem) = base.strip_suffix(js) {
            candidates.push(format!("{stem}{ts}"));
            if js == ".js" {
                candidates.push(format!("{stem}.tsx"));
            }
        }
    }
    candidates.extend(TS_EXTENSIONS.iter().map(|e| format!("{base}{e}")));
    candidates.extend(TS_EXTENSIONS.iter().map(|e| format!("{base}/index{e}")));
    candidates.into_iter().find(|c| files.contains(c))
}

/// The package a bare specifier names.
fn package_of(specifier: &str) -> Option<String> {
    if specifier.starts_with("node:") {
        return Some("node".to_string());
    }
    let mut segments = specifier.split('/');
    let first = segments.next().filter(|s| !s.is_empty())?;
    if first.starts_with('@') {
        let second = segments.next().filter(|s| !s.is_empty())?;
        Some(format!("{first}/{second}"))
    } else {
        Some(first.to_string())
    }
}

fn typescript_target(specifier: &str, path: &str, files: &BTreeSet<String>) -> Option<String> {
    if specifier.starts_with("./")
        || specifier.starts_with("../")
        || specifier == "."
        || specifier == ".."
    {
        return typescript_file(parent(path), specifier, files).map(|f| symbols::file_symbol(&f));
    }
    if specifier.starts_with('/') {
        return None;
    }
    package_of(specifier).map(|package| symbols::external_symbol("npm", &package, specifier))
}

/// The text of a string literal node without its quotes.
fn string_value<'s>(node: Node, source: &'s [u8]) -> Option<&'s str> {
    if node.kind() != "string" {
        return None;
    }
    let raw = text(node, source)?;
    raw.get(1..raw.len().checked_sub(1)?)
}

fn typescript_imports(
    root: Node,
    source: &[u8],
    path: &str,
    files: &BTreeSet<String>,
) -> Vec<(Span, String)> {
    let mut found = Vec::new();
    let mut add = |string: Node| {
        if let Some(specifier) = string_value(string, source)
            && let Some(symbol) = typescript_target(specifier, path, files)
        {
            found.push((Span::of(string), symbol));
        }
    };
    walk(root, &mut |node| match node.kind() {
        "import_statement" | "export_statement" | "import_require_clause" => {
            if let Some(source_node) = node.child_by_field_name("source") {
                add(source_node);
            }
        }
        "call_expression" => {
            let is_import = node.child_by_field_name("function").is_some_and(|f| {
                f.kind() == "import"
                    || (f.kind() == "identifier" && text(f, source) == Some("require"))
            });
            if is_import
                && let Some(arguments) = node.child_by_field_name("arguments")
                && let Some(first) = arguments.named_child(0)
            {
                add(first);
            }
        }
        _ => {}
    });
    found
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::normalize;

    fn files(paths: &[&str]) -> BTreeSet<String> {
        paths.iter().map(|p| p.to_string()).collect()
    }

    /// (line, start character, symbol) of each import occurrence.
    fn imports(path: &str, source: &str, tracked: &[&str]) -> Vec<(i32, i32, String)> {
        let grammar = Grammar::of(path).unwrap();
        let document = document(path, grammar, source.as_bytes(), &files(tracked)).unwrap();
        document
            .occurrences
            .iter()
            .filter(|o| o.symbol_roles == SymbolRole::Import as i32)
            .map(|o| {
                let r = normalize::range(o).unwrap().unwrap();
                (r.start_line, r.start_character, o.symbol.clone())
            })
            .collect()
    }

    fn file(path: &str) -> String {
        symbols::file_symbol(path)
    }

    #[test]
    fn grammars_follow_the_extension() {
        assert_eq!(Grammar::of("a/b.py"), Some(Grammar::Python));
        assert_eq!(Grammar::of("stubs/x.pyi"), Some(Grammar::Python));
        assert_eq!(Grammar::of("web/vite.config.ts"), Some(Grammar::TypeScript));
        assert_eq!(Grammar::of("src/types.d.ts"), Some(Grammar::TypeScript));
        assert_eq!(Grammar::of("a.mts"), Some(Grammar::TypeScript));
        assert_eq!(Grammar::of("src/App.tsx"), Some(Grammar::Tsx));
        assert_eq!(Grammar::of("a.js"), None);
        assert_eq!(Grammar::of("Makefile"), None);
        assert_eq!(Grammar::of("dir.py/README"), None);
    }

    #[test]
    fn a_document_defines_its_module_and_names_its_language() {
        let document = document(
            "src/App.tsx",
            Grammar::Tsx,
            b"export const A = <div/>;\n",
            &files(&[]),
        )
        .unwrap();
        assert_eq!(document.language, "TypeScriptReact");
        assert_eq!(document.relative_path, "src/App.tsx");
        let module = &document.occurrences[0];
        assert_eq!(module.symbol, file("src/App.tsx"));
        assert_eq!(module.symbol_roles, SymbolRole::Definition as i32);
        assert_eq!(
            normalize::range(module).unwrap(),
            Some(normalize::Range {
                start_line: 0,
                start_character: 0,
                end_line: 0,
                end_character: 0
            })
        );
        assert_eq!(document.symbols[0].symbol, file("src/App.tsx"));
    }

    #[test]
    fn python_absolute_imports_resolve_to_tracked_modules_or_packages() {
        let tracked = [
            "tools/release.py",
            "shop/__init__.py",
            "shop/db/__init__.py",
            "shop/db/connection.py",
            "core/pyproject.toml",
            "core/src/agatha_core/models.py",
        ];
        let source = "import os.path\nimport shop.db.connection as c\nfrom shop.db import connection\nfrom shop.db import pool\nfrom agatha_core.models import Event\nimport httpx, shop\n";
        assert_eq!(
            imports("tools/release.py", source, &tracked),
            [
                (0, 7, symbols::external_symbol("python", "os", "os.path")),
                (1, 7, file("shop/db/connection.py")),
                (2, 20, file("shop/db/connection.py")),
                (3, 5, file("shop/db/__init__.py")),
                (4, 5, file("core/src/agatha_core/models.py")),
                (5, 7, symbols::external_symbol("python", "httpx", "httpx")),
                (5, 14, file("shop/__init__.py")),
            ]
        );
    }

    #[test]
    fn python_relative_imports_resolve_from_the_package() {
        let tracked = [
            "pkg/__init__.py",
            "pkg/sub/__init__.py",
            "pkg/sub/mod.py",
            "pkg/sub/sibling.py",
            "pkg/util.py",
        ];
        let source = "from . import sibling\nfrom .sibling import f\nfrom .. import util\nfrom ..util import g\nfrom . import nothing\nfrom .missing import x\nfrom .... import too_far\n";
        assert_eq!(
            imports("pkg/sub/mod.py", source, &tracked),
            [
                (0, 14, file("pkg/sub/sibling.py")),
                (1, 5, file("pkg/sub/sibling.py")),
                (2, 15, file("pkg/util.py")),
                (3, 5, file("pkg/util.py")),
                (4, 5, file("pkg/sub/__init__.py")),
            ]
        );
    }

    #[test]
    fn python_imports_inside_functions_count() {
        let source = "def f():\n    import shop.db.connection\n";
        assert_eq!(
            imports("x.py", source, &["x.py", "shop/db/connection.py"]),
            [(1, 11, file("shop/db/connection.py"))]
        );
    }

    #[test]
    fn typescript_specifiers_resolve_to_files_or_packages() {
        let tracked = [
            "web/vite.config.ts",
            "web/src/env.ts",
            "web/src/lib/index.tsx",
            "web/src/esm.ts",
            "web/package.json",
        ];
        let source = r#"import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import env from "./src/env";
export { x } from "./src/lib";
import { y } from "./src/esm.js";
import fs from "node:fs";
import missing from "./src/missing";
const pkg = require("./package.json");
const lazy = await import("@scope/pkg/deep/path");
import type { T } from "/absolute";
"#;
        assert_eq!(
            imports("web/vite.config.ts", source, &tracked),
            [
                (0, 29, symbols::external_symbol("npm", "vite", "vite")),
                (
                    1,
                    18,
                    symbols::external_symbol("npm", "@vitejs/plugin-react", "@vitejs/plugin-react")
                ),
                (2, 16, file("web/src/env.ts")),
                (3, 18, file("web/src/lib/index.tsx")),
                (4, 18, file("web/src/esm.ts")),
                (5, 15, symbols::external_symbol("npm", "node", "node:fs")),
                (7, 20, file("web/package.json")),
                (
                    8,
                    26,
                    symbols::external_symbol("npm", "@scope/pkg", "@scope/pkg/deep/path")
                ),
            ]
        );
    }

    #[test]
    fn tsx_files_parse_with_the_tsx_grammar() {
        let source = "import { Inbox } from \"./Inbox\";\nexport const App = () => <Inbox />;\n";
        assert_eq!(
            imports("src/App.tsx", source, &["src/App.tsx", "src/Inbox.tsx"]),
            [(0, 22, file("src/Inbox.tsx"))]
        );
    }

    #[test]
    fn import_require_clauses_count() {
        let source = "import x = require(\"./x\");\n";
        assert_eq!(
            imports("a.ts", source, &["a.ts", "x.ts"]),
            [(0, 19, file("x.ts"))]
        );
    }

    #[test]
    fn only_files_without_a_document_are_indexed() {
        let tmp = tempfile::tempdir().unwrap();
        fs::create_dir_all(tmp.path().join("src")).unwrap();
        fs::write(tmp.path().join("src/a.ts"), "import { b } from \"./b\";\n").unwrap();
        fs::write(tmp.path().join("src/b.ts"), "export const b = 1;\n").unwrap();
        fs::write(tmp.path().join("README.md"), "# x\n").unwrap();
        let tracked = files(&["README.md", "src/a.ts", "src/b.ts"]);
        let fallback = index(tmp.path(), &tracked, &files(&["src/b.ts"])).unwrap();
        let paths: Vec<&str> = fallback
            .index
            .documents
            .iter()
            .map(|d| d.relative_path.as_str())
            .collect();
        assert_eq!(paths, ["src/a.ts"]);
        assert_eq!(fallback.grammars, [TYPESCRIPT_GRAMMAR]);

        let none = index(tmp.path(), &tracked, &tracked).unwrap();
        assert!(none.index.documents.is_empty() && none.grammars.is_empty());
    }

    /// A tracked symlink is not read: it could point outside the checkout,
    /// or at a device that never ends (`a.py -> /dev/zero`).
    #[cfg(unix)]
    #[test]
    fn symlinks_are_not_read() {
        let tmp = tempfile::tempdir().unwrap();
        fs::write(tmp.path().join("real.ts"), "import a from \"axios\";\n").unwrap();
        std::os::unix::fs::symlink("/dev/zero", tmp.path().join("zero.py")).unwrap();
        std::os::unix::fs::symlink("real.ts", tmp.path().join("link.ts")).unwrap();
        let tracked = files(&["link.ts", "real.ts", "zero.py"]);
        let fallback = index(tmp.path(), &tracked, &files(&[])).unwrap();
        let paths: Vec<&str> = fallback
            .index
            .documents
            .iter()
            .map(|d| d.relative_path.as_str())
            .collect();
        assert_eq!(paths, ["real.ts"]);
    }

    #[test]
    fn grammar_labels_match_cargo_lock() {
        let lock = include_str!("../Cargo.lock");
        for label in [PYTHON_GRAMMAR, TYPESCRIPT_GRAMMAR] {
            let (name, version) = label.split_once(' ').unwrap();
            assert!(
                lock.contains(&format!("name = \"{name}\"\nversion = \"{version}\"\n")),
                "{label} is not the version in Cargo.lock"
            );
        }
    }
}
