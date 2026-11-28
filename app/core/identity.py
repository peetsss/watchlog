from uuid import UUID


def identity_key(user_id: int | None, guest_id: UUID | None) -> str:
    if user_id is not None:
        return f"user:{user_id}"
    if guest_id is not None:
        return f"guest:{guest_id}"
    raise ValueError("An identity requires a user id or a guest id")
