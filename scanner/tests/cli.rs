use std::process::Command;

fn scanner() -> Command {
    Command::new(env!("CARGO_BIN_EXE_agatha-scan"))
}

#[test]
fn version_flag_prints_name_and_scanner_version() {
    let out = scanner().arg("--version").output().unwrap();
    assert!(out.status.success());
    assert_eq!(
        String::from_utf8(out.stdout).unwrap(),
        format!("agatha-scan {}\n", agatha_scan::lock::scanner_version())
    );
}

#[test]
fn scanner_version_is_the_crate_version_plus_the_lock_hash() {
    assert_eq!(
        agatha_scan::lock::scanner_version(),
        format!(
            "{}+lock.{}",
            env!("CARGO_PKG_VERSION"),
            agatha_scan::lock::hash()
        )
    );
}

#[test]
fn unknown_command_fails() {
    let out = scanner().arg("frobnicate").output().unwrap();
    assert_eq!(out.status.code(), Some(2));
}

#[test]
fn no_command_fails() {
    let out = scanner().output().unwrap();
    assert_eq!(out.status.code(), Some(2));
}

#[test]
fn graph_refuses_an_index_with_a_path_not_in_nfc() {
    // Decision 0104: the error names the file; the path is never normalized.
    use agatha_scan::normalize;
    use scip::types::{Document, Index};
    let mut document = Document::new();
    document.relative_path = "src/cafe\u{301}.py".to_string();
    let mut index = Index::new();
    index.documents = vec![document];
    let bytes = normalize::encode(&index).unwrap();
    let dir = tempfile::tempdir().unwrap();
    std::fs::write(dir.path().join("index.scip"), &bytes).unwrap();
    std::fs::write(
        dir.path().join("index.hash"),
        normalize::index_hash(&bytes) + "\n",
    )
    .unwrap();
    let out = scanner()
        .args(["graph", "--index"])
        .arg(dir.path())
        .output()
        .unwrap();
    assert!(!out.status.success());
    let stderr = String::from_utf8(out.stderr).unwrap();
    assert!(stderr.contains("the file \"src/cafe"), "{stderr}");
    assert!(stderr.contains("not in Unicode NFC"), "{stderr}");
}
