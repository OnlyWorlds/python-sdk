"""The OnlyWorlds world folder: filenames, the writer, the reader.

Spec: OnlyWorlds Folder Format v0.3.34.
Section numbers below are that document's.

::

    <world>/
    ├── world.json               id + name required; every other key carried, never invented (§4.1)
    ├── elements/<type>/*.json   all 22 types, one element per file, empty type dirs omitted (§4)
    └── spatial/{map,pin,zone,marker}/   legacy layout: READ, never written (§4)

Filenames are presentation only (§3.1). Identity is the ``id`` inside the file.
"""

from __future__ import annotations

import errno
import os
import re
import shutil
import unicodedata
import uuid
import warnings
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from . import _outside_json
from ._jsonfmt import _string as _json_text
from ._jsonfmt import encode
from ._schema import ELEMENT_TYPES
from ._unlinked import TRIES, Entry, Linked, Tree
from ._watch import tick

__all__ = [
    "ELEMENTS_DIR",
    "FORMAT_VERSION",
    "HIDDEN",
    "ID_TAIL_LEN",
    "KNOWN_OF",
    "KNOWN_OF_KEEPS",
    "LEGACY_SPATIAL_DIR",
    "LEGACY_SPATIAL_TYPES",
    "SLUG_ID_SEP",
    "SLUG_MAX_LEN",
    "WIRE_TO_DISK_WORLD_KEYS",
    "WORLD_FILE",
    "WORLD_FOLDER_KEYS",
    "DuplicateId",
    "Folder",
    "FolderElement",
    "FolderNameCaseError",
    "SkippedFile",
    "WriteReport",
    "element_filename",
    "element_filename_full_id",
    "id_tail",
    "is_hidden",
    "is_known_of",
    "known_of_for_disk",
    "misnamed_fixed_name",
    "read_folder",
    "resolve_filenames",
    "slugify",
    "world_for_disk",
    "write_folder",
]

#: The spec version this module writes and reads against (§4.2 ``format_version``).
FORMAT_VERSION = "0.3.34"

#: §4.4 (v0.3.10): the stub marker. keel hands a guest an element it reaches only
#: through its own Character's sheet as a stub, ``known_of: true``: these keys, its type's public
#: fields with their values (``PUBLIC_FIELDS``), every other field unset.
KNOWN_OF = "known_of"
#: The hidden mark's key (folder format §4.8, ``is_hidden``).
HIDDEN = "hidden"
#: The keys every stub keeps (§4.4, keel's ``KNOWN_OF_BASE``): written even when empty.
KNOWN_OF_KEEPS: frozenset[str] = frozenset(
    {"id", "type", "name", "description", "supertype", "subtype", "image_url", "created_at", "updated_at", "change_seq"}
)


def is_known_of(body: Mapping[str, Any]) -> bool:
    """True for a stub (``known_of: true``, §4.4): an element known of, never a whole one.

    Its absent fields are unknown, not empty: never read them as values or as a deletion,
    never merge them over a whole copy, never push it. Absent, ``false`` or anything else: whole.
    A value that is no object is no element and so no stub: False, never an error.
    """
    return isinstance(body, Mapping) and body.get(KNOWN_OF) is True


def is_hidden(body: Mapping[str, Any]) -> bool:
    """True when the element carries the hidden mark (``hidden: true`` at the top level, folder format
    §4.8; keel serves it so to the owner's and co-builders' keys). Hidden from whoever the world is
    handed to, never from its holder: a reader that hands a world on (the pack, the OKF bundle, a
    shared ``.owworld``) leaves it out unless asked; a copy keeps it byte for byte. Any value but
    absent, null and ``false`` counts as marked, so a doubt leaves the element out rather than
    handing it on. A value that is no object is no element and carries no mark: False, never an error."""
    if not isinstance(body, Mapping):
        return False
    value = body.get(HIDDEN)
    return value is not None and value is not False


def _is_set(value: Any) -> bool:
    """A value is anything but ``""``, ``None`` and ``[]``: ``0`` and ``False`` are values."""
    return not (value is None or (isinstance(value, str) and value == "") or (isinstance(value, list) and not value))


def known_of_for_disk(body: Mapping[str, Any]) -> dict[str, Any]:
    """A stub as §4.4 writes it, its keys in received order, then ``known_of: true``: every
    ``KNOWN_OF_KEEPS`` key, and every other key the server sent with a value.

    The unset fields keel serves (``""``, ``null``, ``[]``) are left out, never written:
    on disk they would read as a whole element with nothing filled in. Anything else it
    sent is kept, whatever the field (a Character's public ``physicality``, ``height``,
    ``species``), since a writer never drops data it has (§3). This reads the
    body, never ``PUBLIC_FIELDS``, so a type that gains public fields needs no change here.
    """
    out = {k: v for k, v in body.items() if k != KNOWN_OF and (k in KNOWN_OF_KEEPS or _is_set(v))}
    out[KNOWN_OF] = True
    return out


