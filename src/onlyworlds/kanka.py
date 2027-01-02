"""Read a Kanka JSON export into a world folder: no AI, no account, the same folder every time.

    python -m onlyworlds.kanka EXPORT.zip OUT-DIR [--plan]

or ``import_kanka(source, out_dir, plan_only=False)``. ``source`` is the
zip Kanka's "Export the campaign" gives for the JSON type (Campaign, Settings, Data, Export; the
Markdown type is for premium campaigns), or a directory it was unzipped into. ``--plan`` prints
what would become what and writes nothing. OUT-DIR must not exist yet (or be empty): a folder is
written whole, once, through ``write_folder``.

**Proven on one real export** (Kanka 3.15, ``export_version`` 3.15, made 2026-10-23 on a free
account, ``tests/fixtures/kanka/``): ``info.json``, ``campaign.json``, ``settings/modules.json``
and ``settings/custom-modules.json`` at the root; one folder per module holding one JSON per
entity named ``<slug>_<entity id>.json``, in ``characters/``, ``locations/``, ``notes/`` and
``organisations/``. Each file is the module's own row (a character's ``id``, ``name``, ``title``,
``age``, ``sex``, ``pronouns``, ``is_private``, its ``character_traits`` and the camelCase twins of
its lists) with an ``entity`` object holding what every module shares: ``id`` (the entity id, the
number in the filename), ``entity_id`` (the module row's id), ``parent_id``, ``name``, ``type``,
``entry`` (HTML), ``is_private``, ``tooltip``, ``image_path``, ``status_id``, timestamps,
``created_by``, and when present ``relationships``, ``posts``, ``mentions``, ``entityLocations``
and ``entityAttributes``. Two numbering systems meet in one file: ``entity.parent_id``,
``relationships[].owner_id``/``target_id`` and an ``[entity:N]`` mention name entity ids, while a
module row's foreign keys (``entityLocations[].location_id``) name module row ids.

**And on a second** (Kanka 3.15, made 2026-10-24 on the same campaign, beside the first in
``tests/fixtures/kanka/``): a private Character with a post not visible to all, a ``tags/`` folder
(a tag's row carries ``is_private``, ``is_hidden``, ``is_auto_applied``, ``colour``), a Character
naming its tag in ``entity.entityTags`` as ``[{"tag_id": <the tags row's id>}]``, and a top-level
``gallery/``: per upload a ``<uuid>.json`` (``id`` the uuid, ``name``, ``ext``, ``visibility_id``,
``metadata`` width and height, ...) and the image ``<uuid>.<ext>``. An entity names its picture by
``entity.image_uuid``; the gallery also holds uploads no entity names.

**And on a third** (Kanka 3.15, made 2026-10-25 on the same campaign, beside the others): a public
Character with three posts, one at each visibility short of all, as the menu names them and the
file numbers them: Only me ``visibility_id`` 4, Members of the campaign 5, Admins 2 (each post's
own text names the visibility it was set to). Each comes in as its own hidden Narrative, the
Character visible: the hidden-post rule below, read on a real file.

**And on a fourth** (Kanka 4.0, ``export_version`` ``"4.0"``, a new campaign made 2026-11-27; not
committed, as it carries the account's ids): ``races/`` and ``families/``; a Character's
``character_races``, ``character_families`` and ``organisation_memberships`` items (``race_id``,
``family_id``, ``organisation_id``); an organisation's ``members`` (``character_id``, a ``role``
on one). Two keys this door was built for are not written: a dead Character carries no ``is_dead``
but ``entity.status_id`` 3, and a family holds its people under ``pivotMembers`` (``character_id``, ``family_id``), not
``members``. ``tests/fixtures/kanka/kanka-4-made.zip`` is the first export with those two
changes made by hand, the case both packages are held to.

**Believed**, not yet seen in a file: the folders ``items/``, ``creatures/``, ``events/``,
``abilities/``, ``quests/``, ``journals/``, ``maps/`` and every other module; the shapes of
``is_dead`` (which neither the 3.15 nor the 4.0 export writes), of a family's ``members``, of ``[entity:N|text]``, of a
campaign's ``entry``; that ``character_traits`` section 1 is appearance and 2 personality (Kanka's
own API names them so, read live on 2026-07-18; the export carries the number only).

The door's tables (the folders to types, the keys to fields, the fixed key lists, the names it makes) and every
line of its report are data, ``convert/kanka.json``: the same bytes the npm SDK's ``convertKanka`` reads, which
writes the same folder. The rules are this module.

What becomes what (the type map follows a table ruled 2026-10-23):

- **An entity becomes an element** of its module's type: ``characters`` Character, ``locations``
  Location, ``organisations`` Institution (Institution is the schema's organisation with a
  doctrine, status and allies; Collective is a group of members), ``notes`` Narrative (the four
  proven); ``families`` Family, ``races`` Species, ``items`` Object, ``creatures`` Creature,
  ``events`` Event, ``abilities`` Ability, ``quests`` and ``journals`` Narrative, ``maps`` Map
  (believed). Any other folder whose files carry an ``entity`` object (``tags``, ``calendars``,
  ``timelines``, a custom module) becomes a Narrative with supertype ``Article`` (what it is,
  never where it came from: the producer line says that) and the folder's name as subtype, its
  entity ``type`` kept as ``x_kanka_type``. The entity's ``type`` is the element's ``supertype``;
  its ``name`` the name.
- **Text**: ``entry`` from HTML to Markdown (paragraphs, line breaks, headings, bold, italic,
  strike, code, links, lists, quotes, rules, images, tables; other tags read through to their
  text) is the ``description``, or the ``story`` for a Narrative from ``notes``, ``quests`` or
  ``journals``. A mention ``[entity:N]`` becomes a link to the entity's element,
  ``[its name](ow://<type>/<id>)`` (or the mention's own words), and joins ``x_kanka_mentions``
  (element ids, in order, once each). It is the name alone where it names the element itself, where
  a visible text names a hidden element, and in code or inside another link. One whose entity is not
  in the folder stays as written and is reported. **Posts** (Kanka's extra articles on an entity)
  follow the entry in the same field, each under ``## <post name>``, in Kanka's ``position`` order;
  a post's ``location_id``, ``layout_id`` and pins are kept in ``x_kanka_posts_meta``.
- **The parent**: ``entity.parent_id`` resolves to the parent's element (``x_kanka_parent``), and
  to the type's own parent field when the parent is the same type (``parent_location``,
  ``parent_institution``, ``parent_narrative``, ``parent_object``, ``parent_species``,
  ``parent_map``).
- **Places, kin, kind, membership**: ``entityLocations`` (and a row's ``location_id``) resolve
  through the Locations' row ids to ``location`` (a single link: the first, every one kept in
  ``x_kanka_locations`` when there are more) or ``locations``; ``character_races`` and
  ``race_id`` to Character ``species``; ``character_families`` to ``family``;
  ``organisation_memberships`` and an organisation's ``members`` to the Character's
  ``institutions`` (the link direction the schema has).
- **Tags**: ``entityTags`` resolves through the tags rows' ids, and the tag's Narrative links each
  element that carries it, in Narrative's field for that element's type (``characters``,
  ``locations``, ``institutions``, ...), tags and carriers in entity id order. A carrier whose type
  has no such field (a Narrative, a Map) is not linked, and the report names it, as it names a
  ``tag_id`` no tags row has. The carrier keeps ``x_kanka_entity_tags`` as Kanka wrote it.
- **Pictures**: ``gallery/`` is Kanka's image store, not a module: its uploads are read for what an
  entity names and counted in one report line. An entity whose ``image_uuid`` names an upload keeps
  ``x_kanka_image``, ``{"uuid", "name", "ext"}`` from the upload's JSON; one that names no upload
  keeps ``{"uuid"}`` alone, and so does a visible element whose upload is not visible to all
  (its ``visibility_id`` not 1): the upload's name stays out of it. The picture itself is not
  imported: an ``image_url`` is a URL, and the folder format has no place for image files yet, so
  no ``image_url`` is set and no file copied.
  The report names each element whose picture was named, with the gallery file and its original
  file name.
- **A character's traits**: appearance (section 1) to ``physicality`` and personality (section 2)
  to ``mentality``, one ``Name: entry`` line each; another section is kept as ``x_kanka_traits``.
  A dead Character, ``is_dead`` set or ``entity.status_id`` 3, gets
  ``[Deceased] `` before ``physicality`` (the schema skill's convention for a dead Character
  until a status field lands). The 3 is the ``dead`` row of the character statuses every
  campaign shares (Kanka's API documents them under ``category_statuses``: 1 ``alive``, 2
  ``missing``, 3 ``dead``); a campaign's own statuses are not in the export. A ``status_id``
  that is set is kept as ``x_kanka_status_id``, whatever it says.
- **Attributes** (``entityAttributes``): one whose name, lowercased with spaces as underscores, is
  a field of the type fills it when the value fits (text; a whole number for an integer; only
  mentions, of the linked type, for a link); every other is kept as ``x_kanka_<name>`` with its
  mentions as names, and reported.
- **Relationships** become Relation elements named by the relation's text: the owner on
  ``actor`` (a Character) or on Relation's field for its type, the target on Relation's field
  for its type, ``x_kanka_source``/``x_kanka_target`` the two element ids so the direction is
  kept. A two-way relationship is two rows that name each other as ``mirror_id``: it becomes one
  Relation (``x_kanka_two_way``), owned by the row with the lower id, and a side that differs
  from the other is kept as ``x_kanka_mirror``. ``attitude`` and ``colour`` are kept as
  extensions.
- **Every key not placed** (on the row or the entity) is kept as ``x_kanka_<key>`` and listed in
  the report. Not kept, named in the report: timestamps and who made or changed a row, Kanka's
  own numbering kept elsewhere (``campaign_id``, ``type_id``), image focus points and the header
  image's upload uuid (``header_uuid``), marketplace ids, pin and display flags, the server's
  ``mentions`` index (the text holds the mentions), and the camelCase twins of a character's lists.

**Exact duplicates fold into one**: two relationships, posts, traits or attributes on one entity
whose every field is equal but their ids, positions and timestamps are one, and the report names
each fold. Anything that differs is kept.

**What the source hides, the folder hides: never dropped, never public** (ruled 2026-10-23). Each
hidden thing is an element carrying ``hidden: true`` at the top of its body (OnlyWorlds' hidden
mark), counted in the report:

- an entity whose ``is_private`` is true (on the entity or its row): its element, whole;
- a post whose ``visibility_id`` is not 1 (all), on a visible entity: its own Narrative, the
  post's name its name and its text the ``story``, linked to the entity's element (Narrative's
  field for the entity's type, ``parent_narrative`` for a Narrative) and ``x_kanka_parent``; the
  entity keeps only the visible text;
- a relationship whose ``visibility_id`` is not 1 on either side, or that touches a hidden
  entity: its Relation;
- on a visible entity, what cannot be an element of its own (a trait or list item whose
  ``is_private`` is true, an attribute whose ``is_private`` or ``is_hidden`` is true, every
  attribute when ``is_attributes_private`` is true, and the personality traits of a character
  whose ``is_personality_visible`` is false): one Narrative per entity, ``<name>: hidden
  details``, its ``story`` a section per kind (``## Personality``, ``## Attributes``, ...) and a
  private list item kept as ``x_kanka_<list>``, linked to the entity the same way.

A visible text that mentions a hidden entity holds its name, never a link to it, and is named in the
report. A visible tag never
links a hidden element: the link is not made, the element keeps ``x_kanka_entity_tags`` and the
report names both. A private tag (``is_private``, the entity rule above) is a hidden Narrative
whole and links what carries it, hidden or not; a tag row's ``is_hidden`` is kept as
``x_kanka_is_hidden`` and hides nothing (believed: Kanka's flag for not showing a tag on its
entities, beside ``is_private`` on the same row).

**Starter entries travel.** In the export read when this door was built (2026-10-23), a new
Kanka campaign held template entries (``[Your Character
Name]``, ``[Your Kingdom Name]``, ...), and they are in the export. Nothing in the data marks
them: ``is_template`` is false, ``marketplace_uuid`` null and ``created_by`` the person's own id
on all of them, as on what the person typed. Their only tells are their bracketed names and a
``created_at`` within seconds of the campaign's, neither a rule. So every entry is imported, and
the report names the ones made within ``STARTER_WINDOW`` seconds of the campaign as possibly
Kanka's starter content: a note, never a leave-out.

**Ids are UUIDv5** in ``KANKA_NAMESPACE`` of ``kanka:<campaign id>:<entity id>`` for an entity and
``kanka:<campaign id>:relation:<relationship id>`` for a Relation (the lower id of a two-way
pair), ``kanka:<campaign id>:post:<post id>`` for a hidden post's Narrative and
``kanka:<campaign id>:hidden:<entity id>`` for an entity's hidden details, so the same export
twice gives byte-equal folders and a later export of the same campaign finds the same elements.
``world.json``: ``id`` UUIDv5 of ``kanka:<campaign id>``, ``name`` the campaign's name,
``description`` its ``entry`` when it has one, ``producer`` ``{"tool": "onlyworlds", "version":
..., "input": "kanka-export"}`` (``PRODUCER_INPUT``; on the folder spec's list, §4.2, from
v0.3.17), ``format_version`` this package's.

The folder lint of the schema distribution knows the ``hidden`` key (folder spec §4.8) and checks
only that it is true or false, so a hidden element passes it.

From the command line: exit 0 written (or planned), 2 on bad arguments (a missing source, an
OUT-DIR that is not empty, a file that is not a zip, an export with no ``campaign.json``).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from typing import Any

from . import _outside_json
from ._bounded import Nesting, Said, not_too_often
from ._made import MadeName, _counts, _free_key, _lines
from ._markdown import pad_rows
from ._mentions import Mention, element_target, is_markdown_field, write_mentions
from ._schema import FIELD_KINDS, LINK_TARGETS
from ._version import __version__
from ._watch import tick
from .folder import FORMAT_VERSION, ONE_SOURCE_ONE_WORLD, write_folder
from .notion import _open_tree

__all__ = [
    "EXT_PREFIX",
    "KANKA_NAMESPACE",
    "MADE_NAMES",
    "MODULE_TYPES",
    "PRODUCER_INPUT",
    "PROVEN_MODULES",
    "STARTER_WINDOW",
    "Folded",
    "Hidden",
    "ImportReport",
    "MadeName",
    "ModulePlan",
    "Picture",
    "Unplaced",
    "Unresolved",
    "Untagged",
    "html_to_markdown",
    "import_kanka",
    "main",
]

#: The door's tables and wording (``convert/kanka.json``, the same bytes as the npm SDK's copy): Kanka's folders
#: to element types, its keys to fields, the fixed key lists, the names it makes and every line of its report.
#: The rules that read them are the code below.
_DATA: dict[str, Any] = json.loads(files("onlyworlds").joinpath("convert", "kanka.json").read_bytes())
_WORDS: dict[str, str] = _DATA["words"]
_WHERE: dict[str, str] = _DATA["where"]
_WHY: dict[str, str] = _DATA["why"]
_NOTE: dict[str, str] = _DATA["notes"]
_REPORT: dict[str, Any] = _DATA["report"]

#: The ``producer.input`` word for this door; new to the folder spec's list.
PRODUCER_INPUT: str = _DATA["producer_input"]

#: The namespace every id this door mints is UUIDv5 in. Fixed for good: changing it would give
#: every element of every re-imported campaign a new id.
KANKA_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, _DATA["namespace_url"])

#: Every extension key this door writes starts with this.
EXT_PREFIX: str = _DATA["ext_prefix"]

#: The supertype of a Narrative made from a module with no OnlyWorlds type: what it is, never where it came from
#: (the producer line and the x_kanka_ keys say that; ruled 2026-10-23); ``_UNTYPED`` is its type.
UNTYPED_SUPERTYPE: str = _DATA["untyped_supertype"]
_UNTYPED: str = _DATA["untyped_type"]

#: Export folder -> element type (the ruled table; the four in ``PROVEN_MODULES`` read on a real file).
MODULE_TYPES: dict[str, str] = dict(_DATA["module_types"])
PROVEN_MODULES = frozenset(_DATA["proven_modules"])

#: Modules whose text is a Narrative's ``story`` rather than its ``description``.
_STORY_MODULES = frozenset(_DATA["story_modules"])

#: Seconds after the campaign's ``created_at`` within which an entity is named possible starter content.
STARTER_WINDOW = float(_DATA["starter_window"])

#: The export versions this door was proven on; another is named in the report.
_PROVEN_VERSIONS: tuple[str, ...] = tuple(_DATA["proven_export_versions"])

#: Kanka's own character statuses that read as dead: an entity's ``status_id`` names a row of the
#: ``category_statuses`` every campaign shares (id 3, key ``dead``, on characters). Neither the 3.15
#: nor the 4.0 export writes ``is_dead``. A campaign's own statuses are not in the export.
_DEAD_STATUS_IDS = frozenset(_DATA["dead_status_ids"])

#: An element type -> its own parent field, which takes a parent of the same type.
_PARENT_FIELD: dict[str, str] = dict(_DATA["parent_fields"])

#: The names this door makes (``MadeName``: one for a thing Kanka never names, or leaves unnamed), one
#: record a kind, each kind counted in the report.
MADE_NAMES: tuple[MadeName, ...] = tuple(
    MadeName(m["kind"], m["type"], m["pattern"], m["source"], m["regex"]) for m in _DATA["made_names"]
)

#: The two root files the door reads.
_CAMPAIGN: str = _DATA["campaign_file"]
_INFO: str = _DATA["info_file"]

#: Kanka's image store: per upload ``<uuid>.json`` and the image ``<uuid>.<ext>``; not a module.
_GALLERY: str = _DATA["gallery"]

#: Kanka's settings folder, the files in it the door knows, and the one that defines custom modules.
_SETTINGS: str = _DATA["settings"]
_SETTINGS_FILES = frozenset(_DATA["settings_files"])
_CUSTOM_MODULES: str = _DATA["custom_modules_file"]

#: The module whose rows carry ``members``, linked from each Character.
_ORGANISATIONS: str = _DATA["organisations"]

#: Root files the door reads; anything else at the root is named in the report.
_ROOT_FILES = frozenset(_DATA["root_files"])

#: Keys read by the door itself (never kept as ``x_kanka_<key>`` by the generic rule).
_ROW_HANDLED = frozenset(_DATA["row_handled"])
_ENTITY_HANDLED = frozenset(_DATA["entity_handled"])

#: What a row or entity carries that the folder does not keep (one report line).
_NOT_KEPT_KEYS = frozenset(_DATA["not_kept_keys"])
#: Flags kept only when true.
_KEPT_WHEN_TRUE = frozenset(_DATA["kept_when_true"])

#: Fields that make two copies the same thing; every other key (ids, order, times) may differ.
_NOT_CONTENT = frozenset(_DATA["not_content"])

#: A post's keys kept when set, and the ``settings`` keys that say how the page shows it (not content).
_POST_KEPT: tuple[str, ...] = tuple(_DATA["post_kept"])
_POST_DISPLAY = frozenset(_DATA["post_display_settings"])

#: A character trait's section -> the field its lines fill and the heading it takes when hidden.
_TRAIT_SECTIONS: dict[int, dict[str, str]] = {int(k): v for k, v in _DATA["trait_sections"].items()}
_PERSONALITY: int = _DATA["personality_section"]
#: The field a dead Character's ``[Deceased] `` goes before.
_DECEASED_FIELD: str = _DATA["deceased_field"]

#: A character's lists: the row's key, the key of the id in each item, the module the ids are rows of, the
#: field they fill, and the row's own single id key beside the list (or None).
_CHARACTER_LISTS: tuple[dict[str, str | None], ...] = tuple(_DATA["character_lists"])

_MENTION = re.compile(r"\[entity:(?P<id>\d+)(?:\|(?P<text>[^\]]*))?\]")
_FILE_ID = re.compile(r"_(?P<id>\d+)\.json$")
_INT = re.compile(r"\s*-?\d+\s*")

#: type -> {lowercased field name: field name}, so an attribute ``str`` finds ``STR``.
_FIELD_BY_LOWER: dict[str, dict[str, str]] = {t: {f.lower(): f for f in kinds} for t, kinds in FIELD_KINDS.items()}

#: target type -> Relation's multi-link field for it (schema order, the first one wins).
_RELATION_FIELD_FOR: dict[str, str] = {}
for _f, _kind in FIELD_KINDS["relation"].items():
    if _kind == "multi_link":
        _RELATION_FIELD_FOR.setdefault(LINK_TARGETS["relation"][_f], _f)

#: target type -> Narrative's multi-link field for it: how a hidden Narrative links its entity.
_NARRATIVE_FIELD_FOR: dict[str, str] = {}
for _f, _kind in FIELD_KINDS["narrative"].items():
    if _kind == "multi_link":
        _NARRATIVE_FIELD_FOR.setdefault(LINK_TARGETS["narrative"][_f], _f)


def _mentions_in(text: str) -> Iterator[re.Match[str]]:
    """Each mention in a text. None can begin past the last ``]``, and up to there each that begins is closed: a text
    full of ``[entity:1|`` with no end is not read through again from each of them."""
    return _MENTION.finditer(text, 0, text.rfind("]") + 1)


def _uuid(key: str) -> str:
    return str(uuid.uuid5(KANKA_NAMESPACE, key))


def _norm(name: str) -> str:
    """A key lowercased, camelCase and whitespace runs as underscores: the name a field is compared to."""
    snake = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name.strip())
    return re.sub(r"[\s-]+", "_", snake.lower())


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _on(value: Any) -> bool:
    """Kanka writes a flag as a boolean, 0/1 or ``"0"``/``"1"``."""
    return value not in (None, False, 0, "", "0", "false")


def _public(visibility: Any) -> bool:
    """``visibility_id`` 1 is "all"; none given reads as all."""
    return visibility is None or visibility == 1 or visibility == "1"


def _content(row: Mapping[str, Any]) -> str:
    """A row's content as one comparable string: every key but ids, order and times."""
    return json.dumps({k: v for k, v in row.items() if k not in _NOT_CONTENT}, sort_keys=True, ensure_ascii=False)


def _when(value: Any) -> datetime | None:
    """A moment, or None when the value is not one. A time with no offset is read as UTC, the zone Kanka
    writes, so a campaign's time and an entity's compare whichever of them carries an offset."""
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _int_id(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


# ---------------------------------------------------------------------------
# HTML to Markdown
# ---------------------------------------------------------------------------

_VOID = frozenset({"br", "hr", "img", "input", "meta", "link", "wbr", "col", "area", "source", "embed"})
_BLOCK = frozenset(
    {
        "p",
        "div",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "ul",
        "ol",
        "li",
        "blockquote",
        "pre",
        "hr",
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "td",
        "th",
        "figure",
        "figcaption",
        "section",
        "article",
        "header",
        "footer",
        "aside",
        "details",
        "summary",
        "dl",
        "dt",
        "dd",
    }
)


@dataclass
class _Node:
    tag: str
    attrs: dict[str, str]
    room: Nesting
    children: list[_Node | str] = field(default_factory=list)


class _Tree(HTMLParser):
    """A forgiving parse into nodes: an end tag closes up to its own open tag, a stray one is ignored."""

    def __init__(self, room: Nesting | None = None) -> None:
        super().__init__(convert_charrefs=True)
        self.room = room if room is not None else Nesting()
        self.root = _Node("root", {}, self.room)
        self.stack = [self.root]
        #: how many of each tag are open, so a stray end tag is known for one without a look at them all
        self._open: dict[str, int] = {}

    def read(self, html: str) -> _Node:
        """A whole page's tree."""
        self.room.page(html)
        self.feed(html)
        self.close()
        return self.root

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = _Node(tag, {k: v or "" for k, v in attrs}, self.room)
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)
            self._open[tag] = self._open.get(tag, 0) + 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack[-1].children.append(_Node(tag, {k: v or "" for k, v in attrs}, self.room))

    def handle_endtag(self, tag: str) -> None:
        if not self._open.get(tag):
            return
        closed = ""
        while closed != tag:
            closed = self.stack.pop().tag
            self._open[closed] -= 1

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def _walk(node: _Node) -> Iterator[_Node]:
    """Every node below ``node`` (not itself), in document order, however deep."""
    stack = [iter(node.children)]
    while stack:
        for c in stack[-1]:
            if isinstance(c, _Node):
                yield c
                stack.append(iter(c.children))
                break
        else:
            stack.pop()


def _is_block(child: _Node | str) -> bool:
    return isinstance(child, _Node) and child.tag in _BLOCK


def _wrap(text: str, mark: str) -> str:
    core = text.strip()
    if not core:
        return text
    lead, trail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()) :]
    return f"{lead}{mark}{core}{mark}{trail}"


