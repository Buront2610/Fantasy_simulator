"""Concrete expedition goals, independent of pace and retreat rules."""

from dataclasses import asdict, dataclass

from .schedule import PACE_DURATION
from .cargo_model import CargoLoad
from ..assets.medicine import MedicineOrder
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
    study_estate: str | None = None
    excavation_id: str | None = None
    first_exit_id: str | None = None
    study_volume: str | None = None

    @property
    def work_pace(self) -> str:
        """A survey can change how the crew works without slowing its travel."""
        return "cautious" if self.cargo and self.cargo.cautious_work else self.pace

    def validate(self) -> None:
        if self.purpose not in ("explore", "rescue", "transport", "study") or self.pace not in PACE_DURATION:
            raise ValueError("Unknown adventure purpose or pace")
        if self.status not in ("active", "rescued", "completed", "failed", "invalidated"):
            raise ValueError("Unknown objective status")
        for value in (self.target_id, self.source_adventure_id, self.evidence_event_id, self.reason,
                      self.study_root, self.study_recovery, self.study_estate, self.excavation_id, self.first_exit_id,
                      self.study_volume):
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError("Objective references must be nonempty strings")
        if (self.purpose == "rescue") != (self.target_id is not None):
            raise ValueError("Rescue requires a real target; exploration has no target")
        if (self.purpose == "transport") != (self.cargo is not None):
            raise ValueError("Transport requires a real cargo manifest")
        self._validate_study()
        self._validate_search()
        self._validate_manifest()

    def _validate_study(self) -> None:
        study = self.purpose == "study"
        if self.study_estate and (self.study_root or self.study_recovery):
            raise ValueError("An estate reading cannot take a family original or cite a lesson")
        if self.study_volume and (self.study_root or self.study_recovery or self.study_estate):
            raise ValueError("Copying a translation needs its own trip")
        if study != bool(self.study_root or self.study_recovery or self.study_estate or self.study_volume):
            raise ValueError("A study trip needs a word, a family original, an estate record or a translation")
        if study and (not self.evidence_event_id or self.source_adventure_id or self.status == "rescued"):
            raise ValueError("A study trip needs a dated source")

    def _validate_search(self) -> None:
        if self.first_exit_id and (self.purpose != "rescue" or not self.evidence_event_id):
            raise ValueError("Choosing a road requires a rescue report")
        if self.excavation_id is not None and (
            self.sought_asset or self.purpose != "explore" or self.status == "rescued"
            or self.source_adventure_id or self.evidence_event_id or not self.excavation_id.strip()
        ):
            raise ValueError("Invalid excavation request")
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
            order = self.cargo.medicine
            if order is not None and (self.evidence_event_id != order.request_id or self.pace != order.pace):
                raise ValueError("Medicine must cite the patient's request and authorized pace")
            if (self.status == "completed") != (self.cargo.state == "delivered"):
                raise ValueError("Transport completion requires delivery")
            if self.cargo.state in ("returned", "stranded") and self.status != "failed":
                raise ValueError("An undelivered closed shipment must have a failed objective")

    def to_dict(self) -> dict:
        result = asdict(self)
        if self.first_exit_id is None:
            result.pop("first_exit_id")
        if self.excavation_id is None:
            result.pop("excavation_id")
        if self.sought_asset is None:
            result.pop("sought_asset")
        if self.study_estate is None:
            result.pop("study_estate")
        if self.study_volume is None:
            result.pop("study_volume")
        if self.study_root is None:
            result.pop("study_root")
        if self.study_recovery is None:
            result.pop("study_recovery")
        if self.cargo is None:
            result.pop("cargo")
        else:
            if self.cargo.repair is None:
                result["cargo"].pop("repair")
            if self.cargo.medicine is None:
                result["cargo"].pop("medicine")
            if not self.cargo.cautious_work:
                result["cargo"].pop("cautious_work")
            if self.cargo.survey_id is None:
                result["cargo"].pop("survey_id")
        return result

    @classmethod
    def from_dict(cls, data: dict) -> "AdventureObjective":
        data = dict(data)
        if data.get("cargo") is not None:
            manifest = dict(data["cargo"])
            if manifest.get("repair") is not None:
                manifest["repair"] = RepairOrder.from_dict(manifest["repair"])
            if manifest.get("medicine") is not None:
                manifest["medicine"] = MedicineOrder.from_dict(manifest["medicine"])
            data["cargo"] = CargoLoad(**manifest)
        result = cls(**data)
        result.validate()
        return result


def default_objective(policy: str) -> AdventureObjective:
    """New exploration does not invent a target for an old rescue-style policy."""
    pace = {"cautious": "cautious", "swift": "swift", "rescue": "cautious"}.get(policy, "standard")
    return AdventureObjective(pace=pace)
