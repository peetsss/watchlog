from datetime import date


def as_dict(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def as_list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def as_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def as_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def as_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def as_date(value: object) -> date | None:
    text = as_str(value)
    if text is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def joined_names(items: object, key: str = "name") -> str | None:
    names: list[str] = []
    for item in as_list(items):
        if not isinstance(item, dict):
            continue
        name = as_str(item.get(key))
        if name is not None:
            names.append(name)
    return ", ".join(names) if names else None


def image_url(base_url: str, value: object) -> str | None:
    path = as_str(value)
    return f"{base_url}{path}" if path else None