def _inline(children: Iterable[_Node | str], pre: bool = False) -> str:
    out: list[str] = []
    for c in children:
        if isinstance(c, str):
            out.append(c if pre else re.sub(r"\s+", " ", c))
            continue
        tag = c.tag
        if tag == "br":
            out.append("\n")
        elif tag in ("strong", "b"):
            out.append(_wrap(_inline(c.children, pre), "**"))
        elif tag in ("em", "i"):
            out.append(_wrap(_inline(c.children, pre), "*"))
        elif tag in ("s", "strike", "del"):
            out.append(_wrap(_inline(c.children, pre), "~~"))
        elif tag == "code":
            out.append(_wrap(_inline(c.children, True), "`"))
        elif tag == "a":
            text = _inline(c.children, pre)
            href = c.attrs.get("href", "")
            out.append(f"[{text.strip()}]({href})" if href and text.strip() else text)
        elif tag == "img":
            src = c.attrs.get("src", "")
            out.append(f"![{c.attrs.get('alt', '')}]({src})" if src else "")
        elif tag in _BLOCK:
            out.append(" " + " ".join(_blocks(c)) + " ")
        else:
            out.append(_inline(c.children, pre))
        c.room.take(out[-1])
    return "".join(out)


def _clean(text: str) -> str:
    """Inline text with each line trimmed of the spaces HTML layout leaves."""
    return "\n".join(line.strip() for line in text.strip().split("\n"))


