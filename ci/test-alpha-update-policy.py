#!/usr/bin/env python3
"""Validate ALPHA's autonomous update source policy without contacting GitHub."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "alpha-layer/config/includes.chroot/etc/alpha/update-sources.json"
data = json.loads(CONFIG.read_text(encoding="utf-8"))

assert data["schema_version"] == 1
assert data["product"] == "ALPHA OS"
assert data["channel"] == "stable"
assert data["enabled"] is True
policy = data["policy"]
for key in (
    "automatic_install", "require_release_tag", "require_verified_signature",
    "require_successful_ci", "require_compatibility_manifest", "stage_before_apply",
    "backup_before_apply", "atomic_activation", "rollback_on_health_check_failure",
    "never_rebuild_iso_for_component_updates", "never_overwrite_user_data",
    "never_restart_without_user_session_policy",
):
    assert policy.get(key) is True, f"Unsafe or missing update policy: {key}"
assert policy["check_interval_hours"] == 6

auth = data["authentication"]
assert auth["provider"] == "github"
assert auth["mode"] == "root_read_token_file"
assert auth["token_file"] == "/etc/alpha/credentials/github-read-token"
assert auth["token_is_not_embedded_in_iso"] is True

expected = {
    "alpha-agent": ("sharliang1987-ALPHA/alpha-agent-lab", "agent"),
    "alpha-os": ("sharliang1987-ALPHA/alpha-os-lab", "os-components"),
    "alpha-platform": ("sharliang1987-ALPHA/jazbelx-os-alpha", "platform-runtime"),
}
repositories = {item["id"]: item for item in data["repositories"]}
assert set(repositories) == set(expected)
for repo_id, (full_name, component) in expected.items():
    item = repositories[repo_id]
    assert item["repository"] == full_name
    assert item["component"] == component
    assert item["release_channel"] == "stable"
    assert item["install_scope"] == "versioned_component_bundle"
    assert item["automatic_install"] is True
    assert item["requires_integration_tests"] is True

contract = data["release_contract"]
assert contract["asset"] == "alpha-update-bundle.tar.gz"
assert contract["manifest"] == "alpha-update-manifest.json"
assert contract["signature"] == "alpha-update-manifest.sig"
assert contract["manifest_digest"] == "sha256"
assert contract["payload_digest"] == "sha256"
assert contract["source_commit"] == "full_40_character_sha"
assert contract["signature_scheme"] == "ed25519"
assert contract["public_key_path"] == "/etc/alpha/update/trusted-release-key.pem"
assert contract["allowed_paths_only"] is True
assert contract["explicit_file_deletions_only"] is True
assert contract["scripts_must_be_declared_and_allowlisted"] is True
assert contract["database_migrations_must_be_versioned_and_reversible"] is True

# No credentials, signing private key, or placeholder secret may be committed.
serialized = CONFIG.read_text(encoding="utf-8").lower()
for forbidden in ("ghp_", "github_pat_", "-----begin private key-----", "private_key"):
    assert forbidden not in serialized, f"Secret material must never be committed: {forbidden}"

print("[PASS] ALPHA autonomous update sources, trust policy, and release contract are valid.")
print("[PASS] All three official repositories are allowlisted; no credentials are embedded.")
# The installed timer must be enabled by the image, not merely shipped as a unit file.
SYSTEMD = ROOT / "alpha-layer/config/includes.chroot/etc/systemd/system"
assert (SYSTEMD / "alpha-update-check.service").is_file()
assert (SYSTEMD / "alpha-update-check.timer").is_file()
assert (SYSTEMD / "timers.target.wants/alpha-update-check.timer").is_symlink()
assert (SYSTEMD / "timers.target.wants/alpha-update-check.timer").readlink().as_posix() == "../alpha-update-check.timer"
packages = (ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot").read_text(encoding="utf-8").splitlines()
assert "python3" in packages
assert "openssl" in packages, "OpenSSL is required for Ed25519 signature verification"

# The timer may be enabled in a clean ISO, but its service must remain dormant
# until both private GitHub read credentials and the trusted release key exist.
service = (SYSTEMD / "alpha-update-check.service").read_text(encoding="utf-8")
assert "ConditionPathIsRegularFile=/etc/alpha/credentials/github-read-token" in service
assert "ConditionPathIsRegularFile=/etc/alpha/update/trusted-release-key.pem" in service

print("[PASS] Update timer is enabled but safely skipped until both trust files are provisioned.")
print("[INFO] Release signing keys, private-repository credential provisioning, and activation/rollback remain pending.")
