"""Migrations match the models and can be rolled back."""

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import TEST_DATABASE_URL, run_alembic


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
    assert "0009_fitness" in run_alembic("current").stdout


@pytest.mark.usefixtures("migrated_db")
def test_fitness_migration_adds_the_starter_lists():
    async def names(table: str) -> set[str]:
        engine = create_async_engine(TEST_DATABASE_URL)
        try:
            async with engine.connect() as conn:
                return set(await conn.scalars(text(f"SELECT name FROM {table}")))
        finally:
            await engine.dispose()

    run_alembic("downgrade", "0008_intelligence")
    run_alembic("upgrade", "head")
    assert {"Weight", "Waist", "Left biceps"} <= asyncio.run(names("body_metrics"))
    assert {"Squat", "Bench press", "Running"} <= asyncio.run(names("exercises"))
