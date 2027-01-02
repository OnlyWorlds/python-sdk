"""``grew_from``: what an element, or a whole world, says it grew from. ``tests/fixtures/grew-from.cases.json`` is the
same file byte for byte as the npm SDK's (both suites hold its sha256), its answers written by hand; the profile's own
cases run beside it from the schema distribution, or from ``OW_GREW_FROM_FIXTURE``."""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from onlyworlds import grew_from

HERE = Path(__file__).resolve().parent
RAW = (HERE / "fixtures" / "grew-from.cases.json").read_bytes()
DOC: dict[str, Any] = json.loads(RAW.decode("utf-8"))
CASES: list[dict[str, Any]] = DOC["cases"]
PROFILE = Path(
    os.environ.get("OW_GREW_FROM_FIXTURE")
    or HERE.parent / "codegen" / "schema-dist" / "profiles" / "grew-from.fixture.json"
)
WORLD: str = DOC["world"]["id"]
ILSE, MILL, VAULT = (e["id"] for e in DOC["elements"][:3])


def _set(seeds: Any) -> list[str]:
    return sorted(json.dumps(s, sort_keys=True) for s in seeds)


def _ask(seeds: Any, case: dict[str, Any]) -> list[Any]:
    world, elements = ({**DOC, **case}[k] for k in ("world", "elements"))
    ask = case.get("ask", DOC["ask"])
    if ask == "world":
        world = {**world, "x_grew_from": seeds}
    elements = [{**e, "x_grew_from": seeds} if e["id"] == ask else e for e in elements]
    read = grew_from(world, elements, **case.get("options", {}))
    return list(read.of_world() if ask == "world" else read.of(ask))


def test_the_cases_file_is_the_pinned_bytes() -> None:
    assert hashlib.sha256(RAW).hexdigest() == "038465dce1f076db173f0fb0430163418c76cbbf2354b8e57cfd0f91db2fcb6d"
    assert len(CASES) == 44


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_seeds(case: dict[str, Any]) -> None:
    assert _set(_ask(case["seeds"], case)) == _set(case["want"])


@pytest.mark.skipif(not PROFILE.is_file(), reason="the schema distribution pinned here has no grew from profile yet")
def test_the_profiles_own_cases() -> None:
    """What a reader may not show is marked hidden, and then taken out of the world: no entry that names it by its
    address may tell the one from the other."""
    wrong: list[str] = []
    cases = json.loads(PROFILE.read_bytes())["cases"]
    for c in cases:
        marked = [{**e, "hidden": True} if e["id"] in c["may_not_show"] else e for e in c["elements"]]
        read = grew_from(c["world"], marked)
        got = read.of_world() if c["ask"] == "world" else read.of(c["ask"]["id"])
        if _set(got) != _set(c["want"]):
            wrong.append(c["name"])
    assert wrong == []
    assert len(cases) >= 118


def test_an_entry_about_a_hidden_element_leaves_no_trace() -> None:
    """Every entry of every case, pointed at the hidden element where it names the Mill: the answer with it and the
    answer without it are the same, whatever stands beside it."""
    tried = 0
    beside = [{"what": "a gate"}, {"at": f"ow://event/{DOC['elements'][4]['id']}"}]
    for case in CASES:
        if case.get("options") or not isinstance(case["seeds"], list):
            continue
        for entry in case["seeds"]:
            text = json.dumps(entry)
            pointed = text.replace(MILL, VAULT).replace(MILL.upper(), VAULT.upper())
            if pointed == text or case.get("ask", ILSE) != ILSE:
                continue
            tried += 1
            hers = {"world": DOC["world"]}
            assert _ask([*beside, json.loads(pointed)], hers) == _ask(beside, hers), pointed
    assert tried > 30


def test_the_marks_are_read_as_every_reader_here_reads_them() -> None:
    entry = [{"at": f"ow://location/{MILL}"}]
    for mark, shown in (
        ({"hidden": False}, True),
        ({"hidden": None}, True),
        ({"hidden": "yes"}, False),
        ({"x_review_proposed": {}}, True),
        ({"x_review_proposed": "by hand"}, False),
    ):
        rows: list[Any] = [
            {"type": "location", "id": MILL, **mark},
            {"type": "character", "id": ILSE, "x_grew_from": entry},
        ]
        assert bool(grew_from({"id": WORLD}, rows).of(ILSE)) is shown, mark


def test_odd_input_is_passed_over_and_a_wrong_argument_is_refused() -> None:
    entry = MappingProxyType({"what": "a gate"})
    rows: list[Any] = [
        None,
        3,
        "x",
        [],
        {},
        {"id": ""},
        {"id": 7},
        MappingProxyType({"id": "odd", "x_grew_from": (entry, 3)}),
    ]
    read = grew_from(MappingProxyType({}), tuple(rows))
    assert read.of("odd") == [{"what": "a gate"}]
    assert read.of("nobody") == [] and read.of_world() == []
    world: Any
    elements: Any
    for world in (None, [], "x"):
        with pytest.raises(TypeError, match="grew_from: world is"):
            grew_from(world, [])
    for elements in (None, {}, "x", iter(())):
        with pytest.raises(TypeError, match="grew_from: elements is"):
            grew_from({}, elements)
    for id in ("", None, 7):
        with pytest.raises(TypeError, match=r"grew_from\.of: id is"):
            read.of(id)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        grew_from({}, [], hiden=True)  # type: ignore[call-arg]


def test_nothing_given_is_written_and_an_answer_is_the_callers_own() -> None:
    elements = [{**e, "x_grew_from": [{"at": f"ow://location/{MILL}"}]} for e in DOC["elements"]]
    before = copy.deepcopy(elements)
    read = grew_from(DOC["world"], elements)
    first = read.of(ILSE)
    want = copy.deepcopy(first)
    first[0]["element"]["id"] = "x"  # type: ignore[typeddict-item]
    first.clear()
    assert read.of(ILSE) == want and elements == before


def test_many_seeds_cost_a_walk_each() -> None:
    """20,000 different seeds and 20,000 alike: comparing each with all before it would take minutes here."""
    seeds = [{"what": f"note {i}"} for i in range(20_000)] + [{"what": " a gate "}] * 20_000
    assert len(_ask(seeds, {})) == 20_001
