"""Adversarial and end-to-end exercises for the Two Gates campaign."""

from __future__ import annotations

import json
import os
from pathlib import Path
import random
from string import Formatter
import subprocess
import sys

import pytest

from fantasy_simulator.assets.ledger import AssetLedger
from fantasy_simulator.grey_pass import act, choices, load, new_game, save
from fantasy_simulator.grey_pass import evidence, roads, storage, views
from fantasy_simulator.grey_pass.model import (
    ABBEY, BRIDGE, COPY, INLAY, PASS, REGISTER, SILVER, STONE, TOLL, TRIAGE, WINTER, GreyPass,
)
from fantasy_simulator.i18n import get_locale, set_locale
from fantasy_simulator.i18n.grey_pass import GREY_PASS_EN, GREY_PASS_JA


SUCCESS = "pledge elder wait rub wait survey wait wait repair wait rescue freight watch"
DEPOSIT = "deposit elder wait rub wait survey wait wait"


@pytest.fixture(autouse=True)
def localize():
    original = get_locale()
    set_locale("en")
    yield
    set_locale(original)


def play(commands: str, state: GreyPass | None = None) -> GreyPass:
    if state is None:
        state = new_game()
    for command in commands.split():
        act(state, command)
    return state


def test_pre_discovery_views_never_reveal_or_unlock_the_original():
    game = new_game()
    before = game.to_dict()
    for locale in ("ja", "en"):
        set_locale(locale)
        for page in (views.archive, views.board, views.observer, views.map_lines, views.journal):
            rendered = "\n".join(page(game))
            assert "talain" not in rendered
            assert "tala-in" not in rendered
            assert STONE not in rendered
            assert "gp." not in rendered
    assert set(game.sources) == {COPY, REGISTER}
    assert game.sources[COPY].made == 280 and game.sources[COPY].found == 300
    assert game.sources[REGISTER].made == 300
    assert game.readings[0].site_id == TOLL and not game.candidate
    for invalid in ("study!", "99", "survey", "repair", "rub", "rescue", ""):
        with pytest.raises(ValueError):
            act(game, invalid)
    assert game.to_dict() == before


def test_language_skill_and_custody_matter_but_a_local_is_an_alternative():
    game = new_game()
    game.people["scholar"].known_languages["khazic"] = 30
    assert "study" not in choices(game)
    game.people["scholar"].known_languages["khazic"] = 95
    game.people["scholar"].location_id = TOLL
    assert "study" not in choices(game)
    game.people["scholar"].location_id = PASS
    game.assets.move_artifact(COPY, roads.character("scholar"), roads.site(TOLL),
                              operation_id="leave", tick=0, reason="transferred")
    assert "study" not in choices(game)
    play("elder wait", game)
    assert game.readings[-1].confidence == "hearsay"
    assert "survey" in choices(game)
    assert "rub" not in choices(game)
    assert game.routes[BRIDGE].blocked


def test_damaged_copy_and_original_share_one_witness_while_the_tax_roll_is_distinct():
    game = play("study wait")
    assert game.day == 4 and choices(game)["survey"].days == 5
    assert "talain" not in "\n".join(views.archive(game))
    assert game.readings[-1].interpretation == "past"
    play("rub wait", game)
    assert game.sources[STONE].made == 100 and game.sources[STONE].found == 305
    assert game.sources[STONE].attested_site == PASS
    assert game.sources[REGISTER].attested_site == TOLL
    assert game.sources[STONE].name == game.sources[REGISTER].name == "Akar"
    assert game.sources[COPY].copied_from == STONE
    assert game.assets.artifacts[STONE].kind == "lore_fragment"
    assert game.assets.artifacts[STONE].inscription_stage == game.texts.stone.stage_id
    assert game.assets.artifacts[COPY].inscription.startswith("…")
    archive = "\n".join(views.archive(game))
    for part in ("2 document", "1 independent", "talain kaz barma katuta", "bar-ma", "close-PST",
                 "zumik mirata grimma war gi", "pal", "parma", "var", "war"):
        assert part in archive
    assert choices(game)["survey"].days == 2
    assert game.routes[BRIDGE].blocked and "repair" not in choices(game)


