"""A world cut into parts that go up one after the other, each of whose links lead to something that is there by then.

onlyworlds.com refuses a link to an element it does not have. So an element that links to one in a later part goes up
without that link, and once more, whole, after the last part. What ``onlyworlds.bring.parts`` hands out is made here.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from ._schema import GENERIC_PAIRS, LINK_TARGETS

__all__ = ["MAX_BYTES", "MAX_ITEMS", "made_from", "plan", "renewed"]

Item = dict[str, Any]

#: The elements in a part, and its JSON's bytes: a quarter of the route's 1,000 and under its 2.5 MB, so that a part is
#: written within seconds and a stop loses little.
MAX_ITEMS = 250
MAX_BYTES = 2_200_000

# What places or ties others goes last, so that fewer links have to wait.
_LAST = {t: n for n, t in enumerate(("relation", "narrative", "zone", "marker", "pin"), 1)}


_UUID = re.compile(r"(?<![0-9a-f-])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![0-9a-f-])", re.I)


def renewed(value: Any, new: Mapping[str, str]) -> Any:
    """``value`` with each id of ``new`` in any of its texts exchanged, as deep as they stand."""
    if isinstance(value, str):
        return _UUID.sub(lambda m: new.get(m[0].lower(), m[0]), value)
    if isinstance(value, list):
        return [renewed(v, new) for v in value]
    if isinstance(value, dict):
        return {k: renewed(v, new) for k, v in value.items()}
    return value


def made_from(one: str, word: str) -> str:
    return str(uuid.uuid5(uuid.UUID(one), word))


def _links(item: Item) -> Iterator[tuple[str, str]]:
    """(field, id) of every link an item holds, a pair of type and id by its id."""
    element, etype = item["element"], item["type"]
    for field in LINK_TARGETS.get(etype, {}):
        value = element.get(field)
        for one in value if isinstance(value, list) else [value]:
            if isinstance(one, str) and one:
                yield field, one
    for _, field in GENERIC_PAIRS.get(etype, ()):
        if isinstance(element.get(field), str) and element[field]:
            yield field, element[field]


def _held(item: Item, late: set[str]) -> Item:
    """The item without its links to ``late``; everything else of it, its hidden mark too, as it is."""
    kinds = {field: kind for kind, field in GENERIC_PAIRS.get(item["type"], ())}
    element = dict(item["element"])
    for field in {field for field, one in _links(item) if one in late}:
        if isinstance(element[field], list):
            element[field] = [one for one in element[field] if one not in late]
        else:
            del element[field]
            element.pop(kinds.get(field, ""), None)
    return {**item, "element": element}


def _split(items: Sequence[Item]) -> list[list[Item]]:
    parts: list[list[Item]] = []
    size = 0
    for item in items:
        length = len(json.dumps(item).encode()) + 2
        if not parts or len(parts[-1]) >= MAX_ITEMS or size + length > MAX_BYTES:
            parts.append([])
            size = 0
        parts[-1].append(item)
        size += length
    return parts


def _names(value: Any, one: str) -> bool:
    """Does any text in ``value`` hold this id, a link's, an address's or an ``x_`` key's."""
    if isinstance(value, str):
        return one in value.lower()
    if isinstance(value, Mapping):
        return any(_names(v, one) for v in value.values())
    return isinstance(value, list) and any(_names(v, one) for v in value)


def _cut(items: Sequence[Item]) -> tuple[list[list[Item]], list[str]]:
    """The parts in their order, and the ids of the elements that go once more after them. The same items are cut the
    same way every time. A link to an id that is not among them stays: the server names it."""
    named = Counter(one for item in items for _, one in _links(item))
    here = {item["element"]["id"] for item in items}
    ordered = sorted(
        items,
        key=lambda item: (
            _LAST.get(item["type"], 0),
            any(True for _ in _links(item)),
            -named[item["element"]["id"]],
        ),
    )
    parts: list[list[Item]] = []
    again: list[str] = []
    for part in _split(ordered):
        here -= {item["element"]["id"] for item in part}  # what is left comes later
        sent = []
        for item in part:
            late = {one for _, one in _links(item) if one in here}
            if late:
                again.append(item["element"]["id"])
            sent.append(_held(item, late) if late else item)
        parts.append(sent)
    return parts, again


def plan(items: Sequence[Item], changed: Sequence[tuple[str, int]] = ()) -> tuple[list[list[Item]], int]:
    """The parts in their order, and the place from which on they hold elements that go a second time.

    ``changed``: each id refused because another world holds it, and how many parts had landed by then."""
    rows = list(items)
    sent, again = _cut(rows)
    for one, landed in changed:
        old = one.lower()
        if not any(item["element"]["id"].lower() == old for part in sent[landed:] for item in part):
            raise ValueError(f"changed: {one} is in no part after the first {landed}")
        due = set(again)
        # What has landed and links it goes again as it is; who only names it in a text or an x_ key has to as well.
        again += [
            item["element"]["id"]
            for part in sent[:landed]
            for item in part
            if item["element"]["id"] not in due and _names(item["element"], old)
        ]
        new = {old: made_from(old, "changed")}
        sent[landed:] = renewed(sent[landed:], new)
        rows, again = renewed(rows, new), renewed(again, new)
    by_id = {item["element"]["id"]: item for item in rows}
    return [*sent, *_split([by_id[one] for one in again])], len(sent)
