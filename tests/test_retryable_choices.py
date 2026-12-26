"""An explicit player's answer is a single fact, including after retry and history compaction."""

from copy import deepcopy

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.i18n import tr
from fantasy_simulator.persistence.save_load import load_simulation, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_adventures import _resolve_pending_adventure_choice
from fantasy_simulator.ui.ui_context import UIContext
from fantasy_simulator.world_event.models import WorldEventRecord
from fantasy_simulator.world_event.rendering import render_event_record
from fantasy_simulator.world_history.retention import compact_world_history
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend
from tests.test_adventure_schedule import simulation, waiting  # noqa: F401


@pytest.fixture
def answering(simulation):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    service = FantasyAppService(sim)
    before = deepcopy(sim.to_dict())
    view, = service.handle_command({"command": "get_pending_adventure_choices"}).data["choices"]
    assert sim.to_dict() == before
    request = {key: view[key] for key in ("adventure_id", "choice_id", "expected_revision")}
    request.update(command="resolve_adventure_choice", command_id="one", option="retreat")
    return sim, run, request


@pytest.mark.parametrize("option", ["press_on", "proceed_cautiously", "retreat"])
def test_lost_reply_uses_exact_original_fact_on_disk(answering, tmp_path, option):
    sim, run, request = answering
    request["option"] = option
    result = FantasyAppService(sim).handle_command(request)
    assert result.ok and result.status == "ok" and result.revision == request["expected_revision"] + 1
    assert run.revision == 1 and run.pending_choice_id is None
    fact = sim.world.get_event_by_id(result.data["record_ids"][0])
    assert fact.kind == "adventure_choice"
    assert fact.render_params["selected_option"] == option
    for key, value in request.items():
        if key != "command":
            assert fact.render_params[key] == value
    for locale in ("ja", "en"):
        assert render_event_record(fact, world=sim.world, locale=locale, strict=True)
    expected = result.to_dict()
    result.data["record_ids"].clear()
    sim.advance_days(1)
    path = str(tmp_path / "decision.json")
    assert save_simulation(sim, path)
    restored = load_simulation(path)
    before = deepcopy(restored.to_dict())
    assert FantasyAppService(restored).handle_command(request).to_dict() == expected
    assert restored.to_dict() == before == sim.to_dict()


@pytest.mark.parametrize(("change", "reason"), [
    ({"command_id": " "}, "invalid_request"),
    ({"command_id": "x" * 129}, "invalid_request"),
    ({"expected_revision": False}, "invalid_request"),
    ({"expected_revision": -1}, "invalid_request"),
    ({"choice_id": None}, "invalid_request"),
    ({"additional": 1}, "invalid_request"),
    ({"option": "other"}, "invalid_option"),
    ({"adventure_id": "other"}, "unknown_adventure"),
])
def test_invalid_requests_are_read_only(answering, change, reason):
    sim, run, request = answering
    before = deepcopy(sim.to_dict())
    result = FantasyAppService(sim).handle_command({**request, **change})
    assert not result.ok and (result.status, result.error) == ("rejected", reason)
    assert sim.to_dict() == before


def test_same_question_again_has_a_different_identity(answering):
    sim, run, request = answering
    request["option"] = "press_on"
    service = FantasyAppService(sim)
    assert service.handle_command(request).ok
    waiting(run)
    before = deepcopy(sim.to_dict())
    for change, reason in [
        ({"option": "retreat"}, "command_id_reused"),
        ({"command_id": "two"}, "stale_revision"),
        ({"command_id": "two", "expected_revision": sim.state_revision}, "stale_choice"),
    ]:
        response = service.handle_command({**request, **change})
        assert not response.ok and (response.status, response.error) == ("conflict", reason)
        assert sim.to_dict() == before
    assert service.handle_command({**request, "command_id": "two", "expected_revision": sim.state_revision,
                                   "choice_id": run.pending_choice_id}).ok
    assert len(Simulator.from_dict(sim.to_dict()).choice_command_receipts) == 2


