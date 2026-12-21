//! SCIP symbols (https://github.com/scip-code/scip, `scip.proto`, "Symbol"):
//! `<scheme> <manager> <package-name> <version> <descriptors>`, spaces inside
//! a field written as two spaces, or `local <id>`.
//!
//! Also the symbols of the tree-sitter fallback (decision 0078), with scheme
//! `agatha-scan`: `agatha-scan file . . <path>` for a file of the repository,
//! its path written as one namespace descriptor per segment, and
//! `agatha-scan <manager> <package> . <module>/` for an import of a
//! third-party package.

/// The scheme of the fallback's symbols.
pub const SCHEME: &str = "agatha-scan";

/// The package fields of a global symbol.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Parsed<'a> {
    pub scheme: String,
    pub manager: String,
    pub name: String,
    pub version: String,
    pub descriptors: &'a str,
}

pub fn is_local(symbol: &str) -> bool {
    symbol.starts_with("local ")
}

/// The package fields and the descriptors of a global symbol; `None` for a
/// local or malformed one.
pub fn parse(symbol: &str) -> Option<Parsed<'_>> {
    if is_local(symbol) {
        return None;
    }
    let mut fields = Vec::with_capacity(4);
    let mut rest = symbol;
    for _ in 0..4 {
        let (field, after) = field(rest)?;
        fields.push(field);
        rest = after;
    }
    if rest.is_empty() {
        return None;
    }
    let mut fields = fields.into_iter();
    Some(Parsed {
        scheme: fields.next()?,
        manager: fields.next()?,
        name: fields.next()?,
        version: fields.next()?,
        descriptors: rest,
    })
}

/// One space-terminated field, with `  ` read as a space.
fn field(text: &str) -> Option<(String, &str)> {
    let mut value = String::new();
    let mut chars = text.char_indices().peekable();
    while let Some((i, c)) = chars.next() {
        if c == ' ' {
            if let Some(&(_, ' ')) = chars.peek() {
                chars.next();
                value.push(' ');
                continue;
            }
            return if value.is_empty() {
                None
            } else {
                Some((value, &text[i + 1..]))
            };
        }
        value.push(c);
    }
    None
}

/// The name of the first descriptor when it is a namespace (`name/`):
/// scip-python's module (`` `shop.db.connection`/connect(). `` gives
/// `shop.db.connection`).
pub fn first_namespace(descriptors: &str) -> Option<String> {
    let (name, rest) = name(descriptors)?;
    rest.starts_with('/').then_some(name)
}

/// The leading names of the descriptors while they are namespaces.
fn namespaces(descriptors: &str) -> Option<(Vec<String>, &str)> {
    let mut names = Vec::new();
    let mut rest = descriptors;
    while let Some((name, after)) = name(rest) {
        match after.strip_prefix('/') {
            Some(after) => {
                names.push(name);
                rest = after;
            }
            None => break,
        }
    }
    Some((names, rest))
}

/// A simple or backquoted identifier at the start of `text`.
fn name(text: &str) -> Option<(String, &str)> {
    if let Some(quoted) = text.strip_prefix('`') {
        let mut value = String::new();
        let mut chars = quoted.char_indices().peekable();
        while let Some((i, c)) = chars.next() {
            if c == '`' {
                if let Some(&(_, '`')) = chars.peek() {
                    chars.next();
                    value.push('`');
                    continue;
                }
                return (!value.is_empty()).then(|| (value, &quoted[i + 1..]));
            }
            value.push(c);
        }
        return None;
    }
    let end = text
        .find(|c: char| !is_identifier_character(c))
        .unwrap_or(text.len());
    (end > 0).then(|| (text[..end].to_string(), &text[end..]))
}

fn is_identifier_character(c: char) -> bool {
    c.is_ascii_alphanumeric() || matches!(c, '_' | '+' | '-' | '$')
}

/// A name as a SCIP identifier: as is when simple, else backquoted.
fn identifier(name: &str) -> String {
    if !name.is_empty() && name.chars().all(is_identifier_character) {
        name.to_string()
    } else {
        format!("`{}`", name.replace('`', "``"))
    }
}

/// A package field: spaces doubled, `.` for an empty value.
fn package_field(value: &str) -> String {
    if value.is_empty() {
        ".".to_string()
    } else {
        value.replace(' ', "  ")
    }
}

