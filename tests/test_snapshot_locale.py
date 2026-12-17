"""Display language scopes are independent of the simulation being loaded."""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from fantasy_simulator.i18n import get_locale, set_locale, tr, tr_for_locale, tr_term, tr_term_for_locale, use_locale
from fantasy_simulator.persistence import load_simulation, load_simulation_with_reason, save_simulation
from fantasy_simulator.simulation import Simulator
from fantasy_simulator.world import World
from fantasy_simulator.world_event.models import WorldEventRecord


@pytest.fixture(autouse=True)
def restore_default_locale():
    original = get_locale()
    yield
    set_locale(original)


@pytest.fixture
def snapshots(tmp_path: Path) -> dict[str, Path]:
    paths = {}
    for locale, world_name in (("ja", "Eastwind"), ("en", "Westwind")):
        world = World(name=world_name)
        world.record_event(WorldEventRecord(
            record_id=f"discovery-{locale}",
            kind="discovery",
            year=world.year,
            absolute_day=1,
            calendar_key=world.calendar_definition.calendar_key,
            location_id="loc_aethoria_capital",
            description="Archived discovery text",
            summary_key="events.discovery.summary",
            render_params={"name": "Mira", "item": "an ancient relic", "extra": ""},
        ))
        path = tmp_path / f"{locale}.json"
        with use_locale(locale):
            assert save_simulation(Simulator(world, seed=17), str(path))
        paths[locale] = path
    return paths


def test_two_worlds_load_and_render_in_requested_languages(snapshots: dict[str, Path]) -> None:
    set_locale("en")
    with use_locale("ja"):
        west = load_simulation(str(snapshots["en"]), restore_locale=False)
        assert west is not None
        japanese_summary = west.get_summary()
        assert "シミュレーション要約 - Westwind" in japanese_summary
        assert "古代の遺物 を発見した" in japanese_summary
        assert "月報" in west.get_monthly_report(west.world.year, 1)
        assert tr_for_locale(None, "main_menu") == "メインメニュー"
        assert tr_term_for_locale(None, "Warrior") == "戦士"
        assert tr_for_locale("en", "main_menu") == "MAIN MENU"

        with use_locale("en"):
            east, reason = load_simulation_with_reason(str(snapshots["ja"]), restore_locale=False)
            assert east is not None and reason is None
            assert "SIMULATION SUMMARY - Eastwind" in east.get_summary()
            assert "Mira discovered an ancient relic" in east.get_summary()
            assert "Yearly Report" in east.get_yearly_report(east.world.year)
            assert "Mira discovered an ancient relic" in west.get_summary()

        assert get_locale() == "ja"
        assert west.get_summary() == japanese_summary
        assert east.world.event_records[0].description == "Archived discovery text"
    assert get_locale() == "en"
    assert tr("main_menu") == "MAIN MENU"


def test_scoped_resave_preserves_payload_except_existing_locale_field(
    snapshots: dict[str, Path], tmp_path: Path,
) -> None:
    source = snapshots["en"]
    original_bytes = source.read_bytes()
    expected = json.loads(original_bytes)
    assert expected["locale"] == "en"
    assert expected["schema_version"] == 9
    set_locale("en")

    with use_locale("ja"):
        sim = load_simulation(str(source), restore_locale=False)
        assert sim is not None
        destination = tmp_path / "export.json"
        assert save_simulation(sim, str(destination))
        actual = json.loads(destination.read_bytes())

    assert actual.pop("locale") == "ja"
    assert expected.pop("locale") == "en"
    assert actual == expected
    assert source.read_bytes() == original_bytes
    assert get_locale() == "en"


@pytest.mark.parametrize("loader", ["original", "reason"])
def test_legacy_file_open_still_switches_locale_after_success(snapshots: dict[str, Path], loader: str) -> None:
    set_locale("en")
    if loader == "original":
        assert load_simulation(str(snapshots["ja"])) is not None
    else:
        sim, reason = load_simulation_with_reason(str(snapshots["ja"]))
        assert sim is not None and reason is None
    assert get_locale() == "ja"
    assert load_simulation(str(snapshots["en"])) is not None
    assert get_locale() == "en"


@pytest.mark.parametrize(("snapshot_locale", "expected_locale"), [(None, "ja"), ("unknown", "en")])
def test_legacy_locale_fallback_is_unchanged(snapshots: dict[str, Path], snapshot_locale, expected_locale) -> None:
    path = snapshots["ja"]
    payload = json.loads(path.read_bytes())
    if snapshot_locale is None:
        payload.pop("locale")
    else:
        payload["locale"] = snapshot_locale
    path.write_text(json.dumps(payload), encoding="utf-8")

    set_locale("ja")
    assert load_simulation(str(path)) is not None
    assert get_locale() == expected_locale


def test_load_failures_and_exceptions_do_not_leak_scope(snapshots: dict[str, Path], tmp_path: Path) -> None:
    broken = tmp_path / "incomplete.json"
    broken.write_text(json.dumps({"locale": "en", "schema_version": 9}), encoding="utf-8")
    set_locale("ja")
    assert load_simulation_with_reason(str(broken)) == (None, "corrupted")
    assert get_locale() == "ja"
    with use_locale("en"):
        assert load_simulation_with_reason(str(tmp_path / "missing"), restore_locale=False) == (None, "missing")
        with pytest.raises(RuntimeError, match="cancel rendering"):
            with use_locale("en"):
                # The old load API can switch the inner scope but not the host or enclosing scope.
                assert load_simulation(str(snapshots["ja"])) is not None
                assert get_locale() == "ja"
                assert load_simulation_with_reason(str(broken), restore_locale=False) == (None, "corrupted")
                assert get_locale() == "ja"
                raise RuntimeError("cancel rendering")
        assert get_locale() == "en"
    assert get_locale() == "ja"


def test_locale_scopes_do_not_cross_threads(snapshots: dict[str, Path]) -> None:
    set_locale("en")
    barrier = Barrier(2, timeout=10)

    def render(file_locale: str, display_locale: str) -> tuple[str, str]:
        with use_locale(display_locale):
            loaded = load_simulation(str(snapshots[file_locale]), restore_locale=False)
            assert loaded is not None
            barrier.wait()
            result = (loaded.get_summary(), tr_term("Warrior"))
            barrier.wait()
            return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        japanese = pool.submit(render, "en", "ja")
        english = pool.submit(render, "ja", "en")
        summary_ja, term_ja = japanese.result(timeout=15)
        summary_en, term_en = english.result(timeout=15)
    assert "シミュレーション要約 - Westwind" in summary_ja and term_ja == "戦士"
    assert "SIMULATION SUMMARY - Eastwind" in summary_en and term_en == "Warrior"
    assert get_locale() == "en"


def test_locale_scopes_do_not_cross_async_tasks() -> None:
    set_locale("ja")

    async def compare() -> tuple[str, str]:
        started = asyncio.Event()
        ready = asyncio.Event()

        async def render_ja() -> str:
            with use_locale("ja"):
                started.set()
                await ready.wait()
                return tr("main_menu")

        async def render_en() -> str:
            await started.wait()
            with use_locale("en"):
                ready.set()
                await asyncio.sleep(0)
                return tr("main_menu")

        japanese, english = await asyncio.wait_for(asyncio.gather(render_ja(), render_en()), timeout=5)
        return japanese, english

    assert asyncio.run(compare()) == ("メインメニュー", "MAIN MENU")
    assert get_locale() == "ja"
