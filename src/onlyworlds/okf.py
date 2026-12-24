"""Export a world folder to an Open Knowledge Format bundle.

    python -m onlyworlds.okf PATH/TO/WORLD-FOLDER OUT-DIR [--hidden]

or ``export_okf(folder, out_dir, hidden=False)``. Needs PyYAML: ``pip install "onlyworlds[okf]"``.

Writes OUT-DIR (which must not exist yet) as a bundle in the Open Knowledge
Format (OKF) v0.3, as specified at one pinned commit:

    repo:   https://github.com/open-knowledge-format/open-knowledge-format
    commit: dfef2d1572aba0f9a1b7d305f6cf02836b62cce1  (SPEC.md "Version 0.3",
            2026-12-09)

The bundle:

    index.md                       root index; frontmatter `okf_version: "0.3"`,
                                   the world's name as `title` and a
                                   `description` of the bundle (§8.1)
    world.md                       the World as a concept (`type: OnlyWorlds
                                   World`), carrying the bundle metadata
    <type>/index.md                one per element type present
    <type>/<name-slug>--<id tail>.md   one concept per element

Each element concept:
  - `type` is the OnlyWorlds type, qualified as OKF's own examples qualify
    theirs (`BigQuery Table`): `OnlyWorlds Character`. `title` is the element's
    name, `description` its description. Never `verified`: an export confirms
    nothing.
  - no `generated` either. OKF §7 says producers MUST use a `human:` actor
    for hand-authored content, and the words are the world's authors'; but
    the folder does not say who wrote what, so a `human:` actor would be
    invented and a machine actor would be false. With no trust frontmatter a
    concept is unverified and still conformant (§5.3, §11). The exporter is
    named once, in world.md's `onlyworlds_export` block.
  - scalar fields sit in the frontmatter under their OnlyWorlds names: `id`,
    `supertype`, `subtype`, `image_url` and every integer field. A field
    whose name OKF defines (§4.1, §5, §8.1, §10: `status` and the like) would
    be written as `ow_<name>`; no frontmatter field needs it today. These are
    OnlyWorlds' names, not `x-onlyworlds-` ones: §4.1 says a producer SHOULD
    prefix its own keys, and a consumer MUST NOT reject keys it does not know.
  - every link field is in the frontmatter, keyed by its OnlyWorlds field
    name, as bundle-absolute paths (`location: /location/barovia--1a2b3c4d.md`,
    a list for a multi link; `element` for a pin's generic link), so the kind
    of each link survives as a key although OKF links are untyped (§6.1).
    A link to an id the folder does not hold is written `urn:uuid:<id>`.
  - the body holds the type's own text fields under `# <Section>` /
    `## <Field>` headings in schema order, and every link again as a markdown
    link in a bullet (`- **location**: [Barovia](../location/....md)`), so
    viewers that draw the link graph from bodies draw it. Body links are
    relative: §6 makes both forms valid, and the reference viewer at v0.2
    skipped `/` links. A
    text line markdown would read as a heading (`#`, or a `===`/`---`
    underline) is escaped with a backslash, so text cannot make a section;
    so is a line that already begins with a backslash, so a reader removes
    one backslash from each such line and gets the text back.
  - unset values (the empty string, null, an empty list) are left out.
    Extension keys (`x_`, `atlas_`, `shadow_`) are carried as they are; the
    server and folder keys the package never pushes (``push.NOT_SENT``) are
    not, `updated_at` included, with one exception: a known-of stub (folder
    format §4.4) keeps `known_of: true` in its frontmatter, because a stub is
    an element known of, never a whole one, and its absent fields are unknown
    rather than empty (``OkfReport.known_of`` counts them).
  - an in-prose element reference in a text field, `[Label](ow://<type>/<id>)`
    (folder format, in-prose references), becomes a relative link to that
    element's concept, so a markdown viewer can follow it; so does any other
    address the address profile reads as one of this world's elements (with a
    moment or a lens, or the cross-world form with this world's own id). One
    to an id the folder does not hold stays as written and is listed in
    ``OkfReport.unresolved``; one to another world stays as written.

Hidden elements (``folder.is_hidden``: ``hidden: true`` at the top level, folder format §4.8) are
hidden from whoever the world is handed to, never from its holder (ruled
2026-10-23), and a bundle is handed on: left out unless ``--hidden`` (``hidden=True``), counted in
``OkfReport.hidden_left_out`` and in world.md's ``onlyworlds_export`` block (``hidden_left_out``).
Left out, nothing of it is written, its name included: no concept file, no index line, a link to it
left out of the frontmatter and the body (``OkfReport.hidden_links_left_out``), an in-prose
reference to it reduced to its own label, never the `urn:uuid:` of an unresolved link. Kept, its
frontmatter carries ``hidden: true`` (the one NOT_SENT key kept besides ``known_of``), its index line
and every body link to it say ``(hidden)``, and ``OkfReport.hidden_kept`` counts it.

world.md carries the World's schema fields (`time_current` read from
`time_range_current` when only that spelling is present, folder format §5),
its extension keys, `owner_character` (as a link), `format_version`,
`writable`, the provenance lines `source` and `exported_as` (folder format
v0.3.9: where the folder came from and which slice it is, so a bundle made
from one Character's slice still says so), the producer line `producer`
(v0.3.14: which tool made the folder, and from what) and every `snapshot_*` key, each
as the folder holds it. The `api` block is dropped: it is a
credential and a sync switch, not world content (folder format §4.1, the
portable copy).

Nothing is dropped in silence. Each of these is a note (on stderr from the
command line, in ``OkfReport.notes`` from Python): a file the folder reader
skipped (not JSON, not an object, no `id`, a dot-prefixed file: a tool's litter,
not an element, as the folder spec clarifies), a directory that is not a
type directory, an id in both `elements/` and the legacy `spatial/` (the
`elements/` copy is served, folder format v0.3.8), a key that is not a field
of its type, a field kind this exporter does not know, and a link left out
(not an id, a null in a multi link, or an element of the wrong type), and
anything at the folder's root beside `world.json`, `elements/` and `spatial/`:
`records/` (world data that is not elements, folder format §4.5; a bundle is a
translation, not an archive in the folder's format, so it may leave records
out and says so), `media/` and any other entry. A dot-prefixed entry there is a
tool's private store (folder format §4.3), not the world's, and is passed over.
A link to an id the folder does not hold is listed in ``OkfReport.unresolved``.

The folder is read by ``onlyworlds.folder.read_folder``, the package's one
reader; the schema comes from the package's generated tables (``_schema``),
so this module reads no schema YAML.

The output is deterministic: the same folder and the same package give a
byte-identical bundle (UTF-8, LF, no export timestamp). From the command
line: exit 0 written, 1 when world.json cannot be read or one id is in two
files of one layout, 2 on bad arguments (a missing folder, an existing
OUT-DIR).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError('onlyworlds.okf needs PyYAML: pip install "onlyworlds[okf]"') from exc

from ._markdown import OW_REF, escape_text, prose_target
from ._markdown import heading as _heading
from ._markdown import one_line as _one_line
from ._schema import (
    BASE_FIELDS,
    ELEMENT_TYPES,
    EXTENSION_PREFIXES,
    FIELD_KINDS,
    GENERIC_LINKS,
    LINK_TARGETS,
    SCHEMA_DIST_SERIAL,
    SCHEMA_VERSION,
    SECTIONS,
    WORLD_FIELDS,
)
from ._unlinked import Tree
from ._version import __version__
from .folder import (
    ELEMENTS_DIR,
    HIDDEN,
    KNOWN_OF,
    LEGACY_SPATIAL_DIR,
    RECORDS_DIR,
    WIRE_TO_DISK_WORLD_KEYS,
    WORLD_FILE,
    WORLD_FOLDER_KEYS,
    Folder,
    _inside,
    is_hidden,
    is_known_of,
    read_folder,
)
from .push import NOT_SENT

__all__ = ["EXPORTER", "OKF_COMMIT", "OKF_VERSION", "FolderError", "OkfReport", "build_bundle", "export_okf", "main"]

EXPORTER = f"onlyworlds-py/{__version__}"
OKF_VERSION = "0.3"
OKF_REPO = "https://github.com/open-knowledge-format/open-knowledge-format"
OKF_COMMIT = "dfef2d1572aba0f9a1b7d305f6cf02836b62cce1"

# Frontmatter keys OKF v0.3 gives a meaning (SPEC §4.1, §5, §8.1, §10, §12). An
# OnlyWorlds field of the same name is written as `ow_<name>`.
OKF_KEYS = frozenset(
    {
        "type", "title", "description", "resource", "tags", "sources", "usage_window", "generated", "verified",
        "status", "superseded_by", "stale_after", "runtime", "parameters", "computation", "executor", "attester",
        "okf_version", "license",
    }
)  # fmt: skip
WORLD_DROPPED = ("api", *WIRE_TO_DISK_WORLD_KEYS)
# Every break str.splitlines() honours: the reference parser splits the
# frontmatter on these, so a string holding one is written double-quoted.
LINE_BREAKS = "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"

Note = Callable[[str], None]


def _type_name(slug: str) -> str:
    """The OKF `type` of a slug (or the World), qualified: `OnlyWorlds Character`."""
    return f"OnlyWorlds {slug.capitalize()}"


class FolderError(ValueError):
    """The folder cannot be exported: world.json unreadable, or one id in two files of one layout."""


@dataclass
class OkfReport:
    """What an export did. ``notes`` are what it left out or chose, one line each, in order."""

    elements: int = 0
    types: int = 0
    files: int = 0
    #: elements written as known-of stubs (``known_of: true`` in their frontmatter, §4.4)
    known_of: int = 0
    #: elements carrying ``hidden: true`` (§4.8) not written (no ``hidden``), and written (``hidden``)
    hidden_left_out: int = 0
    hidden_kept: int = 0
    #: links and in-prose references to a hidden element left out with it (its name unwritten)
    hidden_links_left_out: int = 0
    links: int = 0
    #: ``<file>: `<field>` -> <id>`` for each link to an id the folder does not hold
    unresolved: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    out: Path | None = None


# --- YAML: block style, line-break-bearing strings double-quoted on one line
# (the breaks escaped), so no frontmatter line can read as the closing `---`.
# OKF reads frontmatter by YAML 1.2's core schema (§4) and PyYAML writes 1.1,
# which leaves some strings plain that 1.2 reads as a number (`1e5`, `0o17`):
# those are quoted.

_YAML12_NOT_STR = re.compile(
    r"[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+"
    r"|[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?"
    r"|[-+]?\.(inf|Inf|INF)|\.(nan|NaN|NAN)"
    r"|true|True|TRUE|false|False|FALSE|null|Null|NULL|~"
)


class _Dumper(yaml.SafeDumper):
    pass


def _str_rep(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    if any(c in value for c in LINE_BREAKS):
        style: str | None = '"'
    elif _YAML12_NOT_STR.fullmatch(value):
        style = "'"
    else:
        style = None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str_rep)


def _frontmatter(data: dict[str, Any]) -> str:
    return str(
        yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1 << 30)
    )


# --- reading the folder: read_folder's report, as notes


def _rel(folder: Folder, path: Path) -> str:
    return path.relative_to(folder.root).as_posix()


def _elements(folder: Folder, note: Note) -> list[tuple[str, dict[str, Any]]]:
    """(type slug, body) for every exportable element, elements/ before spatial/, type order, path order.
    What read_folder skipped or set aside is noted here; a duplicate id in one layout is an error."""
    for s in folder.skipped:
        if s.path.parent == folder.root and s.path.name == WORLD_FILE:
            continue
        note(f"{_rel(folder, s.path)}: {s.reason}; skipped")
    for d in folder.ignored_dirs:
        note(f"{_rel(folder, d)}/: not a type directory; skipped")
    for dup in folder.duplicates:
        raise FolderError(f"{_rel(folder, dup.ignored)}: duplicate id {dup.id} (also {_rel(folder, dup.kept)})")
    for eid in folder.in_both_layouts:
        legacy, served = folder.legacy[eid].path, folder.elements[eid].path
        note(f"{_rel(folder, legacy)}: id {eid} also at {_rel(folder, served)}; served elements/")

    order = {slug: i for i, slug in enumerate(ELEMENT_TYPES)}
    found = sorted(
        folder.all_elements().values(),
        key=lambda e: (e.layout != "elements", order.get(e.path.parent.name.lower(), len(order)), e.path),
    )
    out: list[tuple[str, dict[str, Any]]] = []
    for el in found:
        rel = _rel(folder, el.path)
        if el.type not in ELEMENT_TYPES:
            note(f"{rel}: `type` {el.type!r} is not one of the 22 types; skipped")
        else:
            out.append((el.type, el.body))
    return out


# --- names and links


def _slugify(name: str) -> str:
    """The bundle's own file names (not the folder's: §3.2 filenames are presentation, and so are these)."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:60].rstrip("-") or "element"


