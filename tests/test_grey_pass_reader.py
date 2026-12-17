"""Grey Pass readers share no inputs with the order board in a real terminal."""

from __future__ import annotations

import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import time

import pytest

from fantasy_simulator.grey_pass.reader import _fold, _pages
from fantasy_simulator.grey_pass.storage import load
from fantasy_simulator.world_map.display_width import display_width


@pytest.mark.parametrize("width", [36, 40, 56])
def test_pages_fit_in_narrow_terminals_without_losing_text(width):
    mixed = "Silverbrook 月銀の行き先 " * 8
    assert "".join(_fold(mixed, width)) == mixed
    body = [f"#{n} {mixed}" for n in range(15)]
    pages = _pages(body, width, 24, "[n/p] Next/prev  [m/a/j/o/l] Views", "[Enter/x] Back > ")
    assert len(pages) > 1
    assert "".join(line for page in pages for line in page) == "".join(body)
    assert all(len(page) <= 20 for page in pages)
    assert all(display_width(line) <= width for page in pages for line in page)


class Terminal:
    def __init__(self, fd):
        self.fd = fd
        self.pending = b""

    def read(self, marker):
        target = marker.encode()
        deadline = time.monotonic() + 8
        while target not in self.pending:
            ready, _, _ = select.select([self.fd], [], [], max(0, deadline - time.monotonic()))
            assert ready, self.pending.decode(errors="replace")
            try:
                chunk = os.read(self.fd, 8192)
            except OSError as error:
                pytest.fail(f"Terminal closed waiting for {marker!r}: {self.pending!r} ({error})")
            assert chunk
            self.pending += chunk
        prior, _, self.pending = self.pending.partition(target)
        return prior.decode() + marker

    def request(self, line, marker):
        os.write(self.fd, f"{line}\n".encode())
        return self.read(marker)


@pytest.mark.parametrize("locale", ["en", "ja"])
@pytest.mark.parametrize("width", [36, 40, 56])
def test_interactive_readers_hold_content_and_ignore_orders_and_save(tmp_path, locale, width):
    pty = pytest.importorskip("pty")
    termios = pytest.importorskip("termios")
    fcntl = pytest.importorskip("fcntl")
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, width, 0, 0))
    mode = termios.tcgetattr(slave)
    mode[3] &= ~termios.ECHO
    termios.tcsetattr(slave, termios.TCSANOW, mode)
    path = tmp_path / "pass.json"
    env = {k: v for k, v in os.environ.items() if k not in {"COLUMNS", "LINES"}}
    env.update(PYTHONUTF8="1", NO_COLOR="1", FANTASY_SIMULATOR_UI_BACKEND="plain",
               FANTASY_SIMULATOR_INPUT_BACKEND="std")
    cli = [sys.executable, "-m", "fantasy_simulator", "--grey-pass", "--lang", locale, "--save", str(path)]
    process = subprocess.Popen(cli, stdin=slave, stdout=slave, stderr=slave, env=env,
                               cwd=Path(__file__).resolve().parents[1])
    os.close(slave)
    board, back, map_heading, archive_heading, journal_heading = (
        ("Order > ", "[Enter/x] Back > ", "Map & ledger", "Sources", "Journal")
        if locale == "en" else ("指示 > ", "[Enter/x] 戻る > ", "地図・台帳", "史料", "経緯")
    )
    terminal = Terminal(master)
    try:
        start = terminal.read(board)
        checkpoint = path.read_bytes(), path.stat().st_mtime_ns
        map_view = terminal.request("ｍ" if locale == "ja" else "m", back)
        # TTY output stops at the reader prompt, not the newly printed board.
        assert board not in map_view
        assert map_heading in "\n".join(map_view.splitlines()[-24:]) and "1/" in map_view
        assert archive_heading in terminal.request("a", back)
        assert journal_heading in terminal.request("j", back)
        for invalid_order in ("1", "0", "w", "s", "q"):
            output = terminal.request(invalid_order, back)
            assert journal_heading in output and board not in output
        assert (path.read_bytes(), path.stat().st_mtime_ns) == checkpoint
        returned = terminal.request("", board)
        assert start.endswith(returned)
        terminal.request("ｍ" if locale == "ja" else "m", back)
        terminal.request("Ｘ" if locale == "ja" else "x", board)
        terminal.request("５" if locale == "ja" else "5", board)
        assert load(path).commands == ["pledge"]
        # Drive the same successful path as the pipe test, then enter a lesson
        # from a page of a long journal (do not return to the board in between).
        for order in ("1", "0", "3", "0", "4", "0", "0", "7", "0", "9", "8", "w"):
            terminal.request(order, board)
        finished = load(path)
        assert finished.finished and finished.lesson
        assert "1/" in terminal.request("j", back)
        assert "2/" in terminal.request("ｎ" if locale == "ja" else "n", back)
        assert "1/" in terminal.request("p", back)
        assert ("Lesson" if locale == "en" else "授業") in terminal.request("l", back)
        terminal.request("Ｘ" if locale == "ja" else "x", board)
        assert load(path).to_dict() == finished.to_dict()
        os.write(master, b"q\n")
        assert process.wait(timeout=8) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=8)
        os.close(master)
