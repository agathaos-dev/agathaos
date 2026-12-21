//! `agatha-scan index --repo DIR --commit SHA --out DIR`: runs the pinned SCIP
//! indexer of each detected language on the checkout, indexes the imports of
//! the files no indexer covered with tree-sitter (`fallback.rs`), normalizes
//! the result and writes `index.scip` and `index.hash`.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use crate::fallback;
use crate::git::{self, Checkout};
use crate::install::{self, InstalledIndexer};
use crate::normalize::{self, Provenance};
use crate::tools::{self, Node};
use crate::{Error, Result, lock};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Options {
    pub repo: PathBuf,
    pub commit: String,
    pub out: PathBuf,
    pub cache: Option<PathBuf>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Indexed {
    pub commit: String,
    /// `sha256:<hex>` of `index.scip`.
    pub hash: String,
    pub documents: usize,
    /// `name version` of each indexer that ran.
    pub indexers: Vec<String>,
    /// What was not indexed, for the person running the scanner.
    pub notes: Vec<String>,
}

/// The languages found in the tracked files.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Languages {
    pub python: bool,
    /// Directories holding a tracked `tsconfig.json`, relative to the root.
    /// TypeScript outside them is left to the tree-sitter fallback.
    pub typescript_projects: Vec<String>,
}

impl Languages {
    pub fn detect(files: &BTreeSet<String>) -> Self {
        let python = files
            .iter()
            .any(|f| f.ends_with(".py") || f.ends_with(".pyi"));
        let typescript_projects: Vec<String> = files
            .iter()
            .filter(|f| *f == "tsconfig.json" || f.ends_with("/tsconfig.json"))
            .filter(|f| !f.split('/').any(|segment| segment == "node_modules"))
            .map(|f| {
                f.strip_suffix("tsconfig.json")
                    .unwrap_or_default()
                    .trim_end_matches('/')
            })
            .map(|dir| {
                if dir.is_empty() {
                    ".".to_string()
                } else {
                    format!("./{dir}")
                }
            })
            .collect();
        Languages {
            python,
            typescript_projects,
        }
    }

    pub fn is_empty(&self) -> bool {
        !self.python && self.typescript_projects.is_empty()
    }
}

pub fn run(options: &Options) -> Result<Indexed> {
    let checkout = git::checkout(&options.repo, &options.commit)?;
    let languages = Languages::detect(&checkout.files);
    let mut notes = Vec::new();

    let mut parts = Vec::new();
    let mut indexers = Vec::new();
    if !languages.is_empty() {
        // Every check comes before the first indexer runs.
        let cache = install::cache_dir(options.cache.as_deref())?;
        let installed = install::installed(&cache)?;
        let node = tools::node(&checkout.root)?;
        let python = if languages.python {
            Some(tools::python(&checkout.root)?)
        } else {
            None
        };
        let work = tempfile::tempdir()
            .map_err(|e| Error::new(format!("cannot create a temporary directory: {e}")))?;

        if let Some(python) = python {
            let environment = work.path().join("python-environment.json");
            fs::write(&environment, &python.environment)
                .map_err(|e| Error::new(format!("cannot write {}: {e}", environment.display())))?;
            let output = work.path().join("python.scip");
            let mut args = vec!["--project-name", ".", "--project-version", ".", "--quiet"];
            let environment = environment.to_string_lossy().into_owned();
            args.extend(["--environment", &environment]);
            let mut part = run_indexer(&node, &installed.python, &checkout, &output, &args)?;
            // scip-python leaves `language` empty; SCIP's name for it is `Python`.
            for document in part.documents.iter_mut().filter(|d| d.language.is_empty()) {
                document.language = "Python".to_string();
            }
            parts.push(part);
            indexers.push(installed.python.indexer.label());
        }
        if !languages.typescript_projects.is_empty() {
            let output = work.path().join("typescript.scip");
            let mut args = vec!["--no-progress-bar"];
            args.extend(languages.typescript_projects.iter().map(String::as_str));
            parts.push(run_indexer(
                &node,
                &installed.typescript,
                &checkout,
                &output,
                &args,
            )?);
            indexers.push(installed.typescript.indexer.label());
        }
    }

    // Python and TypeScript files no indexer covered: their imports (decision 0078).
    let covered: BTreeSet<String> = parts
        .iter()
        .flat_map(|part| part.documents.iter().map(|d| d.relative_path.clone()))
        .collect();
    let fallback = fallback::index(&checkout.root, &checkout.files, &covered)?;
    if !fallback.index.documents.is_empty() {
        notes.push(format!(
            "{} file(s) without a SCIP indexer were indexed with tree-sitter (imports only)",
            fallback.index.documents.len()
        ));
        indexers.extend(fallback.grammars);
        parts.push(fallback.index);
    }

    let provenance = Provenance {
        scanner_version: lock::scanner_version(),
        indexers: indexers.clone(),
    };
    let index = normalize::normalize(parts, &checkout.files, &provenance)?;
    let bytes = normalize::encode(&index)?;
    let hash = normalize::index_hash(&bytes);
    fs::create_dir_all(&options.out)
        .map_err(|e| Error::new(format!("cannot create {}: {e}", options.out.display())))?;
    let hash_line = format!("{hash}\n");
    write_all(&[
        (&options.out.join("index.scip"), &bytes),
        (&options.out.join("index.hash"), hash_line.as_bytes()),
    ])?;
    Ok(Indexed {
        commit: checkout.commit,
        hash,
        documents: index.documents.len(),
        indexers,
        notes,
    })
}

