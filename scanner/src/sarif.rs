//! `agatha-scan sarif --in FILE --repo R --commit SHA [--baseline FILE]`: a
//! SARIF 2.1.0 log normalized into the data of an `analysis` evidence
//! (docs/specs/05-scanner-rules-gates.md, "SARIF ingestion"; SPEC section 6,
//! "Analysis evidence"; decisions 0081 and 0082).
//!
//! SARIF semantics are those of the OASIS SARIF 2.1.0 errata 01 schema and
//! prose (docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/, read
//! 2026-10-24): a result's level is its `level`, else `none` when its `kind` is
//! not `fail`, else its rule's `defaultConfiguration.level`, else `warning`
//! (section 3.27.10; `ruleConfigurationOverrides` are not applied); `results`
//! null or absent means the tool did not run (3.14.23); a suppression without a
//! `status`, or `accepted`, suppresses its result (3.27.23, 3.35.3).
//!
//! Counted results are those neither suppressed nor `baselineState: absent`
//! (detected only in the baseline). The payload has their `counts` by level,
//! `new` and `new_counts` (the new ones, in all and by level), the most
//! frequent rule ids and up to `MAX_ANCHORS` file anchors. The output is
//! byte-stable: same inputs, same bytes.

use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};

use serde_json::{Map, Value, json};

use crate::{Error, Result};

/// SARIF levels, most severe first: the fields of `counts` (catalog enum
/// `analysis.level`).
pub const LEVELS: [&str; 4] = ["error", "warning", "note", "none"];
const KINDS: [&str; 6] = [
    "notApplicable",
    "pass",
    "fail",
    "review",
    "open",
    "informational",
];
const BASELINE_STATES: [&str; 4] = ["new", "unchanged", "updated", "absent"];
const SUPPRESSION_STATUSES: [&str; 3] = ["accepted", "underReview", "rejected"];
/// File anchors kept in `refs`: new results first, then by level and location.
pub const MAX_ANCHORS: usize = 20;
/// Rule ids kept in `top_rules`, by number of results.
pub const MAX_TOP_RULES: usize = 10;
/// Depth of `originalUriBaseIds` chains followed to resolve a path.
const MAX_BASE_DEPTH: usize = 8;

/// What the payload is about.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Options {
    /// Repository, as SPEC section 7 writes it: `host/owner/name`, lowercase.
    pub repo: String,
    /// The analyzed commit, a full commit id.
    pub commit: String,
    /// `source` instead of the one taken from `tool.driver.name`.
    pub source: Option<String>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Normalized {
    /// The `evidence.recorded` data: `kind`, `result`, `source`, `analyzer`,
    /// `repo`, `refs` and, for a completed analysis, `counts`, `new` and
    /// `new_counts` (when known) and `top_rules`.
    pub payload: Value,
    /// What the person running the scanner should know (left out, capped).
    pub notes: Vec<String>,
}

impl Normalized {
    /// The payload as compact JSON with sorted keys and a final newline.
    pub fn to_bytes(&self) -> Vec<u8> {
        let mut out = String::new();
        write_canonical(&self.payload, &mut out);
        out.push('\n');
        out.into_bytes()
    }
}

/// Normalizes `sarif`; `baseline` is a log of the same analyzer on the
/// baseline (the base commit), used for `new` when no result carries a
/// `baselineState`.
pub fn normalize(sarif: &[u8], baseline: Option<&[u8]>, options: &Options) -> Result<Normalized> {
    let repo = check_repo(&options.repo)?;
    let commit = check_commit(&options.commit)?;
    let head = parse_log(sarif, "the SARIF file")?;
    let base = baseline
        .map(|bytes| parse_log(bytes, "the baseline SARIF file"))
        .transpose()?;
    if let Some(base) = &base
        && source_of(&base.driver) != source_of(&head.driver)
    {
        return Err(Error::new(format!(
            "the baseline is from {:?}, the SARIF file from {:?}: compare one analyzer with itself",
            base.driver, head.driver
        )));
    }
    let source = match &options.source {
        Some(source) => check_source(source)?,
        None => source_of(&head.driver),
    };

    let mut notes = Vec::new();
    let mut analyzer = Map::new();
    analyzer.insert("name".into(), json!(head.driver));
    if let Some(version) = &head.version {
        analyzer.insert("version".into(), json!(version));
    }
    let mut payload = Map::new();
    payload.insert("kind".into(), json!("analysis"));
    payload.insert("source".into(), json!(source));
    payload.insert("analyzer".into(), Value::Object(analyzer));
    payload.insert("repo".into(), json!(repo));
    let mut refs = vec![json!({"kind": "commit", "repo": repo, "sha": commit})];

    if let Some(failure) = &head.failure {
        notes.push(format!("{failure}: recorded as failed, without counts"));
        payload.insert("result".into(), json!("failed"));
        payload.insert("refs".into(), Value::Array(refs));
        return Ok(Normalized {
            payload: Value::Object(payload),
            notes,
        });
    }
    payload.insert("result".into(), json!("completed"));

    let findings = &head.findings;
    let mut counts = Map::new();
    for level in LEVELS {
        let n = findings.iter().filter(|f| f.level == level).count();
        counts.insert(level.into(), json!(n));
    }
    payload.insert("counts".into(), Value::Object(counts));

    let fresh = newness(&head, base.as_ref(), &mut notes);
    if let Some(fresh) = &fresh {
        payload.insert("new".into(), json!(fresh.iter().filter(|n| **n).count()));
        let mut new_counts = Map::new();
        for level in LEVELS {
            let n = findings
                .iter()
                .zip(fresh)
                .filter(|(f, new)| **new && f.level == level)
                .count();
            new_counts.insert(level.into(), json!(n));
        }
        payload.insert("new_counts".into(), Value::Object(new_counts));
    }
    let fresh = fresh.unwrap_or_else(|| vec![false; findings.len()]);

    let mut by_rule: BTreeMap<&str, usize> = BTreeMap::new();
    for rule in findings.iter().filter_map(|f| f.rule.as_deref()) {
        *by_rule.entry(rule).or_default() += 1;
    }
    let mut top: Vec<(&str, usize)> = by_rule.into_iter().collect();
    top.sort_by_key(|(rule, n)| (Reverse(*n), *rule));
    let top: Vec<Value> = top
        .into_iter()
        .take(MAX_TOP_RULES)
        .map(|(rule, n)| json!({"id": rule, "results": n}))
        .collect();
    payload.insert("top_rules".into(), Value::Array(top));

    let mut order: Vec<usize> = (0..findings.len())
        .filter(|&i| findings[i].path.is_some())
        .collect();
    order.sort_by_key(|&i| {
        let f = &findings[i];
        (!fresh[i], level_rank(f.level), f.path.clone(), f.line, i)
    });
    let mut seen = BTreeSet::new();
    for i in order {
        let f = &findings[i];
        let path = f.path.clone().unwrap_or_default();
        if !seen.insert((path.clone(), f.line)) {
            continue;
        }
        if seen.len() > MAX_ANCHORS {
            continue;
        }
        let mut anchor = json!({"kind": "file", "repo": repo, "path": path, "commit": commit});
        if let Some(line) = f.line {
            anchor["line"] = json!(line);
        }
        refs.push(anchor);
    }
    if seen.len() > MAX_ANCHORS {
        notes.push(format!(
            "{} result locations; the first {MAX_ANCHORS} (new first, then by level) are anchors",
            seen.len()
        ));
    }
    payload.insert("refs".into(), Value::Array(refs));
    Ok(Normalized {
        payload: Value::Object(payload),
        notes,
    })
}

