from dataclasses import dataclass

from app.domain.lobby import engine, rules


@dataclass(frozen=True)
class GameUpdate:
    before: engine.Game
    after: engine.Game
    changed: bool
    finished: bool
    winners: tuple[int, ...]


def prepare_update(
    before: engine.Game,
    after: engine.Game,
    *,
    force: bool = False,
) -> GameUpdate:
    changed = before != after or force
    return GameUpdate(
        before=before,
        after=after,
        changed=changed,
        finished=changed and after.status == rules.FINISHED,
        winners=after.winners if changed and after.status == rules.FINISHED else (),
    )
