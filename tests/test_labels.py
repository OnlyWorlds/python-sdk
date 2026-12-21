"""field_label's house rule, with the npm SDK's own cases, and field_description against the vendored
distribution's schema.json, read here at test time rather than restated."""

from __future__ import annotations

import json
from pathlib import Path

from onlyworlds import ELEMENT_TYPES, FIELD_ACRONYMS, FIELD_KINDS, field_description, field_label
from onlyworlds._schema import WORLD_FIELDS

DIST = Path(__file__).resolve().parents[1] / "codegen" / "schema-dist"
DOC = json.loads((DIST / "schema.json").read_text(encoding="utf-8"))


def _desc(fields: list[dict[str, str]], name: str) -> str:
    return next(f["desc"] for f in fields if f["name"] == name)


def test_a_label_is_sentence_case_with_acronyms_and_capitals_kept() -> None:
    for name, want in {
        "birth_date": "Birth date",
        "image_url": "Image URL",
        "url": "URL",
        "id_card": "ID card",
        "time_range_current": "Time range current",
        "name": "Name",
        "Mixed_CASE_Name": "Mixed CASE name",
        "STR": "STR",
        "max_HP": "Max HP",
        "STR2_bonus": "STR2 bonus",
        "plan_B": "Plan B",
        "Strength": "Strength",
        "x_mood": "X mood",  # an extension prefix is the caller's to drop
        "\U00010428b_\U00010428b": "\U00010400b \U00010428b",  # a letter outside the basic plane
        "": "",
        "a__b": "A  b",
        "_x": " x",
        "éclat_ÉTÉ": "Éclat ÉTÉ",
        "éclat_ÉÉ": "Éclat éé",  # only a word with one of A to Z in it is read as written in capitals
    }.items():
        assert field_label(name) == want, name
    assert all(a == a.lower() for a in FIELD_ACRONYMS)


def test_every_schema_field_has_a_label_and_a_sentence() -> None:
    seen = 0
    for t, fields in FIELD_KINDS.items():
        for name in fields:
            label = field_label(name)
            assert label[0].isupper() and "_" not in label, name
            assert field_description(t, name), f"{t}.{name}"
            seen += 1
    assert seen > 300


def test_a_types_own_field_a_base_field_and_the_worlds() -> None:
    assert field_description("character", "birthplace") == _desc(DOC["types"]["character"], "birthplace")
    for t in ELEMENT_TYPES:
        assert field_description(t, "name") == _desc(DOC["base"], "name"), t
    for name in WORLD_FIELDS:
        assert field_description("world", name) == _desc(DOC["world"], name), name
    assert field_description("world", "name") != field_description("character", "name")
    assert field_description("world", "supertype") is None


def test_both_halves_of_a_pins_element_link_and_its_own_name() -> None:
    element = next(f for f in DOC["types"]["pin"] if f["kind"] == "generic")
    assert field_description("pin", element["name"]) == element["desc"]
    assert field_description("pin", element["type_key"]) == (
        f"{element['desc']} (type discriminator half of the generic link)"
    )
    assert field_description("pin", element["id_key"]) == f"{element['desc']} (UUID half of the generic link)"
    assert field_description("marker", "element_type") is None


def test_what_the_standard_does_not_define_has_no_sentence() -> None:
    for t in ("character", "world"):
        for f in ("x_mood", "atlas_pinned", "mood", "", 7, None, ["name"]):
            assert field_description(t, f) is None, (t, f)
    for kind in ("dragon", "Character", "", "base", "types", None, 7, ["character"]):
        assert field_description(kind, "name") is None, kind