def test_closed_loop_save_after_each_order_and_reopen_without_regeneration(tmp_path, monkeypatch):
    game = new_game()
    original = game.texts.stone
    path = tmp_path / "gates.json"

    def forbidden(*args, **kwargs):
        pytest.fail("An existing inscription was generated again")

    monkeypatch.setattr(evidence, "compose", forbidden)
    for order in SUCCESS.split():
        act(game, order)
        save(game, path)
        resumed = load(path)
        assert resumed.to_dict() == game.to_dict()
        game = resumed
    assert game.finished and not choices(game)
    assert game.events["supply"].day == 9 and game.events["repair"].day == 11
    assert game.events["rescue"].day == 19 and game.events["freight"].day == WINTER
    assert game.events["decade"].year == 315 and game.events["succession"].year == 335
    assert game.trips["rescue"].route_ids == (BRIDGE,) and game.trips["freight"].route_ids == (BRIDGE,)
    assert game.people["patient"].has_relation_tag("medic", "rescuer")
    assert game.people["patient"].get_relationship("medic") > 0
    assert game.people["pupil"].has_relation_tag("scholar", "mentor")
    assert game.lesson and game.lesson.reading.source_id == STONE
    assert game.people["pupil"].known_languages["khazic"] == 80
    assert not game.people["scholar"].alive
    assert game.assets.artifacts[COPY].custodian == roads.character("pupil")
    assert game.texts.stone == original and game.readings[-1].year == 335
    assert "talain kaz barma katuta" in "\n".join(views.lecture(game))
    assert game.events["dock.supply"].day == 8 and game.events["dock.freight"].day == 20
    assert game.readings[-1].source_id == STONE
    assert "16 to 8 days" in "\n".join(views.epilogue(game))
    assert game.assets.stocks[SILVER, roads.site(PASS), roads.site(INLAY)] == 3
    assert game.assets.stocks[SILVER, roads.character("merchant"), roads.site(PASS)] == 1
    assert game.contract.installed == 3 and "gate:fee" not in game.assets.operations
    before = game.to_dict()
    roads.repair(game)
    assert game.to_dict() == before


def test_a_deposit_stays_private_even_if_the_council_takes_over():
    game = play(DEPOSIT)
    assert game.day == 9 and "survey" in game.events
    assert game.contract.received == 3 and game.contract.permitted == 0
    assert "repair" not in choices(game) and "grant" in choices(game)
    play("watch", game)
    assert game.routes[BRIDGE].blocked and not game.contract.installed
    assert game.assets.stocks[SILVER, roads.character("owner"), roads.site(PASS)] == 3
    assert game.assets.operations["receipt:supply"]["new_owner"] == roads.character("owner").to_dict()
    assert "keystone" not in game.assets.operations
    assert "loss" in game.events and "late" in game.events and not game.people["patient"].alive
    assert "fee" in game.events and game.events["freight"].day > WINTER


def test_permission_given_after_deposit_and_rechecked_at_point_of_use():
    game = play(DEPOSIT + " grant")
    assert game.contract.permitted == 3 and "repair" in choices(game)
    started = play("repair", game)
    assert started.routes[BRIDGE].blocked
    completed = storage.from_dict(started.to_dict())
    play("wait", completed)
    assert not completed.routes[BRIDGE].blocked
    assert completed.contract.installed == 3
    assert "repair" not in choices(completed)
    started.contract.permitted = 2
    play("wait", started)
    assert started.routes[BRIDGE].blocked and "suspended" in started.events
    assert "keystone" not in started.assets.operations


def test_guiding_a_rescue_excludes_surveying_and_the_reverse_costs_four_days():
    escort = play("elder wait wait")
    alone = play("elder wait survey wait")
    assert escort.day == alone.day == 4
    assert choices(escort)["rescue"].days == 16
    assert choices(alone)["rescue"].days == 20
    act(escort, "rescue")
    act(alone, "rescue")
    assert "survey" not in choices(escort)
    assert escort.trips["rescue"].itinerary.presence_location_id is None
    assert alone.trips["rescue"].itinerary.presence_location_id == PASS
    for game in (escort, alone):
        act(game, "watch")
    assert escort.events["rescue"].day == TRIAGE
    assert alone.events["loss"].day == TRIAGE and alone.events["late"].day == 24
    assert alone.trips["rescue"].members == ("medic",)
    assert "start.survey" in alone.events["start.rescue"].causes


def test_delegation_needs_no_intervention_and_preserves_the_cost_of_the_toll():
    game = play("watch")
    assert game.finished and game.events["freight"].day == 17 and game.events["rescue"].day == 20
    assert game.trips["freight"].route_ids == ("route_004", "route_012", "route_006")
    assert game.trips["freight"].itinerary.current_site_id == ABBEY
    assert game.events["fee"].day == 8
    assert game.assets.operations["gate:fee"]["quantity"] == 1
    assert game.events["start.freight"].reason == "detour" and "watch" in game.events["start.freight"].causes
    assert game.lesson is None and game.routes[BRIDGE].blocked
    assert views.lecture(game) == []
    assert game.assets.artifacts[COPY].custodian == roads.site(PASS)
    assert "talain" not in "\n".join(views.archive(game))
    assert "no pupil" in "\n".join(views.epilogue(game))


def test_opening_the_bridge_does_not_teleport_a_dispatched_cart():
    game = play("freight pledge elder wait survey wait wait wait repair wait")
    assert not game.routes[BRIDGE].blocked
    assert game.trips["freight"].route_ids == ("route_004", "route_012", "route_006")
    assert game.trips["freight"].itinerary.current_site_id != ABBEY
    assert choices(game)["rescue"].days == 8
    game = play("rescue watch", game)
    assert game.events["freight"].day == 17 and "fee" in game.events
    assert game.trips["rescue"].route_ids == (BRIDGE,)


