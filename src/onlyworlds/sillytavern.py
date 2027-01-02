"""Read a SillyTavern character card or lorebook into a world folder: no AI, no account, the same folder every time.

    python -m onlyworlds.sillytavern CARD.png OUT-DIR [--plan]

or ``import_sillytavern(source, out_dir, plan_only=False)``. ``source`` is one file: a character card as a PNG or as
JSON, or a lorebook ("World Info") as JSON. ``--plan`` prints what would become what and writes nothing. OUT-DIR must
not exist yet (or be empty): a folder is written whole, once, through ``write_folder``.

**What is read**, told by what is in the file and never by its name:

- a card of the specs ``chara_card_v2`` and ``chara_card_v3`` (``spec``, and the card under ``data``), and the older
  flat one (``name``, ``first_mes`` and ``mes_example`` at the top);
- a card in a PNG: a ``tEXt`` chunk named ``ccv3``, else one named ``chara``, in upper or lower case, whose text is the
  JSON in base64. SillyTavern writes both. The first of a name counts, as it does there. Where the two do not say the
  same, the report names the keys that differ;
- a lorebook as SillyTavern saves it, ``entries`` an object keyed by number, and as the v3 spec does (``spec``
  ``lorebook_v3``). A card's own book (``character_book``) is the same thing under other names, and both are read by one
  table (``ENTRY_KEYS``), SillyTavern's own between the two.

Any other JSON or PNG is refused. Not read: ``.charx`` archives, and the lorebooks of other apps.

What becomes what:

- **A card becomes a Character**: ``name``, ``description``, and ``personality`` as its ``mentality``.
- **A PNG's own picture comes along**, as ``media/<the Character's file name>.png``, which the Character's ``image_url``
  names. The card's text lies in that same PNG, so the file is written anew from the picture's chunks alone, and no word
  of the card is in it: no text chunk of any name, no EXIF, no time, nothing behind the picture's end. The pixels are
  the card's, byte for byte. A picture that is broken or cut short stays behind, which the report says, and the card
  comes in without it.
- **The scenario, the first message and each alternate greeting become a Narrative each**, the text in ``story``, the
  Character in ``characters``. Greetings are alternatives, so they have no order. Their names are made here
  (``MADE_NAMES``).
- **An entry of a lorebook becomes a Narrative**, supertype ``Article``, its text the ``description``. Its name is the
  entry's ``name``, else its ``comment`` (the title SillyTavern shows), else its first key, which the report counts. An
  entry of a card's book has the Character in ``characters``, where its type has that field; one of a standalone book
  has no tie. The keys make no links.
- **An entry that came from an OnlyWorlds world** (``extensions.onlyworlds``, written by the way out) has its type back
  when that is one of the 22, and its name without the ending ``(OnlyWorlds <Type>)`` when that names the same type. Its
  id is a new one; the one it had and its world's are kept as ``x_card_element_id`` and ``x_card_world_id``.
- **The world** is named for the Character of a card, and for a lorebook by the book's own name, else the file's.
  A lorebook's ``description`` is the world's.
- **Everything else is kept under** ``x_card_``: what the specs name under its own name there (``x_card_system_prompt``,
  ``x_card_keys``), and every other key of a card, an entry or a book together, as written, in one object:
  ``x_card_other``. What stands beside ``data`` in a card's file and repeats nothing in it is ``x_card_outer``. What a
  book says of itself is on the world, ``x_card_book_scan_depth`` and the like. An entry's switch is
  ``x_card_enabled``; one switched off comes along like the rest, and the report counts them.
- **Not kept, and always named in the report**: a key with nothing in it (null, an empty text, list or object); one at
  the top of a card that repeats what is under ``data``; an entry with no name, key or text; the
  card's ``assets``, of which the rows with an address on the web are kept as ``x_card_assets``; and
  ``originalData`` in a lorebook that came in with a card: its entries as they were then, which SillyTavern does not
  change when somebody edits the book, so they are never read.

``{{char}}`` and ``{{user}}`` stay as written, and the report counts them.

**Hidden instructions** are what a card tells the AI, or the card's user, and SillyTavern does not show in the chat:
``system_prompt``, ``post_history_instructions``, ``creator_notes`` and a ``depth_prompt`` among its extensions. They
come along, and whoever can read the world can read them. ``ImportReport.instructions`` says which Character has which
kind (``INSTRUCTION_KINDS``), never their text.

**Nothing is written hidden**: nothing in these files marks an entry private.

**Ids are UUIDv5** in ``SILLYTAVERN_NAMESPACE``, made from what somebody wrote in the card or the book and the part it
is. So the same file gives the same bytes, and a card's PNG and its JSON the same ids: only the picture sets them apart.
A card with one sentence changed comes in as a new world: SillyTavern gives a duplicate the name, the creator and the
date of its original, so nothing tells an edited card from a variant of it. Dates, the app's settings and keys no spec
names have no say in an id. ``producer`` is ``{"tool": "onlyworlds", "version": ..., "input": "sillytavern-export"}``
(``PRODUCER_INPUT``).

From the command line: exit 0 written (or planned), 2 on bad arguments (a missing file, an OUT-DIR that is not empty, a
file that is no card and no lorebook).
"""

from __future__ import annotations

import argparse
import binascii
import hashlib
import io
import json
import os
import re
import sys
import uuid
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeGuard

from . import _outside_json
from ._bounded import Said, TooLarge, not_too_often, read_up_to
from ._made import ANY_TYPE, MadeName, _counts, _lines
from ._png import SIGNATURE, NoPicture, only_the_picture, walk
from ._schema import ELEMENT_TYPES, LINK_TARGETS
from ._unlinked import Tree
from ._version import __version__
from ._watch import tick
from .folder import FORMAT_VERSION, ONE_SOURCE_ONE_WORLD, element_filename, write_folder

