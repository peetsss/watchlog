from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]

MOVIE_NIGHT_SOURCE_BACKFILL_SQL = """
UPDATE group_movies AS gm
SET source = 'movie_night'
WHERE gm.source = 'member'
  AND EXISTS (
    SELECT 1
    FROM lobbies AS l
    LEFT JOIN lobby_participants AS host ON host.id = l.host_participant_id
    WHERE l.group_id = gm.group_id
      AND l.winner_movie_ids @> jsonb_build_array(gm.movie_id)
      AND l.type = 'group'
      AND l.status = 'finished'
      AND l.finished_at IS NOT NULL
      AND gm.added_at >= l.finished_at - interval '10 seconds'
      AND gm.added_at <= l.finished_at + interval '1 minute'
      AND host.user_id IS NOT DISTINCT FROM gm.suggested_by_id
  )
"""


def load_migration(revision: str) -> ModuleType:
    path = ROOT / "alembic" / "versions" / f"{revision}.py"
    spec = spec_from_file_location(f"tests_migration_{revision}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load migration {revision}")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