def assign_paths(elements: list[tuple[str, dict[str, Any]]]) -> dict[str, str]:
    """id -> bundle path (`character/the-consul--8b711e25.md`). Names are the slug plus the id's
    last 8 hex digits; a name two elements of one type would share falls back to the full id's hex
    digits for both, so no order decides it. An id need not be a UUID: where those are the same too
    (``rin`` and ``yuki`` hold none), a hash of the whole id is added for both."""
    stems: dict[str, tuple[str, str]] = {}
    for slug, body in elements:
        hexid = re.sub(r"[^0-9a-f]", "", body["id"].lower()) or "0"
        stems[body["id"]] = (slug, f"{_slugify(str(body.get('name') or ''))}--{hexid[-8:]}")
    counts: dict[tuple[str, str], int] = {}
    for key in stems.values():
        counts[key] = counts.get(key, 0) + 1
    paths = {}
    for eid, (slug, stem) in stems.items():
        if counts[(slug, stem)] > 1:
            stem = stem.rsplit("--", 1)[0] + "--" + re.sub(r"[^0-9a-f]", "", eid.lower())
        paths[eid] = f"{slug}/{stem}.md"
    shared = Counter(paths.values())
    for eid, path in paths.items():
        if shared[path] > 1:
            stem = path.removesuffix(".md")
            whole = hashlib.sha256(eid.encode("utf-8")).hexdigest()[:12]
            paths[eid] = f"{stem}{'' if stem.endswith('--') else '-'}{whole}.md"
    if len(set(paths.values())) < len(paths):
        raise ValueError("two elements would share one file of the bundle; nothing was written")
    return paths


