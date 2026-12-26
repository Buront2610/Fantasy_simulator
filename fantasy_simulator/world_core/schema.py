"""Shared save-schema constants and scalar contracts."""

CURRENT_SCHEMA_VERSION = 9


def saved_integer(value: object, name: str) -> int:
    """An omitted field can have a default. Do not truncate, parse or guess a present counter."""
    if type(value) is not int:
        raise ValueError(f"{name} must be an integer")
    return value
