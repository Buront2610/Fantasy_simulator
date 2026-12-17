"""Localized projections. Looking at the ledger never advances an autumn."""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from ..i18n import get_locale, tr
from ..world_map.display_width import display_width
from .evidence import INTERPRETATIONS, LANGUAGES
from .game import act, alternate_autumn, choices, preview_delegation
from .model import (
    APPRENTICES, DEATH_YEAR, FESTIVAL_ACTIONS, FOREST, FRUIT, LU, MASTER, MILL, ORDERS,
    RETIREMENT_YEAR, ROAD, SIGN_TARGET, BilingualCard, Millhaven, Pressing,
)

PRESS_KEYS = dict(zip(ORDERS, "1234"))
FESTIVAL_KEYS = dict(zip(FESTIVAL_ACTIONS, "1234"))


def wrap(line: str, width: int) -> Iterator[str]:
    """Fold by terminal cells and prefer word boundaries; never clip a consequence."""
    width = max(2, width)
    while display_width(line) > width:
        size = boundary = 0
        for index, char in enumerate(line):
            size += display_width(char)
            if size > width:
                break
            if char.isspace():
                boundary = index + 1
        cutoff = boundary or max(1, index)
        yield line[:cutoff].rstrip()
        line = line[cutoff:].lstrip()
    yield line


def _list(found: Iterable[str]) -> str:
    return tr("mill.list_sep").join(found) or tr("mill.none")


def name(who: str) -> str:
    return tr(f"mill.person.{who}")


def _fruit(key: str) -> str:
    return tr(f"mill.fruit.{key}")


def fruit_list(keys: Iterable[str]) -> str:
    return _list(_fruit(key) for key in keys)


def _missing(state: Millhaven, who: str) -> tuple[str, ...]:
    return tuple(key for key in FRUIT if key not in state.skills(who))


def _skill_line(state: Millhaven, who: str) -> str:
    known = state.skills(who)
    skills = tr("mill.list_sep").join(_fruit(fruit) if fruit in known else tr("mill.skill_gap") for fruit in FRUIT)
    return tr("mill.skills", person=name(who), skills=skills)


def opening() -> list[str]:
    return [tr(f"mill.open.{line}", threshold=SIGN_TARGET) for line in range(1, 8)]


def command_keys(state: Millhaven) -> dict[str, str]:
    keymap = FESTIVAL_KEYS if state.retired else PRESS_KEYS
    return {keymap[action]: action for action in choices(state)}


def _press_offer(state: Millhaven, order: str) -> list[str]:
    key = PRESS_KEYS[order]
    if order not in choices(state):
        return [f"{key} — {tr('mill.known', person=name(ORDERS[order][0]))}"]
    forecast = act(state, order)
    row = forecast.pressings[-1]
    head = tr("mill.offer", number=key, label=tr(f"mill.order.{order}"), sold=row.barrels_sold, total=forecast.total)
    effect = (tr("mill.gives", people=_list(name(item.apprentice) for item in row.lessons), fruit=_fruit(row.fruit))
              if row.lessons else tr("mill.no_practice"))
    impacts = [effect]
    if row.card:
        impacts.append(tr("mill.new_card"))
    if forecast.retired:
        impacts.append(tr("mill.keep" if forecast.sign else "mill.lose"))
    return [head, "  " + " / ".join(impacts)]


def _autumn_board(state: Millhaven) -> list[str]:
    index = len(state.pressings)
    fruit = _fruit(state.phase)
    who = _list(name(person) for person in APPRENTICES if state.phase in _missing(state, person))
    return [
        tr("mill.autumn", year=state.year, index=index + 1, fruit=fruit),
        tr("mill.contract", count=state.total, target=SIGN_TARGET, remaining=fruit_list(FRUIT[index + 1:])),
        *(_skill_line(state, actor) for actor in APPRENTICES),
        tr("mill.lapse", people=who, fruit=fruit),
        *(line for order in ORDERS for line in _press_offer(state, order)),
        tr("mill.delegate", number=PRESS_KEYS[preview_delegation(state)[0]]),
        tr("mill.delegate_policy"),
    ]


