"""Durable responses for explicit, retryable choices. The event remains the evidence."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..world import World
    from ..world_event.models import WorldEventRecord


def _revision(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Choice revision must be a non-negative integer")
    return value


@dataclass(frozen=True, slots=True)
class ChoiceRequest:
    command_id: str
    adventure_id: str
    choice_id: str
    option: str
    expected_revision: int

    def __post_init__(self) -> None:
        _revision(self.expected_revision)
        for value in (self.command_id, self.adventure_id, self.choice_id, self.option):
            if not isinstance(value, str) or not value.strip() or len(value) > 128:
                raise ValueError("Choice request identifiers must contain 1 to 128 characters")

    @classmethod
    def parse(cls, data: Any) -> ChoiceRequest:
        if not isinstance(data, dict) or set(data) != {item.name for item in fields(cls)}:
            raise ValueError("Missing or unknown choice request fields")
        return cls(**data)


@dataclass(frozen=True, slots=True)
class ChoiceReceipt:
    request: ChoiceRequest
    record_id: str

    @property
    def revision(self) -> int:
        return self.request.expected_revision + 1

    def to_dict(self) -> dict[str, Any]:
        return {"request": asdict(self.request), "revision": self.revision, "record_ids": [self.record_id]}

    @classmethod
    def parse(cls, data: Any) -> ChoiceReceipt:
        if not isinstance(data, dict) or set(data) != {"request", "revision", "record_ids"}:
            raise ValueError("Invalid choice receipt")
        ids = data["record_ids"]
        if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str) or not ids[0].strip():
            raise ValueError("Choice receipt must point to one decision record")
        receipt = cls(ChoiceRequest.parse(data["request"]), ids[0])
        if _revision(data["revision"]) != receipt.revision:
            raise ValueError("Choice receipt has an inconsistent revision")
        return receipt

    def verify(self, record: WorldEventRecord | None) -> None:
        if record is None or record.kind != "adventure_choice" or record.record_id != self.record_id:
            raise ValueError("Missing decision event for choice receipt")
        params = record.render_params
        if (type(params.get("expected_revision")) is not int
                or params.get("selected_option") != self.request.option
                or params.get("player_action") is not True or params.get("delegated")
                or any(params.get(key) != value for key, value in asdict(self.request).items())):
            raise ValueError("Choice receipt conflicts with the decision event")


def read_command_state(world: World, data: Any) -> tuple[int, dict[str, ChoiceReceipt]]:
    """Check both directions so dropping the ledger cannot make a committed request new again."""
    if (not isinstance(data, dict) or set(data) != {"revision", "choice_receipts"}
            or not isinstance(data["choice_receipts"], list)):
        raise ValueError("Invalid choice command state")
    revision = _revision(data["revision"])
    receipts: dict[str, ChoiceReceipt] = {}
    evidence = {row.record_id: row for row in world.event_records
                if row.kind == "adventure_choice" and "command_id" in row.render_params}
    seen_revisions: set[int] = set()
    seen_choices: set[str] = set()
    for item in data["choice_receipts"]:
        receipt = ChoiceReceipt.parse(item)
        request = receipt.request
        if (request.command_id in receipts or request.choice_id in seen_choices
                or receipt.revision in seen_revisions or receipt.revision > revision):
            raise ValueError("Duplicate or future choice receipt")
        receipt.verify(evidence.pop(receipt.record_id, None))
        run = world.get_adventure_by_id(request.adventure_id)
        owner, _, step = request.choice_id.rpartition(":choice:")
        if (owner != request.adventure_id or not step.isascii() or not step.isdigit() or str(int(step)) != step
                or (run is not None and int(step) >= run.revision)):
            raise ValueError("Choice receipt does not refer to an earlier decision of this adventure")
        seen_revisions.add(receipt.revision)
        seen_choices.add(request.choice_id)
        receipts[request.command_id] = receipt
    if evidence:
        raise ValueError("Decision event has no choice receipt")
    return revision, receipts


def write_command_state(world: World, revision: int, receipts: dict[str, ChoiceReceipt]) -> dict[str, Any]:
    if any(key != receipt.request.command_id for key, receipt in receipts.items()):
        raise ValueError("Inconsistent choice receipt index")
    data = {"revision": revision, "choice_receipts": [receipt.to_dict() for receipt in receipts.values()]}
    read_command_state(world, data)
    return data