/// The fallback's symbol for a file of the repository.
pub fn file_symbol(path: &str) -> String {
    let descriptors: String = path
        .split('/')
        .map(|segment| format!("{}/", identifier(segment)))
        .collect();
    format!("{SCHEME} file . . {descriptors}")
}

/// The repository path of a fallback file symbol.
pub fn file_of(symbol: &str) -> Option<String> {
    let parsed = parse(symbol)?;
    if parsed.scheme != SCHEME || parsed.manager != "file" {
        return None;
    }
    let (segments, rest) = namespaces(parsed.descriptors)?;
    (rest.is_empty() && !segments.is_empty()).then(|| segments.join("/"))
}

/// The fallback's symbol for an import of a third-party package: `manager`
/// `npm` or `python`, `module` the imported specifier or module.
pub fn external_symbol(manager: &str, package: &str, module: &str) -> String {
    format!(
        "{SCHEME} {} {} . {}/",
        package_field(manager),
        package_field(package),
        identifier(module)
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn package_fields_and_descriptors_are_split() {
        let parsed = parse("scip-python python anyio 4.15.1 `anyio._core`/Event#").unwrap();
        assert_eq!(parsed.scheme, "scip-python");
        assert_eq!(parsed.manager, "python");
        assert_eq!(parsed.name, "anyio");
        assert_eq!(parsed.version, "4.15.1");
        assert_eq!(parsed.descriptors, "`anyio._core`/Event#");

        let ts = parse("scip-typescript npm @types/node 22.0.0 `fs.d.ts`/readFile().").unwrap();
        assert_eq!(ts.name, "@types/node");
        assert_eq!(ts.descriptors, "`fs.d.ts`/readFile().");
    }

    #[test]
    fn double_spaces_are_spaces_inside_a_field() {
        let parsed = parse("s  x m n v a/").unwrap();
        assert_eq!(parsed.scheme, "s x");
        assert_eq!(parsed.descriptors, "a/");
    }

    #[test]
    fn locals_and_malformed_symbols_have_no_package() {
        assert!(parse("local 3").is_none());
        assert!(parse("scip-python python . .").is_none());
        assert!(parse("").is_none());
        assert!(is_local("local 0"));
        assert!(!is_local("localhost npm x 1 a/"));
    }

    #[test]
    fn the_first_namespace_is_the_python_module() {
        assert_eq!(
            first_namespace("`shop.db.connection`/connect().").as_deref(),
            Some("shop.db.connection")
        );
        assert_eq!(
            first_namespace("builtins/str#").as_deref(),
            Some("builtins")
        );
        assert_eq!(first_namespace("Order#"), None);
        assert_eq!(first_namespace("`a``b`/x."), Some("a`b".to_string()));
    }

    #[test]
    fn file_symbols_round_trip() {
        for path in [
            "web/vite.config.ts",
            "src/a b/`odd`.ts",
            "x.py",
            ".github/scripts/release.py",
        ] {
            let symbol = file_symbol(path);
            assert!(symbol.starts_with("agatha-scan file . . "), "{symbol}");
            assert_eq!(file_of(&symbol).as_deref(), Some(path), "{symbol}");
        }
        assert_eq!(
            file_symbol("web/vite.config.ts"),
            "agatha-scan file . . web/`vite.config.ts`/"
        );
        assert_eq!(
            file_of("scip-typescript npm x 1.0 src/`a.ts`/"),
            None,
            "only the fallback's file symbols name a path"
        );
        assert_eq!(file_of("agatha-scan file . . src/`a.ts`/f()."), None);
    }

    #[test]
    fn external_symbols_name_package_and_module() {
        let symbol = external_symbol("npm", "@scope/pkg", "@scope/pkg/sub");
        assert_eq!(symbol, "agatha-scan npm @scope/pkg . `@scope/pkg/sub`/");
        let parsed = parse(&symbol).unwrap();
        assert_eq!(parsed.manager, "npm");
        assert_eq!(parsed.name, "@scope/pkg");
        assert_eq!(
            first_namespace(parsed.descriptors).as_deref(),
            Some("@scope/pkg/sub")
        );
        assert_eq!(
            external_symbol("python", "requests", "requests.adapters"),
            "agatha-scan python requests . `requests.adapters`/"
        );
    }
}
