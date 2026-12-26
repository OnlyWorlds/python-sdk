"""The strand profile (schema-dist ``profiles/strand.md``): a world in miniature, a story or something that happened,
a Character and a Location.

The World's mark ``x_strand`` names them, and its member ``character`` tells which of two forms it is: with it a strand
of three, each slot what the person chose, and how the three belong together read off the links as ``ties``; without it
the older strand of five, which hangs off its story, one of the story's ``events`` and one of that Event's
``locations``. ``strand_of(world, reader)`` answers the slots as that reader sees the world. Pure: nothing is
stored or written. The world and the reader are the lens reader's (``resolve_lens``): the elements as the owner is
served them, the ids the hidden mark keeps, and a reader by its rung; the view and each served body are that reader's,
never a second copy. The fixture (``codegen/schema-dist/profiles/strand.fixture.json``) is replayed whole by
``tests/test_strand.py``; the npm SDK's ``strandOf`` gives the same answers on the same input.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, Literal, NamedTuple, NotRequired, TypedDict, TypeGuard

from .lens import _check_reader, _Reading

#: The World's field that carries the strand's mark.
STRAND_FIELD = "x_strand"


_Kind = Literal["narrative", "event", "location", "character"]
_TieField = Literal[
    "protagonist", "antagonist", "narrator", "characters", "location", "birthplace", "founders", "locations"
]


class StrandSlot(TypedDict):
    """A filled slot."""

    id: str
    #: The element's type: the slot's own (narrative, event, location, character; ``now`` a location).
    type: Literal["narrative", "event", "location", "character"]
    name: str


#: One way two things of a strand of three belong together: the element ``from`` names the element ``to`` in its link
#: ``field``; ``from`` and ``to`` are ids. (Written as a call: ``from`` is a word of Python's own.)
StrandTie = TypedDict("StrandTie", {"from": str, "field": _TieField, "to": str})


class Strand(TypedDict):
    """A world's strand as one reader sees it: five slots and whether then and now are one place. An empty slot is
    None."""

    #: The story: the Narrative the mark names.
    narrative: StrandSlot | None
    #: The happening: the Event the mark names; in a strand of five, when it is in the story's ``events``.
    event: StrandSlot | None
    #: The place: the Location the mark names; in a strand of five, when it is in the event's ``locations``.
    location: StrandSlot | None
    #: The Character the mark names; in a strand of five, the story's ``protagonist``.
    character: StrandSlot | None
    #: The place, now: that Character's ``location``.
    now: StrandSlot | None
    #: True when ``now`` and ``location`` are both filled and one place, False when two, None otherwise.
    same: bool | None
    #: How the filled slots of a strand of three belong together, one entry for each link from one to another, empty
    #: when there is none. Absent on a strand of five and on an empty strand.
    ties: NotRequired[list[StrandTie]]


#: A strand of three's rows: every link field the standard has between its kinds, in the profile's order; the last says
#: whether the field is a list.
_TIES: Final[tuple[tuple[_Kind, _TieField, _Kind, bool], ...]] = (
    ("narrative", "protagonist", "character", False),
    ("narrative", "antagonist", "character", False),
    ("narrative", "narrator", "character", False),
    ("narrative", "characters", "character", True),
    ("event", "characters", "character", True),
    ("character", "location", "location", False),
    ("character", "birthplace", "location", False),
    ("location", "founders", "character", True),
    ("narrative", "locations", "location", True),
    ("event", "locations", "location", True),
)


def _empty() -> Strand:
    return {"narrative": None, "event": None, "location": None, "character": None, "now": None, "same": None}


class _NoMark(Exception):
    pass


def _optional_id(value: Any) -> str | None:
    """A member the mark may leave unset: its id, None when it is None or absent; anything else is no mark."""
    if value is None:
        return None
    if isinstance(value, str) and value != "":
        return value
    raise _NoMark


class _Mark(NamedTuple):
    """A mark's ids, an unset one None. ``three`` tells the form; ``character`` is None in a strand of five."""

    three: bool
    narrative: str | None
    event: str | None
    character: str | None
    location: str | None


def _mark(value: Any) -> _Mark | None:
    """The mark's ids, or None when the value is not one of the profile's two shapes: a mapping whose members are each a
    non-empty string, None or absent (read as unset), and which names a story or has a member ``character`` (None
    included, a strand of three). One of three that names nothing fills no slot. A member neither form has is not
    read."""
    if not isinstance(value, Mapping):
        return None
    three = "character" in value
    try:
        story, event, place = (_optional_id(value.get(m)) for m in ("narrative", "event", "location"))
        who = _optional_id(value.get("character")) if three else None
    except _NoMark:
        return None
    if story is None and not three:
        return None
    return _Mark(three, story, event, who, place)


