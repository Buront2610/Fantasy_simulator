"""Rich displays the existing decisions without taking over input or state."""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys

import pytest

from fantasy_simulator.grey_pass import act, new_game, views
from fantasy_simulator.i18n import get_locale, set_locale, tr
from fantasy_simulator.ui.render_backend import RichRenderBackend, print_rich_decision_board
from fantasy_simulator.world_map.display_width import display_width

rich_console = pytest.importorskip("rich.console")
_SGR = re.compile(r"\x1b\[([0-9;]+)m")


@pytest.fixture
def localize():
    original = get_locale()
    yield set_locale
    set_locale(original)


def _backend(width, *, no_color=False, legacy_windows=False):
    output = io.StringIO()
    backend = RichRenderBackend()
    backend._console = rich_console.Console(
        # Rich reserves the final console column on legacy Windows terminals.
        legacy_windows=legacy_windows,
        width=width, height=24, file=output, force_terminal=True, color_system="standard", no_color=no_color,
    )
    return backend, output


@pytest.mark.parametrize("width", [36, 40, 56, 76, 80, 96])
@pytest.mark.parametrize("locale", ["ja", "en"])
def test_deadline_and_choices_keep_their_meaning_at_each_width(width, locale, localize):
    localize(locale)
    state = new_game()
    for action in ("elder", "wait", "wait"):
        act(state, action)
    before = state.to_dict()
    board = views.decision_board(state)
    backend, output = _backend(width, no_color=True)
    print_rich_decision_board(backend, board)
    rendered = _SGR.sub("", output.getvalue())
    assert state.to_dict() == before
    assert all(display_width(row) <= width for row in rendered.splitlines())
    headers = rendered.splitlines()
    assert board.status in headers[0]
    warning = tr("gp.last_departure", keys="[8] [9]")
    assert " ".join(warning.split()) in " ".join(rendered.split())
    assert "[8] [9]" in "\n".join(headers[-8:] if width < 60 else headers[:8])
    for offer in board.offers:
        assert any(re.match(rf"\s*{offer.key}\s+\S", line) for line in headers)
        assert offer.timing in rendered
    assert tr("gp.more_commands").split()[-1] in rendered


def test_atlas_at_its_exact_terminal_width_does_not_wrap_under_a_frame():
    backend, output = _backend(72)
    assert backend.get_terminal_width() == 72
    first = "  T" + "." * 65 + "┐xx#"
    second = "  T" + " " * 65 + "│xx#"
    assert display_width(first) == display_width(second) == 72
    backend.print_panel("Atlas", f"{first}\n{second}")
    assert _SGR.sub("", output.getvalue()).splitlines() == ["Atlas", first, second]


def test_atlas_uses_the_actual_printable_width_on_legacy_windows():
    backend, output = _backend(72, legacy_windows=True)
    columns = backend.get_terminal_width()
    assert columns in (71, 72)
    row = "  T" + "." * (columns - 7) + "┐xx#"
    assert display_width(row) == columns
    backend.print_panel("Atlas", row)
    assert _SGR.sub("", output.getvalue()).splitlines() == ["Atlas", row]


def test_menu_does_not_ellipsize_a_long_bilingual_label():
    backend, output = _backend(32)
    backend.print_menu("[Prompt]", [("ignored", "保存済みシミュレーションを読み込む [file]")], default="1")
    rendered = _SGR.sub("", output.getvalue())
    assert "…" not in rendered and "..." not in rendered
    assert "[Prompt]" in rendered and "[file]" in rendered


@pytest.mark.parametrize("locale", ["ja", "en"])
def test_installed_entrypoint_rich_and_plain_write_identical_saves(locale, tmp_path):
    env = os.environ | {"TERM": "xterm", "COLUMNS": "40", "NO_COLOR": "1"}
    outputs = {}
    saves = {}
    for style in ("plain", "rich"):
        path = tmp_path / f"{style}.json"
        result = subprocess.run(
            [sys.executable, "-m", "fantasy_simulator", "--grey-pass", "--lang", locale, "--save", str(path)],
            input="1\n0\n0\n8\nw\nq\n",
            text=True,
            capture_output=True,
            env=env | {"FANTASY_SIMULATOR_UI_BACKEND": style},
            check=True,
            timeout=30,
        )
        saves[style] = path.read_bytes()
        outputs[style] = result.stdout
    assert saves["plain"] == saves["rich"]
    assert ("── 指示" if locale == "ja" else "── Orders") in outputs["rich"]
    assert not _SGR.search(outputs["rich"])


@pytest.mark.parametrize("locale", ["ja", "en"])
@pytest.mark.parametrize("width,height", [(28, 18), (36, 24), (56, 24), (80, 14)])
def test_tty_critical_details_stay_at_end_of_overflowing_board(locale, width, height, localize):
    localize(locale)
    state = new_game()
    for action in ("elder", "wait", "wait"):
        act(state, action)
    board = views.decision_board(state)
    backend, output = _backend(width, no_color=True)
    backend._console.height = height
    print_rich_decision_board(backend, board)
    rows = _SGR.sub("", output.getvalue()).splitlines()
    visible = " ".join(" ".join(rows[-(height - 1):]).split())
    assert "[8] [9]" in visible
    assert all(rows.count(row) >= 2 for row in rows[:1])
    for line in (board.goal, board.urgent):
        # Japanese lines may wrap within words, so compare without spaces.
        assert "".join(line.split()) in "".join(visible.split())
