//! `agatha-scan index` (docs/specs/05-scanner-rules-gates.md).
//!
//! The tests marked `#[ignore]` run the real pinned indexers. CI installs them
//! as a setup step and runs `cargo test -- --include-ignored`; locally, run
//! `agatha-scan indexers install` and set AGATHA_SCAN_CACHE.

mod common;

use std::fs;

use agatha_scan::{lock, normalize};
use common::*;
use sha2::{Digest, Sha256};

const PYTHON_DOCUMENTS: [&str; 15] = [
    "shop/__init__.py",
    "shop/api/__init__.py",
    "shop/api/orders.py",
    "shop/db/__init__.py",
    "shop/db/connection.py",
    "shop/domain/__init__.py",
    "shop/domain/order.py",
    "shop/inventory/__init__.py",
    "shop/inventory/stock.py",
    "shop/payments/__init__.py",
    "shop/payments/charge.py",
    "shop/repo/__init__.py",
    "shop/repo/orders.py",
    "shop/services/__init__.py",
    "shop/services/ordering.py",
];

const TYPESCRIPT_DOCUMENTS: [&str; 7] = [
    "src/api/orders.ts",
    "src/db/connection.ts",
    "src/domain/order.ts",
    "src/inventory/stock.ts",
    "src/payments/charge.ts",
    "src/repo/orders.ts",
    "src/services/ordering.ts",
];

fn paths(index: &scip::types::Index) -> Vec<String> {
    index
        .documents
        .iter()
        .map(|d| d.relative_path.clone())
        .collect()
}

fn hex_sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

/// Every occurrence of `path` whose symbol ends with `suffix` and that is not a definition.
fn references(index: &scip::types::Index, path: &str, suffix: &str) -> usize {
    let document = index
        .documents
        .iter()
        .find(|d| d.relative_path == path)
        .unwrap();
    document
        .occurrences
        .iter()
        .filter(|o| o.symbol.ends_with(suffix) && o.symbol_roles & 1 == 0)
        .count()
}

// Usage and checkout errors: no indexer runs, no network.

#[test]
fn index_needs_repo_commit_and_out() {
    let out = scanner().arg("index").output().unwrap();
    assert_eq!(out.status.code(), Some(2));
}

#[test]
fn a_repo_without_python_or_typescript_gets_an_empty_index() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    fs::create_dir_all(&repo).unwrap();
    fs::write(repo.join("README.md"), "nothing to index\n").unwrap();
    let commit = commit_all(&repo, "docs only");
    let out = tmp.path().join("out");
    let empty_cache = tmp.path().join("cache");

    let result = index(&repo, &commit, &out, &empty_cache);
    assert!(result.status.success(), "{}", stderr(&result));

    let bytes = fs::read(out.join("index.scip")).unwrap();
    let index = normalize::read(&bytes).unwrap();
    assert!(index.documents.is_empty());
    assert_eq!(index.metadata.project_root, normalize::PROJECT_ROOT);
    let tool = index.metadata.tool_info.as_ref().unwrap();
    assert_eq!(tool.name, "agatha-scan");
    assert_eq!(tool.version, lock::scanner_version());
    assert!(tool.arguments.is_empty());
    let hash = fs::read_to_string(out.join("index.hash")).unwrap();
    assert_eq!(hash, format!("sha256:{}\n", hex_sha256(&bytes)));
    assert_eq!(String::from_utf8(result.stdout).unwrap(), hash);
}

#[test]
fn missing_indexers_name_the_install_command() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("python/repo", "")]);

    let result = index(
        &repo,
        &commit,
        &tmp.path().join("out"),
        &tmp.path().join("cache"),
    );
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains("not installed"), "{message}");
    assert!(
        message.contains("agatha-scan indexers install"),
        "{message}"
    );
    assert!(!tmp.path().join("out").join("index.scip").exists());
}

#[cfg(unix)]
#[test]
fn missing_node_is_a_clear_error() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("python/repo", "")]);
    let cache = tmp.path().join("cache");
    fake_installed_cache(&cache);
    let path = tool_dir(&tmp.path().join("bin"), &["git"]);

    let result = scanner()
        .env("PATH", &path)
        .args(["index", "--repo"])
        .arg(&repo)
        .args(["--commit", &commit, "--out"])
        .arg(tmp.path().join("out"))
        .arg("--cache")
        .arg(&cache)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains("Node.js"), "{message}");
    assert!(message.contains("not found"), "{message}");
}

