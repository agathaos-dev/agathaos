//! Normalization: the indexers' SCIP output becomes one index whose bytes
//! depend only on the indexed files and the pinned tools.
//!
//! - `metadata`: a fixed `project_root`; `tool_info` is agatha-scan with its
//!   `scanner_version` and, as arguments, the indexers that ran (no paths).
//! - Documents: only files tracked at the commit, sorted by path; documents
//!   with the same path and language are merged.
//! - Ranges: read from `single_line_range`/`multi_line_range` (SCIP >= 0.9) or
//!   the deprecated `range`, written as typed ranges only.
//! - Occurrences, symbols, relationships and external symbols: sorted, exact
//!   duplicates removed.
//! - Paths and symbols must be in Unicode NFC, as Agatha's canonical form
//!   requires of every string (SPEC section 3): an index with one that is not
//!   is refused, naming the file, never normalized (decision 0104).

use std::collections::BTreeSet;

use protobuf::{EnumOrUnknown, Message, MessageField};
use scip::types::occurrence::{Typed_enclosing_range, Typed_range};
use scip::types::{
    Document, Index, Metadata, MultiLineRange, Occurrence, ProtocolVersion, SingleLineRange,
    SymbolInformation, ToolInfo,
};
use unicode_normalization::is_nfc;

use crate::{Error, Result, lock};

/// `Metadata.project_root` of every normalized index. Indexers write the
/// absolute path of the checkout, which differs between machines.
pub const PROJECT_ROOT: &str = "file:///repo";

/// `Metadata.tool_info.name` of every normalized index.
pub const TOOL_NAME: &str = "agatha-scan";

/// A half-open `[start, end)` range, zero-based lines and characters.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Range {
    pub start_line: i32,
    pub start_character: i32,
    pub end_line: i32,
    pub end_character: i32,
}

/// What produced the index, for `tool_info`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Provenance {
    pub scanner_version: String,
    /// `name version` of each indexer that ran.
    pub indexers: Vec<String>,
}

/// Parses SCIP bytes. Concatenated `Index` messages (scip-python writes one per
/// document) parse as one index, as protobuf merges them.
pub fn read(bytes: &[u8]) -> Result<Index> {
    Index::parse_from_bytes(bytes).map_err(|e| Error::new(format!("not a SCIP index: {e}")))
}

pub fn encode(index: &Index) -> Result<Vec<u8>> {
    index
        .write_to_bytes()
        .map_err(|e| Error::new(format!("cannot encode the index: {e}")))
}

/// `sha256:<hex>` of the normalized bytes: `gate.evaluated.index_hash`.
pub fn index_hash(bytes: &[u8]) -> String {
    format!("sha256:{}", lock::hex_sha256(bytes))
}

/// The occurrence's range, from the typed fields or the deprecated `range`.
/// `None` when it has none.
pub fn range(occurrence: &Occurrence) -> Result<Option<Range>> {
    match &occurrence.typed_range {
        Some(Typed_range::SingleLineRange(r)) => Ok(Some(single(r))),
        Some(Typed_range::MultiLineRange(r)) => Ok(Some(multi(r))),
        Some(_) => Err(Error::new("an occurrence has a range of an unknown kind")),
        None => legacy(&occurrence.range),
    }
}

/// The occurrence's enclosing range, read the same way.
pub fn enclosing_range(occurrence: &Occurrence) -> Result<Option<Range>> {
    match &occurrence.typed_enclosing_range {
        Some(Typed_enclosing_range::SingleLineEnclosingRange(r)) => Ok(Some(single(r))),
        Some(Typed_enclosing_range::MultiLineEnclosingRange(r)) => Ok(Some(multi(r))),
        Some(_) => Err(Error::new(
            "an occurrence has an enclosing range of an unknown kind",
        )),
        None => legacy(&occurrence.enclosing_range),
    }
}

fn single(r: &SingleLineRange) -> Range {
    Range {
        start_line: r.line,
        start_character: r.start_character,
        end_line: r.line,
        end_character: r.end_character,
    }
}

fn multi(r: &MultiLineRange) -> Range {
    Range {
        start_line: r.start_line,
        start_character: r.start_character,
        end_line: r.end_line,
        end_character: r.end_character,
    }
}

