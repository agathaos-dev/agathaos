//! The programs the indexers need: Node.js runs both; scip-python also runs the
//! Python on PATH (`python3`, else `python`), to resolve imports.

use std::path::{Path, PathBuf};
use std::process::{Command, Output};

use serde_json::Value;

use crate::{Error, Result};

/// scip-typescript's `engines.node` (a lock test keeps them equal).
pub const MIN_NODE: (u64, u64, u64) = (22, 13, 0);
/// scip-python's documented minimum.
pub const MIN_PYTHON: (u64, u64) = (3, 10);

/// Run as `python3 -c` from the checkout root, like the Pyright inside
/// scip-python, so a version manager's shim picks the same interpreter and
/// PYTHONPATH and user site-packages count the same. Like Pyright's own probe,
/// it first drops "" and the working directory from `sys.path`, so no file of
/// the repository is imported. It reports the version before importing
/// anything newer than Python 2.7 has, so an old Python gets a clear message.
///
/// Then it lists the distributions the way scip-python's `get_package_info`
/// does (`.py` and `.pyi` files, no `..` or `__pycache__`), for every
/// distribution, in a fixed order. scip-python reads the list with
/// `--environment` instead of running `pip list`, which may list another
/// environment than the `python3` that resolves imports.
const PYTHON_ENVIRONMENT: &str = r#"
import os, sys
cwd = os.path.normcase(os.path.realpath(os.getcwd()))
sys.path[:] = [p for p in sys.path if p and os.path.normcase(os.path.realpath(p)) != cwd]
import json
version = list(sys.version_info[:3])
if sys.version_info < (3, 10):
    json.dump({"version": version, "packages": []}, sys.stdout)
    sys.exit(0)
import importlib.metadata
packages = []
for dist in importlib.metadata.distributions():
    if not dist.name:
        continue
    files = sorted({
        str(f) for f in dist.files or []
        if not str(f).startswith("..") and "__pycache__" not in str(f)
        and str(f).endswith((".py", ".pyi"))
    })
    packages.append({"name": dist.name, "version": dist.version, "files": files})
packages.sort(key=lambda p: (p["name"], p["version"], p["files"]))
json.dump({"version": version, "packages": packages}, sys.stdout)
"#;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Node {
    pub path: PathBuf,
    pub version: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Python {
    pub path: PathBuf,
    pub version: String,
    /// The JSON scip-python reads with `--environment`.
    pub environment: Vec<u8>,
}

/// The first `name` on PATH that is an executable file, as an absolute path
/// (a relative PATH entry would otherwise resolve against another directory
/// when the program runs from the checkout).
pub fn find_program(name: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path)
        .map(|dir| dir.join(name))
        .find(|candidate| is_executable(candidate))
        .and_then(|found| std::path::absolute(found).ok())
}

#[cfg(unix)]
fn is_executable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    path.metadata()
        .is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}

#[cfg(not(unix))]
fn is_executable(path: &Path) -> bool {
    path.is_file()
}

/// Node.js from PATH, at least `MIN_NODE`, asked from `cwd` (the checkout
/// root, where the indexers run: a version manager's shim may pick by
/// directory).
pub fn node(cwd: &Path) -> Result<Node> {
    let (major, minor, patch) = MIN_NODE;
    let minimum = format!("{major}.{minor}.{patch}");
    let path = find_program("node").ok_or_else(|| {
        Error::new(format!(
            "Node.js not found on PATH (`node`): the pinned indexers need Node.js >= {minimum}"
        ))
    })?;
    let output = run(
        Command::new(&path).arg("--version").current_dir(cwd),
        "node --version",
    )?;
    let version = String::from_utf8_lossy(&output.stdout)
        .trim()
        .trim_start_matches('v')
        .to_string();
    match parse_version(&version) {
        Some(found) if found >= vec![major, minor, patch] => Ok(Node { path, version }),
        _ => Err(Error::new(format!(
            "Node.js {version} at {} is too old: the pinned indexers need Node.js >= {minimum}",
            path.display()
        ))),
    }
}

/// Python from PATH (`python3`, else `python`, the order scip-python uses), at
/// least `MIN_PYTHON`, with its environment for `--environment`. Runs from
/// `cwd`, the checkout root (see `PYTHON_ENVIRONMENT`).
pub fn python(cwd: &Path) -> Result<Python> {
    let (major, minor) = MIN_PYTHON;
    let path = find_program("python3")
        .or_else(|| find_program("python"))
        .ok_or_else(|| {
            Error::new(format!(
                "Python not found on PATH (looked for `python3` and `python`): \
             scip-python needs Python >= {major}.{minor}"
            ))
        })?;
    let output = run(
        Command::new(&path)
            .args(["-c", PYTHON_ENVIRONMENT])
            .current_dir(cwd),
        "python3",
    )?;
    let report: Value = serde_json::from_slice(&output.stdout).map_err(|e| {
        Error::new(format!(
            "{} did not list its environment: {e}",
            path.display()
        ))
    })?;
    let parts: Vec<u64> = report["version"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_u64)
        .collect();
    let version = parts
        .iter()
        .map(u64::to_string)
        .collect::<Vec<_>>()
        .join(".");
    if parts.len() < 2 || parts[..2] < [major, minor][..] {
        return Err(Error::new(format!(
            "Python {version} at {} is too old: scip-python needs Python >= {major}.{minor}",
            path.display()
        )));
    }
    let environment = serde_json::to_vec(&report["packages"])
        .map_err(|e| Error::new(format!("cannot write the Python environment: {e}")))?;
    Ok(Python {
        path,
        version,
        environment,
    })
}

fn parse_version(text: &str) -> Option<Vec<u64>> {
    let parts: Option<Vec<u64>> = text.split('.').map(|p| p.parse().ok()).collect();
    parts.filter(|p| p.len() == 3)
}

/// Runs a command and returns its output, or an error with the end of it.
pub fn run(command: &mut Command, what: &str) -> Result<Output> {
    let output = command
        .output()
        .map_err(|e| Error::new(format!("cannot run {what}: {e}")))?;
    if output.status.success() {
        Ok(output)
    } else {
        Err(Error::new(format!(
            "{what} failed ({}):\n{}",
            output.status,
            tail(&output)
        )))
    }
}

/// The last lines of a command's stderr, else of its stdout.
pub fn tail(output: &Output) -> String {
    let text = if output.stderr.is_empty() {
        &output.stdout
    } else {
        &output.stderr
    };
    let text = String::from_utf8_lossy(text);
    let lines: Vec<&str> = text.lines().collect();
    lines[lines.len().saturating_sub(20)..].join("\n")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions_compare_numerically() {
        assert!(parse_version("22.13.0").unwrap() >= vec![22, 13, 0]);
        assert!(parse_version("22.9.0").unwrap() < vec![22, 13, 0]);
        assert!(parse_version("24.22.0").unwrap() >= vec![22, 13, 0]);
        assert_eq!(parse_version("22.13"), None);
        assert_eq!(parse_version("v22.13.0"), None);
    }
}
