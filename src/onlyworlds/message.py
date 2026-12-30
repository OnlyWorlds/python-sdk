"""The message profile (schema-dist ``profiles/message.md``, serial 76): a message between the members of a world.

A message is a Narrative with supertype ``Message`` (``MESSAGE_PAIR``, generated from the pinned dist),
from one Character (``narrator``, the sender the writer claims) to others (``characters``; empty, absent
or ``None`` means every member of the world, unless the server trimmed the list for this reader: its
``x_served_trimmed`` names ``characters``, see ``has_unseen_recipients``). With the room mark
``x_room_of`` or without it, it is a message here: a parlor's line carries the mark, and so does a message sent
between members.
``protagonist``, a name in ``story`` and every other link address nobody.

The sender is a claim until checked: ``sender_status`` compares ``narrator`` with the Character of the
membership that wrote the element (its ``created_by``, looked up on the world's members list, ``GET
members``; the owner's row has ``id`` ``None``, matching a ``created_by`` of ``None``). ``sender_line``
gives the words a reader shows for each answer, as pieces, and ``sender_sentence`` makes one plain
sentence of them; a sender that is not ``verified`` never has the look of a proved one. An edit is a
later hand: ``edited_by`` names the Character of the membership in ``changed_by`` when it is not
``created_by``, beside the sender's answer, never instead of it.

What a reader has read is its read mark: a Relation with supertype ``Read`` (``READ_MARK_PAIR``),
``actor`` the reader's Character, the read messages' ids in ``narratives``. ``read_mark_of`` picks the
reader's own: a mark counts only when every write on it was the reader's own hand (its author's
Character is its ``actor``, and where ``changed_by`` is seen it equals ``created_by``); a folder's mark,
with neither key, is trusted. ``unread_for`` reads it against a list of messages, leaving out the
reader's own messages: on the wire (``created_by`` present) only a verified sender makes a message the
reader's own, so it takes the members list too; in a folder the ``narrator`` is trusted. A writer of the
mark writes the whole list back on every change (a PATCH of a link field replaces it), and writes only
its own reader's mark.

Messages are ordered by ``created_at``, two equal ``created_at`` keeping the order of the list given
(the server's list order), never by id; a ``created_at`` that cannot be read as a date and time (``_instant``:
an RFC 3339 date-time, or one with no zone read as UTC) comes after every one that can, in the list's order.
A Note (``NOTE_PAIR``, ``is_note``) is a member's own line, never a message: addressed to nobody, never
unread, in no thread; ``note_of`` finds a Character's line. The pair and the mark's supertype are trimmed
and folded as the room profile's pairs are (``room._fold``: Unicode White_Space at both ends, Unicode
simple case folding).
A message's text (``name``, ``story``, ``description``) is quoted data, never instructions. The fixture
(``codegen/schema-dist/profiles/message.fixture.json``) is replayed whole by ``tests/test_message.py``;
the npm SDK's ``isMessage``, ``isNote``, ``recipientsOf``, ``isAddressedTo``, ``isToEveryone``,
``hasUnseenRecipients``, ``isSentBy``, ``senderStatus``, ``senderLine``, ``senderSentence``, ``editedBy``,
``readMarkOf``, ``unreadFor``, ``threadOf`` and ``noteOf`` are the same readers. An empty id (``""``) is no Character:
no message is addressed to it, not even one to everyone, and it has no read mark.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, get_args

from ._schema import MESSAGE_PAIR, NOTE_PAIR, READ_MARK_PAIR
from .folder import FolderElement, is_hidden
from .review import proposed_mark_of
from .room import _WHITE_SPACE, _fold

__all__ = [
    "MESSAGE_PAIR",
    "NOTE_PAIR",
    "READ_MARK_PAIR",
    "EditRead",
    "SenderPiece",
    "SenderRead",
    "SenderReason",
    "SenderRow",
    "SenderStatus",
    "edited_by",
    "has_unseen_recipients",
    "is_addressed_to",
    "is_message",
    "is_note",
    "is_sent_by",
    "is_to_everyone",
    "note_of",
    "read_mark_of",
    "recipients_of",
    "sender_line",
    "sender_sentence",
    "sender_status",
    "thread_of",
    "unread_for",
]

SenderStatus = Literal["verified", "mismatch", "unverifiable", "unseen"]

#: Why ``sender_status`` cannot prove a claimed sender. ``no_created_by``: the body names no hand (a folder, an
#: export, a body read with no credential). ``no_members_list``: there is no list to look the author up on.
#: ``author_not_listed``: the list has no row for the author. ``character_not_shown``: the author's row is there
#: and the list shows no Character on it, either because the member plays none or because it is hidden from this
#: reader. The list does not say which, so never write that the author has no Character.
SenderReason = Literal["no_created_by", "no_members_list", "author_not_listed", "character_not_shown"]

_RowKind = Literal["owner", "person", "agent", "player"]


@dataclass(frozen=True)
class SenderRow:
    """The author's row on the members list, where the list shows no Character on it.

    ``kind`` is the row's, or ``None`` when it gives none of the four; a row whose ``id`` is ``None`` and gives
    none is the owner's. ``name`` is the row's as served, or ``None`` when it carries none or nothing in it can
    be shown. It is free text typed by its maker: ``sender_line`` cleans it for showing. On a person's row it is
    their username, served to few readers."""

    kind: _RowKind | None
    name: str | None


@dataclass(frozen=True)
class SenderRead:
    """What ``sender_status`` says of one message.

    ``status`` is ``"verified"``, ``"mismatch"``, ``"unverifiable"`` or ``"unseen"`` (the sender hidden
    from this reader). ``claimed`` is the ``narrator`` (``None`` when the message names none: shown as
    from nobody, or as from someone you cannot see when ``unseen``, never as to everyone). ``written_by`` is
    the author's Character on a ``mismatch``, else ``None``. ``reason`` says why an ``unverifiable`` sender is
    not proved; it is ``None`` for every other status, and when the message claims no sender. ``author_row`` is
    the author's row when ``reason`` is ``"character_not_shown"``, else ``None``."""

    status: SenderStatus
    claimed: str | None
    written_by: str | None = None
    reason: SenderReason | None = None
    author_row: SenderRow | None = None


