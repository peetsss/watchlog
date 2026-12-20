import re
import zlib

from app.models.guest import Guest
from app.models.user import User
from app.schemas.auth import SessionEnvelope, SessionViewer

VIEWER_TONES = ("#d09a83", "#9bb39a", "#8fa6bf", "#e7b45a", "#b79ac9")


def initials_for(name: str) -> str:
    parts = [part for part in re.split(r"[\s._-]+", name.strip()) if part]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return f"{parts[0][0]}{parts[1][0]}".upper()


def color_for(value: int | str) -> str:
    if isinstance(value, int):
        index = value % len(VIEWER_TONES)
    else:
        index = zlib.crc32(value.encode("utf-8")) % len(VIEWER_TONES)
    return VIEWER_TONES[index]


def session_envelope(user: User) -> SessionEnvelope:
    return SessionEnvelope(
        mode="member",
        viewer=session_viewer_for(user),
        email=user.email,
    )


def anonymous_session_envelope() -> SessionEnvelope:
    return SessionEnvelope(mode="anonymous", viewer=None, email=None)


def guest_session_envelope(guest: Guest) -> SessionEnvelope:
    return SessionEnvelope(
        mode="guest",
        viewer=session_viewer_for_guest(guest),
        email=None,
    )


def session_viewer_for(user: User) -> SessionViewer:
    return SessionViewer(
        mode="member",
        id=str(user.id),
        name=user.username,
        initials=initials_for(user.username),
        color=color_for(user.id),
        is_guest=False,
        email_verified=user.email_verified_at is not None,
    )


def session_viewer_for_guest(guest: Guest) -> SessionViewer:
    return SessionViewer(
        mode="guest",
        id=str(guest.id),
        name=guest.display_name,
        initials=initials_for(guest.display_name),
        color=color_for(str(guest.id)),
        is_guest=True,
        email_verified=False,
    )