def test_seeded_walks_end_with_closed_books_and_exactly_one_abbey_receipt():
    cases = set()
    texts = new_game().texts
    for seed in range(64):
        rng = random.Random(seed)
        game = new_game(texts)
        for _ in range(WINTER):
            legal = choices(game)
            if not legal:
                break
            act(game, rng.choice(list(legal)))
        assert game.finished
        for key, event in game.events.items():
            assert all(game.events[c].year <= event.year and c != key for c in event.causes)
            for op in event.operations:
                assert game.assets.operations[op]["event_id"] == key
        for trip in game.trips.values():
            trip.itinerary.validate()
            assert trip.itinerary.visited_destination
            if trip.cargo:
                assert trip.cargo.state == "delivered"
        assert game.assets.operations["receipt:freight"]["quantity"] == 2
        assert ("repair" in game.events) == (game.contract.installed == 3)
        assert not any(actor.active_adventure_id for actor in game.people.values())
        assert AssetLedger.from_dict(game.assets.to_dict()).to_dict() == game.assets.to_dict()
        assert storage.from_dict(game.to_dict()).to_dict() == game.to_dict()
        cases.add(("repair" in game.events, "rescue" in game.events, bool(game.lesson)))
    assert len(cases) >= 4


def test_stale_or_forged_process_state_is_rejected_and_other_saves_survive(tmp_path, monkeypatch):
    game = play("pledge study")
    path = tmp_path / "pass.json"
    for mutation in (
        lambda d: d["contract"].update(permitted=2),
        lambda d: d["tasks"].update(study=500),
        lambda d: d["routes"][0].update(blocked=False),
        lambda d: d["texts"]["stone"].update(surface=""),
        lambda d: d["texts"]["register"].update(year=1),
        lambda d: d["commands"].append("repair"),
        lambda d: d["assets"]["operations"].pop("load:supply"),
        lambda d: d["trips"]["supply"]["itinerary"].update(arrival_tick=0),
        lambda d: d["events"][0].update(day=False),
        lambda d: d["readings"][0].update(site_id=PASS),
    ):
        data = game.to_dict()
        mutation(data)
        path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError):
            load(path)
    world = '{"schema_version":9,"world":{}}'
    path.write_text(world, encoding="utf-8")
    with pytest.raises(ValueError):
        save(game, path)
    assert path.read_text(encoding="utf-8") == world
    good = tmp_path / "good.json"
    save(game, good)
    before = good.read_bytes()
    act(game, "wait")

    def interrupted(*args):
        raise OSError("interrupted")

    monkeypatch.setattr(os, "replace", interrupted)
    with pytest.raises(OSError):
        save(game, good)
    assert good.read_bytes() == before
    assert set(tmp_path.iterdir()) == {path, good}


def test_language_keys_placeholders_and_no_untranslated_labels():
    assert set(GREY_PASS_JA) == set(GREY_PASS_EN)

    def slots(template):
        return {name for _, name, _, _ in Formatter().parse(template) if name}

    for key in GREY_PASS_EN:
        assert slots(GREY_PASS_EN[key]) == slots(GREY_PASS_JA[key])
    for locale in ("en", "ja"):
        set_locale(locale)
        for script in (SUCCESS, DEPOSIT + " watch", "watch", "study wait watch", "wait wait wait"):
            game = play(script)
            for page in (views.archive, views.epilogue, views.map_lines, views.board, views.observer,
                         views.journal, views.lecture):
                assert "gp." not in "\n".join(page(game))


def run_cli(module, args, stdin):
    return subprocess.run(
        [sys.executable, "-m", module, *args], input=stdin, text=True, encoding="utf-8",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15, cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "PYTHONUTF8": "1", "FANTASY_SIMULATOR_RENDER_BACKEND": "plain",
             "FANTASY_SIMULATOR_INPUT_BACKEND": "std"},
    )


def test_real_module_and_normal_flag_resume_cross_language_without_spending_a_turn(tmp_path):
    path = str(tmp_path / "峠.json")
    cli = run_cli("fantasy_simulator.grey_pass", ["--save", path], "99\na\nj\nm\no\n5\n1\nq\n")
    assert cli.returncode == 0, cli.stderr
    assert "時間は進んでいません" in cli.stdout and "talain" not in cli.stdout
    assert load(Path(path)).commands == ["pledge", "elder"]
    args = ["--grey-pass", "--lang", "en", "--load", path, "--save", path]
    result = run_cli("fantasy_simulator", args, "0\n3\n0\n4\n0\n0\n7\n0\n9\n8\nw\na\nj\n")
    assert result.returncode == 0, result.stderr
    assert "The Two Gates" in result.stdout and "Ira taught" in result.stdout
    assert "talain kaz barma katuta" in result.stdout
    assert load(Path(path)).to_dict() == play(SUCCESS).to_dict()
    missing = run_cli("fantasy_simulator.grey_pass", ["--load", str(tmp_path / "no.json")], "")
    assert missing.returncode == 2 and "見つかりません" in missing.stdout