/// Which counted results are new: from their `baselineState`, else by
/// matching the baseline's results, else unknown (`None`). With no counted
/// result, none is new.
fn newness(head: &Log, base: Option<&Log>, notes: &mut Vec<String>) -> Option<Vec<bool>> {
    let findings = &head.findings;
    if findings.is_empty() {
        return Some(Vec::new());
    }
    if findings.iter().any(|f| f.baseline_state.is_some()) {
        if base.is_some() {
            notes.push("the results carry baselineState: --baseline is not used".into());
        }
        return Some(
            findings
                .iter()
                .map(|f| f.baseline_state == Some("new"))
                .collect(),
        );
    }
    let base = base?;
    if let Some(failure) = &base.failure {
        notes.push(format!("baseline: {failure}: `new` is left out"));
        return None;
    }
    // A result matches a baseline result with the same rule, path,
    // fingerprints and snippet; lines may move. In each group, the first
    // results (by line) take the baseline's matches and the rest are new.
    let mut available: BTreeMap<&str, usize> = BTreeMap::new();
    for f in &base.findings {
        *available.entry(f.key.as_str()).or_default() += 1;
    }
    let mut groups: BTreeMap<&str, Vec<usize>> = BTreeMap::new();
    for (i, f) in findings.iter().enumerate() {
        groups.entry(f.key.as_str()).or_default().push(i);
    }
    let mut fresh = vec![false; findings.len()];
    for (key, mut members) in groups {
        members.sort_by_key(|&i| (findings[i].line, findings[i].column, i));
        let matched = available.get(key).copied().unwrap_or(0);
        for &i in members.iter().skip(matched) {
            fresh[i] = true;
        }
    }
    Some(fresh)
}

fn level_rank(level: &str) -> usize {
    LEVELS
        .iter()
        .position(|l| *l == level)
        .unwrap_or(LEVELS.len())
}

/// `source` from `tool.driver.name`: its first word, lowercased
/// ("Semgrep OSS" is `semgrep`, "CodeQL" is `codeql`).
pub fn source_of(driver: &str) -> String {
    driver
        .split_whitespace()
        .next()
        .unwrap_or_default()
        .to_lowercase()
}

fn check_source(source: &str) -> Result<String> {
    if source.is_empty() || source.trim() != source {
        return Err(Error::new(format!(
            "--source {source:?} must be a non-empty name without surrounding spaces"
        )));
    }
    Ok(source.to_string())
}

fn check_repo(repo: &str) -> Result<String> {
    // SPEC section 7: host plus path, lowercase, without scheme or `.git`.
    if repo.is_empty()
        || repo != repo.to_lowercase()
        || repo.contains("://")
        || repo.ends_with(".git")
        || !repo.contains('/')
    {
        return Err(Error::new(format!(
            "--repo {repo:?} must be host/owner/name, lowercase, without scheme or .git"
        )));
    }
    Ok(repo.to_string())
}

fn check_commit(commit: &str) -> Result<String> {
    let full = matches!(commit.len(), 40 | 64) && commit.bytes().all(|b| b.is_ascii_hexdigit());
    if !full {
        return Err(Error::new(format!(
            "--commit {commit:?} must be a full commit id (40 or 64 hexadecimal digits)"
        )));
    }
    Ok(commit.to_ascii_lowercase())
}

