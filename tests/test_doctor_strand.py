"""Flag 15 of the doctor (the strand profile, schema-dist ``profiles/strand.md``, rule 4 for readers): each of the nine
problems planted beside a world with nothing wrong, on both doors; what a key cannot see, never reported as missing;
and the values a world can hold that no rule expects. Nothing here touches the network."""

from __future__ import annotations

import copy
import datetime as dt
import io
import itertools
import json
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import FORMAT_VERSION, doctor, read_folder, write_folder
from onlyworlds.doctor import FLAGS, STRAND_FLAG, Report, doctor_api, doctor_folder, render_prose

REPO = Path(__file__).resolve().parent.parent
FIXTURE: dict[str, Any] = json.loads(
    (REPO / "codegen" / "schema-dist" / "profiles" / "strand.fixture.json").read_text(encoding="utf-8")
)
NOW = dt.datetime(2026, 12, 26, 12, 0, tzinfo=dt.UTC)


def uid(n: int) -> str:
    return f"019a7f00-0000-7000-8000-{n:012x}"


WORLD_ID, STORY, EVENT, HERO, PLACE, OTHER_PLACE, GHOST = (uid(n) for n in (1, 0xA1, 0xE1, 0xC1, 0xB1, 0xB2, 0xDEAD))

THREE = {"narrative": STORY, "character": HERO, "location": PLACE}
BEGUN_WITH_AN_EVENT = {"event": EVENT, "character": HERO, "location": PLACE}
FIVE = {"narrative": STORY, "event": EVENT, "location": PLACE}

Elements = dict[str, dict[str, Any]]


def elements(**changes: dict[str, Any]) -> Elements:
    """A world with nothing wrong in either form, by a short name; ``changes`` edits one element's fields."""
    out: Elements = {
        "story": {
            "id": STORY,
            "type": "narrative",
            "name": "The Long Winter",
            "events": [EVENT],
            "protagonist": HERO,
            "locations": [PLACE],
        },
        "event": {"id": EVENT, "type": "event", "name": "The Thaw", "characters": [HERO], "locations": [PLACE]},
        "hero": {"id": HERO, "type": "character", "name": "Ada", "location": PLACE},
        "place": {"id": PLACE, "type": "location", "name": "Greywater"},
        "other": {"id": OTHER_PLACE, "type": "location", "name": "The Docks"},
    }
    for name, fields in changes.items():
        out[name].update(fields)
    return out


NO_MARK = object()


def world_with(strand: Any) -> dict[str, Any]:
    world: dict[str, Any] = {"id": WORLD_ID, "name": "Winterland", "format_version": FORMAT_VERSION}
    return world if strand is NO_MARK else {**world, "x_strand": strand}


class Served:
    """The API's reads over fixed data; it has no write to call."""

    def __init__(self, bodies: list[dict[str, Any]], world: dict[str, Any], role: str | None = "owner") -> None:
        self.bodies, self.world, self.role = bodies, world, role

    def me(self) -> dict[str, Any]:
        return {} if self.role is None else {"role": self.role}

    def get_world(self) -> dict[str, Any]:
        return self.world

    def list_page(self, element_type: str, *, limit: int | None = None, cursor: str | None = None) -> dict[str, Any]:
        return {"data": [b for b in self.bodies if b["type"] == element_type], "has_more": False}

    def changes(self, *, since: str | None = None, limit: int | None = None) -> dict[str, Any]:
        return {"changes": [], "has_more": False, "head": 0}

    def world_proposals(self, **_: Any) -> dict[str, Any]:
        return {"data": [], "has_more": False}


def through_api(strand: Any, els: Elements | None = None, role: str | None = "owner") -> Report:
    return doctor_api(Served(list((els or elements()).values()), world_with(strand), role), now=NOW)


