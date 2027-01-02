"""Read what a person wrote in CartoVox out of a project backup into a world folder: no AI, no account, the same
folder every time.

    python -m onlyworlds.cartovox MY-WORLD.cartovox OUT-DIR [--plan]

or ``import_cartovox(source, out_dir, plan_only=False)``. ``source`` is the file CartoVox gives under Export,
Complete project backup (a zip). ``--plan`` prints what would become what and writes nothing. OUT-DIR must not
exist yet (or be empty): a folder is written whole, once, through ``write_folder``.

**A CartoVox world is mostly the program's.** It simulates a planet and fills it with hundreds of towns, realms and
peoples nobody wrote. This door brings the person's words and what those words name, and nothing else: everything
else of the program's stays behind, counted by kind in the report. A text or a value is a person's only when it
stands where CartoVox keeps what a person wrote (below); where a record carries ``canon_status`` or
``field_status``, only ``author_canon`` and ``author`` count, and every other word, known or new, means the program.

**Proven on one real backup** (``schema_version`` 1, 2026-12): the entries and their fields, tags, scope and parent,
a renamed realm and its motto, two character pages with a parent, an import of two pages with a relationship, a
drawn tie, one dated event, one story pin, a book. **Believed**, not yet seen filled in a file: every other field of
the program's things written over, ``timeline.append``, ``story_hooks.append``, ``diplomacy.pairs``, a page's
``import_point``, spouses, and the marks ``gm_only``, ``hidden`` and ``secret``.

What becomes what, all of it under ``project/`` in the zip:

- **The World**: ``world.json``'s name; its notes the ``description``, its tags ``x_cartovox_tags``.
- **An entry** (``lore_overrides.json``, ``notes`` and ``note_meta``) and **an imported page**
  (``codex/Imported lore/``) become an element by category: ``CATEGORY_TYPES``. An entry with no category is a note:
  a Narrative with supertype ``Note``, its text the ``story``; every other text is the ``description``. A category
  not in the table is a note too, the category its subtype, and the report says so.
- **A character page** (``codex/characters/*.md``): a Character. Its parents and spouses become Relations as the
  family profile writes them (``Kinship`` / ``Parent``, the parent the ``actor``; ``Kinship`` / ``Marriage``).
- **One of the program's things renamed, or a field of it written over**: that thing, with the person's values on it.
- **A drawn tie** (``relations.json``) and a relationship between imported pages: a Relation named
  ``<one>: <label> <other>``; for ``member_of``, ``located_in`` and ``rules`` the direct link too, where the type
  has one and nothing else stands there. A Character's ``member_of`` an Institution has the supertype
  ``Membership``, and so has whoever leads it (subtype ``Leader``).
- **A dated event of the person's** (``historical_map.json``): an Event. CartoVox's ``end_year`` is the first year
  after, so ``end_date`` is one less.
- **A story pin that is on** (``overrides.json``, ``custom_pois``): a Location with supertype ``Landmark``.
- **A field** fills the OnlyWorlds field its row in ``_FIELDS`` names when its value fits, and leaves
  ``x_cartovox_fields`` then, unless its words said more than the link. Every other field stands in
  ``x_cartovox_fields``, an object, by its own name and as written.
- **The map**: when an element that came over has a latitude and longitude, one Map with the world's name, 3,600 by
  1,800, and a Pin for each. A world that is no globe gets none.

**What a person's words name comes along, bare.** A town, realm, people, faith, tongue, place of power or province
of the program's that a person's entry links, names in a field, applies to, has as parent or is tied to becomes one
element with its name, type and supertype and ``x_cartovox_generated: true``, and none of the program's prose.

**A name becomes a link only when it names exactly one thing.** The names tried are the name now, a page's aliases,
and what a renamed thing was called before (``replaced`` in ``name_choices.json``), trimmed and without regard to
case; a leading "The", on either side, is left out only when the name as written finds nothing. When several things have
the name, it means the one of a type the field takes, then one a visible text may name, then the person's own page
before a thing of the program's (somebody who writes a page about a town calls it by the town's name). Two still left
make no link; the text stays and the report says so. A ``[[link]]`` in a text stays as written and what it names joins
``x_cartovox_mentions`` (element ids, in order, once each), as does what a field names that has no link for it.

**A person's text is not changed**, but for the title line a page opens with, CartoVox's own headings and
placeholder line on a character page, the lines an import adds to a page where they say again what stands in a
field, and a secret taken out.

**What is secret is never public.** A ``> [!secret]`` block (in a quote inside a quote too) leaves the visible text
and becomes a hidden Narrative of its own, ``<page>: Secret`` (numbered when a page has several), linked to the
page's element; inside a hidden page it stays in place. A line under a block that carries no ``>`` but runs on from
its last line, with no blank line between, belongs to it, as Markdown reads it. What is marked ``gm_only``,
``hidden`` or ``secret: true`` comes with ``hidden: true``, and so does a Relation that touches it, and a thing of
the program's that only hidden words name. The report counts them and prints neither their text nor their names.

**Ids are UUIDv5** in ``CARTOVOX_NAMESPACE`` of ``cartovox:<the world's eight hex digits>:<the thing's own id>``. The
eight digits survive a rename of the world. A town's and a realm's own id is its position in a list and can move
when the world is built anew, so the name the program first gave it is part of what its id is made from: a rename
keeps the id. ``world.json``: ``id`` UUIDv5 of ``cartovox:<eight digits>``, ``producer.input`` ``PRODUCER_INPUT``.

The backup is never read whole: its directory is, then only the members this door needs. A file that is no CartoVox
backup, one of another ``schema_version``, one with a member path that climbs out of the zip and one with a member
that unpacks to more than ``MAX_MEMBER_BYTES`` is refused before anything is written, and so is one whose members that
are read come to more than 256 MB and more than four times its own size together. A member that is not there is
missing without a word (most are, until used); one that cannot be read is named in the report and the rest goes on.

From the command line: exit 0 written (or planned), 2 on bad arguments or a file that is refused.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import unicodedata
import uuid
import zipfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from math import floor
from pathlib import Path
from typing import Any

from . import _outside_json
from ._bounded import Said, TooLarge, Unpacked, not_too_often
from ._made import MadeName, _counts, _lines
from ._schema import FIELD_KINDS
from ._version import __version__
from .folder import FORMAT_VERSION, ONE_SOURCE_ONE_WORLD, write_folder

__all__ = [
    "CARTOVOX_NAMESPACE",
    "CATEGORY_TYPES",
    "EXT_PREFIX",
    "MADE_NAMES",
    "MAX_MEMBER_BYTES",
    "PRODUCER_INPUT",
    "ImportReport",
    "MadeName",
    "import_cartovox",
    "main",
]

#: The ``producer.input`` word for this door.
PRODUCER_INPUT = "cartovox-backup"

#: The namespace every id this door mints is UUIDv5 in. Fixed for good: changing it would give every element of
#: every re-imported world a new id.
CARTOVOX_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://onlyworlds.com/ns/cartovox")

#: Every extension key this door writes starts with this.
EXT_PREFIX = "x_cartovox_"

#: The most one member of a backup may unpack to, in bytes: a backup with a larger one is refused.
MAX_MEMBER_BYTES = 200_000_000

#: What ``atlas-project.json`` says in a backup this door reads.
_FORMAT = "cartovox-project-backup"
_SCHEMA_VERSION = 1

#: The names this door makes: a hidden Narrative for a secret, and a Relation, which the backup never names.
MADE_NAMES: tuple[MadeName, ...] = (
    MadeName("secret-block", "narrative", "<page>: Secret", "ours", r".+: Secret(?: [0-9]+)?"),
    MadeName("home", "relation", "<character> lives at <place>", "joined", r".+ lives at .+"),
    MadeName("seat", "relation", "<faction> is based at <place>", "joined", r".+ is based at .+"),
    MadeName("leader", "relation", "<character> leads <faction>", "joined", r".+ leads .+"),
    MadeName("holy-place", "relation", "<place> is holy to <faith>", "joined", r".+ is holy to .+"),
    MadeName("parent", "relation", "<parent> is the parent of <child>", "joined", r".+ is the parent of .+"),
    MadeName("spouse", "relation", "<one> is married to <other>", "joined", r".+ is married to .+"),
    MadeName("tie", "relation", "<one>: <label> <other>", "joined", r".+: .+ .+"),
)

#: A CartoVox category (an entry's, an imported page's type) -> the element type and its supertype.
CATEGORY_TYPES: dict[str, tuple[str, str | None]] = {
    "character": ("character", None),
    "place": ("location", None),
    "faction": ("institution", None),
    "faith": ("institution", "Religion"),
    "religion": ("institution", "Religion"),
    "event": ("event", None),
    "era": ("event", "Era"),
    "magic": ("construct", "Magic"),
    "magic_system": ("construct", "Magic"),
    "creature": ("species", None),
    "item": ("object", None),
    "phenomenon": ("phenomenon", None),
    "note": ("narrative", "Note"),
    "realm": ("institution", None),
    "settlement": ("location", "Settlement"),
    "province": ("location", "Administrative Region"),
    "culture": ("collective", "Culture"),
    "people": ("collective", "Culture"),
    "tongue": ("language", None),
    "place_of_power": ("location", "Landmark"),
}

#: A kind of the program's things: its category, its word for one and for several, and the other words CartoVox's
#: ids and lists use for the kind.
_KINDS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "cities": ("settlement", "town", "towns", ("cities", "settlements")),
    "realms": ("realm", "realm", "realms", ("realms",)),
    "cultures": ("culture", "people", "peoples", ("cultures", "peoples")),
    "religions": ("religion", "faith", "faiths", ("religions", "faiths")),
    "powers": ("place_of_power", "place of power", "places of power", ("powers", "places_of_power")),
    "provinces": ("province", "province", "provinces", ("provinces",)),
    "tongues": ("tongue", "tongue", "tongues", ("tongues", "languages")),
}
_KIND_OF = {word: kind for kind, row in _KINDS.items() for word in row[3]}

_PEOPLE_AND_POWERS = ("character", "institution", "collective")

#: category -> a field's name, lowercased -> (what is done with it, the field or the words for it, the types it takes).
#: ``text`` and ``number`` fill a field; ``one`` and ``many`` link; the rest are made by the methods of their name.
_Row = tuple[str, str, tuple[str, ...]]
_PLACE: dict[str, _Row] = {
    "kind of place": ("text", "subtype", ()),
    "ruled by": ("one", "primary_power", ("institution",)),
    "founded": ("number", "founding_date", ()),
    "region": ("region", "", ()),
}
_FAITH: dict[str, _Row] = {
    "worshipped": ("text", "doctrine", ()),
    "holy place": ("holy", "", ("location",)),
}
_ALLEGIANCE: _Row = ("many", "institutions", ("institution",))
_PEOPLE: _Row = ("people", "", ("collective",))
_MAGIC: dict[str, _Row] = {"who uses it": ("sides", "", ("character", "institution", "species"))}
_FIELDS: dict[str, dict[str, _Row]] = {
    "character": {
        "born": ("number", "birth_date", ()),
        "birth_date": ("number", "birth_date", ()),
        "birthplace": ("one", "birthplace", ("location",)),
        "home": ("home", "", ("location",)),
        "faith": _ALLEGIANCE,
        "allegiance": _ALLEGIANCE,
        "realm": _ALLEGIANCE,
        "people": _PEOPLE,
        "culture": _PEOPLE,
        "tongue": ("many", "languages", ("language",)),
        "parents": ("parents", "", ("character",)),
        "spouses": ("spouses", "", ("character",)),
    },
    "place": _PLACE,
    "faction": {
        "kind of faction": ("text", "subtype", ()),
        "seat": ("seat", "", ("location",)),
        "founded": ("number", "founding_date", ()),
        "aims": ("text", "doctrine", ()),
        "leader": ("leader", "", ("character",)),
    },
    "faith": _FAITH,
    "religion": _FAITH,
    "event": {
        "place": ("many", "locations", ("location",)),
        "sides": ("sides", "", _PEOPLE_AND_POWERS),
        "outcome": ("text", "consequences", ()),
    },
    "dated event": {
        "participants": ("sides", "", _PEOPLE_AND_POWERS),
        "location": ("many", "locations", ("location",)),
    },
    "era": {
        "began": ("number", "start_date", ()),
        "ended": ("number", "end_date", ()),
        "ruling power": ("many", "institutions", ("institution",)),
    },
    "magic": _MAGIC,
    "magic_system": _MAGIC,
    "creature": {
        "habitat": ("many", "locations", ("location",)),
        "lifespan": ("years", "life_span", ()),
    },
    "item": {
        "kind of item": ("text", "subtype", ()),
        "owner": ("owner", "", ("character", "institution")),
        "powers": ("text", "utility", ()),
        "maker": ("line", "origins", ()),
        "made": ("line", "origins", ()),
    },
    "phenomenon": {
        "effects": ("text", "effects", ()),
        "where": ("many", "environments", ("location",)),
    },
    "realm": {"motto": ("line", "description", ()), "government_type": ("text", "supertype", ())},
}

#: The keys of a thing of the program's that hold running text: what a person wrote there is its description.
_PROSE = ("description", "summary", "notes")

#: A type -> the field of its own that an "applies to" fills, by the type it applies to: the field named for that
#: type, and a Phenomenon's one link to Locations. ``locations`` on a Species is one; an Institution has none.
_PLURAL = {
    "character": "characters",
    "collective": "collectives",
    "construct": "constructs",
    "event": "events",
    "institution": "institutions",
    "language": "languages",
    "location": "locations",
    "narrative": "narratives",
    "object": "objects",
    "phenomenon": "phenomena",
    "relation": "relations",
    "species": "species",
}

#: What marks a thing as not for every eye.
_MARKS = ("gm_only", "hidden", "secret")
#: A field that holds a secret by its own name (a ruler's motive among them).
_SECRET_FIELDS = frozenset({"secret", "secrets", "secret_motive"})

#: What an unseen file holds, for the report.
_UNSEEN = {
    "dynasties.json": "dynasties",
    "bestiary.json": "bestiary",
    "own_regions.json": "regions you drew",
    "calendars.json": "calendars",
    "campaigns.json": "campaigns",
}

#: The line CartoVox puts on a new character page to say what goes there, by the SHA-256 of its text: the sentence is
#: CartoVox's own, so this file knows it when it sees it and does not repeat it.
_CHARACTER_PLACEHOLDER = "ff32724788cdf71b14a25ff1f123d7b6596d779f8ee95f686c8ef335444413ce"
_CHARACTER_HEADINGS = ("## Appears in", "## Notes")

_HALF = re.compile(r"\\u[dD][89a-fA-F]")
_HEX = re.compile(r"-([0-9a-f]{8})$")
_WHOLE = re.compile(r"[+-]?[0-9]{1,15}")
_YEARS = re.compile(r"([0-9]{1,15})(?: years?)?", re.IGNORECASE)
_THE = re.compile(r"the\s+", re.IGNORECASE)
#: A wiki link and not a picture put in the text.
_WIKI = re.compile(r"(?<!!)\[\[([^\[\]\n]+)\]\]")
# From the first of the blanks before it on: a long run of them with no "and" behind it is read once.
_AND = re.compile(r"(?<!\s)\s+(?:and|&)\s+", re.IGNORECASE)
_LIST_MARK = r"(?:(?:[-*+]|[0-9]{1,9}[.)])[ \t]+)"
_QUOTE = re.compile(rf"[ \t]*{_LIST_MARK}*(?:>[ \t]*{_LIST_MARK}*)+")
_SECRET = re.compile(r"[ \t*_]*\[!\s*secret\w*\b[^\]\n]*\][*_]*[-+]?[ \t]*", re.IGNORECASE)
_NEW_BLOCK = re.compile(rf"[ \t]*(?:#{{1,6}}[ \t]|```|~~~|{_LIST_MARK}|\[!|\||(?:[-*_][ \t]*){{3,}}\r?$)")


def _fold(name: str) -> str:
    return unicodedata.normalize("NFC", name).strip().casefold()


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value == [] or value == {}


def _on(value: Any) -> bool:
    """Whether a mark is set. In doubt it is: a doubt hides and never shows."""
    if isinstance(value, str):
        return value.strip().casefold() not in ("", "0", "false", "no", "off", "none", "null")
    return bool(value)


def _marked(record: Mapping[str, Any]) -> bool:
    """Whether a record is marked as not for every eye. A ``secret`` that is a text is a secret, not a mark."""
    for key, value in record.items():
        low = key.strip().casefold() if isinstance(key, str) else ""
        if low not in _MARKS or not _on(value):
            continue
        if low != "secret" or not _told(value):
            return True
    return False


def _told(value: Any) -> bool:
    """Whether what stands under ``secret`` is the secret itself, a text, and not a mark that is on or off."""
    return isinstance(value, str) and _on(value) and value.strip().casefold() not in ("1", "true", "yes", "on")


def _unmarked(record: Mapping[str, Any]) -> dict[str, Any]:
    """A record without its marks. A secret told in words stays, to be hidden by whoever reads it."""
    return {
        k: v for k, v in record.items() if (low := k.strip().casefold()) not in _MARKS or (low == "secret" and _told(v))
    }


def _authored(record: Mapping[str, Any]) -> bool:
    """Whether a record with a status is the person's; one with none, in a file of the person's, is."""
    return record.get("canon_status") in (None, "", "author_canon")


def _dict(value: Any) -> dict[str, Any]:
    return {str(k): v for k, v in value.items()} if isinstance(value, dict) else {}


def _records(value: Any) -> list[dict[str, Any]]:
    return [_dict(v) for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _word(value: Any) -> str:
    """A short text of a record, trimmed; '' for what is none."""
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        return ""
    return str(value).strip()


def _list(value: Any) -> list[str]:
    """Names in a list, or in one text with commas between them."""
    if isinstance(value, str):
        value = value.strip().removeprefix("[").removesuffix("]").split(",")
    return [w for w in (_word(v) for v in value) if w] if isinstance(value, list) else []


def _whole(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    return int(value.strip()) if isinstance(value, str) and _WHOLE.fullmatch(value.strip()) else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        return float(value)
    except (ValueError, OverflowError):
        return None


def _point(record: Mapping[str, Any]) -> tuple[float, float] | None:
    """A record's latitude and longitude."""
    lat = _number(record.get("lat", record.get("latitude")))
    lon = _number(record.get("lon", record.get("longitude")))
    return (lat, lon) if lat is not None and lon is not None else None


