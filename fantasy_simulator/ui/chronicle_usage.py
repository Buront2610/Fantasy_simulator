"""Read a local word in the context of the language area and the journey that carried it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..chronicles.grammar import FRAMES, read_text, scribal_grammar
from ..chronicles.orthography import spell_names
from ..chronicles.word_routes import REGIONAL_WORDS, Usage
from ..i18n import get_locale, tr
from ..language.lexeme import DeletedRoot
from ..world_language.regional import local_language
from .chronicle_words import language

if TYPE_CHECKING:
    from ..chronicles.archive import Original
    from ..language.grammar import LanguageGrammar
    from ..world import World
    from .ui_context import UIContext


def _meaning(grammar: LanguageGrammar, root: str) -> str:
    definition = grammar.lexicon.roots[root]
    return (definition.gloss_ja if get_locale() == "ja" else "") or definition.gloss_en


def show_distribution(world: World, ctx: UIContext) -> None:
    usage = Usage.current(world)
    if not usage.origins:
        return
    grammar = scribal_grammar(world)
    words = {(usage.history[n - 1].language_key, usage.history[n - 1].payload["root_key"])
             for n in usage.origins.values()}
    for key, root in sorted(words):
        places: dict[str, list[str]] = {}
        for seed in usage.definition.site_seeds:
            site = seed.location_id
            if local_language(world, site) != key or not world.get_location_by_id(site):
                continue
            local = usage.speech(grammar, site, len(usage.history)).get(key, grammar)
            try:
                form = local.lexeme(key, root).surface
            except DeletedRoot:
                form = tr("chronicle.lost")
            places.setdefault(form, []).append(world.location_name(site))
        if len(places) > 1:
            ctx.out.print_highlighted(tr("chronicle.usage", language=language(world, key),
                                         meaning=_meaning(grammar, root)))
            for word, sites in places.items():
                ctx.out.print_wrapped(tr("chronicle.usage_at", word=word, places=" / ".join(sites)))


def _show_history(
    world: World, grammar: LanguageGrammar, item: Original, usage: Usage, root: str, ctx: UIContext,
) -> None:
    tablet = item.tablet
    local = grammar.retaining(tablet.retained)
    entry = local.lexeme(tablet.language_key, root, cursor=tablet.cursor)
    meaning = _meaning(grammar, root)
    if root in dict(tablet.retained):
        ctx.out.print_dim(tr("chronicle.kept", word=entry.surface, meaning=meaning))
        # Where the new term did arrive later, show when the local usage changed.
        index = dict(tablet.retained)[root] + 1
    else:
        stage = grammar.history.stage(tablet.language_key, cursor=tablet.cursor)
        index = stage.steps[entry.introduced].cursor
    chain = usage.itinerary(index, tablet.site_id)
    if not chain:
        return
    first = chain[0]
    home = first.render_params["from_location_id"] if first.kind == "route_reopened" else first.location_id
    if not home:
        raise ValueError("Missing site of first attestation")
    change = usage.history[index - 1]
    ctx.out.print_wrapped(tr("chronicle.borrowed_at", year=first.year, site=world.location_name(home),
                             word=change.payload["form"], meaning=meaning))
    for event in chain[1:]:
        ctx.out.print_dim(tr("chronicle.heard", year=event.year, name=event.render_params["name"],
                             origin=world.location_name(event.render_params["from_location_id"]),
                             target=world.location_name(event.render_params["to_location_id"])))


def show_local_usage(world: World, grammar: LanguageGrammar, item: Original, ctx: UIContext) -> None:
    tablet = item.tablet
    usage = Usage.current(world)
    frame = FRAMES[tablet.frame_key]
    for root in sorted(set(frame.roles.values()).intersection(REGIONAL_WORDS.values())):
        _show_history(world, grammar, item, usage, root, ctx)
    key = local_language(world, tablet.site_id)
    modern = usage.speech(grammar, tablet.site_id, len(usage.history)).get(key, grammar)
    try:
        if key and key != tablet.language_key:
            text = modern.utterance(key, frame, year=world.year, bindings=dict(tablet.names))
            surface = spell_names(modern, text).surface
            ctx.out.print_dim(tr("chronicle.descendant", language=language(world, key), surface=surface))
            return
        surface = read_text(modern, tablet, world.year, modern=True).surface
    except DeletedRoot:
        surface = tr("chronicle.lost")
    if surface != tablet.surface:
        ctx.out.print_dim(tr("chronicle.now", surface=surface))
