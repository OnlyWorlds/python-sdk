"""The world's now (the calendar profile, serial 174): ``world_now(world)`` on every ``world_now_cases`` row of the
vendored fixture, and the lens and graph readers through it."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from onlyworlds.calendar import world_now
from onlyworlds.graph import world_graph
from onlyworlds.lens import resolve_lens

FIXTURE = Path(__file__).parent.parent / "codegen" / "schema-dist" / "profiles" / "calendar.fixture.json"
CASES: list[dict[str, Any]] = json.loads(FIXTURE.read_text(encoding="utf-8"))["world_now_cases"]
ELEMENTS = [
    {"id": "e1", "type": "event", "name": "Old", "start_date": -5},
    {"id": "e2", "type": "event", "name": "Later", "start_date": 1205},
]
LENS = {"id": "l", "type": "construct", "name": "L", "supertype": "Lens", "x_lens": {"types": ["event"]}}


def test_every_case_answers_as_written() -> None:
    wrong = [
        f"{c['name']}: gave {got!r}, the fixture says {c['now']!r}"
        for c in CASES
        if (got := world_now(c["world"])) != c["now"] or type(got) is not type(c["now"])
    ]
    assert wrong == []
    assert len(CASES) == 16  # serial 174


def test_what_the_fixture_cannot_write() -> None:
    for odd in (-0.0, math.nan, math.inf, False):
        assert world_now({"time_current": odd, "time_range_current": 3}) == 3
    not_worlds: tuple[Any, ...] = (None, "x", [])
    for world in not_worlds:
        with pytest.raises(TypeError, match="world_now: world must be"):
            world_now(world)


def _kept(world: dict[str, Any], as_of: int | None = None) -> list[str]:
    return sorted(resolve_lens({"elements": ELEMENTS, **world}, LENS, {"rung": "owner"}, as_of=as_of)["kept"])


def test_a_lens_reads_a_zero_as_no_now_and_an_asked_for_zero_as_a_date() -> None:
    for key in ("now", "time_current", "time_range_current"):
        assert _kept({key: 0}) == ["e1", "e2"], key
        assert _kept({key: 100}) == ["e1"], key
    assert _kept({"now": 0, "time_range_current": 100}) == ["e1"]  # a 0 leaves the word to the next key
    assert _kept({"time_current": 2000}, as_of=0) == ["e1"]


def test_a_graph_reads_it_the_same() -> None:
    world = {"elements": ELEMENTS, "time_current": 0}
    assert sorted(n["id"] for n in world_graph(world, {"rung": "owner"}, lens=LENS)["nodes"]) == ["e1", "e2"]
    assert [n["id"] for n in world_graph(world, {"rung": "owner"}, lens=LENS, as_of=0)["nodes"]] == ["e1"]
