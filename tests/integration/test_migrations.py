import sqlite3
from pathlib import Path

from alembic import command
from app.cli import alembic_config


def test_populated_database_upgrades_through_followup_status_rewrite(tmp_path: Path) -> None:
    path = tmp_path / "populated.db"
    config = alembic_config(path)
    command.upgrade(config, "f3c5a8d91b72")

    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.executescript(
            """
            INSERT INTO users (
                id, username, display_name, is_active, is_system, account_status,
                created_at, updated_at, version
            ) VALUES (1, 'legacy', 'Legacy User', 1, 0, 'active',
                      '2026-01-09 09:00:00', '2026-01-09 09:00:00', 1);
            INSERT INTO teams (
                id, code, name, is_active, created_at, updated_at, version
            ) VALUES (1, 'LEGACY', 'Legacy Team', 1,
                      '2026-01-09 09:00:00', '2026-01-09 09:00:00', 1);
            INSERT INTO projects (
                id, code, name, start_date, planned_end_date, status, current_health,
                priority, planned_effort_min, planned_capacity_min, planned_team_size,
                planned_test_cases, planned_ui_test_cases, planned_api_test_cases,
                planned_integration_test_cases, planned_automation_candidates,
                baseline_completion_bp, reporting_frequency, created_at, updated_at, version
            ) VALUES (1, 'LEGACY', 'Legacy Project', '2026-01-01', '2026-12-31', 'active',
                      'not_assessed', 'medium', 0, 0, 0, 0, 0, 0, 0, 0, 0, 'weekly',
                      '2026-01-09 09:00:00', '2026-01-09 09:00:00', 1);
            INSERT INTO daily_entries (
                id, user_id, team_id, work_date, job_function, standard_capacity_min,
                leave_min, holiday_min, training_min, meeting_min, admin_min, support_min,
                other_non_project_min, day_status, status, calc_project_min,
                calc_non_project_min, calc_total_recorded_min, calc_available_min,
                calc_productive_min, calc_overtime_min, calc_unaccounted_min,
                assignment_warning, created_at, updated_at, version
            ) VALUES (1, 1, 1, '2026-01-09', 'Automation Engineer', 480,
                      0, 0, 0, 0, 0, 0, 0, 'completed_as_planned', 'draft', 0,
                      0, 0, 0, 0, 0, 0, 0,
                      '2026-01-09 09:00:00', '2026-01-09 09:00:00', 1);
            INSERT INTO project_work_entries (
                id, daily_entry_id, project_id, activity_type_id, title, hours_min,
                status, has_blocker, has_risk, has_dependency, assignment_warning,
                created_at, updated_at, version
            ) VALUES (1, 1, 1, 1, 'Legacy work', 0, 'completed', 0, 0, 0, 0,
                      '2026-01-09 09:00:00', '2026-01-09 09:00:00', 1);
            INSERT INTO test_metric_entries (
                id, work_entry_id, testing_category_id, execution_type,
                planned, designed, reviewed, automation_candidates, automated, executed,
                passed, failed, blocked, skipped, not_run, defects_raised, defects_retested,
                defects_closed, scripts_created, scripts_updated, scripts_executed,
                created_at, updated_at, version
            ) VALUES (
                1, 1, 1, 'mixed', 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0,
                0, 0, 0, 0, '2026-01-09 09:00:00', '2026-01-09 09:00:00', 1
            );
            INSERT INTO failure_follow_ups (
                id, project_id, daily_entry_id, work_entry_id, failure_summary,
                affected_tests, failure_category, root_cause_status, review_status,
                review_owner_id, target_review_date, target_review_time, due_at,
                priority, resolution, created_at, updated_at, version
            ) VALUES (
                1, 1, 1, 1, 'Legacy populated follow-up',
                1, 'product_defect_suspected', 'not_started', 'not_required',
                1, '2026-01-10', '17:00:00', '2026-01-10 17:00:00',
                'medium', NULL, '2026-01-09 09:00:00', '2026-01-09 09:00:00', 1
            );
            """
        )
        connection.commit()
    finally:
        connection.close()

    command.upgrade(config, "head")

    connection = sqlite3.connect(path)
    try:
        row = connection.execute(
            "SELECT review_status, resolution FROM failure_follow_ups WHERE id = 1"
        ).fetchone()
        entry_code = connection.execute(
            "SELECT entry_code FROM daily_entries WHERE id = 1"
        ).fetchone()
        work_code = connection.execute(
            "SELECT work_code FROM project_work_entries WHERE id = 1"
        ).fetchone()
        metric = connection.execute(
            "SELECT execution_type FROM test_metric_entries WHERE id = 1"
        ).fetchone()
        fts_work = connection.execute(
            "SELECT rowid FROM project_work_fts WHERE project_work_fts MATCH ?",
            ('"Legacy work"',),
        ).fetchall()
        fts_entry = connection.execute(
            "SELECT rowid FROM daily_entry_fts WHERE daily_entry_fts MATCH ?",
            ('"DE-000001"',),
        ).fetchall()
    finally:
        connection.close()
    assert row == ("closed", "Not required")
    assert entry_code == ("DE-000001",)
    assert work_code == ("WT-000001",)
    assert metric == ("manual",)
    assert fts_work == [(1,)]
    assert fts_entry == [(1,)]
