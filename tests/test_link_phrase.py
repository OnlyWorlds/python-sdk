"""link_phrase against the vendored distribution's phrases.json and schema.json, read here at test time rather than
restated: every row of the file is answered as written, every link field has a row, one without would answer with its
label, and nothing that is not a link between two types answers at all. The npm SDK's linkPhrase test holds the
same rows."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from onlyworlds import ELEMENT_TYPES, field_label, link_fields, link_phrase
from onlyworlds._schema import LINK_PHRASES

DIST = Path(__file__).resolve().parents[1] / "codegen" / "schema-dist"
DOC = json.loads((DIST / "schema.json").read_text(encoding="utf-8"))
PHRASES: dict[str, dict[str, str]] = json.loads((DIST / "phrases.json").read_text(encoding="utf-8"))["phrases"]
LINKS = [(t, f["name"]) for t, fields in DOC["types"].items() for f in fields if f["kind"] in ("single", "multi")]


def test_every_row_of_the_file_is_answered_as_written() -> None:
    assert PHRASES
    for key, row in PHRASES.items():
        on, field = key.split(".")
        assert link_phrase(on, field) == {**row, "from": "phrases"}, key


def test_every_link_field_of_the_standard_has_words_of_its_own() -> None:
    """Since serial 171."""
    assert [f"{t}.{f}" for t, f in LINKS if f"{t}.{f}" not in PHRASES] == []
    assert len(PHRASES) == len(LINKS)


def test_a_link_field_with_no_row_answers_with_its_label(monkeypatch: pytest.MonkeyPatch) -> None:
    """A field a later serial adds before its words are: every row is taken out in turn."""
    for t, f in LINKS:
        with monkeypatch.context() as m:
            m.delitem(LINK_PHRASES, f"{t}.{f}")
            label = field_label(f)
            assert link_phrase(t, f) == {"out": label, "back": label, "side": "out", "from": "label"}, f"{t}.{f}"


def test_it_answers_for_exactly_the_fields_link_fields_lists() -> None:
    listed = {(x["on"], x["field"]) for a in ELEMENT_TYPES for b in ELEMENT_TYPES for x in link_fields(a, b)}
    assert listed == set(LINKS)
    assert all(link_phrase(t, f) is not None for t, f in listed)


def test_nothing_that_is_not_a_link_between_two_types_answers() -> None:
    for t, f in [
        ("character", "name"),  # a base field
        ("character", "physicality"),  # a text field of the type's own
        ("pin", "element"),  # the generic link, as the schema names it
        ("pin", "element_id"),  # and as the field table holds it
        ("pin", "element_type"),
        ("Character", "birthplace"),  # a slug as written
        ("character", "Birthplace"),
        ("character", "x_rival"),  # an extension field
        ("world", "name"),
        ("character.birthplace", ""),
        (None, "birthplace"),
        ("character", 7),
        (["character"], {}),
    ]:
        assert link_phrase(t, f) is None, (t, f)


def test_each_answer_is_a_fresh_dict() -> None:
    a = link_phrase("character", "birthplace")
    b = link_phrase("character", "birthplace")
    assert a is not None and b is not None
    a["out"] = "changed"
    assert b["out"] != "changed" and link_phrase("character", "birthplace") == b
