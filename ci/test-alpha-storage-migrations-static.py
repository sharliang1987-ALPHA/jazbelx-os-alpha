"""Static guardrails for ALPHA Native Storage schema migrations."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CRATE = ROOT / "alpha-layer/component-sdk/storage"


def test_migration_engine_is_exported():
    source = (CRATE / "src/lib.rs").read_text()
    assert "pub mod migration;" in source
    assert "pub use migration::{MigrationContext, MigrationEngine" in source


def test_schema_marker_and_forward_only_contract_exist():
    source = (CRATE / "src/migration.rs").read_text()
    assert 'b"__alpha/schema_version"' in source
    assert "pub trait SchemaMigration" in source
    assert "migration.to_version() <= migration.from_version()" in source
    assert "UnsupportedDowngrade" in source


def test_migration_data_and_version_share_one_transaction():
    source = (CRATE / "src/migration.rs").read_text()
    assert "migration.apply(&mut tx)" in source
    assert "tx.put(SCHEMA_VERSION_KEY.to_vec()" in source
    assert "tx.commit()?" in source


def test_migration_engine_fails_closed_on_bad_plan_and_metadata():
    source = (CRATE / "src/migration.rs").read_text()
    assert "MigrationError::InvalidPlan" in source
    assert "MigrationError::InvalidSchemaVersion" in source
    assert "duplicate" not in source.lower() or "other.from_version()" in source


def test_migration_tests_cover_rollback_and_resume():
    source = (CRATE / "src/migration.rs").read_text()
    assert "failed_migration_does_not_advance_version" in source
    assert "rerunning_migrations_is_idempotent" in source
    assert "malformed_schema_version_fails_closed" in source