def _link_text(name: str) -> str:
    text = " ".join(str(name).split()) or "(unnamed)"
    return text.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _unset(value: Any) -> bool:
    return value is None or value == "" or value == []


def _fm_key(name: str) -> str:
    return f"ow_{name}" if name in OKF_KEYS else name


# An in-prose reference's target alone (a label holding brackets still has its target swapped); the
# whole reference, label and target, is OW_REF, for one to a hidden element left out (only the label stays).
_OW_LINK = re.compile(r"\]\((ow://[^)\s]*)\)")
HIDDEN_LABEL = " (hidden)"


class _Links:
    """Resolves one file's links: a bundle path and a body link per id, or a note and nothing for
    an id that cannot be exported."""

    def __init__(
        self,
        here: str,
        paths: Mapping[str, str],
        names: Mapping[str, str],
        report: OkfReport,
        note: Note,
        hidden: frozenset[str] = frozenset(),
        world_id: Any = None,
    ):
        self.here, self.paths, self.names = here, paths, names
        self.report, self.note = report, note
        #: every hidden id: one in ``paths`` was kept (labelled), one not in it was left out (never named)
        self.hidden = hidden
        self.world_id = world_id

    def one(self, name: str, eid: Any, target: str | None) -> tuple[str, str] | None:
        if not isinstance(eid, str) or not eid:
            self.note(f"{self.here}: `{name}` holds {eid!r}, not an id; left out")
            return None
        if eid in self.hidden and eid not in self.paths:
            self.report.hidden_links_left_out += 1
            return None
        if eid not in self.paths:
            self.report.unresolved.append(f"{self.here}: `{name}` -> {eid}")
            return f"urn:uuid:{eid}", f"`{eid}` (not in this bundle)"
        actual = self.paths[eid].split("/", 1)[0]
        if target and actual != target:
            self.note(f"{self.here}: `{name}` -> a {actual}, expected {target}; left out")
            return None
        self.report.links += 1
        label = HIDDEN_LABEL if eid in self.hidden else ""
        return "/" + self.paths[eid], f"[{_link_text(self.names[eid])}]({self._rel(eid)}){label}"

    def _rel(self, eid: str) -> str:
        return "../" + self.paths[eid] if "/" in self.here else self.paths[eid]

    def prose(self, name: str, text: str) -> str:
        """A text field's `](ow://...)` link targets that name an element of this world (the in-world
        form, or with a moment, a lens or this world's own id) as relative bundle paths; one to an id
        the folder does not hold stays as written and is listed as unresolved. One to another world,
        or that the address profile refuses, stays as written."""

        def drop(m: re.Match[str]) -> str:
            eid = prose_target(m.group(2), self.world_id)
            if eid is not None and eid in self.hidden and eid not in self.paths:
                self.report.hidden_links_left_out += 1
                return m.group(1)
            return m.group(0)

        def swap(m: re.Match[str]) -> str:
            eid = prose_target(m.group(1), self.world_id)
            if eid is None:
                return m.group(0)
            if eid not in self.paths:
                self.report.unresolved.append(f"{self.here}: `{name}` (prose) -> {eid}")
                return m.group(0)
            return f"]({self._rel(eid)})" + (HIDDEN_LABEL if eid in self.hidden else "")

        return _OW_LINK.sub(swap, OW_REF.sub(drop, text))


