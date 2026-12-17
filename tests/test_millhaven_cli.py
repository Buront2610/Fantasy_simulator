"""Run the module people actually use, with separate saves and localized decision labels."""

import os
from pathlib import Path
import subprocess
import sys
from typing import Literal

import pytest

from fantasy_simulator.i18n import get_locale, set_locale, tr
from fantasy_simulator.i18n.millhaven import MILLHAVEN_EN, MILLHAVEN_JA
from fantasy_simulator.millhaven import storage, views
from fantasy_simulator.millhaven.game import act, choices, new_game
from fantasy_simulator.world_map.display_width import display_width

ROOT = Path(__file__).resolve().parents[1]


def _play(commands: str, lang: Literal["ja", "en"], *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "COLUMNS": "56", "LINES": "24", "PYTHONIOENCODING": "utf-8",
           "FANTASY_SIMULATOR_UI_BACKEND": "plain", "FANTASY_SIMULATOR_INPUT_BACKEND": "std"}
    return subprocess.run(
        [sys.executable, "-m", "fantasy_simulator", "--millhaven", "--lang", lang, *args],
        text=True, encoding="utf-8", input=commands, capture_output=True, cwd=ROOT, env=env, timeout=20,
    )


def _checkpoint(tmp_path, first):
    path = tmp_path / "original.json"
    launch = _play(first, "ja", "--save", str(path))
    assert launch.returncode == 0, launch.stderr
    return path, launch.stdout


def test_actual_cli_frost_breakpoint_ja_en_and_exact_festival_archive(tmp_path):
    start, intro = _checkpoint(tmp_path, "c\n99\n2\n\n３\n２\na\nj\nq\n")
    assert "選べない指示です。記録は変わっていません。" in intro
    assert "307年 秋 3/3" in intro
    assert "gacit fulis nuduw bodugid" in intro and "di rer lia da sis ne asas" in intro
    assert "古い釘穴" not in intro and "niaiv" not in intro and "319年 秋の祭り" not in intro
    check = storage.load(start)
    assert [step.order for step in check.pressings] == ["Y", "N"]
    assert check.total == 4 and check.phase == "frost"
    copy = tmp_path / "outcome.json"
    frozen = start.read_bytes()
    english = _play("4\n3\nc\n3\na\nm\nj\nq\n", "en", "--load", str(start), "--save", str(copy))
    assert english.returncode == 0, english.stderr
    assert "Year 307, Autumn 3/3" in english.stdout
    assert "Year 319, Autumn Festival" in english.stdout
    readout = " ".join(english.stdout.split())
    assert "old nail holes" in readout and "niaiv" in readout
    assert "Terum presses: 7 barrels" in english.stdout and "Yul presses: 6 barrels" in english.stdout
    assert "Both names went on the copies" in readout
    assert start.read_bytes() == frozen
    outcome = storage.load(copy)
    assert outcome.festival.exhibited_card_ids == ("card:frost",)
    assert outcome.festival.demonstrated == ()
    assert not outcome.sign and outcome.total == 5 and outcome.finished
    japanese = _play("a\nu\nj\nq\n", "ja", "--load", str(copy))
    assert japanese.returncode == 0 and "古い釘穴" in japanese.stdout
    assert "gacit fulis nuduw bodugid" in japanese.stdout and "waf" in japanese.stdout
    assert "入門前に習得、教え手不詳" in japanese.stdout and "テルムの立会い" in japanese.stdout


def test_actual_cli_delegation_rejects_invalid_and_does_not_delegate_the_festival(tmp_path):
    path, out = _checkpoint(tmp_path, "w\n\nm\nw\ny\nw\n3\ns\nq\n")
    assert "ノアは既習。師が売上を確保" in out
    assert "ノアが未習。地元の仕事を残す" in out
    assert "祭りで停止" in out and "展示できる対訳札なし" in out
    state = storage.load(path)
    assert state.phase == "festival" and state.total == 7 and state.festival is None
    assert state.delegation.orders == ("M", "N", "N")
    assert len(state.pressings) == 3
    prior = path.read_bytes()
    resumed = _play("1\ns\nq\n", "en", "--load", str(path))
    assert resumed.returncode == 0 and "That was observation, not training" in " ".join(resumed.stdout.split())
    after = storage.load(path)
    assert path.read_bytes() != prior and after.festival.observed_full_process == "pupil"


def test_actual_cli_eof_and_cross_format_protection(tmp_path):
    path = tmp_path / "stop.json"
    start = _play("j\n\n", "en", "--save", str(path))
    assert start.returncode == 0 and storage.load(path).phase == "dawn"
    conflict = tmp_path / "different.json"
    conflict.write_text('{"format": "grey-pass/1"}', encoding="utf-8")
    blocked = _play("1\nq\n", "ja", "--save", str(conflict))
    assert blocked.returncode == 2 and conflict.read_text() == '{"format": "grey-pass/1"}'


def _walk(state):
    yield state
    for order in choices(state):
        yield from _walk(act(state, order))


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_every_decision_and_consequence_fits_56_by_24(lang):
    previous = get_locale()
    set_locale(lang)
    try:
        for state in _walk(new_game()):
            lines = views.board(state, 55)
            assert max(map(display_width, lines)) <= 55
            assert len(lines) + 2 <= 24  # separator and order prompt
            expected = views.command_keys(state)
            assert all(any(line.startswith(f"{key} ") and not line.startswith(f"{key} —") for line in lines)
                       for key in expected)
            assert all(display_width(line) <= 55 for row in views.journal(state) for line in views.wrap(row, 55))
    finally:
        set_locale(previous)


def test_scenario_dictionary_keys_are_complete():
    assert MILLHAVEN_EN.keys() == MILLHAVEN_JA.keys()
    assert not any(tr(key) == key for key in MILLHAVEN_EN if "{" not in MILLHAVEN_EN[key])
