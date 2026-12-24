"""``family_tree``: who a Character's parents, spouses, children, brothers and sisters are. The shared cases
(``tests/fixtures/family-tree.cases.json``, the same bytes as the npm SDK's; both suites hold its sha256, every want
written by hand in the SDK's generator), compared as compact JSON so that key order counts; then what the cases cannot
hold: that an answer is the caller's own, the refusals, the numbers only Python has, and the time it takes."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
import time
from collections import OrderedDict
from pathlib import Path
from types import MappingProxyType
from typing import Any, get_args

import pytest

import onlyworlds
from onlyworlds import FamilyTree, FamilyUnreadReason, family_tree

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "family-tree.cases.json"
FIXTURE_SHA256 = "932088823c6bf9d820fd185708cbb759929467f743cc147ea3bec6c1e5323178"
DATA: dict[str, Any] = json.loads(FIXTURE.read_bytes())
NAMES = (
    "Family",
    "FamilyParent",
    "FamilyPerson",
    "FamilySibling",
    "FamilyTree",
    "FamilyUnion",
    "FamilyUnread",
    "FamilyUnreadReason",
    "family_tree",
)


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _tree_of(case: dict[str, Any]) -> FamilyTree:
    return family_tree(case["elements"], **{k: case[k] for k in ("hidden", "proposed") if k in case})


def _person(id: str) -> dict[str, Any]:
    return {"type": "character", "id": id}


def _parent(id: str, actor: str | None, *children: str) -> dict[str, Any]:
    return {
        "type": "relation",
        "id": id,
        "supertype": "Kinship",
        "subtype": "Parent",
        "actor": actor,
        "characters": list(children),
    }


def _marriage(id: str, a: str, b: str, start: Any = None) -> dict[str, Any]:
    return {
        "type": "relation",
        "id": id,
        "supertype": "Kinship",
        "subtype": "Marriage",
        "characters": [a, b],
        "start_date": start,
    }


def _partners(elements: list[Any]) -> list[str | None]:
    return [u["partner"] for u in family_tree(elements).of("a")["unions"]]


def test_the_family_profiles_own_cases_every_tie_of_every_character_as_a_set() -> None:
    path = Path(__file__).resolve().parents[1] / "codegen" / "schema-dist" / "profiles" / "family.fixture.json"
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    wrong, asked = [], 0
    for case in cases:
        tree = family_tree(case["elements"])
        for want in case["want"]:
            asked += 1
            f = tree.of(want["character"])
            sibs = {
                word: {s["id"] for s in f["siblings"] if s["half"] is half}
                for word, half in (("whole", False), ("half", True), ("untold", None))
            }
            got = {
                "character": f["id"],
                "parents": {p["id"] for p in f["parents"] if p["id"] is not None},
                "unnamed_parents": sum(len(p["relations"]) for p in f["parents"] if p["id"] is None),
                "spouses": {u["partner"] for u in f["unions"] if u["marriages"]},
                "children": {c["id"] for u in f["unions"] for c in u["children"]},
                "siblings": sibs,
            }
            said = {
                **want,
                **{k: set(want[k]) for k in ("parents", "spouses", "children")},
                "siblings": {k: set(v) for k, v in want["siblings"].items()},
            }
            if got != said:
                wrong.append(f"{case['name']}: {want['character']}")
    assert wrong == []
    assert (len(cases), asked) == (24, 88), "serial 172 has 24 cases and asks 88 Characters"


def test_the_cases_file_is_the_pinned_bytes_the_ones_the_npm_sdk_runs() -> None:
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256
    assert DATA["version"] == 1
    assert len(DATA["cases"]) == 21


@pytest.mark.parametrize("case", DATA["cases"], ids=[c["name"] for c in DATA["cases"]])
def test_every_shared_case(case: dict[str, Any]) -> None:
    tree = _tree_of(case)
    want = case["want"]
    assert _compact([tree.of(person["id"]) for person in want["of"]]) == _compact(want["of"])
    assert _compact(tree.unread) == _compact(want["unread"])


def test_the_nine_names_are_the_packages() -> None:
    module = sys.modules["onlyworlds.family_tree"]  # by name: the function hides the module on the package
    assert sorted(module.__all__) == sorted(NAMES)
    for name in NAMES:
        assert name in onlyworlds.__all__
        assert getattr(onlyworlds, name) is getattr(module, name)
    assert get_args(FamilyUnreadReason) == ("no_children", "one_person", "many_people")


def _scribble(value: Any) -> None:
    """Change every list and dict of an answer, the innermost first."""
    if isinstance(value, dict):
        for inner in value.values():
            _scribble(inner)
        value.clear()
    elif isinstance(value, list):
        for inner in value:
            _scribble(inner)
        value.append("scribble")


def test_an_answer_is_the_callers_own_and_the_elements_are_never_written_to() -> None:
    for case in DATA["cases"]:
        before = copy.deepcopy(case["elements"])
        tree = _tree_of(case)
        people = [person["id"] for person in case["want"]["of"]]
        for _ in range(2):
            for id in people:
                _scribble(tree.of(id))
            _scribble(tree.unread)
        assert _compact([tree.of(id) for id in people]) == _compact(case["want"]["of"])
        assert _compact(tree.unread) == _compact(case["want"]["unread"])
        assert _compact(case["elements"]) == _compact(before)


@pytest.mark.parametrize("elements", [None, {}, {"id": "a"}, "abc", 3, {1}, iter([])])
def test_elements_is_a_list_or_a_tuple(elements: Any) -> None:
    with pytest.raises(TypeError, match=r"^family_tree: elements"):
        family_tree(elements)


@pytest.mark.parametrize("id", ["", None, 3, b"a", ["a"]])
def test_of_takes_a_non_empty_string(id: Any) -> None:
    with pytest.raises(TypeError, match=r"^family_tree\.of: id"):
        family_tree([]).of(id)


def test_a_tuple_is_read_as_a_list_is_and_any_mapping_is_an_element() -> None:
    rows = [_person("a"), _person("b"), _parent("r", "a", "b")]
    want = family_tree(rows).of("b")
    assert want["parents"] == [{"id": "a", "known": True, "relations": ["r"]}]
    assert family_tree(tuple(rows)).of("b") == want
    assert family_tree([MappingProxyType(rows[0]), OrderedDict(rows[1]), MappingProxyType(rows[2])]).of("b") == want
    assert family_tree([None, 3, "x", [], *rows, ("id", "a")]).of("b") == want


def test_an_id_no_relation_names_has_empty_lists() -> None:
    assert family_tree([]).of("nobody") == {
        "id": "nobody",
        "known": False,
        "parents": [],
        "unions": [],
        "siblings": [],
        "loop": None,
    }


def test_words_are_trimmed_by_white_space_and_folded_never_by_strip_or_lower() -> None:
    def parents(**words: str) -> int:
        return len(family_tree([{**_parent("r", "a", "b"), **words}]).of("b")["parents"])

    assert parents(supertype="\u3000KIN\u017fHIP\u0085") == 1  # the long s folds to s; str.lower leaves it
    assert parents(type="\u00a0Relation ") == 1
    assert parents(subtype="\x1cParent") == 0  # str.strip takes U+001C, which is not White_Space
    assert parents(subtype="\ufeffParent") == 0


def test_a_bool_is_no_date_and_a_float_is_one() -> None:
    # True would be 1 and stand first; with no date it stands after every dated marriage.
    assert _partners([_marriage("m1", "a", "b", True), _marriage("m2", "a", "c", 5)]) == ["c", "b"]
    assert _partners([_marriage("m1", "a", "b", 2), _marriage("m2", "a", "c", 1.5)]) == ["c", "b"]
    assert _partners([_marriage("m1", "a", "b", "1"), _marriage("m2", "a", "c", -5)]) == ["c", "b"]


def test_a_start_is_ordered_as_the_float_json_reads_in_the_npm_sdk() -> None:
    # 2**53 + 1 is 2**53 as a float: the two are one date, and the partner's id decides.
    assert _partners([_marriage("m1", "a", "b", 2**53 + 1), _marriage("m2", "a", "c", 2**53)]) == ["b", "c"]
    # Past the largest float is infinity, and never an OverflowError.
    huge = 10**400
    assert _partners(
        [_marriage("m1", "a", "b", huge), _marriage("m2", "a", "c", 9), _marriage("m3", "a", "d", -huge)]
    ) == [
        "d",
        "c",
        "b",
    ]
    # NaN orders nothing: it is no date.
    assert _partners([_marriage("m1", "a", "b", float("nan")), _marriage("m2", "a", "c", 9)]) == ["c", "b"]


def test_a_union_is_placed_by_its_earliest_marriage_whichever_relation_names_it() -> None:
    early, late, other = _marriage("m1", "a", "c", 1), _marriage("m3", "a", "c", 9), _marriage("m2", "a", "b", 5)
    assert _partners([early, late, other]) == ["c", "b"]
    assert _partners([{**early, "start_date": 9}, {**late, "start_date": 1}, other]) == ["c", "b"]


def test_a_loop_is_the_shortest_line_wherever_the_longer_one_is_named() -> None:
    short = [_parent("s1", "d", "a"), _parent("s2", "a", "d")]
    for first in ("r1", "t1"):  # before the short line, and after it
        long = [_parent(first, "b", "a"), _parent("t2", "c", "b"), _parent("t3", "a", "c")]
        tree = family_tree([*short, *long])
        assert [tree.of(id)["loop"] for id in "abcd"] == [["a", "d"], ["b", "c", "a"], ["c", "a", "b"], ["d", "a"]]


def test_a_loop_answered_is_the_callers_own() -> None:
    tree = family_tree([_parent("r1", "a", "b"), _parent("r2", "b", "c"), _parent("r3", "c", "a")])
    for id in "abc":
        _scribble(tree.of(id))
    assert [tree.of(id)["loop"] for id in "abc"] == [["a", "c", "b"], ["b", "a", "c"], ["c", "b", "a"]]


def test_a_loop_is_told_to_those_in_it_and_no_others_across_two_rings() -> None:
    # a <- b <- a, then a long way down to c <- d <- e <- c, and f below them all; b has a second parent above.
    tree = family_tree(
        [
            _parent("r1", "a", "b"),
            _parent("r2", "b", "a", "mid"),
            _parent("r3", "mid", "c"),
            _parent("r4", "c", "d"),
            _parent("r5", "d", "e", "f"),
            _parent("r6", "e", "c"),
            _parent("r7", "top", "b"),
        ]
    )
    loops = {id: tree.of(id)["loop"] for id in ("a", "b", "c", "d", "e", "f", "mid", "top")}
    assert loops == {
        "a": ["a", "b"],
        "b": ["b", "a"],
        "c": ["c", "e", "d"],
        "d": ["d", "c", "e"],
        "e": ["e", "d", "c"],
        "f": None,
        "mid": None,
        "top": None,
    }


def _line(n: int) -> list[Any]:
    """One line of descent, n generations: the deepest a world can go."""
    return [*map(_person, map(str, range(n))), *(_parent(f"r{i}", str(i), str(i + 1)) for i in range(n - 1))]


def _houses(n: int) -> list[Any]:
    """Houses of ten: a couple, and eight children by both, each the parent of one in the next house."""
    rows: list[Any] = [_person(str(i)) for i in range(n)]
    for h in range(0, n, 10):
        children = [str(h + k) for k in range(2, 10)]
        rows += [_parent(f"p{h}", str(h), *children), _parent(f"q{h}", str(h + 1), *children)]
        rows.append(_marriage(f"m{h}", str(h), str(h + 1), h))
        rows += [_parent(f"s{h}-{k}", str(h + k), str(h + 10 + k)) for k in range(2, 10) if h + 10 < n]
    return rows


def _ring(n: int) -> list[Any]:
    """One loop of n people: every answer holds them all."""
    return [*_line(n), _parent("back", str(n - 1), "0")]


def _one_parent(n: int) -> list[Any]:
    """One child named by every Relation, with one parent: many rows for one tie."""
    return [*map(_person, map(str, range(n))), *(_parent(f"r{i}", "0", "1") for i in range(n))]


@pytest.mark.parametrize("make", [_line, _houses, _ring, _one_parent])
def test_a_world_of_20000_is_read_and_everyone_asked_without_a_search_for_each(make: Any) -> None:
    # The process's own time, so other work on the machine does not count. Each takes under 5 seconds; a search of the
    # ring for each person takes over 90.
    elements = make(20_000)
    started = time.process_time()
    tree = family_tree(elements)
    known = sum(tree.of(str(i))["known"] for i in range(20_000))
    took = time.process_time() - started
    assert known == 20_000
    assert took < 30, f"{took:.1f} s"