def from_folder(root: Path, strand: Any, els: Elements | None = None) -> Report:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for body in (els or elements()).values():
        grouped.setdefault(body["type"], []).append(body)
    write_folder(root, world_with(strand), grouped)
    return doctor_folder(read_folder(root), now=NOW)


def findings(report: Report) -> list[dict[str, Any]]:
    return [f for f in report.findings if f["flag"] == STRAND_FLAG]


#: A finding as a test writes it: the problem, the element's id (None for the World) and the evidence beside them.
Row = tuple[str, str | None, dict[str, Any]]


def rows(report: Report) -> list[Row]:
    out: list[Row] = []
    for f in findings(report):
        evidence = {k: v for k, v in f["evidence"].items() if k not in ("problem", "file")}
        out.append((f["evidence"]["problem"], f["element"]["id"] if f["element"] else None, evidence))
    return out


def both(tmp_path: Path, strand: Any, els: Elements | None = None) -> list[Row]:
    """The findings through both doors, which are the same."""
    folder = rows(from_folder(tmp_path / f"w{len(list(tmp_path.iterdir()))}", strand, els))
    assert rows(through_api(strand, els)) == folder
    return folder


def not_checked(report: Report) -> list[str]:
    return [item["check"] for item in report.compared[STRAND_FLAG]["not_checked"]]


# --- the flag, and a strand with nothing wrong ---------------------------------------------------------------


def test_the_flag_stands_after_14_in_every_list() -> None:
    assert STRAND_FLAG == "15"
    assert list(FLAGS)[-2:] == ["14", "15"]
    assert "STRAND_FLAG" in doctor.__all__ and STRAND_FLAG in doctor._UNITS


@pytest.mark.parametrize("strand", [THREE, BEGUN_WITH_AN_EVENT, FIVE], ids=["three", "event", "five"])
def test_a_strand_with_nothing_wrong(tmp_path: Path, strand: dict[str, Any]) -> None:
    assert both(tmp_path, strand) == []
    r = through_api(strand)
    form = "three" if "character" in strand else "five"
    assert r.compared[STRAND_FLAG] == {"n": 3, "of": 3, "form": form, "not_checked": []}
    assert r.ran[-1] == STRAND_FLAG


@pytest.mark.parametrize(
    "strand",
    [
        {"narrative": STORY, "character": None},
        {"character": HERO, "location": None},
        {"character": None, "location": PLACE},
        {"event": EVENT, "character": HERO, "narrative": None},
        {"narrative": STORY},
        {"narrative": STORY, "event": EVENT, "location": None},
        {"narrative": STORY, "event": None, "location": PLACE},
    ],
)
def test_a_part_nobody_has_chosen_yet_is_no_fault(tmp_path: Path, strand: dict[str, Any]) -> None:
    assert both(tmp_path, strand) == []


def test_a_part_neither_form_has_is_not_read(tmp_path: Path) -> None:
    assert both(tmp_path, {**THREE, "mood": 7}) == []


def test_a_world_without_a_strand_skips_the_flag(tmp_path: Path) -> None:
    for r in (through_api(NO_MARK), from_folder(tmp_path / "w", NO_MARK)):
        assert STRAND_FLAG not in r.ran and STRAND_FLAG not in r.compared
        (why,) = [x["why"] for x in r.not_run if x["flag"] == STRAND_FLAG]
        assert why == "the world has no strand (no x_strand on the World)"
    (why,) = [x["why"] for x in through_api(NO_MARK, role="guest").not_run if x["flag"] == STRAND_FLAG]
    assert "cannot see" in why  # the server leaves the key out when it names only what the reader may not see


def test_an_unreadable_world_json_skips_the_flag(tmp_path: Path) -> None:
    from_folder(tmp_path / "w", {"narrative": 5})
    (tmp_path / "w" / "world.json").write_text("{", encoding="utf-8")
    r = doctor_folder(read_folder(tmp_path / "w"), now=NOW)
    assert {"flag": STRAND_FLAG, "why": "world.json could not be read"} in r.not_run
    assert STRAND_FLAG not in r.ran


