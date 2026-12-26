"""The injury and rescue hand-off state of a character."""

from __future__ import annotations

from .domain import VALID_INJURY_STATUSES


class CharacterHealth:
    """A patient receives care at the hand-off site for the current injury only."""

    VALID_INJURY_STATUSES = VALID_INJURY_STATUSES
    alive: bool
    active_adventure_id: str | None

    def _init_health(self, location_id: str, injury_status: str, care_adventure_id: str | None) -> None:
        self._location_id = location_id
        self._injury_status = injury_status if injury_status in self.VALID_INJURY_STATUSES else "none"
        if care_adventure_id is not None and (
            not isinstance(care_adventure_id, str) or not care_adventure_id.strip()
            or not self.alive or self._injury_status == "none" or self.active_adventure_id is not None
        ):
            raise ValueError("Invalid rescue aftercare")
        self.care_adventure_id = care_adventure_id

    @property
    def location_id(self) -> str:
        return self._location_id

    @location_id.setter
    def location_id(self, value: str) -> None:
        if value != self._location_id:
            self.care_adventure_id = None
        self._location_id = value

    @property
    def injury_status(self) -> str:
        return self._injury_status

    @injury_status.setter
    def injury_status(self, value: str) -> None:
        if value == "none":
            self.care_adventure_id = None
        self._injury_status = value

    @property
    def is_dying(self) -> bool:
        return self.alive and self.injury_status == "dying"

    def worsen_injury(self) -> str:
        progression = {"none": "injured", "injured": "serious", "serious": "dying"}
        self.injury_status = progression.get(self.injury_status, self.injury_status)
        return self.injury_status