#[cfg(unix)]
#[test]
fn old_node_is_a_clear_error() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("typescript/repo", "")]);
    let cache = tmp.path().join("cache");
    fake_installed_cache(&cache);
    let path = tool_dir(&tmp.path().join("bin"), &["git"]);
    fake_tool(&path, "node", "v20.11.1");

    let result = scanner()
        .env("PATH", &path)
        .args(["index", "--repo"])
        .arg(&repo)
        .args(["--commit", &commit, "--out"])
        .arg(tmp.path().join("out"))
        .arg("--cache")
        .arg(&cache)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains("20.11.1"), "{message}");
    assert!(message.contains("22.13.0"), "{message}");
}

#[cfg(unix)]
#[test]
fn missing_python_is_a_clear_error() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("python/repo", "")]);
    let cache = tmp.path().join("cache");
    fake_installed_cache(&cache);
    let path = tool_dir(&tmp.path().join("bin"), &["git"]);
    fake_tool(&path, "node", "v24.0.0");

    let result = scanner()
        .env("PATH", &path)
        .args(["index", "--repo"])
        .arg(&repo)
        .args(["--commit", &commit, "--out"])
        .arg(tmp.path().join("out"))
        .arg("--cache")
        .arg(&cache)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains("python3"), "{message}");
    assert!(message.contains("not found"), "{message}");
}

#[cfg(unix)]
#[test]
fn old_python_is_a_clear_error() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("python/repo", "")]);
    let cache = tmp.path().join("cache");
    fake_installed_cache(&cache);
    let path = tool_dir(&tmp.path().join("bin"), &["git", "node"]);
    fake_tool(
        &path,
        "python3",
        r#"{"version": [3, 9, 18], "packages": []}"#,
    );

    let result = scanner()
        .env("PATH", &path)
        .args(["index", "--repo"])
        .arg(&repo)
        .args(["--commit", &commit, "--out"])
        .arg(tmp.path().join("out"))
        .arg("--cache")
        .arg(&cache)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains("3.9.18"), "{message}");
    assert!(message.contains("3.10"), "{message}");
}

#[test]
fn the_commit_must_be_checked_out() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let first = fixture_repo(&repo, &[("python/repo", "")]);
    copy_tree(&fixture("python/violations/layers"), &repo);
    let second = commit_all(&repo, "head");
    assert_ne!(first, second);

    let result = index(
        &repo,
        &first,
        &tmp.path().join("out"),
        &tmp.path().join("cache"),
    );
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains(&second), "{message}");
    assert!(message.contains("check out"), "{message}");
}

#[test]
fn modified_tracked_files_are_refused() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("python/repo", "")]);
    fs::write(repo.join("shop/domain/order.py"), "# edited\n").unwrap();

    let result = index(
        &repo,
        &commit,
        &tmp.path().join("out"),
        &tmp.path().join("cache"),
    );
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains("shop/domain/order.py"), "{message}");
}

/// An untracked module would change how tracked files resolve their imports,
/// so it is refused, not only left out of the documents.
#[test]
fn untracked_files_are_refused() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("python/repo", "")]);
    fs::write(repo.join("shop/helper.py"), "def f() -> None: ...\n").unwrap();

    let result = index(
        &repo,
        &commit,
        &tmp.path().join("out"),
        &tmp.path().join("cache"),
    );
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains("shop/helper.py (untracked)"), "{message}");
}

#[test]
fn ignored_files_pass_the_checkout_check() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    fs::create_dir_all(&repo).unwrap();
    fs::write(repo.join(".gitignore"), "build/\n").unwrap();
    let commit = fixture_repo(&repo, &[("python/repo", "")]);
    fs::create_dir_all(repo.join("build")).unwrap();
    fs::write(repo.join("build/generated.py"), "X = 1\n").unwrap();

    // The next check, on the (empty) cache, is the one that fails.
    let result = index(
        &repo,
        &commit,
        &tmp.path().join("out"),
        &tmp.path().join("cache"),
    );
    assert_eq!(result.status.code(), Some(1));
    assert!(
        stderr(&result).contains("not installed"),
        "{}",
        stderr(&result)
    );
}

#[test]
fn an_unknown_commit_is_refused() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    fixture_repo(&repo, &[("python/repo", "")]);

    let missing = "0123456789abcdef0123456789abcdef01234567";
    let result = index(
        &repo,
        missing,
        &tmp.path().join("out"),
        &tmp.path().join("cache"),
    );
    assert_eq!(result.status.code(), Some(1));
    assert!(stderr(&result).contains(missing), "{}", stderr(&result));
}