# --- the nine problems ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        None,
        STORY,
        "",
        7,
        True,
        [],
        [STORY],
        {},
        {"event": EVENT, "location": PLACE},
        {"narrative": ""},
        {"narrative": [STORY]},
        {**FIVE, "event": ""},
        {**FIVE, "location": 5},
        {**THREE, "character": ""},
        {**THREE, "location": {}},
        {"character": None},
        {"narrative": None, "event": None, "character": None, "location": None},
    ],
)
def test_shape(tmp_path: Path, value: Any) -> None:
    assert both(tmp_path, value) == [("shape", None, {"value": value})]


def test_the_folder_doors_finding_names_the_file(tmp_path: Path) -> None:
    (f,) = findings(from_folder(tmp_path / "w", None))
    assert f["evidence"]["file"] == "world.json"
    (f,) = findings(through_api(None))
    assert "file" not in f["evidence"]


@pytest.mark.parametrize(
    "bad",
    [
        "Ada",
        " ",
        HERO + " ",
        "\u3000" + HERO,
        HERO + "\n",
        HERO.replace("-", ""),
        "{" + HERO + "}",
        HERO[:-1],
        "g" * 36,
    ],
)
def test_id_format_and_not_missing_beside_it(tmp_path: Path, bad: str) -> None:
    assert both(tmp_path, {**THREE, "character": bad}) == [("id_format", None, {"member": "character", "id": bad})]


def test_id_format_in_a_strand_of_five(tmp_path: Path) -> None:
    assert both(tmp_path, {**FIVE, "event": "thaw"}) == [("id_format", None, {"member": "event", "id": "thaw"})]


def test_an_id_no_uuid_that_names_an_element_still_fills_its_place(tmp_path: Path) -> None:
    els = elements(hero={"id": "ada", "location": None}, story={"protagonist": "ada"})
    strand = {"narrative": STORY, "character": "ada"}
    assert both(tmp_path, strand, els) == [
        ("id_format", None, {"member": "character", "id": "ada"}),
        ("no_location", "ada", {}),
    ]


@pytest.mark.parametrize("part", ["narrative", "event", "location"])
def test_missing_in_a_strand_of_five(tmp_path: Path, part: str) -> None:
    # what hung off the one that is gone is not reported beside it
    assert both(tmp_path, {**FIVE, part: GHOST}) == [("missing", None, {"member": part, "id": GHOST})]


def test_missing_in_a_strand_of_three(tmp_path: Path) -> None:
    for part in THREE:
        assert both(tmp_path, {**THREE, part: GHOST}) == [("missing", None, {"member": part, "id": GHOST})]


def test_an_id_in_the_other_case_is_another_id(tmp_path: Path) -> None:
    upper = HERO.upper()
    assert upper != HERO
    assert both(tmp_path, {**THREE, "character": upper}) == [("missing", None, {"member": "character", "id": upper})]


def test_wrong_kind(tmp_path: Path) -> None:
    got = both(tmp_path, {**THREE, "character": OTHER_PLACE})
    assert got == [("wrong_kind", OTHER_PLACE, {"member": "character", "id": OTHER_PLACE})]
    got = both(tmp_path, {**FIVE, "narrative": HERO})
    assert got == [("wrong_kind", HERO, {"member": "narrative", "id": HERO})]
    got = both(tmp_path, {**FIVE, "event": OTHER_PLACE})
    assert got == [("wrong_kind", OTHER_PLACE, {"member": "event", "id": OTHER_PLACE})]