ELEMENTS_DIR = "elements"
WORLD_FILE = "world.json"
LEGACY_SPATIAL_DIR = "spatial"
RECORDS_DIR = "records"  # §4.5: world data that is not elements; this reader never opens it
LEGACY_SPATIAL_TYPES: tuple[str, ...] = ("map", "pin", "zone", "marker")

#: What every importer's --help ends with: the ids an import writes are its source's, so a source goes
#: online as one world (the folder spec's draft world; onlyworlds.com refuses an id another world holds).
ONE_SOURCE_ONE_WORLD = (
    "One source, one world: the world's id and every element's id are made from the source, so importing it "
    "again gives the same ids, and onlyworlds.com refuses an id another world already holds. A source goes "
    "online as one world."
)

#: §5 (v0.3.5): ``world.json`` keys follow the CANONICAL SCHEMA, not the wire. One rename today.
WIRE_TO_DISK_WORLD_KEYS: Mapping[str, str] = {"time_range_current": "time_current"}

#: §4.2: the ``world.json`` keys this spec defines beside the World's schema fields (besides
#: ``api`` and the ``snapshot_*`` keys). They say what the folder is, never what the world is,
#: so the wire neither serves nor takes them: ``Client.patch_world`` leaves them out.
WORLD_FOLDER_KEYS: tuple[str, ...] = ("format_version", "writable", "source", "exported_as", "producer")

# ---------------------------------------------------------------------------
# Filenames (§3.2) — behaviour ported from Atlas `src/store/fs-utils.ts`, the
# reference implementation, via ow-folder-store `src/filename.ts`. Where the
# spec and the reference disagree on an arbitrary constant, the reference wins.
# ---------------------------------------------------------------------------

SLUG_ID_SEP = "--"
ID_TAIL_LEN = 8
SLUG_MAX_LEN = 40

# Escaped, never raw: raw combining characters do not survive every transport.
_COMBINING_MARKS = re.compile("[̀-ͯ]")
_NON_ALNUM_RUN = re.compile(r"[^a-z0-9]+")


def slugify(name: str | None) -> str:
    """Lowercase ASCII kebab of a name, capped at 40, trailing ``-`` re-trimmed after the cap.

    NFKD first and the combining marks removed BEFORE the alphanumeric pass, so
    ``José`` is ``jose`` and not ``jos``. Empty result means "unsluggable"; the
    caller falls back to the full id (§3.2), never to a placeholder word.
    """
    if not name:
        return ""
    ascii_ish = _COMBINING_MARKS.sub("", unicodedata.normalize("NFKD", name)).lower()
    trimmed = _NON_ALNUM_RUN.sub("-", ascii_ish).strip("-")
    if len(trimmed) <= SLUG_MAX_LEN:
        return trimmed
    return trimmed[:SLUG_MAX_LEN].rstrip("-")


def id_tail(element_id: str) -> str:
    """The last 8 characters of an id, guarded so the ``--`` separator stays unambiguous."""
    if len(element_id) <= ID_TAIL_LEN:
        return element_id
    raw = element_id[-ID_TAIL_LEN:]
    if SLUG_ID_SEP in raw or raw.startswith("-"):
        compact = element_id.replace("-", "")
        return compact if len(compact) <= ID_TAIL_LEN else compact[-ID_TAIL_LEN:]
    return raw


_SEPARATOR = re.compile(r"[/\\]")
_CONTROL = re.compile(r"[\x00-\x1f]")


def _unsafe_id_why(element_id: str) -> str | None:
    """Why an element id cannot name a file, or None when it can: used as ``<id>.json`` (a name with
    no slug, or the collision rule's full-id form) it must be one plain file name inside its type
    folder. Checked in this order: empty (``.json``, a hidden file), a path separator, a colon (on Windows
    ``C:evil.json`` is a path on drive C, and ``a:b.json`` names a stream of file ``a``), a control
    character (U+0000 to U+001F), ``.`` or ``..``, then whatever a world file's name check refuses for the
    one segment ``<id>.json`` (folder spec 3.2: ``<>"|?*``, every other control character, a Windows device
    name), so a folder that writes always packs. The npm SDK's writer refuses the same ids in the same
    words (the schema distribution's fixtures/folder-writer/unsafe-ids.cases.json). ``_inside`` is the second
    guard, on the path itself."""
    from .worldfile import _segment_fault  # worldfile imports this module at load

    if not element_id:
        return "it is empty"
    if _SEPARATOR.search(element_id):
        return "it holds a path separator, / or \\"
    if ":" in element_id:
        return "it holds a colon"
    if _CONTROL.search(element_id):
        return "it holds a control character"
    if element_id in (".", ".."):
        return "it is . or .."
    name = f"{element_id}.json"
    fault = _segment_fault(name)
    return f"as {_json_text(name)} it {fault}" if fault is not None else None


def _inside(folder: Path, rel: str) -> bool:
    """True when ``folder / rel``, resolved, is a path under ``folder``, resolved (neither need exist yet):
    the second guard of every writer that names a file from an id, behind its character rule, so a path
    the rule did not foresee is refused before anything is written."""
    base = folder.resolve()
    target = (folder / rel).resolve()
    return target != base and target.is_relative_to(base)