#[test]
fn the_commit_must_be_a_hex_id() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    fixture_repo(&repo, &[("python/repo", "")]);

    for commit in ["HEAD", "main", "abc", "0123456789abcdeg"] {
        let result = index(
            &repo,
            commit,
            &tmp.path().join("out"),
            &tmp.path().join("cache"),
        );
        assert_eq!(result.status.code(), Some(1), "{commit}");
        assert!(
            stderr(&result).contains("hexadecimal"),
            "{}",
            stderr(&result)
        );
    }
}

#[test]
fn repo_must_be_the_root_of_the_checkout() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("python/repo", "")]);

    let result = index(
        &repo.join("shop"),
        &commit,
        &tmp.path().join("out"),
        &tmp.path().join("cache"),
    );
    assert_eq!(result.status.code(), Some(1));
    assert!(stderr(&result).contains("root"), "{}", stderr(&result));
}

// The real indexers.

#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn python_fixture_is_indexed() {
    let cache = installed_cache();
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("python/repo", "")]);
    let out = tmp.path().join("out");

    let result = index(&repo, &commit, &out, &cache);
    assert!(result.status.success(), "{}", stderr(&result));
    let index = read_index(&out);

    assert_eq!(paths(&index), PYTHON_DOCUMENTS);
    assert!(index.documents.iter().all(|d| d.language == "Python"));
    assert_eq!(index.metadata.project_root, normalize::PROJECT_ROOT);
    let tool = index.metadata.tool_info.as_ref().unwrap();
    assert_eq!(
        tool.arguments,
        [format!("scip-python {}", python_version())]
    );
    // The repository references the database through the repo module.
    assert_eq!(
        references(
            &index,
            "shop/repo/orders.py",
            "`shop.db.connection`/connect()."
        ),
        2
    );
    assert_golden("python.txt", &summary(&index));
}

#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn typescript_fixture_is_indexed() {
    let cache = installed_cache();
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let commit = fixture_repo(&repo, &[("typescript/repo", "")]);
    let out = tmp.path().join("out");

    let result = index(&repo, &commit, &out, &cache);
    assert!(result.status.success(), "{}", stderr(&result));
    let index = read_index(&out);

    assert_eq!(paths(&index), TYPESCRIPT_DOCUMENTS);
    assert!(index.documents.iter().all(|d| d.language == "TypeScript"));
    let tool = index.metadata.tool_info.as_ref().unwrap();
    assert_eq!(
        tool.arguments,
        [format!("scip-typescript {}", typescript_version())]
    );
    assert_eq!(
        references(
            &index,
            "src/repo/orders.ts",
            "src/db/`connection.ts`/connect()."
        ),
        2
    );
    assert_golden("typescript.txt", &summary(&index));
}

#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn violations_show_up_as_references() {
    // T3 turns these references into rule violations; here they only have to be in the index.
    let cache = installed_cache();
    let cases = [
        (
            "python",
            "must_not_depend",
            "shop/payments/charge.py",
            "`shop.inventory.stock`/reserve().",
        ),
        (
            "python",
            "only_via",
            "shop/services/ordering.py",
            "`shop.db.connection`/connect().",
        ),
        (
            "python",
            "layers",
            "shop/domain/order.py",
            "`shop.api.orders`/post_order().",
        ),
        (
            "typescript",
            "must_not_depend",
            "src/payments/charge.ts",
            "`stock.ts`/reserve().",
        ),
        (
            "typescript",
            "only_via",
            "src/services/ordering.ts",
            "`connection.ts`/connect().",
        ),
        (
            "typescript",
            "layers",
            "src/domain/order.ts",
            "`orders.ts`/postOrder().",
        ),
    ];
    for (language, kind, path, symbol) in cases {
        let tmp = tempfile::tempdir().unwrap();
        let repo = tmp.path().join("repo");
        fixture_repo(&repo, &[(&format!("{language}/repo"), "")]);
        copy_tree(&fixture(&format!("{language}/violations/{kind}")), &repo);
        let head = commit_all(&repo, kind);
        let out = tmp.path().join("out");

        let result = index(&repo, &head, &out, &cache);
        assert!(result.status.success(), "{}", stderr(&result));
        assert!(
            references(&read_index(&out), path, symbol) > 0,
            "{language} {kind}"
        );
    }
}

