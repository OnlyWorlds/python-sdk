"""What an element, or a whole world, says it grew from: its seeds, read from the key ``x_grew_from``. The rule and its
cases are the grew from profile's (schema-dist ``profiles/grew-from.md``). A seed is somebody's word, never proof.

The npm SDK's ``grewFrom`` is the same reader."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, NotRequired, TypedDict, final

from .address import AddressError, AddressReading, parse_ow_link
from .folder import is_hidden
from .review import hands_on_as_proposed
from .room import _WHITE_SPACE

__all__ = ["GrewFrom", "SeedAt", "SeedElement", "SeedElsewhere", "SeedHere", "grew_from"]

GREW_FROM_FIELD = "x_grew_from"

_LINK_HERE = re.compile(r"ow://|onlyworlds://", re.IGNORECASE | re.ASCII)
_SITE = re.compile(r"onlyworlds\.com", re.IGNORECASE | re.ASCII)
_MEDIA = "https://media.onlyworlds.com/"
#: An id inside a longer text: with its hyphens, in either letter case.
_AN_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE | re.ASCII)
_HEX = r"(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32})"
_ID_ALONE = re.compile(rf"{_HEX}|\{{{_HEX}\}}|urn:uuid:{_HEX}", re.IGNORECASE | re.ASCII)
#: An id as the address profile writes one. A World whose ``id`` is anything else does not say which world it is.
_ID_WRITTEN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_PRESSED = ("ow://", "https://")
_KEYS = ("what", "words", "by", "part", "at")


class SeedElement(TypedDict):
    """An element of this world, by its type and id as its address gives them."""

    type: str
    id: str


@final  # so that a type checker tells the two kinds of seed apart by `"element" in seed`
class SeedHere(TypedDict):
    """A seed that is an element of this world. ``part`` is which part of the one that grew came from there."""

    element: SeedElement
    part: NotRequired[str]


class SeedAt(TypedDict, total=False):
    """Where a seed outside this world is: one key, ``press`` for a link a reader can open, ``text`` for anything else.
    The value is as it was written, trimmed."""

    press: str
    text: str


@final
class SeedElsewhere(TypedDict):
    """Any other seed. ``what`` it is, always; ``words`` if it was said or written; ``by`` whose it is; ``part`` which
    part of the one that grew came from there; ``at`` where it is. Each is somebody's word, trimmed and otherwise as
    written: text to show, never an instruction."""

    what: str
    words: NotRequired[str]
    by: NotRequired[str]
    part: NotRequired[str]
    at: NotRequired[SeedAt]


def _text(entry: Mapping[str, Any], key: str) -> str | None:
    """A key's value trimmed, or None for one that is no string or has nothing left."""
    value = entry.get(key)
    return (value.strip(_WHITE_SPACE) or None) if isinstance(value, str) else None


def _reading(at: str) -> AddressReading | None:
    try:
        return parse_ow_link(at)
    except AddressError:
        return None


def _points_here(at: str, reading: AddressReading | None, own: str | None) -> bool:
    """Whether an ``at`` points into this world (rule 2), ``own`` being its id where it says one. Then it is an element
    the reader can show, or the entry says nothing. This is the one place that decides it: a later edition of the page
    that takes other links for this world's changes only this."""
    if _ID_ALONE.fullmatch(at):
        return True
    world = None if reading is None or reading.world_is_slug else reading.world
    if (world is not None and own is not None and world != own) or at.startswith(_MEDIA):
        return False
    return _LINK_HERE.search(at) is not None or (_SITE.search(at) is not None and _AN_ID.search(at) is not None)


def _where(at: str) -> SeedAt:
    opens = any(at.startswith(p) and len(at) > len(p) for p in _PRESSED)
    return {"press": at} if opens and not any(c in _WHITE_SPACE for c in at) else {"text": at}