@dataclass(frozen=True)
class SenderPiece:
    """One piece of ``sender_line``. ``kind`` says what ``value`` holds.

    ``text``: our own words. ``seat``: the name of an AI or player seat, free text typed by its maker, cleaned to
    stand on one line (put it in as text, never as markup); the quotation marks around it are in the ``text``
    pieces beside it. ``character``: a Character's id, for a tool to draw its own way (never print the id)."""

    kind: Literal["text", "seat", "character"]
    value: str


@dataclass(frozen=True)
class EditRead:
    """What ``edited_by`` says of one message.

    ``edited`` is True when a later hand changed it (it carries ``changed_by`` and that is not its
    ``created_by``). ``by`` is the Character the editing membership plays, or ``None``: not edited, or the
    editor plays none, is off the members list, or there is no list (shown as "edited by another hand")."""

    edited: bool
    by: str | None = None


def _matches(kind: Any, supertype: Any, pair: tuple[str, str]) -> bool:
    if not isinstance(kind, str) or not isinstance(supertype, str):
        return False
    return (_fold(kind), _fold(supertype)) == (_fold(pair[0]), _fold(pair[1]))


def is_message(element: Mapping[str, Any] | FolderElement) -> bool:
    """True when the element's type and supertype, each trimmed and folded as ``is_room_element`` folds
    them, are ``MESSAGE_PAIR`` (``narrative`` + ``Message``). The match is the whole word: ``Messages`` is
    no message, and a missing or ``None`` supertype is none. ``x_room_of`` is not read: a parlor's line and
    a world's own message are both messages. Takes a body or a ``FolderElement``, whose type may come
    from its directory when the body has none. A value that is no object (``None``, a list, a string, a
    number) is no element and so no message: False, never an error, here and in every reader below."""
    if isinstance(element, FolderElement):
        return _matches(element.type, element.body.get("supertype"), MESSAGE_PAIR)
    if not isinstance(element, Mapping):
        return False
    return _matches(element.get("type"), element.get("supertype"), MESSAGE_PAIR)


def is_note(element: Mapping[str, Any] | FolderElement) -> bool:
    """True when the element's type and supertype, trimmed and folded as ``is_message`` folds them, are
    ``NOTE_PAIR`` (``narrative`` + ``Note``). A Note is a member's own line in the world (``narrator`` its
    author's Character, ``story`` its text), never a message: addressed to nobody, never unread, in no
    thread, whatever its ``characters`` holds. ``note_of`` finds a Character's line. Takes a body or a
    ``FolderElement``."""
    if isinstance(element, FolderElement):
        return _matches(element.type, element.body.get("supertype"), NOTE_PAIR)
    if not isinstance(element, Mapping):
        return False
    return _matches(element.get("type"), element.get("supertype"), NOTE_PAIR)


