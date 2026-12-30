"""Health and fitness: body measurements, exercises and workouts.

Also adds a starter list of metrics and exercises, all of which can be renamed
or hidden in the app.

Revision ID: 0009_fitness
Revises: 0008_intelligence
Create Date: 2026-12-29 21:41:26.978002
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_fitness"
down_revision: str | None = "0008_intelligence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


METRICS = [
    ("Weight", "mass"),
    ("Body fat", "percent"),
    ("Waist", "length"),
    ("Chest", "length"),
    ("Hips", "length"),
    ("Left biceps", "length"),
    ("Right biceps", "length"),
    ("Left thigh", "length"),
    ("Right thigh", "length"),
    ("Left calf", "length"),
    ("Right calf", "length"),
]

EXERCISES = [
    ("Squat", "strength", "legs"),
    ("Leg press", "strength", "legs"),
    ("Lunge", "strength", "legs"),
    ("Leg curl", "strength", "legs"),
    ("Leg extension", "strength", "legs"),
    ("Calf raise", "strength", "legs"),
    ("Hip thrust", "strength", "glutes"),
    ("Deadlift", "strength", "back"),
    ("Romanian deadlift", "strength", "legs"),
    ("Barbell row", "strength", "back"),
    ("Lat pulldown", "strength", "back"),
    ("Pull-up", "strength", "back"),
    ("Bench press", "strength", "chest"),
    ("Dumbbell press", "strength", "chest"),
    ("Push-up", "strength", "chest"),
    ("Overhead press", "strength", "shoulders"),
    ("Lateral raise", "strength", "shoulders"),
    ("Biceps curl", "strength", "arms"),
    ("Triceps extension", "strength", "arms"),
    ("Crunch", "strength", "core"),
    ("Plank", "timed", "core"),
    ("Running", "cardio", None),
    ("Walking", "cardio", None),
    ("Cycling", "cardio", None),
    ("Rowing machine", "cardio", None),
    ("Swimming", "cardio", None),
]


def upgrade() -> None:
    op.create_table(
        "body_metrics",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "dimension",
            sa.Enum(
                "mass",
                "length",
                "percent",
                "other",
                name="dimension",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("unit", sa.String(length=20), nullable=True),
        sa.Column("position", sa.Integer(), server_default="1000", nullable=False),
        sa.Column("archived", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(dimension = 'other') = (unit IS NOT NULL)",
            name=op.f("ck_body_metrics_unit_only_for_other"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_body_metrics")),
    )
    op.create_index(
        "uq_body_metrics_name_lower",
        "body_metrics",
        [sa.literal_column("lower(name)")],
        unique=True,
    )
    op.create_table(
        "exercises",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "strength",
                "cardio",
                "timed",
                name="kind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "muscle_group",
            sa.Enum(
                "legs",
                "glutes",
                "back",
                "chest",
                "shoulders",
                "arms",
                "core",
                "full_body",
                name="muscle_group",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("archived", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_exercises")),
    )
    op.create_index(
        "uq_exercises_name_lower", "exercises", [sa.literal_column("lower(name)")], unique=True
    )
    op.create_table(
        "body_measurements",
        sa.Column("metric_id", sa.Uuid(), nullable=False),
        sa.Column("measured_on", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(precision=10, scale=3), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column(
            "origin",
            sa.Enum(
                "user",
                "assistant",
                "integration",
                "system",
                name="origin",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="user",
            nullable=False,
        ),
        sa.CheckConstraint("value >= 0", name=op.f("ck_body_measurements_value_not_negative")),
        sa.ForeignKeyConstraint(
            ["metric_id"],
            ["body_metrics.id"],
            name=op.f("fk_body_measurements_metric_id_body_metrics"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_body_measurements_source_id_sources"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_body_measurements")),
        sa.UniqueConstraint(
            "metric_id", "measured_on", name=op.f("uq_body_measurements_metric_id_measured_on")
        ),
    )
    op.create_index(
        op.f("ix_body_measurements_source_id"), "body_measurements", ["source_id"], unique=False
    )
    op.create_table(
        "workouts",
        sa.Column("performed_on", sa.Date(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column(
            "origin",
            sa.Enum(
                "user",
                "assistant",
                "integration",
                "system",
                name="origin",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default="user",
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_workouts_source_id_sources"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workouts")),
    )
    op.create_index(op.f("ix_workouts_performed_on"), "workouts", ["performed_on"], unique=False)
    op.create_index(op.f("ix_workouts_source_id"), "workouts", ["source_id"], unique=False)
    op.create_table(
        "workout_sets",
        sa.Column("workout_id", sa.Uuid(), nullable=False),
        sa.Column("exercise_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("reps", sa.Integer(), nullable=True),
        sa.Column("weight_kg", sa.Numeric(precision=8, scale=3), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("distance_m", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("done", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "reps IS NOT NULL OR duration_seconds IS NOT NULL OR distance_m IS NOT NULL",
            name=op.f("ck_workout_sets_measures_something"),
        ),
        sa.ForeignKeyConstraint(
            ["exercise_id"],
            ["exercises.id"],
            name=op.f("fk_workout_sets_exercise_id_exercises"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workout_id"],
            ["workouts.id"],
            name=op.f("fk_workout_sets_workout_id_workouts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workout_sets")),
    )
    op.create_index(
        op.f("ix_workout_sets_exercise_id"), "workout_sets", ["exercise_id"], unique=False
    )
    op.create_index(
        op.f("ix_workout_sets_workout_id_position"),
        "workout_sets",
        ["workout_id", "position"],
        unique=False,
    )
    metrics = sa.table(
        "body_metrics", sa.column("name"), sa.column("dimension"), sa.column("position")
    )
    op.bulk_insert(
        metrics,
        [
            {"name": name, "dimension": dimension, "position": i * 10}
            for i, (name, dimension) in enumerate(METRICS, 1)
        ],
    )
    exercises = sa.table(
        "exercises", sa.column("name"), sa.column("kind"), sa.column("muscle_group")
    )
    op.bulk_insert(
        exercises,
        [{"name": name, "kind": kind, "muscle_group": group} for name, kind, group in EXERCISES],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_workout_sets_workout_id_position"), table_name="workout_sets")
    op.drop_index(op.f("ix_workout_sets_exercise_id"), table_name="workout_sets")
    op.drop_table("workout_sets")
    op.drop_index(op.f("ix_workouts_source_id"), table_name="workouts")
    op.drop_index(op.f("ix_workouts_performed_on"), table_name="workouts")
    op.drop_table("workouts")
    op.drop_index(op.f("ix_body_measurements_source_id"), table_name="body_measurements")
    op.drop_table("body_measurements")
    op.drop_index("uq_exercises_name_lower", table_name="exercises")
    op.drop_table("exercises")
    op.drop_index("uq_body_metrics_name_lower", table_name="body_metrics")
    op.drop_table("body_metrics")