def test_same_id_is_the_one_finding_for_its_parts(tmp_path: Path) -> None:
    got = both(tmp_path, {**THREE, "location": HERO})
    assert got == [("same_id", HERO, {"members": ["character", "location"], "id": HERO})]
    got = both(tmp_path, {**FIVE, "location": EVENT})
    assert got == [("same_id", EVENT, {"members": ["event", "location"], "id": EVENT})]
    got = both(tmp_path, {**THREE, "location": GHOST, "character": GHOST})
    assert got == [("same_id", None, {"members": ["character", "location"], "id": GHOST})]
    (f,) = findings(through_api({**THREE, "location": GHOST, "character": GHOST}))
    assert "an id nothing in this world has" in f["reason"]
    (f,) = findings(through_api({**FIVE, "event": GHOST, "location": GHOST}, role="guest"))
    assert "nothing in this world" not in f["reason"]  # out of this key's sight is not gone
    got = both(tmp_path, {"narrative": STORY, "event": STORY, "character": STORY, "location": STORY})
    assert got == [("same_id", STORY, {"members": ["narrative", "event", "character", "location"], "id": STORY})]


def test_two_openers(tmp_path: Path) -> None:
    # The Event is not read, so nothing is asked of its links
    els = elements(event={"characters": [], "locations": []})
    assert both(tmp_path, {**THREE, "event": EVENT}, els) == [("two_openers", None, {})]


def test_one_id_as_the_story_and_the_event_is_same_id_alone(tmp_path: Path) -> None:
    got = both(tmp_path, {**THREE, "event": STORY})
    assert got == [("same_id", STORY, {"members": ["narrative", "event"], "id": STORY})]


def test_not_in_parent(tmp_path: Path) -> None:
    event = ("not_in_parent", EVENT, {"member": "event", "id": EVENT, "parent": STORY})
    place = ("not_in_parent", PLACE, {"member": "location", "id": PLACE, "parent": EVENT})
    assert both(tmp_path, FIVE, elements(story={"events": []})) == [event]
    assert both(tmp_path, FIVE, elements(event={"locations": [OTHER_PLACE]})) == [place]
    assert both(tmp_path, FIVE, elements(story={"events": []}, event={"locations": []})) == [event, place]
    # a bare string is no list, so it holds nothing
    assert both(tmp_path, FIVE, elements(story={"events": EVENT})) == [event]
    # a strand of three asks for none of this
    assert both(tmp_path, THREE, elements(story={"events": []}, event={"locations": []})) == []


@pytest.mark.parametrize("empty", [None, ""])
def test_no_location(tmp_path: Path, empty: Any) -> None:
    els = elements(hero={"location": empty, "birthplace": PLACE})
    for strand in (THREE, FIVE, {"character": HERO}):
        assert both(tmp_path, strand, els) == [("no_location", HERO, {})]


def test_no_location_is_the_strands_own_character(tmp_path: Path) -> None:
    els = elements(hero={"location": None})
    els["other hero"] = {"id": uid(0xC2), "type": "character", "name": "Bo", "location": PLACE}
    els["story"]["characters"] = [uid(0xC2)]
    # three: the one chosen, whoever the protagonist is; five: the story's protagonist
    assert both(tmp_path, {**THREE, "character": uid(0xC2)}, els) == []
    assert both(tmp_path, FIVE, els) == [("no_location", HERO, {})]


def test_a_location_that_leads_nowhere_is_flag_1s(tmp_path: Path) -> None:
    els = elements(hero={"location": GHOST, "birthplace": PLACE})
    assert both(tmp_path, THREE, els) == []
    assert [f["evidence"]["missing_id"] for f in through_api(THREE, els).findings if f["flag"] == "1"] == [GHOST]


def test_untied_is_asked_of_every_pair(tmp_path: Path) -> None:
    def untied(a: str, b: str) -> Row:
        return ("untied", a, {"id": a, "to": b})

    assert both(tmp_path, THREE, elements(story={"locations": []})) == [untied(STORY, PLACE)]
    assert both(tmp_path, THREE, elements(story={"protagonist": None})) == [untied(STORY, HERO)]
    assert both(tmp_path, THREE, elements(hero={"location": OTHER_PLACE})) == [untied(HERO, PLACE)]
    bare = elements(event={"characters": [], "locations": []}, hero={"location": OTHER_PLACE})
    got = both(tmp_path, BEGUN_WITH_AN_EVENT, bare)
    assert got == [untied(EVENT, HERO), untied(EVENT, PLACE), untied(HERO, PLACE)]
    # a strand of five is never asked
    assert both(tmp_path, FIVE, elements(story={"locations": []}, hero={"location": OTHER_PLACE})) == []


