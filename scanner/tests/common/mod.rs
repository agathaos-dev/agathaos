//! Helpers shared by the integration tests: fixture repositories committed with
//! fixed metadata, the scanner process, and tool directories for PATH.

#![allow(dead_code)]

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

use agatha_scan::{install, lock, normalize};
use scip::types::Index;

/// Why the tests that run the real indexers are ignored by default.
pub const NEEDS_INDEXERS: &str =
    "needs the pinned indexers: run `agatha-scan indexers install` and set AGATHA_SCAN_CACHE";

pub fn fixture(path: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests/fixtures")
        .join(path)
}

pub fn scanner() -> Command {
    Command::new(env!("CARGO_BIN_EXE_agatha-scan"))
}

/// Copies `from` into `to`, replacing files that already exist.
pub fn copy_tree(from: &Path, to: &Path) {
    fs::create_dir_all(to).unwrap();
    for entry in fs::read_dir(from).unwrap() {
        let entry = entry.unwrap();
        let target = to.join(entry.file_name());
        if entry.file_type().unwrap().is_dir() {
            copy_tree(&entry.path(), &target);
        } else {
            fs::copy(entry.path(), &target).unwrap();
        }
    }
}

/// git with no user or system configuration, and fixed identities and dates, so
/// that the same tree gives the same commit id on every machine.
pub fn git(dir: &Path) -> Command {
    let mut command = Command::new("git");
    // Inherited from a git hook, these would point at the outer repository.
    for variable in [
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
    ] {
        command.env_remove(variable);
    }
    command
        .current_dir(dir)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .env("GIT_AUTHOR_NAME", "Fixture")
        .env("GIT_AUTHOR_EMAIL", "fixture@example.invalid")
        .env("GIT_AUTHOR_DATE", "2026-01-01T00:00:00+00:00")
        .env("GIT_COMMITTER_NAME", "Fixture")
        .env("GIT_COMMITTER_EMAIL", "fixture@example.invalid")
        .env("GIT_COMMITTER_DATE", "2026-01-01T00:00:00+00:00");
    command
}

pub fn run_git(dir: &Path, args: &[&str]) -> String {
    let out = git(dir).args(args).output().unwrap();
    assert!(
        out.status.success(),
        "git {args:?}: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    String::from_utf8(out.stdout).unwrap().trim().to_string()
}

/// Commits everything in `dir` and returns the commit id.
pub fn commit_all(dir: &Path, message: &str) -> String {
    if !dir.join(".git").exists() {
        run_git(dir, &["init", "-q", "-b", "main"]);
    }
    run_git(dir, &["add", "-A"]);
    run_git(
        dir,
        &[
            "commit",
            "-q",
            "--no-verify",
            "--no-gpg-sign",
            "-m",
            message,
        ],
    );
    run_git(dir, &["rev-parse", "HEAD"])
}

/// A repository in `dir` holding the given fixture trees, each at a path
/// inside the repository ("" for the root). Returns the commit id.
pub fn fixture_repo(dir: &Path, trees: &[(&str, &str)]) -> String {
    for (source, target) in trees {
        copy_tree(&fixture(source), &dir.join(target));
    }
    commit_all(dir, "fixture")
}

/// Runs `agatha-scan index` with the given cache.
pub fn index(repo: &Path, commit: &str, out: &Path, cache: &Path) -> Output {
    scanner()
        .args(["index", "--repo"])
        .arg(repo)
        .args(["--commit", commit, "--out"])
        .arg(out)
        .arg("--cache")
        .arg(cache)
        .output()
        .unwrap()
}

pub fn stderr(out: &Output) -> String {
    String::from_utf8_lossy(&out.stderr).into_owned()
}

/// The cache where `agatha-scan indexers install` ran (CI does it as a setup
/// step; tests never reach the network).
pub fn installed_cache() -> PathBuf {
    let cache = std::env::var_os("AGATHA_SCAN_CACHE")
        .map(PathBuf::from)
        .unwrap_or_else(|| panic!("{NEEDS_INDEXERS}"));
    install::installed(&cache).unwrap_or_else(|e| panic!("{e}"));
    cache
}

/// A cache that looks installed (package.json versions and bin files of both
/// indexers) without running npm. Enough for the checks that come before an
/// indexer runs.
pub fn fake_installed_cache(cache: &Path) {
    let dir = install::install_dir(cache);
    for indexer in lock::indexers().unwrap() {
        let package = dir.join("node_modules").join(&indexer.package);
        let bin = package.join(&indexer.bin);
        fs::create_dir_all(bin.parent().unwrap()).unwrap();
        fs::write(&bin, "throw new Error('fake indexer');\n").unwrap();
        fs::write(
            package.join("package.json"),
            format!(
                r#"{{"name": "{}", "version": "{}"}}"#,
                indexer.package, indexer.version
            ),
        )
        .unwrap();
    }
}

/// Where `name` is on the current PATH.
pub fn which(name: &str) -> PathBuf {
    std::env::split_paths(&std::env::var_os("PATH").unwrap())
        .map(|dir| dir.join(name))
        .find(|path| path.is_file())
        .unwrap_or_else(|| panic!("{name} is not on PATH"))
}

/// A directory to use as PATH: symlinks to the named tools of the current PATH.
#[cfg(unix)]
pub fn tool_dir(dir: &Path, tools: &[&str]) -> PathBuf {
    fs::create_dir_all(dir).unwrap();
    for tool in tools {
        std::os::unix::fs::symlink(which(tool), dir.join(tool)).unwrap();
    }
    dir.to_path_buf()
}

/// An executable shell script `name` in `dir` that prints `output` (no single
/// quotes) with shell builtins only, since PATH may hold nothing else.
#[cfg(unix)]
pub fn fake_tool(dir: &Path, name: &str, output: &str) {
    use std::os::unix::fs::PermissionsExt;
    fs::create_dir_all(dir).unwrap();
    let path = dir.join(name);
    fs::write(&path, format!("#!/bin/sh\nprintf '%s\\n' '{output}'\n")).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).unwrap();
}