/// Files the indexers leave out (scip-python skips hidden directories,
/// scip-typescript files outside the tsconfig's `include`) get their imports
/// from tree-sitter (decision 0078).
#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn files_no_indexer_covers_get_their_imports_from_tree_sitter() {
    let cache = installed_cache();
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    fixture_repo(&repo, &[("python/repo", ""), ("typescript/repo", "web")]);
    let extra = [
        (
            ".github/scripts/seed.py",
            "from shop.db.connection import connect\n\nconnect(\"sqlite://\")\n",
        ),
        (
            "web/scripts/seed.ts",
            "import { connect } from \"../src/db/connection\";\nconnect(\"sqlite://\");\n",
        ),
    ];
    for (path, text) in extra {
        fs::create_dir_all(repo.join(path).parent().unwrap()).unwrap();
        fs::write(repo.join(path), text).unwrap();
    }
    let commit = commit_all(&repo, "seed scripts");
    let out = tmp.path().join("out");

    let result = index(&repo, &commit, &out, &cache);
    assert!(result.status.success(), "{}", stderr(&result));
    assert!(
        stderr(&result).contains("2 file(s) without a SCIP indexer"),
        "{}",
        stderr(&result)
    );
    let index = read_index(&out);
    let languages: Vec<(&str, &str)> = index
        .documents
        .iter()
        .filter(|d| d.relative_path.contains("seed"))
        .map(|d| (d.relative_path.as_str(), d.language.as_str()))
        .collect();
    assert_eq!(
        languages,
        [
            (".github/scripts/seed.py", "Python"),
            ("web/scripts/seed.ts", "TypeScript")
        ]
    );
    let tool = index.metadata.tool_info.as_ref().unwrap();
    assert_eq!(
        tool.arguments,
        [
            format!("scip-python {}", python_version()),
            format!("scip-typescript {}", typescript_version()),
            agatha_scan::fallback::PYTHON_GRAMMAR.to_string(),
            agatha_scan::fallback::TYPESCRIPT_GRAMMAR.to_string(),
        ]
    );
    let graph = agatha_scan::graph::build(&index, "h").unwrap();
    let edges: Vec<(String, String)> = graph
        .references
        .iter()
        .filter(|r| r.file.contains("seed"))
        .map(|r| (r.file.clone(), r.target.node()))
        .collect();
    assert_eq!(
        edges,
        [
            (
                ".github/scripts/seed.py".to_string(),
                "shop/db/connection.py".to_string()
            ),
            (
                "web/scripts/seed.ts".to_string(),
                "web/src/db/connection.ts".to_string()
            ),
        ]
    );
}

/// Phase 5 acceptance criterion 2: two runs with the same inputs give identical
/// bytes. The runs use different directories for the checkout and the output.
#[test]
#[ignore = "needs the pinned indexers: see the module comment"]
fn two_runs_in_different_directories_are_byte_identical() {
    let cache = installed_cache();
    let first = tempfile::tempdir().unwrap();
    let second = tempfile::tempdir().unwrap();
    let trees = [("python/repo", ""), ("typescript/repo", "web")];
    let commit = fixture_repo(&first.path().join("checkout"), &trees);
    assert_eq!(
        fixture_repo(&second.path().join("other/place"), &trees),
        commit
    );

    let a = first.path().join("out");
    let b = second.path().join("elsewhere/out");
    let run_a = index(&first.path().join("checkout"), &commit, &a, &cache);
    assert!(run_a.status.success(), "{}", stderr(&run_a));
    let run_b = index(&second.path().join("other/place"), &commit, &b, &cache);
    assert!(run_b.status.success(), "{}", stderr(&run_b));

    let scip_a = fs::read(a.join("index.scip")).unwrap();
    let scip_b = fs::read(b.join("index.scip")).unwrap();
    assert_eq!(scip_a, scip_b);
    let hash_a = fs::read(a.join("index.hash")).unwrap();
    assert_eq!(hash_a, fs::read(b.join("index.hash")).unwrap());
    assert_eq!(
        hash_a,
        format!("sha256:{}\n", hex_sha256(&scip_a)).into_bytes()
    );

    // Both languages, one index, documents in path order.
    let index = read_index(&a);
    let mut expected: Vec<String> = PYTHON_DOCUMENTS.iter().map(|p| p.to_string()).collect();
    expected.extend(TYPESCRIPT_DOCUMENTS.iter().map(|p| format!("web/{p}")));
    expected.sort();
    assert_eq!(paths(&index), expected);
    let tool = index.metadata.tool_info.as_ref().unwrap();
    assert_eq!(
        tool.arguments,
        [
            format!("scip-python {}", python_version()),
            format!("scip-typescript {}", typescript_version())
        ]
    );
}

fn python_version() -> String {
    version_of("scip-python")
}

fn typescript_version() -> String {
    version_of("scip-typescript")
}

fn version_of(name: &str) -> String {
    lock::indexers()
        .unwrap()
        .into_iter()
        .find(|i| i.name == name)
        .unwrap()
        .version
}
