"""Create a new save with adult eligibility and the original world's calendar and aging rate."""

from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile

from fantasy_simulator.character_model.life_stages import for_race
from fantasy_simulator.i18n import get_locale, use_locale
from fantasy_simulator.persistence.save_load import load_simulation_with_reason, save_simulation
from fantasy_simulator.simulation import Simulator


def _read(path: Path) -> Simulator:
    sim, reason = load_simulation_with_reason(str(path))
    if sim is None:
        raise ValueError(reason)
    return sim


def adopt(source: Path, output: Path) -> None:
    """Publish a verified copy without overwriting any existing path, including the source."""
    if os.path.lexists(output):
        raise FileExistsError(output)

    # Reading restores the saved UI locale. Isolate this from the caller, including on failure.
    with use_locale(get_locale()):
        original = _read(source)
        if for_race(original.world.setting_bundle.world_definition, "").enabled:
            raise ValueError("already_configured")

        # Rehydrate so active seasonal modifiers stay bound to the saved sites. Applying a
        # bundle to a running World rebuilds those sites independently of the Simulator.
        expected = original.to_dict()
        definition = expected["world"]["setting_bundle"]["world_definition"]
        definition["lifecycle_minimum_stages"] = {"meeting": "apprentice", "skill_training": "apprentice"}
        updated = Simulator.from_dict(deepcopy(expected))
        with tempfile.TemporaryDirectory(dir=output.parent) as directory:
            staged = Path(directory) / "world.json"
            if not save_simulation(updated, str(staged)):
                raise ValueError("write_failed")
            if _read(staged).to_dict() != expected:
                raise ValueError("state_mismatch")
            # Linking on the same volume publishes the complete file and refuses races.
            os.link(staged, output)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        adopt(args.source, args.output)
    except (OSError, ValueError) as exc:
        reason = type(exc).__name__ if isinstance(exc, OSError) else str(exc)
        print(json.dumps({"ok": False, "reason": reason}))
        return 1
    print(json.dumps({"ok": True, "output": str(args.output)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