def delegation_lines(state: Millhaven) -> list[str]:
    rows = [tr("mill.delegate_policy")]
    for index, order in enumerate(preview_delegation(state), len(state.pressings)):
        rows.append(tr("mill.delegate_step", year=state.year + index - len(state.pressings), fruit=_fruit(FRUIT[index]),
                       label=tr(f"mill.order.{order}"),
                       reason=tr("mill.delegate_master" if order == "M" else "mill.delegate_local")))
    return rows


def _festival_offer(state: Millhaven, action: str) -> list[str]:
    key = FESTIVAL_KEYS[action]
    if action not in choices(state):
        return [f"{key} — {tr('mill.fest.no_cards')}"]
    first = f"{key} {tr(f'mill.fest.{action}')}"
    if action in APPRENTICES:
        effect = tr("mill.fest.known", known=fruit_list(state.skills(action)))
        missing = _missing(state, action)
        if missing:
            effect += " / " + tr("mill.fest.missing", missing=fruit_list(missing))
    elif action == "exhibit":
        effect = tr("mill.fest.copy")
    else:
        effect = tr("mill.fest.keep")
    return [first, f"  {effect}"]


def _festival_board(state: Millhaven) -> list[str]:
    return [tr("mill.festival", year=state.year), tr("mill.festival_question"), tr("mill.slot"), *summary(state),
            *(line for action in FESTIVAL_ACTIONS for line in _festival_offer(state, action))]


def board(state: Millhaven, width: int) -> list[str]:
    if state.finished:
        lines = [tr("mill.epilogue", year=state.year), tr("mill.keys_compare")]
    else:
        lines = _festival_board(state) if state.retired else _autumn_board(state)
    lines.extend((tr("mill.keys"), tr("mill.keys_people")))
    return [part for line in lines for part in wrap(line, width)]


def summary(state: Millhaven) -> list[str]:
    noa, yul = APPRENTICES
    return [
        tr("mill.sign.yes" if state.sign else "mill.sign.no", total=state.total, wages=state.wages),
        tr("mill.village.full" if state.skills(noa) == FRUIT else "mill.village.partial",
           known=fruit_list(state.skills(noa)), missing=fruit_list(_missing(state, noa))),
        tr("mill.forest.full" if state.skills(yul) == FRUIT else "mill.forest.partial",
           known=fruit_list(state.skills(yul))),
        tr("mill.cards", fruits=fruit_list(card.fruit for card in state.cards)),
    ]


def _festival_ledger(state: Millhaven) -> list[str]:
    festival = state.festival
    if festival is None:
        return []
    if festival.performer:
        performed = festival.demonstrated
        rows = [tr("mill.held", person=name(festival.performer), known=fruit_list(performed))]
        missing = _missing(state, festival.performer)
        if missing:
            rows.append(tr("mill.unlearned", missing=fruit_list(missing)))
        if festival.observed_full_process:
            rows.append(tr("mill.observed"))
        return rows
    return [tr("mill.exhibited" if festival.exhibited_card_ids else "mill.empty")]


def epilogue(state: Millhaven) -> list[str]:
    if not state.finished:
        return []
    rows = [tr("mill.epilogue", year=state.year), *summary(state), *_festival_ledger(state)]
    if all(item.order == "M" for item in state.pressings):
        rows.extend((tr("mill.end.mmm.1"), tr("mill.end.mmm.2")))
    if state.festival and "card:frost" in state.festival.exhibited_card_ids and not state.sign:
        rows.extend((tr("mill.end.frost.1"), tr("mill.end.frost.2")))
    return rows


