use serde_json::Value;
use std::process::Command;

#[test]
fn helper_runs_real_user_namespace_probe_and_never_falsely_authorizes() {
    let helper = env!("CARGO_BIN_EXE_alpha-isolation-preflight");
    let output = Command::new(helper)
        .arg("probe-userns")
        .output()
        .expect("the isolation helper binary must launch");

    let report: Value = serde_json::from_slice(&output.stdout)
        .expect("probe CLI must return one JSON result");
    let state = report["state"].as_str().expect("state must be a string");
    let verified = report["verified"].as_bool().expect("verified must be boolean");
    let uid_ok = report["uid_map_verified"].as_bool().expect("UID evidence must be boolean");
    let gid_ok = report["gid_map_verified"].as_bool().expect("GID evidence must be boolean");
    let reaped = report["child_reaped"].as_bool().expect("reap evidence must be boolean");

    assert!(matches!(
        state,
        "available" | "unavailable" | "error" | "timed_out" | "supervisor_failure"
    ));
    if state == "available" {
        assert!(verified && uid_ok && gid_ok && reaped);
        assert_eq!(output.status.code(), Some(0));
    } else {
        assert!(!verified);
        assert_eq!(output.status.code(), Some(2));
        if report["reason_code"] != "root_caller_refused"
            && report["reason_code"] != "current_executable_unavailable"
            && report["reason_code"] != "current_executable_invalid"
            && report["reason_code"] != "current_executable_not_regular"
            && report["reason_code"] != "child_spawn_failed"
        {
            assert!(reaped || state == "supervisor_failure");
        }
    }
}

#[test]
fn active_preflight_reports_userns_but_never_authorizes_execution() {
    let helper = env!("CARGO_BIN_EXE_alpha-isolation-preflight");
    let output = Command::new(helper)
        .arg("preflight-active-userns")
        .output()
        .expect("the isolation helper binary must launch");
    let report: Value = serde_json::from_slice(&output.stdout)
        .expect("active preflight must return one JSON report");
    assert_eq!(report["component"], "alpha-isolation-runtime");
    assert_eq!(report["operation"], "preflight");
    assert_eq!(report["execution_permitted"], false);
    let checks = report["checks"].as_array().expect("checks must be an array");
    assert!(checks.iter().any(|check| check["name"] == "user_namespace_active_probe"));
    assert!(checks.iter().any(|check| check["name"] == "user_namespace_probe_child_reaped"));
    // Other required controls remain Unknown, so this diagnostic can never unlock builds.
    assert!(checks.iter().any(|check| check["state"] == "unknown"));
    assert_eq!(output.status.code(), Some(2));
}
