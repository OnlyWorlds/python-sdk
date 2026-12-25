"""Who lives at a Location, who holds it, who works there, and where an Institution is based: read from the Relations
whose ``supertype`` is ``Home``, ``Holding`` or ``Staff``. The rule and its cases are the location ties profile's
(schema-dist ``profiles/location-ties.md``). A Character's ``location`` is where they are now, and never read as a home.

The npm SDK's ``locationTies`` is the same reader."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, NamedTuple

from .calendar import world_now
from .folder import is_hidden
from .lens import _whole
from .review import hands_on_as_proposed
from .room import _WHITE_SPACE, _fold

__all__ = ["LocationTie", "LocationTiePair", "LocationTies", "location_ties"]

TieKind = Literal["home", "holding", "staff"]
_KINDS: dict[str, TieKind] = {"home": "home", "holding": "holding", "staff": "staff"}


class LocationTie(NamedTuple):
    """One tie that counts now: one side, one Location. A Relation that names two Institutions gives two.

    ``word`` is the tie's own word (``Owner``, ``Caretaker``), trimmed and otherwise as written, ``None`` where none is
    written and on a home. ``who`` is the id of whoever has the tie and ``by`` the field that names them: ``actor`` for
    a Character, ``institutions`` for an Institution. ``relation`` is the Relation that says so, as given."""

    kind: TieKind
    word: str | None
    who: str
    by: Literal["actor", "institutions"]
    location: str
    relation: Mapping[str, Any]


class LocationTiePair(NamedTuple):
    """Whoever holds a Location or works there, or a Location somebody holds or works at, with the tie's own word."""

    id: str
    word: str | None


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and value != ""


def _ids_in(value: Any) -> list[str]:
    return list(dict.fromkeys(v for v in value if _is_id(v))) if isinstance(value, (list, tuple)) else []


class LocationTies:
    """What ``location_ties`` answers. ``ties`` is every tie that counts at the world's now, in the order the Relations
    were given; the methods ask them. Ids in and ids out: nothing is looked up."""

    def __init__(
        self,
        world: Mapping[str, Any],
        elements: list[Any] | tuple[Any, ...],
        *,
        hidden: bool = False,
        proposed: bool = False,
    ) -> None:
        now = world_now(world)
        self.ties: list[LocationTie] = []
        own: dict[str, list[tuple[int | None, str]]] = {}
        for e in elements:
            if not isinstance(e, Mapping):
                continue
            type_, supertype = e.get("type"), e.get("supertype")
            if not isinstance(type_, str) or _fold(type_) != "relation" or not isinstance(supertype, str):
                continue
            kind = _KINDS.get(_fold(supertype))
            if kind is None or (not hidden and is_hidden(e)) or (not proposed and hands_on_as_proposed(e)):
                continue
            locations, actor = _ids_in(e.get("locations")), e.get("actor")
            by: Literal["actor", "institutions"] = "actor" if _is_id(actor) else "institutions"
            whos = [actor] if isinstance(actor, str) and actor != "" else _ids_in(e.get("institutions"))
            if len(locations) != 1:
                continue
            start, end = _whole(e.get("start_date")), _whole(e.get("end_date"))
            if now is None:
                if end is not None:
                    continue
            elif (start is not None and start > now) or (end is not None and end <= now):
                continue
            subtype = e.get("subtype")
            word = (subtype.strip(_WHITE_SPACE) or None) if kind != "home" and isinstance(subtype, str) else None
            for who in whos:
                self.ties.append(LocationTie(kind, word, who, by, locations[0], e))
                if kind == "home" and by == "actor":
                    own.setdefault(who, []).append((start, locations[0]))
        # A Character has one home at a time: the latest start says which, unless another Location's tie shares it or
        # has none.
        self._homes: dict[str, str] = {}
        for who, mine in own.items():
            latest = max((s for s, _ in mine if s is not None), default=None)
            said = {location for s, location in mine if s is None or s == latest}
            if len(said) == 1:
                self._homes[who] = said.pop()

    def home_of(self, character: str) -> str | None:
        """Where a Character lives: one Location's id, or ``None`` where the world does not say."""
        return self._homes.get(character)

    def bases_of(self, institution: str) -> list[str]:
        """Where an Institution is based: any number of Locations."""
        return list(dict.fromkeys(t.location for t in self._bases() if t.who == institution))

    def at_home(self, location: str) -> list[str]:
        """Who is at home at a Location: the Characters who live there and the Institutions based there."""
        here = [who for who, home in self._homes.items() if home == location]
        return list(dict.fromkeys([*here, *(t.who for t in self._bases() if t.location == location)]))

    def holders_of(self, location: str) -> list[LocationTiePair]:
        """Who owns or holds a Location. The same holder under two words is there twice."""
        return self._at("holding", location)

    def staff_of(self, location: str) -> list[LocationTiePair]:
        """Who runs a Location or works there."""
        return self._at("staff", location)

    def holdings_of(self, who: str) -> list[LocationTiePair]:
        """The Locations somebody owns or holds."""
        return self._by("holding", who)

    def works_at(self, who: str) -> list[LocationTiePair]:
        """The Locations somebody runs or works at."""
        return self._by("staff", who)

    def _bases(self) -> list[LocationTie]:
        return [t for t in self.ties if t.kind == "home" and t.by == "institutions"]

    def _at(self, kind: TieKind, location: str) -> list[LocationTiePair]:
        found = (LocationTiePair(t.who, t.word) for t in self.ties if t.kind == kind and t.location == location)
        return list(dict.fromkeys(found))

    def _by(self, kind: TieKind, who: str) -> list[LocationTiePair]:
        found = (LocationTiePair(t.location, t.word) for t in self.ties if t.kind == kind and t.who == who)
        return list(dict.fromkeys(found))


def location_ties(
    world: Mapping[str, Any],
    elements: list[Any] | tuple[Any, ...],
    *,
    hidden: bool = False,
    proposed: bool = False,
) -> LocationTies:
    """Read the ties of ``elements`` (a whole world, as the reader is served them) once, at the now ``world`` says,
    then ask.

    ``world`` is the World's own keys: a folder's ``world.json`` or the body of ``GET /world``. A world that says no now
    (see ``calendar.world_now``) has every start behind it and every end too. An id in an answer may be one no element
    here has. A home the dates do not settle is ``None``, never a guess, and what carries the hidden mark (``hidden``)
    or is still proposed (``proposed``) is read only when asked for.

    An element is a mapping; a row that is not one is passed over. ``elements`` is a list or a tuple, anything else a
    ``TypeError``. The npm SDK's ``locationTies`` gives the same answers."""
    if not isinstance(world, Mapping):
        raise TypeError("location_ties: world is the World's own keys.")
    if not isinstance(elements, (list, tuple)):
        raise TypeError("location_ties: elements is a list of elements.")
    return LocationTies(world, elements, hidden=hidden, proposed=proposed)
