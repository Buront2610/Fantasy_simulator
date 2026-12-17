"""Persistent location-state model for the world aggregate."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Protocol, Tuple

from ..i18n import tr


PROSPERITY_LABELS = [
    (0, 20, "ruined"),
    (20, 45, "declining"),
    (45, 75, "stable"),
    (75, 101, "thriving"),
]

SAFETY_LABELS = [
    (0, 20, "lawless"),
    (20, 45, "dangerous"),
    (45, 75, "tense"),
    (75, 101, "peaceful"),
]

MOOD_LABELS = [
    (0, 20, "grieving"),
    (20, 45, "anxious"),
    (45, 75, "calm"),
    (75, 101, "festive"),
]


def clamp_state(value: int) -> int:
    return max(0, min(100, int(value)))


def clamp_reputation(value: int) -> int:
    return max(-100, min(100, int(value)))


def string_list_payload(payload: Any, *, field_name: str) -> List[str]:
    if payload is None:
        return []
    if not isinstance(payload, list) or any(not isinstance(item, str) for item in payload):
        raise ValueError(f"{field_name} must be a list of strings")
    return list(payload)


def trace_list_payload(payload: Any, *, field_name: str) -> List[Dict[str, Any]]:
    if payload is None:
        return []
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise ValueError(f"{field_name} must be a list of dicts")
    return [deepcopy(item) for item in payload]


def fallback_location_id(name: str) -> str:
    """Return a stable fallback id without depending on legacy world-data projections."""
    slug = str(name).lower().replace(" ", "_").replace("-", "_").replace("'", "")
    return f"loc_{slug}" if slug else "loc_unknown"


def neutral_location_state_defaults(_location_id: str, _region_type: str) -> Dict[str, int]:
    """Return conservative defaults for standalone LocationState deserialization."""
    return {
        "prosperity": 50,
        "safety": 50,
        "mood": 50,
        "danger": 20,
        "traffic": 30,
        "rumor_heat": 0,
        "road_condition": 70,
    }


FallbackLocationResolver = Callable[[str], str]
LocationIdNormalizer = Callable[[Any, str], str | None]
LocationDefaultsResolver = Callable[..., Dict[str, int]]


class SupportsSiteSeed(Protocol):
    location_id: str
    name: str
    description: str
    region_type: str
    x: int
    y: int
    controlling_faction_id: str


def configure_location_state_resolvers(
    *,
    fallback_resolver: FallbackLocationResolver | None = None,
    defaults_resolver: LocationDefaultsResolver | None = None,
) -> None:
    """Compatibility no-op.

    Standalone constructors intentionally use neutral defaults. Bundle-aware
    callers must pass explicit fallback/default resolvers.
    """


def _band_name(value: int, bands: List[Tuple[int, int, str]]) -> str:
    for lo, hi, name in bands:
        if lo <= value < hi:
            return name
    return bands[-1][2]


def _traffic_indicator(value: int) -> str:
    if value >= 70:
        return "+++"
    if value >= 40:
        return "++"
    if value > 0:
        return "+"
    return "-"


@dataclass(slots=True)
class LocationState:
    """A single cell on the world grid with persistent state."""

    id: str
    canonical_name: str
    description: str
    region_type: str
    x: int
    y: int
    prosperity: int
    safety: int
    mood: int
    danger: int
    traffic: int
    rumor_heat: int
    road_condition: int
    visited: bool = False
    controlling_faction_id: str | None = None
    recent_event_ids: List[str] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)
    generated_endonym: str = ""
    memorial_ids: List[str] = field(default_factory=list)
    live_traces: List[Dict[str, Any]] = field(default_factory=list)
    exploration_progress: int = 0
    adventure_reputation: int = 0
    dungeon_clearance: int = 0
    hazard_regrowth: int = 0
    last_adventure_id: str = ""
    last_adventure_year: int = 0
    last_adventure_outcome: str = ""
    adventure_count: int = 0
    state_remainders: Dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in (
            "prosperity",
            "safety",
            "mood",
            "danger",
            "traffic",
            "rumor_heat",
            "road_condition",
        ):
            setattr(self, field_name, clamp_state(getattr(self, field_name)))
        self.exploration_progress = clamp_state(self.exploration_progress)
        self.adventure_reputation = clamp_reputation(self.adventure_reputation)
        self.dungeon_clearance = clamp_state(self.dungeon_clearance)
        self.hazard_regrowth = clamp_state(self.hazard_regrowth)
        self.adventure_count = max(0, int(self.adventure_count))
        if not isinstance(self.state_remainders, dict) or any(
            not isinstance(key, str) or type(value) not in (int, float) or not -1 < value < 1
            for key, value in self.state_remainders.items()
        ):
            raise ValueError("Location state remainders must be fractional offsets")

    @property
    def name(self) -> str:
        """Compatibility alias for older callers."""
        return self.canonical_name

    @property
    def icon(self) -> str:
        icons_ascii = {
            "city": "C",
            "village": "V",
            "forest": "F",
            "dungeon": "D",
            "mountain": "M",
            "plains": "P",
            "sea": "~",
        }
        return icons_ascii.get(self.region_type, "?")

    @property
    def prosperity_label(self) -> str:
        band = _band_name(self.prosperity, PROSPERITY_LABELS)
        return tr(f"location_prosperity_{band}")

    @property
    def safety_label(self) -> str:
        band = _band_name(self.safety, SAFETY_LABELS)
        return tr(f"location_safety_{band}")

    @property
    def mood_label(self) -> str:
        band = _band_name(self.mood, MOOD_LABELS)
        return tr(f"location_mood_{band}")

    @property
    def traffic_indicator(self) -> str:
        return _traffic_indicator(self.traffic)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "canonical_name": self.canonical_name,
            "name": self.canonical_name,
            "description": self.description,
            "region_type": self.region_type,
            "x": self.x,
            "y": self.y,
            "prosperity": self.prosperity,
            "safety": self.safety,
            "mood": self.mood,
            "danger": self.danger,
            "traffic": self.traffic,
            "rumor_heat": self.rumor_heat,
            "road_condition": self.road_condition,
            "visited": self.visited,
            "controlling_faction_id": self.controlling_faction_id,
            "recent_event_ids": list(self.recent_event_ids),
            "aliases": list(self.aliases),
            "generated_endonym": self.generated_endonym,
            "memorial_ids": list(self.memorial_ids),
            "live_traces": [deepcopy(trace) for trace in self.live_traces],
            "exploration_progress": self.exploration_progress,
            "adventure_reputation": self.adventure_reputation,
            "dungeon_clearance": self.dungeon_clearance,
            "hazard_regrowth": self.hazard_regrowth,
            "last_adventure_id": self.last_adventure_id,
            "last_adventure_year": self.last_adventure_year,
            "last_adventure_outcome": self.last_adventure_outcome,
            "adventure_count": self.adventure_count,
            **({"state_remainders": dict(self.state_remainders)} if self.state_remainders else {}),
        }

    @classmethod
    def from_default_entry(
        cls,
        entry: Tuple[str, str, str, str, int, int],
        *,
        defaults_for_location: LocationDefaultsResolver | None = None,
    ) -> "LocationState":
        loc_id, canonical_name, description, region_type, x, y = entry
        defaults_resolver = defaults_for_location or neutral_location_state_defaults
        defaults = defaults_resolver(loc_id, region_type)
        return cls(
            id=loc_id,
            canonical_name=canonical_name,
            description=description,
            region_type=region_type,
            x=x,
            y=y,
            prosperity=defaults["prosperity"],
            safety=defaults["safety"],
            mood=defaults["mood"],
            danger=defaults["danger"],
            traffic=defaults["traffic"],
            rumor_heat=defaults["rumor_heat"],
            road_condition=defaults["road_condition"],
        )

    @classmethod
    def from_dict(
        cls,
        data: Dict[str, Any],
        *,
        normalize_location_id: LocationIdNormalizer | None = None,
        fallback_resolver: FallbackLocationResolver | None = None,
        defaults_for_location: LocationDefaultsResolver | None = None,
    ) -> "LocationState":
        canonical_name = data.get("canonical_name") or data.get("name", "")
        loc_id = data.get("id")
        if normalize_location_id is not None:
            loc_id = normalize_location_id(loc_id, canonical_name)
            if not loc_id:
                raise ValueError("location id could not be resolved")
        elif not loc_id:
            resolved_fallback = fallback_resolver or fallback_location_id
            loc_id = resolved_fallback(canonical_name)
        region_type = data["region_type"]
        defaults_resolver = defaults_for_location or neutral_location_state_defaults
        defaults = defaults_resolver(loc_id, region_type)
        return cls(
            id=loc_id,
            canonical_name=canonical_name,
            description=data["description"],
            region_type=region_type,
            x=data["x"],
            y=data["y"],
            prosperity=data.get("prosperity", defaults["prosperity"]),
            safety=data.get("safety", defaults["safety"]),
            mood=data.get("mood", defaults["mood"]),
            danger=data.get("danger", defaults["danger"]),
            traffic=data.get("traffic", defaults["traffic"]),
            rumor_heat=data.get("rumor_heat", defaults["rumor_heat"]),
            road_condition=data.get("road_condition", defaults["road_condition"]),
            visited=data.get("visited", False),
            controlling_faction_id=data.get("controlling_faction_id"),
            recent_event_ids=string_list_payload(data.get("recent_event_ids", []), field_name="recent_event_ids"),
            aliases=string_list_payload(data.get("aliases", []), field_name="aliases"),
            generated_endonym=str(data.get("generated_endonym", "")),
            memorial_ids=string_list_payload(data.get("memorial_ids", []), field_name="memorial_ids"),
            live_traces=trace_list_payload(data.get("live_traces", []), field_name="live_traces"),
            exploration_progress=data.get("exploration_progress", 0),
            adventure_reputation=data.get("adventure_reputation", 0),
            dungeon_clearance=data.get("dungeon_clearance", 0),
            hazard_regrowth=data.get("hazard_regrowth", 0),
            last_adventure_id=str(data.get("last_adventure_id", "")),
            last_adventure_year=int(data.get("last_adventure_year", 0)),
            last_adventure_outcome=str(data.get("last_adventure_outcome", "")),
            adventure_count=int(data.get("adventure_count", 0)),
            state_remainders=deepcopy(data.get("state_remainders", {})),
        )


def location_state_from_site_seed(
    seed: SupportsSiteSeed,
    *,
    defaults_for_location: LocationDefaultsResolver,
    endonym_for_location: Callable[[str], str | None],
) -> LocationState:
    """Build a LocationState from an active setting-bundle site seed."""
    defaults = defaults_for_location(seed.location_id, seed.region_type)
    location = LocationState(
        id=seed.location_id,
        canonical_name=seed.name,
        description=seed.description,
        region_type=seed.region_type,
        x=seed.x,
        y=seed.y,
        prosperity=defaults["prosperity"],
        safety=defaults["safety"],
        mood=defaults["mood"],
        danger=defaults["danger"],
        traffic=defaults["traffic"],
        rumor_heat=defaults["rumor_heat"],
        road_condition=defaults["road_condition"],
        controlling_faction_id=seed.controlling_faction_id.strip() or None,
    )
    endonym = endonym_for_location(seed.location_id)
    if endonym and endonym != location.canonical_name:
        location.generated_endonym = endonym
    return location
