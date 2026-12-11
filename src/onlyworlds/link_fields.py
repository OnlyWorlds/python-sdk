"""Every link field that joins two types, read from the standard's field table: what a tool offers when a person
draws a line between two elements. The npm SDK's ``linkFields``, the same answer in the same order.

``link_fields(a, b)`` lists first the fields on ``a`` that name a ``b``, then the fields on ``b`` that name an
``a``, each in the table's own order, as fresh dicts ``{"on", "field", "target", "kind"}``. For one type twice
each field is listed once, with ``on`` and ``target`` both that type: which end it is written on is the caller's
choice. A Pin's ``element``, which names any type, is never listed: a Pin is placed, not drawn as a link. An empty
list when the two types share no link field, or when either is not one of the 22 type slugs as written
(``"Character"`` is not ``"character"``); never a raise."""

from __future__ import annotations

from typing import Literal, TypedDict

from ._schema import ELEMENT_TYPES, FIELD_KINDS, LINK_TARGETS

__all__ = ["LinkField", "link_fields"]

_SLUGS = frozenset(ELEMENT_TYPES)


class LinkField(TypedDict):
    """One entry of ``link_fields``: a link field that joins the two types asked about."""

    on: str
    field: str
    target: str
    kind: Literal["single_link", "multi_link"]


def _fields_on(on: str, target: str) -> list[LinkField]:
    out: list[LinkField] = []
    for field, named in LINK_TARGETS.get(on, {}).items():
        kind = FIELD_KINDS[on].get(field)
        if named == target and kind in ("single_link", "multi_link"):
            out.append(
                {
                    "on": on,
                    "field": field,
                    "target": target,
                    "kind": "multi_link" if kind == "multi_link" else "single_link",
                }
            )
    return out


def link_fields(a: object, b: object) -> list[LinkField]:
    """Every link field that joins an element of type ``a`` and one of type ``b`` (see the module's text)."""
    if not isinstance(a, str) or not isinstance(b, str) or a not in _SLUGS or b not in _SLUGS:
        return []
    if a == b:
        return _fields_on(a, a)
    return _fields_on(a, b) + _fields_on(b, a)