__all__ = [
    "ENTRY_KEYS",
    "EXT_PREFIX",
    "INSTRUCTION_KINDS",
    "MADE_NAMES",
    "PRODUCER_INPUT",
    "SILLYTAVERN_NAMESPACE",
    "UNTYPED_SUPERTYPE",
    "ImportReport",
    "Instructions",
    "MadeName",
    "Picture",
    "import_sillytavern",
    "main",
]

#: The ``producer.input`` word for this door.
PRODUCER_INPUT = "sillytavern-export"

#: The namespace every id this door mints is UUIDv5 in. Fixed for good: changing it would give every element of every
#: re-imported card a new id.
SILLYTAVERN_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://onlyworlds.com/ns/sillytavern")

#: Every extension key this door writes starts with this.
EXT_PREFIX = "x_card_"

#: The supertype of an entry with no type: what it is, never where it came from.
UNTYPED_SUPERTYPE = "Article"

_DASH = "\u2014"

#: The names this door makes (``MadeName``), one record a kind, each kind counted in the report. A card names its
#: Character and nothing else of its own.
MADE_NAMES: tuple[MadeName, ...] = (
    MadeName("scenario", "narrative", f"<name> {_DASH} Scenario", "joined", rf"(?s:.+) {_DASH} Scenario"),
    MadeName("greeting", "narrative", f"<name> {_DASH} Opening", "joined", rf"(?s:.+) {_DASH} Opening"),
    MadeName(
        "alternate-greeting",
        "narrative",
        f"<name> {_DASH} Alternate opening <n>",
        "joined",
        rf"(?s:.+) {_DASH} Alternate opening [0-9]+",
    ),
    MadeName("untitled-character", "character", "Untitled character", "ours", "Untitled character"),
    MadeName("untitled-entry", ANY_TYPE, "Untitled (<n>)", "ours", r"Untitled \([0-9]+\)"),
)

#: The kinds of hidden instructions, in the order a report gives them.
INSTRUCTION_KINDS = ("system_prompt", "post_history_instructions", "creator_notes", "depth_prompt")

#: The most a file may hold, in bytes, and the most text of a card inside a PNG, which is packed once more there and
#: stands in memory beside the picture: past either it is refused, not read.
MAX_EXPORT_BYTES = 256 * 1024 * 1024
MAX_CHUNK_BYTES = 64 * 1024 * 1024
#: How many chunks of a PNG are walked. A large picture in the smallest pieces encoders make comes to some ten thousand.
MAX_CHUNKS = 100_000

#: An entry's key -> what it is called here: a card's book and a standalone lorebook name the same things differently.
#: ``disable`` is the one turned round: ``x_card_enabled`` is its opposite.
ENTRY_KEYS: dict[str, str] = {
    **{
        k: k
        for k in (
            "name",
            "comment",
            "content",
            "keys",
            "secondary_keys",
            "insertion_order",
            "position",
            "selective",
            "constant",
            "enabled",
            "use_regex",
            "case_sensitive",
            "priority",
            "id",
            "extensions",
        )
    },
    "key": "keys",
    "keysecondary": "secondary_keys",
    "order": "insertion_order",
    "disable": "enabled",
    "caseSensitive": "case_sensitive",
    "uid": "id",
}
#: Of those, what is kept as it is, in this order.
_ENTRY_KEPT = (
    "keys",
    "secondary_keys",
    "insertion_order",
    "position",
    "selective",
    "constant",
    "enabled",
    "use_regex",
    "case_sensitive",
    "priority",
    "id",
)
#: What of an entry has a say in the ids.
_ENTRY_OWN = (
    "name",
    "comment",
    "keys",
    "secondary_keys",
    "selective",
    "constant",
    "content",
    "enabled",
    "insertion_order",
)

#: A card's keys that are kept under their own names, in this order.
_CARD_KEPT = (
    "nickname",
    "creator",
    "character_version",
    "tags",
    "mes_example",
    "system_prompt",
    "post_history_instructions",
    "creator_notes",
    "creator_notes_multilingual",
    "group_only_greetings",
    "source",
    "create_date",
    "creation_date",
    "modification_date",
)
#: What of a card has a say in the ids: every key somebody writes text in.
_CARD_OWN = (
    "name",
    "nickname",
    "creator",
    "character_version",
    "description",
    "personality",
    "scenario",
    "first_mes",
    "alternate_greetings",
    "group_only_greetings",
    "mes_example",
    "system_prompt",
    "post_history_instructions",
    "creator_notes",
    "creator_notes_multilingual",
    "tags",
)
_CARD_READ = frozenset({*_CARD_KEPT, *_CARD_OWN, "extensions", "character_book", "assets"})
#: A book's own keys, beside its name, its description and its entries.
_BOOK_KEPT = ("scan_depth", "token_budget", "recursive_scanning", "extensions")

_CARD_SPECS = frozenset({"chara_card_v2", "chara_card_v3"})
_BOOK_SPEC = "lorebook_v3"
_PLACEHOLDER = re.compile(r"\{\{(?:char|user)\}\}", re.I)
_NO_CARD = "no SillyTavern character card and no lorebook"


def _empty(value: Any) -> bool:
    """Is there nothing in it: null, a text of blanks, an empty list or object. A 0 and a false say something."""
    return value is None or (
        isinstance(value, str | list | dict) and not (value.strip() if type(value) is str else value)
    )


