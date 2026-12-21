"""The words a tool shows for a field: its label, and what it means. The npm SDK's ``fieldLabel``,
``fieldDescription`` and ``FIELD_ACRONYMS``, the same answers.

A label is presentation and not the standard: the schema carries none, so ``field_label`` is one house rule
(sentence case, acronyms kept). A description is the standard's own sentence for the field, as written there, so a
tool can show it without keeping a dictionary of its own."""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path

__all__ = ["FIELD_ACRONYMS", "field_description", "field_label"]

#: Words shown in capitals wherever they fall in a label.
FIELD_ACRONYMS: tuple[str, ...] = (
    "url",
    "id",
    "api",
    "ui",
    "ip",
    "html",
    "http",
    "dns",
    "uuid",
    "sdk",
    "pin",
    "gps",
)

_ACRONYMS = frozenset(FIELD_ACRONYMS)
_CAPITAL = re.compile("[A-Z]")
_SCHEMA = Path(__file__).resolve().parent / "_walk" / "schema.json"
# A Pin's generic link is served as two keys, each with the link's sentence and the half it is.
_TYPE_HALF = " (type discriminator half of the generic link)"
_ID_HALF = " (UUID half of the generic link)"


def _word(word: str, first: bool) -> str:
    lower = word.lower()
    if lower in _ACRONYMS:
        return lower.upper()
    if _CAPITAL.search(word) and word == word.upper():
        return word
    return lower[:1].upper() + lower[1:] if first else lower


def field_label(name: str) -> str:
    """A field name as a label: split on ``_``, the first word capitalised, every other word lowercase, an acronym in
    capitals wherever it falls (``"image_url"`` gives ``"Image URL"``, ``"time_range_current"`` gives ``"Time range
    current"``). A word written all in capitals stays as written: a custom field named ``STR`` reads ``"STR"``.

    The name is taken as given: a tool that hides an extension prefix (``x_``, ``atlas_``) drops it first."""
    return " ".join(_word(word, i == 0) for i, word in enumerate(name.split("_")))


@cache
def _descriptions() -> tuple[dict[str, str], dict[str, dict[str, str]], dict[str, str]]:
    doc = json.loads(_SCHEMA.read_text(encoding="utf-8"))

    def rows(fields: list[dict[str, str]]) -> dict[str, str]:
        out: dict[str, str] = {}
        for f in fields:
            out[f["name"]] = f["desc"]
            if f["kind"] == "generic":
                out[f["type_key"]] = f["desc"] + _TYPE_HALF
                out[f["id_key"]] = f["desc"] + _ID_HALF
        return out

    return rows(doc["base"]), {t: rows(fields) for t, fields in doc["types"].items()}, rows(doc["world"])


def field_description(type: object, field: object) -> str | None:
    """What a field means, in the standard's own words: the sentence the OnlyWorlds schema gives it, as written there.
    ``field_description("character", "birthplace")`` gives the Character's sentence for ``birthplace``.

    ``type`` is an element type's slug, or ``"world"`` for the World's own fields. A type's own field is read first,
    then the fields every element has (``name``, ``description``, ``supertype``, ...). A Pin's ``element`` link is
    served as two keys, ``element_type`` and ``element_id``: each has the link's sentence and which half it is.

    ``None`` for a field the standard does not define, an extension field (``x_*``, ``atlas_*``) among them, and for a
    type that is not one of the 22 or the World. Never a raise."""
    if not isinstance(type, str) or not isinstance(field, str):
        return None
    base, types, world = _descriptions()
    if type == "world":
        return world.get(field)
    if type not in types:
        return None
    return types[type].get(field, base.get(field))
