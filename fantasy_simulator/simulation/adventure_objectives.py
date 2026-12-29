"""Select concrete goals from witnessed injuries or reachable circulating reports."""

from typing import Any

from ..adventure.objective import AdventureObjective, default_objective
from ..adventure.rescue import RESCUE_PACE, rescue_dispatch
from ..adventure.road_search import check_exit, search_days
from ..adventure.roles import choose_companions
from ..character_model.life_stages import can_depart
from ..world_event.injury import injury_patient, last_patient_events
from ..world_event.queries import recent_record


def _report_reaches(world: Any, origin: str, source: str, spread: int) -> bool:
    frontier, seen = {source}, {source}
    for _ in range(spread + 1):
        if origin in frontier:
            return True
        frontier = {loc.id for site in frontier for loc in world.get_travel_neighboring_locations(site)} - seen
        seen.update(frontier)
    return False


def _current_reports(world: Any, casualties: list[Any]) -> list[tuple[str, str, str, int]]:
    """Associate reports with the latest injury, in event order even on the same day."""
    if not casualties or not world.rumors:
        return []
    spread: dict[tuple[str, str], int] = {}
    for rumor in world.rumors:
        if not rumor.is_expired and rumor.source_location_id and rumor.source_event_id:
            key = rumor.source_event_id, rumor.source_location_id
            spread[key] = max(rumor.spread_level, spread.get(key, 0))
    if not spread:
        return []
    return [(patient.char_id, event.record_id, event.location_id, spread[event.record_id, event.location_id])
            for patient, event in current_injuries(world, casualties)
            if (event.record_id, event.location_id) in spread]


def current_injuries(world: Any, casualties: list[Any] | None = None) -> list[tuple[Any, Any]]:
    """A new injury, move or treatment supersedes every previous report, even on the same day."""
    if casualties is None:
        casualties = _unassigned_casualties(world)
    pending = {actor.char_id: actor for actor in casualties}
    reports = []
    for patient, event in last_patient_events(world, set(pending)).items():
        actor = pending[patient]
        if injury_patient(event) == patient and event.location_id == actor.location_id:
            reports.append((actor, event))
    return reports


def _received_injury_reports(world: Any, leader: Any, reports: list[tuple[str, str, str, int]]) -> dict[str, str]:
    return {patient: event for patient, event, source, level in reports
            if _report_reaches(world, leader.location_id, source, level)}


def _stranded_casualty(world: Any, actor: Any) -> bool:
    if not actor.alive or actor.care_adventure_id or actor.injury_status not in ("serious", "dying"):
        return False
    place = world.character_presence_location_id(actor)
    if place is None:
        return False
    owner = world.get_adventure_by_id(actor.active_adventure_id) if actor.active_adventure_id else None
    if owner is not None:
        return owner.objective is None or owner.objective.purpose != "rescue"
    # An injury alone does not establish a need for transport from a known home.
    return actor.residence_location_id is not None and place != actor.residence_location_id


def _unassigned_casualties(world: Any) -> list[Any]:
    assigned = {run.objective.target_id for run in world.active_adventures
                if run.objective is not None and run.objective.purpose == "rescue"
                and run.objective.status in ("active", "rescued")}
    return [actor for actor in world.characters if actor.char_id not in assigned and _stranded_casualty(world, actor)]


def _targets(world: Any, leader: Any, casualties: list[Any],
             current: list[tuple[str, str, str, int]]) -> list[tuple[Any, str | None]]:
    if not casualties:
        return []
    reports = _received_injury_reports(world, leader, current)
    targets = [(actor, reports.get(actor.char_id)) for actor in casualties
               if actor.char_id != leader.char_id and leader.get_relationship(actor.char_id) >= -20
               and (actor.location_id == leader.location_id or actor.char_id in reports)]
    return sorted(targets, key=lambda item: (-leader.get_relationship(item[0].char_id), item[0].char_id))


def known_rescue_targets(world: Any, leader: Any) -> list[tuple[Any, str | None]]:
    """Find witnessed/reported casualties for which this actor is willing to depart."""
    casualties = _unassigned_casualties(world)
    return _targets(world, leader, casualties, _current_reports(world, casualties))


def prepare_objective(world: Any, run: Any) -> AdventureObjective:
    if run.objective is None:
        run.objective = default_objective(run.policy)
    if run.objective.purpose != "rescue":
        return run.objective
    target = world.get_character_by_id(run.objective.target_id)
    if target is None or not target.alive or target.char_id in run.member_ids:
        raise ValueError("Rescue requires a live target outside the rescuing party")
    location_id = world.character_presence_location_id(target)
    if location_id is None or target not in _unassigned_casualties(world):
        raise ValueError("Rescue target is not stationary and in need of rescue")
    run.objective.source_adventure_id = target.active_adventure_id
    run.destination = location_id
    run.danger_level = world.get_location_by_id(location_id).danger
    return run.objective


