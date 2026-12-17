"""Exercise malformed numbers and scripted input at the actual module entry point."""

import os
from pathlib import Path
import subprocess
import sys

import pytest

from fantasy_simulator.grey_pass.storage import load


def _play(mode, text, *args):
    return subprocess.run(
        [sys.executable, "-m", "fantasy_simulator", *args],
        cwd=Path(__file__).resolve().parents[1], input=text, capture_output=True, text=True,
        env={**os.environ, "FANTASY_SIMULATOR_INPUT_BACKEND": mode, "PYTHONUTF8": "1"},
        timeout=15,
    )


@pytest.mark.parametrize("mode", ["std", "prompt_toolkit"])
def test_invalid_decimal_does_not_crash_main_menu(mode):
    result = _play(mode, "²\n" + "９" * 5000 + "\n")
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("無効な選択") == 2
    assert "Input is not a terminal" not in result.stderr


@pytest.mark.parametrize("mode", ["std", "prompt_toolkit"])
def test_piped_grey_pass_view_and_order_inputs(mode, tmp_path):
    with_views, control = [tmp_path / name for name in ("views.json", "control.json")]
    for path, script in ((with_views, "ｍ\nａ\nｊ\n５\n１\nｑ\n"), (control, "5\n1\nq\n")):
        result = _play(mode, script, "--grey-pass", "--save", str(path))
        assert result.returncode == 0, result.stderr
        assert "Input is not a terminal" not in result.stderr
        assert load(path).commands == ["pledge", "elder"]
    assert with_views.read_bytes() == control.read_bytes()
