//! Rule patterns (docs/specs/05-scanner-rules-gates.md, "Rules"): a path glob,
//! `external:<package>` or `symbol:<SCIP symbol glob>`.
//!
//! - Path globs are relative to the repository root and use `/`. `*` matches
//!   any characters of one segment, `?` one character of a segment, and a
//!   segment that is exactly `**` matches zero or more segments. Everything
//!   else is literal.
//! - `external:<name>` matches a third-party package by name; the name is a
//!   glob where `*` matches any characters, `/` included (`@aws-sdk/*`).
//! - `symbol:<glob>` matches a SCIP symbol; `*` matches any characters, spaces
//!   and `/` included, since SCIP symbols are not paths.

use crate::{Error, Result};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Pattern {
    Path(String),
    External(String),
    Symbol(String),
}

/// One end of a reference, as patterns see it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct End<'a> {
    /// The repository file, for a symbol defined in the repository.
    pub file: Option<&'a str>,
    /// The names of a third-party package (graph::External::names).
    pub package: Option<&'a [String]>,
    /// The symbol: the referenced one, or the definition enclosing a reference.
    pub symbol: Option<&'a str>,
}

impl Pattern {
    pub fn parse(text: &str) -> Result<Pattern> {
        let invalid = |why: &str| Err(Error::new(format!("pattern `{text}`: {why}")));
        if let Some(name) = text.strip_prefix("external:") {
            if name.is_empty() {
                return invalid("external: needs a package name");
            }
            return Ok(Pattern::External(name.to_string()));
        }
        if let Some(glob) = text.strip_prefix("symbol:") {
            if glob.is_empty() {
                return invalid("symbol: needs a SCIP symbol glob");
            }
            return Ok(Pattern::Symbol(glob.to_string()));
        }
        if text.is_empty() {
            return invalid("empty");
        }
        if text.starts_with('/') || text.contains('\\') {
            return invalid("a path glob is relative to the repository root and uses /");
        }
        if text
            .split('/')
            .any(|s| s.is_empty() || s == "." || s == "..")
        {
            return invalid("a path glob has no empty, . or .. segments");
        }
        Ok(Pattern::Path(text.to_string()))
    }

    pub fn matches(&self, end: &End) -> bool {
        match self {
            Pattern::Path(glob) => end.file.is_some_and(|file| path_matches(glob, file)),
            Pattern::External(glob) => end
                .package
                .is_some_and(|names| names.iter().any(|name| text_matches(glob, name))),
            Pattern::Symbol(glob) => end.symbol.is_some_and(|symbol| text_matches(glob, symbol)),
        }
    }
}

/// Whether the `/`-separated `path` matches the path glob.
pub fn path_matches(glob: &str, path: &str) -> bool {
    let glob: Vec<&str> = glob.split('/').collect();
    let path: Vec<&str> = path.split('/').collect();
    segments_match(&glob, &path)
}

fn segments_match(glob: &[&str], path: &[&str]) -> bool {
    match glob.split_first() {
        None => path.is_empty(),
        Some((&"**", rest)) => (0..=path.len()).any(|skip| segments_match(rest, &path[skip..])),
        Some((first, rest)) => match path.split_first() {
            Some((segment, others)) => {
                wildcard(first.as_bytes(), segment.as_bytes(), false)
                    && segments_match(rest, others)
            }
            None => false,
        },
    }
}

/// Whether `text` matches a glob whose `*` crosses every character.
pub fn text_matches(glob: &str, text: &str) -> bool {
    wildcard(glob.as_bytes(), text.as_bytes(), true)
}

/// `*` and `?` matching on bytes. Without `cross_slash`, neither matches `/`.
/// `?` matches one byte, which is one character for ASCII text.
fn wildcard(glob: &[u8], text: &[u8], cross_slash: bool) -> bool {
    // Iterative matching with backtracking to the last `*`.
    let (mut g, mut t) = (0, 0);
    let mut star: Option<(usize, usize)> = None;
    while t < text.len() {
        let free = cross_slash || text[t] != b'/';
        if g < glob.len() && glob[g] == b'*' {
            // Consecutive stars are one star.
            while g < glob.len() && glob[g] == b'*' {
                g += 1;
            }
            star = Some((g, t));
        } else if g < glob.len() && (glob[g] == text[t] || (glob[g] == b'?' && free)) {
            g += 1;
            t += 1;
        } else if let Some((after_star, from)) = star {
            if !cross_slash && text[from] == b'/' {
                return false;
            }
            star = Some((after_star, from + 1));
            g = after_star;
            t = from + 1;
        } else {
            return false;
        }
    }
    glob[g..].iter().all(|&c| c == b'*')
}

#[cfg(test)]
mod tests {
    use super::*;

