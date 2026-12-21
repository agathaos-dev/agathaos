use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use agatha_scan::{Error, eval, graph, index, install, lock, sarif};
use clap::{Parser, Subcommand};

/// Agatha scanner: code index, rule evaluation and SARIF ingestion.
#[derive(Parser)]
#[command(name = "agatha-scan", disable_version_flag = true)]
struct Cli {
    /// Print the scanner version (crate version and indexer lock hash).
    #[arg(short = 'V', long, action = clap::ArgAction::SetTrue)]
    version: bool,
    #[command(subcommand)]
    command: Option<Command>,
}

#[derive(Subcommand)]
enum Command {
    /// Index a checkout with the pinned SCIP indexers; writes index.scip and index.hash.
    Index {
        /// Root of a git checkout whose HEAD is --commit, with unmodified tracked files.
        #[arg(long)]
        repo: PathBuf,
        /// The commit to index (its id, 7 to 64 hexadecimal digits).
        #[arg(long)]
        commit: String,
        /// Directory for index.scip and index.hash.
        #[arg(long)]
        out: PathBuf,
        /// Cache with the installed indexers [default: $AGATHA_SCAN_CACHE, else ~/.cache/agatha-scan].
        #[arg(long)]
        cache: Option<PathBuf>,
    },
    /// Print the dependency graph of an index as canonical JSON.
    Graph {
        /// Directory with index.scip and index.hash (what `index --out` writes).
        #[arg(long)]
        index: PathBuf,
    },
    /// Evaluate the structural rules on head; print the violations it introduces relative to base.
    Eval {
        /// Directory with one index directory per commit, named by its full id (`index --out DIR/<commit>`).
        #[arg(long)]
        index: PathBuf,
        /// JSON object from rule version to rule (what agatha_core.rules.rules_in_force returns).
        #[arg(long)]
        rules: PathBuf,
        /// Base commit (full id). Without it, every violation at head counts.
        #[arg(long)]
        base: Option<String>,
        /// Head commit (full id).
        #[arg(long)]
        head: String,
        /// Repository of the anchors: host/path, lowercase (github.com/org/api).
        #[arg(long)]
        repo: String,
    },
    /// Normalize a SARIF 2.1.0 log into the data of an `analysis` evidence (JSON on stdout).
    Sarif {
        /// The SARIF 2.1.0 log.
        #[arg(long = "in", value_name = "FILE")]
        input: PathBuf,
        /// The analyzed repository: host/owner/name, lowercase.
        #[arg(long)]
        repo: String,
        /// The analyzed commit (its full id).
        #[arg(long)]
        commit: String,
        /// SARIF of the same analyzer on the baseline (the base commit), for `new`
        /// when the results carry no baselineState.
        #[arg(long, value_name = "FILE")]
        baseline: Option<PathBuf>,
        /// `source` of the evidence [default: first word of tool.driver.name, lowercased].
        #[arg(long)]
        source: Option<String>,
    },
    /// The pinned indexers (scanner/indexers.lock).
    Indexers {
        #[command(subcommand)]
        command: Indexers,
    },
}

#[derive(Subcommand)]
enum Indexers {
    /// Install the pinned indexers into the cache with `npm ci` (needs the npm registry).
    Install {
        /// Cache directory [default: $AGATHA_SCAN_CACHE, else ~/.cache/agatha-scan].
        #[arg(long)]
        cache: Option<PathBuf>,
    },
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    if cli.version {
        println!("agatha-scan {}", lock::scanner_version());
        return ExitCode::SUCCESS;
    }
    let result = match cli.command {
        Some(Command::Index {
            repo,
            commit,
            out,
            cache,
        }) => index::run(&index::Options {
            repo,
            commit,
            out,
            cache,
        })
        .map(|indexed| {
            for note in &indexed.notes {
                eprintln!("agatha-scan: note: {note}");
            }
            eprintln!(
                "agatha-scan: indexed {} documents of {} ({})",
                indexed.documents,
                indexed.commit,
                if indexed.indexers.is_empty() {
                    "no indexer".to_string()
                } else {
                    indexed.indexers.join(", ")
                }
            );
            println!("{}", indexed.hash);
        }),
        Some(Command::Graph { index }) => graph::run(&index).map(|line| print!("{line}")),
        Some(Command::Eval {
            index,
            rules,
            base,
            head,
            repo,
        }) => eval::run(&eval::Options {
            index,
            rules,
            base,
            head,
            repo,
        })
        .map(|evaluation| {
            for note in &evaluation.notes {
                eprintln!("agatha-scan: note: {note}");
            }
            print!("{}", evaluation.output);
        }),
        Some(Command::Sarif {
            input,
            repo,
            commit,
            baseline,
            source,
        }) => normalize_sarif(
            &input,
            baseline.as_deref(),
            &sarif::Options {
                repo,
                commit,
                source,
            },
        ),
        Some(Command::Indexers {
            command: Indexers::Install { cache },
        }) => install::cache_dir(cache.as_deref())
            .and_then(|cache| install::install(&cache))
            .map(|outcome| match outcome {
                install::Outcome::AlreadyInstalled(dir) => {
                    eprintln!(
                        "agatha-scan: indexers already installed in {}",
                        dir.display()
                    )
                }
                install::Outcome::Installed(dir) => {
                    eprintln!("agatha-scan: indexers installed in {}", dir.display())
                }
            }),
        None => {
            use clap::CommandFactory;
            let _ = Cli::command().print_help();
            return ExitCode::from(2);
        }
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("agatha-scan: error: {error}");
            ExitCode::FAILURE
        }
    }
}

fn normalize_sarif(
    input: &Path,
    baseline: Option<&Path>,
    options: &sarif::Options,
) -> agatha_scan::Result<()> {
    let read = |path: &Path| {
        std::fs::read(path).map_err(|e| Error::new(format!("cannot read {}: {e}", path.display())))
    };
    let sarif_bytes = read(input)?;
    let baseline_bytes = baseline.map(read).transpose()?;
    let normalized = sarif::normalize(&sarif_bytes, baseline_bytes.as_deref(), options)?;
    for note in &normalized.notes {
        eprintln!("agatha-scan: note: {note}");
    }
    std::io::stdout()
        .write_all(&normalized.to_bytes())
        .map_err(|e| Error::new(format!("cannot write the payload: {e}")))
}
