//! `agatha-scan indexers install`: installs the pinned indexers into a cache
//! directory named by the lock hash, with `npm ci` from the embedded lock.
//!
//! Installing is the only step that reaches the network (the npm registry).
//! `agatha-scan index` never installs: it uses what is in the cache, or stops
//! with the command to run.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use crate::lock::{self, Indexer};
use crate::tools;
use crate::{Error, Result};

/// The environment variable that names the cache directory.
pub const CACHE_ENV: &str = "AGATHA_SCAN_CACHE";

/// An indexer found in the cache: its lock entry and the script `node` runs.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InstalledIndexer {
    pub indexer: Indexer,
    pub script: PathBuf,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Installed {
    pub dir: PathBuf,
    pub python: InstalledIndexer,
    pub typescript: InstalledIndexer,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Outcome {
    AlreadyInstalled(PathBuf),
    Installed(PathBuf),
}

/// The cache directory, absolute: `--cache`, else `$AGATHA_SCAN_CACHE`, else
/// `$XDG_CACHE_HOME/agatha-scan`, else `$HOME/.cache/agatha-scan`.
pub fn cache_dir(explicit: Option<&Path>) -> Result<PathBuf> {
    let from_env = |name: &str| std::env::var_os(name).filter(|value| !value.is_empty());
    let dir = if let Some(dir) = explicit {
        dir.to_path_buf()
    } else if let Some(dir) = from_env(CACHE_ENV) {
        PathBuf::from(dir)
    } else if let Some(dir) = from_env("XDG_CACHE_HOME") {
        PathBuf::from(dir).join("agatha-scan")
    } else if let Some(home) = from_env("HOME") {
        PathBuf::from(home).join(".cache").join("agatha-scan")
    } else {
        return Err(Error::new(format!(
            "no cache directory: pass --cache or set {CACHE_ENV}"
        )));
    };
    // Absolute: the indexers run from the checkout, and a relative path would
    // name a file inside it.
    std::path::absolute(&dir)
        .map_err(|e| Error::new(format!("cannot resolve the cache {}: {e}", dir.display())))
}

/// Where the indexers of this build's lock live: `<cache>/indexers/<lock hash>`.
pub fn install_dir(cache: &Path) -> PathBuf {
    cache.join("indexers").join(lock::hash())
}

/// The installed indexers, checked against the lock (version and bin script).
pub fn installed(cache: &Path) -> Result<Installed> {
    let dir = install_dir(cache);
    let python = check(&dir, lock::python()?)?;
    let typescript = check(&dir, lock::typescript()?)?;
    Ok(Installed {
        dir,
        python,
        typescript,
    })
}

fn check(dir: &Path, indexer: Indexer) -> Result<InstalledIndexer> {
    let package = dir.join("node_modules").join(&indexer.package);
    let version = fs::read(package.join("package.json"))
        .ok()
        .and_then(|bytes| serde_json::from_slice::<serde_json::Value>(&bytes).ok())
        .and_then(|manifest| manifest["version"].as_str().map(str::to_string));
    let script = package.join(&indexer.bin);
    if version.as_deref() == Some(indexer.version.as_str()) && script.is_file() {
        return Ok(InstalledIndexer { indexer, script });
    }
    Err(Error::new(format!(
        "{} is not installed in {}: run `agatha-scan indexers install` \
         (it needs npm and access to the npm registry)",
        indexer.label(),
        dir.display()
    )))
}

/// Installs the lock with `npm ci` into a staging directory next to the final
/// one, checks it, and renames it into place, so a cache directory is either
/// complete or absent.
pub fn install(cache: &Path) -> Result<Outcome> {
    let dir = install_dir(cache);
    if installed(cache).is_ok() {
        return Ok(Outcome::AlreadyInstalled(dir));
    }
    let npm = tools::find_program("npm").ok_or_else(|| {
        Error::new("npm not found on PATH: installing the pinned indexers needs npm (it comes with Node.js)")
    })?;
    let parent = dir.parent().expect("install_dir has a parent");
    fs::create_dir_all(parent)
        .map_err(|e| Error::new(format!("cannot create {}: {e}", parent.display())))?;
    let staging = tempfile::Builder::new()
        .prefix(".install-")
        .tempdir_in(parent)
        .map_err(|e| {
            Error::new(format!(
                "cannot create a directory in {}: {e}",
                parent.display()
            ))
        })?;
    let write = |name: &str, bytes: &[u8]| {
        fs::write(staging.path().join(name), bytes)
            .map_err(|e| Error::new(format!("cannot write {name}: {e}")))
    };
    write("package.json", lock::package_json()?.as_bytes())?;
    write("package-lock.json", lock::LOCK)?;

    let output = Command::new(npm)
        .args([
            "ci",
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            "--no-update-notifier",
        ])
        .current_dir(staging.path())
        .output()
        .map_err(|e| Error::new(format!("cannot run npm: {e}")))?;
    if !output.status.success() {
        return Err(Error::new(format!(
            "npm ci failed ({}):\n{}",
            output.status,
            tools::tail(&output)
        )));
    }
    // Checked before `keep`, so a failed install leaves nothing behind.
    check(staging.path(), lock::python()?)?;
    check(staging.path(), lock::typescript()?)?;
    let staged = staging.keep();
    match fs::rename(&staged, &dir) {
        Ok(()) => Ok(Outcome::Installed(dir)),
        Err(e) => {
            let _ = fs::remove_dir_all(&staged);
            // Another install may have finished first.
            if installed(cache).is_ok() {
                Ok(Outcome::AlreadyInstalled(dir))
            } else {
                Err(Error::new(format!(
                    "cannot move the install to {}: {e}",
                    dir.display()
                )))
            }
        }
    }
}