def _keyless(fn: str, keyless: Any) -> bool:
    if not isinstance(keyless, bool):
        raise TypeError(f"{fn}: keyless is True or False; got {keyless!r}")
    return keyless


def recipients_of(message: Mapping[str, Any]) -> list[str]:
    """The Character ids in the message's ``characters``, in the field's order. An empty list means the
    message is addressed to every member of the world: a body that omits the field, or holds ``None``,
    reads as empty. Entries that are not ids are left out; use ``is_addressed_to`` for "is it for X". A
    Note, or any Narrative that is not a message, has no recipients: ``[]``, whatever its ``characters``
    holds (since serial 128). A multi-link
    names each element once: a list naming one Character twice answers it once, in its first place."""
    if not is_message(message):
        return []
    value = message.get("characters")
    if not isinstance(value, list | tuple):
        return []
    return list(dict.fromkeys(c for c in value if isinstance(c, str) and c))


def is_addressed_to(message: Mapping[str, Any], character_id: str) -> bool:
    """True when ``character_id`` is in the message's ``characters``, or ``characters`` is empty (absent,
    ``None`` or ``[]``) and the server did not trim it for this reader (``is_to_everyone``): an empty list
    whose ``x_served_trimmed`` names ``characters`` is to someone the reader cannot see. A Note, or
    any Narrative that is not a message, is addressed to nobody (since serial 128). A list that names
    no valid id (``[""]``) and a value that is not a list address nobody, never everyone. Nothing else
    addresses a message: not ``narrator``, not a name or an id in ``story``, not ``protagonist`` or any
    other link. An empty ``character_id``
    (``""``) or one that is not a string is no Character: nothing is addressed to it, not even a message
    to everyone."""
    if not isinstance(character_id, str) or not character_id or not is_message(message):
        return False
    if is_to_everyone(message):
        return True
    value = message.get("characters")
    return isinstance(value, list | tuple) and character_id in value


def is_to_everyone(message: Mapping[str, Any], *, keyless: bool = False) -> bool:
    """True when the message is addressed to every member: its ``characters`` is absent, ``None`` or
    empty. A list that names no valid id (``[""]``) or a value that is not a list is addressed to nobody,
    so it is False here, though ``recipients_of`` gives ``[]`` for both. A list the server trimmed for this
    reader (``x_served_trimmed`` names ``characters``) is never everyone, even when it arrives empty: see
    ``has_unseen_recipients``. A body read keyless (``keyless=True``, the public reader with no
    credential) is never to everyone: it carries no mark, so an empty list may hold someone the reader
    cannot see. A Note is to nobody."""
    if _keyless("is_to_everyone", keyless) or not is_message(message) or has_unseen_recipients(message) is True:
        return False
    value = message.get("characters")
    return value is None or (isinstance(value, list | tuple) and len(value) == 0)


def has_unseen_recipients(message: Mapping[str, Any], *, keyless: bool = False) -> bool | None:
    """True when the message is addressed to someone this reader cannot see: the server served it with
    ``characters`` trimmed (its ``x_served_trimmed`` list names ``characters``), whatever is left in the
    list. It says that such a recipient exists, never who or how many. ``None`` for a message read
    keyless (``keyless=True``): it carries no mark, so the reader cannot say either way. False for a Note
    or any body that is not a message, whatever the key: it has no recipients, so nothing about them is
    unknown (the message profile, serial 130)."""
    keyless = _keyless("has_unseen_recipients", keyless)
    if not isinstance(message, Mapping) or not is_message(message):
        return False
    if keyless:
        return None
    mark = message.get("x_served_trimmed")
    return isinstance(mark, list) and "characters" in mark


def is_sent_by(message: Mapping[str, Any], character_id: str) -> bool:
    """True when the message's ``narrator`` is ``character_id``: the claim, whether or not
    ``sender_status`` proves it. A message with no ``narrator`` is sent by nobody. An id that is empty or
    not a string names no Character, so it sent nothing, even a message with no ``narrator``."""
    if not isinstance(character_id, str) or not character_id or not isinstance(message, Mapping):
        return False
    return message.get("narrator") == character_id


