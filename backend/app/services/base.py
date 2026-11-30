"""Generic, validated operations on core entities.

This is the only layer that writes entity tables. The API calls it today; the
AI agent (Phase 4) will call the same operations, with `actor=Actor.assistant`,
so every change is validated and audited the same way whoever makes it.

Services add and flush but never commit: the caller owns the transaction, so
several operations can be combined atomically.
"""

import uuid
from collections.abc import Sequence
from typing import Any, ClassVar

from sqlalchemy import Select, delete, func, inspect, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidDataError, NotFoundError
from app.db.base import Base
from app.models import Embedding, EntityLink, Person, Project, Source
from app.models.common import utcnow
from app.models.enums import ActivityAction, Actor, EntityType
from app.schemas.common import InputModel, ListFilters
from app.services import activity

# Reference columns validated before writing, so a bad id is a clear 422
# rather than a database error.
REFERENCE_TARGETS: dict[str, type[Base]] = {
    "source_id": Source,
    "project_id": Project,
    "person_id": Person,
}

# Fields managed by the service itself; never taken from input.
AUDIT_EXCLUDE = {"id", "created_at", "updated_at"}


def escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def column_values(obj: Base) -> dict[str, Any]:
    return {
        attr.key: getattr(obj, attr.key)
        for attr in inspect(obj).mapper.column_attrs
        if attr.key not in AUDIT_EXCLUDE
    }


async def ensure_exists(session: AsyncSession, model: type[Base], ident: uuid.UUID, field: str):
    if await session.get(model, ident) is None:
        raise InvalidDataError(f"{field}: no {model.__tablename__} record with id {ident}")