def strand_of(world: Mapping[str, Any], reader: Mapping[str, Any]) -> Strand:
    """A world's strand as ``reader`` sees it (schema-dist ``profiles/strand.md``): ``{narrative, event, location,
    character, now, same}``, each filled slot ``{id, type, name}`` and an empty one None, and for a strand of three
    ``ties`` beside them. Pure.

    A mark with a member ``character``, None included, is a strand of three. ``narrative``, ``event``, ``character`` and
    ``location`` are the elements it names, each when it is of its kind and in the reader's view: no link is asked for,
    so a Character somebody chose stands there whoever the story's ``protagonist`` is. With a story and an event both
    named, the story is read and ``event`` is empty. ``ties`` says how the filled slots belong together, ``{from, field,
    to}`` for each link from one to another as the reader is served it, in the profile's order and empty when there is
    none; an answer with no slot filled has no ``ties``.

    A mark without that member is the older strand of five, and hangs off its story: with none in view every slot is
    empty. ``event`` is filled when it is in the story's ``events`` as the reader is served them, ``location`` when it
    is in that event's ``locations``, empty when the event is, and ``character`` is the story's ``protagonist``. It has
    no ``ties``.

    In both, ``now`` is the Character's ``location`` when it is a Location in the reader's view, empty when the
    Character is, and ``same`` is True when ``now`` and ``location`` are both filled with one id, False when with two,
    else None. A list's order is never read, and no slot is filled from another. A member that is None or absent is
    unset, the next thing to make; with a value of any other shape, or one that names nothing, the strand is empty.

    ``world`` holds the elements as the owner is served them (``elements``), the ids its hidden mark keeps
    (``hidden``, beside each element's own ``hidden``), the World's ``x_strand``, and ``open: true`` for a world open
    to anyone; ``reader`` is the lens reader's (``rung`` ``owner``, ``contributor``, ``guest`` with its ``whole`` and
    ``known_of`` ids, or ``public``; on an owner, ``as`` the reader it reads as). A public reader of a world not open
    to anyone reads nothing. A slot's links are read from the body the reader is served, so an element known only as a
    stub fills its own slot, and nothing is read from it."""
    if not isinstance(world, Mapping) or not isinstance(world.get("elements"), list):
        raise TypeError("strand_of: world is a mapping with an elements list.")
    _check_reader(reader, "strand_of: reader")
    out = _empty()
    mark = _mark(world.get(STRAND_FIELD))
    if mark is None:
        return out
    r = _Reading(world, reader, None)
    if r.seen_rung == "public" and world.get("open") is not True:
        return out

    def seen(eid: Any, kind: str) -> TypeGuard[str]:
        return isinstance(eid, str) and eid in r.view and r.type_of.get(eid) == kind

    def slot(eid: str, kind: _Kind) -> StrandSlot:
        name = r.body(eid).get("name")
        return {"id": eid, "type": kind, "name": name if isinstance(name, str) else ""}

    def listed(holder: str, field: str, eid: str) -> bool:
        v = r.body(holder).get(field)
        return isinstance(v, list) and eid in v

    def where_now() -> None:
        """Where the Character is now, and whether that is the strand's place: read last, once it is settled."""
        if out["character"] is None:
            return
        now = r.body(out["character"]["id"]).get("location")
        if not seen(now, "location"):
            return
        out["now"] = slot(now, "location")
        if out["location"] is not None:
            out["same"] = now == out["location"]["id"]

    if mark.three:
        ids: dict[_Kind, str | None] = {
            "narrative": mark.narrative,
            "event": mark.event if mark.narrative is None else None,  # one opener: a story is read before an event
            "character": mark.character,
            "location": mark.location,
        }
        filled = {kind: eid for kind, eid in ids.items() if seen(eid, kind)}
        for kind, eid in filled.items():
            out[kind] = slot(eid, kind)
        where_now()
        if filled:
            out["ties"] = [
                {"from": filled[a], "field": field, "to": filled[b]}
                for a, field, b, many in _TIES
                if a in filled
                and b in filled
                and (listed(filled[a], field, filled[b]) if many else r.body(filled[a]).get(field) == filled[b])
            ]
        return out

    if not seen(mark.narrative, "narrative"):
        return out
    out["narrative"] = slot(mark.narrative, "narrative")
    if seen(mark.event, "event") and listed(mark.narrative, "events", mark.event):
        out["event"] = slot(mark.event, "event")
        if seen(mark.location, "location") and listed(mark.event, "locations", mark.location):
            out["location"] = slot(mark.location, "location")
    hero = r.body(mark.narrative).get("protagonist")
    if seen(hero, "character"):
        out["character"] = slot(hero, "character")
    where_now()
    return out