@pytest.mark.parametrize(
    ("holder", "field", "to"), [(t["from"], t["field"], t["to"]) for t in FIXTURE["ties"]], ids=lambda x: str(x)
)
def test_any_one_link_of_the_profiles_table_is_a_tie(holder: str, field: str, to: str) -> None:
    short = {"narrative": "story", "event": "event", "character": "hero", "location": "place"}
    ids = {"narrative": STORY, "event": EVENT, "character": HERO, "location": PLACE}
    els = elements(
        story={"protagonist": None, "locations": []},
        event={"characters": [], "locations": []},
        hero={"location": OTHER_PLACE},
    )
    strand: dict[str, Any] = {"character": None, holder: ids[holder], to: ids[to]}
    assert [r[0] for r in rows(through_api(strand, els))] == ["untied"]
    many = field in ("characters", "locations", "founders")
    els[short[holder]][field] = [ids[to]] if many else ids[to]
    assert rows(through_api(strand, els)) == []


def test_the_order_is_the_tables_then_the_parts(tmp_path: Path) -> None:
    strand = {"location": "x", "character": HERO, "event": GHOST, "narrative": PLACE}
    got = both(tmp_path, strand, elements(hero={"location": None}))
    assert [(r[0], r[2].get("member")) for r in got] == [
        ("id_format", "location"),
        ("missing", "event"),
        ("wrong_kind", "narrative"),
        ("two_openers", None),
        ("no_location", None),
    ]
    got = both(tmp_path, {"location": "x", "event": "y", "narrative": "z"})
    assert [r[2]["member"] for r in got] == ["narrative", "event", "location"]
    first, second = (json.dumps(through_api(strand).as_dict()) for _ in range(2))
    assert first == second


# --- what is unknown or out of sight ---------------------------------------------------------------------------


def stub(body: Mapping[str, Any]) -> dict[str, Any]:
    return {"id": body["id"], "type": body["type"], "name": body["name"], "known_of": True}


def test_what_a_stub_does_not_say_is_unknown(tmp_path: Path) -> None:
    els = elements()
    els["hero"] = stub(els["hero"])
    r = from_folder(tmp_path / "hero", THREE, els)
    assert rows(r) == [] and not_checked(r) == ["no_location", "untied"]
    assert all("Ada" in item["why"] for item in r.compared[STRAND_FLAG]["not_checked"])
    # a whole story lists its characters, so one it does not list is no tie, stub or not
    els["story"]["protagonist"] = None
    assert both(tmp_path, THREE, els) == [("untied", STORY, {"id": STORY, "to": HERO})]

    els = elements(hero={"location": OTHER_PLACE})
    els["place"] = stub(els["place"])  # its founders are unknown
    r = from_folder(tmp_path / "place", THREE, els)
    assert rows(r) == [] and not_checked(r) == ["untied"]

    els = elements()
    els["story"] = stub(els["story"])
    r = from_folder(tmp_path / "story", FIVE, els)
    assert rows(r) == [] and not_checked(r) == ["not_in_parent", "no_location"]
    els = elements()
    els["event"] = stub(els["event"])
    r = from_folder(tmp_path / "event", FIVE, els)
    assert rows(r) == [] and not_checked(r) == ["not_in_parent"]


def test_what_a_stub_does_say_counts(tmp_path: Path) -> None:
    els = elements()
    els["hero"] = {**stub(els["hero"]), "location": PLACE}
    r = from_folder(tmp_path / "w", THREE, els)
    assert rows(r) == [] and not_checked(r) == []


