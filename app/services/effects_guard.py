from sqlalchemy.ext.asyncio import AsyncSession

PENDING_KEY = "pending_unit_effects"


def mark_pending_effects(db: AsyncSession) -> None:
    db.info[PENDING_KEY] = True


def has_pending_effects(db: AsyncSession) -> bool:
    return bool(db.info.get(PENDING_KEY))


def clear_pending_effects(db: AsyncSession) -> None:
    db.info.pop(PENDING_KEY, None)