def _blocks(node: _Node) -> list[str]:
    """A container's children as Markdown blocks: runs of inline content are paragraphs."""
    out: list[str] = []
    run: list[_Node | str] = []

    def flush() -> None:
        text = _clean(_inline(run))
        if text:
            out.append(text)
        run.clear()

    for c in node.children:
        if not _is_block(c):
            run.append(c)
            continue
        flush()
        assert isinstance(c, _Node)
        block = _block(c)
        c.room.take(block)
        if block:
            out.append(block)
    flush()
    return out


def _indent(body: str, marker: str) -> str:
    first, *rest = body.split("\n")
    return "\n".join([marker + first, *[(" " * len(marker) + line) if line else "" for line in rest]])


def _block(node: _Node) -> str:
    tag = node.tag
    if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        text = _clean(_inline(node.children)).replace("\n", " ")
        return f"{'#' * int(tag[1])} {text}" if text else ""
    if tag == "hr":
        return "---"
    if tag == "pre":
        return "```\n" + _inline(node.children, True).strip("\n") + "\n```"
    if tag == "blockquote":
        inner = "\n\n".join(_blocks(node))
        return "\n".join("> " + line if line else ">" for line in inner.split("\n")) if inner else ""
    if tag in ("ul", "ol"):
        start = _int_id(node.attrs.get("start")) or 1
        lines = []
        for i, li in enumerate(c for c in node.children if isinstance(c, _Node) and c.tag == "li"):
            marker = f"{start + i}. " if tag == "ol" else "- "
            lines.append(_indent("\n".join(_blocks(li)), marker))
        return "\n".join(lines)
    if tag == "table":
        rows: list[list[str]] = []

        def walk(n: _Node) -> None:
            for c in n.children:
                if isinstance(c, _Node) and c.tag == "tr":
                    cells = [c2 for c2 in c.children if isinstance(c2, _Node) and c2.tag in ("td", "th")]
                    rows.append(
                        ["<br>".join(_blocks(cell)).replace("|", "\\|").replace("\n", "<br>") for cell in cells]
                    )
                elif isinstance(c, _Node):
                    walk(c)

        walk(node)
        width = max((len(r) for r in rows), default=0)
        if not width:
            return ""
        rows = pad_rows(rows, width)
        lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
        return "\n".join(lines + ["| " + " | ".join(r) + " |" for r in rows[1:]])
    return "\n\n".join(_blocks(node))


