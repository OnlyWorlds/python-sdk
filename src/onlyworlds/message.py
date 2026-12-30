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
from typing import Any, Literal

from ._schema import MESSAGE_PAIR, NOTE_PAIR, READ_MARK_PAIR
from .folder import FolderElement, is_hidden
from .review import proposed_mark_of
from .room import _WHITE_SPACE, _fold

__all__ = [
    "MESSAGE_PAIR",
    "NOTE_PAIR",
    "READ_MARK_PAIR",
    "EditRead",
    "SenderHand",
    "SenderPiece",
    "SenderRead",
    "SenderReason",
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


@dataclass(frozen=True)
class SenderHand:
    """The hand of a message: the members list's row of whoever wrote it, by its kind and its name.

    ``kind`` is the row's as served (``owner``, ``person``, ``agent``, ``player``, or a word a later server adds), or
    ``None`` when it gives none. ``name`` is the row's as served, or ``None`` when it holds none or an empty one. It
    proves nobody: whoever made a seat typed its name, a person chose theirs, and it can be the very name the message
    claims. ``sender_line`` cleans it for showing; this one is as it was typed. A person's is their username, served
    to few readers."""

    kind: str | None
    name: str | None


@dataclass(frozen=True)
class SenderRead:
    """What ``sender_status`` says of one message.

    ``status`` is ``"verified"``, ``"mismatch"``, ``"unverifiable"`` or ``"unseen"`` (the sender hidden
    from this reader). ``claimed`` is the ``narrator`` (``None`` when the message names none: shown as
    from nobody, or as from someone you cannot see when ``unseen``, never as to everyone). ``written_by`` is
    the author's Character on a ``mismatch``, else ``None``. ``reason`` says why an ``unverifiable`` sender is
    not proved; it is ``None`` for every other status, and when the message claims no sender. ``hand`` is the hand
    that wrote the message, whatever the status: the members list's row whose ``id`` is its ``created_by``, a
    removed member's too, or ``None`` when the body has no ``created_by``, there is no list or no such row. Show it
    only where ``sender_line`` does: beside an ``unseen`` sender it could name whom the server left out."""

    status: SenderStatus
    claimed: str | None
    written_by: str | None = None
    reason: SenderReason | None = None
    hand: SenderHand | None = None


@dataclass(frozen=True)
class SenderPiece:
    """One piece of ``sender_line``. ``kind`` says what ``value`` holds.

    ``text``: our own words. ``name``: the name of the hand that wrote it (a seat's or a member's), free text typed
    by its maker, cleaned to stand on one line (put it in as text, never as markup); the quotation marks around it
    are in the ``text`` pieces beside it. ``character``: a Character's id, for a tool to draw its own way
    (never print the id)."""

    kind: Literal["text", "name", "character"]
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
    showing no Character; ``reason`` says which. ``hand`` holds the author's row, its kind and name, whatever
    the status. ``unseen``: the sender is hidden from this reader (the server trimmed ``narrator``, its
    ``x_served_trimmed`` names it). A body read keyless carries no mark, so its missing ``narrator`` stays
    ``unverifiable``. ``sender_line`` gives the words for each answer. An edit never changes the answer: see
    ``edited_by``. A value that is no object claims no sender: ``unverifiable``."""
    if not isinstance(message, Mapping):
        return SenderRead("unverifiable", None)
    narrator = message.get("narrator")
    claimed = narrator if isinstance(narrator, str) and narrator else None
    row = _row_of(message["created_by"], members) if "created_by" in message else None
    hand = None if row is None else SenderHand(_text_of(row.get("kind")), _text_of(row.get("name")))
    mark = message.get("x_served_trimmed")
    if claimed is None and isinstance(mark, list) and "narrator" in mark:
        return SenderRead("unseen", None, hand=hand)
    if claimed is None:
        return SenderRead("unverifiable", None, hand=hand)
    author = None if row is None else _text_of(row.get("character"))
    if author is not None:
        if author == claimed:
            return SenderRead("verified", claimed, hand=hand)
        return SenderRead("mismatch", claimed, author, hand=hand)
    reason: SenderReason = "character_not_shown"
    if "created_by" not in message:
        reason = "no_created_by"
    elif not _is_list(members):
        reason = "no_members_list"
    elif row is None:
        reason = "author_not_listed"
    return SenderRead("unverifiable", claimed, reason=reason, hand=hand)


def _text_of(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


# A name on its way into a line, cleaned as the message profile cleans a text before it is printed (its rule 5). The
# npm SDK's message.ts takes out the same, in the same order.
#
# First each terminal escape as a whole, in its 7-bit form (ESC and a character) or its 8-bit one (U+0080 to U+009F).
_TERMINAL_ESCAPE = re.compile(
    # OSC (ESC ] or U+009D) with its string, to BEL or ST (ESC \ or U+009C).
    r"(?:\x1b\]|\x9d)[^\x07\x18\x1a\x1b\x80-\x9f]*(?:\x07|\x1b\\|\x9c)"
    # DCS, SOS, PM and APC (ESC P, X, ^, _ or U+0090, U+0098, U+009E, U+009F) with their string, to ST. A string that
    # never ends, or that another escape, CAN or SUB breaks off, loses its opening alone and its text stays to be seen.
    r"|(?:\x1b[PX^_]|[\x90\x98\x9e\x9f])[^\x18\x1a\x1b\x80-\x9f]*(?:\x1b\\|\x9c)"
    # CSI (ESC [ or U+009B) with its parameters, intermediates and final character, whatever of them is there.
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]?"
    # Every other escape: ESC, any intermediates (U+0020 to U+002F), a final character (U+0030 to U+007E).
    r"|\x1b[ -/]*[0-~]"
)
# Then every control character (U+0000 to U+001F, U+007F to U+009F), the line and paragraph separators (U+2028,
# U+2029: line breaks that are no control characters), and the marks, embeddings, overrides and isolates that turn the
# direction of text. Nothing takes their place.
_UNSHOWN = re.compile(r"[\u0000-\u001f\u007f-\u009f\u2028\u2029\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")
#: The double quotation marks the message profile takes out of a name that stands between two of them.
_QUOTATION_MARKS = re.compile(r"[\u0022\u201c\u201d\u201e\u201f\u2033\uff02\u301d-\u301f]")
#: The characters of no width that alone make no name; beside anything else they stay.
_NO_WIDTH = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")


def _cleaned(text: str) -> str:
    """A text cleaned for a line. Half a character (a lone surrogate) is shown as U+FFFD, first, as the npm SDK does."""
    return _UNSHOWN.sub("", _TERMINAL_ESCAPE.sub("", _LONE_SURROGATE.sub("\ufffd", text)))


def _unless_blank(text: str) -> str | None:
    """The text, or ``None`` when a person would see nothing: only White_Space and characters of no width are left."""
    return text if _NO_WIDTH.sub("", text).strip(_WHITE_SPACE) else None


def sender_line(message: Mapping[str, Any], members: Sequence[Mapping[str, Any]] | None) -> list[SenderPiece]:
    """Who a message is from, in words, as a list of pieces in reading order: what ``sender_status`` answers,
    said the way the message profile has a reader say it.

    Draw each ``character`` piece your own way and write the others as they stand, or give the list to
    ``sender_sentence`` for the whole line as text. With names filled in, the lines are:

    - ``verified``: from Ravi
    - ``mismatch``: claims to be from Ravi, written by Mara's key
    - ``unverifiable``: from Ravi (not confirmed), and where the message has a hand, who wrote it: from Ravi (not
      confirmed), written by the AI seat "Wren" (or the player seat "Wren", the member "Wren"; with no name an AI
      seat, a player seat, a member; the world's owner)
    - no claimed sender: from nobody
    - ``unseen``: from someone you cannot see

    A name on the members list was typed by its maker, so it is a piece of its own (``name``), between quotation
    marks that are ours. It is cleaned first: terminal escapes, control characters, line breaks, direction
    characters and the double quotation marks it holds are gone, and a name with nothing left but spaces and
    characters of no width is shown as none. It is never cut."""
    read = sender_status(message, members)
    if read.claimed is None:
        return [SenderPiece("text", "from someone you cannot see" if read.status == "unseen" else "from nobody")]
    sender = SenderPiece("character", read.claimed)
    if read.written_by is not None:
        return [
            SenderPiece("text", "claims to be from "),
            sender,
            SenderPiece("text", ", written by "),
            SenderPiece("character", read.written_by),
            SenderPiece("text", "'s key"),
        ]
    line = [SenderPiece("text", "from "), sender]
    if read.status == "verified":
        return line
    hand = read.hand
    if hand is None:
        return [*line, SenderPiece("text", " (not confirmed)")]
    written = " (not confirmed), written by "
    if hand.kind == "owner":
        return [*line, SenderPiece("text", f"{written}the world's owner")]
    what = {"agent": "AI seat", "player": "player seat"}.get(hand.kind or "", "member")
    name = None if hand.name is None else _unless_blank(_QUOTATION_MARKS.sub("", _cleaned(hand.name)))
    if name is None:
        return [*line, SenderPiece("text", f"{written}{'an' if hand.kind == 'agent' else 'a'} {what}")]
    return [
        *line,
        SenderPiece("text", f'{written}the {what} "'),
        SenderPiece("name", name),
        SenderPiece("text", '"'),
    ]


def sender_sentence(line: Iterable[SenderPiece], name_of: Callable[[str], str | None]) -> str:
    """``sender_line``'s pieces as one plain sentence, its first letter small as the message profile writes it:
    ``sender_sentence(line, names.get)``.

    ``name_of`` gives a Character's name by its id. Where it gives none (``None``, a text with nothing to show, or
    the id itself) the sentence says "an unknown Character", never the id. A Character's name is cleaned as a hand's
    is, but keeps its quotation marks."""

    def said(piece: SenderPiece) -> str:
        if piece.kind != "character":
            return piece.value
        name = name_of(piece.value)
        shown = _unless_blank(_cleaned(name)) if isinstance(name, str) and name != piece.value else None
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
