use alpha_isolation_runtime::collect_preflight;
use std::io::{self, Write};

fn main() {
    let report = collect_preflight();
    let output = report.to_json();
    let mut stdout = io::stdout().lock();
    let _ = writeln!(stdout, "{output}");
    if !report.can_run() {
        std::process::exit(2);
    }
}