def _plain_name_inside(base: Path, name: str) -> bool:
    """``_inside`` for one plain name (``Path(name).name == name``, which the caller checks first) in a
    folder already resolved, so a writer naming many files in one folder resolves the folder once
    (``Path.resolve`` is the costly part on Windows). Only for a plain name: a drive-relative name such as
    ``C:evil.json`` joins a resolved folder on drive C as ``evil.json`` inside it, where ``_inside`` on a
    relative folder refuses it."""
    target = (base / name).resolve()
    return target != base and target.is_relative_to(base)


def _one_file_in(filename: str, bases: Iterable[Path]) -> bool:
    """True when ``filename`` joins as one plain name (a drive-relative ``C:evil.json`` joined to a path on
    drive C keeps the folder but names ``evil.json``) and its path lies inside each of ``bases``, folders
    the caller has resolved."""
    return Path(filename).name == filename and all(_plain_name_inside(b, filename) for b in bases)


def element_filename(element_id: str, name: str | None) -> str:
    """``<slug>--<tail8>.json``; an unsluggable name gives ``<full-id>.json`` (§3.2)."""
    slug = slugify(name)
    return f"{slug}{SLUG_ID_SEP}{id_tail(element_id)}.json" if slug else f"{element_id}.json"


def element_filename_full_id(element_id: str, name: str | None) -> str:
    """The collision fallback: the full id in place of the tail (Atlas ``elementFilenameFullId``)."""
    slug = slugify(name)
    return f"{slug}{SLUG_ID_SEP}{element_id}.json" if slug else f"{element_id}.json"


def _name_of(body: Mapping[str, Any]) -> str | None:
    name = body.get("name")
    return name if isinstance(name, str) else None


def resolve_filenames(elements: Iterable[tuple[str, str | None]]) -> dict[str, str]:
    """★ The writer collision rule (§3.2, MUST): id -> filename for ONE type directory.

    Two elements whose short names would land on one path (compared by the folder
    format's one fold, NFC then simple case folding, ``_fold_name``, because NTFS and
    APFS resolve such names to one file) are resolved id-ascending: the lowest id keeps
    the short form, every other claimant takes the full id. Deterministic across
    writers and re-runs, whatever order the elements came in.
    """
    from .worldfile import _fold_name  # worldfile imports this module

    names: dict[str, str | None] = {}
    buckets: dict[str, list[str]] = {}
    for element_id, name in elements:
        if element_id in names:
            raise ValueError(f"duplicate id {element_id!r} in one type directory")
        names[element_id] = name
        buckets.setdefault(_fold_name(element_filename(element_id, name)), []).append(element_id)
    out: dict[str, str] = {}
    for ids in buckets.values():
        for i, element_id in enumerate(sorted(ids)):
            maker = element_filename if i == 0 else element_filename_full_id
            out[element_id] = maker(element_id, names[element_id])
    return out


def _refuse_case_collisions(etype: str, names: Mapping[str, str]) -> None:
    """Raise ValueError when two of one type folder's final file names are one name under OW-18's fold
    (``_fold_name``: NFC, then simple case folding; the npm SDK's ``foldName``): a case-insensitive disk may
    keep one file for both (the collision rule buckets by the same fold, so what is left is a full-id name that
    folds onto another's name, or two ids that fold alike).
    The ids are walked in code point order and the first pair found is named, the lower id first, so both
    packages name the same pair (the schema distribution's fixtures/folder-writer/case-collide.cases.json)."""
    from .worldfile import _fold_name  # worldfile imports this module

    seen: dict[str, str] = {}
    for element_id in sorted(names):
        filename = names[element_id]
        first = seen.setdefault(_fold_name(filename), element_id)
        if first != element_id:
            a, b, file_a, file_b = (_json_text(s) for s in (first, element_id, names[first], filename))
            raise ValueError(
                f"{etype} element ids {a} and {b} give the file names {file_a} and {file_b}, which are one name once "
                "folded (NFC, then simple case folding), so a case-insensitive disk (NTFS, APFS) may keep one file for "
                "both."
            )


