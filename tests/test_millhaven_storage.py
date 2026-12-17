"""The four decisions, their evidence, and explicit cross-format isolation."""

import json
from itertools import product

import pytest

from fantasy_simulator.grey_pass.game import new_game as new_grey_pass
from fantasy_simulator.i18n import get_locale, set_locale
from fantasy_simulator.millhaven import storage
from fantasy_simulator.millhaven.game import act, choices, delegate, new_game
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World


def _walk(state):
    yield state
    for order in choices(state):
        yield from _walk(act(state, order))


def test_all_181_checkpoints_roundtrip_with_cross_language_continue(tmp_path):
    save_path = tmp_path / "millhaven.json"
    previous = get_locale()
    count = 0
    try:
        for state in _walk(new_game()):
            save_locale, read_locale = (("ja", "en") if count % 2 == 0 else ("en", "ja"))
            set_locale(save_locale)
            storage.save(state, save_path)
            before = save_path.read_bytes()
            set_locale(read_locale)
            resumed = storage.load(save_path)
            storage.save(resumed, save_path)
            assert resumed.to_dict() == state.to_dict() and save_path.read_bytes() == before
            assert choices(resumed) == choices(state)
            count += 1
    finally:
        set_locale(previous)
    assert count == 181


@pytest.mark.parametrize("first", ["M", "Y", "J"])
def test_saved_delegation_replays_same_remaining_autumns(tmp_path, first):
    start = act(new_game(), first)
    final = delegate(start)
    path = tmp_path / "delegated.json"
    storage.save(final, path)
    restored = storage.load(path)
    assert restored.delegation == final.delegation
    assert restored.phase == "festival" and restored.total == final.total


@pytest.mark.parametrize("artifact", ["world", "grey_pass", "document"])
def test_refuse_to_replace_unrelated_save_or_document(tmp_path, artifact):
    if artifact == "world":
        contents = Simulator(World(), seed=17).to_dict()
    elif artifact == "grey_pass":
        contents = new_grey_pass().to_dict()
    else:
        contents = {"notes": "Someone's saved work"}
    path = tmp_path / "unrelated.json"
    before = json.dumps(contents).encode()
    path.write_bytes(before)
    with pytest.raises(ValueError):
        storage.load(path)
    with pytest.raises(ValueError):
        storage.save(new_game(), path)
    assert path.read_bytes() == before


def test_frost_breakpoint_can_take_each_option_without_mutating_original(tmp_path):
    before = act(act(new_game(), "Y"), "N")
    path = tmp_path / "frost.json"
    storage.save(before, path)
    original = path.read_bytes()
    from_copies = [act(storage.load(path), action) for action in "MNYJ"]
    assert [state.total for state in from_copies] == [7, 6, 6, 5]
    assert path.read_bytes() == original


@pytest.mark.parametrize("i,j", tuple(product(("total", "phase"), (2, "finished"))))
def test_replay_detects_inconsistent_summary(i, j):
    state = act(new_game(), "J").to_dict()
    assert state[i] != j
    state[i] = j
    with pytest.raises(ValueError):
        storage.from_dict(state)


def test_replay_detects_inconsistent_credit_and_card_year():
    state = act(new_game(), "J").to_dict()
    state["pressings"][0]["lessons"][0]["apprentice"] = "noa"
    with pytest.raises(ValueError):
        storage.from_dict(state)
    state = act(new_game(), "J").to_dict()
    state["pressings"][0]["card"]["year"] = 319
    with pytest.raises(ValueError):
        storage.from_dict(state)


def test_restoration_preserves_attested_forms_and_notes_without_regeneration(monkeypatch):
    initial = new_game()
    state = act(initial, "J")
    snapshot = state.to_dict()

    def forbidden(_):
        pytest.fail("Loading must not generate language")

    monkeypatch.setattr("fantasy_simulator.millhaven.game.compose", forbidden)
    restored = storage.from_dict(snapshot)
    assert restored.texts.to_dict() == initial.texts.to_dict()
    assert restored.cards[0].notes == state.cards[0].notes