# --- one element


def element_doc(
    slug: str,
    body: Mapping[str, Any],
    paths: Mapping[str, str],
    names: Mapping[str, str],
    report: OkfReport,
    note: Note,
    *,
    kinds: Mapping[str, Mapping[str, str]] = FIELD_KINDS,
    sections: Mapping[str, tuple[tuple[str, tuple[str, ...]], ...]] = SECTIONS,
    hidden: frozenset[str] = frozenset(),
    world_id: Any = None,
) -> str:
    """One element as an OKF concept. ``kinds`` and ``sections`` default to the generated schema;
    ``hidden`` is every hidden id of the world (one not in ``paths`` was left out); ``world_id`` is the
    world's own, so a cross-world in-prose link to one of its elements resolves like one inside it."""
    here = paths[body["id"]]
    links = _Links(here, paths, names, report, note, hidden, world_id)
    fm: dict[str, Any] = {"type": _type_name(slug)}
    if not _unset(body.get("name")):
        fm["title"] = str(body["name"])
    if not _unset(body.get("description")):
        fm["description"] = str(body["description"])
    known = set(NOT_SENT)
    for name in BASE_FIELDS:
        known.add(name)
        if name in ("name", "description", "world"):
            continue
        if not _unset(body.get(name)):
            fm[_fm_key(name)] = body[name]
    if is_known_of(body):  # §4.4: known of, never whole; NOT_SENT would drop the mark in silence
        fm[_fm_key(KNOWN_OF)] = True
        report.known_of += 1
    if is_hidden(body):  # §4.8: kept only when asked; NOT_SENT would drop the mark in silence
        fm[_fm_key(HIDDEN)] = True
        report.hidden_kept += 1

    blocks: list[tuple[str, str]] = []  # (kind, text): kind "text" or "link"
    current: str | None = None

    def open_section(name: str) -> None:
        nonlocal current
        if current != name:
            current = name
            blocks.append(("text", f"# {name}"))

    def add_links(section: str, name: str, found: list[tuple[str, str]], many: bool) -> None:
        if not found:
            return
        fm[_fm_key(name)] = [p for p, _ in found] if many else found[0][0]
        open_section(section)
        blocks.append(("link", f"- **{name}**: " + ", ".join(s for _, s in found)))

    generic = GENERIC_LINKS.get(slug, {})
    targets = LINK_TARGETS.get(slug, {})
    for section, field_names in sections[slug]:
        for name in field_names:
            if name in generic:
                type_key, id_key = generic[name]
                known.update((type_key, id_key))
                eid, target = body.get(id_key), body.get(type_key)
                if _unset(eid) and _unset(target):
                    continue
                if not isinstance(target, str) or target not in ELEMENT_TYPES:
                    note(f"{here}: `{name}` names type {target!r}, not a type slug; left out")
                    continue
                hit = links.one(name, eid, target)
                add_links(section, name, [hit] if hit else [], many=False)
                continue
            known.add(name)
            value = body.get(name)
            if _unset(value):
                continue
            kind = kinds[slug].get(name)
            if kind == "text":
                open_section(section)
                blocks.append(("text", f"## {_heading(name)}\n\n{links.prose(name, escape_text(str(value)))}"))
            elif kind == "integer":
                fm[_fm_key(name)] = value
            elif kind == "single_link":
                hit = links.one(name, value, targets.get(name))
                add_links(section, name, [hit] if hit else [], many=False)
            elif kind == "multi_link":
                if not isinstance(value, list):
                    note(f"{here}: `{name}` is not a list; left out")
                    continue
                hits = [links.one(name, v, targets.get(name)) for v in value]
                add_links(section, name, [h for h in hits if h], many=True)
            else:
                note(f"{here}: `{name}` has kind `{kind}`, which this exporter does not know; left out")

    for key, value in body.items():
        if key.startswith(EXTENSION_PREFIXES):
            fm[key] = value
        elif key not in known:
            note(f"{here}: `{key}` is not a field of {slug}; left out")

    out: list[str] = []
    for i, (kind, text) in enumerate(blocks):
        if i and not (kind == "link" and blocks[i - 1][0] == "link"):
            out.append("\n")
        out.append(text + "\n")
    return f"---\n{_frontmatter(fm)}---\n\n" + "".join(out)


