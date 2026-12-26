"""Shared schema constants and payload validation."""

CURRENT_SCHEMA_VERSION = 9


def saved_integer(value: object, name: str) -> int:
    """An omitted field can have a default. Do not truncate, parse or guess a present counter."""
    if type(value) is not int:
        raise ValueError(f"{name} must be an integer")
    return value


def string_list_payload(payload: object, *, field_name: str) -> list[str]:
    if payload is None:
        return []
    if not isinstance(payload, list) or any(not isinstance(item, str) for item in payload):
        raise ValueError(f"{field_name} must be a list of strings")
    return list(payload)