def rescue_dispatch_params(world: Any, run: Any) -> dict[str, Any]:
    goal = run.objective
    params = {"rescue_target_id": goal.target_id, "rescue_site_id": run.destination,
              "rescue_mission_id": run.adventure_id, "source_adventure_id": goal.source_adventure_id,
              "name": run.character_name, "target": world.get_character_by_id(goal.target_id).name,
              "location": world.location_name(run.destination)}
    if goal.evidence_event_id:
        event = recent_record(world.event_records, goal.evidence_event_id)
        if event is None or injury_patient(event) != goal.target_id or event.location_id != run.destination:
            raise ValueError("Rescue evidence does not identify this patient and site")
        params["cause_event_id"] = event.record_id
        if goal.first_exit_id:
            check_exit(event, goal.first_exit_id)
            params.update(first_exit_id=goal.first_exit_id, search_days=search_days(run.schedule.interval_days))
    return params


def validate_rescue_dispatch(world: Any, run: Any) -> None:
    """Validate historical evidence without requiring the rumor or the patient's presence today."""
    goal = run.objective
    if goal is None or goal.purpose != "rescue":
        return
    start = rescue_dispatch(world, run)
    event = world.get_event_by_id(goal.evidence_event_id) if goal.evidence_event_id else None
    if goal.evidence_event_id and (event is None or injury_patient(event) is None):
        raise ValueError("Rescue evidence must refer to an injury")
    if start is None:
        # Older saves accepted news about either participant in a battle.
        if event and goal.target_id not in (event.primary_actor_id, *event.secondary_actor_ids):
            raise ValueError("Rescue evidence refers to another actor")
        return
    params = start.render_params
    if (params["rescue_mission_id"] != run.adventure_id or params.get("rescue_target_id") != goal.target_id
            or params.get("source_adventure_id") != goal.source_adventure_id
            or params.get("cause_event_id") != goal.evidence_event_id):
        raise ValueError("Rescue objective conflicts with the dispatch")
    if goal.source_adventure_id and world.get_adventure_by_id(goal.source_adventure_id) is None:
        raise ValueError("Rescue refers to an unknown source expedition")
    if event and (injury_patient(event) != goal.target_id or event.location_id != params.get("rescue_site_id")
                  or event.record_id not in start.cause_event_ids):
        raise ValueError("Rescue evidence does not match the dispatch")


def rescue_source_run(world: Any, run: Any) -> Any:
    goal = run.objective
    if goal is None or goal.purpose != "rescue" or goal.status != "active":
        return None
    target = world.get_character_by_id(goal.target_id)
    source = world.get_adventure_by_id(target.active_adventure_id) if target and target.active_adventure_id else None
    return source if source is not None and source.adventure_id != run.adventure_id else None


def objective_participants(world: Any, run: Any) -> list[Any]:
    goal = run.objective
    if goal and goal.cargo and goal.cargo.medicine:
        return [world.get_character_by_id(goal.cargo.medicine.patient_id)]
    if goal is None or goal.purpose != "rescue":
        return []
    target = world.get_character_by_id(goal.target_id)
    if target is None:
        raise ValueError("Unknown rescue target")
    source = rescue_source_run(world, run)
    return [target, *([world.get_character_by_id(mid) for mid in source.member_ids] if source else [])]


def try_start_rescue(simulator: Any, candidates: list[Any]) -> bool:
    """One concrete emergency response per day, before the normal expedition lottery."""
    casualties = _unassigned_casualties(simulator.world)
    if not casualties:
        return False
    reports = _current_reports(simulator.world, casualties)
    candidates = [actor for actor in candidates if can_depart(actor, simulator.world, purpose="rescue")]
    for leader in sorted(candidates, key=lambda actor: (-actor.wisdom, actor.char_id)):
        if not can_depart(leader, simulator.world, leader=True, purpose="rescue"):
            continue
        targets = _targets(simulator.world, leader, casualties, reports)
        if not targets:
            continue
        reachable = {leader.location_id, *simulator.world.reachable_location_ids(leader.location_id)}
        for target, evidence in targets:
            if target.location_id not in reachable:
                continue
            members = [leader, *choose_companions(leader, candidates, 2, target=target)]
            dispatch_rescue(simulator, members, target, evidence)
            return True
    return False


def dispatch_rescue(sim: Any, members: list[Any], target: Any, evidence: str | None,
                    *, requested: bool = False, first_exit_id: str | None = None) -> Any:
    from ..adventure import AdventureRun, generate_adventure_id

    if first_exit_id is not None:
        if not requested or not evidence or not search_days(sim._adventure_interval()):
            raise ValueError("Road search requires a player order and time to search")
        check_exit(sim.world.get_event_by_id(evidence), first_exit_id)
    leader = members[0]
    run = AdventureRun(leader.char_id, leader.name, leader.location_id, target.location_id,
                       sim.world.year, adventure_id=generate_adventure_id(sim.id_rng),
                       member_ids=[member.char_id for member in members],
                       objective=AdventureObjective("rescue", RESCUE_PACE, target.char_id,
                                                    target.active_adventure_id, evidence,
                                                    first_exit_id=first_exit_id))
    sim._commit_adventure_start(run, members, requested=requested)
    return run