// -- reading a log -------------------------------------------------------------

/// The parts of a SARIF log the payload needs.
#[derive(Debug)]
struct Log {
    /// `tool.driver.name`, the same in every run.
    driver: String,
    /// `semanticVersion` or `version` of the first run's driver.
    version: Option<String>,
    /// Why the analysis did not complete: a run without results, or an
    /// invocation that reports a failed execution.
    failure: Option<String>,
    /// Counted results: not suppressed, not `absent`.
    findings: Vec<Finding>,
}

#[derive(Debug)]
struct Finding {
    level: &'static str,
    rule: Option<String>,
    path: Option<String>,
    line: Option<u64>,
    column: Option<u64>,
    baseline_state: Option<&'static str>,
    /// Baseline matching key: rule, path, fingerprints and snippet.
    key: String,
}

#[derive(Debug, Default)]
struct Component {
    name: String,
    rules: Vec<Descriptor>,
}

#[derive(Debug, Default)]
struct Descriptor {
    id: Option<String>,
    level: Option<&'static str>,
}

fn invalid(what: &str, at: &str, problem: &str) -> Error {
    Error::new(format!("{what} is not SARIF 2.1.0: {at} {problem}"))
}

/// Reads and checks fields of one JSON object of the log, naming the path of
/// what is wrong.
struct Obj<'a> {
    what: &'a str,
    at: String,
    map: &'a Map<String, Value>,
}

impl<'a> Obj<'a> {
    fn new(what: &'a str, at: String, value: &'a Value) -> Result<Self> {
        match value {
            Value::Object(map) => Ok(Obj { what, at, map }),
            _ => Err(invalid(what, &at, "is not an object")),
        }
    }

    fn path(&self, key: &str) -> String {
        if self.at.is_empty() {
            key.to_string()
        } else {
            format!("{}.{key}", self.at)
        }
    }

    fn get(&self, key: &str) -> Option<&'a Value> {
        self.map.get(key).filter(|v| !v.is_null())
    }

    fn object(&self, key: &str) -> Result<Option<Obj<'a>>> {
        self.get(key)
            .map(|v| Obj::new(self.what, self.path(key), v))
            .transpose()
    }

    fn required_object(&self, key: &str) -> Result<Obj<'a>> {
        self.object(key)?
            .ok_or_else(|| invalid(self.what, &self.path(key), "is missing"))
    }

    fn array(&self, key: &str) -> Result<Option<&'a Vec<Value>>> {
        match self.get(key) {
            None => Ok(None),
            Some(Value::Array(items)) => Ok(Some(items)),
            Some(_) => Err(invalid(self.what, &self.path(key), "is not an array")),
        }
    }

    fn objects(&self, key: &str) -> Result<Vec<Obj<'a>>> {
        let Some(items) = self.array(key)? else {
            return Ok(Vec::new());
        };
        items
            .iter()
            .enumerate()
            .map(|(i, v)| Obj::new(self.what, format!("{}[{i}]", self.path(key)), v))
            .collect()
    }

    fn string(&self, key: &str) -> Result<Option<&'a str>> {
        match self.get(key) {
            None => Ok(None),
            Some(Value::String(s)) => Ok(Some(s)),
            Some(_) => Err(invalid(self.what, &self.path(key), "is not a string")),
        }
    }

    fn one_of(&self, key: &str, allowed: &[&'static str]) -> Result<Option<&'static str>> {
        let Some(value) = self.string(key)? else {
            return Ok(None);
        };
        allowed
            .iter()
            .find(|a| **a == value)
            .map(|a| Some(*a))
            .ok_or_else(|| {
                invalid(
                    self.what,
                    &self.path(key),
                    &format!("{value:?} is not one of {}", allowed.join(", ")),
                )
            })
    }

    /// An integer ≥ `min`.
    fn integer(&self, key: &str, min: i64) -> Result<Option<i64>> {
        match self.get(key) {
            None => Ok(None),
            Some(v) => match v.as_i64() {
                Some(n) if n >= min => Ok(Some(n)),
                _ => Err(invalid(
                    self.what,
                    &self.path(key),
                    &format!("is not an integer >= {min}"),
                )),
            },
        }
    }

    /// An index (`-1` means none).
    fn index(&self, key: &str) -> Result<Option<usize>> {
        Ok(self.integer(key, -1)?.and_then(|n| usize::try_from(n).ok()))
    }

    fn boolean(&self, key: &str) -> Result<Option<bool>> {
        match self.get(key) {
            None => Ok(None),
            Some(Value::Bool(b)) => Ok(Some(*b)),
            Some(_) => Err(invalid(self.what, &self.path(key), "is not a boolean")),
        }
    }

    /// An object of strings, as compact JSON with sorted keys ("" if absent).
    fn strings(&self, key: &str) -> Result<String> {
        let Some(map) = self.object(key)? else {
            return Ok(String::new());
        };
        let mut sorted = BTreeMap::new();
        for (k, v) in map.map {
            let Value::String(s) = v else {
                return Err(invalid(
                    self.what,
                    &format!("{}.{k}", map.at),
                    "is not a string",
                ));
            };
            sorted.insert(k.as_str(), s.as_str());
        }
        Ok(serde_json::to_string(&sorted).unwrap_or_default())
    }
}

fn parse_log(bytes: &[u8], what: &str) -> Result<Log> {
    let bytes = bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes);
    let value: Value = serde_json::from_slice(bytes)
        .map_err(|e| Error::new(format!("{what} is not JSON: {e}")))?;
    let log = Obj::new(what, String::new(), &value)?;
    if log.string("version")? != Some("2.1.0") {
        return Err(invalid(
            what,
            "version",
            "is not \"2.1.0\" (only SARIF 2.1.0 is read)",
        ));
    }
    let runs = log.objects("runs")?;
    if runs.is_empty() {
        return Err(invalid(
            what,
            "runs",
            "is missing or empty: no analyzer ran",
        ));
    }
    let mut driver: Option<String> = None;
    let mut version = None;
    let mut failure = None;
    let mut findings = Vec::new();
    for run in &runs {
        let tool = run.required_object("tool")?;
        let driver_obj = tool.required_object("driver")?;
        let name = match driver_obj.string("name")? {
            Some(name) if !name.trim().is_empty() => name.to_string(),
            _ => {
                return Err(invalid(
                    what,
                    &driver_obj.path("name"),
                    "is missing or empty",
                ));
            }
        };
        match &driver {
            None => {
                version = match driver_obj.string("semanticVersion")? {
                    Some(v) => Some(v.to_string()),
                    None => driver_obj.string("version")?.map(str::to_string),
                };
                driver = Some(name.clone());
            }
            Some(first) if *first != name => {
                return Err(Error::new(format!(
                    "{what} has runs of {first:?} and {name:?}: one analyzer per file (split it)"
                )));
            }
            Some(_) => {}
        }
        let mut components = vec![component(&driver_obj, name)?];
        for extension in tool.objects("extensions")? {
            let name = extension.string("name")?.unwrap_or_default().to_string();
            components.push(component(&extension, name)?);
        }
        for invocation in run.objects("invocations")? {
            if invocation.boolean("executionSuccessful")? == Some(false) && failure.is_none() {
                failure = Some(format!("{} reports a failed execution", invocation.at));
            }
        }
        let results = run.array("results")?;
        if results.is_none() && failure.is_none() {
            failure = Some(format!("{} has no results (the tool did not run)", run.at));
        }
        let bases = run.object("originalUriBaseIds")?;
        let artifacts = run.objects("artifacts")?;
        for result in run.objects("results")? {
            if let Some(finding) = finding(&result, &components, bases.as_ref(), &artifacts)? {
                findings.push(finding);
            }
        }
    }
    Ok(Log {
        driver: driver.unwrap_or_default(),
        version,
        failure,
        findings,
    })
}

