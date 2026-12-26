"""Package import diagnostics respect relative imports and report concrete source lines."""

from pathlib import Path

import pytest

from scripts.package_audit import package_report


def test_package_report_has_separate_static_local_and_module_views(tmp_path: Path) -> None:
    files = {
        "__init__.py": "from . import a",
        "a/__init__.py": (
            "from ..b import things\n"
            "if TYPE_CHECKING:\n    from .. import c\n"
            "from .. import world\n"
            "from . import inner\n"
            "from third_party import c\n"
            "from ..b import another"
        ),
        "b/sub.py": (
            "if typing.TYPE_CHECKING:\n    from .. import c\n"
            "else:\n    from .. import a\n"
            "async def task():\n    import fantasy_simulator.c"
        ),
        "c/sub.py": "if not TYPE_CHECKING:\n    from .. import a\nelse:\n    from .. import b",
        "world.py": "from . import b",
    }
    for part, contents in files.items():
        path = tmp_path / "fantasy_simulator" / part
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    report = package_report(tmp_path)
    assert report["sources"] == len(files)
    assert report["packages"] == {
        "nodes": 3, "edges": 3, "groups": [["a", "b"]],
        "links": [
            {"from": "a", "to": "b", "local_only": False, "source": "fantasy_simulator/a/__init__.py:1"},
            {"from": "b", "to": "a", "local_only": False, "source": "fantasy_simulator/b/sub.py:4"},
        ],
    }
    complete = report["packages_including_local"]
    assert complete["groups"] == [["a", "b", "c"]]
    assert complete["edges"] == 4
    assert [link for link in complete["links"] if link["local_only"]] == [
        {"from": "b", "to": "c", "local_only": True, "source": "fantasy_simulator/b/sub.py:6"}
    ]
    assert report["with_modules"]["groups"] == [["a", "b", "world"]]
    assert report["with_modules_including_local"]["groups"] == [["a", "b", "c", "world"]]


def test_missing_source_tree_is_not_reported_as_cycle_free(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="No Python sources"):
        package_report(tmp_path)