def test_an_expired_answer_is_not_a_voluntary_retreat(answering):
    sim, run, request = answering
    sim.elapsed_days = run.schedule.deadline_tick
    before = deepcopy(sim.to_dict())
    result = FantasyAppService(sim).handle_command(request)
    assert not result.ok and (result.status, result.error) == ("conflict", "stale_choice")
    assert sim.to_dict() == before
    ctx = UIContext(inp=ScriptedInputBackend(answers=["1", "1"]), out=RecordingRenderBackend())
    assert _resolve_pending_adventure_choice(sim, ctx)
    fact = sim.world.event_records[-1]
    assert fact.kind == "adventure_retreat_started"
    assert render_event_record(fact, world=sim.world) in ctx.out.text
    assert tr("choice_resolved") not in ctx.out.text
    assert sim.choice_command_receipts == {}


def test_injected_failure_after_append_does_not_use_the_request_id(answering, monkeypatch):
    sim, run, request = answering
    before = deepcopy(sim.to_dict())
    control = Simulator.from_dict(deepcopy(before))
    record = sim.world.record_event

    def fail_after_append(event):
        record(event)
        raise RuntimeError("decision write interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(sim.world, "record_event", fail_after_append)
        with pytest.raises(RuntimeError, match="decision write"):
            FantasyAppService(sim).handle_command(request)
    assert not sim.choice_command_receipts and sim.to_dict() == before
    assert FantasyAppService(sim).handle_command(request) == FantasyAppService(control).handle_command(request)
    assert sim.to_dict() == control.to_dict()


def test_receipt_outlives_run_and_event_limit(answering):
    sim, run, request = answering
    first = FantasyAppService(sim).handle_command(request)
    sim.advance_days(20)
    assert run.is_resolved
    compact_world_history(sim.world, max_completed_adventures=0, completed_adventure_recent_years=-1)
    assert sim.world.get_adventure_by_id(run.adventure_id) is None
    sim.world.MAX_EVENT_RECORDS = 1
    for index in range(8):
        sim.world.record_event(WorldEventRecord(record_id=f"news-{index}", kind="meeting"))
    compact_world_history(sim.world, max_event_records=1, recent_years=-1)
    restored = Simulator.from_dict(sim.to_dict())
    assert FantasyAppService(restored).handle_command(request) == first
    assert restored.world.get_event_by_id(first.data["record_ids"][0]).kind == "adventure_choice"


@pytest.mark.parametrize("damage", ["request", "event", "delegated", "revision", "duplicate", "orphan", "reset"])
def test_two_way_evidence_is_checked_on_load(answering, damage):
    sim, run, request = answering
    assert FantasyAppService(sim).handle_command(request).ok
    payload = deepcopy(sim.to_dict())
    state = payload["command_state"]
    receipt, = state["choice_receipts"]
    fact = payload["world"]["event_records"][-1]["render_params"]
    if damage == "request":
        receipt["request"]["expected_revision"] = False
    elif damage == "event":
        del fact["selected_option"]
    elif damage == "delegated":
        fact["delegated"] = True
    elif damage == "revision":
        state["revision"] = 0
    elif damage == "duplicate":
        state["choice_receipts"].append(receipt)
    elif damage == "orphan":
        del payload["command_state"]
    else:
        del payload["world"]["active_adventures"][0]["revision"]
    with pytest.raises(ValueError, match="receipt|revision"):
        Simulator.from_dict(payload)


def test_replay_and_save_refuse_mismatch_in_live_event(answering):
    sim, run, request = answering
    service = FantasyAppService(sim)
    event_id, = service.handle_command(request).data["record_ids"]
    sim.world.get_event_by_id(event_id).render_params["option"] = "press_on"
    with pytest.raises(ValueError, match="receipt"):
        service.handle_command(request)
    with pytest.raises(ValueError, match="receipt"):
        sim.to_dict()