# ---------------------------------------------------------------------------
# Writer
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WriteReport:
    root: Path
    counts: dict[str, int]
    #: ids that took the full-id fallback under the collision rule
    collisions: list[str]
    #: each group left out whole, its key no element type -> how many bodies it held (0 when its value is no list)
    left_out: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def world_for_disk(world: Mapping[str, Any], counts: Mapping[str, int] | None = None) -> dict[str, Any]:
    """The ``world.json`` a writer emits for ``world`` (a wire ``GET /world`` body or a read folder's).

    - Every key is carried, in received order (§4.1: MUST NOT drop, MUST NOT invent).
    - ``time_range_current`` becomes ``time_current`` IN PLACE (§5, v0.3.5). If both
      spellings are present, both are kept: dropping one would be a drop.
    - ``snapshot_counts`` (§4.2, v0.3.6) belongs to snapshots only and is never
      carried forward: recounted from ``counts`` when ``snapshot_of`` is present,
      removed otherwise.
    - ``format_version`` is written at a folder's birth; a value already carried
      is kept, never rewritten.
    - ``source`` and ``exported_as`` (§4.2, v0.3.9) and ``producer`` (v0.3.14) are
      carried like any key, so a folder rewritten from a read one keeps its parent's
      verbatim, and one that has none gets none; ``export_world`` is what writes them
      fresh.
    - ``origin`` (§4.2, v0.3.16) is the world's first import as the server keeps it: carried
      as given, from ``GET /world`` or a read ``world.json``, never derived from ``source`` or
      ``producer``; a world that has none gets none.
    """
    wid = world.get("id")
    if not isinstance(wid, str) or not wid:
        raise ValueError("world.json requires a non-empty string `id` (§4.1)")
    if not isinstance(world.get("name"), str):
        raise ValueError("world.json requires a string `name` (it MAY be empty) (§4.1)")
    out: dict[str, Any] = {}
    for key, value in world.items():
        disk_key = WIRE_TO_DISK_WORLD_KEYS.get(key, key)
        out[key if disk_key in world else disk_key] = value
    if "snapshot_counts" in out:
        if "snapshot_of" in out and counts is not None:
            out["snapshot_counts"] = {t: n for t, n in counts.items() if n}
        else:
            del out["snapshot_counts"]
    out.setdefault("format_version", FORMAT_VERSION)
    return out


def _came(value: object) -> str:
    """What came where a mapping was wanted, for the refusal's words."""
    if value is None or isinstance(value, bool):
        return repr(value)
    if isinstance(value, int | float):
        return f"the number {value!r}"
    return "a string" if isinstance(value, str) else f"a {type(value).__name__}"


def _how_many(bodies: object) -> int:
    """How many bodies a group that is left out held: counted, none of them looked at. 0 when it is no list."""
    if isinstance(bodies, str | bytes | Mapping) or not isinstance(bodies, Iterable):
        return 0
    return sum(1 for _ in bodies)


def _left_out_warning(left_out: Mapping[str, int]) -> str:
    groups = ", ".join(f"{key!r} ({n} element{'' if n == 1 else 's'})" for key, n in left_out.items())
    return (
        f"write_folder: left out each group whose key is not an element type: {groups}. The rest is written, and the "
        f"report's left_out holds these. The types are {', '.join(sorted(ELEMENT_TYPES))}."
    )


