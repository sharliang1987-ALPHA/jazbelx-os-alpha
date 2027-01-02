use alpha_isolation_runtime::{collect_preflight, collect_preflight_with_userns_probe};
use std::io::{self, Write};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Some(exit_code) = alpha_isolation_runtime::userns_probe::run_internal_child(&args) {
        std::process::exit(exit_code);
    }
    if args.len() == 1 && args[0] == "serve-stdio" {
        let stdin = io::stdin();
        let stdout = io::stdout();
        let mut reader = stdin.lock();
        let mut writer = stdout.lock();
        if alpha_isolation_runtime::transport::serve_one(&mut reader, &mut writer).is_err() {
            std::process::exit(2);
        }
        let _ = writer.flush();
        return;
    }
    if args.len() == 1 && args[0] == "hardware-capabilities" {
        let report = alpha_isolation_runtime::hardware_capabilities::HardwareTrustCapabilityReport::collect();
        println!("{}", report.to_json());
        return;
    }
    if args.len() == 1 && args[0] == "discover-tpm" {
        let report = alpha_isolation_runtime::hardware_discovery::discover_tpm();
        println!("{}", report.to_json());
        // Discovery is inventory only; it never authorizes execution.
        return;
    }
    if args.len() == 1 && args[0] == "probe-userns" {
        let probe = alpha_isolation_runtime::userns_probe::probe_user_namespace();
        println!("{}", probe.to_json());
        std::process::exit(if probe.verified() { 0 } else { 2 });
    }

    let report = if args.len() == 1 && args[0] == "preflight-active-userns" {
        collect_preflight_with_userns_probe()
    } else {
        collect_preflight()
    };
    let output = report.to_json();
    let mut stdout = io::stdout().lock();
    let _ = writeln!(stdout, "{output}");
    if !report.can_run() {
        std::process::exit(2);
    }
}
