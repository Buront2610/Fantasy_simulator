"""Linearise a closed, language-independent clause. No translated text is parsed."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Mapping

from .chronology import Stage
from .grammar_schema import ORDERS, SYNTAX_VALUES, SyntaxProfile, UtteranceFrame, require_key
from .naming import stable_seed


@dataclass(frozen=True)
class WordRequest:
    root: str
    features: tuple[str, ...] = ()
    literal: str = ""


def _slot(root: str, bindings: Mapping[str, str], features: tuple[str, ...] = ()) -> WordRequest:
    """All named slots are opaque forms, including places and modifiers."""
    if root.startswith("$"):
        return WordRequest(require_key(bindings.get(root[1:]), root), literal="name")
    return WordRequest(root, features)


def seeded_syntax(language_key: str) -> SyntaxProfile:
    # Fictional weights, not a downloaded typological data set.
    rng = random.Random(stable_seed(language_key, "syntax"))
    order = rng.choices(ORDERS, weights=(9, 8, 3, 2, 1, 1))[0]
    head_final = order.index("V") > order.index("O")
    return SyntaxProfile(
        clause_order=order,
        adjective_order=rng.choice(("adj_noun", "noun_adj")),
        genitive_order="gen_noun" if rng.random() < (0.8 if head_final else 0.3) else "noun_gen",
        adposition="post" if rng.random() < (0.85 if head_final else 0.2) else "pre",
        negation=rng.choice(SYNTAX_VALUES["negation"]),
    )


def syntax_at(stage: Stage) -> SyntaxProfile:
    syntax = seeded_syntax(stage.steps[0].key)
    for step in stage.steps:
        if step.change is None:
            syntax = step.language.syntax or syntax
        elif step.change.kind == "syntax":
            syntax = innovate(syntax, step.change.payload)
    return syntax


def innovate(profile: SyntaxProfile, payload: Mapping[str, str]) -> SyntaxProfile:
    if payload.keys() != {"parameter", "value"}:
        raise ValueError("Invalid syntax change fields")
    parameter, value = payload.get("parameter", ""), payload.get("value", "")
    if parameter == "drops_subject" and value in ("true", "false"):
        return replace(profile, drops_subject=value == "true")
    if parameter not in SYNTAX_VALUES or value not in SYNTAX_VALUES[parameter]:
        raise ValueError(f"Invalid syntax innovation: {parameter}={value}")
    return SyntaxProfile.from_dict({**vars(profile), parameter: value})


def _noun_phrase(frame: UtteranceFrame, role: str, syntax: SyntaxProfile,
                 bindings: Mapping[str, str]) -> list[WordRequest]:
    if role not in frame.roles:
        return []
    features = (("PL",) if role in frame.plural else ()) + (("ACC",) if role == "patient" else ())
    phrase = [_slot(frame.roles[role], bindings, features)]
    if title := frame.roles.get(role + "_title"):
        pos = 0 if syntax.adjective_order == "adj_noun" else len(phrase)
        phrase.insert(pos, _slot(title, bindings))
        if quote := frame.roles.get(role + "_quote"):
            # The visitor's word stays beside the local title, in either word order.
            original = _slot(quote, bindings)
            phrase.insert(pos + 1, WordRequest(f"‹{original.root}›", literal="quote"))
    if adj := frame.roles.get(role + "_adj"):
        phrase.insert(0 if syntax.adjective_order == "adj_noun" else len(phrase), _slot(adj, bindings))
    if gen := frame.roles.get(role + "_gen"):
        pos = 0 if syntax.genitive_order == "gen_noun" else len(phrase)
        phrase.insert(pos, _slot(gen, bindings, ("GEN",)))
    return phrase


def _predicate(frame: UtteranceFrame, syntax: SyntaxProfile) -> list[WordRequest]:
    phrase: list[WordRequest] = []
    if frame.predicate != "be" or syntax.copula == "verb":
        features = {"past": ("PST",), "present": (), "future": ("FUT",)}
        phrase = [WordRequest(frame.predicate, features[frame.tense])]
    if frame.polarity == "negative":
        phrase.insert(0 if syntax.negation == "particle_before_verb" else len(phrase), WordRequest("not"))
    return phrase


def linearize(frame: UtteranceFrame, syntax: SyntaxProfile, bindings: Mapping[str, str]) -> tuple[WordRequest, ...]:
    subject = "agent" if "agent" in frame.roles else "theme"
    omit = frame.implicit_subject and syntax.drops_subject
    items = {
        "S": [] if omit else _noun_phrase(frame, subject, syntax, bindings),
        "V": _predicate(frame, syntax),
        "O": _noun_phrase(frame, "patient", syntax, bindings),
    }
    for role, marker in (("instrument", "instrument_adposition"), ("place", "adposition")):
        if role in frame.roles:
            phrase = _noun_phrase(frame, role, syntax, bindings)
            if adposition := frame.roles.get(marker):
                phrase.insert(0 if syntax.adposition == "pre" else len(phrase), _slot(adposition, bindings))
            items["O"].extend(phrase)
    if adverb := frame.roles.get("adverb"):
        items["O"].append(_slot(adverb, bindings))
    requests = tuple(word for slot in syntax.clause_order for word in items[slot])
    if not requests:
        raise ValueError(f"Empty utterance: {frame.frame_key}")
    return requests
