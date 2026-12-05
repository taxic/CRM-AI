"""LangGraph checkpoints stored in the app's own database, in the caller's session.

Why not LangGraph's PostgreSQL saver: that one opens its own psycopg
connections, so a checkpoint could be committed while the request that made
it (the conversation, the approvals it proposed) is rolled back, or the other
way round. Writing through the request's SQLAlchemy session keeps the graph
state and the data it talks about in one transaction.

Only what the assistant needs is implemented: the latest (or a given)
checkpoint of a thread, saving checkpoints and pending writes, listing and
deleting a thread. Checkpoints are stored whole (channel values included);
assistant state is small, and paused runs are few.

The graph must be run with durability="exit" or "sync", so the saver is never
used concurrently with the nodes, which share the same session.
"""

from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_serializable_checkpoint_metadata,
)
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentCheckpoint, AgentCheckpointWrite


class SessionCheckpointSaver(BaseCheckpointSaver[int]):
    def __init__(self, session: AsyncSession):
        super().__init__()
        self.session = session

    # --- reading -------------------------------------------------------------

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        conf = config["configurable"]
        thread_id = str(conf["thread_id"])
        ns = conf.get("checkpoint_ns", "")
        stmt = select(AgentCheckpoint).where(
            AgentCheckpoint.thread_id == thread_id, AgentCheckpoint.checkpoint_ns == ns
        )
        if checkpoint_id := get_checkpoint_id(config):
            stmt = stmt.where(AgentCheckpoint.checkpoint_id == checkpoint_id)
        else:
            stmt = stmt.order_by(AgentCheckpoint.checkpoint_id.desc()).limit(1)
        row = await self.session.scalar(stmt)
        if row is None:
            return None
        return await self._tuple(row)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        stmt = select(AgentCheckpoint).order_by(AgentCheckpoint.checkpoint_id.desc())
        if config is not None:
            conf = config["configurable"]
            stmt = stmt.where(AgentCheckpoint.thread_id == str(conf["thread_id"]))
            if "checkpoint_ns" in conf:
                stmt = stmt.where(AgentCheckpoint.checkpoint_ns == conf["checkpoint_ns"])
        if before is not None and (before_id := get_checkpoint_id(before)):
            stmt = stmt.where(AgentCheckpoint.checkpoint_id < before_id)
        rows = list(await self.session.scalars(stmt))
        count = 0
        for row in rows:
            item = await self._tuple(row)
            if filter and not all(item.metadata.get(k) == v for k, v in filter.items()):
                continue
            yield item
            count += 1
            if limit is not None and count >= limit:
                return

    async def _tuple(self, row: AgentCheckpoint) -> CheckpointTuple:
        writes = list(
            await self.session.scalars(
                select(AgentCheckpointWrite)
                .where(
                    AgentCheckpointWrite.thread_id == row.thread_id,
                    AgentCheckpointWrite.checkpoint_ns == row.checkpoint_ns,
                    AgentCheckpointWrite.checkpoint_id == row.checkpoint_id,
                )
                .order_by(AgentCheckpointWrite.task_id, AgentCheckpointWrite.idx)
            )
        )
        configurable = {
            "thread_id": row.thread_id,
            "checkpoint_ns": row.checkpoint_ns,
            "checkpoint_id": row.checkpoint_id,
        }
        return CheckpointTuple(
            config={"configurable": configurable},
            checkpoint=self.serde.loads_typed((row.type, row.checkpoint)),
            metadata=self.serde.loads_typed((row.meta_type, row.meta)),
            parent_config=(
                {"configurable": {**configurable, "checkpoint_id": row.parent_id}}
                if row.parent_id
                else None
            ),
            pending_writes=[
                (w.task_id, w.channel, self.serde.loads_typed((w.type, w.value))) for w in writes
            ],
        )

    # --- writing -------------------------------------------------------------

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        conf = config["configurable"]
        thread_id = str(conf["thread_id"])
        ns = conf.get("checkpoint_ns", "")
        type_, blob = self.serde.dumps_typed(checkpoint)
        meta_type, meta = self.serde.dumps_typed(
            get_serializable_checkpoint_metadata(config, metadata)
        )
        values = {
            "thread_id": thread_id,
            "checkpoint_ns": ns,
            "checkpoint_id": checkpoint["id"],
            "parent_id": conf.get("checkpoint_id"),
            "type": type_,
            "checkpoint": blob,
            "meta_type": meta_type,
            "meta": meta,
        }
        stmt = insert(AgentCheckpoint).values(**values)
        await self.session.execute(
            stmt.on_conflict_do_update(
                index_elements=["thread_id", "checkpoint_ns", "checkpoint_id"],
                set_={k: stmt.excluded[k] for k in ("type", "checkpoint", "meta_type", "meta")},
            )
        )
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        conf = config["configurable"]
        for idx, (channel, value) in enumerate(writes):
            type_, blob = self.serde.dumps_typed(value)
            index = WRITES_IDX_MAP.get(channel, idx)
            stmt = insert(AgentCheckpointWrite).values(
                thread_id=str(conf["thread_id"]),
                checkpoint_ns=conf.get("checkpoint_ns", ""),
                checkpoint_id=conf["checkpoint_id"],
                task_id=task_id,
                idx=index,
                channel=channel,
                type=type_,
                value=blob,
                task_path=task_path,
            )
            keys = ["thread_id", "checkpoint_ns", "checkpoint_id", "task_id", "idx"]
            if index >= 0:
                # Regular writes are written once; special ones (errors, interrupts) replace.
                await self.session.execute(stmt.on_conflict_do_nothing(index_elements=keys))
            else:
                await self.session.execute(
                    stmt.on_conflict_do_update(
                        index_elements=keys,
                        set_={k: stmt.excluded[k] for k in ("channel", "type", "value")},
                    )
                )

    async def adelete_thread(self, thread_id: str) -> None:
        for model in (AgentCheckpointWrite, AgentCheckpoint):
            await self.session.execute(delete(model).where(model.thread_id == str(thread_id)))