class EntityService[M: Base]:
    entity_type: ClassVar[EntityType]
    model: ClassVar[type[Base]]
    # Attribute used to describe a record in the activity log.
    label_field: ClassVar[str] = "title"
    # Columns searched by the `q` filter.
    search_fields: ClassVar[Sequence[str]] = ("title",)
    # Optional (status_field, done_values, timestamp_field): the timestamp is
    # set when the status enters a done value and cleared when it leaves.
    completion: ClassVar[tuple[str, frozenset, str] | None] = None
    # Input keys handled by `apply_children` instead of being set as columns.
    child_fields: ClassVar[frozenset[str]] = frozenset()

    # --- hooks for subclasses ---------------------------------------------

    def order_by(self) -> Sequence[Any]:
        return (self.model.created_at.desc(),)

    def filter_clauses(self, filters: ListFilters) -> list[Any]:
        return []

    async def apply_children(
        self, session: AsyncSession, obj: M, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Apply child collections; return {field: [old, new]} for the audit log."""
        return {}

    def validate(self, obj: M) -> None:
        """Cross-field rules checked on the final state of a record."""

    def children_snapshot(self, obj: M) -> dict[str, Any]:
        return {}

    # --- operations ---------------------------------------------------------

    def label(self, obj: M) -> str:
        return str(getattr(obj, self.label_field, None) or obj.id)

    async def get(self, session: AsyncSession, ident: uuid.UUID) -> M:
        obj = await session.get(self.model, ident)
        if obj is None:
            raise NotFoundError(f"{self.entity_type.value} {ident} not found")
        return obj

    async def list(self, session: AsyncSession, filters: ListFilters) -> tuple[list[M], int]:
        clauses = self.filter_clauses(filters)
        if filters.q:
            pattern = f"%{escape_like(filters.q)}%"
            clauses.append(
                or_(*(getattr(self.model, f).ilike(pattern) for f in self.search_fields))
            )
        stmt: Select = select(self.model).where(*clauses)
        total = (
            await session.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        rows = await session.scalars(
            stmt.order_by(*self.order_by(), self.model.id)
            .limit(filters.limit)
            .offset(filters.offset)
        )
        return list(rows), total

    async def create(self, session: AsyncSession, data: InputModel, actor: Actor) -> M:
        values = data.model_dump(exclude=self.child_fields)
        children = data.model_dump(include=self.child_fields) if self.child_fields else {}
        await self._check_references(session, values)
        # Child collections start as real empty lists, so reading them after
        # the flush never triggers a lazy load (which async sessions forbid).
        obj = self.model(**values, **{k: [] for k in self.child_fields}, origin=actor)
        self._apply_completion(obj, previous_status=None)
        self.validate(obj)
        # Children first: their validation queries would otherwise autoflush
        # the new row, and its collections would then need an (async) load.
        await self.apply_children(session, obj, children)
        session.add(obj)
        await session.flush()
        activity.record(
            session,
            actor=actor,
            action=ActivityAction.created,
            entity_type=self.entity_type.value,
            entity_id=obj.id,
            summary=f"Created {self.entity_type.value} '{self.label(obj)}'",
            changes={**column_values(obj), **self.children_snapshot(obj)},
        )
        return obj

    async def update(
        self, session: AsyncSession, ident: uuid.UUID, data: InputModel, actor: Actor
    ) -> M:
        obj = await self.get(session, ident)
        values = data.model_dump(exclude_unset=True, exclude=self.child_fields)
        children = self._children(data)
        await self._check_references(session, values)

        before = column_values(obj)
        previous_status = before.get(self.completion[0]) if self.completion else None
        for key, value in values.items():
            setattr(obj, key, value)
        self._apply_completion(obj, previous_status=previous_status)
        self.validate(obj)
        changes = {
            key: [before[key], new]
            for key, new in column_values(obj).items()
            if before.get(key) != new
        }
        changes.update(await self.apply_children(session, obj, children))
        if not changes:
            return obj  # nothing changed: no write, no audit entry
        obj.updated_at = utcnow()
        await session.flush()
        activity.record(
            session,
            actor=actor,
            action=ActivityAction.updated,
            entity_type=self.entity_type.value,
            entity_id=obj.id,
            summary=f"Updated {self.entity_type.value} '{self.label(obj)}': "
            + ", ".join(sorted(changes)),
            changes=changes,
        )
        return obj

    async def delete(self, session: AsyncSession, ident: uuid.UUID, actor: Actor) -> None:
        obj = await self.get(session, ident)
        snapshot = {**column_values(obj), **self.children_snapshot(obj)}
        label = self.label(obj)
        removed_links = await delete_links_for(session, self.entity_type, ident)
        # The search index is derived data: drop the record's vectors with it.
        await session.execute(
            delete(Embedding).where(
                Embedding.entity_type == self.entity_type.value, Embedding.entity_id == ident
            )
        )
        await session.delete(obj)
        await session.flush()
        activity.record(
            session,
            actor=actor,
            action=ActivityAction.deleted,
            entity_type=self.entity_type.value,
            entity_id=ident,
            summary=f"Deleted {self.entity_type.value} '{label}'",
            changes={**snapshot, "removed_links": removed_links},
        )

    # --- internals ----------------------------------------------------------

    def _children(self, data: InputModel) -> dict[str, Any]:
        """For updates: the child collections that were sent, with each item
        fully populated (nested defaults included, unlike exclude_unset)."""
        sent = self.child_fields & data.model_fields_set
        if not sent:
            return {}
        return data.model_dump(include=sent)

    async def _check_references(self, session: AsyncSession, values: dict[str, Any]) -> None:
        for field, target in REFERENCE_TARGETS.items():
            ident = values.get(field)
            if ident is not None and hasattr(self.model, field):
                await ensure_exists(session, target, ident, field)

    def _apply_completion(self, obj: M, previous_status: Any) -> None:
        if not self.completion:
            return
        status_field, done_values, stamp_field = self.completion
        status = getattr(obj, status_field)
        if status in done_values and previous_status not in done_values:
            setattr(obj, stamp_field, utcnow())
        elif status not in done_values:
            setattr(obj, stamp_field, None)


async def delete_links_for(
    session: AsyncSession, entity_type: EntityType, ident: uuid.UUID
) -> list[dict[str, Any]]:
    """Remove every link touching an entity. Returns what was removed, for the audit log."""
    links = (
        await session.scalars(
            select(EntityLink).where(
                or_(
                    (EntityLink.from_type == entity_type) & (EntityLink.from_id == ident),
                    (EntityLink.to_type == entity_type) & (EntityLink.to_id == ident),
                )
            )
        )
    ).all()
    removed = []
    for link in links:
        removed.append(
            {
                "id": link.id,
                "from": f"{link.from_type.value}:{link.from_id}",
                "relation": link.relation,
                "to": f"{link.to_type.value}:{link.to_id}",
            }
        )
        await session.delete(link)
    return removed