# --- the world and the indexes


def world_doc(
    world: Mapping[str, Any],
    time_current: Any,
    count: int,
    paths: Mapping[str, str],
    names: Mapping[str, str],
    report: OkfReport,
    note: Note,
    hidden: frozenset[str] = frozenset(),
) -> str:
    """world.md. ``time_current`` is the folder's (``Folder.time_current``: either spelling, §5)."""
    links = _Links("world.md", paths, names, report, note, hidden, world.get("id"))
    world = dict(world)
    if time_current is not None:
        world["time_current"] = time_current
    fm: dict[str, Any] = {"type": _type_name("world")}
    if not _unset(world.get("name")):
        fm["title"] = str(world["name"])
    if not _unset(world.get("description")):
        fm["description"] = str(world["description"])
    known = {*WORLD_DROPPED, "owner_character"}
    for name in WORLD_FIELDS:
        known.add(name)
        if name in ("name", "description"):
            continue
        if not _unset(world.get(name)):
            fm[_fm_key(name)] = world[name]
    if not _unset(world.get("owner_character")):
        hit = links.one("owner_character", world["owner_character"], "character")
        if hit:
            fm["owner_character"] = hit[0]
    for key, value in world.items():
        if key in WORLD_FOLDER_KEYS or key.startswith(("snapshot_", *EXTENSION_PREFIXES)):
            fm[_fm_key(key)] = value
        elif key not in known:
            note(f"world.json: `{key}` is not a World field; left out")
    fm["onlyworlds_export"] = {
        "exporter": EXPORTER,
        "schema": SCHEMA_VERSION,
        "schema_dist_serial": SCHEMA_DIST_SERIAL,
        "okf_version": OKF_VERSION,
        "okf_spec": f"{OKF_REPO}/blob/{OKF_COMMIT}/SPEC.md",
        "elements": count,
    }
    if report.hidden_left_out:  # what was left out, counted (§4.8); absent when nothing was
        fm["onlyworlds_export"]["hidden_left_out"] = report.hidden_left_out
    return f"---\n{_frontmatter(fm)}---\n"


