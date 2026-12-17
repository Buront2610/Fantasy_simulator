"""Pure choices and transitions; the terminal and JSON are adapters."""

from __future__ import annotations

from dataclasses import replace

from .evidence import HistoricalTexts, compose
from .model import (
    APPRENTICES, BARRELS, FIRST_YEAR, FOREST, FRUIT, MASTER, MILL, NOA, ORDERS, PUPIL,
    FESTIVAL_ACTIONS, BilingualCard, Delegation, Festival, Lesson, Millhaven, Pressing,
)


def new_game(texts: HistoricalTexts | None = None) -> Millhaven:
    return Millhaven(texts if texts is not None else compose(FIRST_YEAR))


def choices(state: Millhaven) -> tuple[str, ...]:
    if state.finished:
        return ()
    if state.retired:
        return tuple(action for action in FESTIVAL_ACTIONS if action != "exhibit" or state.cards)
    return tuple(action for action, workers in ORDERS.items()
                 if action in ("M", "J") or state.phase not in state.skills(workers[0]))


def _press(state: Millhaven, order: str) -> Millhaven:
    fruit, year = state.phase, state.year
    workers, sold = ORDERS[order], BARRELS[order]
    index = len(state.pressings)
    entry = f"harvest:{index + 1}"
    learners = tuple(who for who in workers if who in APPRENTICES and fruit not in state.skills(who))
    lessons = tuple(Lesson(who, fruit, year, MASTER, entry, "compare" if order == "J" else "practice")
                    for who in learners)
    card = None
    if order == "J":
        label = state.texts.headings[index]
        card = BilingualCard(f"card:{fruit}", fruit, year, MILL, APPRENTICES, label.root, label.forms, label.notes)
    row = Pressing(entry, year, fruit, order, workers, MASTER, sold, 3 - sold, lessons, card)
    return replace(state, pressings=(*state.pressings, row))


def _allocate_festival(state: Millhaven, order: str) -> Millhaven:
    if order in APPRENTICES:
        performed = state.skills(order)
        result = Festival(order, order, performed, PUPIL if performed == FRUIT else None)
    elif order == "exhibit":
        result = Festival(order, exhibited_card_ids=tuple(card.card_id for card in state.cards),
                          copy_sites=(MILL, FOREST))
    else:
        result = Festival(order)
    return replace(state, festival=result)


def act(state: Millhaven, order: str) -> Millhaven:
    if order not in choices(state):
        raise ValueError("That order is not available now")
    return _allocate_festival(state, order) if state.retired else _press(state, order)


def preview_delegation(state: Millhaven) -> tuple[str, ...]:
    """Terum chooses the local apprentice when possible; no joint presses."""
    if state.retired:
        return ()
    return tuple("N" if fruit not in state.skills(NOA) else "M" for fruit in FRUIT[len(state.pressings):])


def delegate(state: Millhaven) -> Millhaven:
    orders = preview_delegation(state)
    if not orders:
        raise ValueError("The festival cannot be delegated")
    delegation = Delegation(len(state.pressings) + 1, orders)
    for order in orders:
        state = act(state, order)
    return replace(state, delegation=delegation)


def alternate_autumn(state: Millhaven, index: int) -> tuple[tuple[str, Millhaven], ...]:
    """After the festival only: hold other recorded orders fixed, never overwrite."""
    if not state.finished or not 0 <= index < len(FRUIT):
        raise ValueError("Autumn comparison is only available after the festival")
    baseline = new_game(state.texts)
    for previous in state.pressings[:index]:
        baseline = act(baseline, previous.order)
    rows = []
    for order in choices(baseline):
        branch = act(baseline, order)
        for later in state.pressings[index + 1:]:
            branch = act(branch, later.order)
        rows.append((order, branch))
    return tuple(rows)