def html_to_markdown(html: str | None) -> str:
    """Kanka's entry HTML as Markdown; mentions (``[entity:N]``) are left as written. ``ValueError`` for HTML whose
    elements stand in one another so deep that its text would be written out many times over."""
    return _to_markdown(html, Nesting())


def _to_markdown(html: str | None, room: Nesting) -> str:
    return "\n\n".join(_blocks(_Tree(room).read(html))).strip() if html else ""


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModulePlan:
    """One export folder and what its entities became."""

    folder: str
    type: str
    entities: int
    #: ``proven`` (read on a real export), ``believed`` or ``untyped``
    status: str


@dataclass(frozen=True)
class Unplaced:
    """A key (or an attribute) not placed on a field, kept as ``kept_as``."""

    element: str
    key: str
    why: str
    kept_as: str


@dataclass(frozen=True)
class Unresolved:
    """A link or mention whose target is not an element of the folder."""

    element: str
    #: ``parent``, ``mention``, ``relationship '<text>'``, ``entityLocations``, ...
    where: str
    #: the Kanka id as written (an entity id, or a module row id for a row's foreign key)
    target: str
    why: str


@dataclass(frozen=True)
class Folded:
    """Exact copies on one entity folded into one."""

    element: str
    #: ``relationship``, ``post``, ``trait`` or ``attribute``
    what: str
    name: str
    copies: int


@dataclass(frozen=True)
class Picture:
    """An entity's picture (``image_uuid``), named on its element as ``x_kanka_image`` but not imported."""

    element: str
    uuid: str
    #: the upload's file in the export (``gallery/<uuid>.<ext>``); None when ``gallery/`` has no such upload
    path: str | None
    #: the upload's own file name (``<name>.<ext>``, from its JSON); None when there is no upload
    original: str | None
    #: the upload is not visible to all (``visibility_id`` not 1) and the element is: the uuid kept alone
    private: bool = False


@dataclass(frozen=True)
class Untagged:
    """An element that carries a tag (``entityTags``) and that the tag's Narrative does not link."""

    tag: str
    element: str
    why: str


@dataclass
class Hidden:
    """What the source hides, imported with ``hidden: true``: never dropped, never public."""

    #: entities marked private: elements carrying the mark
    entities: int = 0
    #: posts not visible to all on a visible entity: each its own hidden Narrative
    posts: int = 0
    #: relationships hidden on either side, or touching a hidden entity: hidden Relations
    relationships: int = 0
    #: on a visible entity, held in its hidden-details Narrative
    traits: int = 0
    personality: int = 0
    attributes: int = 0
    links: int = 0
    #: hidden-details Narratives made (one per visible entity with any of the four above)
    details: int = 0


@dataclass
class ImportReport:
    source: Path
    world: dict[str, Any]
    counts: dict[str, int] = field(default_factory=dict)
    modules: list[ModulePlan] = field(default_factory=list)
    unplaced: list[Unplaced] = field(default_factory=list)
    #: relation text -> Relation elements made for it
    relations: dict[str, int] = field(default_factory=dict)
    folded: list[Folded] = field(default_factory=list)
    unresolved: list[Unresolved] = field(default_factory=list)
    hidden: Hidden = field(default_factory=Hidden)
    #: names of the entities made within STARTER_WINDOW seconds of the campaign (imported all the same)
    possibly_starter: list[str] = field(default_factory=list)
    #: element ids of those among them that nobody has changed since: Kanka's own examples, still as it made them
    untouched_starter: list[str] = field(default_factory=list)
    #: uploads read in ``gallery/`` (one JSON each), and how many of them an entity names
    uploads: int = 0
    uploads_named: int = 0
    #: pictures named on an element and not imported, in the elements' order
    pictures: list[Picture] = field(default_factory=list)
    #: carriers of a tag its Narrative does not link (a hidden element under a visible tag, a type with no field)
    untagged: list[Untagged] = field(default_factory=list)
    #: names made here, not taken whole from the export: a ``MADE_NAMES`` kind -> its elements, in declared order
    made_names: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: where the folder was written; None for a plan
    out: Path | None = None

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def render(self) -> str:
        """The report in prose, one finding a line; its wording is the data file's ``report``."""
        r = _REPORT
        lines: list[str] = Said(cut=True)
        name = self.world.get("name", "")
        by_type = ", ".join(f"{t} {n}" for t, n in sorted(self.counts.items()))
        lines.append(
            r["head"].format(source=self.source, name=name, total=self.total, by_type=by_type or r["head_none"])
        )
        if self.modules:
            lines.append(r["modules"])
            for m in self.modules:
                how = r["how"][m.status].format(supertype=UNTYPED_SUPERTYPE, folder=m.folder)
                lines.append(r["module"].format(folder=m.folder, entities=m.entities, type=m.type, how=how))
        if self.relations:
            listed = ", ".join(f"{t!r} {n}" for t, n in sorted(self.relations.items()))
            lines.append(r["relations"].format(n=sum(self.relations.values()), listed=listed))
        if self.folded:
            lines.append(r["folded"].format(n=len(self.folded)))
            lines += (
                r["fold"].format(element=f.element, copies=f.copies, what=f.what, name=f.name) for f in self.folded
            )
        if self.possibly_starter:
            listed = ", ".join(repr(n) for n in self.possibly_starter)
            lines.append(r["starter"].format(window=STARTER_WINDOW, listed=listed))
        h = self.hidden

        def counted(n: int, pair: list[str]) -> str:
            return f"{n} {pair[0] if n == 1 else pair[1]}"

        said = [counted(getattr(h, k), pair) for k, pair in r["hidden_elements"].items() if getattr(h, k)]
        inside = [counted(getattr(h, k), pair) for k, pair in r["hidden_held"].items() if getattr(h, k)]
        if inside:
            said.append(r["hidden_details"][0 if h.details == 1 else 1].format(n=h.details, held=", ".join(inside)))
        if said:
            lines.append(r["hidden"].format(said="; ".join(said)))
        if self.untagged:
            lines.append(r["untagged"].format(n=len(self.untagged)))
            lines += (r["untag"].format(tag=u.tag, element=u.element, why=u.why) for u in self.untagged)
        if self.uploads:
            lines.append(r["uploads"][0 if self.uploads == 1 else 1].format(n=self.uploads, named=self.uploads_named))
        if self.pictures:
            lines.append(r["pictures"].format(n=len(self.pictures)))
            for p in self.pictures:
                if p.private:
                    lines.append(r["picture_private"].format(element=p.element, uuid=p.uuid))
                elif p.path is None:
                    lines.append(r["picture_missing"].format(element=p.element, uuid=p.uuid))
                else:
                    line = r["picture_original"] if p.original else r["picture"]
                    lines.append(line.format(element=p.element, path=p.path, original=p.original))
        if self.unplaced:
            lines.append(r["unplaced"].format(n=len(self.unplaced)))
            lines += (
                r["unplaced_item"].format(element=u.element, key=u.key, why=u.why, kept_as=u.kept_as)
                for u in self.unplaced
            )
        if self.unresolved:
            lines.append(r["unresolved"].format(n=len(self.unresolved)))
            lines += (
                r["unresolved_item"].format(element=u.element, where=u.where, target=u.target, why=u.why)
                for u in self.unresolved
            )
        lines += _lines(MADE_NAMES, self.made_names)
        if self.notes:
            lines.append(r["notes"].format(n=len(self.notes)))
            lines += (r["note"].format(note=n) for n in self.notes)
        lines.append(r["wrote"].format(out=self.out) if self.out is not None else r["plan"])
        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# The import
# ---------------------------------------------------------------------------


@dataclass
class _Item:
    """One entity's element being built."""

    folder: str
    path: str
    row: dict[str, Any]
    ent: dict[str, Any]
    entity_id: int
    etype: str
    eid: str
    name: str
    typed: bool
    fields: dict[str, Any] = field(default_factory=dict)
    ext: dict[str, Any] = field(default_factory=dict)
    taken: set[str] = field(default_factory=set)
    #: where the search for a free number ended, by key (``_free_key``)
    numbers: dict[str, int] = field(default_factory=dict)
    mentions: list[str] = field(default_factory=list)
    #: the entity is private: its element carries ``hidden: true``, whole
    hidden: bool = False
    #: on a visible entity, what the source hides: heading -> lines, and extension keys
    secret: dict[str, list[str]] = field(default_factory=dict)
    secret_ext: dict[str, Any] = field(default_factory=dict)
    secret_mentions: list[str] = field(default_factory=list)


