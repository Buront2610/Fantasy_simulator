"""The proposal's route table, not equivalences guessed from the game state."""

from collections import Counter
from itertools import product

import pytest

from fantasy_simulator.content.setting_bundle import default_aethoria_bundle
from fantasy_simulator.millhaven.game import act, alternate_autumn, choices, delegate, new_game, preview_delegation
from fantasy_simulator.millhaven.model import APPRENTICES, FOREST, FRUIT, MILL, NOA, ROAD, YUL

ROUTES = tuple("".join(row) for row in product("MYJ", "MNJ", "MNYJ"))
EXPECTED_HARVESTS = {
    (True, True, False): 4, (True, False, True): 4, (True, False, False): 15,
    (False, True, True): 4, (False, True, False): 4, (False, False, True): 4, (False, False, False): 1,
}


def harvest(state, orders):
    for order in orders:
        state = act(state, order)
    return state


def external_answer(orders):
    dawn, rain, frost = orders
    barrels = sum(3 if order == "M" else 1 if order == "J" else 2 for order in orders)
    noa = ("dawn", *(("rain",) if rain in "NJ" else ()), *(("frost",) if frost in "NJ" else ()))
    yul = (*(("dawn",) if dawn in "YJ" else ()), "rain", *(("frost",) if frost in "YJ" else ()))
    cards = tuple(fruit for fruit, action in zip(("dawn", "rain", "frost"), orders) if action == "J")
    return barrels, noa, yul, cards


def check_festival(state, action, noa, yul, cards):
    finished = act(state, action)
    result = finished.festival
    assert finished.finished and finished.year == 319 and not choices(finished)
    assert finished.skills(NOA) == noa and finished.skills(YUL) == yul
    assert finished.person_site(NOA) == MILL and finished.person_site(YUL) == FOREST
    if action in APPRENTICES:
        performed = noa if action == NOA else yul
        assert result.performer == action and result.demonstrated == performed
        assert result.observed_full_process == ("pupil" if len(performed) == 3 else None)
        assert not result.copy_sites and not result.exhibited_card_ids
    else:
        assert not result.performer and not result.demonstrated and not result.observed_full_process
        assert result.copy_sites == ((MILL, FOREST) if action == "exhibit" else ())
        assert result.exhibited_card_ids == (tuple(f"card:{fruit}" for fruit in cards) if action == "exhibit" else ())
    with pytest.raises(ValueError):
        act(finished, action)


def test_all_36_harvests_and_132_festival_paths():
    initial = new_game()
    counts = Counter()
    festival_paths = card_branches = 0
    rows = []
    for orders in ROUTES:
        state = harvest(initial, orders)
        barrels, noa, yul, cards = external_answer(orders)
        assert state.total == barrels and state.sign == (barrels >= 6) and state.wages == max(0, barrels - 6)
        assert state.skills(NOA) == noa and state.skills(YUL) == yul
        assert tuple(card.fruit for card in state.cards) == cards
        assert tuple(row.year for row in state.pressings) == (305, 306, 307)
        assert len({row.fruit for row in state.pressings}) == 3
        assert all(row.barrels_sold + row.samples == 3 and row.witness == "terum" for row in state.pressings)
        expected_festival = (NOA, YUL, "exhibit", "empty") if cards else (NOA, YUL, "empty")
        assert choices(state) == expected_festival
        counts[state.sign, len(noa) == 3, len(yul) == 3] += 1
        card_branches += bool(cards)
        rows.append((barrels, len(noa) == 3, len(yul) == 3, len(cards)))
        for action in expected_festival:
            check_festival(state, action, noa, yul, cards)
            festival_paths += 1
    assert len(ROUTES) == 36 and counts == EXPECTED_HARVESTS
    assert festival_paths == 132 and card_branches == 24
    assert max(barrels for barrels, noa, yul, _ in rows if noa and yul) == 5
    assert len([row for row in rows if not any(
        other != row and all(a >= b for a, b in zip(other, row)) for other in rows
    )]) == 16


@pytest.mark.parametrize("prefix,expected", [("", "MNN"), ("Y", "YNN"), ("YN", "YNN"), ("JJ", "JJN")])
def test_delegation_is_same_orders_and_pauses_before_festival(prefix, expected):
    initial = harvest(new_game(), prefix)
    pending = preview_delegation(initial)
    taken = delegate(initial)
    assert "".join(pending) == expected[len(prefix):]
    assert taken.phase == "festival" and not taken.finished
    assert taken.pressings == harvest(new_game(), expected).pressings
    assert taken.delegation.first_autumn == len(prefix) + 1
    assert taken.delegation.orders == pending
    assert len(initial.pressings) == len(prefix)
    with pytest.raises(ValueError):
        delegate(taken)


def test_state_has_no_facsimile_skill_or_duplicate_practice():
    initial = new_game()
    assert choices(initial) == ("M", "Y", "J")
    with pytest.raises(ValueError):
        act(initial, "N")
    state = act(initial, "J")
    row = state.pressings[0]
    assert [item.apprentice for item in row.lessons] == [YUL]
    assert row.card.authors == (NOA, YUL)
    assert state.lessons(NOA)[0].year is None
    assert state.lessons(YUL)[-1].entry == "harvest:1"
    assert state.lessons(YUL)[-1].year == 305
    assert choices(state) == ("M", "N", "J")
    finish = harvest(state, "MM")
    exhibited = act(finish, "exhibit")
    assert exhibited.skills(YUL) == ("dawn", "rain") and "frost" not in exhibited.skills(NOA)
    assert not exhibited.festival.observed_full_process


def test_same_seven_barrels_different_places_and_comparison():
    state = new_game()
    local = harvest(state, "MNN")
    woodland = harvest(state, "YMY")
    assert local.total == woodland.total == 7 and local.sign and woodland.sign
    assert local.skills(NOA) == woodland.skills(YUL) == FRUIT
    assert local.skills(YUL) != FRUIT and woodland.skills(NOA) != FRUIT
    pending = harvest(state, "YN")
    with pytest.raises(ValueError):
        alternate_autumn(pending, 2)
    complete = act(harvest(pending, "J"), "exhibit")
    before = complete.to_dict()
    comparison = alternate_autumn(complete, 2)
    assert [(order, branch.total, branch.sign) for order, branch in comparison] == [
        ("M", 7, True), ("N", 6, True), ("Y", 6, True), ("J", 5, False),
    ]
    assert complete.to_dict() == before


def test_locations_and_language_came_from_the_existing_setting():
    bundle = default_aethoria_bundle()
    world = bundle.world_definition
    sites = {site.location_id: site for site in world.site_seeds}
    assert sites[MILL].language_key == "aethic_common" and sites[FOREST].language_key == "sindral"
    route, = (edge for edge in world.route_seeds if edge.route_id == ROAD)
    assert {route.from_site_id, route.to_site_id} == {MILL, FOREST}
    texts = new_game().texts
    assert [oath.surface for oath in texts.oaths] == ["gacit fulis nuduw bodugid", "di rer lia da sis ne asas"]
    assert [heading.forms for heading in texts.headings] == [("fo", "asmer"), ("nut", "adnia"), ("waf", "niaiv")]
    assert [heading.root for heading in texts.headings] == ["dawn", "rain", "cold"]
