use alpha_isolation_runtime::collect_preflight;
use std::io::{self, Write};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Some(exit_code) = alpha_isolation_runtime::userns_probe::run_internal_child(&args) {
        std::process::exit(exit_code);
    }

    let report = collect_preflight();
    let output = report.to_json();
    let mut stdout = io::stdout().lock();
    let _ = writeln!(stdout, "{output}");
    if !report.can_run() {
        std::process::exit(2);
    }
}