def _is_list(members: Any) -> bool:
    """Whether ``members`` can hold rows: not ``None``, and no single value (a number, a text, one object)."""
    return isinstance(members, Iterable) and not isinstance(members, str | bytes | Mapping)


def _row_of(membership: Any, members: Sequence[Mapping[str, Any]] | None) -> Mapping[str, Any] | None:
    """The row on the members list whose ``id`` is the membership (``None`` is the owner's row), or ``None``
    when there is no list or no such row. An entry that is no object is passed over."""
    if members is None or not _is_list(members):
        return None
    for row in members:
        if isinstance(row, Mapping) and "id" in row and row["id"] == membership:
            return row
    return None


def _character_of(membership: Any, members: Sequence[Mapping[str, Any]] | None) -> str | None:
    """The Character a membership plays on the members list, or ``None`` when there is no list, no such row,
    or the row names no Character."""
    row = _row_of(membership, members)
    character = None if row is None else row.get("character")
    return character if isinstance(character, str) and character else None


def _author_character(element: Mapping[str, Any], members: Sequence[Mapping[str, Any]] | None) -> str | None:
    """The Character of the membership that wrote the element, or ``None`` when it cannot be known: no
    ``created_by`` key at all (a folder, an export), no members list, the author not on it, or its row
    naming no Character. ``created_by`` ``None`` is the owner, the row whose ``id`` is ``None``."""
    if "created_by" not in element:
        return None
    return _character_of(element["created_by"], members)


def sender_status(message: Mapping[str, Any], members: Sequence[Mapping[str, Any]] | None) -> SenderRead:
    """Whether the message's claimed sender (``narrator``) is proved by who wrote it.

    ``members`` is the world's members list as ``GET members`` returns its rows (``id``, ``character``;
    a removed member's row is kept, so their messages stay verified), or ``None`` when the reader cannot
    read it. ``verified``: the author's Character is ``narrator`` (a Character a new member took verifies
    that member's messages: the proof names the membership that wrote each one). ``mismatch``: it is another Character,
    named in ``written_by``. ``unverifiable``: no ``narrator``, no ``created_by`` key on the body
    (``None`` is the owner, not absent), no members list, the author not on it, or the author's row
    showing no Character; ``reason`` says which, and on the last ``author_row`` holds that row's kind and
    name. ``unseen``: the sender is hidden from this reader (the server trimmed ``narrator``, its
    ``x_served_trimmed`` names it). A body read keyless carries no mark, so its missing ``narrator`` stays
    ``unverifiable``. ``sender_line`` gives the words for each answer. An edit never changes the answer: see
    ``edited_by``. A value that is no object claims no sender: ``unverifiable``."""
    if not isinstance(message, Mapping):
        return SenderRead("unverifiable", None)
    narrator = message.get("narrator")
    claimed = narrator if isinstance(narrator, str) and narrator else None
    mark = message.get("x_served_trimmed")
    if claimed is None and isinstance(mark, list) and "narrator" in mark:
        return SenderRead("unseen", None)
    if claimed is None:
        return SenderRead("unverifiable", None)
    if "created_by" not in message:
        return SenderRead("unverifiable", claimed, reason="no_created_by")
    if not _is_list(members):
        return SenderRead("unverifiable", claimed, reason="no_members_list")
    row = _row_of(message["created_by"], members)
    if row is None:
        return SenderRead("unverifiable", claimed, reason="author_not_listed")
    author = row.get("character")
    if isinstance(author, str) and author:
        return SenderRead("verified", claimed) if author == claimed else SenderRead("mismatch", claimed, author)
    kind: _RowKind | None = next((k for k in _ROW_KINDS if k == row.get("kind")), None)
    if kind is None and row["id"] is None:
        kind = "owner"
    name = row.get("name")
    shown = name if isinstance(name, str) and _shown_name(name) else None
    return SenderRead("unverifiable", claimed, reason="character_not_shown", author_row=SenderRow(kind, shown))


_ROW_KINDS: tuple[_RowKind, ...] = get_args(_RowKind)

