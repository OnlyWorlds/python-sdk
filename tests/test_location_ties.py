"""``location_ties``: who lives at a Location, who holds it, who works there. The rule is held by the profile's own
fixture (``codegen/schema-dist/profiles/location-ties.fixture.json``); what follows it here is what that file cannot
say: the marks when they are asked for, the same ties asked from the other side, the Relation behind each, odd input."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from onlyworlds import PROPOSED_MARK, LocationTie, location_ties

FIXTURE = Path(__file__).resolve().parents[1] / "codegen" / "schema-dist" / "profiles" / "location-ties.fixture.json"
CASES: list[dict[str, Any]] = json.loads(FIXTURE.read_bytes())["cases"]


def _tie(supertype: str, **more: Any) -> dict[str, Any]:
    return {"type": "relation", "id": "r", "name": "r", "supertype": supertype, "locations": ["mill"], **more}


def _pairs(rows: Any) -> set[tuple[Any, ...]]:
    return {tuple(row) for row in rows}


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_profiles_own_cases(case: dict[str, Any]) -> None:
    got = location_ties(case["world"], case["elements"])
    for want in case["want"]:
        if "character" in want:
            assert got.home_of(want["character"]) == want["home"], want
        elif "institution" in want:
            assert set(got.bases_of(want["institution"])) == set(want["homes"]), want
        else:
            at = want["location"]
            assert _pairs(got.holders_of(at)) == _pairs(want["held_by"]), want
            assert _pairs(got.staff_of(at)) == _pairs(want["staff"]), want
            assert set(got.at_home(at)) == set(want["at_home"]), want


def test_the_fixture_is_the_whole_one() -> None:
    assert (len(CASES), sum(len(c["want"]) for c in CASES)) == (79, 262)


def test_each_tie_names_its_relation_and_two_institutions_give_two() -> None:
    r = _tie("Holding", subtype=" Owner ", institutions=["guild", "crown", "guild"])
    ties = location_ties({}, [r]).ties
    assert ties == [LocationTie("holding", "Owner", who, "institutions", "mill", r) for who in ("guild", "crown")]
    assert ties[0].relation is r


def test_asked_from_the_other_side_each_pair_once() -> None:
    got = location_ties(
        {},
        [
            _tie("Holding", subtype="Owner", actor="tam"),
            _tie("Holding", subtype="Owner", actor="tam"),
            _tie("Holding", subtype="Tenant", actor="tam"),
            _tie("Staff", actor="tam", locations=["tower"]),
        ],
    )
    assert got.holdings_of("tam") == [("mill", "Owner"), ("mill", "Tenant")]
    assert got.works_at("tam") == [("tower", None)]
    assert (got.holdings_of("nobody"), got.works_at("mill"), got.bases_of("tam"), got.home_of("tam")) == (
        [],
        [],
        [],
        None,
    )
    assert len(got.ties) == 4  # the same tie written twice is two ties and one pair


def test_hidden_and_proposed_are_read_only_when_asked_for() -> None:
    world = [_tie("Home", actor="mara", hidden=True), _tie("Home", actor="tam", **{PROPOSED_MARK: {"by": "an AI"}})]

    def homes(**opts: bool) -> list[str | None]:
        got = location_ties({}, world, **opts)
        return [got.home_of("mara"), got.home_of("tam")]

    assert homes() == [None, None]
    assert homes(hidden=True) == ["mill", None]
    assert homes(proposed=True) == [None, "mill"]
    assert homes(hidden=True, proposed=True) == ["mill", "mill"]


def test_the_worlds_now_is_read_as_the_api_names_it_too() -> None:
    world = [_tie("Home", actor="mara", start_date=20)]
    assert location_ties({"time_range_current": 10}, world).home_of("mara") is None
    assert location_ties({"time_range_current": 20}, world).home_of("mara") == "mill"
    assert location_ties({"time_range_current": 0}, world).home_of("mara") == "mill"  # a 0 is no now


def test_odd_input() -> None:
    r = _tie("Home", actor="mara")
    before = copy.deepcopy(r)
    rows: list[Any] = [None, 7, "x", [], {}, {"type": 3}, MappingProxyType(r)]
    assert location_ties(MappingProxyType({}), tuple(rows)).home_of("mara") == "mill"
    assert r == before
    not_worlds: tuple[Any, ...] = (None, [], "x")
    for world in not_worlds:
        with pytest.raises(TypeError, match="location_ties: world is"):
            location_ties(world, [])
    not_lists: tuple[Any, ...] = (None, {}, "x")
    for elements in not_lists:
        with pytest.raises(TypeError, match="location_ties: elements is"):
            location_ties({}, elements)