fn component(obj: &Obj<'_>, name: String) -> Result<Component> {
    let mut rules = Vec::new();
    for rule in obj.objects("rules")? {
        let level = match rule.object("defaultConfiguration")? {
            Some(config) => config.one_of("level", &LEVELS)?,
            None => None,
        };
        rules.push(Descriptor {
            id: rule.string("id")?.map(str::to_string),
            level,
        });
    }
    Ok(Component { name, rules })
}

/// The result as counted, or None when it is suppressed or `absent`.
fn finding(
    result: &Obj<'_>,
    components: &[Component],
    bases: Option<&Obj<'_>>,
    artifacts: &[Obj<'_>],
) -> Result<Option<Finding>> {
    let level = result.one_of("level", &LEVELS)?;
    let kind = result.one_of("kind", &KINDS)?;
    let baseline_state = result.one_of("baselineState", &BASELINE_STATES)?;
    let rule_id = result.string("ruleId")?;
    let rule_index = result.index("ruleIndex")?;
    let rule_ref = result.object("rule")?;
    let mut suppressed = false;
    for suppression in result.objects("suppressions")? {
        let status = suppression.one_of("status", &SUPPRESSION_STATUSES)?;
        suppressed |= matches!(status, None | Some("accepted"));
    }
    let fingerprints = result.strings("fingerprints")?;
    let partial = result.strings("partialFingerprints")?;
    let location = primary_location(result, bases, artifacts)?;
    if suppressed || baseline_state == Some("absent") {
        return Ok(None);
    }

    let descriptor = descriptor(components, rule_ref.as_ref(), rule_index, rule_id)?;
    let level = match (level, kind) {
        (Some(level), _) => level,
        (None, Some(kind)) if kind != "fail" => "none",
        _ => descriptor.and_then(|d| d.level).unwrap_or("warning"),
    };
    let ref_id = match &rule_ref {
        Some(r) => r.string("id")?,
        None => None,
    };
    let rule = rule_id
        .or(ref_id)
        .map(str::to_string)
        .or_else(|| descriptor.and_then(|d| d.id.clone()));
    let key = serde_json::to_string(&json!([
        rule,
        location.path,
        fingerprints,
        partial,
        location.snippet.as_deref().map(str::trim)
    ]))
    .unwrap_or_default();
    Ok(Some(Finding {
        level,
        rule,
        path: location.path,
        line: location.line,
        column: location.column,
        baseline_state,
        key,
    }))
}

/// The reporting descriptor a result names, if the log has it.
fn descriptor<'c>(
    components: &'c [Component],
    rule_ref: Option<&Obj<'_>>,
    rule_index: Option<usize>,
    rule_id: Option<&str>,
) -> Result<Option<&'c Descriptor>> {
    let mut component = Some(0);
    let mut index = rule_index;
    let mut id = rule_id.map(str::to_string);
    if let Some(r) = rule_ref {
        if let Some(tool_component) = r.object("toolComponent")? {
            component = match tool_component.index("index")? {
                Some(i) => Some(i + 1),
                None => {
                    let name = tool_component.string("name")?;
                    components
                        .iter()
                        .position(|c| Some(c.name.as_str()) == name)
                }
            };
            index = None;
        }
        index = r.index("index")?.or(index);
        if let Some(rid) = r.string("id")? {
            id = Some(rid.to_string());
        }
    }
    let Some(component) = component.and_then(|c| components.get(c)) else {
        return Ok(None);
    };
    if let Some(i) = index {
        return Ok(component.rules.get(i));
    }
    Ok(id.and_then(|id| {
        component
            .rules
            .iter()
            .find(|d| d.id.as_deref() == Some(id.as_str()))
    }))
}

