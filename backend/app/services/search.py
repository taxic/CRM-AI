"""Search across every record: by meaning (pgvector) and by keyword.

How it fits together:

* Each record type has a *document*: a short text built from its fields
  (`document()`), which is what gets embedded and what keyword matches are
  scored against.
* The `embeddings` table is a derived index: one vector per record per
  embedding model (MODEL_EMBEDDING). A record needs (re)indexing when it has
  no vector yet or changed since it was indexed. There is no background job
  yet (that is Phase 6), so each search first indexes up to
  SEARCH_SYNC_LIMIT waiting records, and POST /api/search/reindex does the rest.
* A search runs a keyword match (always) and a meaning match (when an
  embedding model is configured and reachable), and merges the two rankings
  with reciprocal rank fusion. Without an embedding model, or when Ollama is
  down, search quietly falls back to keywords and says so in `notice`.

Vectors from different models are never compared: every query filters on the
model name, so switching models just means reindexing.
"""

import hashlib
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.llm.base import (
    CapabilityNotSupportedError,
    ModelNotFoundError,
    ModelProvider,
    ModelProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.models import ENTITY_MODELS, Embedding, Memory
from app.models.common import utcnow
from app.models.enums import EntityType, MemoryStatus
from app.schemas.memory import (
    IndexCounts,
    IndexStatus,
    SearchHit,
    SearchResponse,
)
from app.services.base import escape_like
from app.services.entities import SERVICES

logger = logging.getLogger(__name__)

RRF_K = 60  # standard reciprocal-rank-fusion constant
CANDIDATES = 40  # per type (keyword) and overall (semantic) before merging
MAX_TERMS = 8
SNIPPET_CHARS = 240
DOCUMENT_CHARS = 4000  # well inside the context of common embedding models

STOPWORDS = frozenset(
    """a an and are as at be but by did do does for from had has have how i if in is it
    its me my of on or our so that the their them then there these they this to was we
    were what when where which who why will with you your about any can could should would
    """.split()
)


# --- documents -----------------------------------------------------------------


def _join(*parts: Any) -> str:
    return "\n".join(str(p).strip() for p in parts if p not in (None, "") and str(p).strip())


def document(entity_type: EntityType, obj: Any) -> tuple[str, str]:
    """(title, text) for a record: the title is for display, the text is what
    gets embedded and keyword-scored."""
    match entity_type:
        case EntityType.person:
            role = " at ".join(p for p in (obj.job_title, obj.organization) if p)
            title = obj.name
            text = _join(f"Person: {obj.name}", role, obj.email, obj.notes)
        case EntityType.project:
            title = obj.name
            text = _join(f"Project: {obj.name} ({obj.status.value})", obj.description)
        case EntityType.task:
            title = obj.title
            text = _join(
                f"Task: {obj.title} ({obj.status.value}, {obj.priority.value} priority)",
                obj.description,
            )
        case EntityType.event:
            title = obj.title
            text = _join(
                f"Event: {obj.title} on {obj.starts_at.date().isoformat()}",
                f"Location: {obj.location}" if obj.location else None,
                obj.description,
            )
        case EntityType.commitment:
            outgoing = obj.direction.value == "outgoing"
            who = "The user promised" if outgoing else "Promised to the user"
            title = obj.title
            text = _join(f"Commitment ({who}): {obj.title} ({obj.status.value})", obj.description)
        case EntityType.interaction:
            title = obj.title or f"{obj.kind.value} on {obj.occurred_at.date().isoformat()}"
            text = _join(
                f"{obj.kind.value.capitalize()} on {obj.occurred_at.date().isoformat()}: "
                + (obj.title or ""),
                obj.summary,
            )
        case EntityType.memory:
            title = SERVICES[EntityType.memory].label(obj)
            text = _join(f"Memory ({obj.kind.value}): {obj.content}")
        case _:  # pragma: no cover - every EntityType is handled above
            raise ValueError(entity_type)
    return title, text[:DOCUMENT_CHARS]


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def snippet(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= SNIPPET_CHARS else flat[: SNIPPET_CHARS - 3] + "..."


def terms(query: str) -> list[str]:
    words = [w for w in re.findall(r"\w+", query.lower()) if w not in STOPWORDS]
    words = [w for w in words if len(w) > 1 or w.isdigit()]
    unique = list(dict.fromkeys(words))[:MAX_TERMS]
    return unique or ([query.strip().lower()] if query.strip() else [])


def provider_problem(exc: ModelProviderError, model: str) -> str:
    if isinstance(exc, ModelNotFoundError):
        return f"embedding model '{model}' is not installed (run: ollama pull {model})"
    if isinstance(exc, CapabilityNotSupportedError):
        return f"'{model}' cannot make embeddings; set MODEL_EMBEDDING to an embedding model"
    if isinstance(exc, ProviderTimeoutError):
        return "Ollama took too long to make embeddings"
    if isinstance(exc, ProviderUnavailableError):
        return "cannot reach Ollama"
    return f"embedding failed ({exc})"


def _visible(entity_type: EntityType):
    """Extra filter so archived memories never come back from search."""
    if entity_type == EntityType.memory:
        return [Memory.status == MemoryStatus.active]
    return []


@dataclass
class SyncResult:
    embedded: int = 0
    unchanged: int = 0


class SearchEngine:
    def __init__(self, provider: ModelProvider, settings: Settings):
        self.provider = provider
        self.settings = settings

    @property
    def model(self) -> str | None:
        return self.settings.model_embedding

    # --- indexing -----------------------------------------------------------

    def _stale(self, entity_type: EntityType, model: str):
        """(select of (record, its embedding or None) needing indexing)."""
        record = ENTITY_MODELS[entity_type]
        return (
            select(record, Embedding)
            .outerjoin(
                Embedding,
                and_(
                    Embedding.entity_type == entity_type.value,
                    Embedding.entity_id == record.id,
                    Embedding.model == model,
                ),
            )
            .where(or_(Embedding.id.is_(None), record.updated_at > Embedding.indexed_at))
        )

    async def pending(self, session: AsyncSession) -> int:
        if not self.model:
            return 0
        total = 0
        for entity_type in ENTITY_MODELS:
            stmt = self._stale(entity_type, self.model)
            total += (
                await session.execute(select(func.count()).select_from(stmt.subquery()))
            ).scalar_one()
        return total

    async def sync(self, session: AsyncSession, limit: int) -> SyncResult:
        """Embed up to `limit` records that are new or changed. Raises
        ModelProviderError when the model cannot be used."""
        result = SyncResult()
        model = self.model
        if not model or limit <= 0:
            return result
        todo: list[tuple[EntityType, Any, Embedding | None, str]] = []
        for entity_type, record in ENTITY_MODELS.items():
            if len(todo) >= limit:
                break
            rows = await session.execute(
                self._stale(entity_type, model)
                .order_by(record.updated_at.desc(), record.id)
                .limit(limit - len(todo))
            )
            for obj, existing in rows:
                _, text = document(entity_type, obj)
                todo.append((entity_type, obj, existing, text))

        now = utcnow()
        to_embed = []
        for item in todo:
            _, _, existing, text = item
            if existing is not None and existing.content_hash == content_hash(text):
                existing.indexed_at = now  # touched but the text did not change
                result.unchanged += 1
            else:
                to_embed.append(item)

        batch = self.settings.search_embed_batch
        for start in range(0, len(to_embed), batch):
            chunk = to_embed[start : start + batch]
            vectors = await self.provider.embed(model, [t[3] for t in chunk])
            for (entity_type, obj, existing, text), vector in zip(chunk, vectors, strict=True):
                if existing is None:
                    session.add(
                        Embedding(
                            entity_type=entity_type.value,
                            entity_id=obj.id,
                            model=model,
                            content_hash=content_hash(text),
                            embedding=vector,
                            indexed_at=now,
                        )
                    )
                else:
                    existing.embedding = vector
                    existing.content_hash = content_hash(text)
                    existing.indexed_at = now
                result.embedded += 1
            await session.flush()
        return result

    async def status(self, session: AsyncSession) -> IndexStatus:
        counts = []
        for entity_type, record in ENTITY_MODELS.items():
            records = (
                await session.execute(select(func.count(record.id)).where(*_visible(entity_type)))
            ).scalar_one()
            indexed = 0
            if self.model:
                indexed = (
                    await session.execute(
                        select(func.count(Embedding.id)).where(
                            Embedding.entity_type == entity_type.value,
                            Embedding.model == self.model,
                        )
                    )
                ).scalar_one()
            counts.append(IndexCounts(entity_type=entity_type, records=records, indexed=indexed))
        notice = None
        available = False
        if not self.model:
            notice = "No embedding model configured (MODEL_EMBEDDING): search uses keywords only."
        else:
            try:
                await self.provider.embed(self.model, ["test"])
                available = True
            except ModelProviderError as exc:
                notice = f"Search uses keywords only: {provider_problem(exc, self.model)}."
        return IndexStatus(
            embedding_model=self.model,
            available=available,
            notice=notice,
            pending=await self.pending(session),
            types=counts,
        )

    # --- searching ----------------------------------------------------------

    async def search(
        self,
        session: AsyncSession,
        query: str,
        *,
        types: Sequence[EntityType] | None = None,
        limit: int = 20,
        sync: bool = True,
    ) -> SearchResponse:
        wanted = list(types) if types else list(ENTITY_MODELS)
        keyword = await self._keyword(session, query, wanted)
        semantic: list[tuple[EntityType, uuid.UUID, float]] = []
        notice = None
        mode = "keyword"
        if self.model:
            try:
                if sync:
                    await self.sync(session, self.settings.search_sync_limit)
                semantic = await self._semantic(session, query, wanted)
                mode = "hybrid"
            except ModelProviderError as exc:
                problem = provider_problem(exc, self.model)
                logger.warning("Semantic search unavailable: %s", problem)
                notice = f"Showing keyword matches only: {problem}."
        else:
            notice = "Keyword search only: set MODEL_EMBEDDING to search by meaning."

        hits = await self._merge(session, keyword, semantic, limit)
        return SearchResponse(
            query=query, mode=mode, embedding_model=self.model, notice=notice, hits=hits
        )

    async def _keyword(
        self, session: AsyncSession, query: str, types: list[EntityType]
    ) -> list[tuple[EntityType, Any, float]]:
        words = terms(query)
        if not words:
            return []
        found: list[tuple[EntityType, Any, float]] = []
        for entity_type in types:
            service = SERVICES[entity_type]
            record = ENTITY_MODELS[entity_type]
            columns = [getattr(record, f) for f in service.search_fields]
            clause = or_(*(c.ilike(f"%{escape_like(w)}%") for c in columns for w in words))
            rows = await session.scalars(
                select(record)
                .where(clause, *_visible(entity_type))
                .order_by(record.updated_at.desc())
                .limit(CANDIDATES)
            )
            for obj in rows:
                _, text = document(entity_type, obj)
                lowered = text.lower()
                share = sum(1 for w in words if w in lowered) / len(words)
                if share > 0:
                    found.append((entity_type, obj, share))
        found.sort(key=lambda t: t[2], reverse=True)
        return found[:CANDIDATES]

    async def _semantic(
        self, session: AsyncSession, query: str, types: list[EntityType]
    ) -> list[tuple[EntityType, uuid.UUID, float]]:
        assert self.model
        [vector] = await self.provider.embed(self.model, [query])
        distance = Embedding.embedding.cosine_distance(vector)
        rows = await session.execute(
            select(Embedding.entity_type, Embedding.entity_id, distance)
            .where(
                Embedding.model == self.model,
                Embedding.entity_type.in_([t.value for t in types]),
            )
            .order_by(distance)
            .limit(CANDIDATES)
        )
        minimum = self.settings.search_min_similarity
        return [
            (EntityType(t), ident, 1 - float(d)) for t, ident, d in rows if 1 - float(d) >= minimum
        ]

    async def _merge(
        self,
        session: AsyncSession,
        keyword: list[tuple[EntityType, Any, float]],
        semantic: list[tuple[EntityType, uuid.UUID, float]],
        limit: int,
    ) -> list[SearchHit]:
        objects: dict[tuple[EntityType, uuid.UUID], Any] = {
            (t, obj.id): obj for t, obj, _ in keyword
        }
        missing: dict[EntityType, list[uuid.UUID]] = {}
        for t, ident, _ in semantic:
            if (t, ident) not in objects:
                missing.setdefault(t, []).append(ident)
        for t, ids in missing.items():
            record = ENTITY_MODELS[t]
            for obj in await session.scalars(
                select(record).where(record.id.in_(ids), *_visible(t))
            ):
                objects[(t, obj.id)] = obj

        scores: dict[tuple[EntityType, uuid.UUID], float] = {}
        similarity: dict[tuple[EntityType, uuid.UUID], float] = {}
        matched: dict[tuple[EntityType, uuid.UUID], list] = {}
        for rank, (t, obj, _) in enumerate(keyword):
            key = (t, obj.id)
            scores[key] = scores.get(key, 0) + 1 / (RRF_K + rank + 1)
            matched.setdefault(key, []).append("keyword")
        for rank, (t, ident, sim) in enumerate(semantic):
            key = (t, ident)
            if key not in objects:  # deleted or archived since it was indexed
                continue
            scores[key] = scores.get(key, 0) + 1 / (RRF_K + rank + 1)
            similarity[key] = sim
            matched.setdefault(key, []).insert(0, "semantic")

        hits = []
        for key in sorted(scores, key=lambda k: scores[k], reverse=True)[:limit]:
            t, ident = key
            title, text = document(t, objects[key])
            hits.append(
                SearchHit(
                    entity_type=t,
                    id=ident,
                    title=title,
                    snippet=snippet(text),
                    score=round(scores[key] * 1000, 3),
                    similarity=round(similarity[key], 4) if key in similarity else None,
                    matched_by=matched[key],
                )
            )
        return hits