@pytest.mark.parametrize("role", ["contributor", "guest", "a role of tomorrow", None])
def test_a_key_that_sees_less_calls_nothing_missing(role: str | None) -> None:
    # a strand of five is served as stored, the ids of what the key cannot see included
    els = elements(story={"events": []})
    del els["event"], els["place"]
    r = through_api(FIVE, els, role)
    assert rows(r) == []
    assert {"missing", "not_in_parent"} <= set(not_checked(r))
    assert r.compared[STRAND_FLAG]["n"] == 1 and r.compared[STRAND_FLAG]["of"] == 3
    assert all(item["why"] for item in r.compared[STRAND_FLAG]["not_checked"])
    # a strand of three comes with those parts empty, a link to them left out
    els = elements(hero={"location": None})
    del els["place"]
    r = through_api({"narrative": STORY, "character": HERO, "location": None}, els, role)
    assert rows(r) == [] and not_checked(r) == ["missing", "id_format", "two_openers", "no_location"]
    r = through_api({"character": None, "location": None}, els, role)
    assert rows(r) == [] and not_checked(r) == ["missing"]


def test_a_hidden_protagonist_is_not_said_to_be_nowhere() -> None:
    els = elements(story={"protagonist": None})
    del els["hero"]
    r = through_api(FIVE, els, "contributor")
    assert rows(r) == [] and "no_location" in not_checked(r)


def test_a_key_that_sees_less_still_reports_what_it_sees() -> None:
    r = through_api(THREE, elements(story={"locations": []}), "contributor")
    assert rows(r) == [("untied", STORY, {"id": STORY, "to": PLACE})]
    r = through_api({**THREE, "event": EVENT, "location": "x"}, None, "contributor")  # an older server's answer
    assert [row[0] for row in rows(r)] == ["id_format", "two_openers"] and not_checked(r) == ["missing"]
    r = through_api({**FIVE, "event": "thaw"}, None, "guest")
    assert rows(r) == [("id_format", None, {"member": "event", "id": "thaw"})]
    r = through_api({**THREE, "location": OTHER_PLACE, "character": PLACE}, None, "guest")
    assert ("wrong_kind", PLACE, {"member": "character", "id": PLACE}) in rows(r)
    assert rows(through_api(None, None, "guest")) == [("shape", None, {"value": None})]


def test_a_co_builder_sees_what_the_owner_sees() -> None:
    assert rows(through_api({**THREE, "character": GHOST}, None, "co_builder")) == [
        ("missing", None, {"member": "character", "id": GHOST})
    ]


def test_an_element_that_waits_for_review_is_there_and_not_read(tmp_path: Path) -> None:
    els = elements(hero={"location": None, "x_review_proposed": {"by": "x", "at": "2026-12-01"}})
    r = from_folder(tmp_path / "w", THREE, els)
    assert rows(r) == [] and not_checked(r) == ["untied"]


# --- the words ---------------------------------------------------------------------------------------------------

EVERY_PROBLEM: list[tuple[Any, Elements, list[str]]] = [
    (None, elements(), ["shape"]),
    ({**THREE, "location": "here"}, elements(), ["id_format"]),
    ({**THREE, "event": GHOST}, elements(), ["missing", "two_openers"]),
    ({**THREE, "character": OTHER_PLACE}, elements(), ["wrong_kind"]),
    ({**THREE, "location": HERO}, elements(), ["same_id"]),
    (FIVE, elements(story={"events": []}, event={"locations": []}), ["not_in_parent", "not_in_parent"]),
    (
        BEGUN_WITH_AN_EVENT,
        elements(event={"characters": [], "locations": []}, hero={"location": None}),
        ["no_location", "untied", "untied", "untied"],
    ),
]


