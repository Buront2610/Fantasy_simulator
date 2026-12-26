"""An answer must still mean what the player saw, even after a delay or a save."""

from copy import deepcopy

import pytest

from fantasy_simulator.app import FantasyAppService
from fantasy_simulator.i18n import tr
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.ui.screen_adventures import _resolve_pending_adventure_choice
from fantasy_simulator.ui.ui_context import UIContext
from tests.support.ui_doubles import RecordingRenderBackend, ScriptedInputBackend
from tests.test_adventure_schedule import simulation, waiting  # noqa: F401


@pytest.mark.parametrize("answer", ["1", "3", "4"])
def test_late_answer_does_not_commit_or_delegate_after_a_day(simulation, answer):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    states = []

    class AfterDay(ScriptedInputBackend):
        def read_line(self, prompt=""):
            result = super().read_line(prompt)
            if self._answer_idx == 2:
                sim.advance_days(1)
                states.append(deepcopy(sim.to_dict()))
            return result

    ctx = UIContext(inp=AfterDay(answers=["1", answer]), out=RecordingRenderBackend())
    assert not _resolve_pending_adventure_choice(sim, ctx)
    assert sim.to_dict() == states[0]
    assert run.pending_choice is not None
    assert tr("choice.changed") in ctx.out.text
    assert tr("choice_resolved") not in ctx.out.text


def test_a_repeated_prompt_for_the_same_run_is_a_different_decision(simulation):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    before = deepcopy(sim.to_dict())
    item, = sim.get_pending_adventure_choices()
    assert sim.to_dict() == before
    assert Simulator.from_dict(before).get_pending_adventure_choices() == [item]
    assert sim.resolve_adventure_choice(run.adventure_id, "press_on")
    waiting(run)
    current, = sim.get_pending_adventure_choices()
    assert current["expected_revision"] == item["expected_revision"] + 1
    assert current["choice_id"] != item["choice_id"]
    saved = deepcopy(sim.to_dict())
    assert Simulator.from_dict(saved).get_pending_adventure_choices() == [current]
    for option in (None, "press_on"):
        assert not sim.resolve_adventure_choice(
            run.adventure_id, option, choice_id=item["choice_id"], expected_revision=current["expected_revision"],
        )
        assert sim.to_dict() == saved


@pytest.mark.parametrize("command", ["resolve_choice", "delegate_choice"])
def test_short_commands_never_silently_discard_supplied_guards(simulation, command):  # noqa: F811
    sim, run, _ = simulation
    waiting(run)
    service = FantasyAppService(sim)
    view, = service.handle_command({"command": "get_pending_choices"}).data["choices"]
    request = {"command": command, "adventure_id": run.adventure_id}
    if command == "resolve_choice":
        request["option"] = "press_on"
    guards = {name: view[name] for name in ("choice_id", "expected_revision")}
    before = deepcopy(sim.to_dict())
    for fields in [{"choice_id": view["choice_id"]}, {"command_id": "ignored"}, {"expected_revision": None},
                   {**guards, "expected_revision": False}, {**guards, "choice_id": "stale"}]:
        with pytest.raises(ValueError):
            service.handle_command({**request, **fields})
        assert sim.to_dict() == before
    assert service.handle_command({**request, **guards}).ok
    assert run.pending_choice is None


@pytest.mark.parametrize("invalid", [None, -1, True, "1", 1.2])
def test_run_revision_rejects_malformed_persistence(simulation, invalid):  # noqa: F811
    sim, run, _ = simulation
    payload = sim.to_dict()
    payload["world"]["active_adventures"][0]["revision"] = invalid
    with pytest.raises(ValueError, match="revision"):
        Simulator.from_dict(payload)
    run.revision = invalid
    with pytest.raises(ValueError, match="revision"):
        sim.to_dict()
