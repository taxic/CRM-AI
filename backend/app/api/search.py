"""Search endpoints.

    GET  /api/search?q=...&types=task&types=memory&limit=20   search everything
    GET  /api/search/status     embedding model, how much is indexed, what is waiting
    POST /api/search/reindex    embed every new or changed record now

Search always works: without an embedding model, or when Ollama is down, it
falls back to keyword matching and says so in `notice`.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.entities import SessionDep
from app.core.errors import ServiceUnavailableError
from app.llm.base import ModelProviderError
from app.models.enums import EntityType
from app.schemas.memory import IndexStatus, ReindexResult, SearchQuery, SearchResponse
from app.services.search import SearchEngine, provider_problem

router = APIRouter(prefix="/api/search", tags=["search"])


def get_engine(request: Request) -> SearchEngine:
    return SearchEngine(request.app.state.model_provider, request.app.state.settings)


EngineDep = Annotated[SearchEngine, Depends(get_engine)]


@router.get("", response_model=SearchResponse)
async def search(
    session: SessionDep,
    engine: EngineDep,
    q: Annotated[str, Query(min_length=1, max_length=500)],
    types: Annotated[list[EntityType] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SearchResponse:
    query = SearchQuery(q=q, types=types, limit=limit)
    result = await engine.search(session, query.q, types=query.types, limit=query.limit)
    await session.commit()  # keep the vectors indexed on the way
    return result


@router.get("/status", response_model=IndexStatus)
async def index_status(session: SessionDep, engine: EngineDep) -> IndexStatus:
    return await engine.status(session)


@router.post("/reindex", response_model=ReindexResult)
async def reindex(session: SessionDep, engine: EngineDep) -> ReindexResult:
    model = engine.model
    if not model:
        raise ServiceUnavailableError(
            "No embedding model is configured. Install one (e.g. `ollama pull "
            "nomic-embed-text`) and set MODEL_EMBEDDING.",
            code="embedding_not_configured",
        )
    embedded = unchanged = 0
    step = engine.settings.search_embed_batch * 4
    while True:
        try:
            done = await engine.sync(session, step)
        except ModelProviderError as exc:
            await session.commit()  # keep what was indexed before the failure
            raise ServiceUnavailableError(
                f"Reindexing stopped: {provider_problem(exc, model)}.",
                code="embedding_unavailable",
            ) from exc
        await session.commit()
        embedded += done.embedded
        unchanged += done.unchanged
        if done.embedded + done.unchanged < step:
            break
    return ReindexResult(
        embedding_model=model,
        embedded=embedded,
        unchanged=unchanged,
        pending=await engine.pending(session),
    )
