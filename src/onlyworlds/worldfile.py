"""The world file, ``.owworld``: one world folder in one zip (Folder Format spec §4.7).

The archive is transport, not format (§4): it holds a folder as ``folder.py`` reads and
writes it, byte for byte. Section numbers and the check numbers OW-1 to OW-22 below are
the spec's. The semantics are the TypeScript SDK's ``world-file.ts`` (the reference reader
and writer, 80 of 80 on the fixture set), ported, not translated.

THE READER (``read_world_file``) parses the central directory itself, zip64 included,
and runs every check on names, kinds, methods and sizes before it inflates anything. It
does not use ``zipfile`` to read: on Windows ``zipfile`` turns a ``\\`` in a name into
``/`` and decodes a name without the UTF-8 flag as cp437, which would hide two of the
refusals below. Each refusal raises ``WorldFileError`` with one ``reason``, checked in
the reference checker's order:

- ``not_openable``: not a zip, a spanned one, a broken entry, an entry holding fewer
  bytes than it declares, a CRC that fails.
- ``unsafe_path`` (OW-16, OW-19): a name that is not a plain relative path (``\\``, an
  empty, ``.`` or ``..`` segment, absolute, a drive), or a path that is both a file and
  a folder.
- ``link`` (OW-20): a Unix mode that is not a regular file or a directory.
- ``method`` (OW-21): encrypted, or a method other than stored or deflate.
- ``name`` (OW-22): a Windows device name, a trailing dot or space, one of ``<>:"|?*``
  or a control character, a non-ASCII name without the UTF-8 flag, a flagged name that
  is not UTF-8.
- ``duplicate`` (OW-17), ``collision`` (OW-18: NFC from UnicodeData and CompositionExclusions
  15.1, ``_nfc.py``, never ``unicodedata``; then simple case folding from the C and S rows of
  CaseFolding 15.1, ``_casefold.py``, never ``str.casefold()``).
- ``too_many``, ``too_big`` (OW-14, OW-15): past the budget by count or declared size,
  or an entry that holds more bytes than it declares.
- ``marker`` (OW-6): a root ``mimetype`` entry with other bytes than the media type.
  A marker is never required.
- ``not_a_world``, ``more_than_one`` (OW-2, OW-3, OW-5): no world, two worlds, a second
  ``world.json`` inside the world (one under ``records/`` is a producer's data; one under a
  dot-folder is a tool's, since a dot-folder is never a world), a ``world.json`` that will not
  parse or has no string id.

Files beside the world's folder and archive junk (``__MACOSX``, ``.DS_Store``,
``Thumbs.db``) are ignored (OW-4), still checked and counted. An ``api`` block in
``world.json`` is stripped and never returned (OW-10); without one, ``world.json`` keeps
its exact bytes (OW-11).

THE WRITER (``write_world_file``, ``world_file_bytes``) emits one world (OW-7, OW-12,
OW-13): the ``mimetype`` marker first and stored, then ``world.json`` (without ``api``)
and the folder's parts, ``elements/``, ``spatial/``, ``media/``, ``records/``, every entry
stamped 1980-01-01 00:00, in the UTF-8 byte order of its name, ``.json`` deflated and
everything else stored (the TypeScript writer's choice, so the two directories agree
method for method). Every other file in the folder is left out. A tool's dot-folder
travels only when handed in (``private_dir``), and makes the file a private copy, not a
portable ``.owworld`` (§4.1). A producer's records marked ``"private": true`` in
``records/RECORDS.json`` are left out whole unless asked (``include_private_records``;
OW-8, §4.5 rule 11), the manifest carried byte-exact either way. An element file carrying
``hidden: true`` is copied byte for byte unless the file is a share (``include_hidden=False``:
left out whole, and counted; folder format §4.8, ruled 2026-10-23). A share also leaves out
every file under ``media/`` that nothing in it names, and the tool's dot-folder
(``private_dir``) whoever hands it in (ruled 2027-01-01). The two
defaults differ on purpose: private records stay out unless asked, hidden elements stay in unless
the write is a share. Element files leave out the author fields unless asked
(``include_author_fields``): they record which member and which tool wrote each element, and by
which way it came in, which means nothing to someone the world is handed to. ``world.json`` leaves
out its own ``came_in`` with them.
"""

from __future__ import annotations

import errno
import io
import os
import re
import shutil
import struct
import uuid
import zipfile
import zlib
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import IO, Any, Literal, NoReturn
from urllib.parse import unquote

from . import _outside_json
from ._casefold import FOLD_RUNS
from ._jsonfmt import encode
from ._nfc import CLASS_RUNS, DECOMPOSITIONS, EXCLUSIONS
from ._own_picture import OwnPictures
from ._schema import AUTHOR_FIELDS
from ._unlinked import Linked, Tree
from ._watch import tick
from .folder import (
    _A_LINK,
    ELEMENTS_DIR,
    LEGACY_SPATIAL_DIR,
    WORLD_FILE,
    Folder,
    FolderElement,
    _read_tree,
    is_hidden,
    misnamed_fixed_name,
    slugify,
)

__all__ = [
    "MARKER_NAME",
    "REASONS",
    "WORLD_FILE_MAX_BYTES",
    "WORLD_FILE_MAX_ENTRIES",
    "WORLD_FILE_MEDIA_TYPE",
    "WORLD_FILE_PARTS",
    "WorldFile",
    "WorldFileError",
    "WorldFileReason",
    "nfc",
    "read_world_file",
    "simple_case_fold",
    "without_author_fields",
    "world_file_bytes",
    "write_world_file",
]

#: The marker's name and its exact bytes (OW-6): ASCII, no newline.
MARKER_NAME = "mimetype"
WORLD_FILE_MEDIA_TYPE = "application/vnd.onlyworlds.world+zip"

#: The budget, uncompressed: the floor every reader accepts (OW-15).
WORLD_FILE_MAX_BYTES = 2 * 1024**3
WORLD_FILE_MAX_ENTRIES = 500_000

#: The folder's parts, the only folders a portable copy holds beside ``world.json`` (OW-7).
WORLD_FILE_PARTS: tuple[str, ...] = (ELEMENTS_DIR, LEGACY_SPATIAL_DIR, "media", "records")

WorldFileReason = Literal[
    "unsafe_path",
    "too_big",
    "too_many",
    "not_a_world",
    "more_than_one",
    "not_openable",
    "duplicate",
    "collision",
    "link",
    "method",
    "name",
    "marker",
    "name_case",
]

#: The spec's one list of causes (§4.7), as the TypeScript reader names them.
REASONS: tuple[WorldFileReason, ...] = (
    "unsafe_path",
    "too_big",
    "too_many",
    "not_a_world",
    "more_than_one",
    "not_openable",
    "duplicate",
    "collision",
    "link",
    "method",
    "name",
    "marker",
    "name_case",
)

_MESSAGES: Mapping[WorldFileReason, str] = {
    "unsafe_path": "The world file holds a path that cannot be written safely.",
    "too_big": "The world file is bigger than the budget allows, or a file in it is bigger than it says.",
    "too_many": "The world file holds more files than the budget allows.",
    "not_a_world": "The file is not a world: it has no readable world.json with an id.",
    "name_case": "world.json, elements/, spatial/ or records/RECORDS.json is there, but in another case.",
    "more_than_one": "The file holds more than one world.",
    "not_openable": "The file is not a zip that can be read.",
    "duplicate": "The world file holds two entries with the same name.",
    "collision": "The world file holds two names that differ only in case or in how an accent is written.",
    "link": "The world file holds a link or a special file.",
    "method": "The world file holds an encrypted entry, or one compressed other than stored or deflate.",
    "name": "The world file holds a name that some disk cannot hold.",
    "marker": "The world file's mimetype entry is not the OnlyWorlds media type.",
}


WorldFault = Literal["too_deep", "not_json", "number_out_of_range"]
"""What is wrong with a ``world.json`` that is there and cannot be read, in the folder read report's words."""