def _trim(text: str) -> str:
    """A text without the blank lines it begins and ends with."""
    return re.sub(r"\A(?:[ \t]*\r?\n)+", "", text).rstrip()


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count:,} {one if count == 1 else many or one + 's'}"


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------


def _depth(line: str) -> tuple[int, str]:
    """How many quotes a line stands in, and what it says inside them."""
    m = _QUOTE.match(line)
    return (m[0].count(">"), line[m.end() :]) if m is not None else (0, line)


def _unquote(line: str, depth: int) -> str:
    """A line without its first ``depth`` quote marks."""
    at = 0
    for _ in range(min(depth, _depth(line)[0])):
        at = line.index(">", at) + 1
    return line[at:].removeprefix(" ") if at else line


def _split_secrets(text: str) -> tuple[str, list[str]]:
    """A text without its ``> [!secret]`` blocks, and what each of them says."""
    if "[!" not in text:
        return text, []
    lines = text.split("\n")
    kept: list[str] = []
    found: list[str] = []
    i = 0
    while i < len(lines):
        depth, inside = _depth(lines[i])
        mark = _SECRET.match(inside) if depth else None
        if mark is None:
            kept.append(lines[i])
            i += 1
            continue
        block = [inside[mark.end() :]]
        runs_on = True
        i += 1
        while i < len(lines):
            here, said = _depth(lines[i])
            if here >= depth:
                block.append(_unquote(lines[i], depth))
                runs_on = bool(said.strip())
            elif runs_on and said.strip() and not _NEW_BLOCK.match(said):
                block.append(said)  # a line that runs on from the block's last one is the block's
            else:
                break
            i += 1
        found.append(_trim("\n".join(block)))
        blank_after = i < len(lines) and not _depth(lines[i])[1].strip()
        if blank_after and (not kept or not _depth(kept[-1])[1].strip()):
            i += 1  # the block's own blank line goes with it
    return _trim("\n".join(kept)), found


_TO_LINE_END = re.compile(r"[ \t]*\r?(?=\n|\Z)")
_TABS = re.compile(r"[ \t]*")


def _only_fields(text: str, fields: Mapping[str, str]) -> bool:
    """Whether a text holds nothing but lines the import wrote, each ``**key:** value`` of one of the ``fields``. Each
    line is asked for the one key it names, so a page of many lines with many fields is read once."""
    at = 0
    while at < len(text):
        end = text.find("\n", at)
        end = len(text) if end < 0 else end
        if text[at:end].strip():
            stop = text.find(":**", at + 2, end) if text.startswith("**", at) else -1
            value = fields.get(text[at + 2 : stop]) if stop >= 0 else None
            if value is None:
                return False
            said = _TABS.match(text, stop + 3)
            start = said.end() if said is not None else stop + 3
            last = _TO_LINE_END.match(text, start + len(value)) if text.startswith(value, start) else None
            if last is None:
                return False
            end = last.end()
        at = end + 1
    return True


def _holds_secret(value: Any) -> bool:
    """Whether a value that is no text holds a secret anywhere inside."""
    if isinstance(value, str):
        return bool(_split_secrets(value)[1])
    if isinstance(value, dict):
        return _marked(value) or any(
            (str(k).casefold() in _SECRET_FIELDS and not _empty(v) and v is not False) or _holds_secret(v)
            for k, v in value.items()
        )
    return isinstance(value, list) and any(_holds_secret(v) for v in value)


def _title(text: str) -> tuple[str, str]:
    """The title line a page opens with ('' when it has none), and the rest. Front matter before it stays."""
    head = ""
    m = re.match(r"\s*---[ \t]*\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", text, re.DOTALL)
    if m is not None:
        head, text = m[0], text[m.end() :]
    m = re.match(r"\s*#[ \t]++([^\r\n]*\S)[ \t]*(?:\r?\n|\Z)", text)
    if m is None:
        return "", _trim(head + text)
    return m[1].strip(), _trim(head + text[m.end() :])


def _front_matter(text: str) -> tuple[dict[str, Any], str]:
    """A page's front matter, ``key: value`` a line (a list as ``- item`` lines or in brackets), and its text."""
    m = re.match(r"\s*---[ \t]*\r?\n(?:(.*?)\r?\n)?---[ \t]*(?:\r?\n|\Z)", text, re.DOTALL)
    if m is None:
        return {}, text
    out: dict[str, Any] = {}
    key = ""
    more: list[str] = []  # the lines that go on with the last key's text

    def end() -> None:
        if more:
            out[key] = "\n".join((out[key], *more)).strip()
            more.clear()

    for line in (m[1] or "").splitlines():
        pair = re.match(r"([^\s:#-][^:]*):(?:[ \t]+(.*))?$", line)
        item = re.match(r"[ \t]*-[ \t]+(.*)$", line)
        if pair is not None:
            end()
            key = pair[1].strip()
            said = (pair[2] or "").strip()
            row = said.startswith("[") and said.endswith("]") and not said.startswith("[[")
            out[key] = [_scalar(v) for v in said[1:-1].split(",") if v.strip()] if row else _scalar(said)
        elif item is not None and key:
            more.clear()
            if not isinstance(out[key], list):
                out[key] = []
            out[key].append(_scalar(item[1]))
        elif line.strip() and key and isinstance(out[key], str):
            more.append(line.strip())
    end()
    return out, text[m.end() :]


