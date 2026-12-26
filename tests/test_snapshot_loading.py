"""Loading a save is an explicit UI action, distinct from in-memory replay."""

from __future__ import annotations

from copy import copy
from types import SimpleNamespace

import pytest

from fantasy_simulator.i18n import get_locale, set_locale, tr
from fantasy_simulator.persistence.migrations import UnsupportedSaveVersion
from fantasy_simulator.persistence.save_load import (
    _load_failure,
    load_simulation,
    load_simulation_with_reason,
    save_simulation,
)
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.simulation.timeline_seasons import SEASONAL_ATTRIBUTES
from fantasy_simulator.ui.render_backend import PrintRenderBackend
from fantasy_simulator.ui.screen_persistence import _load_simulation_snapshot
from fantasy_simulator.world import World


@pytest.fixture(autouse=True)
def restore_locale():
    original = get_locale()
    yield
    set_locale(original)


def test_dictionary_replay_does_not_switch_ui_locale_but_opening_a_file_does(tmp_path) -> None:
    set_locale("ja")
    sim = Simulator(World(), seed=1)
    path = tmp_path / "ja.json"
    payload = sim.to_dict()
    assert save_simulation(sim, str(path))
    set_locale("en")
    Simulator.from_dict(payload)
    assert get_locale() == "en"
    assert load_simulation(str(path)) is not None
    assert get_locale() == "ja"


def test_all_normal_seasonal_fields_roundtrip() -> None:
    assert SEASONAL_ATTRIBUTES == {"danger", "traffic", "mood", "road_condition"}
    sampled = set()
    for month in (1, 4, 7, 10):
        sim = Simulator(World(), seed=17)
        sim._apply_seasonal_modifiers(month)
        deltas = sim.to_dict()["active_seasonal_deltas"]
        sampled.update(entry["attribute"] for entry in deltas)
        restored = Simulator.from_dict(sim.to_dict())
        assert restored.to_dict()["active_seasonal_deltas"] == deltas
        sim._revert_seasonal_modifiers()
        restored._revert_seasonal_modifiers()
        assert restored.world.to_dict()["grid"] == sim.world.to_dict()["grid"]
    assert sampled == SEASONAL_ATTRIBUTES


@pytest.mark.parametrize("bad", [
    None, {}, ["danger"], [{"attribute": "danger"}],
    {"location_id": "missing"}, {"location_id": ""}, {"attribute": "id"}, {"attribute": []},
    {"applied_delta": "1"}, {"applied_delta": True}, {"applied_delta": 1.5}, {"applied_delta": None},
    {"applied_delta": 101}, {"applied_delta": -101},
])
def test_corrupt_seasonal_reversals_are_not_silently_dropped_or_coerced(bad) -> None:
    sim = Simulator(World(), seed=17)
    sim._apply_seasonal_modifiers(1)
    state = sim.to_dict()
    if isinstance(bad, dict) and bad:
        state["active_seasonal_deltas"][0].update(bad)
    else:
        state["active_seasonal_deltas"] = bad
    with pytest.raises(ValueError, match="seasonal"):
        Simulator.from_dict(state)


def test_seasonal_reversions_must_apply_exactly_once_to_the_live_site() -> None:
    sim = Simulator(World(), seed=17)
    sim._apply_seasonal_modifiers(1)
    state = sim.to_dict()
    entries = state["active_seasonal_deltas"]
    entries.append(dict(entries[0]))
    with pytest.raises(ValueError, match="seasonal"):
        Simulator.from_dict(state)
    del state["active_seasonal_deltas"]
    assert Simulator.from_dict(state).to_dict()["active_seasonal_deltas"] == []

    loc, attr, delta = sim._active_seasonal_deltas[0]
    sim._active_seasonal_deltas.append((loc, attr, delta))
    with pytest.raises(ValueError, match="seasonal"):
        sim.to_dict()
    sim._active_seasonal_deltas.pop()
    for invalid in ((copy(loc), attr, delta), (loc, attr, True), (loc, "id", 1), (None, attr, delta)):
        sim._active_seasonal_deltas[0] = invalid
        with pytest.raises(ValueError, match="seasonal"):
            sim.to_dict()


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_missing_file_is_not_reported_as_damaged(tmp_path, capsys, locale) -> None:
    set_locale(locale)
    path = str(tmp_path / "not-yet-saved.json")
    assert load_simulation_with_reason(path) == (None, "missing")
    assert load_simulation(path) is None
    ctx = SimpleNamespace(inp=SimpleNamespace(read_line=lambda _: path, pause=lambda: None))
    ctx.out = PrintRenderBackend()
    assert _load_simulation_snapshot(ctx=ctx) is None
    output = capsys.readouterr().out
    assert tr("load_error_missing") in output
    assert tr("load_error_corrupted") not in output


def test_load_error_categories_and_translations_are_distinct() -> None:
    for locale in ("ja", "en"):
        set_locale(locale)
        errors = (
            FileNotFoundError(), PermissionError(), IsADirectoryError(), OSError(),
            UnsupportedSaveVersion(), ValueError(),
        )
        keys = [f"load_error_{_load_failure(exc)}" for exc in errors]
        assert len({tr(key) for key in keys}) == len(errors)
        assert all(tr(key) != key for key in keys)
