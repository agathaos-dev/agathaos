//! `scanner/indexers.lock`: the npm lockfile (v3) of the SCIP indexers, every
//! package pinned by version and sha512 integrity, transitive ones included.
//!
//! The lock is compiled into the binary, so a scanner build always runs the
//! indexers it was built with, and `scanner_version` names them through the
//! lock hash.

use serde_json::Value;
use sha2::{Digest, Sha256};

use crate::{Error, Result, VERSION};

/// The lock bytes, exactly as committed.
pub const LOCK: &[u8] = include_bytes!("../indexers.lock");

/// npm package of each indexer and the bin it provides.
pub const PYTHON_INDEXER: (&str, &str) = ("@sourcegraph/scip-python", "scip-python");
pub const TYPESCRIPT_INDEXER: (&str, &str) = ("@sourcegraph/scip-typescript", "scip-typescript");

/// One pinned indexer, read from the lock.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Indexer {
    /// Bin name, e.g. `scip-python`.
    pub name: String,
    /// npm package, e.g. `@sourcegraph/scip-python`.
    pub package: String,
    pub version: String,
    /// The bin's script, relative to the package directory.
    pub bin: String,
}

impl Indexer {
    /// `name version`, as listed in the index's `tool_info.arguments`.
    pub fn label(&self) -> String {
        format!("{} {}", self.name, self.version)
    }
}

/// Lowercase hex sha256 of the lock bytes.
pub fn hash() -> String {
    hex_sha256(LOCK)
}

/// Crate version plus the lock hash, as SemVer build metadata:
/// `0.1.0+lock.<sha256 hex>`. It goes into `gate.evaluated.scanner_version`.
pub fn scanner_version() -> String {
    format!("{VERSION}+lock.{}", hash())
}

pub fn hex_sha256(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

fn parse() -> Result<Value> {
    serde_json::from_slice(LOCK).map_err(|e| Error::new(format!("indexers.lock is not JSON: {e}")))
}

/// Both indexers, Python first.
pub fn indexers() -> Result<Vec<Indexer>> {
    let lock = parse()?;
    [PYTHON_INDEXER, TYPESCRIPT_INDEXER]
        .iter()
        .map(|(package, name)| indexer(&lock, package, name))
        .collect()
}

pub fn python() -> Result<Indexer> {
    indexer(&parse()?, PYTHON_INDEXER.0, PYTHON_INDEXER.1)
}

pub fn typescript() -> Result<Indexer> {
    indexer(&parse()?, TYPESCRIPT_INDEXER.0, TYPESCRIPT_INDEXER.1)
}

fn indexer(lock: &Value, package: &str, name: &str) -> Result<Indexer> {
    let entry = &lock["packages"][format!("node_modules/{package}")];
    let version = entry["version"].as_str();
    let bin = entry["bin"][name].as_str();
    match (version, bin) {
        (Some(version), Some(bin)) => Ok(Indexer {
            name: name.to_string(),
            package: package.to_string(),
            version: version.to_string(),
            bin: bin.to_string(),
        }),
        _ => Err(Error::new(format!(
            "indexers.lock has no {package} with a {name} bin"
        ))),
    }
}

/// The `package.json` that matches the lock's root entry, so that `npm ci`
/// installs exactly the lock.
pub fn package_json() -> Result<String> {
    let lock = parse()?;
    let root = &lock["packages"][""];
    let manifest = serde_json::json!({
        "name": root["name"],
        "version": root["version"],
        "private": true,
        "dependencies": root["dependencies"],
    });
    serde_json::to_string_pretty(&manifest)
        .map_err(|e| Error::new(format!("cannot write package.json: {e}")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn both_indexers_are_pinned_with_their_bins() {
        let indexers = indexers().unwrap();
        let names: Vec<&str> = indexers.iter().map(|i| i.name.as_str()).collect();
        assert_eq!(names, ["scip-python", "scip-typescript"]);
        assert_eq!(python().unwrap().bin, "index.js");
        assert_eq!(typescript().unwrap().bin, "dist/src/main.js");
    }

    #[test]
    fn root_dependencies_are_exact_versions_equal_to_the_installed_ones() {
        let lock = parse().unwrap();
        assert_eq!(lock["lockfileVersion"], 3);
        let dependencies = lock["packages"][""]["dependencies"].as_object().unwrap();
        assert_eq!(dependencies.len(), 2);
        for indexer in indexers().unwrap() {
            assert_eq!(dependencies[&indexer.package], indexer.version.as_str());
        }
    }

    #[test]
    fn every_package_is_pinned_by_sha512_from_the_npm_registry() {
        let lock = parse().unwrap();
        let packages = lock["packages"].as_object().unwrap();
        assert!(packages.len() > 2);
        for (path, entry) in packages.iter().filter(|(path, _)| !path.is_empty()) {
            let integrity = entry["integrity"].as_str().unwrap_or_default();
            assert!(integrity.starts_with("sha512-"), "{path}: {integrity}");
            let resolved = entry["resolved"].as_str().unwrap_or_default();
            assert!(
                resolved.starts_with("https://registry.npmjs.org/"),
                "{path}: {resolved}"
            );
            assert!(entry["version"].is_string(), "{path}");
        }
    }

    #[test]
    fn the_minimum_node_is_the_typescript_indexer_engine() {
        // Updating the lock to an indexer with another engine must update tools::MIN_NODE.
        let lock = parse().unwrap();
        let engine = &lock["packages"]["node_modules/@sourcegraph/scip-typescript"]["engines"];
        let (major, minor, patch) = crate::tools::MIN_NODE;
        assert_eq!(engine["node"], format!(">={major}.{minor}.{patch}"));
    }

    #[test]
    fn package_json_matches_the_lock_root() {
        let manifest: Value = serde_json::from_str(&package_json().unwrap()).unwrap();
        let lock = parse().unwrap();
        assert_eq!(
            manifest["dependencies"],
            lock["packages"][""]["dependencies"]
        );
        assert_eq!(manifest["name"], lock["packages"][""]["name"]);
    }

    #[test]
    fn hash_is_sha256_hex() {
        let hash = hash();
        assert_eq!(hash.len(), 64);
        assert!(
            hash.chars()
                .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
        );
    }
}