def _scalar(text: str) -> str:
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if len(text) > 1 and text[0] == text[-1] == '"':
        try:
            return str(_outside_json.loads(text))
        except ValueError:
            return text[1:-1]
    return text


def _targets(text: str) -> list[str]:
    """What the wiki links in a text name: ``Name``, ``folder/Name|shown`` and ``Name#part`` each as ``Name``'s
    whole path, in order."""
    return [m[1].split("|")[0].rstrip("\\").split("#")[0].strip() for m in _WIKI.finditer(text)]


# ---------------------------------------------------------------------------
# The backup
# ---------------------------------------------------------------------------


class _Backup:
    """The zip: its directory, and one member at a time."""

    def __init__(self, path: Path, unread: list[tuple[str, str]]) -> None:
        self.unread = unread
        if not path.exists():
            raise FileNotFoundError(f"{path}: no such file")
        try:
            self.zip = zipfile.ZipFile(path)
            self.unpacked = Unpacked(path, path.stat().st_size)
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
            raise ValueError(f"{path}: not a CartoVox backup (not a zip file that can be opened)") from None
        try:
            self._check(path)
        except BaseException:
            self.zip.close()
            raise

    def _check(self, path: Path) -> None:
        for info in self.zip.infolist():
            for name in (info.filename, info.orig_filename):
                parts = re.split(r"[/\\]", name)
                if ".." in parts or parts[0] == "" or re.match(r"[A-Za-z]:", name):
                    raise ValueError(f"{path}: refused, a member's path leads out of the backup ({name!r})")
            if info.file_size > MAX_MEMBER_BYTES:
                raise ValueError(
                    f"{path}: refused, a member unpacks to more than {MAX_MEMBER_BYTES // 1_000_000} MB"
                    f" ({info.filename!r})"
                )
        self.names = [i.filename for i in self.zip.infolist() if not i.is_dir()]
        self._have = frozenset(self.names)
        head = self.json("atlas-project.json", {})
        if not isinstance(head, dict) or head.get("format") != _FORMAT:
            raise ValueError(f"{path}: not a CartoVox backup (use Export, Complete project backup in CartoVox)")
        version = head.get("schema_version")
        if isinstance(version, bool) or version != _SCHEMA_VERSION:
            raise ValueError(
                f"{path}: a CartoVox backup of version {version!r}, and this import reads version {_SCHEMA_VERSION}"
            )
        self.head: dict[str, Any] = head
        self.world = self.json("project/world.json", None)
        if not isinstance(self.world, dict):
            raise ValueError(f"{path}: a CartoVox backup with no world in it that can be read (project/world.json)")

    def text(self, name: str) -> str | None:
        """A member's text; None when it is missing (no word) or cannot be read (named)."""
        if name not in self._have:
            return None
        try:
            return self.unpacked.entry(self.zip, self.zip.getinfo(name))().decode("utf-8-sig")
        except TooLarge:
            raise
        except (zipfile.BadZipFile, ValueError) as e:
            why = "not text" if isinstance(e, UnicodeDecodeError) else "damaged or locked"
            self.unread.append((name, why))
            return None

    def json(self, name: str, missing: Any) -> Any:
        text = self.text(name)
        if text is None:
            return missing
        try:
            value = _outside_json.loads(text)
            if _HALF.search(text):  # half a character, which no file can hold
                value = _outside_json.loads(json.dumps(value, ensure_ascii=False).encode("utf-8", "replace").decode())
            return value
        except ValueError:
            self.unread.append((name, "not the JSON it should be"))
            return missing

    def object(self, name: str) -> dict[str, Any]:
        """A member that is a JSON object; one that is something else is named as one that cannot be read."""
        value = self.json(name, {})
        if not isinstance(value, dict):
            self.unread.append((name, "not in the shape this import knows"))
            return {}
        return _dict(value)


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


@dataclass
class ImportReport:
    """What the import did. ``render()`` says it in prose."""

    source: Path
    world: dict[str, Any]
    #: element type -> how many
    counts: dict[str, int] = field(default_factory=dict)
    #: (what it is, its name, its element type): each visible thing the person wrote
    wrote: list[tuple[str, str, str]] = field(default_factory=list)
    #: (name, what the person did to it): the program's things written over
    changed: list[tuple[str, str]] = field(default_factory=list)
    #: (kind, name, element type): the program's things that came along because the person's words name them
    brought: list[tuple[str, str, str]] = field(default_factory=list)
    #: the name of each visible Relation made from what the person wrote
    tied: list[str] = field(default_factory=list)
    #: (the words for several of a kind, how many stayed behind, how many there are; 0 for a kind no words can name)
    left: list[tuple[str, int, int]] = field(default_factory=list)
    #: ``pages``, ``secrets``, ``inside``, ``relations``, ``things``, ``names`` -> how many are hidden
    hidden: dict[str, int] = field(default_factory=dict)
    #: (the name, where it stands first): a name that matches nothing
    unmatched: list[tuple[str, str]] = field(default_factory=list)
    #: (the name, where it stands first, what it could be): a name that matches more than one thing
    ambiguous: list[tuple[str, str, str]] = field(default_factory=list)
    #: (whose, the fields): fields kept under their own names in ``x_cartovox_fields``
    kept: list[tuple[str, list[str]]] = field(default_factory=list)
    #: what a person made that did not come over, a line each
    stayed: list[str] = field(default_factory=list)
    #: (member, why): a file in the backup that could not be read
    unread: list[tuple[str, str]] = field(default_factory=list)
    #: a ``MADE_NAMES`` kind -> its elements, in declared order
    made_names: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: where the folder was written; None for a plan
    out: Path | None = None

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def render(self) -> str:
        """The report in prose, one finding a line."""
        by_type = ", ".join(f"{t} {n}" for t, n in sorted(self.counts.items()))
        lines = Said(cut=True)
        lines.append(
            f"CartoVox backup {self.source} ({self.world.get('name', '')!r}): {self.total} elements ({by_type})."
        )

        def section(head: str, rows: Iterable[str]) -> None:
            said = Said((f"  - {row}" for row in rows), cut=True)
            if said:
                lines.append(head.format(len(said)))
                lines.extend(said)

        section("What you wrote, and what each became ({}):", (f"{w}, {n!r}: {t}" for w, n, t in self.wrote))
        section("What you changed on something CartoVox made ({}):", (f"{n!r}: {what}" for n, what in self.changed))
        section("Ties made from what you wrote, each a Relation ({}):", self.tied)
        section(
            "Made by CartoVox and named in your words, so brought along with a name and no text ({}):",
            (f"{w}, {n!r}: {t}" for w, n, t in self.brought),
        )
        section(
            "Made by CartoVox and left behind, as nothing you wrote names it:",
            (f"{what}: {n:,}" + (f" of {of:,}" if of else "") for what, n, of in self.left if n),
        )
        hidden = {
            "pages": ("thing you marked as hidden", "things you marked as hidden"),
            "secrets": ("secret taken out of a visible text", "secrets taken out of visible texts"),
            "relations": ("tie to something hidden", "ties to something hidden or marked so"),
            "things": (
                "thing of CartoVox's that only hidden words name",
                "things of CartoVox's that only hidden words name",
            ),
            "inside": ("secret left in place on a hidden page", "secrets left in place on hidden pages"),
            "names": ("name in a hidden text that made no link", "names in hidden texts that made no link"),
        }
        section(
            "Hidden, and marked so in the folder (hidden: true); not named here:",
            (_n(self.hidden[k], one, many) for k, (one, many) in hidden.items() if self.hidden.get(k)),
        )
        section(
            "Names that match nothing this import reads, left as you wrote them ({}):",
            (f"{n!r}, first in {where}" for n, where in self.unmatched),
        )
        section(
            "Names that match more than one thing, so no link was made ({}):",
            (f"{n!r}, first in {where}: {what}" for n, where, what in self.ambiguous),
        )
        section(
            "Fields kept under their own names (x_cartovox_fields), as the type has no field for them or the words"
            " say more than a link ({}):",
            (f"{who!r}: {', '.join(keys)}" for who, keys in self.kept),
        )
        section("Not brought over; your backup still holds it ({}):", self.stayed)
        section("Files in the backup that could not be read ({}):", (f"{n}: {why}" for n, why in self.unread))
        lines += _lines(MADE_NAMES, self.made_names)
        section("Notes ({}):", self.notes)
        lines.append(f"Wrote {self.out}." if self.out is not None else "Plan only: nothing written.")
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# The import
# ---------------------------------------------------------------------------


@dataclass(eq=False)
class _Item:
    """One element being built: a person's, or one of the program's, which is written only when it is named."""

    key: str
    etype: str
    name: str
    #: what CartoVox calls it, for the report
    word: str
    category: str
    #: the names it is found by, the one now first
    names: list[str] = field(default_factory=list)
    generated: bool = False
    hidden: bool = False
    #: for one of the program's: whether anything names it, and whether anything visible does
    named: bool = False
    seen: bool = False
    fields: dict[str, Any] = field(default_factory=dict)
    ext: dict[str, Any] = field(default_factory=dict)
    words: dict[str, Any] = field(default_factory=dict)
    mentions: list[str] = field(default_factory=list)
    point: tuple[float, float] | None = None
    secrets: list[str] = field(default_factory=list)
    #: what the person did to it, when it is the program's
    changed: list[str] = field(default_factory=list)

    def add(self, fname: str, eid: str) -> None:
        """An id into one of its lists of links, once."""
        here: list[str] = self.fields.setdefault(fname, [])
        if eid not in here:
            here.append(eid)


@dataclass
class _Page:
    """What is read of a person's page before anything is linked."""

    item: _Item
    text: str
    fields: dict[str, Any]
    #: an import's own record of the page
    source: dict[str, Any] | None = None
    scope: Any = None
    parent: str = ""


