"""How a link reads, in words, from each of its ends: "Ada born at Saltmarsh", "Saltmarsh birthplace of Ada". The npm
SDK's ``linkPhrase``, the same answers.

The phrases are the schema distribution's (its ``phrases.json``), and a link field with no row there is given its
label, so every link field has an answer and a tool needs no fallback of its own. A drawing aid like the colour
groups, not part of the standard."""

from __future__ import annotations

from typing import Literal, TypedDict

from ._schema import FIELD_KINDS, LINK_PHRASES, LINK_TARGETS
from .labels import field_label

__all__ = ["LinkPhrase", "link_phrase"]


# The functional form because one key, "from", is a Python keyword; the keys are the npm SDK's.
LinkPhrase = TypedDict(
    "LinkPhrase",
    {"out": str, "back": str, "side": Literal["out", "back"], "from": Literal["phrases", "label"]},
)
"""``link_phrase``'s answer. ``out`` reads from the element that holds the field, ``back`` from the element it names,
``side`` says which of the two a tool shows when a line has room for one, and ``from`` where the words come from:
``"phrases"`` for a row of the distribution's, ``"label"`` for the field's label at both ends (``side`` is then
``"out"``)."""


def link_phrase(type: object, field: object) -> LinkPhrase | None:
    """How a line for the link field ``field`` of type ``type`` reads from each end, as a fresh dict::

        link_phrase("character", "birthplace")
        # {"out": "born at", "back": "birthplace of", "side": "out", "from": "phrases"}

    ``None`` for anything that is not a link between two types: a type that is not one of the 22 slugs as written
    (``"Character"`` is not ``"character"``), a field the type does not have, a field that is not a link, and a Pin's
    ``element``, which names any type (a Pin is placed, not drawn as a link; ``link_fields`` never lists it either).
    Never a raise."""
    if not isinstance(type, str) or not isinstance(field, str):
        return None
    if field not in LINK_TARGETS.get(type, {}) or FIELD_KINDS[type].get(field) not in ("single_link", "multi_link"):
        return None
    row = LINK_PHRASES.get(f"{type}.{field}")
    if row is not None:
        return {"out": row[0], "back": row[1], "side": row[2], "from": "phrases"}
    label = field_label(field)
    return {"out": label, "back": label, "side": "out", "from": "label"}