def _worded(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and not _empty(value)


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Instructions:
    """The hidden instructions one element brought along: which kinds, never their text."""

    element_id: str
    element_type: str
    element: str
    #: of ``INSTRUCTION_KINDS``, in that order
    kinds: tuple[str, ...]


@dataclass(frozen=True)
class Picture:
    """A picture that stayed behind: the PNG's own, or one a card lists among its assets."""

    element: str
    #: what it is, with its address when it has one on the web
    what: str


@dataclass
class ImportReport:
    source: Path
    world: dict[str, Any]
    #: ``card`` or ``lorebook``
    kind: Literal["card", "lorebook"] = "card"
    #: the spec the file names, '' when it names none
    spec: str = ""
    counts: dict[str, int] = field(default_factory=dict)
    #: the elements that came from a lorebook's entries
    entries: int = 0
    #: of those: switched off in SillyTavern, named by their first key, and given back the type they had in a world
    switched_off: int = 0
    names_from_keys: int = 0
    typed_again: int = 0
    #: the hidden instructions that came along, an element a row
    instructions: list[Instructions] = field(default_factory=list)
    #: an ``x_card_`` key -> how many elements (or the world) have it
    kept: dict[str, int] = field(default_factory=dict)
    #: a key no spec names, as the file writes it -> how often it is kept in ``x_card_other`` or ``x_card_outer``
    other: dict[str, int] = field(default_factory=dict)
    #: a key whose value is not the text or the list it should be -> how often; kept as ``x_card_<key>``
    misfits: dict[str, int] = field(default_factory=dict)
    #: a key with nothing in it -> how often it was not written
    empty: dict[str, int] = field(default_factory=dict)
    #: keys at the top of a card's file that repeat what is under ``data``, kept once
    repeated: list[str] = field(default_factory=list)
    #: where in the folder the card's own picture lies, '' when none came along, and what else its PNG held: the
    #: chunks that are no part of the picture, by name, none of which is in the file written
    picture: str = ""
    beside: dict[str, int] = field(default_factory=dict)
    #: pictures left behind
    pictures: list[Picture] = field(default_factory=list)
    #: what could not be read, one line each, by where it stands
    unread: list[str] = field(default_factory=list)
    #: ``{{char}}`` and ``{{user}}`` -> how many stand in what came along
    placeholders: dict[str, int] = field(default_factory=dict)
    #: names made here, not taken whole from the file: a ``MADE_NAMES`` kind -> its elements, in declared order
    made_names: dict[str, int] = field(default_factory=dict)
    #: anything else read past or left out, one line each
    notes: list[str] = field(default_factory=list)
    #: where the folder was written; None for a plan
    out: Path | None = None

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def render(self) -> str:
        """The report in prose, one finding a line."""
        lines: list[str] = Said(cut=True)
        by_type = ", ".join(f"{t} {n}" for t, n in sorted(self.counts.items()))
        what = "character card" if self.kind == "card" else "lorebook"
        spec = f", {self.spec}" if self.spec else ""
        name = self.world.get("name", "")
        lines.append(f"SillyTavern {what} {self.source} ({name!r}{spec}): {self.total} elements ({by_type or 'none'}).")
        lines.append("Nothing in the file marks anything private: no element is written hidden.")
        if self.instructions:
            lines.append(
                f"Hidden instructions came along ({len(self.instructions)}), and whoever can read the world can read"
                " them:"
            )
            lines += (f"  - {i.element!r}: {', '.join(i.kinds)}" for i in self.instructions)
        if self.entries:
            lines.append(f"Lorebook entries: {self.entries}.")
        if self.switched_off:
            were = "entry was" if self.switched_off == 1 else "entries were"
            lines.append(
                f"{self.switched_off} {were} switched off in SillyTavern; brought along, {EXT_PREFIX}enabled false."
            )
        if self.names_from_keys:
            lines.append(f"Entries with no title, named by their first key: {self.names_from_keys}.")
        if self.typed_again:
            lines.append(
                f"Entries from an OnlyWorlds world, given back their type: {self.typed_again}. Each has a new id; the"
                f" one it had is {EXT_PREFIX}element_id."
            )
        if self.kept:
            lines.append("Kept as extensions: " + _tally(self.kept) + ".")
        if self.other:
            lines.append(
                f"Keys no spec names, kept as written in {EXT_PREFIX}other ({EXT_PREFIX}outer for those beside a card's"
                f" data): {_tally(self.other)}."
            )
        if self.misfits:
            lines.append(f"Not what the spec says they are, kept as {EXT_PREFIX}<key>: {_tally(self.misfits)}.")
        if self.repeated:
            lines.append("Said twice in the file, kept once: " + ", ".join(self.repeated) + ".")
        if self.empty:
            lines.append("Empty in the file, not written: " + _tally(self.empty) + ".")
        if self.picture:
            lines.append(f"The card's own picture came along: {self.picture}, with nothing of the card's text in it.")
            if self.beside:
                lines.append(f"In the PNG beside its picture, not in that file: {_tally(self.beside)}.")
        if self.pictures:
            lines.append(f"Pictures left behind ({len(self.pictures)}):")
            lines += (f"  - {p.element!r}: {p.what}" for p in self.pictures)
        if self.unread:
            lines.append(f"Could not be read, left behind ({len(self.unread)}):")
            lines += (f"  - {u}" for u in self.unread)
        if self.placeholders:
            lines.append("Placeholders, left as written: " + _tally(self.placeholders) + ".")
        lines += _lines(MADE_NAMES, self.made_names)
        if self.notes:
            lines.append(f"Notes ({len(self.notes)}):")
            lines += (f"  - {n}" for n in self.notes)
        lines.append(f"Wrote {self.out}." if self.out is not None else "Plan only: nothing written.")
        return "\n".join(lines) + "\n"


def _tally(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{_shown(k)} {n}" for k, n in counts.items())


def _shown(key: str) -> str:
    """A key as the report writes it: plain when it is a plain word, else in quotes."""
    return key if re.fullmatch(r"[\w{}.-]{1,100}", key) else repr(key)


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------


@dataclass
class _File:
    """What a file holds, and what there is to say of how it held it."""

    raw: dict[str, Any]
    kind: Literal["card", "lorebook"]
    #: a PNG's own picture, with no word of the card in it, and what else the PNG held; or why there is none
    picture: bytes | None = None
    beside: dict[str, int] = field(default_factory=dict)
    no_picture: str = ""
    notes: list[str] = field(default_factory=list)


def _chunks(data: bytes) -> Iterator[tuple[str, int, int]]:
    """The ``tEXt`` chunks of a PNG that are named for a card, in order: the name in lower case, and where the text
    begins and ends."""
    for what, start, end in walk(data, MAX_CHUNKS):
        if what == b"tEXt":
            zero = data.find(b"\0", start, min(end, start + 80))
            name = data[start:zero].decode("latin-1").lower() if zero > start else ""
            if name in ("ccv3", "chara"):
                yield name, zero + 1, end


def _unpacked(text: bytes) -> Any:
    """A chunk's JSON, out of its base64."""
    if len(text) > MAX_CHUNK_BYTES:
        raise TooLarge(f"the card in the PNG is more than {MAX_CHUNK_BYTES} bytes; refused")
    try:
        data = binascii.a2b_base64(text.translate(bytes.maketrans(b"-_", b"+/")).rstrip(b"=\r\n\0 ") + b"==")
    except binascii.Error as exc:
        raise ValueError(f"no base64 ({exc})") from None
    return _json(data)


def _json(data: bytes) -> Any:
    try:
        return _outside_json.loads(data.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raise ValueError("no UTF-8") from None


def _kind(raw: Any) -> Literal["card", "lorebook"] | None:
    """Which of the two this JSON is, None for any other."""
    if not isinstance(raw, dict):
        return None
    spec, data = raw.get("spec"), raw.get("data")
    if isinstance(spec, str) and spec in _CARD_SPECS:
        return "card"
    if spec == _BOOK_SPEC:
        return "lorebook" if isinstance(data, dict) and isinstance(data.get("entries"), list | dict) else None
    entries = raw.get("entries")
    if isinstance(entries, dict) and entries:
        whole = all(isinstance(e, dict) and "key" in e and "content" in e for e in entries.values())
        return "lorebook" if whole else None
    return "card" if all(isinstance(raw.get(k), str) for k in ("name", "first_mes", "mes_example")) else None


def _in_png(data: bytes) -> bool:
    """Does this PNG hold a card: is there a chunk named for one. Whether it can be read is the import's to say."""
    try:
        return next(_chunks(data), None) is not None
    except TooLarge:
        return False


_WS = r"[ \t\r\n]{0,20}"
#: No card and no lorebook is without one of these, so most other JSON is not read to see that it is none.
_MARKS = re.compile(rf'"chara_card_v[23]"|"lorebook_v3"|"(?:entries|mes_example)"{_WS}:')
#: What tells one that is not read for it: too large, or nested deeper than any reader here goes.
_PLAIN = re.compile(rf'"spec"{_WS}:{_WS}"(?:chara_card_v[23]|lorebook_v3)"|\A\{{{_WS}"entries"{_WS}:{_WS}\{{')
#: How large a file is read whole to be told.
_TOLD_BY_READING = 64 * 1024 * 1024


def _in_json(data: bytes, text: str, *, whole: bool) -> bool:
    """Is this JSON a card or a lorebook. ``text`` is ``data``'s, or the beginning of it where it is not ``whole``. The
    npm SDK's ``recogniseExport`` asks the same, step by step."""
    if not whole:
        if len(data) > _TOLD_BY_READING:
            return _PLAIN.search(text) is not None
        try:
            text = data.decode("utf-8-sig").lstrip()
        except UnicodeDecodeError:
            return False
    if not text.startswith("{") or _MARKS.search(text) is None:
        return False
    if _outside_json._text_too_deep(text):
        return _PLAIN.search(text) is not None
    try:
        raw = json.loads(text, parse_int=len, parse_float=len, parse_constant=_outside_json._constant)
    except ValueError:
        return False
    return _kind(raw) is not None


def _open(path: Path) -> _File:
    if not path.is_file():
        raise FileNotFoundError(f"{path}: no such file")
    try:
        with path.open("rb") as fh:
            data = read_up_to(fh, MAX_EXPORT_BYTES)
    except OSError as exc:
        raise ValueError(f"{path}: cannot read the file ({type(exc).__name__}: {exc})") from None
    if len(data) > MAX_EXPORT_BYTES:
        raise TooLarge(f"{path}: the file holds more than {MAX_EXPORT_BYTES} bytes; refused")
    try:
        return _of_png(data) if data.startswith(SIGNATURE) else _of_json(data)
    except TooLarge as exc:
        raise TooLarge(f"{path}: {exc}") from None
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None


def _of_json(data: bytes) -> _File:
    try:
        raw = _json(data)
    except ValueError as exc:
        raise ValueError(f"{_NO_CARD} ({exc})") from None
    kind = _kind(raw)
    if kind is None:
        raise ValueError(f"{_NO_CARD} (JSON of another kind)")
    return _File(raw, kind)


def _of_png(data: bytes) -> _File:
    first: dict[str, tuple[int, int]] = {}
    more: Counter[str] = Counter()
    for name, start, end in _chunks(data):
        if name in first:
            more[name] += 1
        else:
            first[name] = (start, end)
    if not first:
        raise ValueError("a PNG with no character card in it")
    read, *second = sorted(first)  # ccv3 before chara, as SillyTavern reads them
    start, end = first[read]
    try:
        raw = _unpacked(data[start:end])
    except TooLarge:
        raise
    except ValueError as exc:
        raise ValueError(f"the card in the PNG cannot be read ({exc})") from None
    if _kind(raw) != "card":
        raise ValueError(f"the PNG's {read} chunk holds no character card")
    notes = [f"{n} more {name} chunk(s) in the PNG, not read: the first counts" for name, n in sorted(more.items())]
    for other in second:
        start, end = first[other]
        try:
            twin = _unpacked(data[start:end])
        except ValueError as exc:
            notes.append(f"the PNG's {other} chunk cannot be read ({exc}); its {read} chunk was")
            continue
        here, there = _card_of(raw), _card_of(twin)
        differ = [
            k for k in dict.fromkeys([*there, *here]) if k not in ("spec", "spec_version") and _differ(here, there, k)
        ]
        if differ:
            notes.append(
                f"the PNG holds the card twice and its {other} chunk says something else, left behind, in:"
                f" {', '.join(map(_shown, differ))}"
            )
    file = _File(raw, "card", notes=notes)
    try:
        file.picture, file.beside = only_the_picture(data, MAX_CHUNKS)
    except NoPicture as exc:
        file.no_picture = str(exc)
    return file


def _differ(a: Mapping[str, Any], b: Mapping[str, Any], key: str) -> bool:
    return bool(a.get(key) != b.get(key)) and not (_empty(a.get(key)) and _empty(b.get(key)))


def _card_of(raw: Any) -> dict[str, Any]:
    """The card itself: what is under ``data``, or the whole of a flat one."""
    if not isinstance(raw, dict):
        return {}
    data = raw.get("data")
    return data if isinstance(data, dict) else raw


# ---------------------------------------------------------------------------
# The import
# ---------------------------------------------------------------------------


@dataclass
class _Entry:
    #: its place in the file, from 1
    n: int
    #: by the names of ``ENTRY_KEYS``
    got: dict[str, Any]
    #: every other key, as written
    other: dict[str, Any]


class _Importer:
    def __init__(self, file: _File, source: Path) -> None:
        self.file, self.raw = file, file.raw
        notes = Said(file.notes)
        self.said = notes.take
        spec = self.raw.get("spec")
        self.report = ImportReport(
            source=source, world={}, kind=file.kind, spec=spec if isinstance(spec, str) else "", notes=notes
        )
        self.out: dict[str, list[dict[str, Any]]] = {}
        #: an element's id -> the MADE_NAMES kind of its name, when the door made it; never written on the element
        self.made: dict[str, str] = {}
        self.key = ""
        #: where in the folder the card's own picture goes, '' for none
        self.picture = ""
        self.world: dict[str, Any] = {}

    # -- keeping ------------------------------------------------------------------

    def _add(self, counts: dict[str, int], key: str) -> None:
        counts[key] = counts.get(key, 0) + 1

    def _keep(self, body: dict[str, Any], key: str, value: Any, called: str | None = None) -> None:
        """``value`` under ``x_card_<key>``, or counted as empty under what the file calls it."""
        if _empty(value):
            self._add(self.report.empty, called or key)
            return
        body[EXT_PREFIX + key] = value
        self._add(self.report.kept, EXT_PREFIX + key)

    def _keep_each(self, body: dict[str, Any], keys: tuple[str, ...], source: Mapping[str, Any]) -> None:
        for key in keys:
            if key in source:
                self._keep(body, key, source[key])

    def _keep_rest(self, body: dict[str, Any], key: str, rest: Mapping[str, Any]) -> None:
        """The keys no spec names, together."""
        full = {}
        for k, v in rest.items():
            if _empty(v) or _no_avatar(k, v):
                self._add(self.report.empty, k)
            else:
                full[k] = v
                self._add(self.report.other, k)
        if full:
            self._keep(body, key, full)

    def _text(self, body: dict[str, Any], source: Mapping[str, Any], key: str, kept_as: str | None = None) -> str:
        """The text under ``key``, as written; '' for none. Anything there that is no text is kept beside it."""
        if key not in source:
            return ""
        value = source[key]
        if _worded(value):
            return value
        if _empty(value):
            self._add(self.report.empty, key)
        else:
            self._misfit(body, kept_as or key, value)
        return ""

    def _misfit(self, body: dict[str, Any], key: str, value: Any) -> None:
        self._add(self.report.misfits, key)
        self._keep(body, key, value)

    def _id(self, part: str) -> str:
        return str(uuid.uuid5(SILLYTAVERN_NAMESPACE, f"{self.key}:{part}"))

    def _keyed_on(self, own: Any) -> None:
        """Every id is made from this. Read once: a book of ten thousand entries is not written out again for each."""
        self.key = hashlib.sha256(json.dumps(own, sort_keys=True).encode()).hexdigest()

    def _write(self, body: dict[str, Any], made: str = "") -> None:
        self.out.setdefault(body["type"], []).append(body)
        if made:
            self.made[body["id"]] = made

    # -- a card ---------------------------------------------------------------------

    def card(self) -> None:
        raw = self.raw
        card = dict(_card_of(raw))
        # A flat card has nothing beside it, and its spec stands among its own keys.
        flat = not isinstance(raw.get("data"), dict)
        outer = {} if flat else {k: v for k, v in raw.items() if k not in ("spec", "spec_version", "data")}
        for where in (outer, card):  # SillyTavern's old name for it
            if "creatorcomment" in where and _empty(card.get("creator_notes")):
                card["creator_notes"] = where.pop("creatorcomment")
        if all(_empty(card.get(k)) for k in _CARD_OWN) and not self._book_of(card):
            raise ValueError(f"{self.report.source}: a character card with nothing in it")
        if "create_date" in outer and "create_date" not in card:
            card["create_date"] = outer.pop("create_date")
        extensions = card.get("extensions")
        depth = extensions.get("depth_prompt") if isinstance(extensions, dict) else None
        entries = self._entries(self._book_of(card))
        own = {k: card[k] for k in _CARD_OWN if not _empty(card.get(k))}
        self._keyed_on(
            {"card": own, "depth_prompt": _prompt(depth), "entries": [self._own(e) for e in entries]},
        )

        body: dict[str, Any] = {"type": "character", "id": self._id("character"), "name": ""}
        name = self._text(body, card, "name").strip()
        body["name"] = name or "Untitled character"
        if text := self._text(body, card, "description"):
            body["description"] = text
        if text := self._text(body, card, "personality"):
            body["mentality"] = text
        if self.file.picture is not None:
            # Named as the package names the Character's own file, so the name is one every disk takes.
            self.picture = f"media/{element_filename(body['id'], body['name']).removesuffix('.json')}.png"
            body["image_url"] = self.report.picture = self.picture
            self.report.beside = self.file.beside
        self._keep_each(body, ("spec", "spec_version"), raw)
        stories = self._stories(body, card)
        self._keep_each(body, _CARD_KEPT, card)
        self._pictures(body, card)
        if "extensions" in card:
            self._keep(body, "extensions", card["extensions"])
        if _empty(book := card.get("character_book")):
            if "character_book" in card:
                self._add(self.report.empty, "character_book")
        elif not isinstance(book, dict):
            self._misfit(body, "character_book", book)
        read = _CARD_READ | {"spec", "spec_version"} if flat else _CARD_READ
        self._keep_rest(body, "other", {k: v for k, v in card.items() if k not in read})
        self._keep_rest(body, "outer", self._beside(outer, card))
        self._write(body, "" if name else "untitled-character")
        for part, kind, called, text in stories:
            made = self.said(f"{body['name']} {_DASH} {called}")
            self._write(
                {"type": "narrative", "id": self._id(part), "name": made, "story": text, "characters": [body["id"]]},
                kind,
            )
        self.world = {"id": self._id("world"), "name": body["name"]}
        self._book(entries, self._book_of(card), body["id"])

    def _stories(self, body: dict[str, Any], card: Mapping[str, Any]) -> list[tuple[str, str, str, str]]:
        """What becomes a Narrative: its part in the ids, its kind of name, that name's ending, and the text."""
        out = []
        if text := self._text(body, card, "scenario"):
            out.append(("scenario", "scenario", "Scenario", text))
        if text := self._text(body, card, "first_mes"):
            out.append(("greeting:0", "greeting", "Opening", text))
        greetings = card.get("alternate_greetings")
        if _worded(greetings):
            greetings = [greetings]  # one text where a list should be: one greeting, never one a letter
        if isinstance(greetings, list):
            texts = [g for g in greetings if _worded(g)]
            out += [
                (f"greeting:{n}", "alternate-greeting", f"Alternate opening {n}", text)
                for n, text in enumerate(texts, 1)
            ]
            if rest := [g for g in greetings if not _worded(g) and not _empty(g)]:
                self._misfit(body, "alternate_greetings", rest)
            if len(greetings) > len(texts) + len(rest) or not greetings:
                self._add(self.report.empty, "alternate_greetings")
        elif "alternate_greetings" in card:
            self._text(body, card, "alternate_greetings")
        return out

    def _beside(self, outer: Mapping[str, Any], card: Mapping[str, Any]) -> dict[str, Any]:
        """What stands beside ``data`` and does not only repeat it: SillyTavern writes the old flat card there too."""
        extensions = card.get("extensions")
        inner = {**(extensions if isinstance(extensions, dict) else {}), **card}
        inner["creatorcomment"] = card.get("creator_notes")
        rest = {}
        for key, value in outer.items():
            if key in inner and value == inner[key]:
                if not _empty(value):
                    self.report.repeated.append(key)
            else:
                rest[key] = value
        return rest

    def _pictures(self, body: dict[str, Any], card: Mapping[str, Any]) -> None:
        """Each one is named, for none is in the folder; what a card lists by its address on the web keeps its row."""
        name, on_the_web = body["name"], []
        if self.file.no_picture:
            self.report.pictures.append(Picture(name, f"the PNG's own picture: {self.file.no_picture}"))
        assets = card.get("assets")
        if _empty(assets):
            if "assets" in card:
                self._add(self.report.empty, "assets")
            return
        for n, asset in enumerate(assets if isinstance(assets, list) else [assets], 1):
            if not isinstance(asset, dict):
                self.report.unread.append(f"asset {n}: no object")
                continue
            uri = asset.get("uri")
            words = " ".join(repr(asset[k][:100]) for k in ("type", "name") if _worded(asset.get(k)))
            where = ""
            if uri == "ccdefault:":
                where = "the card's own picture"
                if self.file.picture is not None:
                    self.report.notes.append(f"asset {n} {words} is {where}, which came along")
                    continue
            elif isinstance(uri, str):
                where = "held in the card" if uri[:5].lower() == "data:" else repr(uri[:2000])
                if uri[:8].lower().startswith(("http://", "https://")):
                    on_the_web.append(asset)
            self.report.pictures.append(Picture(name, ", ".join(w for w in (f"asset {n}", words, where) if w)))
        if on_the_web:
            self._keep(body, "assets", on_the_web)

    # -- a lorebook -------------------------------------------------------------------

    def lorebook(self) -> None:
        raw = self.raw
        wrapped = self.report.spec == _BOOK_SPEC
        book = dict(raw["data"] if wrapped else raw)
        entries = self._entries(book)
        named = book.get("name")
        self._keyed_on(
            {
                "book": {k: book[k] for k in ("name", "description") if not _empty(book.get(k))},
                "entries": [self._own(e) for e in entries],
            }
        )
        self.world = {"id": self._id("world"), "name": named.strip() if _worded(named) else self.report.source.stem}
        if wrapped:
            self._keep_each(self.world, ("spec", "spec_version"), raw)
            self._keep_rest(
                self.world, "outer", {k: v for k, v in raw.items() if k not in ("spec", "spec_version", "data")}
            )
        self._book(entries, book, None)
        if not self.out:
            raise ValueError(f"{self.report.source}: a lorebook with nothing in it")

    def _book_of(self, card: Mapping[str, Any]) -> dict[str, Any]:
        book = card.get("character_book")
        return book if isinstance(book, dict) else {}

    def _entries(self, book: Mapping[str, Any]) -> list[_Entry]:
        held = book.get("entries")
        rows = list(held.values()) if isinstance(held, dict) else held if isinstance(held, list) else []
        out = []
        for n, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                self.report.unread.append(f"entry {n}: no object")
                continue
            entry = _Entry(n, {}, {})
            for key, value in row.items():
                called = ENTRY_KEYS.get(key)
                if key == "disable":
                    if "enabled" in row or value not in (0, 1):
                        called = None
                    else:
                        value = not value
                if called is None or called in entry.got:
                    entry.other[key] = value
                else:
                    entry.got[called] = value
            out.append(entry)
        return out

    def _own(self, entry: _Entry) -> dict[str, Any]:
        return {k: entry.got[k] for k in _ENTRY_OWN if not _empty(entry.got.get(k))}

    def _book(self, entries: list[_Entry], book: Mapping[str, Any], character: str | None) -> None:
        """The entries, and what the book says of itself, which goes on the world."""
        world, mine = self.world, character is None
        if mine:
            if text := self._text(world, book, "description", "book_description"):
                world["description"] = text
            if "name" in book:
                self._text(world, book, "name", "book_name")
        else:
            for key in ("name", "description"):
                if key in book:
                    self._keep(world, f"book_{key}", book[key])
        for key in _BOOK_KEPT:
            if key in book:
                self._keep(world, f"book_{key}", book[key])
        if "entries" in book and _empty(book["entries"]):
            self._add(self.report.empty, "entries")
        elif "entries" in book and not isinstance(book["entries"], list | dict):
            self._misfit(world, "book_entries", book["entries"])
        if "originalData" in book:
            before = book["originalData"]
            held = before.get("entries") if isinstance(before, dict) else None
            n = len(held) if isinstance(held, list | dict) else 0
            self.report.notes.append(
                f"originalData, not read and left behind: the book as it came in with a card ({n} entries), before any"
                " edit since"
            )
        read = {"name", "description", "entries", "originalData", *_BOOK_KEPT}
        self._keep_rest(world, "book_other", {k: v for k, v in book.items() if k not in read})
        blank = 0
        untied: Counter[str] = Counter()
        for done, entry in enumerate(entries, 1):
            tick("convert", done, len(entries))
            body = self._element(entry)
            if body is None:
                blank += 1
                continue
            if character is not None:
                if LINK_TARGETS[body["type"]].get("characters") == "character":
                    body["characters"] = [character]
                else:
                    untied[body["type"]] += 1
            self.report.entries += 1
        if blank:
            self.report.notes.append(f"{blank} entries with no title, key or text, left behind")
        if untied:
            self.report.notes.append(
                f"entries not linked to the card's Character, since their type has no field for one ({untied.total()}):"
                f" {_tally(untied)}"
            )

    def _element(self, entry: _Entry) -> dict[str, Any] | None:
        """The element an entry becomes; None for one with nothing in it."""
        got = dict(entry.got)
        keys = got.get("keys")
        words = [k for k in (keys if isinstance(keys, list) else [keys]) if _worded(k)]
        said = [*(got.get(k) for k in ("name", "comment", "content")), *entry.other.values()]
        if not words and not any(isinstance(v, str | list | dict) and not _empty(v) for v in said):
            return None
        etype, element_id, world_id = "", "", ""
        extensions = got.get("extensions")
        if isinstance(extensions, dict) and isinstance(extensions.get("onlyworlds"), dict):
            there = dict(extensions["onlyworlds"])
            if there.get("element_type") in ELEMENT_TYPES:
                etype = there.pop("element_type")
            element_id = there.pop("element_id") if _worded(there.get("element_id")) else ""
            world_id = there.pop("world_id") if _worded(there.get("world_id")) else ""
            got["extensions"] = {k: v for k, v in extensions.items() if k != "onlyworlds"} | (
                {"onlyworlds": there} if there else {}
            )
        body: dict[str, Any] = {"type": etype or "narrative", "id": self._id(f"entry:{entry.n}"), "name": ""}
        made = ""
        name, comment = self._text(body, got, "name"), self._text(body, got, "comment")
        title = (name or comment).strip()
        if name and comment and comment.strip() != title:
            self._keep(body, "comment", comment)
        ending = f" (OnlyWorlds {etype.capitalize()})" if etype else ""
        if ending and title.endswith(ending):
            title = title.removesuffix(ending).strip() or title
        if not title and words:
            title = words[0].strip()
            self.report.names_from_keys += 1
        if not title:
            title, made = f"Untitled ({entry.n})", "untitled-entry"
        body["name"] = title
        if text := self._text(body, got, "content"):
            body["description"] = text
        if etype:
            self.report.typed_again += 1
        else:
            body["supertype"] = UNTYPED_SUPERTYPE
        for key in _ENTRY_KEPT:
            if key in got:
                self._keep(body, key, got[key])
        if element_id:
            self._keep(body, "element_id", element_id)
        if world_id:
            self._keep(body, "world_id", world_id)
        if "extensions" in got:
            self._keep(body, "extensions", got["extensions"])
        self._keep_rest(body, "other", entry.other)
        enabled = got.get("enabled")
        if isinstance(enabled, bool | int) and not enabled:
            self.report.switched_off += 1
        self._write(body, made)
        return body

    # -- the end -----------------------------------------------------------------------

    def run(self) -> dict[str, list[dict[str, Any]]]:
        if self.file.kind == "card":
            self.card()
        else:
            self.lorebook()
        report = self.report
        self.world |= {
            "format_version": FORMAT_VERSION,
            "producer": {"tool": "onlyworlds", "version": __version__, "input": PRODUCER_INPUT},
        }
        report.world = self.world
        report.counts = {t: len(bodies) for t, bodies in sorted(self.out.items())}
        report.made_names = _counts(MADE_NAMES, self.made, (b["id"] for bodies in self.out.values() for b in bodies))
        report.instructions = [
            Instructions(body["id"], body["type"], body["name"], kinds)
            for bodies in self.out.values()
            for body in bodies
            if (kinds := _instruction_kinds(body))
        ]
        report.placeholders = _placeholders([self.world, *self.out.values()])
        return self.out


def _no_avatar(key: str, value: Any) -> bool:
    """SillyTavern writes the word ``none`` where a card names no picture file."""
    return key == "avatar" and value == "none"


type _At = tuple[str, ...]
type _Place = tuple[_Place, str | int] | None

#: A key that holds a hidden instruction -> its kind; ``depth_prompt`` stands among the extensions.
_ASKED = {
    "system_prompt": "system_prompt",
    "post_history_instructions": "post_history_instructions",
    "creator_notes": "creator_notes",
    "creator_notes_multilingual": "creator_notes",
    "creatorcomment": "creator_notes",
}


def _prompt(depth: Any) -> Any:
    """The words of a depth prompt, None for none: its depth and its role are settings, and every card has those."""
    words = depth.get("prompt") if isinstance(depth, dict) else depth
    return words if _has_words(words) else None


def _has_words(value: Any) -> bool:
    """Is there a text in it that says something, at any depth."""
    open_ = [value]
    while open_:
        value = open_.pop()
        if _worded(value):
            return True
        if isinstance(value, dict):
            open_ += value.values()
        elif isinstance(value, list):
            open_ += value
    return False


def _instruction_places(body: Mapping[str, Any]) -> dict[str, list[tuple[_At, Any]]]:
    """Where an element holds hidden instructions: a kind of ``INSTRUCTION_KINDS`` -> each place it can stand in, with
    what stands there, in the element's own order. Asked of the element as it is written, so what is said of it is what
    is in it, and a world that left this door long ago still tells. It may be anybody's."""
    found: dict[str, list[tuple[_At, Any]]] = {kind: [] for kind in INSTRUCTION_KINDS}

    def ask(key: str, at: _At, value: Any) -> None:
        if key in _ASKED:
            found[_ASKED[key]].append((at, value))
        elif key == "extensions" and isinstance(value, dict) and "depth_prompt" in value:
            at, value = (*at, "depth_prompt"), value["depth_prompt"]
            if isinstance(value, dict):  # its depth and its role are settings
                at, value = (*at, "prompt"), value.get("prompt")
            found["depth_prompt"].append((at, value))

    for name, value in body.items():
        key = name.removeprefix(EXT_PREFIX)
        if key == name:
            continue
        if key in ("outer", "other"):
            for inner, held in value.items() if isinstance(value, dict) else ():
                ask(inner, (name, inner), held)
        else:
            ask(key, (name,), value)
    return found


def _instruction_kinds(body: Mapping[str, Any]) -> tuple[str, ...]:
    """Which hidden instructions an element holds, of ``INSTRUCTION_KINDS`` and in that order."""
    places = _instruction_places(body)
    return tuple(kind for kind in INSTRUCTION_KINDS if any(_has_words(value) for _, value in places[kind]))


def _instruction_texts(body: Mapping[str, Any], most: int, longest: int) -> tuple[list[dict[str, Any]], int]:
    """Each hidden instruction of an element by its ``kind`` and the exact place ``at`` which it stands, the keys that
    lead to it one after another: always a text with words in it, never the object or the list round it. Then how many
    there are besides: past the first ``most``, or with more than ``longest`` letters in the keys that lead there."""
    texts: list[dict[str, Any]] = []
    more = 0
    for kind, places in _instruction_places(body).items():
        for start, held in places:
            # A place is its last key and the place it stands in, and is put together only for a text that is given.
            open_: list[tuple[Any, _Place, int]] = [(held, None, sum(map(len, start)))]
            while open_:
                value, place, size = open_.pop()
                if _worded(value):
                    if len(texts) < most and size <= longest:
                        texts.append({"kind": kind, "at": [*start, *_keys_to(place)]})
                    else:
                        more += 1
                elif isinstance(value, dict):
                    open_ += reversed([(v, (place, k), size + len(k)) for k, v in value.items()])
                elif isinstance(value, list):
                    open_ += reversed([(v, (place, n), size) for n, v in enumerate(value)])
    return texts, more


def _keys_to(place: _Place) -> list[str | int]:
    keys: list[str | int] = []
    while place is not None:
        place, key = place
        keys.append(key)
    return keys[::-1]


def _placeholders(values: list[Any]) -> dict[str, int]:
    """How many ``{{char}}`` and ``{{user}}`` stand in these, at any depth."""
    counts: Counter[str] = Counter()
    while values:
        value = values.pop()
        if isinstance(value, str):
            if "{{" in value:
                counts.update(m[0].lower() for m in _PLACEHOLDER.finditer(value))
        elif isinstance(value, dict):
            values += value.values()
        elif isinstance(value, list):
            values += value
    return dict(sorted(counts.items()))


def import_sillytavern(
    source: str | os.PathLike[str], out_dir: str | os.PathLike[str] | None, *, plan_only: bool = False
) -> ImportReport:
    """Read the SillyTavern character card (PNG or JSON) or lorebook (JSON) at ``source`` into a world folder at
    ``out_dir``, which must not exist or be empty.

    With ``plan_only`` nothing is written (``out_dir`` may be None) and the report says what would be. Raises
    ``FileExistsError`` for an ``out_dir`` that is not empty, ``FileNotFoundError`` for a missing file, ``ValueError``
    for a file that is no card and no lorebook, one with nothing in it, and one that is larger than is read.
    """
    src = Path(source)
    out = Path(out_dir) if out_dir is not None else None
    if not plan_only:
        if out is None:
            raise ValueError("give an out_dir, or plan_only=True")
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise FileExistsError(f"{out} exists and is not an empty directory; a folder is written whole, once")
    imp = _Importer(_open(src), src)
    elements = not_too_often(imp.run())
    report = imp.report
    if plan_only:
        return report
    assert out is not None
    write_folder(out, report.world, elements)
    if imp.picture and imp.file.picture is not None:
        with Tree(out.parent) as beside:  # so the world's own folder too is no link when it is written to
            beside.write(f"{out.name}/{imp.picture}", imp.file.picture)
    report.out = out
    return report


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(
        prog="python -m onlyworlds.sillytavern",
        description=(__doc__ or "").splitlines()[0],
        epilog=ONE_SOURCE_ONE_WORLD,
    )
    ap.add_argument("source", type=Path, help="a character card (PNG or JSON) or a lorebook (JSON)")
    ap.add_argument("out", type=Path, nargs="?", help="the world folder to create; must not exist or be empty")
    ap.add_argument("--plan", action="store_true", help="print what would become what and write nothing")
    args = ap.parse_args(argv)
    if args.out is None and not args.plan:
        print("give OUT-DIR, or --plan", file=sys.stderr)
        return 2
    try:
        report = import_sillytavern(args.source, args.out, plan_only=args.plan)
    except (FileExistsError, FileNotFoundError, ValueError) as exc:
        print(f"{exc}", file=sys.stderr)
        return 2
    sys.stdout.write(report.render())
    return 0


if __name__ == "__main__":
    sys.exit(main())