class _Importer:
    def __init__(self, backup: _Backup, report: ImportReport, said: Callable[[str], str]) -> None:
        self.zip = backup
        #: a text made of the backup's names, counted with the notes (``Said.take``)
        self.said = said
        self.report = report
        self.lore = backup.object("project/lore_overrides.json")
        self.items: list[_Item] = []
        self.pages: list[_Page] = []
        self.relations: dict[str, dict[str, Any]] = {}
        self.narratives: list[dict[str, Any]] = []
        #: an id as CartoVox writes it -> what it names
        self.refs: dict[str, _Item] = {}
        self.by_name: dict[str, list[_Item]] = {}
        self.by_bare_name: dict[str, list[_Item]] = {}
        self._named: dict[str, str] = {}
        self._unmatched: set[str] = set()
        self._ambiguous: set[str] = set()
        self._naming_hidden: set[str] = set()
        self._keys: set[str] = set()
        self._numbers: dict[str, int] = {}
        self.hex = self._world_hex()
        self.world_name = _word(backup.world.get("name")) or _word(backup.head.get("project_name")) or self.hex

    def _world_hex(self) -> str:
        """The world's eight hex digits, which survive a rename."""
        ids = [self.zip.world.get("id"), self.zip.head.get("source_world_id")]
        for value in ids:
            m = _HEX.search(_word(value).lower())
            if m is not None:
                return m[1]
        whole = next((w for w in map(_word, ids) if w), "")
        if not whole:
            raise ValueError(f"{self.report.source}: a CartoVox backup whose world has no id")
        self.report.notes.append("the world's id does not end in eight hex digits, so ids are made from all of it")
        return whole

    def _id(self, key: str) -> str:
        return str(uuid.uuid5(CARTOVOX_NAMESPACE, f"cartovox:{self.hex}:{key}"))

    def _hide(self, what: str, n: int = 1) -> None:
        self.report.hidden[what] = self.report.hidden.get(what, 0) + n

    def _where(self, item: _Item) -> str:
        return f"{item.name!r}"

    # -- the program's things ----------------------------------------------------------------------------

    def things(self) -> None:
        """Every thing of the program's that a person's words can name, its name and its place and no more."""
        summary = self.zip.object("project/world_summary.json")
        names = _dict(summary.get("names"))
        lore = self.zip.object("project/world_lore.json")
        provinces = self.zip.object("project/provinces.json")
        first = self.zip.object("project/world_names.generated.json")
        choices = _dict(self.zip.object("project/name_choices.json").get("entities"))
        renames: dict[tuple[str, str], str] = {}
        for word, row in _dict(self.lore.get("renames")).items():
            for key, now in _dict(row).items():
                renames[_KIND_OF.get(word, word), key] = _word(now)
        used: set[tuple[str, str]] = set()

        def thing(
            kind: str, key: str, name: str, also: Iterable[str] = (), point: tuple[float, float] | None = None
        ) -> None:
            """One thing. ``key`` is its id in renames and ties, ``also`` its other ids."""
            keys = [key, *also]
            old: list[str] = []
            for k in keys:
                for word in _KINDS[kind][3]:
                    was = _dict(choices.get(f"{word}:{k}")).get("replaced")
                    old += _list(was) if isinstance(was, list) else [w for w in [_word(was)] if w]
            now = next((renames[kind, k] for k in keys if renames.get((kind, k))), "")
            used.update((kind, k) for k in keys)
            category, word, _, spellings = _KINDS[kind]
            etype, supertype = CATEGORY_TYPES[category]
            source = f"{kind}:{key}"
            born = _word(_dict(first.get(kind)).get(key)) or (old[0] if old else name)
            item = _Item(
                f"{source}:{born}" if kind in ("cities", "realms") else source,
                etype,
                now or name,
                word,
                category,
                generated=True,
                point=point,
            )
            if not item.name:
                return
            if now and born and _fold(now) != _fold(born):
                old.append(born)
            item.names = list(dict.fromkeys([item.name, *old]))
            if supertype:
                item.fields["supertype"] = supertype
            item.ext[f"{EXT_PREFIX}id"] = source
            for k in keys:
                for spelling in spellings:
                    self.refs.setdefault(f"{spelling}:{k}", item)
                if "_" in k:
                    self.refs.setdefault(k, item)
            if now:
                item.changed.append(f"renamed from {old[0]!r}" if old else "renamed")
                self._touch(item, False)
            self.items.append(item)

        lists = (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))
        points = {
            f"{letter}{n}": _point(_dict(row))
            for letter, where in lists
            for n, row in enumerate(summary[where] if isinstance(summary.get(where), list) else [], 1)
        }
        for key, name in _dict(names.get("cities")).items():
            thing("cities", key, _word(name), (), points.get(key))
        self._two_ids("realms", "realm", names.get("realms"), lore.get("realms"), thing, _bridge(provinces, lore))
        self._two_ids("cultures", "culture", names.get("cultures"), lore.get("cultures"), thing, {})
        for row in _records(lore.get("religions")):
            thing("religions", _word(row.get("id")), _word(row.get("name")))
        self._two_ids("powers", "poi", names.get("powers"), lore.get("places_of_power"), thing, {})
        rows = {_word(r.get("id")): r for r in _records(provinces.get("provinces"))}
        for r in _records(lore.get("provinces")):  # the names as shown, a person's edits applied
            rows[_word(r.get("id"))] = rows.get(_word(r.get("id")), {}) | r
        for key, row in rows.items():
            if key:
                thing("provinces", key, _word(row.get("name")), (), _point(_dict(row.get("label"))))
        spoken: dict[str, list[str]] = {}
        for hearth, key in _dict(names.get("languages")).items():
            spoken.setdefault(_word(key), []).append(hearth)
        for key, row in _dict(names.get("tongues")).items():
            thing("tongues", key, _word(_dict(row).get("label")) or key, spoken.get(key, ()))
        for (kind, key), now in renames.items():
            if now and (kind, key) not in used:
                self.report.stayed.append(
                    f"the name {now!r} you gave to {kind}:{key}, which this import has no type for"
                )
        self._leftovers(lore)

    def _two_ids(
        self,
        kind: str,
        word: str,
        names: Any,
        lore: Any,
        thing: Callable[..., None],
        bridge: Mapping[str, str],
    ) -> None:
        """A kind with one id in the names (``C1``) and another in the lore (``realm_1``)."""
        rows = {_word(r.get("id")): r for r in _records(lore)}
        letter = "P" if kind == "powers" else "C"
        other: dict[str, list[str]] = {}
        for lid in dict.fromkeys([*rows, *bridge]):
            m = re.fullmatch(rf"{word}_([0-9]+)", lid)
            other.setdefault(bridge.get(lid) or (f"{letter}{m[1]}" if m is not None else lid), []).append(lid)
        for key in dict.fromkeys([*_dict(names), *other]):
            row = next((rows[lid] for lid in other.get(key, ()) if lid in rows), {})
            lids = [lid for lid in other.get(key, ()) if lid != key]
            if not lids and re.fullmatch(rf"{letter}[0-9]+", key):
                lids = [f"{word}_{key[1:]}"]
            thing(kind, key, _word(_dict(names).get(key)) or _word(row.get("name")), lids, _point(row))

    def _leftovers(self, lore: Mapping[str, Any]) -> None:
        """What else the program made, counted: none of it can be named, so all of it stays."""
        self._others = [
            (what, len(rows) if isinstance(rows, list) else 0)
            for what, rows in (
                ("story ideas", lore.get("story_hooks")),
                ("questions to the author", lore.get("author_questions")),
                ("army and guard units", lore.get("regiments")),
                ("markets", lore.get("markets")),
                ("trade routes", _dict(lore.get("trade")).get("routes")),
            )
        ]

    # -- the person's things -----------------------------------------------------------------------------

    def _item(self, key: str, category: str, name: str, word: str, refs: Iterable[str], *, hidden: bool) -> _Item:
        etype, supertype = CATEGORY_TYPES.get(category, CATEGORY_TYPES["note"])
        base = key
        while key in self._keys:  # two records of one id: both come, and neither writes over the other
            self._numbers[base] = self._numbers.get(base, 1) + 1  # from where the last search ended
            key = f"{base}:{self._numbers[base]}"
        self._keys.add(key)
        item = _Item(key, etype, name, word, category, names=[name], hidden=hidden, named=True)
        if supertype:
            item.fields["supertype"] = supertype
        for ref in refs:
            if ref:
                self.refs.setdefault(ref, item)
        self.items.append(item)
        return item

    def entries(self) -> None:
        """The person's own entries, by slug."""
        notes, metas = _dict(self.lore.get("notes")), _dict(self.lore.get("note_meta"))
        for slug in dict.fromkeys([*notes, *metas]):
            meta = _dict(metas.get(slug))
            text = notes.get(slug)
            if isinstance(text, dict):
                meta = _dict(text) | meta
                text = text.get("text", text.get("markdown"))
            title, body = _title(text if isinstance(text, str) else "")
            said = _word(meta.get("category")).casefold().replace(" ", "_")
            category = said or ("magic" if "magic_system" in meta else "note")
            name = title or _word(meta.get("title")) or slug
            fields = _dict(meta.get("fields"))
            item = self._item(
                f"note:{slug}",
                category,
                name,
                f"entry ({said.replace('_', ' ') or 'note'})",
                (f"lore:note:{slug}", f"note:{slug}", f"notes:{slug}"),
                hidden=_marked(meta) or _marked(fields),
            )
            item.ext[f"{EXT_PREFIX}id"] = f"lore:note:{slug}"
            self._category(item, said)
            if not title and not item.hidden:
                self.report.notes.append(f"an entry opens with no title line, so it is named {name!r}")
            self._common(item, meta)
            rest = {k: v for k, v in _unmarked(meta).items() if k not in _META_READ}
            self.pages.append(
                _Page(item, body, fields | rest, scope=meta.get("scope"), parent=_word(meta.get("parent")))
            )

    def _category(self, item: _Item, said: str) -> None:
        if said:
            item.ext[f"{EXT_PREFIX}category"] = said
        if said and said not in CATEGORY_TYPES:
            item.fields["subtype"] = said
            if not item.hidden:
                self.report.notes.append(f"{item.name!r}: the category {said!r} is not known here, so it is a note")

    def _common(self, item: _Item, record: Mapping[str, Any]) -> None:
        """A page's aliases and tags."""
        aliases = _list(record.get("aliases"))
        if aliases:
            item.names += aliases
            item.ext[f"{EXT_PREFIX}aliases"] = aliases
        tags = _list(record.get("tags"))
        if tags:
            item.ext[f"{EXT_PREFIX}tags"] = tags

    def characters(self) -> None:
        """Character pages: front matter, then text under the program's own headings."""
        top = "project/codex/characters/"
        for name in self.zip.names:
            stem = name.removeprefix(top)
            if not name.startswith(top) or not stem.endswith(".md"):
                continue
            text = self.zip.text(name)
            if text is None:
                continue
            stem = stem.removesuffix(".md")
            front, body = _front_matter(text)
            title, body = _title(body)
            lines = body.split("\n")
            for own in (_CHARACTER_PLACEHOLDER, *_CHARACTER_HEADINGS):
                at = next((i for i, line in enumerate(lines) if own in (line.strip(), _digest(line.strip()))), None)
                if at is not None:
                    _cut(lines, at)
            item = self._item(
                f"character:{stem}",
                "character",
                _word(front.get("name")) or title or stem,
                "character page",
                (f"characters:{stem}", f"character:{stem}", f"characters/{stem}", f"characters/{stem}.md"),
                hidden=_marked(front),
            )
            item.ext[f"{EXT_PREFIX}id"] = f"characters/{stem}"
            self._common(item, front)
            read = {"name", "aliases", "tags"}
            fields = {k: v for k, v in _unmarked(front).items() if k.strip().casefold() not in read}
            self.pages.append(_Page(item, _trim("\n".join(lines)), fields))

    def imports(self) -> None:
        """Pages brought in from somewhere else, and the relationships drawn between them."""
        top = "project/codex/Imported lore/"
        batches: dict[str, set[str]] = {}
        for name in self.zip.names:
            batch, slash, rest = name.removeprefix(top).partition("/")
            if name.startswith(top) and slash:
                batches.setdefault(batch, set()).add(rest)
        self.links: list[tuple[str, dict[str, Any]]] = []
        for batch, files in batches.items():
            base = f"{top}{batch}/"
            record = self.zip.object(f"{base}.import/report.json")
            types = _dict(record.get("conversion"))
            for page in _records(record.get("pages")):
                file, pid = _word(page.get("file")), _word(page.get("id"))
                if file in files and pid:
                    files.discard(file)
                    self._imported(batch, base + file, pid, page, _word(_dict(types.get(pid)).get("type")))
            for file in sorted(f for f in files if f.endswith(".md") and not f.startswith(".import/")):
                self._imported(batch, base + file, file.removesuffix(".md"), {"file": file}, "")
            if ".import/records.json" in files:
                self.report.stayed.append(f"changes made to imported records after the import ({batch})")
            for link in _records(self.zip.object(f"{base}.import/relationships.json").get("links")):
                self.links.append((batch, link))

    def _imported(self, batch: str, member: str, pid: str, page: dict[str, Any], converted: str) -> None:
        text = self.zip.text(member)
        if text is None:
            return
        title, body = _title(text)
        kind = _word(page.get("kind"))
        said = (_word(page.get("entity_type")) or converted or kind).casefold().replace(" ", "_")
        front = _front_matter(text)[0]
        fields = _dict(page.get("fields"))
        ref = f"lore:{batch}:{pid}"
        name = title or _word(page.get("title")) or Path(member).stem
        item = self._item(
            f"page:{batch}:{pid}",
            said or "note",
            name,
            f"imported page ({said.replace('_', ' ') or 'note'})",
            (ref, f"{batch}:{pid}"),
            hidden=_marked(page) or _marked(front) or _marked(fields),
        )
        item.ext[f"{EXT_PREFIX}id"] = ref
        self._category(item, said)
        if kind and kind.casefold().replace(" ", "_") != said:
            item.ext[f"{EXT_PREFIX}kind"] = kind
        self._common(item, page)
        item.point = _point(_dict(page.get("import_point")))
        self.pages.append(_Page(item, body, fields, source=page))

    def chronicle(self) -> None:
        """The person's dated events. One event of theirs keeps the program's whole draft in the file, so the
        status decides, and nothing but ``author_canon`` is theirs."""
        drafts = 0
        own_eras = 0
        for era in _records(self.zip.object("project/historical_map.json").get("eras")):
            own_eras += not _word(era.get("id")).startswith("era_lore_")
            for event in _records(era.get("events")):
                if event.get("canon_status") == "author_canon":
                    self._event(event, f"event:{_word(event.get('id')) or _word(event.get('title'))}")
                else:
                    drafts += 1
        self._others.append(("events in the Chronicle's draft", drafts))
        if own_eras:
            self.report.stayed.append(
                f"{_n(own_eras, 'era')} of the Chronicle that may be your own: the backup does not say who wrote an era"
            )
        for n, event in enumerate(_records(_dict(self.lore.get("timeline")).get("append")), 1):
            if _authored(event) and _word(event.get("title", event.get("name", event.get("event")))):
                self._event(event, f"timeline:{_word(event.get('id')) or n}")
            else:
                self.report.stayed.append("an event added to the timeline that has no title or is not marked as yours")
        for n, hook in enumerate(_records(_dict(self.lore.get("story_hooks")).get("append")), 1):
            title = _word(hook.get("title", hook.get("name")))
            if not _authored(hook) or not title:
                self.report.stayed.append("a story idea that has no title or is not marked as yours")
                continue
            ref = _word(hook.get("id")) or str(n)
            item = self._item(
                f"story:{ref}", "note", title, "story idea", (f"story_hooks:{ref}",), hidden=_marked(hook)
            )
            item.ext[f"{EXT_PREFIX}id"] = f"story_hooks:{ref}"
            text = next((hook[k] for k in ("synopsis", "description", "text") if isinstance(hook.get(k), str)), "")
            skip = {"id", "title", "name", "synopsis", "description", "text", "canon_status", "field_status"}
            self._common(item, hook)
            self.pages.append(_Page(item, text, _own(hook, {*skip, "tags", "aliases"})))

    def _event(self, event: dict[str, Any], key: str) -> None:
        name = _word(event.get("title", event.get("name", event.get("event")))) or key
        ref = _word(event.get("id"))
        item = self._item(
            key,
            "event",
            name,
            "dated event",
            (ref, f"events:{ref}", f"timeline:{ref}") if ref else (),
            hidden=_marked(event),
        )
        item.category = "dated event"
        item.ext[f"{EXT_PREFIX}id"] = ref or key
        if _word(event.get("type")):
            item.fields["supertype"] = _word(event.get("type"))
        fields = {k: event[k] for k in _EVENT_WORDS if not _empty(event.get(k)) and event[k] is not False}
        start, end = _whole(event.get("year")), _whole(event.get("end_year"))
        if start is not None:
            item.fields["start_date"] = start
            fields.pop("year", None)
        if end is not None and (start is None or end > start):
            item.fields["end_date"] = end - 1  # CartoVox's end_year is the first year after
            fields.pop("end_year", None)
        result = event.get("result")
        if isinstance(result, str) and result.strip() and not _split_secrets(result)[1]:
            item.fields["consequences"] = _trim(result)
            fields.pop("result", None)
        spot = _dict(event.get("geometry"))
        at = spot.get("coordinates")
        if _word(spot.get("type")).casefold() == "point" and isinstance(at, list) and len(at) >= 2:
            item.point = _point({"lon": at[0], "lat": at[1]})
        text = event.get("description")
        self._common(item, event)
        self.pages.append(_Page(item, text if isinstance(text, str) else "", fields))

    def pins(self) -> None:
        """Story pins that are on."""
        overrides = self.zip.object("project/overrides.json")
        off = 0
        for poi in _records(overrides.get("custom_pois")):
            if poi.get("enabled") is not True:
                off += 1
                continue
            ref = _word(poi.get("id")) or _word(poi.get("name"))
            name = _word(poi.get("name")) or ref or "Story pin"
            refs = (ref, f"custom_pois:{ref}", f"pois:{ref}", f"pins:{ref}")
            item = self._item(f"poi:{ref}", "place_of_power", name, "story pin", refs, hidden=_marked(poi))
            item.ext[f"{EXT_PREFIX}id"] = ref
            if _word(poi.get("kind")):
                item.fields["subtype"] = _word(poi.get("kind"))
            item.point = _point(poi)
            text = poi.get("description")
            self._common(item, poi)
            words = _own(poi, _PIN_READ)
            if poi.get("magical") is False:
                words.pop("magical", None)
            self.pages.append(_Page(item, text if isinstance(text, str) else "", words))
        if off:
            self.report.stayed.append(f"{_n(off, 'story pin')} switched off")
        for key, what in (
            ("region_briefs", "region brief"),
            ("elevation_nudges", "change to the ground"),
            ("feature_removals", "removed map feature"),
        ):
            rows = overrides.get(key)
            if isinstance(rows, list | dict) and rows:
                self.report.stayed.append(_n(len(rows), what))

    def overrides(self) -> None:
        """Fields of the program's things that the person wrote over."""
        for word, kind in _KIND_OF.items():
            rows = _dict(self.lore.get(word))
            if kind == "provinces":
                rows = _dict(rows.get("edits"))
            for key, row in rows.items():
                values = {k: v for k, v in _dict(row).items() if not _empty(v)}
                status = _dict(values.pop("field_status", None))
                values = {k: v for k, v in values.items() if status.get(k, "author") == "author"}
                if not values:
                    continue
                item = self.refs.get(f"{word}:{key}")
                if item is None:
                    self.report.stayed.append(f"what you wrote on {word}:{key}, which the backup does not name")
                    continue
                if not _authored(values):
                    self.report.stayed.append(f"what stands on {word}:{key}, as it is not marked as yours")
                    continue
                values.pop("canon_status", None)
                name = _word(values.pop("name", None))
                if name and name != item.name:
                    item.changed.append(f"renamed from {item.name!r}")
                    item.names.insert(0, name)
                    item.name = name
                item.hidden = item.hidden or _marked(values)
                values = _unmarked(values)
                if not item.hidden:
                    self._touch(item, False)
                item.named = True
                self._common(item, values)
                prose = "\n\n".join(_trim(values.pop(k)) for k in _PROSE if isinstance(values.get(k), str))
                said = [k.replace("_", " ") for k in _dict(row) if not _empty(_dict(row)[k]) and k in values]
                if prose:
                    said.append("its text")
                if said and not _holds_secret(values):
                    item.changed.append(f"you wrote {', '.join(said)}")
                elif said:
                    item.changed.append("you wrote on it")
                values = {k: v for k, v in values.items() if k not in ("tags", "aliases")}
                self.pages.append(_Page(item, prose, values))
        self._unread_lore()

    def _unread_lore(self) -> None:
        """What a person may have set in the lore that this door has no type for, counted and named."""
        for key, value in self.lore.items():
            if key in _LORE_READ or key in _KIND_OF:
                continue
            what = _LORE_WORDS.get(key, f"{key.replace('_', ' ')} you set")
            parts = _dict(value).values() if key in _LORE_NESTED else [value]
            n = sum(len(p) for p in parts if isinstance(p, dict | list))
            if n:
                self.report.stayed.append(f"{what} ({n})")
        eras = _dict(_dict(self.lore.get("timeline")).get("eras"))
        if eras:
            self.report.stayed.append(f"changes to the timeline's eras ({len(eras)})")
        vassals = _dict(self.lore.get("diplomacy")).get("vassals")
        if isinstance(vassals, dict | list) and vassals:
            self.report.stayed.append(f"vassals you set ({len(vassals)})")

    # -- names -------------------------------------------------------------------------------------------

    def index(self) -> None:
        for item in self.items:
            for name in item.names:
                full = _fold(name)
                for table, key in ((self.by_name, full), (self.by_bare_name, _THE.sub("", full, count=1))):
                    if not key:
                        continue
                    row = table.setdefault(key, [])
                    if not row or row[-1] is not item:  # an item's names come one after the other
                        row.append(item)

    def _find(self, name: str) -> list[_Item]:
        """What a name names: as written, and only when that finds nothing, a leading "The" left out."""
        full = _fold(name)
        return self.by_name.get(full) or self.by_bare_name.get(_THE.sub("", full, count=1)) or []

    @staticmethod
    def _meant(hits: list[_Item], item: _Item | None, hidden: bool, types: tuple[str, ...] = ()) -> list[_Item]:
        """What a name means in one place when several things have it. In turn, as long as more than one is left:
        never the page it stands on, only a type the field takes, from a visible text nothing hidden, and the person's
        own page before a thing of the program's. More than one left makes no link."""
        rules: tuple[Callable[[_Item], bool], ...] = (
            lambda h: h is not item,
            lambda h: not types or h.etype in types,
            lambda h: hidden or not h.hidden,
            lambda h: not h.generated,
        )
        for fits in rules:
            if len(hits) > 1:
                hits = [h for h in hits if fits(h)] or hits
        return hits

    def _find_link(self, target: str) -> list[_Item]:
        """What a wiki link names; ``folder/Name`` is ``Name`` when nothing has the whole for a name."""
        return self._find(target) or (self._find(target.rsplit("/", 1)[-1]) if "/" in target else [])

    def _ref(self, ref: str, name: str = "") -> _Item | None:
        """What an id names; failing that, the one thing with the name beside it."""
        hit = self.refs.get(ref)
        if hit is None and (name or ref):
            hits = self._meant(self._find(name or ref), None, False)
            hit = hits[0] if len(hits) == 1 else None
        return hit

    def _touch(self, item: _Item, hidden: bool) -> str:
        """The element is named, by something hidden or not: it comes along. Its id."""
        item.named = True
        item.seen = item.seen or not hidden
        return self._id(item.key)

    def _missing(self, name: str, item: _Item, hidden: bool, hits: list[_Item]) -> None:
        """A name that made no link, said once. From a hidden text it is counted and never printed."""
        full = _fold(name)
        if not full or (not hits and full == _fold(self.world_name)):
            return
        said = self._ambiguous if hits else self._unmatched
        if hidden:
            self._hide("names")
        elif full not in said:
            said.add(full)
            if hits:
                what = ", ".join(sorted("something hidden" if h.hidden else h.word for h in hits))
                self.report.ambiguous.append((name.strip(), self._where(item), what))
            else:
                self.report.unmatched.append((name.strip(), self._where(item)))

    def _mention(self, item: _Item, into: list[str], hits: list[_Item], hidden: bool) -> None:
        for hit in hits:
            if hit is not item:
                eid = self._touch(hit, hidden)
                if eid not in into:
                    into.append(eid)
                if hit.hidden and not hidden:
                    self._naming_hidden.add(item.name)

    def _links(self, item: _Item, text: str, into: list[str], hidden: bool) -> None:
        """What the wiki links in a text name, into a list of mentions."""
        for target in _targets(text):
            hits = self._meant(self._find_link(target), item, hidden)
            if len(hits) == 1:
                self._mention(item, into, hits, hidden)
            else:
                self._missing(target, item, hidden, hits)

    def _names(self, value: str) -> list[tuple[str, list[_Item]]]:
        """The names a field's value holds, each with what it names. The whole value first; then its parts, between
        commas, semicolons, line ends, and an "and" where that finds something."""
        links = frozenset(_targets(value))
        plain = _WIKI.sub(lambda m: m[1].split("|")[0].rstrip("\\").split("#")[0].replace(",", "\x00"), value)

        def find(name: str) -> tuple[str, list[_Item]]:
            name = name.replace("\x00", ",").strip()
            return name, self._find_link(name) if name in links else self._find(name)

        whole = find(plain)
        if whole[1]:
            return [whole]
        out: list[tuple[str, list[_Item]]] = []
        for part in re.split(r"[,;\r\n]", plain):
            part = re.sub(r"^\s*(?:and|&)\s+", "", part, flags=re.IGNORECASE)
            if not part.strip():
                continue
            said = find(part)
            if not said[1]:
                halves = [find(p) for p in _AND.split(part) if p.strip()]
                if len(halves) > 1 and any(hits for _, hits in halves):
                    out += halves
                    continue
            out.append(said)
        return out

    # -- pass 2: the texts, the fields, the links -----------------------------------------------------------

    def fill(self) -> None:
        for page in self.pages:
            self._page(page)
        self._ties()
        self._diplomacy()
        if self._naming_hidden:
            n = len(self._naming_hidden)
            self.report.notes.append(f"{_n(n, 'visible page')} of yours name something hidden, by its name or a link")

    def _page(self, page: _Page) -> None:
        item = page.item
        text = _trim(page.text)
        if page.source is not None:
            text = self._without_import_lines(item, text, page.source)
        fields = {k: v for k, v in page.fields.items() if not _empty(v)}
        self._scope(item, page.scope)
        self._parent(item, page.parent)
        text = self._visible(item, text)
        self._links(item, text, item.mentions, item.hidden)
        rows = _FIELDS.get(item.category, {})
        # a place's Region gives way to its Ruled by, whichever is written first
        for key in sorted(fields, key=lambda k: rows.get(k.strip().casefold(), ("",))[0] == "region"):
            self._field(item, key, fields[key], rows.get(key.strip().casefold()))
        item.words = {k: item.words[k] for k in fields if k in item.words}
        if text:
            into = "story" if item.etype == "narrative" else "description"
            before = item.fields.get(into)
            item.fields[into] = f"{before}\n\n{text}" if before else text
        self._secrets(item, item.name, item.key, item.etype, item.secrets)

    def _visible(self, item: _Item, text: str) -> str:
        """A text of a page without its secrets, which wait for a Narrative of their own. A hidden page keeps them."""
        seen, found = _split_secrets(text)
        if item.hidden:
            self._hide("inside", len(found))
            return text
        item.secrets += found
        return seen

    def _secrets(self, item: _Item, name: str, key: str, etype: str, secrets: list[str]) -> None:
        """A hidden Narrative for each secret taken out of what an element says, linked to that element."""
        eid = self._id(key)
        for n, text in enumerate(secrets, 1):
            body: dict[str, Any] = {"type": "narrative", "id": self._id(f"secret:{key}:{n}")}
            body["name"] = self.said(f"{name}: Secret") + (f" {n}" if len(secrets) > 1 else "")
            self._named[body["id"]] = "secret-block"
            body["hidden"] = True
            if text:
                body["story"] = text
            if etype != "world":  # the World is no element, and nothing links it
                if etype == "narrative":
                    body["parent_narrative"] = eid
                else:
                    body[_PLURAL[etype]] = [eid]
                body[f"{EXT_PREFIX}parent"] = eid
            mentions: list[str] = []
            self._links(item, text, mentions, True)
            if mentions:
                body[f"{EXT_PREFIX}mentions"] = mentions
            self.narratives.append(body)
            self._hide("secrets")

    def _without_import_lines(self, item: _Item, text: str, page: Mapping[str, Any]) -> str:
        """An imported page's text without the lines the import added, where they say what stands in a field."""
        lines = text.split("\n")
        kinds = {_fold(_word(page.get(k))) for k in ("kind", "entity_type")} - {""}
        aliases = [_fold(a) for a in _list(page.get("aliases"))]
        for i in range(len(lines) - 1, -1, -1):
            line = lines[i].strip()
            kind = re.fullmatch(r"\*\*Kind:\*\*\s*(.*)", line)
            also = re.fullmatch(r"\*\*Aliases:\*\*\s*(.*)", line)
            related = re.fullmatch(r"Related names:\s*((?:\[\[[^\[\]]+\]\][\s,;]*)+)", line)
            if (kind is not None and _fold(kind[1]) in kinds) or (
                also is not None and aliases and [_fold(a) for a in _list(also[1])] == aliases
            ):
                _cut(lines, i)
            elif related is not None and all(
                len(self._meant(self._find_link(t), item, item.hidden)) == 1 for t in _targets(line)
            ):
                self._links(item, line, item.mentions, item.hidden)
                _cut(lines, i)
        text = "\n".join(lines)
        head = re.search(r"^## Additional fields[ \t]*\r?$", text, re.MULTILINE)
        if head is not None:
            after = re.search(r"^(?:#{1,2} |Related names:)", text[head.end() :], re.MULTILINE)
            end = head.end() + after.start() if after is not None else len(text)
            rest = f"{text[head.end() : end]}\n"
            fields = dict.fromkeys((u for u in page.get("unknown") or [] if isinstance(u, str)), "")
            fields |= {key: _word(value) for key, value in _dict(page.get("fields")).items()}
            if _only_fields(rest, fields):
                text = _trim(text[: head.start()]) + "\n\n" + _trim(text[end:])
        return _trim(text)

    def _scope(self, item: _Item, scope: Any) -> None:
        """What an entry applies to: the type's own links to such a thing, or the ids. The whole world is no link."""
        entries = scope.get("entries") if isinstance(scope, dict) else scope
        ids: list[str] = []
        lost: list[str] = []
        for entry in entries if isinstance(entries, list) else []:
            ref = _word(entry.get("id")) if isinstance(entry, dict) else _word(entry)
            name = _word(entry.get("name")) if isinstance(entry, dict) else ""
            target = self._ref(ref, name)
            if target is None:
                if name or ref:
                    lost.append(name or ref)
                    self._missing(name or ref, item, item.hidden, [])
                continue
            if target is item:
                continue
            eid = self._touch(target, item.hidden)
            fname = _PLURAL[target.etype]
            if item.etype == "phenomenon" and target.etype == "location":
                fname = "environments"
            if FIELD_KINDS[item.etype].get(fname) == "multi_link":
                item.add(fname, eid)
            elif eid not in ids:
                ids.append(eid)
        if ids:
            item.ext[f"{EXT_PREFIX}scope"] = ids
        if lost:
            item.ext[f"{EXT_PREFIX}scope_names"] = lost

    def _parent(self, item: _Item, ref: str) -> None:
        if not ref:
            return
        target = self._ref(ref)
        if target is None or target is item:
            item.ext[f"{EXT_PREFIX}parent_ref"] = ref
            if not item.hidden:
                self.report.notes.append(f"{item.name!r}: its parent page is not in the backup")
            return
        eid = self._touch(target, item.hidden)
        own = {"location": "parent_location", "institution": "parent_institution"}.get(item.etype)
        if own is not None and target.etype == item.etype:
            item.fields[own] = eid
        else:
            item.ext[f"{EXT_PREFIX}parent"] = eid

    def _field(self, item: _Item, key: str, value: Any, row: _Row | None) -> None:
        """One field: its secret taken out, then placed by its row, or kept as written."""
        low = key.strip().casefold()
        if low == "family_links":
            return  # read with the parents and spouses
        if not item.hidden:
            if isinstance(value, str):
                secret = low in _SECRET_FIELDS
                left, found = ("", [value]) if secret else _split_secrets(value)
                if found:
                    item.secrets += [f"{key}: {s}" for s in found]
                    if not left:
                        return
                    value = left
            elif low in _SECRET_FIELDS or _holds_secret(value):
                item.secrets.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
                return
        text = (
            ", ".join(_list(value)) if isinstance(value, list) else _word(value) if not isinstance(value, bool) else ""
        )
        if row is None or not text or not self._place(item, key, text, row, value):
            item.words[key] = value
            if text:
                self._loose(item, text)

    def _loose(self, item: _Item, text: str) -> None:
        """A field that stays as words: what it names, whole or by a wiki link, comes along as a mention."""
        hits = self._meant(self._find(text), item, item.hidden)
        if len(hits) == 1:
            self._mention(item, item.mentions, hits, item.hidden)
        elif not hits:
            self._links(item, text, item.mentions, item.hidden)
        elif len(hits) > 1:
            self._missing(text, item, item.hidden, hits)

    def _place(self, item: _Item, key: str, text: str, row: _Row, value: Any) -> bool:
        """Place a value by its row. True when the field says all the value said."""
        what, fname, types = row
        if what in ("text", "line"):
            if what == "text" and item.fields.get(fname) and not (item.generated and fname == "supertype"):
                return False
            said = text if what == "text" else f"{key.strip()[:1].upper()}{key.strip()[1:]}: {text}"
            before = item.fields.get(fname) if what == "line" else None
            item.fields[fname] = f"{before}\n{said}" if before else said
            self._loose(item, text)
            return True
        if what in ("number", "years"):
            m = _YEARS.fullmatch(text) if what == "years" else None
            number = int(m[1]) if m is not None else _whole(text)
            if number is None or fname in item.fields:
                return False
            item.fields[fname] = number
            return True
        if what in ("parents", "spouses"):
            return self._kin(item, text, "parent" if what == "parents" else "spouse")
        if what == "region":
            types = ("location", "institution")
        elif what == "one" and fname in item.fields:
            return False
        hits: list[_Item] = []
        whole = True
        for name, named in self._names(text):
            found = self._meant(named, item, item.hidden, types)
            if len(found) == 1 and found[0].etype in types and found[0] is not item:
                hits += [h for h in found if h not in hits]
                continue
            whole = False
            if len(found) != 1:
                self._missing(name, item, item.hidden, found)
            else:
                self._mention(item, item.mentions, found, item.hidden)
        if not hits:
            return False
        if what in ("one", "region", "home") and len(hits) > 1:
            self._mention(item, item.mentions, hits, item.hidden)
            return False
        if what == "region":
            fname = "parent_location" if hits[0].etype == "location" else "primary_power"
            if fname in item.fields and item.fields[fname] != self._id(hits[0].key):
                if not item.hidden:
                    taken = "parent place" if fname == "parent_location" else "ruling power"
                    self.report.notes.append(f"{item.name!r} has another {taken}, so its {key} stays as words")
                self._mention(item, item.mentions, hits, item.hidden)
                return False
            what = "one"
        for hit in hits:
            self._link(item, hit, what, fname)
        return whole and self._says_no_more(text)

    @staticmethod
    def _says_no_more(text: str) -> bool:
        """Whether a value's links show the names they link: ``[[Name|other words]]`` says more."""
        return all(
            "|" not in m[1] or _fold(m[1].split("|")[1]) == _fold(m[1].split("|")[0]) for m in _WIKI.finditer(text)
        )

    def _link(self, item: _Item, hit: _Item, what: str, fname: str) -> None:
        """One link of a field, by what its row says is done with it."""
        eid = self._touch(hit, item.hidden)
        mine = self._id(item.key)
        ends = f"{item.key}:{hit.key}"
        if what == "one":
            item.fields[fname] = eid
        elif what == "many":
            item.add(fname, eid)
        elif what == "sides":
            item.add(_PLURAL[hit.etype], eid)
        elif what == "people":
            hit.add("characters", mine)
        elif what == "owner":
            hit.add("objects", mine)
        elif what == "home":
            fields = {"supertype": "Home", "actor": mine, "locations": [eid]}
            self._relation(f"home:{item.key}", "home", f"{item.name} lives at {hit.name}", fields, (item, hit))
        elif what == "seat":
            fields = {"supertype": "Home", "institutions": [mine], "locations": [eid]}
            self._relation(f"seat:{ends}", "seat", f"{item.name} is based at {hit.name}", fields, (item, hit))
        elif what == "leader":
            fields = {"supertype": "Membership", "subtype": "Leader", "actor": eid, "institutions": [mine]}
            self._relation(f"leader:{ends}", "leader", f"{hit.name} leads {item.name}", fields, (item, hit))
        else:
            fields = {"supertype": "Holy place", "institutions": [mine], "locations": [eid]}
            self._relation(f"holy:{ends}", "holy-place", f"{hit.name} is holy to {item.name}", fields, (item, hit))

    def _relation(
        self, key: str, made: str, name: str, fields: dict[str, Any], ends: Iterable[_Item], *, hidden: bool = False
    ) -> dict[str, Any]:
        """A Relation, hidden when it is marked so or when an end of it is."""
        body: dict[str, Any] = {"type": "relation", "id": self._id(key), "name": self.said(name)}
        if hidden or any(end.hidden for end in ends):
            body["hidden"] = True
        if key in self.relations:  # said on both pages: hidden when either says so
            if "hidden" in body:
                self.relations[key].setdefault("hidden", True)
            return self.relations[key]
        self._named[body["id"]] = made
        body |= fields
        self.relations[key] = body
        return body

    # -- kin ---------------------------------------------------------------------------------------------

    def _kin(self, item: _Item, text: str, kind: str) -> bool:
        """The parents or spouses a character page names that its ``family_links`` did not."""
        whole = True
        for name, named in self._names(text):
            found = self._meant(named, item, item.hidden, ("character",))
            if (kind, _fold(name)) in self._kin_said.get(item.key, set()):
                continue
            people = [h for h in found if h.etype == "character" and h is not item]
            if len(people) == 1 and len(found) == 1:
                self._kinship(item, people[0], kind, "", item.hidden)
            else:
                whole = False
                self._missing(name, item, item.hidden, found if len(found) > 1 else [])
        return whole

    def kin(self) -> None:
        """``family_links``: the ids of the pages a character page names as kin, each with its own mark."""
        self._kin_said: dict[str, set[tuple[str, str]]] = {}
        for page in self.pages:
            item = page.item
            raw = next((v for k, v in page.fields.items() if k.strip().casefold() == "family_links"), None)
            if raw is None or item.category != "character":
                continue
            try:
                links = _records(_dict(_outside_json.loads(raw) if isinstance(raw, str) else raw).get("links"))
            except ValueError:
                if re.search(r'"secret"\s*:\s*true', str(raw)):
                    item.hidden = True  # one of them is secret, and which one cannot be read
                if not item.hidden:
                    self.report.notes.append(f"{item.name!r}: its family links could not be read; its names were")
                continue
            said = self._kin_said.setdefault(item.key, set())
            secret_names: set[str] = set()
            for link in links:
                ref, kind = _word(link.get("id")), _word(link.get("kind")).casefold() or "kin"
                name = _word(link.get("name"))
                other = self.refs.get(f"characters:{ref}") or self._ref(ref, name)
                secret = item.hidden or _marked(link)
                if other is item or (other is not None and other.etype != "character"):
                    other = None
                aliases = {_fold(ref), _fold(name), *(map(_fold, other.names) if other is not None else ())} - {""}
                if secret and not item.hidden:
                    secret_names |= aliases
                if other is not None or secret:
                    said.update((kind, alias) for alias in aliases)
                    self._kinship(item, other, kind, _word(link.get("status")), secret, name or ref)
                elif not aliases & {_fold(n) for k in ("parents", "spouses") for n in _list(page.fields.get(k))}:
                    page.fields[kind] = ", ".join([*_list(page.fields.get(kind)), name or ref])
            if secret_names:  # a secret parent's name leaves the visible line it is also written on
                for key, value in page.fields.items():
                    if key.strip().casefold() in ("parents", "spouses"):
                        names = [n for n in _list(value) if _fold(n) not in secret_names]
                        page.fields[key] = ", ".join(names)

    def _kinship(self, item: _Item, other: _Item | None, kind: str, status: str, hidden: bool, name: str = "") -> None:
        """One pair of kin, as the family profile writes it. A parent somebody doubts is told as Blood."""
        mine = self._id(item.key)
        theirs = self._touch(other, hidden) if other is not None else None
        called = other.name if other is not None else name
        key = other.key if other is not None else f"named:{_fold(name)}"
        ends = [e for e in (item, other) if e is not None]
        fields: dict[str, Any]
        if kind in ("parent", "child"):
            up, down = (theirs, mine) if kind == "parent" else (mine, theirs)
            names = (called, item.name) if kind == "parent" else (item.name, called)
            keys = (key, item.key) if kind == "parent" else (item.key, key)
            if status.casefold() in _PARENTAGE:
                fields = {"supertype": "Kinship", "subtype": "Parent"}
                fields |= {"actor": up} if up is not None else {}
                fields |= {"characters": [down]} if down is not None else {}
            else:
                fields = {"supertype": "Kinship", "subtype": "Blood"}
                fields["characters"] = [i for i in (up, down) if i is not None]
            rel = f"parent:{keys[0]}:{keys[1]}"
            body = self._relation(rel, "parent", f"{names[0]} is the parent of {names[1]}", fields, ends, hidden=hidden)
        elif kind == "spouse":
            one, two = sorted((item.key, key))
            fields = {"supertype": "Kinship", "subtype": "Marriage"}
            fields["characters"] = sorted(i for i in (mine, theirs) if i is not None)
            first, second = (item.name, called) if one == item.key else (called, item.name)
            made = f"{first} is married to {second}"
            body = self._relation(f"spouse:{one}:{two}", "spouse", made, fields, ends, hidden=hidden)
        else:
            fields = {"supertype": "Kinship", "actor": mine}
            fields |= {"characters": [theirs]} if theirs is not None else {}
            made = f"{item.name}: {kind.replace('_', ' ')} {called}"
            body = self._relation(f"kin:{kind}:{item.key}:{key}", "tie", made, fields, ends, hidden=hidden)
        if status and status.casefold() != "birth":
            body.setdefault("background", status)

    # -- ties --------------------------------------------------------------------------------------------

    def _ties(self) -> None:
        for tie in _records(self.zip.object("project/relations.json").get("relations")):
            if not _authored(tie):
                continue
            ends = (_word(tie.get("from")), _word(tie.get("to")))
            key = f"relation:{_word(tie.get('id')) or ':'.join((*ends, _word(tie.get('label'))))}"
            label = _word(tie.get("label"))
            self._tie(key, self._ref(ends[0]), self._ref(ends[1]), ends, label, tie)
        for batch, link in self.links:
            raw = (_word(link.get("source")), _word(link.get("target")))
            found = [self.refs.get(f"lore:{batch}:{e}") or self.refs.get(e) for e in raw]
            kind = _word(link.get("type"))
            key = f"relationship:{batch}:{_word(link.get('id')) or ':'.join((*raw, kind))}"
            self._tie(key, found[0], found[1], raw, kind.replace("_", " "), link, kind)

    def _tie(
        self,
        key: str,
        one: _Item | None,
        two: _Item | None,
        raw: tuple[str, str],
        label: str,
        record: Mapping[str, Any],
        kind: str = "",
    ) -> None:
        """A Relation for a tie between two things, and the link itself where the type has a field for it."""
        marked = _marked(record)
        ends = [e for e in (one, two) if e is not None]
        hidden = marked or any(e.hidden for e in ends)
        if len(ends) < 2:
            if hidden:
                self._hide("names")
            else:
                said = f"a tie ({label or 'no label'}) between {raw[0]!r} and {raw[1]!r}"
                self.report.stayed.append(f"{said}: the backup does not name both")
            return
        assert one is not None and two is not None
        a, b = self._touch(one, hidden), self._touch(two, hidden)
        fields: dict[str, Any] = {}
        if kind == "member_of" and (one.etype, two.etype) == ("character", "institution"):
            fields["supertype"] = "Membership"
        if one.etype == "character":
            fields["actor"] = a
        else:
            fields[_PLURAL[one.etype]] = [a]
        there: list[str] = fields.setdefault(_PLURAL[two.etype], [])
        if b not in there:
            there.append(b)
        note = ""
        secrets: list[str] = []
        for word in ("note", "notes", "description"):
            if isinstance(record.get(word), str) and record[word].strip():
                note = _trim(record[word])
                if not hidden:
                    note, secrets = _split_secrets(note)
                break
        since, until = _whole(record.get("since")), _whole(record.get("until"))
        fields |= {"description": note} if note else {}
        fields |= {"start_date": since} if since is not None else {}
        fields |= {"end_date": until} if until is not None else {}
        body = self._relation(key, "tie", f"{one.name}: {label or 'tied to'} {two.name}", fields, ends, hidden=hidden)
        words = {k: record[k] for k in ("since", "until") if not _empty(record.get(k)) and _whole(record[k]) is None}
        if words:
            body[f"{EXT_PREFIX}fields"] = words
        self._secrets(one, body["name"], key, "relation", secrets)
        mentions: list[str] = []
        self._links(one, note, mentions, hidden)
        body[f"{EXT_PREFIX}id"] = key
        body[f"{EXT_PREFIX}label"] = kind or label
        body[f"{EXT_PREFIX}source"], body[f"{EXT_PREFIX}target"] = a, b
        if mentions:
            body[f"{EXT_PREFIX}mentions"] = mentions
        if hidden or not _empty(record.get("until")):
            return  # over, or not to be seen: the Relation alone says it
        if kind == "member_of" and one.etype == "character":
            if two.etype == "institution":
                one.add("institutions", b)
            elif two.etype == "collective":
                two.add("characters", a)
        elif kind == "located_in" and two.etype == "location":
            fname = {"location": "parent_location", "character": "location", "object": "location"}.get(one.etype)
            if fname is not None:
                one.fields.setdefault(fname, b)
            elif FIELD_KINDS[one.etype].get("locations") == "multi_link":
                one.add("locations", b)
        elif kind == "rules" and one.etype == "institution" and two.etype == "location":
            two.fields.setdefault("primary_power", a)

    def _diplomacy(self) -> None:
        """A stance between two realms the person set, where it is plain which two and what."""
        pairs = _dict(self.lore.get("diplomacy")).get("pairs")
        rows: list[tuple[list[str], Any]] = []
        for key, value in _dict(pairs).items():
            rows.append((re.findall(r"realm_[0-9]+|\bC[0-9]+\b", key), value))
        for row in _records(pairs):
            rows.append(([_word(row.get("a")), _word(row.get("b"))], row))
        for names, value in rows:
            record = _dict(value)
            if record.get("authored") is False or not _authored(record):
                continue  # the program's
            stance = _word(record.get("stance", record.get("label"))) if record else _word(value)
            ends = [self.refs.get(f"realms:{n}") for n in names]
            if len(ends) != 2 or None in ends or not stance:
                self.report.stayed.append("a stance between two realms that is not plain to read")
                continue
            self._tie(f"stance:{names[0]}:{names[1]}", ends[0], ends[1], (names[0], names[1]), stance, record)

    # -- the bodies --------------------------------------------------------------------------------------

    def world(self) -> dict[str, Any]:
        source = self.zip.world
        out: dict[str, Any] = {
            "id": str(uuid.uuid5(CARTOVOX_NAMESPACE, f"cartovox:{self.hex}")),
            "name": self.world_name,
        }
        notes = source.get("notes")
        if isinstance(notes, str) and notes.strip():
            page = _Item("", "narrative", self.world_name, "world", "note")
            text = self._visible(page, _trim(notes))
            if text:
                out["description"] = text
                self._links(page, text, page.mentions, False)
            self._secrets(page, page.name, "world", "world", page.secrets)
            if page.mentions:
                out[f"{EXT_PREFIX}mentions"] = page.mentions
        tags = _list(source.get("tags"))
        if tags:
            out[f"{EXT_PREFIX}tags"] = tags
        out["format_version"] = FORMAT_VERSION
        out["producer"] = {"tool": "onlyworlds", "version": __version__, "input": PRODUCER_INPUT}
        return out

    def bodies(self) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        came = [i for i in self.items if i.named]
        for item in came:
            if item.generated and not item.seen:
                item.hidden = True
            body: dict[str, Any] = {"type": item.etype, "id": self._id(item.key), "name": item.name}
            if item.hidden:
                body["hidden"] = True
            body |= {f: item.fields[f] for f in FIELD_KINDS[item.etype] if item.fields.get(f) not in (None, "", [])}
            if item.generated:
                body[f"{EXT_PREFIX}generated"] = True
            body |= item.ext
            former = [n for n in item.names[1:] if _fold(n) != _fold(item.name)] if item.generated else []
            if former:
                body[f"{EXT_PREFIX}former_names"] = former
            if item.words:
                body[f"{EXT_PREFIX}fields"] = item.words
            if item.mentions:
                body[f"{EXT_PREFIX}mentions"] = item.mentions
            out.setdefault(item.etype, []).append(body)
            self._tell(item)
        for body in (*self.relations.values(), *self.narratives):
            if body["type"] == "relation":
                if "hidden" in body:
                    self._hide("relations")
                else:
                    self.report.tied.append(body["name"])
            out.setdefault(body["type"], []).append(body)
        self._twice(came)
        self._map(came, out)
        for kind, row in _KINDS.items():
            mine = [i for i in self.items if i.key.startswith(f"{kind}:")]
            self.report.left.append((row[2], sum(not i.named for i in mine), len(mine)))
        self.report.left += [(what, n, 0) for what, n in self._others]
        self.report.counts = {t: len(b) for t, b in sorted(out.items())}
        self.report.made_names = _counts(MADE_NAMES, self._named, (b["id"] for bs in out.values() for b in bs))
        return out

    def _twice(self, came: Iterable[_Item]) -> None:
        """A page of the person's and a thing of the program's that both came over under one name."""
        seen = [i for i in came if not i.hidden]
        mine = {_fold(i.name) for i in seen if not i.generated}
        for item in seen:
            if item.generated and _fold(item.name) in mine:
                self.report.notes.append(
                    f"{item.name!r} is a page of yours and a {item.word} of CartoVox's, so there are two of that name;"
                    " a link by the name goes to your page where it fits"
                )

    def _tell(self, item: _Item) -> None:
        """An element's line in the report; a hidden one is counted and not named."""
        if item.hidden:
            self._hide("things" if item.generated and not item.changed else "pages")
            return
        etype = item.etype.capitalize()
        if item.changed:
            self.report.changed.append((item.name, f"{'; '.join(dict.fromkeys(item.changed))} ({etype})"))
        elif item.generated:
            self.report.brought.append((item.word, item.name, etype))
        else:
            self.report.wrote.append((item.word, item.name, etype))
        if item.words:
            self.report.kept.append((item.name, list(item.words)))

    def _map(self, came: Iterable[_Item], out: dict[str, list[dict[str, Any]]]) -> None:
        """One Map, a Pin for each element with a place on the globe, from the bottom left."""
        placed = [(i, *i.point) for i in came if i.point is not None]
        if not placed:
            return
        shape = _word(_dict(self.zip.world.get("resolved_config")).get("world_shape")) or "globe"
        if shape.casefold() != "globe":
            self.report.notes.append(f"no map was made: this world's shape is {shape!r}, and the map is a globe's")
            return
        mid = self._id("map")
        pins: list[dict[str, Any]] = []
        for item, lat, lon in placed:
            if not -90 <= lat <= 90 or not -360 <= lon <= 360:
                if not item.hidden:
                    self.report.notes.append(f"{item.name!r} got no pin: its place is off the globe")
                continue
            if not -180 <= lon <= 180:
                lon = (lon + 180) % 360 - 180
            pin: dict[str, Any] = {"type": "pin", "id": self._id(f"pin:{item.key}"), "name": item.name}
            if item.hidden:
                pin["hidden"] = True
            pin |= {"map": mid, "element_type": item.etype, "element_id": self._id(item.key)}
            pin |= {"x": floor((lon + 180) * 10 + 0.5), "y": floor((lat + 90) * 10 + 0.5)}
            pins.append(pin)
        if pins:
            out["map"] = [{"type": "map", "id": mid, "name": self.world_name, "width": 3600, "height": 1800}]
            out["pin"] = pins
            self.report.notes.append(
                f"one map of the globe, 3,600 by 1,800, with {_n(len(pins), 'pin')}; it has no picture yet"
            )

    # -- what stays --------------------------------------------------------------------------------------

    def stays(self) -> None:
        """What a person made that this door does not bring, each named with its count."""
        top = "project/codex/novels/"
        books: dict[str, list[str]] = {}
        for name in self.zip.names:
            book, slash, rest = name.removeprefix(top).partition("/")
            if name.startswith(top) and slash and not book.startswith("_"):
                books.setdefault(book, []).append(rest)
        for book, files in books.items():
            words = chapters = 0
            for file in (f for f in files if f.endswith(".md")):
                chapters += 1
                words += len((self.zip.text(f"{top}{book}/{file}") or "").split())
            listed = self.zip.object(f"{top}{book}/manuscript.json").get("chapters")
            chapters = len(listed) if isinstance(listed, list) else chapters
            self.report.stayed.append(f"the book {book!r}: {_n(chapters, 'chapter')}, {_n(words, 'word')}")
        scenes = sum(n.startswith("project/linked_scenes/") for n in self.zip.names)
        if scenes:
            self.report.stayed.append(_n(scenes, "linked scene"))
        for file, what in _UNSEEN.items():
            n = _count(self.zip.json(f"project/{file}", None))
            if n:
                self.report.stayed.append(f"{what} ({file}): {n}")
        pages = [
            n.removeprefix("project/codex/")
            for n in self.zip.names
            if n.startswith("project/codex/")
            and n.endswith(".md")
            and not n.startswith((top, "project/codex/_generated/", "project/codex/characters/"))
            and not n.startswith("project/codex/Imported lore/")
        ]
        if pages:
            self.report.stayed.append(
                f"{_n(len(pages), 'loose page')} of the codex folder, not read: {', '.join(map(repr, pages))}"
            )