def write_folder(
    root: str | os.PathLike[str],
    world: Mapping[str, Any],
    elements: Mapping[str, Iterable[Mapping[str, Any]]],
) -> WriteReport:
    """Write one world folder at ``root``. ``elements`` maps type -> element bodies.

    Bodies are written whole and untouched: no field stripped, added or reordered
    (§3.3 binds foreign values byte-for-byte, §4.2 keeps server-managed fields).
    The one exception is a stub (``known_of: true``, §4.4): it is written as it is,
    its kept keys, the fields it holds a value for and ``known_of``, never its unset
    fields (``known_of_for_disk``).
    Within a type, a repeated id keeps its LAST body (id-keyed overwrite, the
    spec's answer to a keyset walk that met a mid-walk write), so a stub that later
    arrives whole is written whole, without ``known_of`` (§4.4 rule 4). The same id
    under two types is an error, and so is an id that cannot name a file (one that
    is empty, holds ``/``, ``\\``, ``:`` or a control character, or is ``.`` or ``..``:
    as ``<id>.json`` it would leave its type folder or name a hidden file), whatever
    the name, a file name whose path would not lie inside its type folder, and two
    elements of one type whose file names, once the collision rule has chosen them,
    are one name folded, NFC then simple case folding (ids such as ``Ab1`` and ``ab1``:
    a case-insensitive disk may keep one file for both), all before anything is written. The world's
    id names no path.

    A group whose key is not one of the 22 types is left out whole and the rest is written: its
    bodies are never read as another type, whatever their own ``type`` says. It is never silent:
    ``WriteReport.left_out`` holds each such key with its count, and one ``UserWarning`` names
    them. ``elements`` that is not a mapping is a ``TypeError`` before anything is written. So the
    two halves of a world's download, its ``world`` and its ``elements``, can be handed over as they are.

    ``root`` must not exist, or be an empty directory: this writes a folder's
    birth, never over another folder (stale files from renamed or deleted
    elements would survive a merge-write). The tree is built in a sibling temp
    directory and renamed into place, so a crash never leaves a folder that
    looks complete.
    """
    if not isinstance(elements, Mapping):
        raise TypeError(
            "write_folder: elements is a mapping from an element type to a list of element bodies, such as "
            f"{{'character': [{{'id': '…', 'name': 'Ada'}}]}}; got {_came(elements)}."
        )
    root = Path(root)
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise FileExistsError(f"{root} exists and is not an empty directory; a folder is written whole, once")

    by_type: dict[str, dict[str, Mapping[str, Any]]] = {}
    owner: dict[str, str] = {}
    left_out: dict[str, int] = {}
    for etype, bodies in elements.items():
        if etype not in ELEMENT_TYPES:
            left_out[etype] = _how_many(bodies)
            continue
        slot = by_type.setdefault(etype, {})
        for body in bodies:
            eid = body.get("id")
            if not isinstance(eid, str):
                raise ValueError(f"{etype} element without a non-empty string id: {dict(body)!r:.200}")
            why = _unsafe_id_why(eid)
            if why is not None:
                raise ValueError(f"{etype} element id {_json_text(eid)} cannot be a file name: {why}.")
            if owner.setdefault(eid, etype) != etype:
                raise ValueError(f"id {eid} appears under both {owner[eid]} and {etype}")
            slot.pop(eid, None)  # last wins, and takes the last position
            slot[eid] = body

    # Every file's name, each held inside its type folder, in the temp folder it is written to and in the
    # finished folder it is renamed to, before anything is written.
    tmp = root.parent / f".{root.name}.tmp-{uuid.uuid4().hex[:8]}"
    names_by_type: dict[str, dict[str, str]] = {}
    named, to_write = 0, sum(map(len, by_type.values()))
    for etype in ELEMENT_TYPES:
        if by_type.get(etype):
            names = resolve_filenames((eid, _name_of(b)) for eid, b in by_type[etype].items())
            bases = ((tmp / ELEMENTS_DIR / etype).resolve(), (root / ELEMENTS_DIR / etype).resolve())
            for eid, filename in names.items():
                named += 1
                tick("name", named, to_write)
                if not _one_file_in(filename, bases):
                    raise ValueError(
                        f"{etype} element id {_json_text(eid)} gives the file name "
                        f"{_json_text(filename)}, which does not lie inside its type folder."
                    )
            _refuse_case_collisions(etype, names)
            names_by_type[etype] = names

    if left_out:  # before the disk is touched, so a caller who makes warnings errors has nothing half done
        warnings.warn(_left_out_warning(left_out), UserWarning, stacklevel=2)

    counts: dict[str, int] = {}
    collisions: list[str] = []
    written = 0
    tmp.mkdir(parents=True)
    try:
        with Tree(tmp.parent) as beside:  # so the temp folder too is no link when it is written to
            for etype in ELEMENT_TYPES:
                bodies_by_id = by_type.get(etype)
                if not bodies_by_id:
                    continue  # §4: empty type directories are omitted
                names = names_by_type[etype]
                for eid, body in bodies_by_id.items():
                    filename = names[eid]
                    if filename != element_filename(eid, _name_of(body)):
                        collisions.append(eid)
                    data = encode(known_of_for_disk(body) if is_known_of(body) else body)
                    beside.write(f"{tmp.name}/{ELEMENTS_DIR}/{etype}/{filename}", data)
                    written += 1
                    tick("write", written, to_write)
                counts[etype] = len(bodies_by_id)
            beside.write(f"{tmp.name}/{WORLD_FILE}", encode(world_for_disk(world, counts)))
        if root.exists():
            root.rmdir()  # empty, checked above
        root.parent.mkdir(parents=True, exist_ok=True)
        tmp.rename(root)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return WriteReport(root=root, counts=counts, collisions=collisions, left_out=left_out)


# ---------------------------------------------------------------------------
# Reader — never writes, moves or deletes anything.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FolderElement:
    id: str
    #: the declared ``type`` from the body when it is one of the 22 slugs as written, else the directory's
    type: str
    #: True when ``type`` came from the directory: the body declared none, or held something that
    #: declares nothing (fixture README: infer it, but FLAG the inference)
    type_inferred: bool
    #: the parsed body exactly as on disk; the reader adds nothing to it (no ``type`` is injected)
    body: dict[str, Any]
    path: Path
    layout: Literal["elements", "spatial"]

    @property
    def known_of(self) -> bool:
        """True for a stub (``known_of: true``, §4.4): known of, never whole. Its absent fields are
        unknown, not empty, and it is never pushed."""
        return is_known_of(self.body)


@dataclass(frozen=True)
class SkippedFile:
    path: Path
    reason: str


@dataclass(frozen=True)
class DuplicateId:
    id: str
    kept: Path
    ignored: Path