/// `node <indexer script> index --cwd <root> --output <output> <args>`, run from
/// the checkout root, and the SCIP it wrote.
fn run_indexer(
    node: &Node,
    indexer: &InstalledIndexer,
    checkout: &Checkout,
    output: &Path,
    args: &[&str],
) -> Result<scip::types::Index> {
    // scip-python needs an absolute --cwd: with a relative one it writes an
    // index without documents.
    let mut command = Command::new(&node.path);
    command
        .arg(&indexer.script)
        .arg("index")
        .arg("--cwd")
        .arg(&checkout.root)
        .arg("--output")
        .arg(output)
        .args(args)
        .current_dir(&checkout.root);
    tools::run(&mut command, &indexer.indexer.label())?;
    let bytes = fs::read(output)
        .map_err(|e| Error::new(format!("{} wrote no index: {e}", indexer.indexer.label())))?;
    normalize::read(&bytes).map_err(|e| Error::new(format!("{}: {e}", indexer.indexer.label())))
}

/// Writes every file to `<name>.partial` first, then renames them all, so a
/// failed write never leaves a new `index.scip` next to an old `index.hash`.
fn write_all(files: &[(&Path, &[u8])]) -> Result<()> {
    let partial = |path: &Path| {
        let mut name = path.file_name().unwrap_or_default().to_os_string();
        name.push(".partial");
        path.with_file_name(name)
    };
    for (path, bytes) in files {
        fs::write(partial(path), bytes)
            .map_err(|e| Error::new(format!("cannot write {}: {e}", path.display())))?;
    }
    for (path, _) in files {
        fs::rename(partial(path), path)
            .map_err(|e| Error::new(format!("cannot write {}: {e}", path.display())))?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn files(paths: &[&str]) -> BTreeSet<String> {
        paths.iter().map(|p| p.to_string()).collect()
    }

    #[test]
    fn python_is_detected_by_its_files() {
        assert!(Languages::detect(&files(&["a/b.py"])).python);
        assert!(Languages::detect(&files(&["stubs/x.pyi"])).python);
        assert!(!Languages::detect(&files(&["README.md", "py.txt"])).python);
    }

    #[test]
    fn typescript_projects_are_the_directories_of_tracked_tsconfigs() {
        let languages = Languages::detect(&files(&[
            "tsconfig.json",
            "web/tsconfig.json",
            "web/tsconfig.node.json",
            "web/src/main.ts",
            "vendor/node_modules/x/tsconfig.json",
        ]));
        assert_eq!(languages.typescript_projects, [".", "./web"]);
    }

    #[test]
    fn typescript_without_a_tsconfig_needs_no_indexer() {
        let languages = Languages::detect(&files(&["src/a.ts"]));
        assert!(languages.typescript_projects.is_empty());
        assert!(languages.is_empty());
    }
}