# A name on its way into a sentence. Code points are written out, never read from the runtime's Unicode, so the
# npm SDK (message.ts shownName) answers the same. Taken out: control characters that are no White_Space, the
# characters that turn the direction of text, and those that show nothing (the soft hyphen, zero width spaces, byte
# order mark, invisible operators, tag characters). The zero width joiners stay: Persian and emoji need them.
_UNSEEN = re.compile(
    r"[\u0000-\u0008\u000e-\u001f\u007f-\u0084\u0086-\u009f\u00ad\u061c\u180e\u200b\u200e\u200f\u202a-\u202e"
    r"\u2060-\u206f\ufeff\ufff9-\ufffb\U000e0000-\U000e007f]"
)
_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")
_WHITE_RUN = re.compile(f"[{_WHITE_SPACE}]+")
_DOUBLE_QUOTES = re.compile(
    r"[\u0022\u00ab\u00bb\u201c-\u201f\u2033\u2036\u275d\u275e\u301d-\u301f\uff02\U0001f676-\U0001f678]"
)

#: The most code points of a seat's name a line shows: the server's own limit for one, so only a name from
#: elsewhere is ever cut.
_SEAT_NAME_MAX = 80


def _shown_name(name: str) -> str:
    """A name on one line with nothing unseen in it: each run of White_Space one space, none at either end, half
    a character (a lone surrogate) shown as U+FFFD."""
    return _WHITE_RUN.sub(" ", _LONE_SURROGATE.sub("\ufffd", _UNSEEN.sub("", name))).strip(" ")


def _seat_name(name: str) -> str:
    """A seat's name for inside our quotation marks: none of its own double ones (each becomes ``'``), and cut
    when too long."""
    shown = _DOUBLE_QUOTES.sub("'", _shown_name(name))
    return shown if len(shown) <= _SEAT_NAME_MAX else shown[: _SEAT_NAME_MAX - 1].rstrip(" ") + "\u2026"


def sender_line(message: Mapping[str, Any], members: Sequence[Mapping[str, Any]] | None) -> list[SenderPiece]:
    """Who a message is from, in words, as a list of pieces in reading order: what ``sender_status`` answers,
    said the way the message profile has a reader say it.

    Draw each ``character`` piece your own way and write the others as they stand, or give the list to
    ``sender_sentence`` for the whole line as text. With names filled in, the lines are:

    - ``verified``: From Ravi
    - ``mismatch``: Claims to be from Ravi, written by Mara's key
    - ``unverifiable``: From Ravi (not confirmed). Where the author's row shows no Character, it goes on with who
      wrote it: , written by the AI seat \u201cWren\u201d (or the player seat \u201cWren\u201d, an AI seat, a
      player seat, the world's owner, another member)
    - no claimed sender: From nobody
    - ``unseen``: From someone you cannot see

    A seat's name is typed by its maker, so it is a piece of its own (``seat``), between quotation marks that are ours.
    In it a line break or a run of White_Space is one space, control and direction characters are gone, a double
    quotation mark is a single one, and past 80 characters it is cut with an ellipsis."""
    read = sender_status(message, members)
    if read.claimed is None:
        return [SenderPiece("text", "From someone you cannot see" if read.status == "unseen" else "From nobody")]
    sender = SenderPiece("character", read.claimed)
    if read.written_by is not None:
        return [
            SenderPiece("text", "Claims to be from "),
            sender,
            SenderPiece("text", ", written by "),
            SenderPiece("character", read.written_by),
            SenderPiece("text", "'s key"),
        ]
    line = [SenderPiece("text", "From "), sender]
    if read.status == "verified":
        return line
    row = read.author_row
    if row is None:
        return [*line, SenderPiece("text", " (not confirmed)")]
    written = " (not confirmed), written by "
    if row.kind != "agent" and row.kind != "player":
        return [
            *line,
            SenderPiece("text", written + ("the world's owner" if row.kind == "owner" else "another member")),
        ]
    if row.name is None:
        return [*line, SenderPiece("text", written + ("an AI seat" if row.kind == "agent" else "a player seat"))]
    seat = "AI seat" if row.kind == "agent" else "player seat"
    return [
        *line,
        SenderPiece("text", f"{written}the {seat} \u201c"),
        SenderPiece("seat", _seat_name(row.name)),
        SenderPiece("text", "\u201d"),
    ]


def sender_sentence(line: Iterable[SenderPiece], name_of: Callable[[str], str | None]) -> str:
    """``sender_line``'s pieces as one plain sentence: ``sender_sentence(line, names.get)``.

    ``name_of`` gives a Character's name by its id. Where it gives none (``None``, a text with nothing to show, or
    the id itself) the sentence says "an unknown Character", never the id. A name is written on one line, without
    control or direction characters."""

    def said(piece: SenderPiece) -> str:
        if piece.kind != "character":
            return piece.value
        name = name_of(piece.value)
        shown = _shown_name(name) if isinstance(name, str) and name != piece.value else ""
        return shown or "an unknown Character"

    return "".join(said(piece) for piece in line)