@dataclass
class Folder:
    root: Path
    world: dict[str, Any] | None
    #: from ``elements/``, keyed by in-file id
    elements: dict[str, FolderElement] = field(default_factory=dict)
    #: from the legacy ``spatial/`` layout, kept separate (fixture README's recommended reading)
    legacy: dict[str, FolderElement] = field(default_factory=dict)
    skipped: list[SkippedFile] = field(default_factory=list)
    duplicates: list[DuplicateId] = field(default_factory=list)
    #: directories under ``elements/``/``spatial/`` that are not type directories
    ignored_dirs: list[Path] = field(default_factory=list)
    #: files (and type directories) that were listed and went away while the folder was read, in path order;
    #: a renamed file's old name is one. Look here before you delete what the folder lacks.
    gone: list[Path] = field(default_factory=list)

    def all_elements(self) -> dict[str, FolderElement]:
        """The union Atlas reads: ``elements/`` plus ``spatial/``; ``elements/`` wins on a shared id (§4, v0.3.8)."""
        return {**self.legacy, **self.elements}

    @property
    def in_both_layouts(self) -> list[str]:
        """Ids found under both ``elements/`` and ``spatial/``, sorted. A writer never leaves one so
        (§4, v0.3.8, one id one file), so each is a folder some writer got wrong: a reader serves the
        ``elements/`` copy (``all_elements``) and SHOULD log these."""
        return sorted(self.elements.keys() & self.legacy.keys())

    @property
    def known_of(self) -> list[str]:
        """Ids of the stubs among ``all_elements`` (§4.4, ``known_of: true``), sorted: elements this
        folder knows of but does not hold whole."""
        return sorted(eid for eid, el in self.all_elements().items() if el.known_of)

    @property
    def server_world_id(self) -> str | None:
        """§4.1 (v0.3.6): prefer ``api.world_id`` when present, fall back to ``id``."""
        if self.world is None:
            return None
        api = self.world.get("api")
        if isinstance(api, Mapping) and isinstance(api.get("world_id"), str) and api["world_id"]:
            return str(api["world_id"])
        wid = self.world.get("id")
        return wid if isinstance(wid, str) else None

    @property
    def time_current(self) -> Any:
        """§5: accept both spellings forever, prefer a non-null ``time_current`` (a null one beside
        ``time_range_current`` reads the range: clarified 2026-10-17)."""
        if self.world is None:
            return None
        if self.world.get("time_current") is not None:
            return self.world["time_current"]
        if "time_range_current" in self.world:
            return self.world["time_range_current"]
        return self.world.get("time_current")


def _reject_constant(token: str) -> Any:
    raise ValueError(f"{token} is not JSON")


def _parse_json(data: bytes) -> Any:
    return _outside_json.loads(data.decode("utf-8-sig"), parse_constant=_reject_constant)


_FIXED_NAMES: tuple[tuple[str, bool], ...] = (("world.json", False), ("elements", True), ("spatial", True))


def misnamed_fixed_name(paths: Iterable[str]) -> tuple[str, str] | None:
    """The first of the three fixed names (``world.json``, ``elements/``, ``spatial/``) that the paths
    (relative, ``/``-separated) hold only in another case: the name as written and the name the
    format wants, or None. A name held as written is never misnamed, whatever sits beside it. Names
    fold as OW-18 folds them, NFC and then simple case folding at Unicode 15.1, so ``spatial/``
    written with a long s (U+017F) first is ``spatial/`` in another case (folder spec 4.8)."""
    from .worldfile import _fold_name  # worldfile imports this module

    firsts: dict[str, bool] = {}
    for p in paths:
        first, slash, _ = p.partition("/")
        firsts[first] = firsts.get(first, False) or bool(slash)
    for name, is_folder in _FIXED_NAMES:
        if firsts.get(name) is is_folder:
            continue
        for first, folder in firsts.items():
            if folder is is_folder and first != name and _fold_name(first) == name:
                return (f"{first}/", f"{name}/") if is_folder else (first, name)
    return None


class FolderNameCaseError(ValueError):
    """A world folder holds ``world.json``, ``elements/`` or ``spatial/`` only in another case:
    refused with that cause, never read as a world with no elements (folder spec 4.8). ``found`` is
    the name as written, ``wanted`` the name the format wants."""

    def __init__(self, root: Path, found: str, wanted: str) -> None:
        self.root, self.found, self.wanted = root, found, wanted
        super().__init__(f"{root} holds {found} where the folder format names {wanted}: rename it {wanted}")


#: Why a link is in ``Folder.skipped``.
_A_LINK = "a link: not followed, so what it leads to was not read"

#: The mark of a whole world's download, one JSON file: its ``format`` line, and that alone (the API contract:
#: a reader keys on it and ignores a top-level key it does not know).
_DOWNLOAD_FORMAT = "onlyworlds-world-export"
#: Why such a file, standing as ``world.json``, is in ``Folder.skipped``.
_A_DOWNLOAD = (
    f"world.json is a whole world's download (its format is \"{_DOWNLOAD_FORMAT}\"), not a world folder's "
    "world.json, so nothing in it was read. To make a folder of it, load it as JSON and call "
    'write_folder(new_folder, download["world"], download["elements"])'
)


