//! `agatha-scan sarif` on the recorded Semgrep 1.182.1 fixture
//! (tests/fixtures/sarif/README.md). No test runs Semgrep.

use std::path::{Path, PathBuf};
use std::process::{Command, Output};

const REPO: &str = "github.com/acme/api";
/// The fixture's head commit, as `make.sh` commits it on every machine.
const HEAD: &str = "cc288e909ef19673e9945a2b56233a4ff353cd42";

fn fixture(name: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests/fixtures/sarif/semgrep")
        .join(name)
}

fn sarif(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_agatha-scan"))
        .arg("sarif")
        .args(args)
        .output()
        .unwrap()
}

fn head_with_baseline() -> Output {
    let head = fixture("head.sarif");
    let base = fixture("base.sarif");
    sarif(&[
        "--in",
        head.to_str().unwrap(),
        "--baseline",
        base.to_str().unwrap(),
        "--repo",
        REPO,
        "--commit",
        HEAD,
    ])
}

fn payload(out: &Output) -> serde_json::Value {
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    serde_json::from_slice(&out.stdout).unwrap()
}

#[test]
fn the_semgrep_fixture_becomes_the_golden_payload() {
    // The node's tests read this golden file as the scanner's output.
    let golden = std::fs::read(
        Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/golden/sarif-semgrep.json"),
    )
    .unwrap();
    let out = head_with_baseline();
    assert!(out.status.success());
    assert_eq!(
        String::from_utf8(out.stdout).unwrap(),
        String::from_utf8(golden).unwrap()
    );
}

#[test]
fn two_runs_give_identical_bytes() {
    let first = head_with_baseline();
    let second = head_with_baseline();
    assert!(first.status.success());
    assert_eq!(first.stdout, second.stdout);
}

#[test]
fn levels_come_from_the_rules_and_new_from_the_baseline() {
    let found = payload(&head_with_baseline());
    assert_eq!(found["source"], "semgrep");
    assert_eq!(
        found["counts"],
        serde_json::json!({"error": 1, "warning": 1, "note": 2, "none": 0})
    );
    // eval() and the second md5 are new; the shell call and the first md5
    // were already on the base commit.
    assert_eq!(found["new"], 2);
    let lines: Vec<u64> = found["refs"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|r| r["kind"] == "file")
        .map(|r| r["line"].as_u64().unwrap())
        .collect();
    assert_eq!(lines, [16, 20, 8, 12]);
}

#[test]
fn without_a_baseline_new_is_left_out() {
    let head = fixture("head.sarif");
    let found = payload(&sarif(&[
        "--in",
        head.to_str().unwrap(),
        "--repo",
        REPO,
        "--commit",
        HEAD,
    ]));
    assert!(found.get("new").is_none());
    assert_eq!(found["counts"]["error"], 1);
}

#[test]
fn semgrep_writes_no_baseline_state_even_with_a_baseline_commit() {
    // Semgrep 1.182.1 --baseline-commit drops the old results instead of
    // marking them: `new` cannot come from baselineState for Semgrep.
    let text = std::fs::read_to_string(fixture("head-baseline-commit.sarif")).unwrap();
    assert!(!text.contains("baselineState"));
    let path = fixture("head-baseline-commit.sarif");
    let found = payload(&sarif(&[
        "--in",
        path.to_str().unwrap(),
        "--repo",
        REPO,
        "--commit",
        HEAD,
    ]));
    assert!(found.get("new").is_none());
    assert_eq!(
        found["counts"],
        serde_json::json!({"error": 1, "warning": 0, "note": 1, "none": 0})
    );
}

#[test]
fn garbage_is_rejected_with_the_reason() {
    let dir = tempfile::tempdir().unwrap();
    let cases = [
        ("not-json.sarif", "not json", "is not JSON"),
        (
            "old.sarif",
            r#"{"version": "2.0.0", "runs": []}"#,
            "version is not \"2.1.0\"",
        ),
        (
            "no-driver.sarif",
            r#"{"version": "2.1.0", "runs": [{"tool": {"driver": {}}, "results": []}]}"#,
            "runs[0].tool.driver.name is missing",
        ),
        (
            "bad-level.sarif",
            r#"{"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "X"}},
                "results": [{"message": {"text": "m"}, "level": "fatal"}]}]}"#,
            "runs[0].results[0].level \"fatal\" is not one of",
        ),
    ];
    for (name, text, reason) in cases {
        let path = dir.path().join(name);
        std::fs::write(&path, text).unwrap();
        let out = sarif(&[
            "--in",
            path.to_str().unwrap(),
            "--repo",
            REPO,
            "--commit",
            HEAD,
        ]);
        let stderr = String::from_utf8(out.stderr).unwrap();
        assert_eq!(out.status.code(), Some(1), "{name}");
        assert!(stderr.contains(reason), "{name}: {stderr}");
        assert!(out.stdout.is_empty());
    }
}

#[test]
fn a_short_commit_and_a_missing_file_are_errors() {
    let head = fixture("head.sarif");
    let out = sarif(&[
        "--in",
        head.to_str().unwrap(),
        "--repo",
        REPO,
        "--commit",
        "cc288e9",
    ]);
    assert_eq!(out.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&out.stderr).contains("full commit id"));
    let out = sarif(&[
        "--in",
        "/nonexistent.sarif",
        "--repo",
        REPO,
        "--commit",
        HEAD,
    ]);
    assert_eq!(out.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&out.stderr).contains("cannot read"));
}

#[test]
fn missing_arguments_are_usage_errors() {
    let head = fixture("head.sarif");
    let out = sarif(&["--in", head.to_str().unwrap(), "--repo", REPO]);
    assert_eq!(out.status.code(), Some(2));
}