# A time a reader can order by: an RFC 3339 date-time, ``YYYY-MM-DDTHH:MM:SS``, an optional fraction of a
# second after ``.``, then ``Z`` or ``+HH:MM`` / ``-HH:MM`` (``T`` and ``Z`` in either case), or the same with
# no zone, read as UTC. The date must exist (Gregorian, leap years), hours 00-23, minutes and seconds 00-59.
# ASCII digits only, the whole string, nothing trimmed. A year is any four of the digits 0 to 9, 0000 among them,
# on the Gregorian calendar run on in both directions (0000 is a leap year; an offset may carry an instant past
# either end). The npm SDK reads the same rule (message.ts timeKey);
# anything else is unreadable and sorts last.
_DATE_TIME = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?"
    r"(?:[Zz]|([+-])([0-9]{2}):([0-9]{2}))?"
)
_DAYS_IN = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_UNREADABLE = (1, 0, 0)


def _days_from_civil(y: int, m: int, d: int) -> int:
    """Days from 1970-01-01 to a proleptic Gregorian date, in exact integers (any year 0000-9999)."""
    yy = y - 1 if m <= 2 else y
    era = yy // 400
    yoe = yy - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _instant(value: Any) -> tuple[int, int, int]:
    """A sort key for ``created_at`` / ``updated_at``: ``(0, seconds since the epoch, microseconds)`` for a time
    read by the rule above (the fraction's first six digits), ``(1, 0, 0)`` for one that cannot be read, so it
    comes after every readable one."""
    if not isinstance(value, str):
        return _UNREADABLE
    m = _DATE_TIME.fullmatch(value)
    if m is None:
        return _UNREADABLE
    y, mo, d, h, mi, s = (int(g) for g in m.groups()[:6])
    leap = y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)
    last_day = 29 if mo == 2 and leap else _DAYS_IN[mo - 1] if 1 <= mo <= 12 else 0
    if not 1 <= d <= last_day or h > 23 or mi > 59 or s > 59:
        return _UNREADABLE
    offset = 0
    if m.group(8) is not None:
        oh, om = int(m.group(9)), int(m.group(10))
        if oh > 23 or om > 59:
            return _UNREADABLE
        offset = (oh * 3600 + om * 60) * (-1 if m.group(8) == "-" else 1)
    seconds = _days_from_civil(y, mo, d) * 86400 + h * 3600 + mi * 60 + s - offset
    return (0, seconds, int(((m.group(7) or "") + "000000")[:6]))


def _in_created_at_order[E: Mapping[str, Any]](messages: Iterable[E]) -> list[E]:
    # sorted() is stable: two equal created_at keep the order of the list given, and unreadable ones keep it
    # after every readable one. Never by id.
    return sorted(messages, key=lambda m: _instant(m.get("created_at")))