#[derive(Debug, Default)]
struct Location {
    path: Option<String>,
    line: Option<u64>,
    column: Option<u64>,
    snippet: Option<String>,
}

/// The first location of a result: its path in the repository, if it can be
/// resolved, and its start line, column and snippet.
fn primary_location(
    result: &Obj<'_>,
    bases: Option<&Obj<'_>>,
    artifacts: &[Obj<'_>],
) -> Result<Location> {
    let locations = result.objects("locations")?;
    let Some(first) = locations.first() else {
        return Ok(Location::default());
    };
    let Some(physical) = first.object("physicalLocation")? else {
        return Ok(Location::default());
    };
    let mut location = Location::default();
    if let Some(region) = physical.object("region")? {
        location.line = region.integer("startLine", 1)?.map(|n| n as u64);
        location.column = region.integer("startColumn", 1)?.map(|n| n as u64);
        if let Some(snippet) = region.object("snippet")? {
            location.snippet = snippet.string("text")?.map(str::to_string);
        }
    }
    if let Some(artifact) = physical.object("artifactLocation")? {
        let mut uri = artifact.string("uri")?.map(str::to_string);
        let mut base = artifact.string("uriBaseId")?.map(str::to_string);
        if uri.is_none()
            && let Some(i) = artifact.index("index")?
            && let Some(listed) = artifacts.get(i)
            && let Some(listed) = listed.object("location")?
        {
            uri = listed.string("uri")?.map(str::to_string);
            base = listed.string("uriBaseId")?.map(str::to_string);
        }
        if let Some(uri) = uri {
            location.path = repo_path(&uri, base, bases)?;
        }
    }
    Ok(location)
}

/// A URI as a path relative to the repository root, or None when it is
/// outside it or cannot be resolved. A relative URI is relative to the root,
/// after the relative base URIs it names through `originalUriBaseIds`; an
/// absolute `file:` URI is accepted under an absolute base URI of the run.
fn repo_path(
    uri: &str,
    mut base: Option<String>,
    bases: Option<&Obj<'_>>,
) -> Result<Option<String>> {
    let mut path = uri.to_string();
    if is_absolute(&path) {
        let mut roots = Vec::new();
        if let Some(bases) = bases {
            for key in bases.map.keys() {
                if let Some(b) = bases.object(key)?
                    && let Some(root) = b.string("uri")?
                    && is_absolute(root)
                {
                    roots.push(root.to_string());
                }
            }
        }
        roots.sort_by_key(|r| Reverse(r.len()));
        let Some(rest) = roots.iter().find_map(|r| {
            let root = if r.ends_with('/') {
                r.clone()
            } else {
                format!("{r}/")
            };
            path.strip_prefix(&root).map(str::to_string)
        }) else {
            return Ok(None);
        };
        path = rest;
    } else {
        for _ in 0..MAX_BASE_DEPTH {
            let Some(id) = base.take() else { break };
            let Some(entry) = bases.map(|b| b.object(&id)).transpose()?.flatten() else {
                break;
            };
            let Some(prefix) = entry.string("uri")? else {
                base = entry.string("uriBaseId")?.map(str::to_string);
                continue;
            };
            if is_absolute(prefix) {
                break;
            }
            let prefix = if prefix.ends_with('/') || prefix.is_empty() {
                prefix.to_string()
            } else {
                format!("{prefix}/")
            };
            path = format!("{prefix}{path}");
            base = entry.string("uriBaseId")?.map(str::to_string);
        }
    }
    let Some(decoded) = percent_decode(&path) else {
        return Ok(None);
    };
    let decoded = decoded.trim_start_matches("./").to_string();
    let parts: Vec<&str> = decoded.split('/').collect();
    let clean = !decoded.is_empty()
        && !decoded.contains('\\')
        && parts
            .iter()
            .all(|p| !p.is_empty() && *p != "." && *p != "..");
    Ok(clean.then_some(decoded))
}

/// A URI with a scheme (`file:///...`, `https://...`) or an absolute path.
fn is_absolute(uri: &str) -> bool {
    if uri.starts_with('/') {
        return true;
    }
    match uri.split_once(':') {
        Some((scheme, _)) => {
            !scheme.is_empty()
                && scheme
                    .chars()
                    .next()
                    .is_some_and(|c| c.is_ascii_alphabetic())
                && scheme
                    .chars()
                    .all(|c| c.is_ascii_alphanumeric() || "+-.".contains(c))
                && !scheme.contains('/')
        }
        None => false,
    }
}

/// `%XX` escapes decoded as UTF-8; None if malformed.
fn percent_decode(text: &str) -> Option<String> {
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            let hex = text.get(i + 1..i + 3)?;
            out.push(u8::from_str_radix(hex, 16).ok()?);
            i += 3;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    String::from_utf8(out).ok()
}

/// Compact JSON with object keys sorted, whatever serde_json's map order.
fn write_canonical(value: &Value, out: &mut String) {
    match value {
        Value::Object(map) => {
            out.push('{');
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            for (i, key) in keys.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                out.push_str(&Value::String(key.clone()).to_string());
                out.push(':');
                write_canonical(&map[key], out);
            }
            out.push('}');
        }
        Value::Array(items) => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write_canonical(item, out);
            }
            out.push(']');
        }
        scalar => out.push_str(&scalar.to_string()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const COMMIT: &str = "cc288e909ef19673e9945a2b56233a4ff353cd42";

    fn options() -> Options {
        Options {
            repo: "github.com/acme/api".into(),
            commit: COMMIT.into(),
            source: None,
        }
    }

    /// A log of one run of `driver` with these results and rules.
    fn log(driver: &str, results: Value, rules: Value) -> Vec<u8> {
        let run = json!({"tool": {"driver": {"name": driver, "rules": rules}}, "results": results});
        serde_json::to_vec(&json!({"version": "2.1.0", "runs": [run]})).unwrap()
    }

    fn at(path: &str, line: u64) -> Value {
        json!([{"physicalLocation": {
            "artifactLocation": {"uri": path}, "region": {"startLine": line}}}])
    }

    fn result(rule: &str, path: &str, line: u64) -> Value {
        json!({"ruleId": rule, "message": {"text": "m"}, "locations": at(path, line)})
    }

    fn run(bytes: &[u8], baseline: Option<&[u8]>) -> Normalized {
        normalize(bytes, baseline, &options()).unwrap()
    }

    fn counts(n: &Normalized) -> [u64; 4] {
        LEVELS.map(|l| n.payload["counts"][l].as_u64().unwrap())
    }

    fn anchors(n: &Normalized) -> Vec<(String, Option<u64>)> {
        n.payload["refs"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|r| r["kind"] == "file")
            .map(|r| (r["path"].as_str().unwrap().to_string(), r["line"].as_u64()))
            .collect()
    }

    #[test]
    fn a_result_level_comes_from_itself_its_kind_its_rule_or_warning() {
        let results = json!([
            {"ruleId": "a", "level": "note", "message": {"text": "m"}},
            {"ruleId": "a", "kind": "pass", "message": {"text": "m"}},
            {"ruleId": "a", "message": {"text": "m"}},
            {"ruleIndex": 1, "message": {"text": "m"}},
            {"ruleId": "unknown", "message": {"text": "m"}},
            {"message": {"text": "no rule"}},
        ]);
        let rules = json!([
            {"id": "a", "defaultConfiguration": {"level": "error"}},
            {"id": "b"},
        ]);
        let n = run(&log("Tool", results, rules), None);
        // note; none (kind pass); error (rule a); warning (rule b has no
        // level); warning (unknown rule); warning (no rule).
        assert_eq!(counts(&n), [1, 3, 1, 1]);
    }

    #[test]
    fn rules_of_extensions_are_found_through_the_tool_component() {
        // CodeQL keeps its rules in tool.extensions and omits result.level.
        let run_ = json!({
            "tool": {"driver": {"name": "CodeQL", "semanticVersion": "2.25.0"},
                     "extensions": [{"name": "codeql/python-queries",
                                     "rules": [{"id": "py/x", "defaultConfiguration": {"level": "note"}},
                                               {"id": "py/y", "defaultConfiguration": {"level": "error"}}]}]},
            "results": [
                {"ruleId": "py/y", "rule": {"id": "py/y", "index": 1, "toolComponent": {"index": 0}},
                 "message": {"text": "m"}},
                {"ruleId": "py/x", "rule": {"id": "py/x", "toolComponent": {"name": "codeql/python-queries"}},
                 "message": {"text": "m"}}]});
        let bytes = serde_json::to_vec(&json!({"version": "2.1.0", "runs": [run_]})).unwrap();
        let n = run(&bytes, None);
        assert_eq!(counts(&n), [1, 0, 1, 0]);
        assert_eq!(n.payload["source"], "codeql");
        assert_eq!(
            n.payload["analyzer"],
            json!({"name": "CodeQL", "version": "2.25.0"})
        );
    }

    #[test]
    fn suppressed_and_absent_results_are_not_counted() {
        let base = result("r", "a.py", 1);
        let with = |extra: Value| {
            let mut r = base.clone();
            r.as_object_mut()
                .unwrap()
                .extend(extra.as_object().unwrap().clone());
            r
        };
        let results = json!([
            with(json!({"suppressions": [{"kind": "inSource"}]})),
            with(json!({"suppressions": [{"kind": "external", "status": "accepted"}]})),
            with(json!({"suppressions": [{"kind": "external", "status": "underReview"}]})),
            with(json!({"suppressions": [{"kind": "external", "status": "rejected"}]})),
            with(json!({"suppressions": []})),
            with(json!({"baselineState": "absent"})),
            with(json!({"baselineState": "unchanged"})),
        ]);
        let n = run(&log("Tool", results, json!([])), None);
        assert_eq!(counts(&n), [0, 4, 0, 0]);
        assert_eq!(n.payload["new"], 0);
    }

    #[test]
    fn baseline_state_gives_new_and_wins_over_a_baseline_file() {
        let results = json!([
            {"ruleId": "r", "baselineState": "new", "message": {"text": "m"}, "locations": at("b.py", 9)},
            {"ruleId": "r", "baselineState": "updated", "message": {"text": "m"}, "locations": at("a.py", 1)},
            {"ruleId": "r", "baselineState": "unchanged", "message": {"text": "m"}, "locations": at("a.py", 2)},
        ]);
        let head = log("Tool", results, json!([]));
        let base = log("Tool", json!([]), json!([]));
        let n = run(&head, Some(&base));
        assert_eq!(n.payload["new"], 1);
        assert_eq!(
            n.payload["new_counts"],
            json!({"error": 0, "warning": 1, "note": 0, "none": 0})
        );
        assert_eq!(
            n.notes,
            ["the results carry baselineState: --baseline is not used"]
        );
        // New results are anchored first.
        assert_eq!(anchors(&n)[0], ("b.py".into(), Some(9)));
    }

    #[test]
    fn a_baseline_file_matches_results_whose_lines_moved() {
        let base = log(
            "Tool",
            json!([result("r", "a.py", 10), result("s", "a.py", 20)]),
            json!([]),
        );
        let head = log(
            "Tool",
            json!([
                result("r", "a.py", 14),
                result("s", "a.py", 24),
                result("s", "a.py", 30),
                result("r", "b.py", 1)
            ]),
            json!([]),
        );
        let n = run(&head, Some(&base));
        // The second `s` in a.py (the later line) and `r` in b.py are new.
        assert_eq!(n.payload["new"], 2);
        assert_eq!(n.payload["new_counts"]["warning"], 2);
        assert_eq!(
            anchors(&n)[..2],
            [
                ("a.py".to_string(), Some(30)),
                ("b.py".to_string(), Some(1))
            ]
        );
    }

    #[test]
    fn no_results_means_nothing_is_new() {
        let n = run(&log("Tool", json!([]), json!([])), None);
        assert_eq!(counts(&n), [0, 0, 0, 0]);
        assert_eq!(n.payload["new"], 0);
        assert_eq!(n.payload["top_rules"], json!([]));
    }

    #[test]
    fn a_run_that_did_not_complete_is_recorded_as_failed_without_counts() {
        let no_results = serde_json::to_vec(
            &json!({"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "Tool"}}}]}),
        )
        .unwrap();
        let failed = serde_json::to_vec(&json!({"version": "2.1.0", "runs": [{
            "tool": {"driver": {"name": "Tool"}},
            "invocations": [{"executionSuccessful": false}],
            "results": [result("r", "a.py", 1)]}]}))
        .unwrap();
        for bytes in [no_results, failed] {
            let n = run(&bytes, None);
            assert_eq!(n.payload["result"], "failed");
            assert!(n.payload.get("counts").is_none());
            assert!(n.payload.get("new").is_none());
            assert!(n.payload.get("new_counts").is_none());
            assert_eq!(n.payload["refs"].as_array().unwrap().len(), 1);
            assert_eq!(n.notes.len(), 1);
        }
    }

    #[test]
    fn a_failed_baseline_leaves_new_out() {
        let base = serde_json::to_vec(
            &json!({"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "Tool"}}}]}),
        )
        .unwrap();
        let head = log("Tool", json!([result("r", "a.py", 1)]), json!([]));
        let n = run(&head, Some(&base));
        assert!(n.payload.get("new").is_none());
        assert!(n.payload.get("new_counts").is_none());
        assert!(n.notes[0].starts_with("baseline: runs[0] has no results"));
    }

    #[test]
    fn one_analyzer_per_file_and_per_comparison() {
        let mixed = serde_json::to_vec(&json!({"version": "2.1.0", "runs": [
            {"tool": {"driver": {"name": "Semgrep OSS"}}, "results": []},
            {"tool": {"driver": {"name": "CodeQL"}}, "results": []}]}))
        .unwrap();
        let error = normalize(&mixed, None, &options()).unwrap_err();
        assert!(
            error.to_string().contains("one analyzer per file"),
            "{error}"
        );
        let head = log("Semgrep OSS", json!([]), json!([]));
        let base = log("CodeQL", json!([]), json!([]));
        let error = normalize(&head, Some(&base), &options()).unwrap_err();
        assert!(
            error
                .to_string()
                .contains("compare one analyzer with itself")
        );
        // Two runs of one driver are added up.
        let two = serde_json::to_vec(&json!({"version": "2.1.0", "runs": [
            {"tool": {"driver": {"name": "CodeQL"}}, "results": [result("r", "a.py", 1)]},
            {"tool": {"driver": {"name": "CodeQL"}}, "results": [result("r", "b.py", 1)]}]}))
        .unwrap();
        assert_eq!(counts(&run(&two, None)), [0, 2, 0, 0]);
    }

    #[test]
    fn source_is_the_first_word_of_the_driver_unless_given() {
        assert_eq!(source_of("Semgrep OSS"), "semgrep");
        assert_eq!(source_of("ESLint"), "eslint");
        let mut given = options();
        given.source = Some("semgrep-ce".into());
        let n = normalize(&log("Semgrep OSS", json!([]), json!([])), None, &given).unwrap();
        assert_eq!(n.payload["source"], "semgrep-ce");
        given.source = Some(" x".into());
        assert!(normalize(&log("X", json!([]), json!([])), None, &given).is_err());
    }

    #[test]
    fn top_rules_are_the_most_frequent_ids() {
        let mut results = Vec::new();
        for (i, rule) in ["b", "a", "b", "c", "a", "b"].iter().enumerate() {
            results.push(result(rule, "x.py", i as u64 + 1));
        }
        for i in 0..MAX_TOP_RULES + 2 {
            results.push(result(&format!("z{i:02}"), "x.py", 100));
        }
        let n = run(&log("Tool", Value::Array(results), json!([])), None);
        let top = n.payload["top_rules"].as_array().unwrap();
        assert_eq!(top.len(), MAX_TOP_RULES);
        assert_eq!(top[0], json!({"id": "b", "results": 3}));
        assert_eq!(top[1], json!({"id": "a", "results": 2}));
        assert_eq!(top[2], json!({"id": "c", "results": 1}));
        assert_eq!(top[3], json!({"id": "z00", "results": 1}));
    }

    #[test]
    fn anchors_are_capped_deduplicated_and_ordered_by_level() {
        let mut results = vec![
            json!({"ruleId": "e", "level": "error", "message": {"text": "m"}, "locations": at("z.py", 5)}),
            json!({"ruleId": "n", "level": "note", "message": {"text": "m"}, "locations": at("a.py", 1)}),
            json!({"ruleId": "w", "level": "warning", "message": {"text": "m"}, "locations": at("z.py", 5)}),
        ];
        for line in 0..MAX_ANCHORS as u64 {
            results.push(
                json!({"ruleId": "w", "level": "warning", "message": {"text": "m"},
                                "locations": at("m.py", line + 1)}),
            );
        }
        let n = run(&log("Tool", Value::Array(results), json!([])), None);
        let found = anchors(&n);
        assert_eq!(found.len(), MAX_ANCHORS);
        assert_eq!(found[0], ("z.py".into(), Some(5)));
        assert_eq!(found[1], ("m.py".into(), Some(1)));
        assert!(!found.contains(&("a.py".into(), Some(1))));
        assert_eq!(n.notes.len(), 1);
        assert!(n.notes[0].starts_with("22 result locations"));
    }

    #[test]
    fn paths_are_relative_to_the_repository_root() {
        let loc = |uri: &str, base: Option<&str>| {
            let mut artifact = json!({"uri": uri});
            if let Some(base) = base {
                artifact["uriBaseId"] = json!(base);
            }
            json!({"ruleId": "r", "message": {"text": "m"},
                   "locations": [{"physicalLocation": {"artifactLocation": artifact}}]})
        };
        let run_ = json!({
        "tool": {"driver": {"name": "Tool"}},
        "originalUriBaseIds": {
            "ROOT": {"uri": "file:///home/runner/work/api/api/"},
            "SRC": {"uri": "src/", "uriBaseId": "ROOT"}},
        "artifacts": [{"location": {"uri": "lib/c.py", "uriBaseId": "SRC"}}],
        "results": [
            loc("./a%20b.py", Some("%SRCROOT%")),
            loc("b.py", Some("SRC")),
            loc("file:///home/runner/work/api/api/d/e.py", None),
            loc("file:///elsewhere/f.py", None),
            loc("../outside.py", None),
            loc("https://example.com/g.py", None),
            {"ruleId": "r", "message": {"text": "m"},
             "locations": [{"physicalLocation": {"artifactLocation": {"index": 0}}}]},
        ]});
        let bytes = serde_json::to_vec(&json!({"version": "2.1.0", "runs": [run_]})).unwrap();
        let mut paths: Vec<String> = anchors(&run(&bytes, None))
            .into_iter()
            .map(|a| a.0)
            .collect();
        paths.sort();
        assert_eq!(paths, ["a b.py", "d/e.py", "src/b.py", "src/lib/c.py"]);
    }

    #[test]
    fn output_is_compact_json_with_sorted_keys() {
        let n = run(&log("Tool", json!([]), json!([])), None);
        let text = String::from_utf8(n.to_bytes()).unwrap();
        assert!(text.ends_with("}\n") && !text.contains(": ") && !text.contains("\n{"));
        assert!(text.starts_with(r#"{"analyzer":{"name":"Tool"},"counts":{"error":0,"none":0,"note":0,"warning":0},"kind":"analysis","new":0,"new_counts":{"error":0,"none":0,"note":0,"warning":0},"refs":[{"kind":"commit""#));
    }

    #[test]
    fn a_byte_order_mark_is_accepted() {
        let mut bytes = b"\xef\xbb\xbf".to_vec();
        bytes.extend(log("Tool", json!([]), json!([])));
        assert_eq!(run(&bytes, None).payload["result"], "completed");
    }

    #[test]
    fn repo_and_commit_are_checked() {
        let bytes = log("Tool", json!([]), json!([]));
        for (repo, commit) in [
            ("GitHub.com/acme/api", COMMIT),
            ("https://github.com/acme/api", COMMIT),
            ("github.com/acme/api.git", COMMIT),
            ("github.com/acme/api", "HEAD"),
        ] {
            let options = Options {
                repo: repo.into(),
                commit: commit.into(),
                source: None,
            };
            assert!(
                normalize(&bytes, None, &options).is_err(),
                "{repo} {commit}"
            );
        }
        let upper = Options {
            commit: COMMIT.to_uppercase(),
            ..options()
        };
        let n = normalize(&bytes, None, &upper).unwrap();
        assert_eq!(n.payload["refs"][0]["sha"], COMMIT);
    }
}