    fn file(path: &str) -> End<'_> {
        End {
            file: Some(path),
            package: None,
            symbol: None,
        }
    }

    #[test]
    fn double_star_matches_any_depth() {
        assert!(path_matches("src/**", "src/a.py"));
        assert!(path_matches("src/**", "src/a/b/c.py"));
        assert!(!path_matches("src/**", "lib/a.py"));
        assert!(!path_matches("src/**", "srcx/a.py"));
        assert!(path_matches("**/test_*.py", "test_a.py"));
        assert!(path_matches("**/test_*.py", "core/tests/test_a.py"));
        assert!(path_matches("core/**/models.py", "core/models.py"));
        assert!(path_matches(
            "core/**/models.py",
            "core/src/agatha_core/models.py"
        ));
        assert!(path_matches("**", "anything/at/all.ts"));
    }

    #[test]
    fn deeper_module_globs() {
        // The module globs of `agatha baseline` candidate rules (decision 0187); the
        // same cases as test_globs_match_as_the_scanner_reads_them in node/tests.
        assert!(path_matches(
            "src/app/commerce/**",
            "src/app/commerce/models.py"
        ));
        assert!(path_matches(
            "src/app/commerce/**",
            "src/app/commerce/a/b.py"
        ));
        assert!(!path_matches(
            "src/app/commerce/**",
            "src/app/commerce_x/a.py"
        ));
        assert!(path_matches("front/src/*", "front/src/main.ts"));
        assert!(!path_matches("front/src/*", "front/src/lib/api.ts"));
        assert!(path_matches("src/*/*", "src/app/users"));
        assert!(!path_matches("src/*/*", "src/app"));
        assert!(path_matches("**/features/*", "front/src/features/cart"));
        assert!(!path_matches("src/[a]", "src/a"));
    }

    #[test]
    fn single_star_and_question_mark_stay_in_one_segment() {
        assert!(path_matches("src/*.ts", "src/a.ts"));
        assert!(!path_matches("src/*.ts", "src/a/b.ts"));
        assert!(path_matches("src/?.ts", "src/a.ts"));
        assert!(!path_matches("src/?.ts", "src/ab.ts"));
        assert!(path_matches(
            "web/src/*/index.tsx",
            "web/src/inbox/index.tsx"
        ));
        assert!(!path_matches("a*", "a/b"));
        assert!(path_matches("*a*b", "xaxb"));
        assert!(!path_matches("*a*b", "xaxbx"));
    }

    #[test]
    fn other_characters_are_literal() {
        assert!(path_matches("src/[a].ts", "src/[a].ts"));
        assert!(!path_matches("src/[a].ts", "src/a.ts"));
        assert!(path_matches("src/a.ts", "src/a.ts"));
        assert!(!path_matches("src/a.ts", "src/aXts"));
    }

    #[test]
    fn symbol_globs_cross_slashes_and_spaces() {
        let symbol = "scip-python python . . `shop.db.connection`/connect().";
        assert!(text_matches("*`shop.db.*`/connect().", symbol));
        assert!(text_matches(
            "scip-python python * `shop.db.connection`/*",
            symbol
        ));
        assert!(!text_matches("*`shop.api.*", symbol));
        assert!(text_matches("*", ""));
        assert!(text_matches("@aws-sdk/*", "@aws-sdk/client-s3"));
    }

    #[test]
    fn patterns_are_parsed_by_prefix() {
        assert_eq!(
            Pattern::parse("src/**").unwrap(),
            Pattern::Path("src/**".into())
        );
        assert_eq!(
            Pattern::parse("external:httpx").unwrap(),
            Pattern::External("httpx".into())
        );
        assert_eq!(
            Pattern::parse("symbol:*connect().").unwrap(),
            Pattern::Symbol("*connect().".into())
        );
        for bad in [
            "",
            "external:",
            "symbol:",
            "/src/**",
            "src//a",
            "./src",
            "src/../x",
            "src\\a",
        ] {
            assert!(Pattern::parse(bad).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn each_pattern_kind_matches_its_part_of_an_end() {
        let names = vec!["httpx".to_string()];
        let external = End {
            file: None,
            package: Some(&names),
            symbol: Some("scip-python python httpx 0.28.1 httpx/get()."),
        };
        let internal = End {
            file: Some("src/http_client/get.py"),
            package: None,
            symbol: Some("scip-python python . . `src.http_client.get`/get()."),
        };
        let path = Pattern::parse("src/**").unwrap();
        let package = Pattern::parse("external:httpx").unwrap();
        let symbol = Pattern::parse("symbol:*/get().").unwrap();
        assert!(!path.matches(&external) && path.matches(&internal));
        assert!(package.matches(&external) && !package.matches(&internal));
        assert!(symbol.matches(&external) && symbol.matches(&internal));
        assert!(!symbol.matches(&file("src/a.py")));
    }
}