@pytest.mark.parametrize(("strand", "els", "problems"), EVERY_PROBLEM, ids=lambda x: "")
def test_a_reason_is_one_plain_sentence_with_names(strand: Any, els: Elements, problems: list[str]) -> None:
    report = through_api(strand, els)
    assert [f["evidence"]["problem"] for f in findings(report)] == problems
    names = {b["id"]: b["name"] for b in els.values()}
    for f in findings(report):
        reason = f["reason"]
        assert not re.search(r"\b(marks?|members?|slots?|openers?|profile|null)\b", reason, re.IGNORECASE), reason
        assert "\n" not in reason and ". " not in reason and not reason.endswith(".")
        assert not re.search(r"[0-9a-f]{8}-", reason), "an id stands in the evidence, not in the sentence"
        for key in ("id", "to", "parent"):
            if f["element"] is not None and key in f["evidence"]:
                assert f'"{names[f["evidence"][key]]}"' in reason
        assert f["element"] is None or f'"{f["element"]["name"]}"' in reason
        assert set(f) == {"flag", "element", "reason", "evidence"}
        assert reason in render_prose(report)


def test_the_prose_says_how_much_was_checked_and_what_was_not() -> None:
    els = elements()
    del els["place"]
    prose = render_prose(through_api(FIVE, els, "guest"))
    assert "2 of 3 ids in the strand looked up in the world" in prose
    assert "      not checked: this key may not see every element" in prose


# --- a world is other people's text ---------------------------------------------------------------------------------


def test_a_name_never_breaks_the_sentence() -> None:
    for name, shown in (
        ("A\nda\x1b[2J", '"A da [2J"'),
        ("x" * 5000, '"' + "x" * 120 + '…"'),
        ("\ud800", None),
        (7, None),
    ):
        (f,) = findings(through_api({"character": HERO}, elements(hero={"location": None, "name": name})))
        assert (shown or "the Character without a name") in f["reason"]


STRANGE: list[Any] = [
    None,
    True,
    0,
    -1.5,
    "",
    " ",
    "\ud800",
    "\x00",
    [],
    [None],
    [[HERO]],
    {},
    {"id": HERO},
    [{}, 7, PLACE],
]


def test_no_value_makes_it_fail_and_nothing_given_is_changed() -> None:
    fields = [
        (who, fname)
        for who, names in {
            "story": ("events", "protagonist", "characters", "locations", "name", "known_of", "x_review_proposed"),
            "event": ("characters", "locations", "supertype"),
            "hero": ("location", "birthplace", "name", "hidden"),
            "place": ("founders", "name"),
        }.items()
        for fname in names
    ]
    cases = [(strand, elements(**{who: {f: v}})) for strand in (THREE, FIVE) for who, f in fields for v in STRANGE]
    cases += [({**base, p: v}, elements()) for base in (THREE, FIVE) for p in (*THREE, "event") for v in STRANGE]
    cases += [(v, elements()) for v in STRANGE]
    for (strand, els), role in itertools.product(cases, ("owner", "guest")):
        bodies, world = list(els.values()), world_with(strand)
        before = copy.deepcopy((bodies, world))
        report = doctor_api(Served(bodies, world, role), now=NOW)
        assert (bodies, world) == before
        assert STRAND_FLAG in report.ran
        json.dumps(report.as_dict())
        render_prose(report)


def test_a_value_nested_without_end_is_said_and_not_repeated() -> None:
    deep: Any = HERO
    for _ in range(5000):
        deep = [deep]
    report = through_api({"narrative": deep})
    assert rows(report) == [("shape", None, {"value": "an object nested more than 200 deep"})]
    json.dumps(report.as_dict(), indent=2)
    render_prose(report)
    els = elements(hero={"location": deep})
    assert rows(through_api({"character": HERO}, els)) == [("no_location", HERO, {})]


