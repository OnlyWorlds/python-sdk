"""Who is whose parent, who married whom and who their brothers and sisters are, read from a world's Relations by the
family ties convention (https://docs.onlyworlds.com/docs/schema/conventions#family-ties): supertype ``Kinship``,
subtype ``Parent`` (``actor`` the parent, ``characters`` the children) or ``Marriage`` (the two people). The answers
are asked one person at a time, so a tool opens a branch when it is wanted and no house is walked whole.

The npm SDK's ``familyTree`` is the same reader: both run one file of cases (``tests/fixtures/family-tree.cases.json``,
the same bytes in both repositories)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from .folder import is_hidden
from .review import hands_on_as_proposed
from .room import _fold, is_room_element

__all__ = [
    "Family",
    "FamilyParent",
    "FamilyPerson",
    "FamilySibling",
    "FamilyTree",
    "FamilyUnion",
    "FamilyUnread",
    "FamilyUnreadReason",
    "family_tree",
]

#: Why a ``Parent`` or ``Marriage`` Relation says nothing here: ``no_children``; ``one_person``, a marriage that names
#: fewer than two; ``many_people``, one that names more, so who married whom cannot be told.
FamilyUnreadReason = Literal["no_children", "one_person", "many_people"]


class FamilyPerson(TypedDict):
    """A child in a union. ``known`` is False when no Character with this id is among the elements read: one the
    reader is not served, a deleted one, or one left out by its mark. ``relations`` are the Relations that say it, by
    id in code point order."""

    id: str
    known: bool
    relations: list[str]


class FamilyParent(TypedDict):
    """A parent. ``id`` is None for one the world records and does not name: a ``Parent`` Relation with no
    ``actor``."""

    id: str | None
    known: bool
    relations: list[str]


class FamilyUnion(TypedDict):
    """``partner`` is the other person: a spouse, the other parent of a child, or both; None for the children whose
    other parent is not named. ``marriages`` are the ``Marriage`` Relations between the two, by id in code point order
    (their dates are on them), empty when no marriage is recorded. ``children`` are in the order the person's own
    ``Parent`` Relations name them."""

    partner: str | None
    known: bool
    marriages: list[str]
    children: list[FamilyPerson]


class FamilySibling(TypedDict):
    """``shared`` are the parents the two share, None for one the world does not name. ``half`` is False when they
    share two or more, named or not; True when they share exactly one, each has another, and every parent that only one
    of the two has is named; and None when the world says too little to tell."""

    id: str
    known: bool
    shared: list[str | None]
    half: bool | None


class Family(TypedDict):
    """One person's family, one step each way. ``loop`` is None unless the Relations make this person their own
    ancestor: then it is the shortest such line, from the person up to the one whose parent they are said to be."""

    id: str
    known: bool
    parents: list[FamilyParent]
    unions: list[FamilyUnion]
    siblings: list[FamilySibling]
    loop: list[str] | None


class FamilyUnread(TypedDict):
    """A Relation of the two kinds that could not be read, and why."""

    relation: str
    reason: FamilyUnreadReason


@dataclass(slots=True)
class _Tie:
    """One parent of one child. ``key`` is the parent's: their id, or a key of its own for a parent with no name."""

    key: str
    parent: str | None
    child: str
    relations: list[str]


@dataclass(slots=True)
class _Marriage:
    partner: str
    relation: str
    start: float


def _id_of(value: Any) -> str | None:
    return value if isinstance(value, str) and value != "" else None


def _is(value: Any, word: str) -> bool:
    return isinstance(value, str) and _fold(value) == word


