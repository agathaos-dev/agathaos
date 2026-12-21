//! `agatha-scan indexers install`: the pinned indexers go into a cache directory
//! named by the lock hash. Tests never run npm (it would reach the network).

mod common;

use std::fs;

use agatha_scan::{install, lock};
use common::*;

#[test]
fn the_install_directory_is_named_by_the_lock_hash() {
    let dir = install::install_dir(std::path::Path::new("/cache"));
    assert_eq!(
        dir,
        std::path::Path::new("/cache/indexers").join(lock::hash())
    );
}

#[cfg(unix)]
#[test]
fn install_does_nothing_when_the_indexers_are_there() {
    let tmp = tempfile::tempdir().unwrap();
    let cache = tmp.path().join("cache");
    fake_installed_cache(&cache);
    // No npm on PATH: install must not need it.
    let path = tool_dir(&tmp.path().join("bin"), &[]);

    let result = scanner()
        .env("PATH", &path)
        .args(["indexers", "install", "--cache"])
        .arg(&cache)
        .output()
        .unwrap();
    assert!(result.status.success(), "{}", stderr(&result));
    assert!(
        stderr(&result).contains("already installed"),
        "{}",
        stderr(&result)
    );
}

#[cfg(unix)]
#[test]
fn install_without_npm_is_a_clear_error() {
    let tmp = tempfile::tempdir().unwrap();
    let cache = tmp.path().join("cache");
    let path = tool_dir(&tmp.path().join("bin"), &[]);

    let result = scanner()
        .env("PATH", &path)
        .args(["indexers", "install", "--cache"])
        .arg(&cache)
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(1));
    let message = stderr(&result);
    assert!(message.contains("npm"), "{message}");
    assert!(message.contains("not found"), "{message}");
    assert!(!install::install_dir(&cache).exists());
}

#[test]
fn the_cache_comes_from_agatha_scan_cache() {
    let tmp = tempfile::tempdir().unwrap();
    let cache = tmp.path().join("from-env");
    fake_installed_cache(&cache);

    let result = scanner()
        .env("AGATHA_SCAN_CACHE", &cache)
        .args(["indexers", "install"])
        .output()
        .unwrap();
    assert!(result.status.success(), "{}", stderr(&result));
    assert!(stderr(&result).contains(&install::install_dir(&cache).display().to_string()));
}

#[test]
fn a_partial_install_is_not_installed() {
    let tmp = tempfile::tempdir().unwrap();
    let cache = tmp.path().join("cache");
    fake_installed_cache(&cache);
    let indexer = &lock::indexers().unwrap()[0];
    fs::remove_file(
        install::install_dir(&cache)
            .join("node_modules")
            .join(&indexer.package)
            .join(&indexer.bin),
    )
    .unwrap();

    let error = install::installed(&cache).unwrap_err().to_string();
    assert!(error.contains(&indexer.name), "{error}");
}

/// The indexers run from the checkout, so a relative cache must not be read
/// relative to it.
#[test]
fn a_relative_cache_is_made_absolute() {
    let tmp = tempfile::tempdir().unwrap();
    let root = tmp.path().canonicalize().unwrap();
    fake_installed_cache(&root.join("cache"));

    let result = scanner()
        .current_dir(&root)
        .args(["indexers", "install", "--cache", "cache"])
        .output()
        .unwrap();
    assert!(result.status.success(), "{}", stderr(&result));
    let expected = install::install_dir(&root.join("cache"))
        .display()
        .to_string();
    assert!(stderr(&result).contains(&expected), "{}", stderr(&result));
}
