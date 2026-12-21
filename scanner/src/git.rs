//! The checkout to index: `--repo` must be the root of a git checkout whose
//! HEAD is `--commit`, with unmodified tracked files and no untracked files
//! (ignored ones are allowed). Only files tracked at that commit go into the
//! index.
//!
//! Untracked files are refused, not only left out: an indexer resolves the
//! imports of tracked files against every file on disk, so an untracked module
//! would change the symbols of the tracked files that import it.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use std::process::Command;

use crate::tools;
use crate::{Error, Result};

/// Variables git exports to hooks; inherited, they would point the scanner at
/// another repository or index.
const GIT_LOCATION_VARIABLES: [&str; 6] = [
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Checkout {
    /// Canonical absolute path of the checkout root.
    pub root: PathBuf,
    /// Full commit id.
    pub commit: String,
    /// Paths tracked at the commit, relative to the root, with `/`.
    pub files: BTreeSet<String>,
}

/// Checks `repo` and `commit` and lists the tracked files.
pub fn checkout(repo: &Path, commit: &str) -> Result<Checkout> {
    let commit = commit.to_ascii_lowercase();
    if !(7..=64).contains(&commit.len()) || !commit.chars().all(|c| c.is_ascii_hexdigit()) {
        return Err(Error::new(format!(
            "--commit must be a commit id (7 to 64 hexadecimal digits), not `{commit}`"
        )));
    }
    let root = repo
        .canonicalize()
        .map_err(|e| Error::new(format!("cannot read --repo {}: {e}", repo.display())))?;

    let toplevel = git(&root, &["rev-parse", "--show-toplevel"]).map_err(|e| {
        Error::new(format!(
            "--repo {} is not a git checkout: {e}",
            root.display()
        ))
    })?;
    // Only the newline: a directory name may end in spaces.
    let toplevel = PathBuf::from(toplevel.strip_suffix('\n').unwrap_or(&toplevel))
        .canonicalize()
        .unwrap_or_default();
    if toplevel != root {
        return Err(Error::new(format!(
            "--repo {} is not the root of its git checkout ({})",
            root.display(),
            toplevel.display()
        )));
    }

    let full = git(
        &root,
        &[
            "rev-parse",
            "--verify",
            "--quiet",
            &format!("{commit}^{{commit}}"),
        ],
    )
    .map_err(|_| Error::new(format!("commit {commit} is not in {}", root.display())))?;
    let full = full.trim().to_string();
    let head = git(&root, &["rev-parse", "--verify", "HEAD"])?
        .trim()
        .to_string();
    if head != full {
        return Err(Error::new(format!(
            "{} is at {head}, not {full}: check out {full} first",
            root.display()
        )));
    }

    let status = git(
        &root,
        &["status", "--porcelain=v1", "-z", "--untracked-files=all"],
    )?;
    let changed = changed_paths(&status);
    if !changed.is_empty() {
        let shown: Vec<String> = changed
            .iter()
            .take(10)
            .map(|(path, untracked)| {
                format!(
                    "{path} ({})",
                    if *untracked { "untracked" } else { "modified" }
                )
            })
            .collect();
        let more = changed.len().saturating_sub(shown.len());
        return Err(Error::new(format!(
            "the checkout {} differs from {full}: {}{}; index a clean checkout \
             (commit, remove or ignore untracked files: they change how imports resolve)",
            root.display(),
            shown.join(", "),
            if more > 0 {
                format!(" and {more} more")
            } else {
                String::new()
            }
        )));
    }

    let listing = git(
        &root,
        &["ls-tree", "-r", "-z", "--name-only", "--full-tree", &full],
    )?;
    let files = listing
        .split('\0')
        .filter(|p| !p.is_empty())
        .map(str::to_string)
        .collect();
    Ok(Checkout {
        root,
        commit: full,
        files,
    })
}

/// Paths in `git status --porcelain=v1 -z` output, each with whether it is
/// untracked. A rename or copy (in either status column) is followed by its
/// source path, which is listed too.
fn changed_paths(status: &str) -> Vec<(String, bool)> {
    let mut paths = Vec::new();
    let mut entries = status.split('\0').filter(|e| !e.is_empty());
    while let Some(entry) = entries.next() {
        let (Some(columns), Some(path)) = (entry.get(..2), entry.get(3..)) else {
            continue;
        };
        paths.push((path.to_string(), columns == "??"));
        if columns.contains(['R', 'C']) {
            paths.extend(entries.next().map(|source| (source.to_string(), false)));
        }
    }
    paths
}

/// Runs a read-only git command in `dir` and returns its stdout.
fn git(dir: &Path, args: &[&str]) -> Result<String> {
    let git = tools::find_program("git").ok_or_else(|| Error::new("git not found on PATH"))?;
    let mut command = Command::new(git);
    // `git status` would otherwise refresh the index file.
    command
        .args(args)
        .current_dir(dir)
        .env("GIT_OPTIONAL_LOCKS", "0");
    for variable in GIT_LOCATION_VARIABLES {
        command.env_remove(variable);
    }
    let output = tools::run(&mut command, &format!("git {}", args[0]))?;
    String::from_utf8(output.stdout)
        .map_err(|_| Error::new(format!("git {} printed a path that is not UTF-8", args[0])))
}

#[cfg(test)]
mod tests {
    use super::changed_paths;

    #[test]
    fn status_paths_include_both_sides_of_a_rename() {
        let status = " M a.py\0R  new.py\0old.py\0 R moved.py\0st.py\0?? scratch.py\0";
        let changed = changed_paths(status);
        let paths: Vec<(&str, bool)> = changed
            .iter()
            .map(|(p, untracked)| (p.as_str(), *untracked))
            .collect();
        assert_eq!(
            paths,
            [
                ("a.py", false),
                ("new.py", false),
                ("old.py", false),
                ("moved.py", false),
                ("st.py", false),
                ("scratch.py", true)
            ]
        );
    }
}