def _start_of(value: Any) -> float:
    """A marriage's start as a number to order by, infinity when it has none. An int is read as the float nearest to
    it, as JSON's numbers are in the npm SDK, so the two order alike."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return math.inf
    try:
        return float(value)
    except OverflowError:  # an int past the largest float
        return math.inf if value > 0 else -math.inf


def _rings_of(parents_of: Mapping[str, Mapping[str, _Tie]]) -> list[list[str]]:
    """Everyone who is their own ancestor, in rings: two people are in one ring when each is an ancestor of the other.
    (Tarjan's strongly connected components, without recursion, so a long line of descent is no deeper than a short
    one.)"""
    rings: list[list[str]] = []
    order: dict[str, int] = {}
    low: dict[str, int] = {}
    open_: list[str] = []
    is_open: set[str] = set()
    for first in parents_of:
        if first in order:
            continue
        order[first] = low[first] = len(order)
        open_.append(first)
        is_open.add(first)
        walk = [(first, iter(parents_of[first].values()))]
        while walk:
            at, ties = walk[-1]
            for tie in ties:
                up = tie.parent
                if up is None or up not in parents_of:
                    continue
                if up not in order:
                    order[up] = low[up] = len(order)
                    open_.append(up)
                    is_open.add(up)
                    walk.append((up, iter(parents_of[up].values())))
                    break
                if up in is_open:
                    low[at] = min(low[at], order[up])
            else:
                walk.pop()
                if walk:
                    below = walk[-1][0]
                    low[below] = min(low[below], low[at])
                if low[at] == order[at]:
                    ring = [open_.pop()]
                    while ring[-1] != at:
                        ring.append(open_.pop())
                    is_open.difference_update(ring)
                    if len(ring) > 1:  # nobody is their own parent here, so one alone is no loop
                        rings.append(ring)
    return rings


class FamilyTree:
    """What ``family_tree`` answers: ``of(id)`` for one person's family, ``unread`` for the Relations it could not
    read. Every answer is the caller's own: changing one changes no later answer."""

    def __init__(self, elements: list[Any] | tuple[Any, ...], *, hidden: bool = False, proposed: bool = False) -> None:
        self._people: set[str] = set()
        self._parents_of: dict[str, dict[str, _Tie]] = {}  # by child, then by the parent's key
        self._children_of: dict[str, dict[str, _Tie]] = {}  # by the parent's key, then by child
        self._married_to: dict[str, list[_Marriage]] = {}
        self._unread: list[tuple[str, FamilyUnreadReason]] = []

        relations: dict[str, Mapping[str, Any]] = {}
        for element in elements:
            if not isinstance(element, Mapping):
                continue
            id = _id_of(element.get("id"))
            if id is None:
                continue
            kind = element.get("type")
            character = _is(kind, "character")
            if not character and not _is(kind, "relation"):
                continue
            left_out = (
                is_room_element(element)
                or (not hidden and is_hidden(element))
                or (not proposed and hands_on_as_proposed(element))
            )
            # Of two rows with one id the last is read, so a later row that is left out takes the earlier one with it.
            if character:
                if left_out:
                    self._people.discard(id)
                else:
                    self._people.add(id)
            elif left_out:
                relations.pop(id, None)
            else:
                relations[id] = element

        for id in sorted(relations):
            self._read(id, relations[id])

        # The loops, worked out once: asking a person who is in none walks no ancestors.
        self._up: dict[str, list[str]] = {}  # by person in a ring: their parents in the same ring
        self._round: dict[str, tuple[list[str], int]] = {}  # by person in a plain ring: the ring, and their place
        for ring in _rings_of(self._parents_of):
            members = set(ring)
            for id in ring:
                self._up[id] = [t.parent for t in self._ties_of(id) if t.parent is not None and t.parent in members]
            if all(len(self._up[id]) == 1 for id in ring):  # one way round, whoever is asked
                line = [ring[0]]
                while (up := self._up[line[-1]][0]) != line[0]:
                    line.append(up)
                self._round.update((id, (line, place)) for place, id in enumerate(line))

    def _read(self, relation: str, body: Mapping[str, Any]) -> None:
        if not _is(body.get("supertype"), "kinship"):
            return
        actor = _id_of(body.get("actor"))
        characters = body.get("characters")
        # A dict for its order: each person once, in their first place.
        named: dict[str, None] = {}
        if isinstance(characters, (list, tuple)):
            named = dict.fromkeys(id for c in characters if (id := _id_of(c)) is not None)

        subtype = body.get("subtype")
        if _is(subtype, "parent"):
            if actor is not None:
                named.pop(actor, None)
            if not named:
                self._unread.append((relation, "no_children"))
                return
            key = f"?{relation}" if actor is None else f"={actor}"
            children = self._children_of.setdefault(key, {})
            for child in named:
                tie = children.get(child)
                if tie is not None:
                    tie.relations.append(relation)
                    continue
                children[child] = self._parents_of.setdefault(child, {})[key] = _Tie(key, actor, child, [relation])
        elif _is(subtype, "marriage"):
            if actor is not None:
                named[actor] = None
            if len(named) != 2:
                self._unread.append((relation, "one_person" if len(named) < 2 else "many_people"))
                return
            a, b = named
            start = _start_of(body.get("start_date"))
            self._married_to.setdefault(a, []).append(_Marriage(b, relation, start))
            self._married_to.setdefault(b, []).append(_Marriage(a, relation, start))

    @property
    def unread(self) -> list[FamilyUnread]:
        """The Relations of the two kinds that could not be read, by id in code point order."""
        return [{"relation": relation, "reason": reason} for relation, reason in self._unread]

    def of(self, id: str) -> Family:
        """One person's family, one step each way. An id no Relation names answers empty lists. Anything but a
        non-empty string is a ``TypeError``."""
        if not isinstance(id, str) or id == "":
            raise TypeError("family_tree.of: id is a Character's id.")
        return {
            "id": id,
            "known": id in self._people,
            "parents": [
                {"id": tie.parent, "known": tie.parent in self._people, "relations": list(tie.relations)}
                for tie in self._ties_of(id)
            ],
            "unions": self._unions_of(id),
            "siblings": self._siblings_of(id),
            "loop": self._loop_of(id),
        }

    def _ties_of(self, id: str) -> list[_Tie]:
        return list(self._parents_of.get(id, {}).values())

    def _unions_of(self, id: str) -> list[FamilyUnion]:
        unions: dict[str | None, FamilyUnion] = {}
        starts: dict[str | None, float] = {}

        def union(partner: str | None) -> FamilyUnion:
            if partner not in unions:
                unions[partner] = {
                    "partner": partner,
                    "known": partner in self._people,
                    "marriages": [],
                    "children": [],
                }
            return unions[partner]

        for marriage in self._married_to.get(id, []):
            union(marriage.partner)["marriages"].append(marriage.relation)
            # Infinity first: min keeps it beside a NaN, which orders nothing and so is no date.
            starts[marriage.partner] = min(starts.get(marriage.partner, math.inf), marriage.start)
        for tie in self._children_of.get(f"={id}", {}).values():
            others: list[str | None] = [
                t.parent for t in self._ties_of(tie.child) if t.parent is not None and t.parent != id
            ]
            for other in others or [None]:
                union(other)["children"].append(
                    {"id": tie.child, "known": tie.child in self._people, "relations": list(tie.relations)}
                )
        # The unnamed partner last, then by the first marriage's start, then by id.
        return sorted(
            unions.values(),
            key=lambda u: (u["partner"] is None, starts.get(u["partner"], math.inf), u["partner"] or ""),
        )

    def _siblings_of(self, id: str) -> list[FamilySibling]:
        shared: dict[str, list[str | None]] = {}
        for mine in self._ties_of(id):
            for child in self._children_of[mine.key]:
                if child != id:
                    shared.setdefault(child, []).append(mine.parent)
        return [
            {"id": sibling, "known": sibling in self._people, "shared": by, "half": self._half(id, sibling, by)}
            for sibling, by in shared.items()
        ]

    def _half(self, id: str, sibling: str, shared: list[str | None]) -> bool | None:
        if len(shared) > 1:
            return False
        # A parent nobody named may be one the other's Relations do name, so only named ones are known not to be shared.
        mine, theirs = ({tie.key: tie.parent for tie in self._ties_of(one)} for one in (id, sibling))
        for ties, other in ((mine, theirs), (theirs, mine)):
            own = [parent for key, parent in ties.items() if key not in other]
            if not own or None in own:
                return None
        return True

    def _loop_of(self, id: str) -> list[str] | None:
        if id not in self._up:
            return None
        if id in self._round:
            ring, place = self._round[id]
            return ring[place:] + ring[:place]
        # Breadth first, so the first line back is a shortest one. Every line back stays in the ring.
        below: dict[str, str | None] = {id: None}
        queue = [id]
        for at in queue:  # it grows as it is read
            for up in self._up[at]:
                if up == id:
                    line: list[str] = []
                    step: str | None = at
                    while step is not None:
                        line.append(step)
                        step = below[step]
                    return line[::-1]
                if up not in below:
                    below[up] = at
                    queue.append(up)
        return None  # never reached: a ring always leads back


def family_tree(elements: list[Any] | tuple[Any, ...], *, hidden: bool = False, proposed: bool = False) -> FamilyTree:
    """Read ``elements`` (a whole world, or its Characters and Relations) once, then ask ``of(id)`` for one person at a
    time.

    It reads what it is given: pass the elements as the reader is served them. Room elements are never read, and what
    carries the hidden mark (``hidden``) or is still proposed (``proposed``) only when asked for. A person named by a
    Relation who is not among the Characters read keeps their place with ``known`` False, so a drawing can say
    "someone" where the world has someone. The words are compared trimmed and without regard to case. ``Kinship`` /
    ``Blood`` ties are not read: they do not say which side is the parent. Siblings are worked out from a shared
    parent. A Relation that names its ``actor`` among the children too names a parent, not their own child. Names,
    dates and birth order are on the elements: the answer is ids.

    An element is a mapping; a row that is not one is passed over. ``elements`` is a list or a tuple, anything else a
    ``TypeError``, and is never written to. The npm SDK's ``familyTree`` gives the same answers."""
    if not isinstance(elements, (list, tuple)):
        raise TypeError("family_tree: elements is a list of elements.")
    return FamilyTree(elements, hidden=hidden, proposed=proposed)