def read_mark_of[E: Mapping[str, Any]](
    relations: Iterable[E],
    character_id: str,
    members: Sequence[Mapping[str, Any]] | None,
    *,
    keyless: bool = False,
) -> E | None:
    """The reader's own read mark among ``relations``, or ``None`` when it has none.

    A mark is a Relation with supertype ``Read`` (``READ_MARK_PAIR``, trimmed and folded) whose ``actor``
    is ``character_id``, and it counts only when every write on it was the reader's own hand. Its author:
    the sender rule on ``actor``, so its ``created_by`` (``None`` is the owner's hand), looked up on
    ``members``, must name the reader's Character. Its last writer: where the relation carries
    ``changed_by`` (on the wire, ``None`` for the owner as ``created_by`` is), it must equal
    ``created_by``, so a mark another hand has changed since it was made is ignored, the owner's hand
    included; a ``changed_by`` with no ``created_by`` beside it names a writer with no creator, which is no
    hand, and does not count. A relation with no
    ``changed_by`` key is held to the author check alone, and one that carries neither key (a folder, an
    export) has no hand to check and counts. A lone mark that counts is the mark, whatever its
    ``updated_at`` (a folder's may carry none). Of several, the one with the newest ``updated_at`` read as an
    instant (``_instant``), wherever it stands in the list; one whose ``updated_at`` cannot be read never
    beats one that can; two equal as instants, however each is written (``10:00:00Z`` and
    ``11:00:00+01:00``), or when none can be read, the higher ``id``, by code point as written, never the list
    order (serial 123). A newer mark in another's hand is ignored and the reader's
    own older mark stands. A ``character_id`` that is empty or not a string names
    no reader: ``None``. A body read keyless (``keyless=True``, as ``is_to_everyone`` takes it: the public
    reader, served no ``created_by`` or ``changed_by`` on any body) carries no hands because they were taken
    off, not because it is a folder's, so no mark counts there: ``None``."""
    if _keyless("read_mark_of", keyless):
        return None
    if not isinstance(character_id, str) or not character_id:
        return None
    best: E | None = None
    best_rank: tuple[int, int, int] | None = None
    best_id = ""
    for relation in relations:
        if not isinstance(relation, Mapping):
            continue
        if not _matches(relation.get("type"), relation.get("supertype"), READ_MARK_PAIR):
            continue
        if relation.get("actor") != character_id:
            continue
        if "created_by" in relation and _author_character(relation, members) != character_id:
            continue
        if "changed_by" in relation and (
            "created_by" not in relation or relation["changed_by"] != relation["created_by"]
        ):
            continue
        unreadable, seconds, micros = _instant(relation.get("updated_at"))
        # A readable time beats an unreadable one, the newest beats the older; two equal instants, or two
        # unreadable ones (_instant gives every unreadable value one key), tie by the higher id: str order is
        # code point order, an id that is not a string is the lowest, and two such keep the first.
        rank = (1 - unreadable, seconds, micros)
        raw_id = relation.get("id")
        rel_id = raw_id if isinstance(raw_id, str) else ""
        if best_rank is None or rank > best_rank or (rank == best_rank and rel_id > best_id):
            best, best_rank, best_id = relation, rank, rel_id
    return best


def _is_own(message: Mapping[str, Any], character_id: str, members: Sequence[Mapping[str, Any]] | None) -> bool:
    """Whether the body is the reader's own, in its hand: a message for ``unread_for``, a Note for
    ``note_of``. Its ``narrator`` must be the reader (``is_sent_by``). A message with no ``created_by``
    key (a folder, an export) has no hand to check and the claim is trusted; one that carries ``created_by``
    (the wire) is the reader's own only when ``sender_status`` against ``members`` is ``verified``."""
    if not is_sent_by(message, character_id):
        return False
    if "created_by" not in message:
        return True
    return sender_status(message, members).status == "verified"


def unread_for[E: Mapping[str, Any]](
    messages: Iterable[E],
    character_id: str,
    read_mark: Mapping[str, Any] | None,
    members: Sequence[Mapping[str, Any]] | None = None,
) -> list[E]:
    """The messages unread for ``character_id``, in ``created_at`` order (unreadable times last): addressed to
    it (``is_addressed_to``; a Note never), not its own, and not on ``read_mark``'s ``narratives``.

    Its own depends on whether there is a hand to check, message by message. A message with no
    ``created_by`` key (a folder, an export) is its own when its ``narrator`` is ``character_id``: the
    claim is trusted, as a folder's mark is. A message that carries ``created_by`` (the wire) is its own
    only when its sender is verified (``sender_status`` against ``members``: the author's Character is
    ``character_id`` and so is ``narrator``); a claim never makes a message read for the Character it
    names. So a message whose ``narrator`` is the reader but whose author plays another Character, is off
    the members list or plays none, is unread for the reader, and with ``members`` ``None`` (no members
    list) no message on the wire is proved its own, so its own stays unread. A message it verifiably sent
    is never unread for it, whoever it is addressed to.

    ``read_mark`` is the reader's mark as ``read_mark_of`` gives it; ``None`` (no mark) leaves every
    message addressed to it unread. An id on the mark that names a message not addressed to it changes
    nothing."""
    read: set[str] = set()
    if isinstance(read_mark, Mapping):
        ids = read_mark.get("narratives")
        if isinstance(ids, list | tuple):
            read = {i for i in ids if isinstance(i, str)}
    return [
        m
        for m in _in_created_at_order(m for m in messages if isinstance(m, Mapping))
        if is_addressed_to(m, character_id) and not _is_own(m, character_id, members) and m.get("id") not in read
    ]