class GrewFrom:
    """What ``grew_from`` answers: ``of(id)`` for one element, ``of_world()`` for the World itself."""

    def __init__(
        self,
        world: Mapping[str, Any],
        elements: list[Any] | tuple[Any, ...],
        *,
        hidden: bool = False,
        proposed: bool = False,
    ) -> None:
        id = world.get("id")
        self._own = id if isinstance(id, str) and _ID_WRITTEN.fullmatch(id) else None
        self._world = world
        rows = [e for e in elements if isinstance(e, Mapping) and isinstance(e.get("id"), str) and e["id"] != ""]
        # an id that any of its rows keeps from this reader is kept, whatever another row with that id says
        kept = {e["id"] for e in rows if (not hidden and is_hidden(e)) or (not proposed and hands_on_as_proposed(e))}
        self._kept = {id.lower() for id in kept}
        self._row = {e["id"]: e for e in rows if e["id"] not in kept}
        self._here = {(e["type"], e["id"]) for e in rows if e["id"] not in kept and isinstance(e.get("type"), str)}

    def _gives_away(self, entry: Mapping[str, Any]) -> bool:
        """Whether the entry holds, in any of its keys, the id of an element this reader may not see."""
        texts = (_text(entry, key) for key in _KEYS) if self._kept else ()
        return any(id.lower() in self._kept for text in texts if text is not None for id in _AN_ID.findall(text))

    def _seed(self, entry: Any, stands_on: tuple[Any, Any] | None) -> SeedHere | SeedElsewhere | None:
        if not isinstance(entry, Mapping) or self._gives_away(entry):
            return None
        at, part = _text(entry, "at"), _text(entry, "part")
        if at is not None:
            reading = _reading(at)
            if _points_here(at, reading, self._own):
                if reading is None or reading.world_is_slug or reading.type is None or reading.id is None:
                    return None
                named = (reading.type, reading.id)
                if named not in self._here or named == stands_on:
                    return None
                here: SeedHere = {"element": {"type": reading.type, "id": reading.id}}
                if part is not None:
                    here["part"] = part
                return here
        what, words, by = _text(entry, "what"), _text(entry, "words"), _text(entry, "by")
        if what is None:
            return None
        seed: SeedElsewhere = {"what": what}
        if words is not None:
            seed["words"] = words
        if by is not None:
            seed["by"] = by
        if part is not None:
            seed["part"] = part
        if at is not None:
            seed["at"] = _where(at)
        return seed

    def _seeds(self, holder: Mapping[str, Any], stands_on: tuple[Any, Any] | None) -> list[SeedHere | SeedElsewhere]:
        value = holder.get(GREW_FROM_FIELD)
        out: dict[str, SeedHere | SeedElsewhere] = {}
        for entry in value if isinstance(value, (list, tuple)) else ():
            seed = self._seed(entry, stands_on)
            if seed is not None:
                out.setdefault(repr(seed), seed)
        return list(out.values())

    def of(self, id: str) -> list[SeedHere | SeedElsewhere]:
        """The seeds of one element, each once, in the order written (the order says nothing). Empty where nobody has
        said anything, where no element here has the id, and where this reader may not see the one that has it: which of
        these it is, an empty list does not tell."""
        if not isinstance(id, str) or id == "":
            raise TypeError("grew_from.of: id is an element's id.")
        row = self._row.get(id)
        return [] if row is None else self._seeds(row, (row.get("type"), id))

    def of_world(self) -> list[SeedHere | SeedElsewhere]:
        """The World's own seeds: what the whole world was made from. They are no seed of any one element."""
        return self._seeds(self._world, None)


def grew_from(
    world: Mapping[str, Any],
    elements: list[Any] | tuple[Any, ...],
    *,
    hidden: bool = False,
    proposed: bool = False,
) -> GrewFrom:
    """Read ``elements`` (a whole world, as the reader is served them) once, then ask ``of(id)`` what an element grew
    from and ``of_world()`` what the world did.

    ``world`` is the World's own keys: a folder's ``world.json`` or the body of ``GET /world``. Its ``id`` tells an
    element of this world from one of another. A seed is either an element here, ``{"element": {"type", "id"}}``, or
    anything else, ``{"what": ...}``; both may say a ``part``.

    An entry that names an element this reader does not have, or may not see, is left out without a word: no answer
    says that something was. So is an entry with a link into this world that is no address, and one whose text holds the
    id of an element among ``elements`` that this reader may not see. What carries the hidden mark (``hidden``) or is
    still proposed (``proposed``) is read only when asked for. An element that was never served to the reader is unknown
    here, so a link of another kind, or a text, that holds its id is given as it was written.

    An element is a mapping; a row that is not one is passed over. ``elements`` is a list or a tuple, anything else a
    ``TypeError``, and nothing is written to. The npm SDK's ``grewFrom`` gives the same answers."""
    if not isinstance(world, Mapping):
        raise TypeError("grew_from: world is the World's own keys.")
    if not isinstance(elements, (list, tuple)):
        raise TypeError("grew_from: elements is a list of elements.")
    return GrewFrom(world, elements, hidden=hidden, proposed=proposed)