fn legacy(values: &[i32]) -> Result<Option<Range>> {
    match *values {
        [] => Ok(None),
        [line, start, end] => Ok(Some(Range {
            start_line: line,
            start_character: start,
            end_line: line,
            end_character: end,
        })),
        [start_line, start_character, end_line, end_character] => Ok(Some(Range {
            start_line,
            start_character,
            end_line,
            end_character,
        })),
        _ => Err(Error::new(format!(
            "an occurrence range has {} elements, not 3 or 4",
            values.len()
        ))),
    }
}

fn single_line(r: Range) -> SingleLineRange {
    let mut typed = SingleLineRange::new();
    typed.line = r.start_line;
    typed.start_character = r.start_character;
    typed.end_character = r.end_character;
    typed
}

fn multi_line(r: Range) -> MultiLineRange {
    let mut typed = MultiLineRange::new();
    typed.start_line = r.start_line;
    typed.start_character = r.start_character;
    typed.end_line = r.end_line;
    typed.end_character = r.end_character;
    typed
}

/// Rewrites both ranges of an occurrence in the typed form.
fn type_ranges(occurrence: &mut Occurrence) -> Result<()> {
    let range = range(occurrence)?;
    let enclosing = enclosing_range(occurrence)?;
    occurrence.range.clear();
    occurrence.enclosing_range.clear();
    occurrence.typed_range = range.map(|r| {
        if r.start_line == r.end_line {
            Typed_range::SingleLineRange(single_line(r))
        } else {
            Typed_range::MultiLineRange(multi_line(r))
        }
    });
    occurrence.typed_enclosing_range = enclosing.map(|r| {
        if r.start_line == r.end_line {
            Typed_enclosing_range::SingleLineEnclosingRange(single_line(r))
        } else {
            Typed_enclosing_range::MultiLineEnclosingRange(multi_line(r))
        }
    });
    Ok(())
}

/// The message's bytes: the last key of every sort, so the order is total.
fn bytes<M: Message>(message: &M) -> Vec<u8> {
    message.write_to_bytes().unwrap_or_default()
}

fn sort_symbols(symbols: &mut Vec<SymbolInformation>) {
    for symbol in symbols.iter_mut() {
        symbol
            .relationships
            .sort_by_cached_key(|r| (r.symbol.clone(), bytes(r)));
        symbol.relationships.dedup();
    }
    symbols.sort_by_cached_key(|s| (s.symbol.clone(), bytes(s)));
    symbols.dedup();
}

fn sort_occurrences(occurrences: &mut Vec<Occurrence>) -> Result<()> {
    for occurrence in occurrences.iter_mut() {
        type_ranges(occurrence)?;
        occurrence.diagnostics.sort_by_cached_key(bytes);
    }
    let mut keyed = occurrences
        .drain(..)
        .map(|o| Ok(((range(&o)?, o.symbol.clone(), bytes(&o)), o)))
        .collect::<Result<Vec<_>>>()?;
    keyed.sort_by(|a, b| a.0.cmp(&b.0));
    occurrences.extend(keyed.into_iter().map(|(_, o)| o));
    occurrences.dedup();
    Ok(())
}

/// Merges the indexers' outputs into one normalized index.
pub fn normalize(
    parts: Vec<Index>,
    tracked: &BTreeSet<String>,
    provenance: &Provenance,
) -> Result<Index> {
    let mut encodings = BTreeSet::new();
    let mut documents: Vec<Document> = Vec::new();
    let mut external = Vec::new();
    for part in parts {
        encodings.insert(part.metadata.text_document_encoding.value());
        documents.extend(
            part.documents
                .into_iter()
                .filter(|d| tracked.contains(&d.relative_path)),
        );
        external.extend(part.external_symbols);
    }

    documents.sort_by(|a, b| (&a.relative_path, &a.language).cmp(&(&b.relative_path, &b.language)));
    let mut merged: Vec<Document> = Vec::with_capacity(documents.len());
    for document in documents {
        match merged.last_mut() {
            Some(last)
                if last.relative_path == document.relative_path
                    && last.language == document.language =>
            {
                last.occurrences.extend(document.occurrences);
                last.symbols.extend(document.symbols);
            }
            _ => merged.push(document),
        }
    }
    for document in &mut merged {
        sort_occurrences(&mut document.occurrences)?;
        sort_symbols(&mut document.symbols);
    }
    sort_symbols(&mut external);

    let mut tool = ToolInfo::new();
    tool.name = TOOL_NAME.to_string();
    tool.version = provenance.scanner_version.clone();
    tool.arguments = provenance.indexers.clone();
    tool.arguments.sort();
    let mut metadata = Metadata::new();
    metadata.version = EnumOrUnknown::new(ProtocolVersion::UnspecifiedProtocolVersion);
    metadata.tool_info = MessageField::some(tool);
    metadata.project_root = PROJECT_ROOT.to_string();
    if let [encoding] = encodings.into_iter().collect::<Vec<_>>()[..] {
        metadata.text_document_encoding = EnumOrUnknown::from_i32(encoding);
    }

    let mut index = Index::new();
    index.metadata = MessageField::some(metadata);
    index.documents = merged;
    index.external_symbols = external;
    check_nfc(&index)?;
    Ok(index)
}

