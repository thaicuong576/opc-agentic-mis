from pathlib import Path


MIGRATION_ROOT = (
    Path(__file__).resolve().parents[1]
    / "infra"
    / "supabase"
    / "migrations"
)


def test_revision_conversation_migration_is_not_publicly_readable_or_writable() -> None:
    migration = (MIGRATION_ROOT / "005_revision_conversations.sql").read_text(
        encoding="utf-8"
    ).lower()

    assert "using (true)" not in migration
    assert "to authenticated" in migration
    assert "current_access_role()" in migration
    assert "revoke execute on function public.append_confirmed_case_revision" in migration
    assert "from public" in migration


def test_finals_revision_base_migration_never_installs_public_policies() -> None:
    migration = (MIGRATION_ROOT / "004_finals_case_revisions.sql").read_text(
        encoding="utf-8"
    ).lower()

    assert "using (true)" not in migration
    assert "with check (true)" not in migration
    assert "to authenticated" in migration
    assert "current_access_role()" in migration


def test_upgrade_hardening_migration_restricts_rpcs_to_service_role() -> None:
    migration = (MIGRATION_ROOT / "006_finals_security_hardening.sql").read_text(
        encoding="utf-8"
    ).lower()

    assert "drop policy if exists" in migration
    assert "current_access_role()" in migration
    assert "revoke execute" in migration
    assert "from public" in migration
    assert "grant execute" in migration
    assert "to service_role" in migration
    assert "p_candidate_intake_id" in migration
    assert "claim_case_revision_run" in migration
    assert "pg_advisory_xact_lock" in migration
    for table in (
        "case_revisions",
        "case_fact_snapshots",
        "case_fact_deltas",
        "agent_artifacts",
        "decision_reports",
    ):
        assert f"'{table}'" in migration
    assert "table_name || '_append_only_read'" in migration
    assert "table_name || '_append_only_insert'" in migration