pub fn read_index(out: &Path) -> Index {
    normalize::read(&fs::read(out.join("index.scip")).unwrap()).unwrap()
}

/// One line per document, occurrence and external symbol: what golden files
/// compare. Documentation text is left out.
pub fn summary(index: &Index) -> String {
    let mut lines = Vec::new();
    let tool = index.metadata.tool_info.as_ref().unwrap();
    lines.push(format!("project_root {}", index.metadata.project_root));
    lines.push(format!("tool {} {}", tool.name, tool.arguments.join(", ")));
    for document in &index.documents {
        lines.push(format!(
            "document {} {}",
            document.relative_path, document.language
        ));
        for occurrence in &document.occurrences {
            let r = normalize::range(occurrence).unwrap().unwrap();
            lines.push(format!(
                "  {}:{}-{}:{} roles={} {}",
                r.start_line,
                r.start_character,
                r.end_line,
                r.end_character,
                occurrence.symbol_roles,
                occurrence.symbol
            ));
        }
        for symbol in &document.symbols {
            lines.push(format!("  symbol {}", symbol.symbol));
        }
    }
    for symbol in &index.external_symbols {
        lines.push(format!("external {}", symbol.symbol));
    }
    lines.join("\n") + "\n"
}

/// Compares `actual` with `tests/golden/<name>`; `UPDATE_GOLDEN=1` rewrites it.
pub fn assert_golden(name: &str, actual: &str) {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests/golden")
        .join(name);
    if std::env::var_os("UPDATE_GOLDEN").is_some() {
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, actual).unwrap();
    }
    let expected = fs::read_to_string(&path)
        .unwrap_or_else(|_| panic!("no golden {name}; run with UPDATE_GOLDEN=1"));
    assert_eq!(
        actual, expected,
        "golden {name} differs; review, then UPDATE_GOLDEN=1"
    );
}

/// The repository the tests' anchors name.
pub const REPO: &str = "github.com/fixture/shop";

/// Runs `agatha-scan graph --index DIR`.
pub fn graph(dir: &Path) -> Output {
    scanner()
        .args(["graph", "--index"])
        .arg(dir)
        .output()
        .unwrap()
}

/// Runs `agatha-scan eval` on the indexes in `index` (one directory per
/// commit), naming REPO in the anchors.
pub fn eval(index: &Path, rules: &Path, base: Option<&str>, head: &str) -> Output {
    let mut command = scanner();
    command
        .args(["eval", "--index"])
        .arg(index)
        .arg("--rules")
        .arg(rules)
        .args(["--head", head, "--repo", REPO]);
    if let Some(base) = base {
        command.args(["--base", base]);
    }
    command.output().unwrap()
}

/// stdout of a successful run, parsed as JSON.
pub fn json_out(out: &Output) -> serde_json::Value {
    assert!(out.status.success(), "{}", stderr(out));
    serde_json::from_slice(&out.stdout).unwrap()
}