/// Refuses an index with a document path or a symbol that is not in Unicode
/// NFC: Agatha's canonical form refuses such text (SPEC section 3), so a
/// violation anchored to it would make its `gate.evaluated` invalid. The error
/// names the file; nothing is normalized silently (decision 0104).
pub fn check_nfc(index: &Index) -> Result<()> {
    const FIX: &str = "Agatha accepts only NFC text (SPEC section 3); rename it to its NFC form";
    for document in &index.documents {
        let path = &document.relative_path;
        if !is_nfc(path) {
            return Err(Error::new(format!(
                "the file {path:?} has a path that is not in Unicode NFC: {FIX}"
            )));
        }
        let symbols = document.occurrences.iter().map(|o| &o.symbol);
        if let Some(symbol) = symbols
            .chain(document.symbols.iter().map(|s| &s.symbol))
            .find(|s| !is_nfc(s))
        {
            return Err(Error::new(format!(
                "the file {path:?} has a symbol that is not in Unicode NFC, {symbol:?}: {FIX} \
                 in the source"
            )));
        }
    }
    if let Some(info) = index.external_symbols.iter().find(|s| !is_nfc(&s.symbol)) {
        return Err(Error::new(format!(
            "an external symbol is not in Unicode NFC, {:?}: {FIX} in the package that defines it",
            info.symbol
        )));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn occurrence(symbol: &str, range: &[i32]) -> Occurrence {
        let mut o = Occurrence::new();
        o.symbol = symbol.to_string();
        o.range = range.to_vec();
        o
    }

    fn document(path: &str, occurrences: Vec<Occurrence>) -> Document {
        let mut d = Document::new();
        d.relative_path = path.to_string();
        d.language = "python".to_string();
        d.occurrences = occurrences;
        d
    }

    fn part(root: &str, arguments: &[&str], documents: Vec<Document>) -> Index {
        let mut tool = ToolInfo::new();
        tool.name = "scip-python".to_string();
        tool.version = "0.6.8".to_string();
        tool.arguments = arguments.iter().map(|a| a.to_string()).collect();
        let mut metadata = Metadata::new();
        metadata.project_root = root.to_string();
        metadata.tool_info = MessageField::some(tool);
        let mut index = Index::new();
        index.metadata = MessageField::some(metadata);
        index.documents = documents;
        index
    }

    fn tracked(paths: &[&str]) -> BTreeSet<String> {
        paths.iter().map(|p| p.to_string()).collect()
    }

    fn provenance() -> Provenance {
        Provenance {
            scanner_version: "0.1.0+lock.x".to_string(),
            indexers: vec!["scip-python 0.6.8".to_string()],
        }
    }

    fn normalized(parts: Vec<Index>, paths: &[&str]) -> Vec<u8> {
        encode(&normalize(parts, &tracked(paths), &provenance()).unwrap()).unwrap()
    }

    // "café" with a precomposed é (NFC) and with e + U+0301 (NFD).
    const NFC_PATH: &str = "src/caf\u{e9}.py";
    const NFD_PATH: &str = "src/cafe\u{301}.py";

    #[test]
    fn paths_and_symbols_not_in_nfc_are_refused_naming_the_file() {
        let fine = part(
            "file:///r",
            &[],
            vec![document(
                NFC_PATH,
                vec![occurrence("py . caf\u{e9}/", &[0, 0, 1])],
            )],
        );
        assert!(normalize(vec![fine], &tracked(&[NFC_PATH]), &provenance()).is_ok());

        let path = part("file:///r", &[], vec![document(NFD_PATH, vec![])]);
        let error = normalize(vec![path], &tracked(&[NFD_PATH]), &provenance()).unwrap_err();
        let message = error.to_string();
        assert!(message.starts_with("the file \"src/cafe"), "{message}");
        assert!(
            message.contains("has a path that is not in Unicode NFC"),
            "{message}"
        );

        let symbol = "py . run().(cafe\u{301})";
        let docs = vec![document("src/run.py", vec![occurrence(symbol, &[0, 0, 1])])];
        let error = normalize(
            vec![part("file:///r", &[], docs)],
            &tracked(&["src/run.py"]),
            &provenance(),
        )
        .unwrap_err()
        .to_string();
        assert!(
            error.starts_with("the file \"src/run.py\" has a symbol"),
            "{error}"
        );

        let mut external = part("file:///r", &[], vec![]);
        let mut info = SymbolInformation::new();
        info.symbol = format!("python pkg 1.0 {}", "cafe\u{301}/");
        external.external_symbols = vec![info];
        let error = normalize(vec![external], &tracked(&[]), &provenance()).unwrap_err();
        assert!(
            error
                .to_string()
                .starts_with("an external symbol is not in Unicode NFC")
        );
    }

    #[test]
    fn machine_specific_metadata_is_replaced() {
        let a = part("file:///home/a/repo", &["--cwd", "/home/a/repo"], vec![]);
        let b = part(
            "file:///tmp/b",
            &["--cwd", "/tmp/b", "--output", "/tmp/x.scip"],
            vec![],
        );
        assert_eq!(normalized(vec![a.clone()], &[]), normalized(vec![b], &[]));

        let index = normalize(vec![a], &tracked(&[]), &provenance()).unwrap();
        assert_eq!(index.metadata.project_root, PROJECT_ROOT);
        let tool = index.metadata.tool_info.as_ref().unwrap();
        assert_eq!(tool.name, TOOL_NAME);
        assert_eq!(tool.version, "0.1.0+lock.x");
        assert_eq!(tool.arguments, ["scip-python 0.6.8"]);
    }

    #[test]
    fn legacy_and_typed_ranges_normalize_to_the_same_bytes() {
        let legacy = occurrence("s", &[3, 1, 5]);
        let mut typed = occurrence("s", &[]);
        typed.typed_range = Some(Typed_range::SingleLineRange(single_line(Range {
            start_line: 3,
            start_character: 1,
            end_line: 3,
            end_character: 5,
        })));
        let a = part("file:///a", &[], vec![document("a.py", vec![legacy])]);
        let b = part("file:///a", &[], vec![document("a.py", vec![typed])]);
        assert_eq!(
            normalized(vec![a], &["a.py"]),
            normalized(vec![b], &["a.py"])
        );
    }

    #[test]
    fn ranges_are_written_typed_only() {
        let mut o = occurrence("s", &[1, 2, 3, 4]);
        o.enclosing_range = vec![0, 0, 9];
        let index = normalize(
            vec![part("file:///a", &[], vec![document("a.py", vec![o])])],
            &tracked(&["a.py"]),
            &provenance(),
        )
        .unwrap();
        let o = &index.documents[0].occurrences[0];
        assert!(o.range.is_empty() && o.enclosing_range.is_empty());
        assert!(matches!(
            o.typed_range,
            Some(Typed_range::MultiLineRange(_))
        ));
        assert!(matches!(
            o.typed_enclosing_range,
            Some(Typed_enclosing_range::SingleLineEnclosingRange(_))
        ));
        assert_eq!(
            range(o).unwrap(),
            Some(Range {
                start_line: 1,
                start_character: 2,
                end_line: 3,
                end_character: 4
            })
        );
    }

    #[test]
    fn a_range_of_the_wrong_length_is_an_error() {
        let bad = part(
            "file:///a",
            &[],
            vec![document("a.py", vec![occurrence("s", &[1, 2])])],
        );
        assert!(normalize(vec![bad], &tracked(&["a.py"]), &provenance()).is_err());
    }

    #[test]
    fn order_of_documents_and_occurrences_does_not_matter() {
        let first = part(
            "file:///a",
            &[],
            vec![
                document(
                    "b.py",
                    vec![occurrence("y", &[2, 0, 1]), occurrence("x", &[1, 0, 1])],
                ),
                document("a.py", vec![occurrence("z", &[0, 0, 1])]),
            ],
        );
        let second = part(
            "file:///b",
            &[],
            vec![
                document("a.py", vec![occurrence("z", &[0, 0, 1])]),
                document(
                    "b.py",
                    vec![occurrence("x", &[1, 0, 1]), occurrence("y", &[2, 0, 1])],
                ),
            ],
        );
        assert_eq!(
            normalized(vec![first.clone()], &["a.py", "b.py"]),
            normalized(vec![second], &["a.py", "b.py"])
        );

        let index = normalize(vec![first], &tracked(&["a.py", "b.py"]), &provenance()).unwrap();
        let paths: Vec<&str> = index
            .documents
            .iter()
            .map(|d| d.relative_path.as_str())
            .collect();
        assert_eq!(paths, ["a.py", "b.py"]);
        let symbols: Vec<&str> = index.documents[1]
            .occurrences
            .iter()
            .map(|o| o.symbol.as_str())
            .collect();
        assert_eq!(symbols, ["x", "y"]);
    }

    #[test]
    fn occurrences_at_the_same_range_are_ordered_by_symbol() {
        let doc = document(
            "a.py",
            vec![occurrence("b", &[0, 0, 1]), occurrence("a", &[0, 0, 1])],
        );
        let index = normalize(
            vec![part("file:///a", &[], vec![doc])],
            &tracked(&["a.py"]),
            &provenance(),
        )
        .unwrap();
        let symbols: Vec<&str> = index.documents[0]
            .occurrences
            .iter()
            .map(|o| o.symbol.as_str())
            .collect();
        assert_eq!(symbols, ["a", "b"]);
    }

    #[test]
    fn untracked_documents_are_dropped() {
        let p = part(
            "file:///a",
            &[],
            vec![
                document("a.py", vec![]),
                document("build/gen.py", vec![]),
                document("../x.py", vec![]),
            ],
        );
        let index = normalize(vec![p], &tracked(&["a.py"]), &provenance()).unwrap();
        assert_eq!(index.documents.len(), 1);
        assert_eq!(index.documents[0].relative_path, "a.py");
    }

    #[test]
    fn documents_with_the_same_path_are_merged_without_duplicates() {
        let a = part(
            "file:///a",
            &[],
            vec![document("a.ts", vec![occurrence("x", &[0, 0, 1])])],
        );
        let b = part(
            "file:///a",
            &[],
            vec![document(
                "a.ts",
                vec![occurrence("x", &[0, 0, 1]), occurrence("y", &[1, 0, 1])],
            )],
        );
        let index = normalize(vec![a, b], &tracked(&["a.ts"]), &provenance()).unwrap();
        assert_eq!(index.documents.len(), 1);
        assert_eq!(index.documents[0].occurrences.len(), 2);
    }

    #[test]
    fn external_symbols_and_relationships_are_sorted() {
        let mut p = part("file:///a", &[], vec![]);
        for name in ["b", "a", "b"] {
            let mut s = SymbolInformation::new();
            s.symbol = name.to_string();
            for target in ["z", "y"] {
                let mut r = scip::types::Relationship::new();
                r.symbol = target.to_string();
                s.relationships.push(r);
            }
            p.external_symbols.push(s);
        }
        let index = normalize(vec![p], &tracked(&[]), &provenance()).unwrap();
        let names: Vec<&str> = index
            .external_symbols
            .iter()
            .map(|s| s.symbol.as_str())
            .collect();
        assert_eq!(names, ["a", "b"]);
        let targets: Vec<&str> = index.external_symbols[0]
            .relationships
            .iter()
            .map(|r| r.symbol.as_str())
            .collect();
        assert_eq!(targets, ["y", "z"]);
    }

    #[test]
    fn concatenated_indexes_read_as_one() {
        let a = part("file:///a", &[], vec![document("a.py", vec![])]);
        let b = Index {
            documents: vec![document("b.py", vec![])],
            ..Index::new()
        };
        let mut bytes = encode(&a).unwrap();
        bytes.extend(encode(&b).unwrap());
        let index = read(&bytes).unwrap();
        assert_eq!(index.documents.len(), 2);
        assert_eq!(index.metadata.project_root, "file:///a");
    }

    #[test]
    fn the_hash_is_sha256_of_the_bytes() {
        assert_eq!(
            index_hash(b""),
            "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        );
    }
}
