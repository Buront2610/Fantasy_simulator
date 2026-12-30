"""Inscribe on the canonical write path only. Loading never fabricates an old witness."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import json
from typing import TYPE_CHECKING

from ..character_model.culture import local_culture
from ..language.lexeme import DeletedRoot
from ..world_language.arrivals import validate_arrival
from ..world_language.directions import verify_message
from ..world_language.regional import language_at
from .accounts import PUBLICATION_KINDS, WRITERS, Account, is_publication
from .caravans import check_delivery, dispatch, journey_leg
from .circulation import carry_copy
from .copyists import deposit_on_return
from .evidence import validate_research
from .grammar import FRAMES, bound_clause, proposed_grammar, scribal_grammar
from .model import Tablet
from .orthography import spell_names
from .word_routes import REGIONAL_WORDS, Usage, carry_words

if TYPE_CHECKING:
    from ..content.setting_bundle_schema import WorldDefinition
    from ..language.grammar import LanguageGrammar
    from ..language.utterance import GlossedUtterance
    from ..world import World
    from ..world_event.models import WorldEventRecord


# Only immutable facts in the seal. Compaction may archive causes and UI
# summaries and descriptions may be localized independently of the tablets.
_FACTS = frozenset({
    "winner_faction_id", "loser_faction_id", "aggressor_faction_id", "target_faction_id",
    "new_faction_id", "old_faction_id", "old_name", "new_name", "from_location_id", "to_location_id",
    "route_id", "repair", "name", "target", "target_id", "child_id", "child", "name1", "name2", "rescuer", "loser",
    "chronicle", "medicine_speech", "arrival_speech", "lesson", "road_search", "consignment", "manuscript",
    "word_passage",
})


def _seal(event: WorldEventRecord, tablet: Tablet, text: GlossedUtterance) -> str:
    facts = {k: v for k, v in event.render_params.items() if k in _FACTS}
    if event.kind in ("adventure_medicine_given", "adventure_medicine_missed"):
        facts.update({k: event.render_params.get(k) for k in ("medicine", "patient", "reason", "before", "after")})
    # The literal clause is the witness cited by digs and studies, including earlier saves.
    # Check the written spelling separately so old citations survive a transcription fix.
    words = [(token.segments, token.root_keys, token.underlying) for token in text.tokens]
    data = (
        event.record_id, event.kind, event.year, event.month, event.day, event.absolute_day,
        event.primary_actor_id, event.secondary_actor_ids, event.location_id, facts,
        tablet.site_id, tablet.culture_key, tablet.place_name, tablet.language_key,
        tablet.frame_key, tablet.stage_id, text.surface, tablet.names, words,
        *((tablet.retained,) if tablet.retained else ()),
    )
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:24]


def _inscribe(
    world: World, grammar: LanguageGrammar, event: WorldEventRecord, account: Account, place_name: str,
) -> Tablet | None:
    definition = world._setting_bundle.world_definition
    culture = local_culture(definition, account.site_id)
    language = language_at(definition, grammar.history.history, account.site_id)
    if not culture or not language or not world.get_location_by_id(account.site_id):
        return None
    key = "annals_" + account.voice
    if key + "_dose" in FRAMES and {"remedy", "with_tool"} <= grammar.lexicon.roots.keys():
        key += "_dose"
    roots = set(FRAMES[key].roles.values())
    retained = (Usage.current(world).limits(grammar, language, account.site_id, roots)
                if roots.intersection(REGIONAL_WORDS.values()) else ())
    grammar = grammar.retaining(retained)
    if key == "annals_arrival":
        speech = event.render_params["arrival_speech"]
        try:
            local = grammar.lexeme(language, "traveller", year=event.year)
        except DeletedRoot:
            return None
        if speech["donor"] != language and speech["form"] != local.surface:
            key += "_quote"
            account = replace(account, names={**account.names, "word": speech["form"]})
    frame = FRAMES[key]
    roots = {frame.predicate, *(r for r in frame.roles.values() if not r.startswith("$"))}
    if not roots <= grammar.lexicon.roots.keys():
        return None
    try:
        text = grammar.utterance(language, frame, year=event.year, bindings=account.names)
    except DeletedRoot:
        return None
    surface = spell_names(grammar, text).surface
    tablet = Tablet(account.site_id, culture, text.language_key, text.frame_key, text.stage_id,
                    surface, place_name, tuple(sorted(account.names.items())), "draft", retained)
    return replace(tablet, seal=_seal(event, tablet, text))


def contemporary_accounts(world: World, event: WorldEventRecord) -> WorldEventRecord:
    if event.tablets:
        raise ValueError("Existing tablets can only be restored with their history")
    if "consignment" in event.render_params:
        raise ValueError("Market records must be issued on arrival")
    if "manuscript" in event.render_params:
        raise ValueError("Manuscripts must be copied on arrival")
    if "word_passage" in event.render_params:
        raise ValueError("Word passages must be recorded on arrival")
    if event.kind == "adventure_study_returned":
        return deposit_on_return(world, event)
    if event.kind == "journey":
        if leg := journey_leg(world, event):
            event = carry_copy(world, event, leg)
            event = carry_words(world, event, leg)
            carried = dispatch(world, event, leg)
            if "consignment" in carried.render_params:
                result = _deposit(world, carried)
                if len(result.tablets) == 2:
                    return result
        return event
    result = _deposit(world, event)
    if event.kind == "migrant_speech" and not result.tablets:
        # A lost root can prevent the founding inscription. Do not announce
        # a new dialect (or leave a pending split in an otherwise valid save).
        speech = event.render_params.get("arrival_speech")
        if isinstance(speech, dict) and "dialect" in speech:
            spoken = {k: v for k, v in speech.items() if k != "dialect"}
            return replace(result, render_params={**event.render_params, "arrival_speech": spoken}, cause_event_ids=[])
    return result


def _deposit(world: World, event: WorldEventRecord) -> WorldEventRecord:
    writer = WRITERS.get(event.kind)
    if writer is None or event.visibility != "public" or not event.location_id:
        return event
    if event.kind in PUBLICATION_KINDS and not is_publication(event):
        return event
    if event.year != world.year or not world._setting_bundle.world_definition.culture_rules:
        return event
    place = world.get_location_by_id(event.location_id)
    if not place:
        return event
    grammar = scribal_grammar(world)
    originals = {}
    for account in writer(world, event, event.location_id):
        if not account.site_id or account.site_id in originals or not all(account.names.values()):
            continue
        item = _inscribe(world, grammar, event, account, place.canonical_name)
        if item is not None:
            originals[account.site_id] = item
    return replace(event, tablets=tuple(originals.values())) if originals else event


def _verify_arrival(
    definition: WorldDefinition, grammar: LanguageGrammar, event: WorldEventRecord, tablet: Tablet,
) -> None:
    validate_arrival(definition, grammar, event)
    data = event.render_params["arrival_speech"]
    names = dict(tablet.names)
    if (event.kind != "migrant_speech" or len(event.tablets) != 1 or tablet.site_id != event.location_id
            or tablet.frame_key not in {"annals_arrival", "annals_arrival_quote"}
            or names.get("person") != event.render_params.get("name") or tablet.language_key != data["recipient"]):
        raise ValueError("Invalid record of an arrival")
    if tablet.frame_key == "annals_arrival_quote":
        title = grammar.retaining(tablet.retained).lexeme(tablet.language_key, "traveller", cursor=tablet.cursor)
        if (data["donor"] == tablet.language_key or names.get("word") != data["form"]
                or title.surface == data["form"]):
            raise ValueError("Unattested migrant quotation")


def _verify(
    world: World, definition: WorldDefinition, grammar: LanguageGrammar,
    event: WorldEventRecord, tablet: Tablet, usage: Usage, *, restoring: bool,
) -> Tablet:
    if not world.get_location_by_id(tablet.site_id):
        raise ValueError(f"Missing tablet site {tablet.site_id}")
    if event.kind == "migrant_speech" or tablet.frame_key == "annals_arrival_quote":
        _verify_arrival(definition, grammar, event, tablet)
    if event.kind in PUBLICATION_KINDS:
        if (not is_publication(event) or tablet.frame_key != "annals_reading"
                or tablet.culture_key != event.render_params["chronicle"].get("culture")):
            raise ValueError("Invalid commemoration of a reading")
    local = language_at(definition, grammar.history.history, tablet.site_id, cursor=tablet.cursor)
    if (not local or local != tablet.language_key
            or local_culture(definition, tablet.site_id) != tablet.culture_key):
        raise ValueError(f"Unknown tablet community at {tablet.site_id}")
    clause = bound_clause(grammar, tablet, event.year)
    roots = set(FRAMES[tablet.frame_key].roles.values())
    if usage.limits(grammar, local, tablet.site_id, roots, tablet.cursor) != tablet.retained:
        raise ValueError("Tablet does not match the vocabulary at this settlement")
    if clause.stage_id != tablet.stage_id or _seal(event, tablet, clause) != tablet.seal:
        raise ValueError(f"Invalid tablet text or source on {event.record_id}")
    spelling = spell_names(grammar, clause).surface
    if tablet.surface == spelling:
        return tablet
    if restoring and tablet.surface in (clause.surface, spell_names(grammar, clause, legacy=True).surface):
        # Only exact historical renderings may be upgraded, including earlier kana transcriptions.
        return replace(tablet, surface=spelling)
    raise ValueError(f"Invalid tablet text or source on {event.record_id}")


def _require_tablet_source(world: World, event: WorldEventRecord) -> None:
    if (event.kind not in WRITERS or event.visibility != "public" or event.year > world.year
            or not event.location_id or not world.get_location_by_id(event.location_id)):
        raise ValueError("Invalid source for contemporary tablet")


def _verify_deposit(
    world: World, grammar: LanguageGrammar, event: WorldEventRecord, usage: Usage, *, restoring: bool,
) -> None:
    _require_tablet_source(world, event)
    checked = tuple(_verify(world, usage.definition, grammar, event, tablet, usage, restoring=restoring)
                    for tablet in event.tablets)
    if restoring:
        event.tablets = checked


def validate_tablets(
    world: World, proposed: WorldDefinition | None = None, *, reset: bool = False, characters: bool = False,
    restoring: bool = False,
) -> None:
    """Check deposited evidence against the same history at save, load and setting edits."""
    grammar = None
    definition = proposed or world._setting_bundle.world_definition
    spent: set[tuple[str, int]] = set()
    usage = Usage(definition, [] if reset else world.language_evolution_history)
    for event in world.event_records:
        check_delivery(world, definition, event, spent)
        if "word_passage" in event.render_params:
            usage.check(world, event, characters=characters)
        if not event.tablets and "distress" not in event.render_params:
            usage.observe(event)
            continue
        if grammar is None:
            grammar = (scribal_grammar(world) if proposed is None
                       else proposed_grammar(proposed, [] if reset else world.language_evolution_history))
        if "distress" in event.render_params:
            verify_message(world, grammar, event)
        if event.tablets:
            _verify_deposit(world, grammar, event, usage, restoring=restoring)
        usage.observe(event)
    # Replay the reader's vocabulary from the beginning, not from today's distribution.
    validate_research(world, grammar, characters=characters, usage=Usage(definition, usage.history))