#: What ``note_meta`` holds that is read by its own rule.
_META_READ = frozenset(
    {"category", "fields", "tags", "aliases", "scope", "parent", "title", "text", "markdown"}
    | {"created_at", "updated_at", "field_status", "canon_status"}
)
#: What a dated event holds that is a person's word and no field of the program's drawing.
_EVENT_WORDS = (
    *("participants", "location", "year", "end_year", "day_of_year", "cause", "result", "persistent_consequence"),
    *("ends", "renames", "state_changes", "led_from"),
)
#: What a story pin holds that is read by its own rule, or says how CartoVox keeps it.
_PIN_READ = frozenset(
    {"id", "name", "lat", "lon", "kind", "description", "schema_version", "enabled", "domain", "action", "geometry"}
    | {"tags", "aliases", "created_at", "updated_at", "canon_status", "field_status"}
)
#: The keys of ``lore_overrides.json`` read elsewhere, and ``presentation``, which says how a page looks.
_LORE_READ = frozenset({"renames", "notes", "note_meta", "timeline", "story_hooks", "diplomacy", "presentation"})
_LORE_NESTED = frozenset({"regiments", "markets", "arms", "arms_images"})
_LORE_WORDS = {
    "regiments": "changes to armies and guards",
    "markets": "changes to markets",
    "trade": "changes to trade",
    "lineages": "lineages you wrote",
    "realm_powers": "powers of realms you set",
    "realm_tongues": "tongues of realms you set",
    "arms": "coats of arms you set",
    "arms_images": "pictures for coats of arms",
}
#: The words a family link's ``status`` has for a parent who is one, by blood or by adoption.
_PARENTAGE = frozenset({"", "birth", "biological", "blood", "natural", "adopted", "adoptive", "adoption"})