def read_folder(root: str | os.PathLike[str], *, legacy: bool = True) -> Folder:
    """Read a world folder. Opens files for reading only; the folder is never mutated.

    - Every ``*.json`` in a type directory is ingested and keyed on its in-file ``id``;
      the filename is never parsed (§3.1). A dot-prefixed file there is a tool's litter,
      not an element: skipped and listed (clarified 2026-10-17).
    - The three fixed names are read as written (from 0.151.0): ``world.json``, ``elements/`` and
      ``spatial/`` exactly so, by a listing of the root, so a disk that ignores case answers the same
      as one that does not. A folder holding one of them only in another case (``Elements/`` and no
      ``elements/``) raises ``FolderNameCaseError`` naming it, never reads as a world with none.
    - Names are read as written (ruled 2026-11-23): the extension is ``.json`` in lower case, so
      ``M.JSON`` is skipped and listed, and a type directory is the type word in lower case, so
      ``elements/Character/`` lands in ``ignored_dirs``. Two ids are the same id when they are
      written the same: one UUID in capitals and in lower case is two elements. Versions before
      0.145.0 read an extension and a directory name in any case.
    - A file that is not JSON, not an object, or has no non-empty string ``id`` is
      skipped, recorded in ``skipped``, and left where it is (§4.1).
    - A ``world.json`` that is a whole world's download (its ``format`` is ``onlyworlds-world-export``:
      one file with the world and all its elements) is no folder's ``world.json``: ``world`` is None,
      nothing in it is read, and ``skipped`` says what it is and how ``write_folder`` makes a folder of it.
    - A declared ``type`` beats the directory the file sits in. A declared type is a string exactly
      equal to one of the 22 type slugs (§4.1): anything else in ``type`` (an unknown word, another
      case such as ``"Location"``, a number, null) declares nothing, so the type is inferred from
      the directory and flagged (``type_inferred``), as for an absent one. Versions before 0.146.0
      took any non-empty string, in lower case.
    - ``spatial/{map,pin,zone,marker}/`` (Atlas through v1.0) is read into ``legacy``
      unless ``legacy=False``. A missing type directory is "none of that type".
    - A repeated id keeps the first file in path order (each name by code point, on every platform);
      the rest land in ``duplicates``.
    - A ``known_of: true`` file is a stub (§4.4): read as it is, flagged ``FolderElement.known_of``
      and listed in ``Folder.known_of``; nothing is filled in for the fields it lacks.
    - A link (a symbolic link, a Windows junction or mount point) is not followed, whatever it leads to:
      one that stands for ``world.json``, ``elements/``, ``spatial/``, a type directory or a ``.json`` file
      in one is in ``skipped``, its reason beginning ``a link:``. ``root`` itself may be a link or lie under
      one: it is resolved once, at the start. One put in while the folder is read is never read through
      either: the read starts again, and after five such starts raises ``OSError`` naming the path.
    - The answer is what one listing of the folder names. A file deleted while the folder is read is left
      out, and one renamed is in it once, under its new name: the folder is listed again, and only what was
      not read yet is read. When that goes on for five rounds, or the folder itself is gone, the read raises
      ``OSError``. ``gone`` holds what was listed and is not in the answer, ``world.json`` too, whose ``world``
      is None then (from 0.201.0).
    """
    root = Path(root)
    if not root.is_dir():
        return Folder(root=root, world=None)
    with Tree(root) as tree:
        return _read_tree(tree, legacy=legacy)


def _read_tree(tree: Tree, *, legacy: bool = True) -> Folder:
    """``read_folder`` for a folder that is open already."""
    seen: set[str] = set()
    for _ in range(TRIES - 1):
        try:
            return _read_once(tree, legacy, seen)
        except Linked:  # put in since its folder was listed: the next listing says what stands there
            continue
    return _read_once(tree, legacy, seen)


#: A file to read: its path in the folder, its path as the caller spells it, its layout and its type folder.
_Found = tuple[str, Path, Literal["elements", "spatial"], str]


def _read_once(tree: Tree, legacy: bool, seen: set[str]) -> Folder:
    """The answer is what one listing names, every file of it read. When one was gone at its turn the folder is
    listed again, and only the files not read yet are read; what that listing no longer names is not in the answer
    (a renamed file would be in it under both names), and stands in ``gone``. ``seen`` is every path listed so far."""
    data: dict[str, bytes] = {}
    gone: str | None = None
    for _ in range(TRIES):
        folder, found, has_world = _listing(tree, legacy, seen)
        tree.in_place()  # what was listed is the folder this read began with, never one put there since
        rels = [WORLD_FILE] if has_world else []
        gone = tree.read_new([*rels, *(f[0] for f in found if not isinstance(f, SkippedFile))], data)
        if gone is None:
            stands = {f.path.relative_to(folder.root).as_posix() if isinstance(f, SkippedFile) else f[0] for f in found}
            stands |= {*rels, *(f.path.relative_to(folder.root).as_posix() for f in folder.skipped)}
            folder.gone = [folder.root / rel for rel in sorted(seen - stands)]
            return _parsed(folder, found, data, has_world)
    raise FileNotFoundError(errno.ENOENT, "gone each time the folder was listed and read", str(tree.root / str(gone)))