class _Importer:
    def __init__(self, files: Mapping[str, Callable[[], bytes]], source: Path, notes: list[str]) -> None:
        self.files = files
        counted = Said(notes)
        self.room = Nesting()
        self.said = counted.take
        self.report = ImportReport(source=source, world={}, notes=counted)
        self.campaign: dict[str, Any] = {}
        self.items: list[_Item] = []
        self.by_entity: dict[int, _Item] = {}
        #: (folder, module row id) -> item: what a row's foreign key names
        self.by_row: dict[tuple[str, int], _Item] = {}
        self.relations: list[dict[str, Any]] = []
        #: hidden Narratives: one per private post, one per entity's hidden details
        self.narratives: list[dict[str, Any]] = []
        #: element id -> the MADE_NAMES kind of the name it was given, for the report's count
        self._named: dict[str, str] = {}
        #: gallery/: upload uuid -> (its JSON's path without ``.json``, the JSON); the uuids an entity names
        self.uploads: dict[str, tuple[str, dict[str, Any]]] = {}
        self.named_uploads: set[str] = set()
        self._unplaced_seen: set[Unplaced] = set()

    def _json(self, rel: str) -> Any:
        data = self.files[rel]()  # what cannot be unpacked, or is too much, ends the import
        try:
            return _outside_json.loads(data.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as exc:
            self.report.notes.append(_NOTE["not_json"].format(rel=rel, error=type(exc).__name__))
            return None

    def _id(self, *parts: str) -> str:
        return _uuid(":".join(("kanka", str(self.campaign.get("id")), *parts)))

    # -- pass 1: every entity, with its type and id ---------------------------

    def collect(self) -> None:
        campaign = self._json(_CAMPAIGN) if _CAMPAIGN in self.files else None
        if not isinstance(campaign, dict) or _empty(campaign.get("id")):
            raise ValueError(_DATA["errors"]["no_campaign"].format(source=self.report.source))
        self.campaign = campaign
        info = self._json(_INFO) if _INFO in self.files else None
        if isinstance(info, dict):
            version = info.get("export_version")
            self.report.notes.append(
                _NOTE["version"].format(kanka_version=info.get("kanka_version"), version=version)
                + (
                    ""
                    if str(version) in _PROVEN_VERSIONS
                    else _NOTE["version_unproven"].format(proven=" and ".join(_PROVEN_VERSIONS))
                )
            )
        born = _when(campaign.get("created_at"))
        plans: dict[str, int] = {}
        for n, rel in enumerate(sorted(self.files), 1):
            tick("open", n, len(self.files))
            parts = rel.split("/")
            if len(parts) == 1:
                if rel not in _ROOT_FILES:
                    self.report.notes.append(_NOTE["root_file"].format(rel=rel))
                continue
            folder = parts[0]
            if folder == _SETTINGS:
                self._setting(rel)
                continue
            if folder == _GALLERY:
                self._upload(rel, parts)
                continue
            if len(parts) != 2 or not rel.lower().endswith(".json"):
                self.report.notes.append(_NOTE["not_entity_file"].format(rel=rel))
                continue
            row = self._json(rel)
            if row is None:
                continue
            ent = row.get("entity") if isinstance(row, dict) else None
            entity_id = _int_id(ent.get("id")) if isinstance(ent, dict) else None
            if not isinstance(row, dict) or not isinstance(ent, dict) or entity_id is None:
                self.report.notes.append(_NOTE["no_entity"].format(rel=rel))
                continue
            m = _FILE_ID.search(rel)
            if m is not None and int(m["id"]) != entity_id:
                self.report.notes.append(_NOTE["filename_id"].format(rel=rel, entity_id=entity_id))
            if entity_id in self.by_entity:
                self.report.notes.append(_NOTE["second_file"].format(rel=rel, entity_id=entity_id))
                continue
            name = str(ent.get("name") or row.get("name") or "").strip() or _WORDS["untitled"].format(
                entity_id=entity_id
            )
            etype = MODULE_TYPES.get(folder, _UNTYPED)
            item = _Item(
                folder, rel, row, ent, entity_id, etype, self._id(str(entity_id)), name, folder in MODULE_TYPES
            )
            if not str(ent.get("name") or row.get("name") or "").strip():
                self._named[item.eid] = "untitled-entity"
            if _on(ent.get("is_private")) or _on(row.get("is_private")):
                item.hidden = True
                self.report.hidden.entities += 1
            self.items.append(item)
            self.by_entity[entity_id] = item
            row_id = _int_id(row.get("id"))
            if row_id is not None:
                self.by_row[(folder, row_id)] = item
            plans[folder] = plans.get(folder, 0) + 1
            made = _when(ent.get("created_at"))
            if born is not None and made is not None and 0 <= (made - born).total_seconds() <= STARTER_WINDOW:
                self.report.possibly_starter.append(name)
                changed = [_when(ent.get("updated_at")), _when(row.get("updated_at"))]
                if changed[0] is not None and all(
                    c is None or (c - born).total_seconds() <= STARTER_WINDOW for c in changed
                ):
                    self.report.untouched_starter.append(item.eid)
        for folder, n in sorted(plans.items()):
            status = "proven" if folder in PROVEN_MODULES else "believed" if folder in MODULE_TYPES else "untyped"
            self.report.modules.append(ModulePlan(folder, MODULE_TYPES.get(folder, _UNTYPED), n, status))

    def _setting(self, rel: str) -> None:
        data = self._json(rel)
        if rel == _CUSTOM_MODULES and data:
            self.report.notes.append(_NOTE["custom_modules"].format(rel=rel))
        elif rel not in _SETTINGS_FILES:
            self.report.notes.append(_NOTE["settings_file"].format(rel=rel))

    def _upload(self, rel: str, parts: list[str]) -> None:
        """One file of ``gallery/``: an upload's JSON is read; its image (and anything else) is left."""
        if len(parts) != 2 or not rel.lower().endswith(".json"):
            return
        data = self._json(rel)
        if not isinstance(data, dict):
            return
        stem = rel[: -len(".json")]
        key = str(data.get("id") or "").strip() or parts[1][: -len(".json")]
        self.uploads.setdefault(key, (stem, data))
        self.report.uploads = len(self.uploads)

    # -- pass 2: fields, links, text -----------------------------------------

    def fill(self) -> None:
        for n, item in enumerate(self.items, 1):
            tick("convert", n, len(self.items))
            self._fill(item)
        self._memberships()
        self._tags()
        for item in self.items:
            self._details(item)
        self._relationships()

    def _unplaced(self, item: _Item, key: str, why: str, kept_as: str) -> None:
        u = Unplaced(item.name, key, why, kept_as)
        if u not in self._unplaced_seen:
            self._unplaced_seen.add(u)
            self.report.unplaced.append(u)

    def _keep(self, item: _Item, key: str, value: Any, why: str) -> None:
        """Keep a value as ``x_kanka_<key>`` (``_2`` and on when taken) and report it."""
        base = f"{EXT_PREFIX}{_norm(key) or 'value'}"
        ext = _free_key(item.taken, item.numbers, base)
        item.taken.add(ext)
        item.ext[ext] = value
        self._unplaced(item, key, why, ext)

    def _own(self, item: _Item, key: str, value: Any) -> None:
        """One of the door's own extension keys (not reported: the docstring names them)."""
        ext = f"{EXT_PREFIX}{key}"
        item.taken.add(ext)
        item.ext[ext] = value

    @staticmethod
    def _why_missing(entity_id: int | None) -> str:
        return _WHY["no_entity"]

    def _fold(self, item: _Item, what: str, rows: list[dict[str, Any]], name_key: str = "name") -> list[dict[str, Any]]:
        """Exact copies kept once, the first in order; each fold reported."""
        seen: dict[str, int] = {}
        kept: list[dict[str, Any]] = []
        copies: list[int] = []
        for row in rows:
            key = _content(row)
            if key in seen:
                copies[seen[key]] += 1
                continue
            seen[key] = len(kept)
            kept.append(row)
            copies.append(1)
        for row, n in zip(kept, copies, strict=True):
            if n > 1:
                self.report.folded.append(Folded(item.name, what, str(row.get(name_key) or ""), n))
        return kept

    def _text(self, item: _Item, html: Any, mentions: list[str] | None = None, *, shown: bool = True) -> str:
        """Entry HTML as Markdown, mentions as links to their elements (``_written``)."""
        return self._written(item, html, mentions, shown=shown)[1]

    def _written(
        self, item: _Item, html: Any, mentions: list[str] | None = None, *, shown: bool = True
    ) -> tuple[str, str]:
        """Entry HTML as Markdown twice, mentions as names and as links (their elements collected into
        ``mentions``, else the item's), unresolved ones as written (reported). ``shown``: the text is the
        element's own; else it is for a hidden Narrative beside it, which may link the element and a hidden one."""
        md = _to_markdown(html if isinstance(html, str) else None, self.room)
        into = item.mentions if mentions is None else mentions
        found: list[Mention] = []
        for m in _mentions_in(md):
            target = self.by_entity.get(int(m["id"]))
            if target is None:
                self.report.unresolved.append(
                    Unresolved(item.name, _WHERE["mention"], m["id"], self._why_missing(int(m["id"])))
                )
                continue
            if target is not item and target.eid not in into:
                into.append(target.eid)
            secret = shown and not item.hidden and target.hidden
            if secret:
                self.report.notes.append(_NOTE["mentions_hidden"].format(element=item.name, target=target.name))
            linked = not secret and not (shown and target is item)
            found.append(
                Mention(
                    m.start(),
                    m.end(),
                    self.said(m["text"] or target.name),
                    element_target(target.etype, target.eid) if linked else None,
                )
            )
        return write_mentions(md, found)

    def _hide(self, item: _Item, heading: str, line: str) -> None:
        """A line of what the source hides on a visible entity, for its hidden-details Narrative."""
        item.secret.setdefault(heading, []).append(line)

    def _fill(self, item: _Item) -> None:
        row, ent = item.row, item.ent
        item.taken |= {f"{EXT_PREFIX}{k}" for k in ("id", "entity_id", "module", "parent", "mentions")}
        self._own(item, "id", row.get("id"))
        self._own(item, "entity_id", item.entity_id)
        self._own(item, "module", item.folder)
        kind = ent.get("type") if not _empty(ent.get("type")) else row.get("type")
        if item.typed:
            if not _empty(kind):
                item.fields["supertype"] = str(kind)
        else:
            item.fields["supertype"] = UNTYPED_SUPERTYPE
            item.fields["subtype"] = item.folder
            if not _empty(kind):
                self._keep(item, "type", kind, _WHY["untyped_type"])
        self._parent(item)
        self._image(item)

        # text: the entry, then the posts
        parts: list[str] = []
        entry = ent.get("entry") if not _empty(ent.get("entry")) else row.get("entry")
        text = self._text(item, entry)
        if text:
            parts.append(text)
        if not _empty(row.get("entry")) and not _empty(ent.get("entry")) and row.get("entry") != ent.get("entry"):
            self._keep(item, "entry", row.get("entry"), _WHY["entry_differs"])
        parts += self._posts(item)
        body = "\n\n".join(parts)
        if body:
            item.fields["story" if item.etype == "narrative" and item.folder in _STORY_MODULES else "description"] = (
                body
            )

        if item.etype == "character":
            self._character(item)
        self._places(item)
        self._attributes(item)
        if item.folder != _ORGANISATIONS and not _empty(row.get("members")):  # organisations: _memberships
            self._keep(item, "members", row.get("members"), _WHY["members_elsewhere"])
        if not _empty(row.get("pivotMembers")):
            self._keep(item, "pivotMembers", row.get("pivotMembers"), _WHY["pivot_members"])
        self._generic(item)

    def _parent(self, item: _Item) -> None:
        # A child's entity.parent_id is the parent's entity.id (the number in the
        # parent's filename), never its entity.entity_id, which is the parent's module row id.
        raw = item.ent.get("parent_id")
        pid = _int_id(raw)
        if pid is None:
            if not _empty(raw):
                self._keep(item, "parent_id", raw, _WHY["parent_not_id"])
            return
        parent = self.by_entity.get(pid)
        if parent is None:
            self.report.unresolved.append(Unresolved(item.name, _WHERE["parent"], str(pid), self._why_missing(pid)))
            self._keep(item, "parent_id", pid, _WHY["parent_missing"])
            return
        self._own(item, "parent", parent.eid)
        pfield = _PARENT_FIELD.get(item.etype)
        if pfield and parent.etype == item.etype:
            item.fields[pfield] = parent.eid

    def _image(self, item: _Item) -> None:
        """``image_uuid`` names an upload in ``gallery/``: its uuid, name and ext kept as ``x_kanka_image``.
        The picture itself is not imported (an ``image_url`` is a URL); the report names it."""
        raw = item.ent.get("image_uuid") if not _empty(item.ent.get("image_uuid")) else item.row.get("image_uuid")
        if _empty(raw):
            return
        key = str(raw).strip()
        found = self.uploads.get(key)
        if found is None:
            self._own(item, "image", {"uuid": key})
            self.report.pictures.append(Picture(item.name, key, None, None))
            return
        stem, data = found
        self.named_uploads.add(key)
        self.report.uploads_named = len(self.named_uploads)
        if not item.hidden and not _public(data.get("visibility_id")):
            # an upload not visible to all, on a visible element: its name and file stay out of it
            self._own(item, "image", {"uuid": key})
            self.report.pictures.append(Picture(item.name, key, None, None, private=True))
            return
        image: dict[str, Any] = {"uuid": key}
        for k in ("name", "ext"):
            if not _empty(data.get(k)):
                image[k] = data[k]
        self._own(item, "image", image)
        ext = data.get("ext")
        path = f"{stem}.{ext}" if not _empty(ext) else stem
        original = ".".join(str(data[k]) for k in ("name", "ext") if not _empty(data.get(k))) or None
        self.report.pictures.append(Picture(item.name, key, path, original))

    def _posts(self, item: _Item) -> list[str]:
        posts = [p for p in item.ent.get("posts") or [] if isinstance(p, dict)]
        posts.sort(
            key=lambda p: (p.get("position") is None, _int_id(p.get("position")) or 0, _int_id(p.get("id")) or 0)
        )
        posts = self._fold(item, "post", posts)
        out: list[str] = []
        meta: list[dict[str, Any]] = []
        for p in posts:
            name = str(p.get("name") or "").strip() or _WORDS["post"]
            if not item.hidden and not _public(p.get("visibility_id")):
                self._post_narrative(item, p, name)
                continue
            text = self._text(item, p.get("entry"))
            out.append(f"## {name}\n\n{text}" if text else f"## {name}")
            extra = {k: p[k] for k in _POST_KEPT if _on(p.get(k))}
            settings = p.get("settings")
            if isinstance(settings, dict) and any(k not in _POST_DISPLAY for k in settings):
                extra["settings"] = settings  # "collapsed" is how the page shows the post, not content
            if not _public(p.get("visibility_id")):
                extra["visibility_id"] = p.get("visibility_id")
            if extra:
                meta.append({"name": name, **extra})
        if meta:
            self._keep(item, "posts_meta", meta, _WHY["posts_meta"])
        return out

    @staticmethod
    def _link_back(fields: dict[str, Any], item: _Item) -> None:
        """A Narrative's link to the entity it came from: Narrative's field for the entity's type."""
        if item.etype == "narrative":
            fields["parent_narrative"] = item.eid
        elif item.etype in _NARRATIVE_FIELD_FOR:
            fields[_NARRATIVE_FIELD_FOR[item.etype]] = [item.eid]

    def _hidden_narrative(
        self, key: str, name: str, story: str, item: _Item, ext: dict[str, Any], mentions: list[str]
    ) -> None:
        fields: dict[str, Any] = {"story": story} if story else {}
        self._link_back(fields, item)
        body: dict[str, Any] = {"type": "narrative", "id": self._id(key), "name": name, "hidden": True}
        for fname in FIELD_KINDS["narrative"]:
            if fname in fields:
                body[fname] = fields[fname]
        body[f"{EXT_PREFIX}parent"] = item.eid
        body.update(ext)
        if mentions:
            body[f"{EXT_PREFIX}mentions"] = mentions
        self.narratives.append(body)

    def _post_narrative(self, item: _Item, p: dict[str, Any], name: str) -> None:
        """A post the source hides on a visible entity: its own Narrative, hidden, linked to the entity."""
        mentions: list[str] = []
        text = self._text(item, p.get("entry"), mentions, shown=False)
        ext: dict[str, Any] = {f"{EXT_PREFIX}id": p.get("id"), f"{EXT_PREFIX}module": "posts"}
        ext[f"{EXT_PREFIX}visibility_id"] = p.get("visibility_id")
        for k in _POST_KEPT:
            if _on(p.get(k)):
                ext[f"{EXT_PREFIX}{k}"] = p[k]
        self._hidden_narrative(f"post:{p.get('id')}", name, text, item, ext, mentions)
        if not str(p.get("name") or "").strip():
            self._named[self._id(f"post:{p.get('id')}")] = "untitled-post"
        self.report.hidden.posts += 1

    def _details(self, item: _Item) -> None:
        """The hidden-details Narrative of a visible entity, when the source hides any of its details."""
        if not item.secret and not item.secret_ext:
            return
        story = "\n\n".join(f"## {h}\n\n" + "\n".join(lines) for h, lines in item.secret.items())
        ext = {f"{EXT_PREFIX}entity_id": item.entity_id, **item.secret_ext}
        self._hidden_narrative(
            f"hidden:{item.entity_id}",
            _WORDS["hidden_details"].format(name=item.name),
            story,
            item,
            ext,
            item.secret_mentions,
        )
        self._named[self._id(f"hidden:{item.entity_id}")] = "hidden-details"
        self.report.hidden.details += 1

    def _character(self, item: _Item) -> None:
        row = item.row
        traits = [t for t in row.get("character_traits") or [] if isinstance(t, dict)]
        traits = self._fold(item, "trait", traits)
        personality_hidden = row.get("is_personality_visible") is not None and not _on(
            row.get("is_personality_visible")
        )
        sections: dict[int, list[str]] = {}
        other: list[dict[str, Any]] = []
        for t in traits:
            section = _int_id(t.get("section_id"))
            private = _on(t.get("is_private"))
            if not item.hidden and (private or (section == _PERSONALITY and personality_hidden)):
                entry = self._text(item, t.get("entry"), item.secret_mentions, shown=False)
                heading = _TRAIT_SECTIONS.get(section or 0, {}).get("heading", _WORDS["traits_heading"])
                self._hide(item, heading, f"{str(t.get('name') or '').strip()}: {entry}".strip())
                if private:
                    self.report.hidden.traits += 1
                else:
                    self.report.hidden.personality += 1
                continue
            line = f"{str(t.get('name') or '').strip()}: {self._text(item, t.get('entry'))}".strip()
            if section is not None and section in _TRAIT_SECTIONS:
                sections.setdefault(section, []).append(line)
            else:
                other.append({"name": t.get("name"), "entry": t.get("entry"), "section_id": t.get("section_id")})
        ent = row.get("entity")
        status = _int_id(ent.get("status_id")) if isinstance(ent, dict) else None
        dead = _on(row.get("is_dead")) or status in _DEAD_STATUS_IDS
        for section, to in _TRAIT_SECTIONS.items():
            text = "\n".join(sections.get(section, []))
            if dead and to["field"] == _DECEASED_FIELD:
                text = f"{_WORDS['deceased']}{text}".rstrip()
            if text:
                item.fields[to["field"]] = text
        if other:
            self._keep(item, "traits", other, _WHY["traits_other"])
        for lst in _CHARACTER_LISTS:
            key, id_key, folder, fname, row_key = lst["key"], lst["id_key"], lst["folder"], lst["field"], lst["row_key"]
            assert key is not None and id_key is not None and folder is not None and fname is not None
            ids = self._list(item, key, id_key)
            if row_key is not None and _int_id(row.get(row_key)) is not None:
                ids.append(row[row_key])
            self._link_rows(item, fname, folder, ids, key)

    def _list(self, item: _Item, key: str, id_key: str) -> list[Any]:
        """The ids a row's list names (``[{"race_id": 3}, ...]`` or ``[3, ...]``); the list kept when it says more."""
        row = item.row
        ids: list[Any] = []
        more = False
        for x in row.get(key) or []:
            if isinstance(x, dict):
                if _on(x.get("is_private")) and not item.hidden:
                    item.secret_ext.setdefault(f"{EXT_PREFIX}{_norm(key)}", []).append(x)
                    self.report.hidden.links += 1
                    continue
                ids.append(x.get(id_key))
                if any(not _empty(v) and k not in (id_key, "id", "is_private", *_NOT_CONTENT) for k, v in x.items()):
                    more = True
            else:
                ids.append(x)
        if more:
            shown = [
                x for x in row.get(key) or [] if item.hidden or not (isinstance(x, dict) and _on(x.get("is_private")))
            ]
            self._keep(item, key, shown, _WHY["list_more"])
        return ids

    def _link_rows(self, item: _Item, fname: str, folder: str, raw_ids: list[Any], where: str) -> None:
        """Module row ids of ``folder`` onto the multi-link ``fname``."""
        eids: list[str] = []
        for raw in raw_ids:
            rid = _int_id(raw)
            target = self.by_row.get((folder, rid)) if rid is not None else None
            if target is None:
                self.report.unresolved.append(
                    Unresolved(item.name, where, str(raw), _WHY["no_row"].format(folder=folder))
                )
            elif target.eid not in eids:
                eids.append(target.eid)
        if eids:
            links = item.fields.setdefault(fname, [])
            links += [e for e in eids if e not in links]

    def _places(self, item: _Item) -> None:
        raw = [x.get("location_id") if isinstance(x, dict) else x for x in item.ent.get("entityLocations") or []]
        if _int_id(item.row.get("location_id")) is not None:
            raw.append(item.row["location_id"])
        eids: list[str] = []
        for r in raw:
            rid = _int_id(r)
            target = self.by_row.get(("locations", rid)) if rid is not None else None
            if target is None:
                self.report.unresolved.append(
                    Unresolved(item.name, "entityLocations", str(r), _WHY["no_locations_row"])
                )
            elif target.eid not in eids:
                eids.append(target.eid)
        if not eids:
            return
        kinds = FIELD_KINDS[item.etype]
        if kinds.get("location") == "single_link" and LINK_TARGETS[item.etype].get("location") == "location":
            item.fields["location"] = eids[0]
            if len(eids) > 1:
                self._keep(item, "locations", eids, _WHY["locations_one"])
        elif kinds.get("locations") == "multi_link" and LINK_TARGETS[item.etype].get("locations") == "location":
            item.fields["locations"] = eids
        else:
            self._keep(item, "locations", eids, _WHY["no_location_field"].format(type=item.etype))

    def _attributes(self, item: _Item) -> None:
        attrs = [a for a in item.ent.get("entityAttributes") or [] if isinstance(a, dict)]
        all_private = _on(item.ent.get("is_attributes_private"))
        for a in self._fold(item, "attribute", attrs):
            if not item.hidden and (all_private or _on(a.get("is_private")) or _on(a.get("is_hidden"))):
                raw = a.get("value")
                if _empty(raw) or not str(a.get("name") or "").strip():
                    continue  # a name with no value (a section heading) carries nothing
                value = self._text(item, str(raw), item.secret_mentions, shown=False) if isinstance(raw, str) else raw
                self._hide(item, _WORDS["attributes_heading"], f"{str(a.get('name')).strip()}: {value}")
                self.report.hidden.attributes += 1
                continue
            self._attribute(item, a)

    def _attribute(self, item: _Item, a: dict[str, Any]) -> None:
        key = str(a.get("name") or "").strip()
        raw = a.get("value")
        if _empty(raw) or not key:
            return  # a name with no value (a section heading) carries nothing
        before = list(item.mentions)
        # links only in a field a reader draws; kept as an extension, the value holds its mentions as names
        kept, text = self._written(item, raw) if isinstance(raw, str) else (raw, raw)
        fname = _FIELD_BY_LOWER[item.etype].get(_norm(key))
        if fname is None:
            why = _WHY["no_field"].format(type=item.etype, field=_norm(key))
        elif fname in ("name", "supertype", "subtype") or fname in item.fields:
            why = _WHY["already_set"].format(field=fname)
        else:
            kind = FIELD_KINDS[item.etype][fname]
            if kind == "text":
                item.fields[fname] = str(text if is_markdown_field(item.etype, fname) else kept)
                return
            if kind == "integer":
                if isinstance(raw, int) or (isinstance(raw, str) and _INT.fullmatch(raw)):
                    item.fields[fname] = int(raw)
                    return
                why = _WHY["not_integer"].format(field=fname)
            else:
                target_type = LINK_TARGETS[item.etype][fname]
                said = str(raw)
                found = list(_mentions_in(said))
                ids = [int(m["id"]) for m in found]
                ends = [0, *(m.end() for m in found)]
                rest = "".join(said[a:b] for a, b in zip(ends, [*(m.start() for m in found), len(said)], strict=True))
                rest = rest.strip(" ,;\n")
                hits = [self.by_entity.get(i) for i in ids]
                if not ids or rest:
                    why = _WHY["not_mentions"].format(field=fname, target=target_type)
                elif any(h is None or h.etype != target_type for h in hits):
                    why = _WHY["mention_not_found"].format(field=fname, target=target_type)
                elif kind == "single_link" and len(set(ids)) > 1:
                    why = _WHY["links_one"].format(field=fname, n=len(set(ids)))
                else:
                    eids = list(dict.fromkeys(h.eid for h in hits if h is not None))
                    item.fields[fname] = eids[0] if kind == "single_link" else eids
                    item.mentions[:] = before
                    return
        self._keep(item, key, kept, why)

    def _generic(self, item: _Item) -> None:
        """Every key of the row and the entity not read above, kept as ``x_kanka_<key>``."""
        for where, data, handled in (("row", item.row, _ROW_HANDLED), ("entity", item.ent, _ENTITY_HANDLED)):
            for key, value in data.items():
                if key in handled or key in _NOT_KEPT_KEYS or _empty(value):
                    continue
                if key in _KEPT_WHEN_TRUE and not _on(value):
                    continue
                self._keep(item, key, value, _WHY["no_field_for_key"].format(where=where, key=key))

    # -- links that need every element ---------------------------------------

    def _memberships(self) -> None:
        for org in self.items:
            if org.folder != _ORGANISATIONS:
                continue
            for m in org.row.get("members") or []:
                cid = _int_id(m.get("character_id")) if isinstance(m, dict) else _int_id(m)
                if isinstance(m, dict) and _on(m.get("is_private")) and not org.hidden:
                    org.secret_ext.setdefault(f"{EXT_PREFIX}members", []).append(m)
                    self.report.hidden.links += 1
                    continue
                member = self.by_row.get(("characters", cid)) if cid is not None else None
                if member is None:
                    self.report.unresolved.append(Unresolved(org.name, "members", str(cid), _WHY["no_characters_row"]))
                    continue
                links = member.fields.setdefault("institutions", [])
                if org.eid not in links:
                    links.append(org.eid)
            members = [
                m
                for m in org.row.get("members") or []
                if org.hidden or not (isinstance(m, dict) and _on(m.get("is_private")))
            ]
            if any(
                isinstance(m, dict)
                and any(
                    not _empty(v)
                    for k, v in m.items()
                    if k not in ("id", "character_id", "organisation_id", "is_private", *_NOT_CONTENT)
                )
                for m in members
            ):
                self._keep(org, "members", members, _WHY["member_role"])

    def _tags(self) -> None:
        """A tag's Narrative links each element that carries it (``entityTags``, whose ``tag_id`` is the
        tags row's id), in Narrative's field for the element's type, tags and carriers in entity id order.
        A visible tag never links a hidden element."""
        carried: dict[int, dict[int, _Item]] = {}
        for item in self.items:
            for t in item.ent.get("entityTags") or []:
                raw = t.get("tag_id") if isinstance(t, dict) else t
                rid = _int_id(raw)
                tag = self.by_row.get(("tags", rid)) if rid is not None else None
                if tag is None:
                    self.report.unresolved.append(Unresolved(item.name, "entityTags", str(raw), _WHY["no_tags_row"]))
                    continue
                carried.setdefault(tag.entity_id, {})[item.entity_id] = item
        for tag_id in sorted(carried):
            tag = self.by_entity[tag_id]
            for _, item in sorted(carried[tag_id].items()):
                if item.hidden and not tag.hidden:
                    why = _WHY["tag_hidden"]
                    self.report.untagged.append(Untagged(tag.name, item.name, why))
                    continue
                fname = _NARRATIVE_FIELD_FOR.get(item.etype)
                if fname is None:
                    why = _WHY["tag_no_field"].format(type=item.etype)
                    self.report.untagged.append(Untagged(tag.name, item.name, why))
                    continue
                links = tag.fields.setdefault(fname, [])
                if item.eid not in links:
                    links.append(item.eid)

    def _relationships(self) -> None:
        rows: dict[int, tuple[_Item, dict[str, Any]]] = {}
        for item in self.items:
            for rel in item.ent.get("relationships") or []:
                rid = _int_id(rel.get("id")) if isinstance(rel, dict) else None
                if rid is None or not isinstance(rel, dict):
                    continue
                rows[rid] = (item, rel)
        units: list[tuple[int, _Item, dict[str, Any], dict[str, Any] | None]] = []
        used: set[int] = set()
        for rid in sorted(rows):
            if rid in used:
                continue
            item, rel = rows[rid]
            mid = _int_id(rel.get("mirror_id"))
            pair = rows.get(mid) if mid is not None else None
            if mid is not None and pair is not None and _int_id(pair[1].get("mirror_id")) == rid and mid not in used:
                used |= {rid, mid}
                units.append((rid, item, rel, pair[1]))
            else:
                used.add(rid)
                if mid is not None and mid not in rows:
                    self.report.notes.append(
                        _NOTE["mirror_missing"].format(relation=rel.get("relation"), element=item.name, mirror=mid)
                    )
                units.append((rid, item, rel, None))
        # fold exact copies: the same owner, target, text and every other field, on both sides
        seen: dict[str, int] = {}
        kept: list[tuple[int, _Item, dict[str, Any], dict[str, Any] | None]] = []
        copies: list[int] = []
        for unit in units:
            _, item, rel, mirror = unit
            key = _content(rel) + "|" + (_content(mirror) if mirror is not None else "")
            if key in seen:
                copies[seen[key]] += 1
                continue
            seen[key] = len(kept)
            kept.append(unit)
            copies.append(1)
        for (_, item, rel, _m), n in zip(kept, copies, strict=True):
            if n > 1:
                self.report.folded.append(Folded(item.name, "relationship", str(rel.get("relation") or ""), n))
        for rid, item, rel, mirror in kept:
            self._relation(rid, item, rel, mirror)

    def _relation(self, rid: int, owner: _Item, rel: dict[str, Any], mirror: dict[str, Any] | None) -> None:
        text = str(rel.get("relation") or "").strip()
        tid = _int_id(rel.get("target_id"))
        target = self.by_entity.get(tid) if tid is not None else None
        if target is None:
            self.report.unresolved.append(
                Unresolved(
                    owner.name,
                    _WHERE["relationship"].format(text=text),
                    str(rel.get("target_id")),
                    self._why_missing(tid),
                )
            )
            return
        name = text or _WORDS["relationship"]
        if not text:
            self.report.notes.append(_NOTE["no_text"].format(owner=owner.name, target=target.name, name=name))
        fields: dict[str, Any] = {}
        if owner.etype == "character":
            fields["actor"] = owner.eid
        for end in (owner, target) if owner.etype != "character" else (target,):
            fname = _RELATION_FIELD_FOR.get(end.etype)
            if fname is None:
                self.report.notes.append(
                    _NOTE["no_relation_field"].format(name=name, owner=owner.name, type=end.etype, end=end.name)
                )
                continue
            links = fields.setdefault(fname, [])
            if end.eid not in links:
                links.append(end.eid)
        body: dict[str, Any] = {"type": "relation", "id": self._id("relation", str(rid)), "name": name}
        if not text:
            self._named[body["id"]] = "untitled-relationship"
        sides = (rel, mirror) if mirror is not None else (rel,)
        if owner.hidden or target.hidden or any(not _public(s.get("visibility_id")) for s in sides):
            body["hidden"] = True
            self.report.hidden.relationships += 1
        for fname in FIELD_KINDS["relation"]:
            if fname in fields:
                body[fname] = fields[fname]
        body[f"{EXT_PREFIX}id"] = rid
        body[f"{EXT_PREFIX}source"] = owner.eid
        body[f"{EXT_PREFIX}target"] = target.eid
        if mirror is not None:
            body[f"{EXT_PREFIX}two_way"] = True
            mine = {k: v for k, v in rel.items() if k not in _NOT_CONTENT and k not in ("owner_id", "target_id")}
            theirs = {k: v for k, v in mirror.items() if k not in _NOT_CONTENT and k not in ("owner_id", "target_id")}
            differs = {k: theirs[k] for k in sorted(theirs) if mine.get(k) != theirs[k]}
            if differs:
                body[f"{EXT_PREFIX}mirror"] = differs
        if rel.get("attitude") is not None:
            body[f"{EXT_PREFIX}attitude"] = rel["attitude"]
        if not _empty(rel.get("colour")):
            body[f"{EXT_PREFIX}colour"] = rel["colour"]
        if not _public(rel.get("visibility_id")):
            body[f"{EXT_PREFIX}visibility_id"] = rel["visibility_id"]
        self.relations.append(body)
        self.report.relations[name] = self.report.relations.get(name, 0) + 1

    # -- the bodies ----------------------------------------------------------

    def bodies(self) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for item in self.items:
            body: dict[str, Any] = {"type": item.etype, "id": item.eid, "name": item.name}
            if item.hidden:
                body["hidden"] = True
            for fname in FIELD_KINDS[item.etype]:
                if fname in item.fields and fname != "name":
                    body[fname] = item.fields[fname]
            body.update(item.ext)
            if item.mentions:
                body[f"{EXT_PREFIX}mentions"] = item.mentions
            out.setdefault(item.etype, []).append(body)
        for body in self.narratives + self.relations:
            out.setdefault(body["type"], []).append(body)
        self.report.counts = {t: len(b) for t, b in sorted(out.items())}
        self.report.made_names = _counts(MADE_NAMES, self._named, (b["id"] for bs in out.values() for b in bs))
        if self.items:
            self.report.notes.append(_NOTE["not_kept"])
        return out

    def world(self) -> dict[str, Any]:
        cid = self.campaign.get("id")
        name = str(self.campaign.get("name") or "").strip() or _WORDS["campaign"].format(id=cid)
        world: dict[str, Any] = {"id": _uuid(f"kanka:{cid}"), "name": name}
        if not _empty(self.campaign.get("entry")):
            world["description"] = _to_markdown(str(self.campaign["entry"]), self.room)
        world["format_version"] = FORMAT_VERSION
        world["producer"] = {"tool": "onlyworlds", "version": __version__, "input": PRODUCER_INPUT}
        return world


def import_kanka(
    source: str | os.PathLike[str],
    out_dir: str | os.PathLike[str] | None,
    *,
    plan_only: bool = False,
) -> ImportReport:
    """Read the Kanka JSON export at ``source`` (the zip, or the directory it was unzipped into)
    into a world folder at ``out_dir``, which must not exist or be empty.

    With ``plan_only`` nothing is written (``out_dir`` may be None) and the report says what would
    be. What Kanka hides is imported carrying ``hidden: true`` and counted in the report.
    Raises ``FileExistsError`` for an ``out_dir`` that is not empty, ``FileNotFoundError`` for a
    missing source, ``ValueError`` for a file that is not a zip, an export with no
    ``campaign.json``, and one that unpacks to more than 256 MB and more than four times its own
    size, all the files read of it together.
    """
    src = Path(source)
    out = Path(out_dir) if out_dir is not None else None
    if not plan_only:
        if out is None:
            raise ValueError("give an out_dir, or plan_only=True")
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise FileExistsError(f"{out} exists and is not an empty directory; a folder is written whole, once")
    with ExitStack() as stack:
        tree = _open_tree(src, stack)
        imp = _Importer(tree.files, src, tree.notes)
        imp.collect()
        imp.fill()
        elements = imp.bodies()
        report = imp.report
        report.world = imp.world()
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
        prog="python -m onlyworlds.kanka", description=(__doc__ or "").splitlines()[0], epilog=ONE_SOURCE_ONE_WORLD
    )
    ap.add_argument("source", type=Path, help="Kanka's JSON export: the zip, or the directory it unzips to")
    ap.add_argument("out", type=Path, nargs="?", help="the world folder to create; must not exist or be empty")
    ap.add_argument("--plan", action="store_true", help="print what would become what and write nothing")
    args = ap.parse_args(argv)
    if args.out is None and not args.plan:
        print("give OUT-DIR, or --plan", file=sys.stderr)
        return 2
    try:
        report = import_kanka(args.source, args.out, plan_only=args.plan)
    except (FileExistsError, FileNotFoundError, ValueError) as exc:
        print(f"{exc}", file=sys.stderr)
        return 2
    sys.stdout.write(report.render())
    return 0


if __name__ == "__main__":
    sys.exit(main())