def _own(record: Mapping[str, Any], read: Iterable[str]) -> dict[str, Any]:
    """A record's keys that no rule has read, less those its ``field_status`` gives to the program."""
    skip = set(read)
    status = _dict(record.get("field_status"))
    return {k: v for k, v in _unmarked(record).items() if k not in skip and status.get(k, "author") == "author"}


def _cut(lines: list[str], at: int) -> None:
    """Take one line out, and one of the two blank lines that would then stand together."""
    del lines[at]
    if at < len(lines) and not lines[at].strip() and (at == 0 or not lines[at - 1].strip()):
        del lines[at]


def _bridge(provinces: Mapping[str, Any], lore: Mapping[str, Any]) -> dict[str, str]:
    """A realm's id in the lore -> its id in ties and names: ``provinces.json`` holds both."""
    rows = [*_records(provinces.get("provinces")), *_records(lore.get("provinces"))]
    pairs = ((_word(r.get("realm_id")), _word(r.get("realm_key"))) for r in rows)
    return {lid: key for lid, key in pairs if lid and key}


def _count(value: Any) -> int:
    """How many things a file holds that this door has never seen filled: the entries of its lists and objects."""
    if isinstance(value, list):
        return len(value)
    return sum(len(v) for v in value.values() if isinstance(v, list | dict)) if isinstance(value, dict) else 0