def index_entry(title: str, link: str, desc: str, *, hidden: bool = False) -> str:
    suffix = f" - {_one_line(desc)}" if _one_line(desc) else ""
    return f"* [{_link_text(title)}]({link}){HIDDEN_LABEL if hidden else ''}{suffix}"


def build_bundle(
    folder: Folder | str | os.PathLike[str], note: Note | None = None, *, hidden: bool = False
) -> tuple[dict[str, str], OkfReport]:
    """Every bundle file as {bundle path: text}, and the report. Writes nothing.

    ``note`` is called with each note as it is made (they are also in ``report.notes``). ``hidden``
    keeps hidden elements, labelled; left out by default (the module docstring).
    Raises ``FolderError`` when world.json cannot be read or one id is in two files of one layout.
    """
    report = OkfReport()

    def noted(msg: str) -> None:
        report.notes.append(msg)
        if note is not None:
            note(msg)

    if not isinstance(folder, Folder):
        folder = read_folder(folder)
    if folder.world is None:
        why = [s.reason for s in folder.skipped if s.path.parent == folder.root and s.path.name == WORLD_FILE]
        raise FolderError(why[0] if why else f"{folder.root}: no {WORLD_FILE}")
    for entry in sorted(folder.root.iterdir(), key=lambda p: p.name) if folder.root.is_dir() else ():
        if entry.name.startswith(".") or entry.name in (WORLD_FILE, ELEMENTS_DIR, LEGACY_SPATIAL_DIR):
            continue
        shown = f"{entry.name}/" if entry.is_dir() else entry.name
        if entry.name == RECORDS_DIR and entry.is_dir():
            noted(f"{shown} left out: world data that is not elements (folder format §4.5)")
        else:
            noted(f"{shown} left out: not the World or an element")
    elements = _elements(folder, noted)
    hidden_ids = frozenset(body["id"] for _, body in elements if is_hidden(body))
    if not hidden:
        report.hidden_left_out = len(hidden_ids)
        elements = [(slug, body) for slug, body in elements if body["id"] not in hidden_ids]
    paths = assign_paths(elements)
    names = {body["id"]: str(body.get("name") or "") for _, body in elements}
    report.elements = len(elements)
    files: dict[str, str] = {}
    by_type: dict[str, list[tuple[str, str, str, bool]]] = {}
    for slug, body in elements:
        path = paths[body["id"]]
        files[path] = element_doc(
            slug, body, paths, names, report, noted, hidden=hidden_ids, world_id=folder.world.get("id")
        )
        by_type.setdefault(slug, []).append(
            (names[body["id"]], path.split("/", 1)[1], str(body.get("description") or ""), body["id"] in hidden_ids)
        )

    files["world.md"] = world_doc(
        folder.world, folder.time_current, len(elements), paths, names, report, noted, hidden_ids
    )
    world_name = str(folder.world.get("name") or "").strip()
    bundle_meta: dict[str, Any] = {}
    if world_name:
        bundle_meta["title"] = world_name
    bundle_meta["description"] = (
        f"An OnlyWorlds world{f', {_one_line(world_name)},' if world_name else ''} as knowledge: "
        f"{len(elements)} element{'s' if len(elements) != 1 else ''}, one concept each, "
        "in a directory for each element type."
    )
    root = [
        f'---\nokf_version: "{OKF_VERSION}"\n{_frontmatter(bundle_meta)}---\n',
        "# World\n",
        index_entry(
            str(folder.world.get("name") or "World"),
            "world.md",
            f"The world. OnlyWorlds schema {SCHEMA_VERSION}; OKF {OKF_VERSION} at commit {OKF_COMMIT[:7]}.",
        ),
        "",
        "# Element types\n",
    ]
    for slug in ELEMENT_TYPES:
        if slug not in by_type:
            continue
        entries = sorted(by_type[slug], key=lambda e: (e[0].casefold(), e[1]))
        n = len(entries)
        root.append(index_entry(_type_name(slug), f"{slug}/index.md", f"{n} element{'s' if n != 1 else ''}"))
        lines = [f"# {_type_name(slug)}", ""]
        lines += [index_entry(t, link, d, hidden=h) for t, link, d, h in entries]
        files[f"{slug}/index.md"] = "\n".join(lines) + "\n"
    files["index.md"] = "\n".join(root) + "\n"
    report.types = len(by_type)
    report.files = len(files)
    return files, report


