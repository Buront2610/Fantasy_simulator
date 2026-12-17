"""Records for the harvest contract, workshop training, and festival."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .evidence import CardNote, HistoricalTexts

MILL = "loc_millhaven"
FOREST = "loc_ashenvale"
ROAD = "route_013"
MASTER, NOA, YUL, LU, PUPIL = "terum", "noa", "yul", "lu", "pupil"
APPRENTICES = (NOA, YUL)
FIRST_YEAR, RETIREMENT_YEAR, DEATH_YEAR, FESTIVAL_YEAR = 305, 307, 312, 319
FRUIT = ("dawn", "rain", "frost")
RULE_VERSION = 1
SIGN_TARGET = 6
BARRELS = {"M": 3, "N": 2, "Y": 2, "J": 1}
ORDERS = {"M": (MASTER,), "N": (NOA,), "Y": (YUL,), "J": APPRENTICES}
STARTING_SKILL = {NOA: ("dawn",), YUL: ("rain",)}
FESTIVAL_ACTIONS = (NOA, YUL, "exhibit", "empty")


@dataclass(frozen=True)
class Lesson:
    apprentice: str
    fruit: str
    year: int | None = None
    witness: str | None = None
    entry: str | None = None
    method: str = "before"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class BilingualCard:
    card_id: str
    fruit: str
    year: int
    workshop: str
    authors: tuple[str, str]
    root: str
    captions: tuple[str, str]
    # Two notes on one workshop comparison, not separate observations.
    notes: tuple[CardNote, CardNote]

    def to_dict(self) -> dict:
        return {
            "card_id": self.card_id, "fruit": self.fruit, "year": self.year, "workshop": self.workshop,
            "authors": list(self.authors), "root": self.root, "captions": list(self.captions),
            "notes": [note.to_dict() for note in self.notes],
        }


@dataclass(frozen=True)
class Pressing:
    record_id: str
    year: int
    fruit: str
    order: str
    pressers: tuple[str, ...]
    witness: str
    barrels_sold: int
    samples: int
    lessons: tuple[Lesson, ...]
    card: BilingualCard | None = None

    def to_dict(self) -> dict:
        return {
            "record_id": self.record_id, "year": self.year, "fruit": self.fruit, "order": self.order,
            "pressers": list(self.pressers), "witness": self.witness,
            "barrels_sold": self.barrels_sold, "samples": self.samples,
            "lessons": [item.to_dict() for item in self.lessons],
            "card": self.card.to_dict() if self.card else None,
        }


@dataclass(frozen=True)
class Delegation:
    first_autumn: int
    orders: tuple[str, ...]
    reason: str = "local_jobs"

    def to_dict(self) -> dict:
        return {"first_autumn": self.first_autumn, "orders": list(self.orders), "reason": self.reason}


@dataclass(frozen=True)
class Festival:
    order: str
    performer: str | None = None
    demonstrated: tuple[str, ...] = ()
    observed_full_process: str | None = None
    exhibited_card_ids: tuple[str, ...] = ()
    copy_sites: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "year": FESTIVAL_YEAR, "organizer": LU, "order": self.order, "performer": self.performer,
            "demonstrated": list(self.demonstrated), "observed_full_process": self.observed_full_process,
            "exhibited_card_ids": list(self.exhibited_card_ids), "copy_sites": list(self.copy_sites),
        }


@dataclass(frozen=True)
class Millhaven:
    texts: HistoricalTexts
    pressings: tuple[Pressing, ...] = ()
    delegation: Delegation | None = None
    festival: Festival | None = None

    @property
    def phase(self) -> str:
        if self.festival:
            return "finished"
        return FRUIT[len(self.pressings)] if len(self.pressings) < len(FRUIT) else "festival"

    @property
    def year(self) -> int:
        return FESTIVAL_YEAR if self.retired else FIRST_YEAR + len(self.pressings)

    @property
    def finished(self) -> bool:
        return self.festival is not None

    @property
    def retired(self) -> bool:
        return len(self.pressings) == len(FRUIT)

    @property
    def total(self) -> int:
        return sum(item.barrels_sold for item in self.pressings)

    @property
    def sign(self) -> bool:
        return self.retired and self.total >= SIGN_TARGET

    @property
    def wages(self) -> int:
        return max(0, self.total - SIGN_TARGET) if self.retired else 0

    @property
    def cards(self) -> tuple[BilingualCard, ...]:
        return tuple(item.card for item in self.pressings if item.card is not None)

    def lessons(self, apprentice: str) -> tuple[Lesson, ...]:
        earlier = tuple(Lesson(apprentice, fruit) for fruit in STARTING_SKILL[apprentice])
        return earlier + tuple(item for press in self.pressings for item in press.lessons
                               if item.apprentice == apprentice)

    def skills(self, apprentice: str) -> tuple[str, ...]:
        learned = {item.fruit for item in self.lessons(apprentice)}
        return tuple(fruit for fruit in FRUIT if fruit in learned)

    def person_site(self, actor: str) -> str | None:
        if self.retired and actor == MASTER or not self.retired and actor == LU:
            return None
        return FOREST if self.retired and actor == YUL else MILL

    def to_dict(self) -> dict:
        return {
            "format": "millhaven/1", "rule_version": RULE_VERSION, "texts": self.texts.to_dict(),
            "phase": self.phase, "year": self.year, "total": self.total, "sign_renewed": self.sign,
            "seasonal_wages": self.wages, "pressings": [item.to_dict() for item in self.pressings],
            "delegation": self.delegation.to_dict() if self.delegation else None,
            "festival": self.festival.to_dict() if self.festival else None,
            "succession": {
                "retired": RETIREMENT_YEAR, "returned": {"who": YUL, "site": FOREST, "year": RETIREMENT_YEAR},
                "died": {"who": MASTER, "year": DEATH_YEAR},
            } if self.retired else None,
        }
