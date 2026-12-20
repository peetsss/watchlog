from collections.abc import Mapping
from typing import Final

from app.domain.lobby import rules

TASTE_PAYLOAD_KEYS: Final[frozenset[str]] = frozenset({"use_group_taste", "use_member_taste"})


class TasteSwitchError(ValueError):
    pass


def _strict_bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise TasteSwitchError(f"{name} must be a boolean")
    return value


def resolve_taste_switches(
    lobby_type: str,
    use_group_taste: bool | None,
    use_member_taste: bool | None,
) -> tuple[bool, bool]:
    group = None if use_group_taste is None else _strict_bool(use_group_taste, "use_group_taste")
    member = None if use_member_taste is None else _strict_bool(use_member_taste, "use_member_taste")
    if lobby_type == rules.GROUP_LOBBY:
        return (
            True if group is None else group,
            True if member is None else member,
        )
    if group:
        raise TasteSwitchError("Open rooms cannot enable group taste.")
    return False, True if member is None else member


def parse_taste_action(
    lobby_type: str,
    current_group: bool,
    current_member: bool,
    payload: Mapping[str, object],
) -> tuple[bool, bool]:
    keys = set(payload) - {"action"}
    if not keys:
        raise TasteSwitchError("Provide use_group_taste or use_member_taste")
    if keys - TASTE_PAYLOAD_KEYS:
        raise TasteSwitchError("Unknown taste setting")
    group = _strict_bool(payload["use_group_taste"], "use_group_taste") if "use_group_taste" in keys else current_group
    member = (
        _strict_bool(payload["use_member_taste"], "use_member_taste") if "use_member_taste" in keys else current_member
    )
    return resolve_taste_switches(lobby_type, group, member)