def write_bundle(files: Mapping[str, str], out: str | os.PathLike[str]) -> None:
    """Write ``files`` under ``out``, which must not exist (``FileExistsError``). A path that would not lie
    inside ``out`` (the element files are named from their ids) is a ValueError before anything is written."""
    out = Path(out)
    for rel in files:
        if not _inside(out, rel):
            raise ValueError(f"the bundle path {rel!r} does not lie inside {out}; nothing was written")
    out.mkdir(parents=True, exist_ok=False)
    with Tree(out.parent) as beside:  # so the bundle's own folder too is no link when it is written to
        for rel in sorted(files):
            beside.write(f"{out.name}/{rel}", files[rel].encode("utf-8"))


def export_okf(
    folder: str | os.PathLike[str], out_dir: str | os.PathLike[str], *, note: Note | None = None, hidden: bool = False
) -> OkfReport:
    """Export the world folder at ``folder`` as an OKF bundle at ``out_dir`` (which must not exist).

    Returns the report: counts, the unresolved links and the notes (``note`` is also called with
    each as it is made). Raises ``FileExistsError`` if ``out_dir`` exists, ``FolderError`` if the
    folder cannot be exported. Nothing is written unless the whole bundle was built. ``hidden``
    keeps hidden elements, labelled; left out by default and counted (``report.hidden_left_out``).
    """
    out = Path(out_dir)
    if out.exists():
        raise FileExistsError(f"{out}: already exists; give a new directory")
    files, report = build_bundle(folder, note, hidden=hidden)
    write_bundle(files, out)
    report.out = out
    return report


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="python -m onlyworlds.okf", description=(__doc__ or "").splitlines()[0])
    ap.add_argument("folder", type=Path, help="a world folder (holds world.json and elements/)")
    ap.add_argument("out", type=Path, help="the bundle directory to create; must not exist")
    ap.add_argument(
        "--hidden",
        action="store_true",
        help="keep hidden elements (hidden: true), each labelled; left out by default, since a bundle is handed on",
    )
    args = ap.parse_args(argv)
    if not (args.folder / WORLD_FILE).is_file():
        print(f"{args.folder}: not a world folder (no world.json)", file=sys.stderr)
        return 2
    if args.out.exists():
        print(f"{args.out}: already exists; give a new directory", file=sys.stderr)
        return 2

    def note(msg: str) -> None:
        print(f"note: {msg}", file=sys.stderr)

    try:
        report = export_okf(args.folder, args.out, note=note, hidden=args.hidden)
    except FolderError as e:
        print(f"{e}", file=sys.stderr)
        return 1
    for line in report.unresolved:
        print(f"unresolved link: {line}", file=sys.stderr)
    print(
        f"exported {report.elements} elements in {report.types} types to {args.out}: "
        f"{report.files} files, {report.links} links, {len(report.unresolved)} unresolved"
        + (f", {report.known_of} known of" if report.known_of else "")
        + (f", {report.hidden_left_out} hidden left out" if report.hidden_left_out else "")
        + (f", {report.hidden_kept} hidden kept, labelled" if report.hidden_kept else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