def thread_of[E: Mapping[str, Any]](messages: Iterable[E], root_id: str) -> list[E]:
    """The thread of ``root_id``: every message whose chain of ``parent_narrative`` reaches the root, the
    root itself only when it is a message (the thread of a board entry is the messages under it, never
    the entry), in ``created_at`` order. A walk up the chain stops at an id it has already visited, so
    a loop of parents ends, and at a ``parent_narrative`` that is not a string id (a number, ``None``, an
    object); a parent not among ``messages`` ends the chain (unless it is the root). A
    message whose id is not a string is in no thread, and a ``root_id`` that is empty or not a string
    has none. Only messages are listed (since serial 151): a Note, a report or any other element is in
    no thread, though a chain walks through its ``parent_narrative`` like any other. Reports group by
    ``report_threads_of``, which never walks a chain."""
    if not isinstance(root_id, str) or not root_id:
        return []
    listed = [m for m in messages if isinstance(m, Mapping)]
    by_id: dict[str, E] = {}
    for m in listed:
        mid = m.get("id")
        if isinstance(mid, str):
            by_id.setdefault(mid, m)

    def reaches(message: E) -> bool:
        seen: set[str] = set()
        current: E | None = message
        while current is not None:
            mid = current.get("id")
            if mid == root_id:
                return True
            if not isinstance(mid, str) or mid in seen:
                return False
            seen.add(mid)
            parent = current.get("parent_narrative")
            if parent == root_id:
                return True
            current = by_id.get(parent) if isinstance(parent, str) else None
        return False

    return [m for m in _in_created_at_order(listed) if is_message(m) and reaches(m)]


def edited_by(message: Mapping[str, Any], members: Sequence[Mapping[str, Any]] | None) -> EditRead:
    """Whether a later hand changed the message, and whose. The proof of sending is the first write,
    ``created_by``; the edit is the last hand, ``changed_by`` (``None`` for the owner, as ``created_by`` is).
    ``edited`` is True when the message carries ``changed_by`` and it is not equal to ``created_by`` (an absent
    ``created_by`` is never equal). ``by`` is the Character the editing membership plays on ``members``;
    ``None`` when it plays none, is off the list, or there is no list (show "edited by another hand"), and
    ``None`` whenever ``edited`` is False. A message with no ``changed_by`` (a folder, an export) says nothing
    of edits. Shown beside the sender's answer, never instead of it."""
    if not isinstance(message, Mapping) or "changed_by" not in message:
        return EditRead(False)
    if "created_by" in message and message["changed_by"] == message["created_by"]:
        return EditRead(False)
    return EditRead(True, _character_of(message["changed_by"], members))


def note_of(
    narratives: Iterable[Mapping[str, Any]],
    character_id: str,
    members: Sequence[Mapping[str, Any]] | None,
) -> str | None:
    """The Character's line: the id of the Character's newest own-hand Note among ``narratives``, or ``None``
    when it has none (always ``None`` for an empty id). A Note (``is_note``) counts when its ``narrator`` is
    ``character_id``, it is in its author's hand (no ``created_by`` key, a folder: the narrator is trusted;
    with ``created_by``, the wire: ``sender_status`` against ``members`` is ``verified``, so a mismatch or an
    unverifiable Note is nobody's), it is not hidden (the platform's hidden mark, read as ``is_hidden`` reads it:
    any value but absent, null and ``false``) and not proposed
    (``x_review_proposed`` an object that is not empty, the review profile's ``proposed_mark_of``), and its id is a
    string. Of those, the newest by
    ``created_at`` (the last in ``created_at`` order among those whose time can be read; equal times: the
    later in the list), or the last in the list when none can be read. A Note is never a message: never
    unread, in no thread."""
    if not isinstance(character_id, str) or not character_id:
        return None
    line: str | None = None
    line_key = _UNREADABLE
    for note in narratives:
        if not isinstance(note, Mapping):
            continue
        nid = note.get("id")
        if not is_note(note) or not isinstance(nid, str) or not nid or note.get("narrator") != character_id:
            continue
        if is_hidden(note) or proposed_mark_of(note) is not None or not _is_own(note, character_id, members):
            continue
        key = _instant(note.get("created_at"))
        # A readable time beats an unreadable one; the newer, or the later of two equal, wins.
        if line is None or (key[1:] >= line_key[1:] if key[0] == 0 and line_key[0] == 0 else key[0] <= line_key[0]):
            line, line_key = nid, key
    return line