class WorldFileError(ValueError):
    """A world file was refused, or could not be written; nothing was returned or written.

    ``reason`` is one of ``REASONS``, for a tool to word its own message. ``world_fault`` says, for a
    ``not_a_world`` whose ``world.json`` is there but cannot be read, what is wrong with it (``too_deep``,
    nested past the line; ``not_json``; ``number_out_of_range``, a number too large to read); it is None
    otherwise.
    """

    def __init__(self, reason: WorldFileReason, message: str | None = None, world_fault: WorldFault | None = None):
        super().__init__(message or _MESSAGES[reason])
        self.reason: WorldFileReason = reason
        self.world_fault: WorldFault | None = world_fault


def _refuse(reason: WorldFileReason, message: str | None = None) -> NoReturn:
    raise WorldFileError(reason, message)


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

_DRIVE = re.compile(r"^[A-Za-z]:")


def _path_fault(name: str) -> str | None:
    """OW-16, strict: why a name is not a plain relative path, or None."""
    if "\\" in name:
        return "holds a backslash"
    if name.startswith("/"):
        return "is absolute"
    if _DRIVE.match(name):
        return "names a drive"
    if any(seg in ("", ".", "..") for seg in name.split("/")):
        return "has an empty, . or .. segment"
    return None


_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
)
#: ``<>:"|?*`` and the control characters (Unicode Cc: U+0000 to U+001F, U+007F to U+009F).
_BAD_CHAR = re.compile('[<>:"|?*\x00-\x1f\x7f-\x9f]')
#: Half of a surrogate pair: a name that is not well-formed Unicode, which no archive name (UTF-8) can carry; written
#: out it would become another name (U+FFFD). A Python str never holds a whole pair as two halves.
_LONE_SURROGATE = re.compile("[\ud800-\udfff]")


def _segment_fault(seg: str) -> str | None:
    """OW-22 for one segment: why it would not land on every disk, or None. The words name no segment, so
    the folder writer's id check (``_unsafe_id_why``, on ``<id>.json``) says the same reason as an archive's."""
    if _LONE_SURROGATE.search(seg):
        return "is not well-formed Unicode: it holds half of a surrogate pair"
    if _BAD_CHAR.search(seg):
        return "holds a reserved or control character"
    if seg.endswith((".", " ")):
        return "ends in a dot or a space"
    if seg.split(".")[0].upper() in _RESERVED:
        return "is a Windows device name"
    return None


def _name_fault(name: str) -> str | None:
    """OW-22: why a name would not land on every disk, or None."""
    for seg in name.split("/"):
        fault = _segment_fault(seg)
        if fault is not None:
            return f"segment {seg!r} {fault}"
    return None


def _is_junk(path: str) -> bool:
    """Archive junk a re-zipped folder picks up on the way: never part of a world."""
    return any(seg in ("__MACOSX", ".DS_Store", "Thumbs.db") for seg in path.split("/"))


@cache
def _fold_table() -> dict[int, int]:
    table: dict[int, int] = {}
    for start, count, stride, delta in FOLD_RUNS:
        for k in range(count):
            table[start + k * stride] = start + k * stride + delta
    return table


def simple_case_fold(text: str) -> str:
    """Unicode 15.1 simple case folding (CaseFolding.txt, C and S rows), code point by code point.

    What OW-18 applies after NFC. A code point the table does not map folds to itself; a fold
    a later Unicode adds stays out until the fixture set's pin moves.
    """
    return text.translate(_fold_table())


# Hangul syllables are not in UnicodeData's mappings: they decompose and compose by arithmetic (UAX #15).
_S_BASE, _L_BASE, _V_BASE, _T_BASE = 0xAC00, 0x1100, 0x1161, 0x11A7
_L_COUNT, _V_COUNT, _T_COUNT = 19, 21, 28
_N_COUNT = _V_COUNT * _T_COUNT
_S_COUNT = _L_COUNT * _N_COUNT


@cache
def _nfc_tables() -> tuple[dict[int, int], dict[int, tuple[int, ...]], dict[tuple[int, int], int]]:
    """Classes, full canonical decompositions, and the primary composites by their pair."""
    classes = {start + k: cls for start, count, cls in CLASS_RUNS for k in range(count)}
    mappings = {row[0]: row[1:] for row in DECOMPOSITIONS}
    excluded = set(EXCLUSIONS)
    # Full composition exclusion: the listed ones, singletons, and non-starter decompositions.
    pairs = {
        (to[0], to[1]): c
        for c, to in mappings.items()
        if len(to) == 2 and c not in excluded and c not in classes and to[0] not in classes
    }

    def full(c: int) -> tuple[int, ...]:
        to = mappings.get(c)
        return (c,) if to is None else tuple(x for t in to for x in full(t))

    return classes, {c: full(c) for c in mappings}, pairs


def _compose(a: int, b: int, pairs: dict[tuple[int, int], int]) -> int | None:
    lv, v = a - _L_BASE, b - _V_BASE
    if 0 <= lv < _L_COUNT and 0 <= v < _V_COUNT:
        return _S_BASE + (lv * _V_COUNT + v) * _T_COUNT
    s, t = a - _S_BASE, b - _T_BASE
    if 0 <= s < _S_COUNT and s % _T_COUNT == 0 and 0 < t < _T_COUNT:
        return a + t
    return pairs.get((a, b))


