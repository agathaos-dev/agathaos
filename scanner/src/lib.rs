//! Agatha scanner: code index, rule evaluation and SARIF ingestion.
//!
//! Commands: `docs/specs/05-scanner-rules-gates.md`. The scanner produces code
//! facts (indexes, graphs, structural rule results); it never computes Agatha
//! state.

pub mod eval;
pub mod fallback;
pub mod git;
pub mod graph;
pub mod index;
pub mod install;
pub mod json;
pub mod lock;
pub mod normalize;
pub mod pattern;
pub mod sarif;
pub mod symbols;
pub mod tools;

use std::fmt;

/// Crate version. `lock::scanner_version` adds the indexer lock hash to it.
pub const VERSION: &str = env!("CARGO_PKG_VERSION");

/// An error for the person running the scanner: one message that says what is
/// wrong and, when there is one, what to do.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error(String);

impl Error {
    pub fn new(message: impl Into<String>) -> Self {
        Error(message.into())
    }
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Error {}

pub type Result<T> = std::result::Result<T, Error>;

#[cfg(test)]
mod tests {
    use super::VERSION;

    #[test]
    fn version_is_semver() {
        let parts: Vec<&str> = VERSION.split('.').collect();
        assert_eq!(parts.len(), 3);
        assert!(parts.iter().all(|p| p.parse::<u64>().is_ok()));
    }
}