def map_lines(state: Millhaven) -> list[str]:
    mill, forest = tr("mill.mill"), tr("mill.forest")
    cast = (MASTER, *APPRENTICES, LU)
    sign = "pending" if not state.retired else "yes" if state.sign else "no"
    village = _list(name(who) for who in cast if state.person_site(who) == MILL)
    woodland = _list(name(who) for who in cast if state.person_site(who) == FOREST)
    rows = [
        tr("mill.map"),
        tr("mill.map_link", mill=mill, forest=forest, road=ROAD),
        tr("mill.map_craft", place=mill, people=village),
        tr(f"mill.map_sign.{sign}"),
        tr("mill.map_forest", place=forest, people=woodland),
    ]
    rows.extend(tr("mill.map_skills", person=name(who), skills=fruit_list(state.skills(who))) for who in APPRENTICES)
    if state.festival and state.festival.copy_sites:
        rows.append(tr("mill.map.copies"))
    return rows


def oath_lines(state: Millhaven) -> list[str]:
    rows = [tr("mill.oaths")]
    for oath in state.texts.oaths:
        rows.append(tr("mill.oath.title", language=tr(f"mill.language.{oath.language_key}"), year=oath.year))
        rows.extend(oath.lines(get_locale()))
    rows.extend(tr(key) for _, key in INTERPRETATIONS)
    rows.append(tr("mill.oath.limit"))
    return rows


def _card_lines(card: BilingualCard) -> list[str]:
    rows = [tr("mill.card.title", year=card.year, fruit=_fruit(card.fruit), root=tr(f"mill.root.{card.root}")),
            tr("mill.card.subtitle")]
    for author, language, form, note in zip(card.authors, LANGUAGES, card.captions, card.notes):
        rows.append(tr("mill.card.note", person=name(author), language=tr(f"mill.language.{language}"),
                       form=form, note=note.ja if get_locale() == "ja" else note.en))
    return rows


def record_lines(row: Pressing) -> list[str]:
    return [
        tr("mill.journal.entry", index=row.record_id.split(":")[1], year=row.year, fruit=_fruit(row.fruit),
           people=_list(name(who) for who in row.pressers), sold=row.barrels_sold, samples=row.samples),
        tr("mill.journal.study", people=_list(name(item.apprentice) for item in row.lessons)),
    ]


def succession_lines() -> list[str]:
    return [tr("mill.retire", year=RETIREMENT_YEAR), tr("mill.death", year=DEATH_YEAR)]


def journal(state: Millhaven) -> list[str]:
    rows = [tr("mill.journal")]
    if not state.pressings:
        return [*rows, tr("mill.journal.empty")]
    if state.delegation is not None:
        rows.append(tr("mill.journal.delegated", index=state.delegation.first_autumn))
    for row in state.pressings:
        rows.extend(record_lines(row))
        if row.card:
            rows.extend(_card_lines(row.card))
    if state.retired:
        rows.extend([*succession_lines(), *summary(state), *_festival_ledger(state)])
    return rows


def lessons(state: Millhaven, who: str) -> list[str]:
    rows = [tr("mill.lessons", person=name(who))]
    for lesson in state.lessons(who):
        fruit = _fruit(lesson.fruit)
        if lesson.entry is None or lesson.witness is None:
            rows.append(tr("mill.before", fruit=fruit))
        else:
            rows.append(tr("mill.lesson", fruit=fruit, year=lesson.year, witness=name(lesson.witness),
                           method=tr(f"mill.method.{lesson.method}"), index=lesson.entry.split(":")[1]))
    return rows


def comparison(state: Millhaven, index: int) -> list[str]:
    rows = [tr("mill.compare.title")]
    for order, branch in alternate_autumn(state, index):
        label = tr(f"mill.order.{order}")
        if order == state.pressings[index].order:
            label += " " + tr("mill.compare.original")
        noa, yul = (tr("mill.complete") if branch.skills(who) == FRUIT else fruit_list(branch.skills(who))
                    for who in APPRENTICES)
        rows.append(tr("mill.compare.line", label=label, total=branch.total,
                       sign=tr("mill.keep" if branch.sign else "mill.lose"), noa=noa, yul=yul,
                       cards=fruit_list(card.fruit for card in branch.cards)))
    return rows
