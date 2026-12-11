"""link_fields against the vendored distribution's schema.json, read here at test time rather than restated: every
link field of every type is listed for its own pair, nothing else is, a Pin's generic link never is, and anything
that is not a type slug as written gives an empty list. The npm SDK's linkFields test reads the same file and holds
the same counts, so the two packages answer alike."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from onlyworlds import ELEMENT_TYPES, link_fields

DOC = json.loads(
    (Path(__file__).resolve().parents[1] / "codegen" / "schema-dist" / "schema.json").read_text(encoding="utf-8")
)
LINKS = [
    {"on": t, "field": f["name"], "target": f["target"], "kind": f"{f['kind']}_link"}
    for t, fields in DOC["types"].items()
    for f in fields
    if f["kind"] in ("single", "multi")
]


def _key(link: Mapping[str, object]) -> str:
    return f"{link['on']}.{link['field']}->{link['target']}:{link['kind']}"


def test_every_link_field_is_listed_for_its_own_pair_and_nothing_else() -> None:
    listed: set[str] = set()
    for a in ELEMENT_TYPES:
        for b in ELEMENT_TYPES:
            for link in link_fields(a, b):
                assert (link["on"], link["target"]) in ((a, b), (b, a)), f"{a}+{b} lists {_key(link)}"
                listed.add(_key(link))
    want = {_key(link) for link in LINKS}
    assert listed == want, f"listed {len(listed)}, the schema has {len(want)} link fields"


def test_both_orders_give_the_same_fields_the_first_types_first() -> None:
    ab = link_fields("construct", "location")
    ba = link_fields("location", "construct")
    assert len(ab) == 9
    assert {_key(x) for x in ab} == {_key(x) for x in ba}
    assert ab[0]["on"] == "construct"
    assert ba[0]["on"] == "location"


def test_one_type_twice_lists_each_field_once() -> None:
    ll = link_fields("location", "location")
    assert len(ll) == len([x for x in LINKS if x["on"] == "location" and x["target"] == "location"]) == 5
    assert len({x["field"] for x in ll}) == len(ll)


def test_character_and_location_in_the_schemas_order() -> None:
    want = [x for x in LINKS if (x["on"], x["target"]) in (("character", "location"), ("location", "character"))]
    assert [_key(x) for x in link_fields("character", "location")] == [_key(x) for x in want]


def test_a_pins_generic_link_is_never_listed_and_a_wrong_slug_gives_nothing() -> None:
    for t in ELEMENT_TYPES:
        assert all(x["field"] not in ("element", "element_id", "element_type") for x in link_fields("pin", t))
    assert link_fields("Character", "location") == []
    assert link_fields("character", "nope") == []
    assert link_fields(None, "location") == []
    fresh = link_fields("character", "location")
    fresh[0]["field"] = "changed"
    assert link_fields("character", "location")[0]["field"] != "changed"