def _listing(tree: Tree, legacy: bool, seen: set[str]) -> tuple[Folder, list[SkippedFile | _Found], bool]:
    """The folder with nothing read yet, what is in it in the order it is served, and whether it has a world.json.
    Each file it names goes into ``seen``, and each folder that was gone when its own turn came."""
    root = tree.root
    folder = Folder(root=root, world=None)
    top = {e.name: e for e in tree.entries("") or ()}
    misnamed = misnamed_fixed_name(f"{n}/" if e.folder else n for n, e in top.items())
    if misnamed:
        raise FolderNameCaseError(root, *misnamed)

    found: list[SkippedFile | _Found] = []
    world_entry = top.get(WORLD_FILE)
    if world_entry is not None and world_entry.link:
        folder.skipped.append(SkippedFile(root / WORLD_FILE, _A_LINK))
    has_world = world_entry is not None and not world_entry.link and not world_entry.folder
    if has_world:
        seen.add(WORLD_FILE)

    def inside(rel: str) -> list[Entry]:
        entries = tree.entries(rel)
        if entries is None:
            seen.add(rel)
        else:  # there again, if an earlier listing met it gone
            seen.discard(rel)
        return sorted(entries or ())

    layouts: list[tuple[Literal["elements", "spatial"], tuple[str, ...]]] = [("elements", ELEMENT_TYPES)]
    if legacy:
        layouts.append(("spatial", LEGACY_SPATIAL_TYPES))
    for layout, allowed in layouts:
        dir_name = ELEMENTS_DIR if layout == "elements" else LEGACY_SPATIAL_DIR
        base = top.get(dir_name)  # as written: a disk that ignores case would open Elements/ here
        if base is not None and base.link:
            found.append(SkippedFile(root / dir_name, _A_LINK))
        if base is None or base.link or not base.folder:
            continue
        # By name in code point order (the format's one order), never by Path: a Windows path sorts
        # case-blind, so a duplicate id would keep a different file there than on Linux or macOS.
        for tdir in inside(dir_name):
            # Names are read as written: a type folder is the type word in lower case, one of the 22.
            dir_type = tdir.name
            if tdir.link and dir_type in allowed:
                found.append(SkippedFile(root / dir_name / dir_type, _A_LINK))
                continue
            if not tdir.folder:
                continue
            if dir_type not in allowed:
                folder.ignored_dirs.append(root / dir_name / dir_type)
                continue
            for e in inside(f"{dir_name}/{dir_type}"):
                if not (e.file or e.link) or not e.name.lower().endswith(".json"):
                    continue
                path = root / dir_name / dir_type / e.name
                if e.link:
                    found.append(SkippedFile(path, _A_LINK))
                elif e.name.startswith("."):
                    found.append(SkippedFile(path, "a dot-prefixed file: a tool's litter, not an element"))
                elif not e.name.endswith(".json"):
                    found.append(SkippedFile(path, "the extension is not .json in lower case: not read"))
                else:
                    seen.add(f"{dir_name}/{dir_type}/{e.name}")
                    found.append((f"{dir_name}/{dir_type}/{e.name}", path, layout, dir_type))

    return folder, found, has_world


def _parsed(folder: Folder, found: list[SkippedFile | _Found], data: dict[str, bytes], has_world: bool) -> Folder:
    """``folder`` with its files, read, as the world and its elements."""
    root = folder.root
    if has_world:
        try:
            parsed = _parse_json(data.pop(WORLD_FILE))
        except (ValueError, UnicodeDecodeError) as exc:
            folder.skipped.append(SkippedFile(root / WORLD_FILE, f"world.json unreadable: {exc}"))
        else:
            if not isinstance(parsed, dict):
                folder.skipped.append(SkippedFile(root / WORLD_FILE, "world.json is not a JSON object"))
            elif parsed.get("format") == _DOWNLOAD_FORMAT:
                folder.skipped.append(SkippedFile(root / WORLD_FILE, _A_DOWNLOAD))
            else:
                folder.world = parsed

    for n, item in enumerate(found, 1):
        tick("check", n, len(found))
        if isinstance(item, SkippedFile):
            folder.skipped.append(item)
            continue
        rel, path, layout, dir_type = item
        try:
            body = _parse_json(data.pop(rel))
        except (ValueError, UnicodeDecodeError) as exc:
            folder.skipped.append(SkippedFile(path, f"unparseable JSON: {exc}"))
            continue
        if not isinstance(body, dict):
            folder.skipped.append(SkippedFile(path, "not a JSON object"))
            continue
        eid = body.get("id")
        if not isinstance(eid, str) or not eid:
            folder.skipped.append(SkippedFile(path, "no id: not an element"))
            continue
        # A declared type is a string exactly equal to one of the 22 slugs (§4.1): anything
        # else in `type` declares nothing, and the directory fills it.
        declared = body.get("type")
        has_declared = isinstance(declared, str) and declared in ELEMENT_TYPES
        element = FolderElement(
            id=eid,
            type=str(declared) if has_declared else dir_type,
            type_inferred=not has_declared,
            body=body,
            path=path,
            layout=layout,
        )
        sink = folder.elements if layout == "elements" else folder.legacy
        if eid in sink:
            folder.duplicates.append(DuplicateId(eid, sink[eid].path, path))
            continue
        sink[eid] = element
    return folder