def nfc(text: str) -> str:
    """Normalization Form C as Unicode 15.1's own files define it, the NFC OW-18 applies before folding.

    UAX #15 from UnicodeData and CompositionExclusions 15.1 (``_nfc.py``): full canonical
    decomposition, canonical ordering, canonical composition. Never ``unicodedata``, which is the
    interpreter's Unicode (16.0 on Python 3.14 joins 20 code points that 15.1 leaves unassigned). A
    code point 15.1 leaves unassigned stays as it is; lone surrogates pass through.
    """
    if not text or max(text) < "\xc0":  # below U+00C0 nothing decomposes and nothing has a class
        return text
    classes, decompositions, pairs = _nfc_tables()

    cps: list[int] = []
    for ch in text:
        c = ord(ch)
        s = c - _S_BASE
        if 0 <= s < _S_COUNT:
            cps += (_L_BASE + s // _N_COUNT, _V_BASE + s % _N_COUNT // _T_COUNT)
            if s % _T_COUNT:
                cps.append(_T_BASE + s % _T_COUNT)
        else:
            cps += decompositions.get(c, (c,))

    # Canonical ordering: each run of nonzero classes sorted by class, stably.
    i = 0
    while i < len(cps):
        j = i
        while j < len(cps) and cps[j] in classes:
            j += 1
        if j - i > 1:
            cps[i:j] = sorted(cps[i:j], key=classes.__getitem__)
        i = j + 1

    # Canonical composition: each code point joins the last starter unless one between blocks it.
    out: list[int] = []
    starter = -1
    last = 0
    for c in cps:
        k = classes.get(c, 0)
        if starter >= 0 and (len(out) - 1 == starter or 0 < last < k):
            composed = _compose(out[starter], c, pairs)
            if composed is not None:
                out[starter] = composed
                continue
        if not k:
            starter = len(out)
        last = k
        out.append(c)
    return "".join(map(chr, out))


def _fold_name(name: str) -> str:
    """OW-18's one fold for every reader: NFC, then simple case folding. ``/`` folds to itself."""
    return simple_case_fold(nfc(name))


def _check_collisions(names: Iterable[str]) -> None:
    """OW-18 over every name and every folder a name implies: two that fold to one refuse."""
    by_fold: dict[str, str] = {}
    seg_fold: dict[str, str] = {}
    done: set[str] = set()
    for raw in names:
        segs = (raw[:-1] if raw.endswith("/") else raw).split("/")
        prefix = ""
        folded = ""
        for i, seg in enumerate(segs):
            f = seg_fold.get(seg)
            if f is None:
                f = seg_fold[seg] = _fold_name(seg)
            prefix = f"{prefix}/{seg}" if i else seg
            folded = f"{folded}/{f}" if i else f
            if prefix in done:
                continue
            done.add(prefix)
            other = by_fold.get(folded)
            if other is not None:
                _refuse("collision", f"The names {other!r} and {prefix!r} are one name after NFC and case folding.")
            by_fold[folded] = prefix


def _check_file_and_folder(files: set[str]) -> None:
    """OW-19: a path that is a file and also a folder of another file cannot land on a disk."""
    seen: set[str] = set()
    for name in sorted(files):
        segs = name.split("/")
        prefix = ""
        for i in range(len(segs) - 1):
            prefix = f"{prefix}/{segs[i]}" if i else segs[i]
            if prefix in seen:
                continue
            seen.add(prefix)
            if prefix in files:
                _refuse("unsafe_path", f"{prefix!r} is a file and a folder.")


# ---------------------------------------------------------------------------
# The central directory
# ---------------------------------------------------------------------------

_SIG_LOCAL = 0x04034B50
_SIG_CENTRAL = 0x02014B50
_SIG_END = b"PK\x05\x06"
_SIG_END64 = 0x06064B50
_SIG_LOCATOR64 = 0x07064B50
_MAX32 = 0xFFFFFFFF
_FLAG_ENCRYPTED = 0x0001
_FLAG_STRONG_ENCRYPTION = 0x0040
_FLAG_UTF8 = 0x0800
_S_IFMT = 0o170000
_S_IFREG = 0o100000
_S_IFDIR = 0o040000


@dataclass(frozen=True)
class _Cd:
    name: str
    flags: int
    method: int
    crc: int
    csize: int
    usize: int
    offset: int
    external: int
    #: the name's bytes hold a byte past ASCII
    non_ascii: bool
    #: the UTF-8 flag is set and the name is not UTF-8
    bad_utf8: bool


class _Bytes:
    """Little-endian reads that refuse past the end, never wrap or guess."""

    def __init__(self, data: bytes):
        self.data = data

    def u16(self, off: int) -> int:
        if off < 0 or off + 2 > len(self.data):
            _refuse("not_openable", "The zip is cut short.")
        return int(struct.unpack_from("<H", self.data, off)[0])

    def u32(self, off: int) -> int:
        if off < 0 or off + 4 > len(self.data):
            _refuse("not_openable", "The zip is cut short.")
        return int(struct.unpack_from("<I", self.data, off)[0])

    def u64(self, off: int) -> int:
        if off < 0 or off + 8 > len(self.data):
            _refuse("not_openable", "The zip is cut short.")
        return int(struct.unpack_from("<Q", self.data, off)[0])


def _zip64_fields(body: bytes) -> Iterable[int]:
    """The 8-byte values of a zip64 extra field, in order; one asked past its end is ``not_openable``."""
    for r in range(0, len(body) - 7, 8):
        yield int(struct.unpack_from("<Q", body, r)[0])
    _refuse("not_openable", "A zip64 extra field is short.")


def _central_directory(data: bytes) -> list[_Cd]:
    """Every entry of the central directory, zip64 included, or ``not_openable``. Inflates nothing."""
    b = _Bytes(data)
    n = len(data)
    end = data.rfind(_SIG_END, max(0, n - 22 - 0xFFFF), n - 18) if n >= 22 else -1
    if end < 0:
        _refuse("not_openable", "The file is not a zip: it has no end of central directory.")
    this_disk, cd_disk = b.u16(end + 4), b.u16(end + 6)
    if not ((this_disk == 0 and cd_disk == 0) or (this_disk == 0xFFFF and cd_disk == 0xFFFF)):
        _refuse("not_openable", f"The zip spans disks (its end record says disk {this_disk}, the directory {cd_disk}).")
    cd_size, cd_offset = b.u32(end + 12), b.u32(end + 16)
    loc = end - 20
    if loc >= 0 and b.u32(loc) == _SIG_LOCATOR64:
        if b.u32(loc + 4) != 0 or b.u32(loc + 16) > 1:
            _refuse("not_openable", "The zip spans disks (zip64).")
        rec = b.u64(loc + 8)
        if rec + 56 > n or b.u32(rec) != _SIG_END64:
            _refuse("not_openable", "The zip64 end record is missing.")
        if b.u32(rec + 16) != 0 or b.u32(rec + 20) != 0:
            _refuse("not_openable", "The zip spans disks (zip64).")
        cd_size, cd_offset = b.u64(rec + 40), b.u64(rec + 48)
    cd_end = cd_offset + cd_size
    if cd_end > n:
        _refuse("not_openable", "The central directory lies past the end of the file.")
    out: list[_Cd] = []
    p = cd_offset
    while p < cd_end:
        if p + 46 > cd_end or b.u32(p) != _SIG_CENTRAL:
            _refuse("not_openable", "The central directory is broken.")
        flags = b.u16(p + 8)
        nlen, elen, clen = b.u16(p + 28), b.u16(p + 30), b.u16(p + 32)
        name_bytes = data[p + 46 : p + 46 + nlen]
        extra = data[p + 46 + nlen : p + 46 + nlen + elen]
        csize, usize, offset = b.u32(p + 20), b.u32(p + 24), b.u32(p + 42)
        if _MAX32 in (usize, csize, offset):
            q = 0
            while q + 4 <= len(extra):
                tag, size = struct.unpack_from("<HH", extra, q)
                if tag != 0x0001:
                    q += 4 + size
                    continue
                fields = iter(_zip64_fields(extra[q + 4 : q + 4 + size]))
                if usize == _MAX32:
                    usize = next(fields)
                if csize == _MAX32:
                    csize = next(fields)
                if offset == _MAX32:
                    offset = next(fields)
                break
        non_ascii = any(x > 0x7F for x in name_bytes)
        bad_utf8 = False
        if flags & _FLAG_UTF8:
            try:
                name = name_bytes.decode("utf-8")
            except UnicodeDecodeError:
                name, bad_utf8 = name_bytes.decode("latin-1"), True
        else:
            name = name_bytes.decode("latin-1")
        out.append(
            _Cd(
                name=name,
                flags=flags,
                method=b.u16(p + 10),
                crc=b.u32(p + 16),
                csize=csize,
                usize=usize,
                offset=offset,
                external=b.u32(p + 38),
                non_ascii=non_ascii,
                bad_utf8=bad_utf8,
            )
        )
        p += 46 + nlen + elen + clen
    if p != cd_end:
        _refuse("not_openable", "The central directory is broken.")
    return out


def _inflate(b: _Bytes, e: _Cd) -> bytes:
    """An entry's bytes, never inflated more than one byte past the size it declares (OW-14)."""
    data = b.data
    off = e.offset
    if off + 30 > len(data) or b.u32(off) != _SIG_LOCAL:
        _refuse("not_openable", f"{e.name}: no local header at its offset.")
    start = off + 30 + b.u16(off + 26) + b.u16(off + 28)
    payload = data[start : start + e.csize]
    if e.method == 0:
        out = payload
    else:
        inflater = zlib.decompressobj(-zlib.MAX_WBITS)
        try:
            out = inflater.decompress(payload, e.usize + 1)
        except zlib.error:
            _refuse("not_openable", f"{e.name}: its deflate stream is broken.")
        if len(out) <= e.usize and not inflater.eof:
            _refuse("not_openable", f"{e.name}: its deflate stream is cut short.")
        # OW-14's size bullet speaks of the compressed size too (ruled 2026-10-24): bytes after the stream's
        # end are no part of it, so a stream that ends before its declared compressed size is a broken entry.
        left = len(inflater.unused_data)
        if len(out) <= e.usize and left:
            _refuse(
                "not_openable", f"{e.name}: its deflate stream ends {left} bytes before its declared compressed size."
            )
    if len(out) > e.usize:
        _refuse("too_big", f"{e.name} holds more than the {e.usize} bytes it declares.")
    if len(out) != e.usize:
        _refuse("not_openable", f"{e.name} holds {len(out)} bytes and declares {e.usize}.")
    if zlib.crc32(out) != e.crc:
        _refuse("not_openable", f"{e.name} fails its CRC.")
    return out


# ---------------------------------------------------------------------------
# world.json
# ---------------------------------------------------------------------------

#: ECMAScript's WhiteSpace and LineTerminator, what ``String.prototype.trim`` strips: OW-3's
#: "a non-empty string once trimmed" is the TypeScript reader's trim, not ``str.strip()``.
_JS_SPACE = "".join(
    map(chr, (0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x20, 0xA0, 0x1680, *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F))
) + "".join(map(chr, (0x205F, 0x3000, 0xFEFF)))
_BOM = chr(0xFEFF)


def _reject_constant(token: str) -> Any:
    raise ValueError(f"{token} is not JSON")


def _parse_world(data: bytes) -> dict[str, Any]:
    text = data.decode("utf-8", errors="replace").removeprefix(_BOM)
    try:
        meta = _outside_json.loads(text, parse_constant=_reject_constant)
    except ValueError as e:
        fault: WorldFault = (
            "too_deep"
            if str(e) == _outside_json._TOO_DEEP
            else "number_out_of_range"
            if str(e).startswith("a number ")
            else "not_json"
        )
        raise WorldFileError("not_a_world", None, fault) from None
    if not isinstance(meta, dict):
        _refuse("not_a_world")
    wid = meta.get("id")
    if not isinstance(wid, str) or not wid.strip(_JS_SPACE):
        _refuse("not_a_world")
    return meta


def _without_link(data: bytes, meta: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    """``world.json`` without its ``api`` block (OW-10): the link and its key never travel.

    Untouched bytes when there is none (OW-11); otherwise the rest, written by the folder
    writer's serializer (``JSON.stringify(rest, null, 2)``), every other key in its order.
    """
    if "api" not in meta:
        return data, meta
    rest = {k: v for k, v in meta.items() if k != "api"}
    return encode(rest), rest


# ---------------------------------------------------------------------------
# The reader
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WorldFile:
    """A world file, read: what ``read_world_file`` returns, and nothing was written yet."""

    world_id: str
    #: ``world.json``'s ``name`` as the file has it; ``""`` when it has none
    name: str
    #: ``world.json``, parsed, without ``api``
    world: dict[str, Any]
    #: the world's files, relative to its folder, ``world.json`` included (without ``api``),
    #: in code point order of the path (the UTF-8 byte order, OW-13)
    entries: dict[str, bytes] = field(repr=False)
    #: the one top-level folder the world sat in, or None for a world at the archive's root
    top: str | None = None

    def to_folder(self, dest: str | os.PathLike[str]) -> Path:
        """Write the world as a folder at ``dest``, every entry byte for byte (OW-8, OW-9).

        ``dest`` must not exist, or be an empty directory, as for ``write_folder``: a folder
        is written whole, once, never over another. The tree is built in a sibling temp
        directory and renamed into place, so a crash never leaves a folder that looks
        complete. ``read_folder(dest)`` opens what this writes.
        """
        root = Path(dest)
        if root.exists() and (not root.is_dir() or any(root.iterdir())):
            raise FileExistsError(f"{root} exists and is not an empty directory; a folder is written whole, once")
        # The reader checked every path; a WorldFile built by hand is checked here, before any write.
        for rel in self.entries:
            if _path_fault(rel) or _name_fault(rel):
                _refuse("unsafe_path", f"The path {rel!r} cannot be written safely.")
        _check_collisions(self.entries)
        _check_file_and_folder(set(self.entries))
        tmp = root.parent / f".{root.name}.tmp-{uuid.uuid4().hex[:8]}"
        tmp.mkdir(parents=True)
        try:
            with Tree(tmp.parent) as beside:  # so the temp folder too is no link when it is written to
                for rel, data in self.entries.items():
                    beside.write(f"{tmp.name}/{rel}", data)
            if root.exists():
                root.rmdir()  # empty, checked above
            tmp.rename(root)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        return root


def read_world_file(
    source: bytes | bytearray | memoryview | str | os.PathLike[str],
    *,
    max_bytes: int = WORLD_FILE_MAX_BYTES,
    max_entries: int = WORLD_FILE_MAX_ENTRIES,
    skip: Callable[[str], bool] | None = None,
) -> WorldFile:
    """Read a world file (a path, or its bytes). Raises ``WorldFileError`` saying why, having
    returned nothing; the caller writes only what this returns (``WorldFile.to_folder``).

    ``skip`` leaves a file out of ``entries`` (a path relative to the world's folder); it is
    still checked and counted. The budget defaults to the spec's floor.
    """
    data = bytes(source) if isinstance(source, (bytes, bytearray, memoryview)) else Path(source).read_bytes()
    entries = _central_directory(data)

    # Every entry from the central directory alone, before anything is inflated.
    seen: dict[str, None] = {}
    files: list[_Cd] = []
    declared = 0
    for e in entries:
        name = e.name
        is_dir = name.endswith("/")
        bare = name[:-1] if is_dir else name
        fault = _path_fault(bare)
        if fault:
            _refuse("unsafe_path", f"The entry {name!r} {fault}.")
        kind = (e.external >> 16) & _S_IFMT
        if kind not in (0, _S_IFREG, _S_IFDIR):
            _refuse("link", f"The entry {name!r} is a link or a special file.")
        if e.flags & (_FLAG_ENCRYPTED | _FLAG_STRONG_ENCRYPTION):
            _refuse("method", f"The entry {name!r} is encrypted.")
        if e.method not in (0, 8):
            _refuse("method", f"The entry {name!r} uses method {e.method} (only stored and deflate).")
        if e.bad_utf8:
            _refuse("name", f"The entry {name!r} is flagged UTF-8 and is not.")
        if e.non_ascii and not e.flags & _FLAG_UTF8:
            _refuse("name", f"The entry {name!r} is not ASCII and lacks the UTF-8 flag.")
        bad = _name_fault(bare)
        if bad:
            _refuse("name", f"The entry {name!r}: {bad}.")
        if name in seen:
            _refuse("duplicate", f"The entry {name!r} appears twice.")
        seen[name] = None
        if is_dir:
            continue
        files.append(e)
        if len(files) > max_entries:
            _refuse("too_many", f"The world file holds more than {max_entries} files.")
        declared += e.usize
        if declared > max_bytes:
            _refuse("too_big", f"The world file declares more than {max_bytes} bytes.")
    _check_collisions(seen)
    names = {e.name for e in files}
    _check_file_and_folder(names)

    b = _Bytes(data)
    # OW-6: a marker is never required; one with other bytes refuses. Its shape is the writer's.
    marker = next((e for e in files if e.name == MARKER_NAME), None)
    if marker is not None and _inflate(b, marker) != WORLD_FILE_MEDIA_TYPE.encode("ascii"):
        _refuse("marker", "The mimetype entry holds other bytes than the OnlyWorlds media type.")

    # Exactly one world (OW-2); what sits beside its folder is ignored (OW-4), a dot-folder is never a world.
    candidates = [e.name for e in files if e.name != MARKER_NAME and not _is_junk(e.name)]
    if WORLD_FILE in candidates:
        prefix = ""
    else:
        roots = sorted(
            {
                n[: -len(WORLD_FILE)]
                for n in candidates
                if n.count("/") == 1 and n.endswith(f"/{WORLD_FILE}") and not n.startswith(".")
            }
        )
        if not roots:
            # A world.json in another case, at the root or in one top-level folder, is said as such (folder spec 4.8).
            for n in sorted(candidates):
                segs = n.split("/")
                last = segs[-1]
                at_top = len(segs) <= 2 and not segs[0].startswith(".")
                if at_top and last != WORLD_FILE and _fold_name(last) == WORLD_FILE:
                    _refuse("name_case", f"It holds {n} where the folder format names {n[: -len(last)]}{WORLD_FILE}.")
            _refuse("not_a_world", "There is no world.json at the root or in one top-level folder.")
        if len(roots) > 1:
            _refuse("more_than_one", f"The file holds worlds in {', '.join(roots)}.")
        prefix = roots[0]
    # OW-5: no world.json inside the world but its own, except a producer's under records/. A dot-folder is
    # never a world, wherever it sits: a tool's own world.json under one is not looked at here, as a folder
    # reader never reads it. Only this check skips those paths; every check above ran on them.
    inside = {n for n in candidates if n.startswith(prefix)}
    for n in sorted(inside):
        rel = n[len(prefix) :]
        if any(seg.startswith(".") for seg in rel.split("/")[:-1]):
            continue
        if rel != WORLD_FILE and rel.endswith(f"/{WORLD_FILE}") and not rel.startswith("records/"):
            _refuse("more_than_one", f"A second world.json sits inside the world: {n}.")

    # elements/ or spatial/ only in another case is refused, never read as a world with none (folder spec 4.8).
    misnamed = misnamed_fixed_name(n[len(prefix) :] for n in inside)
    if misnamed:
        _refuse("name_case", f"It holds {prefix}{misnamed[0]} where the folder format names {prefix}{misnamed[1]}.")

    # Every entry inflated within what it declares (OW-14), kept only when it is the world's.
    content: dict[str, bytes] = {}
    for e in files:
        body = _inflate(b, e)
        if e.name in inside:
            content[e.name] = body
    world_name = f"{prefix}{WORLD_FILE}"
    world_bytes, world = _without_link(content[world_name], _parse_world(content[world_name]))
    out: dict[str, bytes] = {}
    for n in sorted(content):
        path = n[len(prefix) :]
        if skip is not None and skip(path):
            continue
        out[path] = world_bytes if n == world_name else content[n]
    name_value = world.get("name")
    return WorldFile(
        world_id=str(world["id"]),
        name=name_value if isinstance(name_value, str) else "",
        world=world,
        entries=out,
        top=prefix[:-1] or None,
    )


# ---------------------------------------------------------------------------
# The writer
# ---------------------------------------------------------------------------

#: 1980-01-01 00:00, the zip format's first second: one input, one set of bytes (OW-12).
_STAMP = (1980, 1, 1, 0, 0, 0)
_DEFLATE_LEVEL = 6
_S_IFREG_644 = 0o100644


def _carried(rel: str, private_dir: str | None) -> bool:
    """Whether a path belongs in the archive: ``world.json``, a part (no dot-names or ``.meta``
    in a content folder; ``records/`` whole), or the one tool dot-folder the caller handed in;
    never a path with a segment ``__MACOSX``, ``.DS_Store`` or ``Thumbs.db`` (OW-4), wherever it sits."""
    # OW-4 (ruled 2026-12-20): the three names an operating system writes are never part of a world, at
    # any depth, records/ and media/ included; the reader ignores them, so a writer that carried them
    # would lose them on its own round trip.
    if _is_junk(rel):
        return False
    if rel == WORLD_FILE:
        return True
    segs = rel.split("/")
    if len(segs) < 2:
        return False
    if segs[0].startswith("."):
        return segs[0] == private_dir
    if segs[0] not in WORLD_FILE_PARTS:
        return False
    if segs[0] == "records":
        return True
    return not any(s.startswith(".") for s in segs) and not rel.endswith(".meta")


@contextmanager
def _world_tree(folder: str | os.PathLike[str]) -> Iterator[Tree]:
    """The folder, open for the whole of one archive's writing. A link put in while it is written
    refuses as one that stood there does (``link``)."""
    root = Path(folder)
    if not root.is_dir():
        raise NotADirectoryError(f"{root} is not a folder")
    try:
        with Tree(root) as tree:
            yield tree
    except Linked as exc:
        rel = Path(exc.filename).relative_to(root).as_posix()
        raise WorldFileError(
            "link", f"{rel!r} in the folder became a link while it was read; the archive holds files only."
        ) from None


def _collect(tree: Tree, private_dir: str | None, share: bool) -> list[str]:
    """The folder's files the archive carries, as paths inside it. A link or junction where a
    carried file or folder would be refuses (``link``): the archive holds the folder, not what
    a link points at. One in the tool's dot-folder doesn't on a share, which carries nothing of it."""
    out: list[str] = []

    def walk(rel_dir: str) -> None:
        for entry in tree.entries(rel_dir) or ():
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            top = rel.split("/")[0]
            if top not in (WORLD_FILE, private_dir, *WORLD_FILE_PARTS):
                continue
            if entry.link:
                if top == private_dir and share:
                    continue
                if entry.folder or _carried(rel, private_dir):
                    _refuse("link", f"{rel!r} in the folder is a link; the archive holds files only.")
                continue
            if entry.folder:
                walk(rel)
            elif entry.file and _carried(rel, private_dir):
                out.append(rel)

    walk("")
    return out


def _in_dot_folder(rel: str) -> bool:
    """Whether a carried path lies in a tool's dot-folder, at the top of the world's folder: it can hold whole copies of
    hidden elements, and no share carries one (§4.8). One under ``records/`` is its producer's, and travels."""
    return rel.startswith(".")


def _carried_bytes(tree: Tree, rel: str) -> bytes:
    """A carried file's bytes, read through no link. One deleted since the folder was listed raises
    ``FileNotFoundError``: an archive never holds less than its list without a word."""
    data = tree.read(rel)
    if data is None:
        raise _gone(tree, rel)
    return data


def _gone(tree: Tree, rel: str) -> FileNotFoundError:
    return FileNotFoundError(errno.ENOENT, "deleted or renamed while the archive was written", str(tree.root / rel))


#: The records manifest (§4.5 rule 3): a JSON array of one entry per producer.
RECORDS_MANIFEST = "records/RECORDS.json"


def _private_producers(raw: bytes, where: Path) -> set[str]:
    """The producers ``RECORDS.json`` marks ``"private": true`` (§4.5 rule 11; only the JSON
    boolean ``true`` marks one). A manifest the writer cannot read raises ``ValueError``: it
    leaves nothing out by guess (OW-8), so the caller fixes the file or asks for every record."""

    def unreadable(why: str) -> NoReturn:
        raise ValueError(
            f"{where} {why}, so the writer cannot tell which records are private and leaves nothing "
            "out by guess (OW-8). Fix the manifest, or pass include_private_records=True to carry "
            "every producer's records."
        )

    try:
        doc = _outside_json.loads(raw.decode("utf-8").removeprefix(_BOM), parse_constant=_reject_constant)
    except ValueError:  # not UTF-8, or not JSON
        unreadable("is not JSON")
    if not isinstance(doc, list) or not all(isinstance(e, dict) for e in doc):
        unreadable("is not a JSON array of objects")
    private: set[str] = set()
    for e in doc:
        if e.get("private") is True:
            producer = e.get("producer")
            if not isinstance(producer, str) or "/" in producer or _path_fault(producer):
                unreadable(f"marks private an entry whose producer {producer!r} is not one directory name")
            private.add(producer)
    return private


def _default_top(world: Mapping[str, Any]) -> str:
    """Atlas and Lantern's name for the top folder: ``<slug>-<id8>``, ``world`` for an unsluggable
    name. Presentation only (§3.1), and taken from ``world.json``, so the bytes never depend on
    where the folder sits on disk."""
    name = world.get("name")
    return f"{slugify(name if isinstance(name, str) else None) or 'world'}-{str(world['id'])[:8]}"


def _folder_read(tree: Tree, files: Iterable[str]) -> Folder:
    """The folder as this package's folder reader reads it (``read_folder``), so "read as an element" and "the one a
    reader serves" are one verdict in the package, the reader's own.

    ``files`` are the paths the archive listed before. One that was renamed or deleted since raises when the
    archive is written; one that the reader met a link in place of raises here."""
    folder = _read_tree(tree)
    links = [s.path.relative_to(tree.root).as_posix() for s in folder.skipped if s.reason == _A_LINK]
    if links:
        for rel in files:
            if any(rel == at or rel.startswith(f"{at}/") for at in links):
                raise Linked(tree.root / rel)
    return folder


#: A file's bytes and the one JSON object in them.
_Held = tuple[bytes, dict[str, Any]]


def _judged(
    folder: Folder, held: Mapping[str, _Held], files: Iterable[str]
) -> tuple[dict[str, FolderElement], list[str], list[str]]:
    """What a share does with each file under ``elements/`` and ``spatial/`` (§4.8): those that travel, each with the
    element the reader serves from it; a hidden element's; and every other, sorted.

    The others were not read as an element (not UTF-8, not JSON, JSON the reader refuses, not an object, without an
    id, with another extension, deeper than a type folder or in a folder that is no type), or hold an id another file
    holds too. Of those the one the reader serves travels, and none when any is hidden: which file's mark is the
    element's cannot be said. ``held`` is what would travel, read after the reader's own read: a file that holds
    another id by then, or none, counts as hidden for the id it had."""
    served = folder.all_elements()
    ids: dict[str, str] = {d.ignored.relative_to(folder.root).as_posix(): d.id for d in folder.duplicates}
    shown: dict[str, FolderElement] = {}
    marked: set[str] = set()
    for el in (*folder.elements.values(), *folder.legacy.values()):
        rel = el.path.relative_to(folder.root).as_posix()
        ids[rel] = el.id
        if served[el.id] is el:
            shown[rel] = el
        if is_hidden(el.body):
            marked.add(el.id)
    same = {rel for rel, eid in ids.items() if rel in held and held[rel][1].get("id") == eid}
    marked |= {eid for rel, eid in ids.items() if rel not in same or is_hidden(held[rel][1])}
    holders = Counter(ids.values())

    stay: dict[str, FolderElement] = {}
    hidden: list[str] = []
    unread: list[str] = []
    for rel in sorted(files):
        if not _under_element_folders(rel):
            continue
        if rel in shown and ids[rel] not in marked:
            stay[rel] = shown[rel]
        elif rel in same and ids[rel] in marked and holders[ids[rel]] == 1:
            hidden.append(rel)
        else:
            unread.append(rel)
    return stay, hidden, unread


def _texts(value: Any) -> Iterator[str]:
    """Every string among a read file's values, as deep as it stands; never a key."""
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            yield v
        elif isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)


def _named_in(texts: Iterable[str], paths: Collection[str]) -> set[str]:
    """Those of ``paths``, each under ``media/``, that stand anywhere in one of ``texts``, as written or
    percent-encoded. Each place a text says ``media/`` names one, the longest that fits there
    (``media/gate.png.jpg``, and not ``media/gate.png`` with it).

    A text is read decoded, which leaves every path in it that holds no ``%`` itself. As written it is read for the
    others alone, so ``media/gate.png%20old.jpg`` names ``media/gate.png old.jpg`` and not ``media/gate.png`` too."""
    decoded, as_written = _finder(paths), _finder([p for p in paths if "%" in p])
    named: set[str] = set()
    for text in texts:
        if "%" in text:
            named.update(decoded(unquote(text)), as_written(text))
        else:
            named.update(decoded(text))
    return named


def _finder(paths: Iterable[str]) -> Callable[[str], Iterator[str]]:
    """What gives, for each place a text says ``media/``, the longest of ``paths`` that fits there. It is looked up
    among the sorted paths, so the work grows with the texts, never with texts times paths."""
    order = sorted(paths)
    longest = max(map(len, order), default=0)
    # Each path's longest beginning that is a path too. The longest that a text begins with is then the last path that
    # does not sort after it, or the first that fits among that path's ever shorter beginnings.
    shorter: dict[str, str | None] = {}
    before: str | None = None
    for path in order:
        while before is not None and not path.startswith(before):
            before = shorter[before]
        shorter[path] = before
        before = path

    def find(text: str) -> Iterator[str]:
        at = text.find(_MEDIA) if order else -1
        while at >= 0:
            rest = text[at : at + longest]
            n = bisect_right(order, rest)
            near = order[n - 1] if n else None
            while near is not None and not rest.startswith(near):
                near = shorter[near]
            if near is not None:
                yield near
            at = text.find(_MEDIA, at + 1)

    return find


_MEDIA = "media/"
#: A Map's picture ``<id>`` has a note beside it, ``<id>.meta.json``, whose ``filename`` is the picture's.
_NOTE = ".meta.json"


def _map_pictures(tree: Tree, media: Collection[str], wanted: Iterable[str]) -> tuple[set[str], dict[str, bytes]]:
    """The pictures a Map holds by their ids, ``wanted``, each with its note, and the notes' bytes as they were read.
    A note that is no JSON object, whose ``filename`` is no plain file name, or beside which no such file lies names
    nothing, and so do two notes with one id."""
    notes: dict[str, list[str]] = {}
    for rel in media:
        if rel.endswith(_NOTE):
            notes.setdefault(rel.rsplit("/", 1)[1].removesuffix(_NOTE), []).append(rel)
    named: set[str] = set()
    read: dict[str, bytes] = {}
    for picture_id in wanted:
        if len(notes.get(picture_id, ())) != 1:
            continue
        note = notes[picture_id][0]
        data = _carried_bytes(tree, note)
        filename = (_unread_object(data) or {}).get("filename")
        if not isinstance(filename, str) or any(s in filename for s in ("/", "\\", "..")):
            continue
        picture = f"{note.rsplit('/', 1)[0]}/{filename}"
        if picture in media:
            named |= {note, picture}
            read[note] = data
    return named, read


def _under_element_folders(rel: str) -> bool:
    """Whether a path sits under ``elements/`` or legacy ``spatial/``, where a share carries only
    what was read as an element."""
    return rel.split("/")[0] in (ELEMENTS_DIR, LEGACY_SPATIAL_DIR)


def _unread_object(data: bytes) -> dict[str, Any] | None:
    """A carried file under ``elements/`` or ``spatial/``, or a picture's note, read as the reader reads
    JSON (UTF-8, a byte order mark dropped, at most 200 deep, every number a double holds), when it
    holds one JSON object, whether or not the folder reader served it as an element (a name or a depth it
    passes over, no id, an id two files hold). None otherwise: an array, text that is not JSON, or JSON the
    reader refuses, which a rewrite would change, so it travels byte for byte."""
    try:
        doc = _outside_json.loads(data.decode("utf-8").removeprefix(_BOM), parse_constant=_reject_constant)
    except ValueError:  # not UTF-8 (UnicodeDecodeError is a ValueError), not JSON, or refused
        return None
    return doc if isinstance(doc, dict) else None


def _holds_unheld_integer(value: Any) -> bool:
    """Whether a read file holds an integer no double holds (``9007199254740993``, which the npm
    SDK and every JavaScript reader read as ``...992``; an integer too large for a double at all):
    rewriting it would leave the five readers with five answers, so the file travels byte for
    byte, its author fields with it (the author-fields fixture's case 8). One past 2**53 that a
    double holds exactly (``9007199254740994``) does not count. ``bool`` is no integer here."""
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
        elif isinstance(v, int) and not isinstance(v, bool) and not -(2**53) <= v <= 2**53:
            try:
                if float(v) != v:
                    return True
            except OverflowError:
                return True
    return False


def without_author_fields(body: Mapping[str, Any]) -> dict[str, Any]:
    """An element's body as a world file handed to someone else carries it: a fresh dict without the keys that say
    which member and which tool wrote it, and by which way it came in (``created_by``, ``changed_by``,
    ``changed_via``, ``changed_client``, ``doors``, ``came_in``), the other keys in their order. For a tool that
    writes the element files itself: the file it then writes is the one ``world_file_bytes`` makes of the whole body
    by default.

    Only top-level keys go; an ``x_*`` value that holds one of the names keeps it. A body holding an integer no
    double holds keeps them all, as the writers carry such a file byte for byte."""
    if _holds_unheld_integer(body):
        return dict(body)
    return {k: v for k, v in body.items() if k not in AUTHOR_FIELDS}


def _without_author_fields(body: dict[str, Any]) -> bytes | None:
    """An element-folder file's object (``_unread_object``) without its author fields, in the
    folder's own form (``_jsonfmt.encode``: two-space indent, a trailing newline, the other keys in
    their order), or None when it holds none of them: then it travels byte for byte. Only top-level keys
    go; an ``x_*`` value that holds one of the names is the extension's, and stays."""
    if not any(k in body for k in AUTHOR_FIELDS):
        return None
    return encode({k: v for k, v in body.items() if k not in AUTHOR_FIELDS})


def _without_ways(data: bytes, world: dict[str, Any]) -> bytes:
    """``world.json`` without its ``came_in``: how many elements came in by which way, which a server tells a
    visitor of the world that was read, and which says nothing of the copy. Every other key stays (OW-11).
    Untouched bytes when there is none, or when it holds an integer no double holds, as an element's file."""
    if "came_in" not in world or _holds_unheld_integer(world):
        return data
    return encode({k: v for k, v in world.items() if k != "came_in"})


def _plan(
    tree: Tree,
    top_dir: str | None,
    private_dir: str | None,
    include_private_records: bool,
    include_hidden: bool = True,
    hidden_left_out: list[str] | None = None,
    include_author_fields: bool = False,
    unread_left_out: list[str] | None = None,
    media_left_out: list[str] | None = None,
    tool_files_left_out: list[str] | None = None,
) -> tuple[str, list[tuple[str, bytes | None]]]:
    """The archive's top folder, and each file with its bytes, None for one that is read when it is written, so
    the folder's media are never all in memory. A file that was judged, an element's or the note of a Map's picture,
    always comes with the bytes that were judged."""
    if private_dir is not None and (not private_dir.startswith(".") or _path_fault(private_dir) or "/" in private_dir):
        raise ValueError(f"private_dir must be one dot-folder name such as '.atlas', got {private_dir!r}")
    files = _collect(tree, private_dir, share=not include_hidden)
    if WORLD_FILE not in files:
        _refuse("not_a_world", f"{tree.root} has no world.json.")
    if not include_private_records and RECORDS_MANIFEST not in files:
        # Written otherwise it would be no manifest, and every record in it that is marked private would travel.
        fold = _fold_name(RECORDS_MANIFEST)
        odd = next((rel for rel in files if rel.startswith("records/") and _fold_name(rel) == fold), None)
        if odd is not None:
            _refuse(
                "name_case",
                f"{odd} has to be called RECORDS.json: under its own name nothing says which records are private."
                " Rename it, or ask for the private records too. Nothing was written.",
            )
    if not include_private_records and RECORDS_MANIFEST in files:
        # OW-8's private clause: each private producer's directory left out whole; the manifest stays as it is.
        # Matched by OW-18's fold, not exactly: on a disk that ignores case, a manifest's `Fold`
        # names the directory `fold`, and an exact match would let its private records travel.
        manifest = _carried_bytes(tree, RECORDS_MANIFEST)
        private = {_fold_name(p) for p in _private_producers(manifest, tree.root / RECORDS_MANIFEST)}

        def in_private(rel: str) -> bool:
            segs = rel.split("/")
            return len(segs) > 2 and segs[0] == "records" and _fold_name(segs[1]) in private

        files = [rel for rel in files if not in_private(rel)]
    tool: list[str] = [] if include_hidden else sorted(filter(_in_dot_folder, files))
    if tool:
        files = [rel for rel in files if not _in_dot_folder(rel)]
    # Read only when something is to be left out: a byte copy of everything reads no element file.
    folder = None if include_hidden and include_author_fields else _folder_read(tree, files)
    # What is judged is what travels: each file there is read once more, and the bytes of that read are both
    # looked at for the mark and the author fields and written, so one hidden or saved meanwhile cannot pass
    # on what it held at one read and leave with what it held at another.
    held: dict[str, _Held] = {}
    if folder is not None:
        for n, rel in enumerate(files, 1):
            tick("plan", n, len(files))
            if _under_element_folders(rel):
                data = _carried_bytes(tree, rel)
                body = _unread_object(data)
                if body is not None:
                    held[rel] = (data, body)
    raw = _carried_bytes(tree, WORLD_FILE)
    world_bytes, world = _without_link(raw, _parse_world(raw))
    if not include_author_fields:
        world_bytes = _without_ways(world_bytes, world)
    notes: dict[str, bytes] = {}
    if folder is not None and not include_hidden:
        # A share (§4.8): it carries a file under elements/ or spatial/ only when it was read as an element and no
        # mark was found, and one under media/ only when something that travels names it. Every other file there is
        # left out whole and listed; nothing else is rewritten.
        stay, hidden, unread = _judged(folder, held, files)
        media = {rel for rel in files if rel.startswith(_MEDIA)}
        bodies = [(el.type, held[rel][1]) for rel, el in stay.items()] if media else []
        held_by_maps = [body.get("image_media_id") for etype, body in bodies if etype == "map"]
        named, notes = _map_pictures(tree, media, {i for i in held_by_maps if isinstance(i, str)})
        named |= _named_in(_texts([world, *(body for _, body in bodies)]), media)
        own = OwnPictures(media)
        shown = (own.file_of(body.get("image_url")) for body in (world, *(body for _, body in bodies)))
        named |= {rel for rel in shown if rel is not None}
        unnamed = sorted(media - named)
        out = {*hidden, *unread, *unnamed}
        files = [rel for rel in files if rel not in out]
        lists = (hidden_left_out, unread_left_out, media_left_out, tool_files_left_out)
        for told, left in zip(lists, (hidden, unread, unnamed, tool), strict=True):
            if told is not None:
                told.extend(left)
    top = _default_top(world) if top_dir is None else top_dir
    if _path_fault(top) or "/" in top:
        _refuse("unsafe_path", f"The top folder {top!r} is not one plain folder name.")
    keys: list[str] = []
    for rel in files:
        fault = _path_fault(rel)
        if fault:
            _refuse("unsafe_path", f"The path {rel!r} {fault}.")
        key = f"{top}/{rel}"
        bad = _name_fault(key)
        if bad:
            _refuse("name", f"The path {key!r}: {bad}.")
        try:
            key.encode("utf-8")
        except UnicodeEncodeError:
            _refuse("name", f"The path {key!r} is not valid Unicode.")
        keys.append(key)
    _check_collisions([MARKER_NAME, *keys])
    _check_file_and_folder({MARKER_NAME, *keys})
    plan: list[tuple[str, bytes | None]] = []
    for rel in sorted(files):  # str order is code point order, which is the UTF-8 byte order (OW-13)
        if rel == WORLD_FILE:
            plan.append((rel, world_bytes))
            continue
        if rel not in held:
            plan.append((rel, notes.get(rel)))
            continue
        data, body = held[rel]
        bare = None if include_author_fields or _holds_unheld_integer(body) else _without_author_fields(body)
        plan.append((rel, data if bare is None else bare))
    return top, plan


def _entry(name: str, method: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=_STAMP)
    info.compress_type = method
    # A regular file, rw-r--r--, said the Unix way (OW-20 reads the mode). Set, never left to zipfile,
    # whose defaults follow the host (create_system 0 on Windows, 3 elsewhere) and turn a zero mode
    # into 0o600: one input, one set of bytes, on every machine.
    info.create_system = 3
    info.external_attr = _S_IFREG_644 << 16
    return info


def _write(out: IO[bytes], tree: Tree, top: str, plan: list[tuple[str, bytes | None]]) -> None:
    with zipfile.ZipFile(out, "w", allowZip64=True) as zf:
        zf.writestr(_entry(MARKER_NAME, zipfile.ZIP_STORED), WORLD_FILE_MEDIA_TYPE.encode("ascii"))
        for n, (rel, made) in enumerate(plan, 1):
            tick("pack", n, len(plan))
            data = _carried_bytes(tree, rel) if made is None else made
            if rel.lower().endswith(".json"):
                zf.writestr(_entry(f"{top}/{rel}", zipfile.ZIP_DEFLATED), data, compresslevel=_DEFLATE_LEVEL)
            else:
                zf.writestr(_entry(f"{top}/{rel}", zipfile.ZIP_STORED), data)


def _stay_home(folder: str | os.PathLike[str]) -> list[str]:
    """The files of a whole copy that a share of the same folder lacks, sorted: of hidden elements, of files under
    ``elements/`` or ``spatial/`` that no reader shows, and of private records. Nothing under ``media/`` is among
    them: a picture nobody names is no secret, and a hidden Map's stays with the Map, which is. A records manifest
    that cannot be read raises ``ValueError``, as the share itself would."""
    with _world_tree(folder) as tree:
        whole = _plan(tree, None, None, True, include_author_fields=True)[1]
        share = {rel for rel, _ in _plan(tree, None, None, False, include_hidden=False)[1]}
    return sorted(rel for rel, _ in whole if rel not in share and not rel.startswith(_MEDIA))


def world_file_bytes(
    folder: str | os.PathLike[str],
    *,
    top_dir: str | None = None,
    private_dir: str | None = None,
    include_private_records: bool = False,
    include_hidden: bool = True,
    hidden_left_out: list[str] | None = None,
    include_author_fields: bool = False,
    unread_left_out: list[str] | None = None,
    media_left_out: list[str] | None = None,
    tool_files_left_out: list[str] | None = None,
) -> bytes:
    """The world file for the folder at ``folder``, as bytes. See ``write_world_file``: the
    same keywords, the same refusals, private records left out unless
    ``include_private_records=True``, hidden elements kept unless ``include_hidden=False``,
    author fields left out unless ``include_author_fields=True``."""
    with _world_tree(folder) as tree:
        top, plan = _plan(
            tree,
            top_dir,
            private_dir,
            include_private_records,
            include_hidden,
            hidden_left_out,
            include_author_fields,
            unread_left_out,
            media_left_out,
            tool_files_left_out,
        )
        buf = io.BytesIO()
        _write(buf, tree, top, plan)
        return buf.getvalue()


def write_world_file(
    folder: str | os.PathLike[str],
    path: str | os.PathLike[str],
    *,
    top_dir: str | None = None,
    private_dir: str | None = None,
    include_private_records: bool = False,
    include_hidden: bool = True,
    hidden_left_out: list[str] | None = None,
    include_author_fields: bool = False,
    unread_left_out: list[str] | None = None,
    media_left_out: list[str] | None = None,
    tool_files_left_out: list[str] | None = None,
) -> Path:
    """Write the folder at ``folder`` as one world file at ``path``; returns ``path``.

    - One world, under one top-level folder ``top_dir`` (default ``<slug>-<id8>`` from
      ``world.json``, as Atlas and Lantern name it).
    - The ``mimetype`` marker first and stored, no extra field (OW-6); then ``world.json``
      and the folder's parts (``WORLD_FILE_PARTS``) in the UTF-8 byte order of their names
      (OW-13), every entry stamped 1980-01-01 00:00 (OW-12); ``.json`` deflated, the rest
      stored. The same folder gives the same bytes on one Python and zlib build.
    - Only ``world.json``, ``elements/``, ``spatial/``, ``media/`` and ``records/`` travel
      (OW-7); inside the parts no dot-file and no ``.meta``, except ``records/``, which
      travels whole and byte-exact (OW-8). ``private_dir`` (one name, such as ``".atlas"``)
      carries that tool's dot-folder too, and makes the file a private copy, not a portable
      ``.owworld``.
    - Private records are left out (OW-8, §4.5 rule 11): every file under
      ``records/<producer>/`` for each producer whose entry in ``records/RECORDS.json`` has
      ``"private": true`` (the JSON boolean only; ``"true"`` or ``1`` marks nothing), the
      directory whole. ``RECORDS.json`` itself travels byte-exact, its private entries kept,
      so a reader learns a producer was left out. No manifest, nothing is private; one whose name
      differs only in case is refused (``name_case``), since nobody would read it.
      ``include_private_records=True`` (the caller asks) carries every producer's records
      whole, and the manifest is not read.
    - Hidden elements are kept (folder format §4.8; ruled 2026-10-23): a world file is
      a copy, and an element file carrying ``hidden: true`` at the top level travels byte for
      byte. ``include_hidden=False``, for a file made to hand to someone else (a share), leaves
      every such file in ``elements/`` or ``spatial/`` out whole (any value of the mark but null
      and ``false`` counts, so a doubt leaves it out); ``hidden_left_out``, a list the caller
      passes, receives each left-out file's path inside the folder (``elements/character/x.json``),
      sorted, and its length is the count. Nothing else is rewritten: a visible element that links
      to a hidden one keeps the id, which dangles in the file (a reader meets it as a link to an
      element the world does not hold). A share carries a file under ``elements/`` or ``spatial/``
      only when it was read as an element and no mark was found, and "read as an element" is
      the folder reader's own verdict (``read_folder``): a ``.json`` file directly in a type
      folder, one JSON object with a non-empty string ``id``. Every
      other file there is left out too, since its mark cannot be told: one that is not UTF-8
      JSON (a write cut short, or text after the one JSON value), nested more than 200 deep,
      holding a number that is not finite, not an object, without an id, with another extension,
      deeper than a type folder (a hidden element's file moved into ``old/`` by hand) or in a
      folder that is no type. Of several files with one id the one ``read_folder`` serves
      (``Folder.all_elements``) travels and the others stay out, and when any of them is hidden
      none travels: which file's mark is the element's cannot be said (0.145.0 to 0.206.0 left
      all of them out, hidden or not). ``unread_left_out``, a second list the caller passes,
      receives all those paths, sorted. They are counted apart: a file a person may want to mend
      or move. Versions before 0.145.0 carried a file with another extension, or one not directly
      in a type folder, whatever it held, and judged the other kinds by their own mark alone. A
      copy carries every such file byte for byte and never rewrites it.
    - A share carries a file under ``media/`` only when something that travels names it, so a picture that only a hidden
      element shows stays out with it (versions to 0.206.0 carried all of ``media/``). An element, or ``world.json``,
      names a file when its path (``media/gate.png``) stands in one of its strings, as written or percent-encoded; where
      several fit at one place, the longest is the one named. An ``image_url`` names its file also where the two write
      an accent in two ways. A Map names its picture by ``image_media_id``: the note ``<that id>.meta.json`` anywhere
      under ``media/`` holds the picture's ``filename``, and the two travel together. A note that cannot be read, whose
      ``filename`` is no plain file name or has no such file beside it, or that is one of two with the same id, names
      nothing, and the share is made all the same. What a file under ``records/`` names is not looked for.
      ``media_left_out``, a third list the caller passes, receives the paths left out, sorted. A copy carries all of
      ``media/``.
    - A share carries nothing of ``private_dir``, whoever asks for it: a tool keeps its own things
      in its dot-folder, whole copies of hidden elements among them. Asking is no error;
      ``tool_files_left_out``, a fourth list the caller passes, receives the paths, sorted.
      Versions 0.43.0 to 0.207.0 carried it. A copy carries it as said above, and a dot-folder
      under ``records/`` is its producer's and travels with the rest there.
    - Author fields are left out (OW-26): ``created_by``, ``changed_by``, ``changed_via``,
      ``changed_client``, ``doors`` and ``came_in`` record which member and which tool wrote each
      element (a membership id, a door) and by which way it came into the world it was read from,
      which means nothing to someone the world is handed to (versions to 0.211.0 carried
      ``came_in``), so every
      carried file under ``elements/`` or ``spatial/`` that holds one JSON object loses them,
      whether or not the folder reader serves it as an element; ``created_at`` and
      ``updated_at`` stay. A file holding any of them is rewritten without them in the folder's
      own form (two-space indent, a trailing newline, the other keys in their order); one holding
      none, one that holds an array or is not JSON, and one whose JSON the reader refuses (nested
      past 200, or a number that is not finite) travel byte for byte; so does one that holds a
      whole number no double holds exactly (the first is 9007199254740993), which a rewrite
      would change for other readers. Outside those two folders only ``world.json`` is touched:
      it loses ``came_in``, the numbers a visitor is served, unless it holds such a number, and
      its ``api`` block always, and keeps every other key.
      ``include_author_fields=True`` carries every element file byte for byte, for an archive of
      your own folder.
    - ``world.json`` is carried byte for byte, ``producer``, ``source`` and
      ``format_version`` included: a writer that copies never rewrites a folder's
      provenance. The two changes are an ``api`` block, which is never written (OW-10), and
      ``came_in``, left out as above.
    - zip64 when the archive needs it (``allowZip64``): a classic zip up to 65,535 entries.

    Refuses (``WorldFileError``) a folder without a readable ``world.json`` with an id
    (``not_a_world``), a path no disk can hold (``name``), two names that fold to one
    (``collision``), a path that is a file and a folder or an unsafe ``top_dir``
    (``unsafe_path``), and a link where a carried file or folder would be, one put in while the
    archive is written included (``link``). A file deleted or renamed meanwhile raises ``FileNotFoundError``. A
    ``RECORDS.json`` it cannot read (not UTF-8 JSON, not an array of objects, or a private
    entry whose ``producer`` is not one directory name) raises a plain ``ValueError`` naming
    the file, unless ``include_private_records=True``: the writer never guesses which
    records are private. The archive is written beside ``path`` and renamed into place, so
    a crash never leaves half a file.
    """
    with _world_tree(folder) as tree:
        top, plan = _plan(
            tree,
            top_dir,
            private_dir,
            include_private_records,
            include_hidden,
            hidden_left_out,
            include_author_fields,
            unread_left_out,
            media_left_out,
            tool_files_left_out,
        )
        target = Path(path)
        tmp = target.parent / f".{target.name}.tmp-{uuid.uuid4().hex[:8]}"
        try:
            with open(tmp, "wb") as fh:
                _write(fh, tree, top, plan)
            os.replace(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return target
