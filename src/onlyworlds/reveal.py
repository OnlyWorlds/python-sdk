"""What a reader partway through a book has met: which elements a tool may show them at the chapter they have finished.
The rule and its cases are the reveal profile's (schema-dist ``profiles/reveal.md``). A book is a Narrative; its parts,
chapters and scenes stand in it by ``parent_narrative``, placed among their siblings by ``order``. A reader has met the
place where they stand and every Narrative before it, what those link, and the people of a Relation that is met.

The npm SDK's ``reveal`` is the same reader."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, TypedDict

from ._schema import FIELD_KINDS, LINK_TARGETS
from .folder import is_hidden
from .lens import _whole
from .review import hands_on_as_proposed
from .room import _fold, is_room_element

__all__ = ["Reveal", "RevealLeftOut", "Revealed", "reveal"]

_TIE_FIELDS = ("actor", "characters")
_BACK_FIELDS = ("events", "relations")
#: The largest whole number JavaScript holds exactly. An ``order`` past it is read as missing, as in the npm SDK.
_LARGEST = 2**53 - 1
#: By type: its link fields but ``parent_narrative``, which says where a Narrative stands and brings nothing.
_LINKS = {t: tuple(f for f in fields if f != "parent_narrative") for t, fields in LINK_TARGETS.items()}
#: A Narrative's list fields: one of them links the element a later name is for. A field that holds one is not read.
_LISTS = tuple(f for f in _LINKS["narrative"] if FIELD_KINDS["narrative"][f] == "multi_link")

#: A link from something met to something that is not: what ``elements`` leaves out. (Spelled as a call because
#: ``from`` is a Python keyword.)
RevealLeftOut = TypedDict("RevealLeftOut", {"from": str, "field": str, "to": str})


class Revealed(TypedDict):
    """``at`` is the Narrative the reader has finished. ``met`` is every id met, one that no element here has among
    them when a chapter links it. ``taken_back`` are the ids that a later telling, met by now, says were never so (a
    Narrative with supertype ``Taken back``): show them as taken back. ``one`` is who is one person by now under several
    names: groups of two or more ids, joined by the Relations with supertype ``Same person`` that are met, here and not
    taken back, an empty list where nobody is; an id in a group may be nobody here, and which name to
    show is the tool's own choice. ``called`` is what the book has called an element by now beside its own ``name``: its
    later names by id, told by the Narratives with supertype ``Named`` that the reader stands at or has passed, an empty
    dict where there are none; an id may be nobody here, and an element's own name is among them where a later telling
    gives it again. ``left_out`` are the links left out of
    ``elements``, by from, field and to. All in code point order. ``elements`` are the met elements that are here, in
    the order given, each a copy, its lists of links too, without the links in ``left_out``. The words in their fields
    are as written: a description is not cut."""

    at: str
    met: list[str]
    taken_back: list[str]
    one: list[list[str]]
    called: dict[str, list[str]]
    left_out: list[RevealLeftOut]
    elements: list[dict[str, Any]]


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and value != ""


def _ids_in(value: Any) -> Iterator[str]:
    """The ids a link field holds, whether it is written as one or as a list."""
    for v in value if isinstance(value, (list, tuple)) else (value,):
        if _is_id(v):
            yield v


def _order_of(element: Mapping[str, Any]) -> int | None:
    order = _whole(element.get("order"))
    return order if order is not None and abs(order) <= _LARGEST else None


class Reveal:
    """What ``reveal`` answers: ``at(id)`` for one place in a book."""

    def __init__(self, elements: list[Any] | tuple[Any, ...], *, hidden: bool = False, proposed: bool = False) -> None:
        self._held: dict[str, Mapping[str, Any]] = {}
        self._type: dict[str, str] = {}
        for element in elements:
            if not isinstance(element, Mapping):
                continue
            id = element.get("id")
            if not isinstance(id, str) or id == "":
                continue
            self._held.pop(id, None)  # of two rows with one id the last is read, one that is left out included
            if (
                is_room_element(element)
                or (not hidden and is_hidden(element))
                or (not proposed and hands_on_as_proposed(element))
            ):
                continue
            kind = element.get("type")
            self._held[id] = element
            self._type[id] = _fold(kind) if isinstance(kind, str) else ""

        self._parent: dict[str, str] = {}
        self._inside: dict[str, list[str]] = {}
        for id, element in self._held.items():
            parent = element.get("parent_narrative")
            if self._is_narrative(id) and isinstance(parent, str) and self._is_narrative(parent):
                self._parent[id] = parent
                self._inside.setdefault(parent, []).append(id)

    def _is_narrative(self, id: str) -> bool:
        return id in self._held and self._type[id] == "narrative"

    def _finish(self, top: str, passed: set[str]) -> None:
        """A Narrative and everything inside it, at any depth."""
        open_ = [top]
        while open_:
            id = open_.pop()
            passed.add(id)
            open_.extend(self._inside.get(id, ()))

    def _passed_at(self, at: str) -> set[str] | None:
        """The place and every Narrative before it, or None where there is no reading."""
        if not self._is_narrative(at):
            return None
        above = {at}
        up = self._parent.get(at)
        while up is not None:
            if up in above:
                return None
            above.add(up)
            up = self._parent.get(up)
        passed: set[str] = set()
        self._finish(at, passed)
        for id in above:
            mine = _order_of(self._held[id])
            parent = self._parent.get(id)
            if mine is None or parent is None:
                continue
            for beside in self._inside[parent]:
                order = _order_of(self._held[beside])
                if order is not None and order < mine:
                    self._finish(beside, passed)
        return passed

    def _joined(self, met: set[str], back: set[str]) -> list[list[str]]:
        """The groups the met ``Same person`` Relations join, one with the other."""
        group_of: dict[str, set[str]] = {}
        for tie in met:
            if tie in back or self._type.get(tie) != "relation" or tie not in self._held:
                continue
            element = self._held[tie]
            supertype = element.get("supertype")
            if not isinstance(supertype, str) or _fold(supertype) != "same person":
                continue
            all_: set[str] = set()
            for field in _TIE_FIELDS:
                for to in _ids_in(element.get(field)):
                    small, large = sorted((all_, group_of.get(to, {to})), key=len)
                    if small is not large:
                        large |= small
                        group_of.update(dict.fromkeys(small, large))
                    group_of[to] = all_ = large
        groups = {id(g): g for g in group_of.values() if len(g) > 1}
        return sorted(sorted(g) for g in groups.values())

    def at(self, id: str) -> Revealed | None:
        """What a reader who has finished this Narrative has met. None where there is no reading: no Narrative here
        has the id, or it is or stands in its own ancestor."""
        if not isinstance(id, str) or id == "":
            raise TypeError("reveal.at: id is a Narrative's id.")
        passed = self._passed_at(id)
        if passed is None:
            return None

        met = set(passed)
        back: set[str] = set()
        names: dict[str, set[str]] = {}
        for narrative in passed:
            element = self._held[narrative]
            for field in _LINKS["narrative"]:
                met.update(_ids_in(element.get(field)))
            supertype = element.get("supertype")
            if isinstance(supertype, str) and _fold(supertype) == "taken back":
                for field in _BACK_FIELDS:
                    back.update(_ids_in(element.get(field)))
            name = element.get("name")
            if isinstance(supertype, str) and _fold(supertype) == "named" and isinstance(name, str) and _fold(name):
                named = {to for field in _LISTS for to in _ids_in(element.get(field))}
                if len(named) == 1:
                    names.setdefault(named.pop(), set()).add(name)
        for tie in [i for i in met if i in self._held and self._type[i] == "relation"]:
            for field in _TIE_FIELDS:
                met.update(_ids_in(self._held[tie].get(field)))

        left: list[RevealLeftOut] = []
        cut: list[dict[str, Any]] = []
        for from_, element in self._held.items():
            if from_ not in met:
                continue
            copy = dict(element)
            for field in _LINKS.get(self._type[from_], ()):
                value = element.get(field)
                gone = {to for to in _ids_in(value) if to not in met}
                left.extend({"from": from_, "field": field, "to": to} for to in gone)
                if isinstance(value, (list, tuple)):
                    copy[field] = [v for v in value if not (isinstance(v, str) and v in gone)]
                elif gone:
                    copy[field] = None
            cut.append(copy)
        left.sort(key=lambda x: (x["from"], x["field"], x["to"]))
        return {
            "at": id,
            "met": sorted(met),
            "taken_back": sorted(back),
            "one": self._joined(met, back),
            "called": {to: sorted(names[to]) for to in sorted(names)},
            "left_out": left,
            "elements": cut,
        }


def reveal(elements: list[Any] | tuple[Any, ...], *, hidden: bool = False, proposed: bool = False) -> Reveal:
    """Read ``elements`` (a whole world, as the reader is served them) once, then ask ``at(id)`` for each place a
    reader stands.

    Standing at a Narrative is having finished it, with everything inside it: ask for the last chapter finished, never
    for the one being read. What is not met is not in the answer at all, a Map, a Pin and a Marker among them. It
    hides whole elements: what a met element's own fields tell is as it was written. Room elements are never read, and
    what carries the hidden mark (``hidden``) or is still proposed (``proposed``) only when asked for.

    An element is a mapping; a row that is not one is passed over. ``elements`` is a list or a tuple, anything else a
    ``TypeError``, and is never written to. The npm SDK's ``reveal`` gives the same answers."""
    if not isinstance(elements, (list, tuple)):
        raise TypeError("reveal: elements is a list of elements.")
    return Reveal(elements, hidden=hidden, proposed=proposed)
