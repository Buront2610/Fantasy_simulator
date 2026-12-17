"""Scenario facts. The narrator may inspect these but never changes them."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..adventure.cargo_model import CargoLoad
from ..adventure.itinerary import AdventureItinerary
from ..assets.ledger import AssetLedger
from ..character import Character
from ..language.utterance import GlossedUtterance
from ..terrain import RouteEdge

PASS = "loc_the_grey_pass"
TOLL = "loc_ashenvale"
ABBEY = "loc_skyveil_monastery"
BROOK = "loc_silverbrook"
BRIDGE = "route_003"
# A sealed part of the bridge, not a warehouse or a destination for a new delivery.
INLAY = f"works:{BRIDGE}:keystone"
COPY = f"artifact:{ABBEY}:lore"
STONE = f"artifact:{PASS}:lore"
REGISTER = f"artifact:{TOLL}:lore"
YEAR = 305
SOS = 4
TRIAGE = 20
WINTER = 21
SILVER = "moon_silver"
REQUIRED = 3


@dataclass(frozen=True)
class Texts:
    """Preserve the two historical utterances and the scholar's comparison forms."""

    stone: GlossedUtterance
    register: GlossedUtterance
    valley_gate: str
    valley_acc: str
    ridge_gate: str
    borrowed: str

    def to_dict(self) -> dict:
        return {"stone": self.stone.to_dict(), "register": self.register.to_dict(),
                "valley_gate": self.valley_gate, "valley_acc": self.valley_acc,
                "ridge_gate": self.ridge_gate, "borrowed": self.borrowed}

    @classmethod
    def from_dict(cls, data: dict) -> Texts:
        result = cls(**{**data, "stone": GlossedUtterance.from_dict(data["stone"]),
                        "register": GlossedUtterance.from_dict(data["register"])})
        if result.stone.language_key != "khazic" or result.register.language_key != "khazic_valley":
            raise ValueError("Wrong language of record")
        if (result.stone.year, result.stone.frame_key) != (100, "gate_closed"):
            raise ValueError("Wrong original text")
        if (result.register.year, result.register.frame_key) != (300, "toll_paid"):
            raise ValueError("Wrong toll account")
        if len(result.stone.tokens) < 2 or not result.register.tokens:
            raise ValueError("Empty historical record")
        for text in (result.stone, result.register):
            if text.translation_key != "utterance." + text.frame_key or text.translation_params:
                raise ValueError("Unexpected translation")
            for row in text.tokens:
                if not all(item.isprintable() for item in (*row.segments, *row.glosses, *row.glosses_ja)):
                    raise ValueError("Invalid text")
        fields = (result.valley_gate, result.valley_acc, result.ridge_gate, result.borrowed,
                  result.stone.stage_id, result.register.stage_id)
        if not all(isinstance(value, str) and value and value.isprintable() for value in fields):
            raise ValueError("Invalid forms")
        return result


@dataclass(frozen=True)
class Source:
    asset_id: str
    made: int
    found: int
    account: str
    name: str = "Akar"
    copied_from: str | None = None
    attested_site: str | None = None


@dataclass(frozen=True)
class Reading:
    year: int
    reader: str
    source_id: str
    interpretation: str
    site_id: str | None
    confidence: str


@dataclass(frozen=True)
class Lesson:
    teacher: str
    pupil: str
    reading: Reading
    day: int


@dataclass(frozen=True)
class Event:
    day: int
    kind: str
    causes: tuple[str, ...]
    eta: int | None = None
    reason: str = ""
    year: int = YEAR
    operations: tuple[str, ...] = ()


@dataclass
class Trip:
    members: tuple[str, ...]
    itinerary: AdventureItinerary
    cargo: CargoLoad | None
    # A departure fixes this itinerary; a later repair cannot teleport a party.
    route_ids: tuple[str, ...]
    arrival: int
    work_days: int
    delay: int


@dataclass
class Agreement:
    """A single purpose-limited grant, not an implicit right to spend a deposit."""

    owner: str = "owner"
    carrier: str = "carrier"
    receiver: str = PASS
    purpose: str = BRIDGE
    units: int = REQUIRED
    permitted: int = 0
    received: int = 0
    installed: int = 0


@dataclass
class GreyPass:
    texts: Texts
    routes: dict[str, RouteEdge]
    people: dict[str, Character]
    assets: AssetLedger
    sources: dict[str, Source]
    readings: list[Reading]
    contract: Agreement = field(default_factory=Agreement)
    day: int = 0
    events: dict[str, Event] = field(default_factory=dict)
    tasks: dict[str, int] = field(default_factory=dict)
    trips: dict[str, Trip] = field(default_factory=dict)
    commands: list[str] = field(default_factory=list)
    lesson: Lesson | None = None

    def note(self, kind: str, *causes: str, eta: int | None = None,
             reason: str = "", year: int = YEAR, operations: tuple[str, ...] = ()) -> None:
        if kind in self.events or any(key not in self.events for key in causes):
            raise ValueError(f"Invalid event lineage for {kind}")
        self.assets.bind_event(list(operations), kind)
        self.events[kind] = Event(self.day if year == YEAR else 0, kind, causes, eta, reason, year, operations)

    @property
    def finished(self) -> bool:
        return "succession" in self.events

    @property
    def candidate(self) -> bool:
        return any(r.site_id == PASS for r in self.readings)

    def to_dict(self) -> dict:
        return {
            "format": "grey-pass/1", "texts": self.texts.to_dict(), "commands": self.commands.copy(),
            "contract": asdict(self.contract),
            "day": self.day, "events": [asdict(event) for event in self.events.values()],
            "tasks": self.tasks.copy(), "trips": {key: asdict(trip) for key, trip in self.trips.items()},
            "routes": [edge.to_dict() for edge in self.routes.values()],
            "people": [person.to_dict() for person in self.people.values()],
            "assets": self.assets.to_dict(), "sources": [asdict(doc) for doc in self.sources.values()],
            "readings": [asdict(r) for r in self.readings], "lesson": asdict(self.lesson) if self.lesson else None,
        }