def test_the_command_line_prints_half_a_character(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from_folder(tmp_path / "w", {"character": HERO}, elements(hero={"location": None}))
    (path,) = (tmp_path / "w" / "elements" / "character").iterdir()
    body = {**json.loads(path.read_text(encoding="utf-8")), "name": "Ada \ud800"}
    path.write_text(json.dumps(body), encoding="utf-8")
    out = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(out, encoding="utf-8"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="utf-8"))
    assert doctor.main([str(tmp_path / "w")]) == 1
    sys.stdout.flush()
    assert "Ada \\ud800" in out.getvalue().decode("utf-8")


#: What the owner's doctor names in the worlds of the strand's own fixture, read off the page; every other world of it
#: has nothing wrong.
IN_THE_FIXTURE: dict[str, list[str]] = {
    "harbour-event-left-the-story": ["not_in_parent"],
    "harbour-place-left-the-event": ["not_in_parent"],
    "harbour-hero-nowhere": ["no_location"],
    "harbour-wrong-kind": ["wrong_kind"],
    "harbour-old-shape": ["shape"],
    "harbour-wrong-kinds-in-the-lists": ["wrong_kind"],
    "harbour-a-place-named-as-the-event": ["same_id"],
    "harbour-event-empty-string": ["shape"],
    "harbour-events-as-a-bare-string": ["not_in_parent"],
    "harbour-location-a-number": ["shape"],
    "harbour-story-in-upper-case": ["missing"],
    "harbour-story-empty-string": ["shape"],
    "harbour-story-spaces": ["id_format"],
    "harbour-location-an-object": ["shape"],
    "harbour-no-narrative": ["shape"],
    "harbour-narrative-a-list": ["shape"],
    "harbour-event-one-space": ["id_format"],
    "harbour-event-a-tab": ["id_format"],
    "harbour-event-ideographic-space": ["id_format"],
    "harbour-location-spaces": ["id_format"],
    "harbour-event-and-location-spaces": ["same_id"],
    "harbour-story-id-a-space-in-front": ["id_format"],
    "harbour-event-id-a-space-behind": ["id_format"],
    "harbour-place-id-a-space-behind": ["id_format"],
    "three-a-tie-let-go-while-both-elements-stay": ["untied", "untied", "untied"],
    "three-the-chosen-character-is-not-the-protagonist": ["untied"],
    "three-a-multi-link-that-is-not-a-list-ties-nothing": ["untied", "untied"],
    "three-both-openers-the-story-is-read": ["two_openers"],
    "three-a-character-member-naming-a-location": ["wrong_kind"],
    "three-a-location-member-naming-a-character": ["wrong_kind"],
    "three-a-narrative-member-naming-an-event": ["wrong_kind"],
    "three-a-number-for-the-character-is-no-mark": ["shape"],
    "three-an-object-for-the-character-is-no-mark": ["shape"],
    "three-an-empty-string-for-the-character-is-no-mark": ["shape"],
    "three-an-empty-string-for-the-location-is-no-mark": ["shape"],
    "three-a-number-for-an-event-nobody-reads-is-no-mark": ["shape"],
    "three-a-null-character-and-nothing-else-is-no-mark": ["shape"],
    "three-four-null-members-are-no-mark": ["shape"],
    "three-a-character-id-with-a-space-behind-names-no-character": ["id_format"],
    "three-a-mark-naming-nothing-is-an-empty-strand": ["missing"],
    "three-both-openers-the-story-out-of-view": ["two_openers"],
    "three-a-list-in-a-single-link-ties-nothing": ["no_location", "untied"],
}


def test_the_fixtures_worlds() -> None:
    got: dict[str, list[str]] = {}
    for name, world in FIXTURE["worlds"].items():
        bodies = [{**b, "type": b["type"].strip().lower()} for b in world["elements"]]
        report = doctor_api(Served(bodies, world), now=NOW)
        assert (STRAND_FLAG in report.ran) == ("x_strand" in world)
        if problems := [f["evidence"]["problem"] for f in findings(report)]:
            got[name] = problems
    assert got == IN_THE_FIXTURE
