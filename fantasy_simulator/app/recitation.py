"""One day of reading aloud, at a desk with access to the translation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..character_model.culture import local_culture
from ..chronicles.archive import Archive, Key
from ..chronicles.grammar import FRAMES, scribal_grammar
from ..chronicles.recital import RECITAL, SUMMARY, Recital, propose
from ..i18n import tr
from ..language.lexeme import DeletedRoot
from ..simulation.study_day import study_day
from ..world_language.regional import local_language
from .archive_visits import available_readers

if TYPE_CHECKING:
    from ..simulation import Simulator
    from ..world_event.models import WorldEventRecord


@dataclass(frozen=True)
class ReadingAloud:
    day: int
    name: str
    recital: Recital


def recitations(sim: Simulator, archive: Archive, key: Key) -> list[ReadingAloud]:
    world = sim.world
    definition = world._setting_bundle.world_definition
    if not definition.regional_annals or key not in archive.published or sim.get_pending_adventure_choices():
        return []
    language = archive.originals[key].tablet.language_key
    plans = []
    grammar = None
    for actor, site in available_readers(sim):
        plan = propose(archive, key, actor.char_id, site, actor.known_languages.get(language, 0))
        if not plan or not local_culture(definition, site):
            continue
        local = local_language(world, site)
        if not local:
            continue
        grammar = grammar or scribal_grammar(world)
        try:
            grammar.utterance(local, FRAMES["annals_recital"], year=world.year,
                              bindings=dict(person=actor.name, form=f"‹{plan.form}›"))
        except DeletedRoot:
            continue
        plans.append(ReadingAloud(sim.elapsed_days, actor.name, plan))
    return sorted(plans, key=lambda p: (-p.recital.before, p.name, p.recital.learner))


def recite(sim: Simulator, choice: ReadingAloud) -> WorldEventRecord:
    world = sim.world
    archive = Archive.current(world)
    if not isinstance(choice, ReadingAloud) or choice not in recitations(sim, archive, choice.recital.source):
        raise ValueError("Unavailable or stale recital")
    plan = choice.recital
    actor = world.get_character_by_id(plan.learner)
    if not actor:
        raise ValueError("Missing learner")
    params = dict(name=actor.name, location=world.location_name(plan.site), recital=plan.receipt(),
                  dialect=plan.dialect, player_action=True)
    with study_day(sim):
        event = sim._record_world_event(
            tr(SUMMARY, **params), kind=RECITAL, summary_key=SUMMARY, render_params=params,
            location_id=plan.site, primary_actor_id=actor.char_id, cause_event_ids=list(plan.sources),
        )
        if not event.tablets:
            raise ValueError("The recital could not be recorded")
        actor.known_languages[plan.language] = plan.after
        return event
