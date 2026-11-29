"""Migrations match the models and can be rolled back."""

import pytest

from .conftest import run_alembic


@pytest.mark.usefixtures("migrated_db")
def test_models_match_migrations():
    # Fails if a model changed without a migration.
    result = run_alembic("check")
    assert "No new upgrade operations detected" in result.stdout + result.stderr


@pytest.mark.usefixtures("migrated_db")
def test_downgrade_and_upgrade_round_trip():
    try:
        run_alembic("downgrade", "0001_baseline")
    finally:
        run_alembic("upgrade", "head")
    assert "0004_assistant_conversations" in run_alembic("current").stdout
