"""Concrete expedition goals, independent of pace and retreat rules."""

from dataclasses import asdict, dataclass

from .schedule import PACE_DURATION
from .cargo_model import CargoLoad
from ..assets.roadwork import RepairOrder


SEARCH_GOODS = ("moon_silver", "lore_fragment")


@dataclass
class AdventureObjective:
    purpose: str = "explore"
    pace: str = "standard"
    target_id: str | None = None
    source_adventure_id: str | None = None
    evidence_event_id: str | None = None
    status: str = "active"
    reason: str | None = None
    cargo: CargoLoad | None = None
    study_root: str | None = None
    study_recovery: str | None = None
    sought_asset: str | None = None

    def validate(self) -> None:
        if self.purpose not in ("explore", "rescue", "transport", "study") or self.pace not in PACE_DURATION:
            raise ValueError("Unknown adventure purpose or pace")
        if self.status not in ("active", "rescued", "completed", "failed", "invalidated"):
            raise ValueError("Unknown objective status")
        for value in (self.target_id, self.source_adventure_id, self.evidence_event_id, self.reason,
                      self.study_root, self.study_recovery):
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError("Objective references must be nonempty strings")
        if (self.purpose == "rescue") != (self.target_id is not None):
            raise ValueError("Rescue requires a real target; exploration has no target")
        if (self.purpose == "transport") != (self.cargo is not None):
            raise ValueError("Transport requires a real cargo manifest")
        if (self.purpose == "study") != (self.study_root is not None):
            raise ValueError("A study trip must specify one word")
        if self.study_root and (not self.evidence_event_id or self.source_adventure_id or self.status == "rescued"):
            raise ValueError("A study trip needs a dated source")
        if self.study_recovery and not self.study_root:
            raise ValueError("Recovering a family inscription requires a study visit")
        self._validate_search()
        self._validate_manifest()

    def _validate_search(self) -> None:
        if self.sought_asset is None:
            return
        if (self.sought_asset not in SEARCH_GOODS or self.purpose != "explore" or self.status == "rescued"
                or self.source_adventure_id or self.evidence_event_id):
            raise ValueError("Invalid exploration request")

    def _validate_manifest(self) -> None:
        if self.cargo is not None:
            self.cargo.validate()
            if self.cargo.repair is not None and self.cargo.repair.closure_event_id != self.evidence_event_id:
                raise ValueError("Repair evidence disagrees with the requested closure")
            if (self.status == "completed") != (self.cargo.state == "delivered"):
                raise ValueError("Transport completion requires delivery")
            if self.cargo.state in ("returned", "stranded") and self.status != "failed":
                raise ValueError("An undelivered closed shipment must have a failed objective")

    def to_dict(self) -> dict:
        result = asdict(self)
        if self.sought_asset is None:
            result.pop("sought_asset")
        if self.study_root is None:
            result.pop("study_root")
        if self.study_recovery is None:
            result.pop("study_recovery")
        if self.cargo is None:
            result.pop("cargo")
        elif self.cargo.repair is None:
            result["cargo"].pop("repair")
        return result

    @classmethod
    def from_dict(cls, data: dict) -> "AdventureObjective":
        data = dict(data)
        if data.get("cargo") is not None:
            manifest = dict(data["cargo"])
            if manifest.get("repair") is not None:
                manifest["repair"] = RepairOrder.from_dict(manifest["repair"])
            data["cargo"] = CargoLoad(**manifest)
        result = cls(**data)
        result.validate()
        return result


def default_objective(policy: str) -> AdventureObjective:
    """New exploration does not invent a target for an old rescue-style policy."""
    pace = {"cautious": "cautious", "swift": "swift", "rescue": "cautious"}.get(policy, "standard")
    return AdventureObjective(pace=pace)