def import_cartovox(
    source: str | os.PathLike[str],
    out_dir: str | os.PathLike[str] | None,
    *,
    plan_only: bool = False,
) -> ImportReport:
    """Read the CartoVox project backup at ``source`` into a world folder at ``out_dir``, which must not exist or be
    empty: what a person wrote, and what those words name.

    With ``plan_only`` nothing is written (``out_dir`` may be None) and the report says what would be. Raises
    ``FileExistsError`` for an ``out_dir`` that is not empty, ``FileNotFoundError`` for a missing file,
    ``ValueError`` for a file that is no CartoVox backup, one of another version, or one that is not safe to open.
    """
    src = Path(source)
    out = Path(out_dir) if out_dir is not None else None
    if not plan_only:
        if out is None:
            raise ValueError("give an out_dir, or plan_only=True")
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise FileExistsError(f"{out} exists and is not an empty directory; a folder is written whole, once")
    notes = Said()
    report = ImportReport(source=src, world={}, notes=notes)
    backup = _Backup(src, report.unread)
    with backup.zip:
        imp = _Importer(backup, report, notes.take)
        imp.things()
        imp.entries()
        imp.characters()
        imp.imports()
        imp.chronicle()
        imp.pins()
        imp.overrides()
        imp.index()
        report.world = imp.world()
        imp.kin()
        imp.fill()
        imp.stays()
    elements = imp.bodies()
    if plan_only:
        return report
    assert out is not None
    write_folder(out, report.world, not_too_often(elements))
    report.out = out
    return report


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(
        prog="python -m onlyworlds.cartovox",
        description="Read what you wrote in CartoVox out of a project backup into a world folder.",
        epilog=ONE_SOURCE_ONE_WORLD,
    )
    ap.add_argument("source", type=Path, help="CartoVox's backup (Export, Complete project backup)")
    ap.add_argument("out", type=Path, nargs="?", help="the world folder to create; must not exist or be empty")
    ap.add_argument("--plan", action="store_true", help="print what would become what and write nothing")
    args = ap.parse_args(argv)
    if args.out is None and not args.plan:
        print("give OUT-DIR, or --plan", file=sys.stderr)
        return 2
    try:
        report = import_cartovox(args.source, args.out, plan_only=args.plan)
    except (FileExistsError, FileNotFoundError, ValueError) as exc:
        print(f"{exc}", file=sys.stderr)
        return 2
    sys.stdout.write(report.render())
    return 0


if __name__ == "__main__":
    sys.exit(main())
