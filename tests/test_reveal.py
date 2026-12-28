"""``reveal``: what a reader partway through a book has met. The rule is held by the profile's own fixture
(``codegen/schema-dist/profiles/reveal.fixture.json``); what follows it here is what that file cannot say: the
elements as a tool draws them, the marks, odd input, and that an answer costs a walk and no recursion."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

import onlyworlds
from onlyworlds import Reveal, Revealed, reveal

FIXTURE = Path(__file__).resolve().parents[1] / "codegen" / "schema-dist" / "profiles" / "reveal.fixture.json"
CASES: list[dict[str, Any]] = json.loads(FIXTURE.read_bytes())["cases"]


def _tale(id: str, parent: Any, order: Any, **more: Any) -> dict[str, Any]:
    return {"type": "narrative", "id": id, "name": id, "parent_narrative": parent, "order": order, **more}


def _person(id: str, **more: Any) -> dict[str, Any]:
    return {"type": "character", "id": id, "name": id, **more}


def _book() -> list[dict[str, Any]]:
    """Three chapters: Ada in the first, Bo in the second, Cy in the last; Ada and Cy are friends."""
    return [
        _tale("book", None, None),
        _tale("c1", "book", 1, characters=["ada"], protagonist="ada"),
        _tale("c2", "book", 2, characters=["bo"], relations=["tie"]),
        _tale("c3", "book", 3, characters=["cy"]),
        _person("ada", friends=["cy", "bo"], location="mill", description="She will marry Cy."),
        _person("bo"),
        _person("cy"),
        {"type": "location", "id": "mill", "name": "The mill"},
        {"type": "relation", "id": "tie", "actor": "dan", "characters": ["ada"], "events": ["fire"]},
    ]


def _at(book: Reveal, id: str) -> Revealed:
    got = book.at(id)
    assert got is not None
    return got


def _links(rows: Any) -> set[tuple[str, str, str]]:
    return {(x["from"], x["field"], x["to"]) for x in rows}


def test_the_profiles_own_cases() -> None:
    wrong: list[str] = []
    asked = silent = 0
    for case in CASES:
        book = reveal(case["elements"])
        for want in case["want"]:
            asked += 1
            got = book.at(want["at"])
            if want.get("no_reading"):
                silent += 1
                right = got is None
            else:
                left = _links(want.get("left_out", []))
                right = (
                    got is not None
                    and got["at"] == want["at"]
                    and got["met"] == sorted(set(want["met"]))
                    and got["taken_back"] == sorted(set(want["taken_back"]))
                    and got["one"] == sorted(sorted(g) for g in want.get("one", []))
                    and got["called"] == {id: sorted(set(names)) for id, names in want.get("called", {}).items()}
                    and _links(got["left_out"]) == left
                    # and the cut itself holds what it says: the met elements that are here, no link left out
                    and {e["id"] for e in got["elements"]} == {e["id"] for e in case["elements"]} & set(want["met"])
                    and not any(
                        to in (v if isinstance(v := e.get(field), list) else [v])
                        for e in got["elements"]
                        for from_, field, to in left
                        if e["id"] == from_
                    )
                )
            if not right:
                wrong.append(f"{case['name']}: {want['at']}")
    assert wrong == []
    assert (len(CASES), asked, silent) == (89, 394, 8)


def test_later_names() -> None:
    def named(id: str, parent: str, name: Any, **more: Any) -> dict[str, Any]:
        return {**_tale(id, parent, None, supertype=" NAMED ", characters=["stranger"]), "name": name, **more}

    rows = [
        _tale("book", None, None),
        _tale("c1", "book", 1, characters=["stranger"]),
        _tale("c2", "book", 2),
        _tale("c3", "book", 3),
        named("n1", "c2", "Wren"),
        named("n2", "c3", "Marshal Ashe", protagonist="maid"),  # who tells it is not named by it
        named("n3", "c3", "Wren"),
        named("n4", "c2", "  "),
        named("n5", "c2", 7),
        named("n6", "c2", "Two", objects=["ring"]),
        named("n7", "c2", "None", characters=[]),
        named("n8", "c3", "The Gull", characters=[], objects=["boat"]),  # nobody here, and named all the same
        _person("stranger"),
        _person("maid"),
    ]
    last = {"boat": ["The Gull"], "stranger": ["Marshal Ashe", "Wren"]}
    assert [_at(reveal(rows), c)["called"] for c in ("c1", "c2", "c3")] == [{}, {"stranger": ["Wren"]}, last]
    # one that is hidden tells nothing
    assert _at(reveal([{**r, "hidden": True} if r["id"] == "n1" else r for r in rows]), "c2")["called"] == {}


def test_one_person_under_several_names() -> None:
    def same(id: str, actor: Any, characters: Any, **more: Any) -> dict[str, Any]:
        return {
            "type": "relation",
            "id": id,
            "supertype": "Same person",
            "actor": actor,
            "characters": characters,
            **more,
        }

    rows = [
        _tale("book", None, None),
        _tale("c1", "book", 1, characters=["priest", "lord", "maid"]),
        _tale("c2", "book", 2, relations=["r1"]),
        _tale("c3", "book", 3, relations=["r2", "r3"]),
        _tale("c4", "book", 4, relations=["r4", "r5"]),
        _tale("back", "c4", None, supertype="Taken back", relations=["r3"]),
        *map(_person, ("priest", "lord", "count", "maid", "spy")),
        same("r1", "abbot", ["priest"]),  # the abbot is nobody here, and is one with the priest
        same("r2", "count", ["abbot", "lord", "count"]),
        same("r3", "spy", ["maid"]),
        same("r4", None, "maid"),
        same("r5", "maid", ["cook"], supertype="Sisters"),
    ]
    all_four = ["abbot", "count", "lord", "priest"]
    assert [_at(reveal(rows), c)["one"] for c in ("c1", "c2", "c3", "c4")] == [
        [],
        [["abbot", "priest"]],
        [all_four, ["maid", "spy"]],
        [all_four],
    ]
    # an empty actor names nobody, so two joinings that leave it empty do not meet in it
    empty = [
        {**r, "actor": "", "characters": [*r["characters"], f"{r['id']}-other"]} if r["id"] in ("r1", "r3") else r
        for r in rows
    ]
    assert _at(reveal(empty), "c3")["one"] == [["abbot", "count", "lord"], ["maid", "r3-other"], ["priest", "r1-other"]]
    # a joining that is met and not here to be read joins nobody
    hidden = [{**r, "hidden": True} if r["id"] == "r2" else r for r in rows]
    assert _at(reveal(hidden), "c3")["one"] == [["abbot", "priest"], ["maid", "spy"]]


def test_the_elements_at_a_chapter() -> None:
    here = _at(reveal(_book()), "c1")
    assert here["elements"] == [
        _tale("c1", "book", 1, characters=["ada"], protagonist="ada"),  # where it stands is kept, met or not
        _person("ada", friends=[], location=None, description="She will marry Cy."),
    ]
    assert here["left_out"] == [
        {"from": "ada", "field": "friends", "to": "bo"},
        {"from": "ada", "field": "friends", "to": "cy"},
        {"from": "ada", "field": "location", "to": "mill"},
    ]
    after = _at(reveal(_book()), "c2")
    assert after["met"] == ["ada", "bo", "c1", "c2", "dan", "tie"]  # dan is nobody here, and is met by the tie
    assert [e["id"] for e in after["elements"]] == ["c1", "c2", "ada", "bo", "tie"]
    assert after["elements"][2]["friends"] == ["bo"]
    assert after["elements"][4]["events"] == []


@pytest.mark.parametrize(
    ("opts", "more"),
    [
        ({}, []),
        ({"hidden": True}, ["h", "hal"]),
        ({"proposed": True}, ["p", "pia"]),
        ({"hidden": True, "proposed": True}, ["h", "hal", "p", "pia"]),
    ],
)
def test_marks_are_read_when_asked_for_and_a_room_element_never(opts: dict[str, bool], more: list[str]) -> None:
    rows = [
        *_book(),
        _tale("h", "book", 0, characters=["hal"], hidden=True),
        _tale("p", "book", 0, characters=["pia"], x_review_proposed={"by": "ada"}),
        _tale("m", "book", 0, characters=["mo"], supertype="Message", x_room_of="ada"),
    ]
    assert _at(reveal(rows, **opts), "c1")["met"] == ["ada", "c1", *more]
    assert (reveal(rows, **opts).at("h") is None) is ("h" not in more)


def test_odd_input() -> None:
    rows: list[Any] = [None, 3, "x", [], {}, {"type": "narrative"}, _tale("a", None, None, characters=["old"])]
    rows.append(MappingProxyType(_tale("a", None, None, characters=["", None, 7, "new"], events="one", objects={})))
    book = reveal(rows)
    assert _at(book, "a")["met"] == ["a", "new", "one"]  # of two rows with one id the last is read
    assert reveal([_tale("a", None, None), _tale("a", None, None, hidden=True)]).at("a") is None
    assert _at(reveal(({**_tale("a", None, None), "characters": ("b",)},)), "a")["met"] == ["a", "b"]
    assert book.at("nobody") is None
    bad: tuple[Any, ...] = (None, {}, "a", iter([]))
    for wrong in bad:
        with pytest.raises(TypeError, match="elements is a list"):
            reveal(wrong)
    no_ids: tuple[Any, ...] = ("", None, 3)
    for no_id in no_ids:
        with pytest.raises(TypeError, match="id is a Narrative's id"):
            book.at(no_id)


@pytest.mark.parametrize(
    ("order", "met"),
    [(2**53 - 2, ["x", "y"]), (-(2**53) + 1, ["x", "y"]), (-(2**53), ["y"]), (-(10**400), ["y"]), (-1e300, ["y"])],
)
def test_an_order_past_what_javascript_holds_exactly_is_missing(order: Any, met: list[str]) -> None:
    book = reveal([_tale("b", None, None), _tale("x", "b", order), _tale("y", "b", 2**53 - 1)])
    assert _at(book, "y")["met"] == met


def test_an_answer_is_the_callers_own() -> None:
    rows = _book()
    book = reveal(rows)
    first = copy.deepcopy(_at(book, "c1"))
    got = _at(book, "c1")
    got["met"].append("x")
    got["left_out"].pop()
    got["elements"][0]["characters"].append("x")
    got["elements"][1]["name"] = "x"
    got["elements"].pop()
    assert book.at("c1") == first
    assert rows == _book()


def test_a_long_chain_is_read_without_recursion() -> None:
    n = 20_000

    def chain(first: str | None) -> Reveal:
        return reveal([_tale(f"n{i}", f"n{i - 1}" if i else first, 1) for i in range(n)])

    book = chain(None)
    assert len(_at(book, "n0")["met"]) == n
    assert _at(book, f"n{n - 1}")["met"] == [f"n{n - 1}"]
    assert chain(f"n{n - 1}").at("n7") is None


def test_the_names_are_public() -> None:
    assert {"Reveal", "RevealLeftOut", "Revealed", "reveal"} <= set(onlyworlds.__all__)
