"""Serializable cargo manifest, separate from transport execution."""

from dataclasses import dataclass

from ..assets.models import RESOURCES, identifier
from ..assets.roadwork import ROAD_SILVER, RepairOrder

CARGO_CAPACITY = 10


@dataclass
class CargoLoad:
    resource: str
    quantity: int
    source_kind: str = "character"
    state: str = "planned"
    repair: RepairOrder | None = None
    survey_id: str | None = None
    cautious_work: bool = False

    def validate(self) -> None:
        if self.resource not in RESOURCES or type(self.quantity) is not int or not 1 <= self.quantity <= CARGO_CAPACITY:
            raise ValueError("Cargo requires a known resource and a quantity within carrier capacity")
        if self.source_kind not in ("character", "site"):
            raise ValueError("Unknown cargo source")
        if self.state not in ("planned", "in_transit", "delivered", "returned", "stranded"):
            raise ValueError("Unknown cargo state")
        if self.repair is not None and (not isinstance(self.repair, RepairOrder)
                                        or self.resource != "moon_silver" or self.quantity != ROAD_SILVER):
            raise ValueError("Road work requires an explicit order and the exact silver cost")
        if type(self.cautious_work) is not bool or (self.cautious_work and self.survey_id is None):
            raise ValueError("Planning cautious work requires an explicit survey")
        if self.survey_id is not None:
            identifier(self.survey_id, "repair survey")
            if self.repair is None or not self.repair.closure_event_id:
                raise ValueError("A survey requires a specific road closure")
