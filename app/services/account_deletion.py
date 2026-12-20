from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.group import Group, GroupComment, GroupMembership
from app.models.personal import PersonalEntry
from app.models.search_event import SearchEvent
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services import locks
from app.services.group_status import lock_groups_sync, recompute_locked_groups_sync
from app.services.lobby_eviction import remove_user_from_lobbies_sync
from app.services.recommendations import PoolConfig, PoolOptions, sync_pool_config


class AccountDeletionBlockedError(RuntimeError):
    pass


@dataclass(frozen=True)
class AccountDeletion:
    user_id: int
    group_ids: tuple[UUID, ...]
    events: tuple[LobbyChanged, ...]

    @classmethod
    def delete(
        cls,
        session: Session,
        user: User,
        *,
        pool_config: PoolConfig | None = None,
        embedding_model: str | None = None,
        embedding_model_digest: str | None = None,
        pool_options: PoolOptions | None = None,
    ) -> AccountDeletion:
        user_id = user.id
        locks.lock_user_sync(session, user_id)
        group_ids = tuple(
            sorted(session.scalars(select(GroupMembership.group_id).where(GroupMembership.user_id == user_id)))
        )
        lock_groups_sync(session, group_ids)
        for group_id in group_ids:
            remaining = session.scalar(
                select(func.count())
                .select_from(GroupMembership)
                .where(
                    GroupMembership.group_id == group_id,
                    GroupMembership.user_id != user.id,
                )
            )
            if not remaining:
                group = session.get(Group, group_id)
                name = group.name if group is not None else str(group_id)
                raise AccountDeletionBlockedError(
                    f"Transfer or delete the group {name!r} before deleting its last member."
                )

        config = sync_pool_config(
            pool_config,
            settings=get_settings,
            embedding_model=embedding_model,
            embedding_model_digest=embedding_model_digest,
            pool_options=pool_options,
        )
        user_id = user.id
        events = tuple(
            remove_user_from_lobbies_sync(
                session,
                user_id,
                reason="account_deleted",
                pool_config=config,
            )
        )
        session.execute(delete(PersonalEntry).where(PersonalEntry.user_id == user_id))
        session.execute(delete(GroupComment).where(GroupComment.user_id == user_id))
        session.execute(delete(GroupMembership).where(GroupMembership.user_id == user_id))
        session.execute(delete(SearchEvent).where(SearchEvent.viewer_key == f"member:{user_id}"))
        recompute_locked_groups_sync(session, group_ids)
        session.delete(user)
        session.flush()
        return cls(user_id=user_id, group_ids=group_ids, events=events)
