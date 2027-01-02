"""Any export this package has a door for, in: one world file and what to say of it, out.

    from onlyworlds.bring import bring

    brought = bring(data, "export.zip")          # the file's bytes, and its name
    brought.world_file                           # the bytes of one .owworld
    brought.report["counts"]                     # {"character": 5, "location": 4}

``recognise`` tells the file by what is in it, never by its name or its ending, and ``bring`` hands it to that app's
own door (``kanka``, ``worldanvil``, ``legendkeeper``, ``campfire``, ``notion``, ``cartovox``, ``sillytavern``): the
elements, their ids and every byte of their files are the ones ``python -m onlyworlds.<app>`` writes. A world file or a
zipped world folder comes through as it is. No request is made and nothing is kept: the folder in between lies in a
temporary directory that is gone when the call ends. It runs unchanged in a browser (Pyodide), which is what it was
written for.

A file it cannot bring is a ``CannotBring``, with a ``reason`` a page can say in its own words:

- ``empty``: no bytes, or a zip with nothing in it (Notion's export of a whole workspace has come out so).
- ``other_format``: an app's export in a format its door does not read: ``app``, ``found`` and ``choose`` name them, the
  two formats by a short word (``markdown``, ``lk``).
- ``notes``: plain text or Markdown, one file or a zip of them. It is nobody's export, and no door reads it.
  ``found`` is ``onlyworlds`` for an OnlyWorlds world kept as notes, as the plugin for Obsidian writes it; no door
  reads those either.
- ``document``: somebody's notes in a Word (``found`` is ``word``) or PDF file (``pdf``).
- ``damaged``: a zip or a gzip that cannot be unpacked: cut short, most often.
- ``refused``: an app's export its door refuses; the message is the door's own.
- ``too_large``: it unpacks to more than is read of anybody's file (256 MB, or four times its own size where that is
  more), or would be written out as more. A world file has the same bound here, where a page opens a stranger's;
  ``read_world_file`` takes the 2 GB its format asks for.
- ``unknown``: nothing here knows it.

``report`` is plain JSON (``json.dumps`` takes it): ``app``; ``world`` (``id``, ``name``); ``elements``, how many;
``counts`` and ``names`` by type, a hidden one marked; ``hidden``, how many hidden ones the world file holds, a second
element with another one's id among them, which ``names`` has no row for; ``stays_home``, how many of its files the one
to pass on leaves out, pictures aside: every hidden element's, every private record, every record that names a hidden
element, and every element's file no reader shows, whose text may hold something hidden all the same (``None`` when its
records don't say which of them are private: then ``change(hidden=False)`` refuses). Ask it, not ``hidden``, before
saying that nothing is; ``private_marks``, whether what was private there is known to arrive hidden (``PRIVATE_MARKS``);
``left``, what did not come along; ``pictures_linked``, the pictures the elements show from somebody else's address;
``pictures_in_file``, those that lie in the file and stay behind when the world goes online: how many ``elements`` show
one, whether the ``world`` does, and ``missing``, a ``count`` and the names of some, those whose picture is a path with
no file behind it; ``examples``, the ids of the app's own examples that nobody has changed (Kanka's), and of what hangs
on them alone, brought along all the same; ``links``, each pair of elements one of which links the other; ``passages``,
a few sentences of theirs that hold links; ``said``, the door's own report in prose, with every detail;
``instructions``, the elements that hold hidden instructions, what a SillyTavern card tells the AI and its app shows
nobody in the chat. Its ``rows`` have an element's ``type``, ``id`` and ``name``, ``hidden`` on a hidden one, and
``texts``: for each its ``kind`` (``system_prompt``, ``post_history_instructions``, ``creator_notes``, ``depth_prompt``,
in this order) and ``at``, the keys that lead to it in the element's file (``["x_card_extensions", "depth_prompt",
"prompt"]``; a step into a list is its number), never the text itself. ``more`` is how many texts there are besides: 200
elements are given, 50 texts of each, and none whose keys are longer than 1,000 letters together. Whoever can read the
world can read these texts, so a page says it before the world goes online. They are looked for in the elements, so a
world file somebody saved and brings back still tells.

``change`` gives a world file another name, leaves elements out of it (the examples), with every link to them, or makes
the file to pass on to somebody, with no hidden element in it.
``items`` gives a world file as onlyworlds.com's account takes a whole world (``POST /api/v2/account/worlds/handover``).
"""

from __future__ import annotations

import io
import json
import re
import tempfile
import uuid
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal
from urllib.parse import urlsplit

from . import _outside_json
from ._bounded import CannotUnpack, TooLarge, most_unpacked, read_up_to
from ._jsonfmt import encode
from ._own_picture import OwnPictures, is_own_picture
from ._schema import ELEMENT_TYPES, EXTENSION_PREFIXES, LINK_TARGETS, WORLD_FIELDS
from ._unnamed import Hidden
from ._watch import tick, watching
from .campfire import import_campfire
from .cartovox import import_cartovox
from .folder import WIRE_TO_DISK_WORLD_KEYS, Folder, FolderElement, is_hidden, read_folder, slugify, world_for_disk
from .kanka import import_kanka
from .legendkeeper import import_legendkeeper
from .notion import import_notion
from .push import wire_view
from .sillytavern import _in_json, _in_png, _instruction_texts, import_sillytavern
from .worldanvil import import_worldanvil
from .worldfile import (
    RECORDS_MANIFEST,
    WorldFileError,
    _private_producers,
    _stay_home,
    _unread_object,
    read_world_file,
    world_file_bytes,
)

__all__ = [
    "PRIVATE_MARKS",
    "Brought",
    "CannotBring",
    "Recognised",
    "bring",
    "change",
    "items",
    "recognise",
    "report_json",
]

App = Literal["kanka", "worldanvil", "legendkeeper", "campfire", "notion", "cartovox", "sillytavern", "onlyworlds"]
Reason = Literal["empty", "other_format", "notes", "document", "damaged", "refused", "too_large", "unknown"]

#: What is known of private things in each app's export. ``kept``: a real export marked them, and they arrive hidden.
#: ``unproven``: the door hides what it finds marked, and no real export with a private thing in it has been read yet.
#: ``none``: the export carries no such mark, so what was private there arrives like the rest. ``as_is``: a world's own
#: marks, untouched.
PRIVATE_MARKS: dict[str, Literal["kept", "unproven", "none", "as_is"]] = {
    "kanka": "kept",
    "legendkeeper": "kept",
    "worldanvil": "unproven",
    "cartovox": "unproven",
    "campfire": "none",
    "notion": "none",
    "sillytavern": "none",
    "onlyworlds": "as_is",
}

_DOORS: dict[str, Callable[..., Any]] = {
    "kanka": import_kanka,
    "worldanvil": import_worldanvil,
    "legendkeeper": import_legendkeeper,
    "campfire": import_campfire,
    "notion": import_notion,
    "cartovox": import_cartovox,
    "sillytavern": import_sillytavern,
}

#: How many examples a line of ``left`` names, how many passages are given, and how long one may be.
_EXAMPLES, _PASSAGES, _PASSAGE_MAX = 50, 3, 280
#: How many elements with hidden instructions are given, how many texts of each, and how long the keys that lead to one
#: may be together.
_ROWS, _TEXTS, _LONGEST_PLACE = 200, 50, 1000
#: How much of a file's beginning is looked at, and how many of a zip's Markdown pages.
_HEAD, _PAGES = 4 * 1024 * 1024, 40
#: Where a web page says what it is (its scripts can stand before its title), and the largest page of a zip looked into.
_PAGE_HEAD, _MEMBER = 20_000, 1024 * 1024
#: How much of a gzip goes in at a time. One byte can stand for 1,032, so what comes out never runs far past ``_HEAD``.
_PIECE = 4096


class CannotBring(ValueError):
    """No world can be made of this file: ``reason`` says why (the module docstring lists them)."""

    def __init__(self, reason: Reason, message: str, *, app: App | None = None, found: str = "", choose: str = ""):
        super().__init__(message)
        self.reason: Reason = reason
        #: the app it comes from, when that is known
        self.app: App | None = app
        #: for ``other_format``: the format it is in, and the one to choose in the app's own export. ``found`` is also
        #: ``word`` or ``pdf`` for a ``document``, and ``onlyworlds`` for ``notes`` that are a world
        self.found = found
        self.choose = choose


@dataclass(frozen=True)
class Recognised:
    """Which app's export a file is."""

    app: App


@dataclass(frozen=True)
class Brought:
    """One world, ready to be opened, sent or saved."""

    app: App
    #: the world as one ``.owworld``: every hidden element and every private record in it, since it is their owner's
    world_file: bytes = field(repr=False)
    #: a name to save it under, ``<world>.owworld``
    file_name: str
    report: dict[str, Any] = field(repr=False)


# ---------------------------------------------------------------------------
# Which file is it
# ---------------------------------------------------------------------------

_NOTION_NAME = re.compile(r" [0-9a-f]{32}(?:_all)?\.(md|csv|html)$", re.I)
_NOTION_PART = re.compile(r"(?:^|/)ExportBlock-[^/]*\.zip$", re.I)
_PAGE = re.compile(r"\.(?:md|csv|html)$", re.I)
_WORLD_JSON = "world.json"
#: Where a world's elements lie in its folder, in any case: another case than the format's is its reader's to refuse.
_ELEMENTS = re.compile(r"(?:.*/)?(?=(?:elements|spatial)/)", re.I | re.S)
#: A Markdown file that is somebody's note, and not a page about the folder, for people or for an AI.
_NOTE = re.compile(r"(?:^|/)(?!(?:readme|agents|claude)\.)[^/]*\.(?:md|markdown)$", re.I)
#: A note of an OnlyWorlds element: its front matter has an ``id`` that is a UUID, as the Markdown profile writes it.
_ELEMENT_NOTE = re.compile(
    rb"(?:\xef\xbb\xbf)?---[ \t]*\r?\n(?:(?!---)[^\n]*\n){0,200}?"
    rb"id:[ \t]*[\"']?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}[\"']?[ \t]*\r?\n"
)
_WRITTEN = re.compile(r"\.(?:(md|markdown|txt)|docx?|odt|rtf)$", re.I)
_CAMPFIRE = re.compile(r'<meta[^>]{0,200}content="Campfire\b', re.I)
_WORLD_ANVIL = re.compile(r"<title>[^<]{0,300}\|\s{0,20}World Anvil\s{0,20}<", re.I)
#: Who made a Word file, as Campfire's own says it. A title or another author may hold the word and be anybody's.
_CAMPFIRE_WORD = re.compile(rb"<dc:creator(?:\s[^>]{0,200})?>\s{0,20}Campfire Technology LLC\s{0,20}</dc:creator>")
_SAVED_PAGE = re.compile(r"(?:from:|mime-version:|snapshot-content-location:)", re.I)
_JSON = re.compile(r"""\{|\[\s{0,20}[{"]""")
#: JSON somebody broke, or an AI's answer round a piece of it: no notes, and no export either.
_JSON_IN_IT = re.compile(r'"\s{0,20}:|(?:```|~~~)(?:json)?\s{0,20}[\[{]', re.I)


def _other(app: App, found: str, choose: str) -> CannotBring:
    return CannotBring(
        "other_format", f"{app}'s export as {found}; choose {choose}", app=app, found=found, choose=choose
    )


def _document(found: str) -> CannotBring:
    return CannotBring("document", f"a document ({found})", found=found)


def recognise(data: bytes) -> Recognised:
    """Which app's export ``data`` is, by what is in it. ``CannotBring`` when no door here reads it. The npm SDK's
    ``recogniseExport`` answers the same (``tests/fixtures/export-files.cases.json`` holds both to it)."""
    if not data.strip(b"\x00\t\n\r ") or data == b"\xef\xbb\xbf":
        raise CannotBring("empty", "the file is empty")
    if data[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return Recognised(_of_zip(data))
    if data[:2] == b"\x1f\x8b":
        return Recognised(_of_gzip(data))
    if data[:4] == b"%PDF":
        raise _document("pdf")
    if data[:4] == b"\xd0\xcf\x11\xe0":  # Word before 2007
        raise _document("word")
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        if _in_png(data):
            return Recognised("sillytavern")
        raise CannotBring("unknown", "a picture with no character card in it")
    head = data[:_HEAD]
    try:
        text = data.decode("utf-8-sig") if len(data) <= _HEAD else head.decode("utf-8-sig", errors="ignore")
    except UnicodeDecodeError:
        raise CannotBring("unknown", "no export known here") from None
    if "\x00" in text:
        raise CannotBring("unknown", "no export known here")
    return Recognised(_of_text(text.lstrip(), data))


def _of_text(text: str, data: bytes) -> App:
    """``text`` is the beginning of ``data``, or all of it."""
    if text.startswith("{\\rtf"):
        raise _document("word")
    if _JSON.match(text):
        if _is_legendkeeper(text):
            return "legendkeeper"
        if _in_json(data, text, whole=len(data) <= _HEAD):
            return "sillytavern"
        raise CannotBring("unknown", "JSON no door here knows")
    if text.startswith("<"):
        head = text[:_PAGE_HEAD]
        if _CAMPFIRE.search(head) or 'class="export-item' in text:
            return "campfire"
        if "World Codex" in text or "article-print-container" in text:
            return "worldanvil"
        if _WORLD_ANVIL.search(head):
            raise _other("worldanvil", "page", "html")  # a page of the site, and not the one its export opens
        raise CannotBring("notes", "a web page")
    if _SAVED_PAGE.match(text):
        # A browser's "web page, single file": the page is in it, in pieces no door here puts together.
        if "worldanvil.com" in text:
            raise _other("worldanvil", "mhtml", "html")
        raise CannotBring("notes", "a saved web page")
    if _JSON_IN_IT.search(text):
        raise CannotBring("unknown", "JSON that cannot be read")
    raise CannotBring("notes", "plain text")


def _is_legendkeeper(text: str) -> bool:
    """LegendKeeper's JSON, told by two of its keys; both stand in its first hundred characters."""
    text = text.removeprefix("\ufeff").lstrip()
    return bool(
        _JSON.match(text) and re.search(r'"exportId"\s{0,20}:', text) and re.search(r'"resources"\s{0,20}:', text)
    )


def _gzip_body(data: bytes) -> int:
    """Where a gzip's packed bytes begin, past its header (RFC 1952); -1 when it has none, or is packed another way."""
    if len(data) < 12 or data[2] != 8:
        return -1
    flags, at = data[3], 10
    if flags & 4:
        at += 2 + int.from_bytes(data[at : at + 2], "little")
    for text in (8, 16):  # the file's name, then a comment, each up to a zero byte
        if flags & text:
            end = data.find(0, at)
            if end < 0:
                return -1
            at = end + 1
    if flags & 2:
        at += 2
    return at if at < len(data) else -1


def _of_gzip(data: bytes) -> App:
    """LegendKeeper's ``.lk`` is its JSON, gzipped; any other gzip, a ``.tar.gz`` too, is nobody's here. It is unpacked
    only as far as it takes to see that, and never much past ``_HEAD``, whatever a small file would grow to. One that
    breaks before that is damaged; one that breaks later is still told here, and its door says so."""
    unpack, out, look, whole = zlib.decompressobj(-zlib.MAX_WBITS), bytearray(), 1, False

    def known() -> bool:
        return _is_legendkeeper(out[:_HEAD].decode("utf-8", errors="replace"))

    start = _gzip_body(data)
    if start >= 0:
        # The last eight bytes go in alone and count only when they end the stream, as the npm SDK's twin has to do it.
        last = max(start, len(data) - 8)
        for at in [*range(start, last, _PIECE), last]:
            try:
                piece = unpack.decompress(data[at : min(at + _PIECE, last) if at < last else None])
            except zlib.error:
                break
            if at == last and not unpack.eof:
                break
            out += piece
            if unpack.eof or len(out) >= _HEAD:
                whole = True
                break
            if len(out) >= look:
                if known():
                    return "legendkeeper"
                look = 2 * len(out)
    if known():
        return "legendkeeper"
    if whole:
        raise CannotBring("unknown", "a gzip no door here knows")
    raise CannotBring("damaged", "a gzip that cannot be unpacked")


def _of_zip(data: bytes) -> App:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            files = {i.filename: i for i in zf.infolist() if not i.is_dir() and not _litter(i.filename)}
            return _of_names(zf, files)
    except (zipfile.BadZipFile, OSError, NotImplementedError, RuntimeError, UnicodeDecodeError, zlib.error) as exc:
        raise CannotBring("damaged", f"a zip that cannot be opened ({type(exc).__name__})") from None


def _litter(name: str) -> bool:
    return any(p == "__MACOSX" or p.startswith(".") for p in name.split("/"))


def _of_names(zf: zipfile.ZipFile, files: Mapping[str, zipfile.ZipInfo]) -> App:
    if not files:
        raise CannotBring("empty", "a zip with nothing in it")
    names = list(files)
    # The folder somebody zipped, when everything lies in one.
    tops = {n.split("/", 1)[0] for n in names}
    top = f"{tops.pop()}/" if len(tops) == 1 and all("/" in n for n in names) else ""
    if "atlas-project.json" in files:
        return "cartovox"
    worlds = [n[: -len(_WORLD_JSON)] for n in names if n == _WORLD_JSON or n.endswith(f"/{_WORLD_JSON}")]
    notes = _own_notes(names, worlds) if worlds else []
    if top in worlds and not notes:
        return "onlyworlds"  # whatever else lies beside it
    if f"{top}campaign.json" in files and any(n.startswith(f"{top}settings/") or n == f"{top}info.json" for n in names):
        return "kanka"
    if worlds and not notes:
        return "onlyworlds"
    # Every page and table of Notion's has its mark, and so has one somebody took from there into notes of their own.
    marked = Counter(m[1].lower() for n in names if (m := _NOTION_NAME.search(n)))
    parts = sum(1 for n in names if _NOTION_PART.search(n))
    if marked.total() + parts and 2 * (marked.total() + parts) >= parts + sum(1 for n in names if _PAGE.search(n)):
        if marked["md"] or marked["csv"] or parts:
            return "notion"
        raise _other("notion", "html", "markdown-csv")
    if "word/document.xml" in files:
        if _CAMPFIRE_WORD.search(_member(zf, files.get("docProps/core.xml"))):
            raise _other("campfire", "docx", "html")
        raise _document("word")
    if ("mimetype" in files and "content.xml" in files) or any(n.endswith(".iwa") for n in names):
        raise _document("word")  # OpenDocument, and Apple's Pages
    written = [(n, m[1]) for n in names if (m := _WRITTEN.search(n))]
    plain = [n for n, text in written if text]
    # What LegendKeeper's editor cannot say in Markdown stands in its pages as this.
    if any(b'data-node-type="' in _member(zf, files[n]) for n in plain[:_PAGES]):
        raise _other("legendkeeper", "markdown", "lk")
    if notes:
        beside = _under(notes, worlds)
        if any(_ELEMENT_NOTE.match(_member(zf, files[n])) for n in [n for n in notes if n in beside][:_PAGES]):
            raise CannotBring(
                "notes",
                "This is an OnlyWorlds world kept as notes, and Bring can't read those yet. In Obsidian, the OnlyWorlds"
                ' plugin\'s command "Export as OnlyWorlds folder" makes a world folder of it: zip that one.',
                found="onlyworlds",
            )
    if plain:
        raise CannotBring("notes", "a zip of plain text")
    if written:
        raise _document("word")
    raise CannotBring("unknown", "a zip no door here knows")


def _own_notes(names: list[str], worlds: list[str]) -> list[str]:
    """The Markdown notes of a zip that are part of no world folder. ``worlds`` are the folders with a ``world.json``:
    one that has a file of an element is a world folder, with all that lies in it, and in any other the world's records
    and its files are no notes."""
    known = set(worlds)
    held = [w + part for w in known for part in ("records/", "media/")]
    for n in names:
        if n[-5:].lower() == ".json" and (m := _ELEMENTS.match(n)) and m[0] in known:
            held.append(m[0])
    notes = [n for n in names if _NOTE.search(n)]
    inside = _under(notes, held)
    return [n for n in notes if n not in inside]


def _under(names: list[str], folders: list[str]) -> set[str]:
    """Those of ``names`` that lie in one of ``folders`` (each with its ``/``; an empty one is the zip itself), at any
    depth. In their order a folder stands before all that lies in it, and nothing else between."""
    out: set[str] = set()
    holds = set(folders)
    folder: str | None = None
    for n in sorted({*names, *holds}):
        if folder is not None and n.startswith(folder):
            out.add(n)
        elif n in holds:
            folder = n
    return out


def _member(zf: zipfile.ZipFile, info: zipfile.ZipInfo | None) -> bytes:
    """A small file of the zip; nothing for one that is missing, or too large to be looked into. No more comes out of
    it than it says it holds: in one call a few bytes that say so would be unpacked to what they grow to first."""
    if info is None or info.file_size > _MEMBER:
        return b""
    with zf.open(info) as fh:
        return read_up_to(fh, _MEMBER)


# ---------------------------------------------------------------------------
# The world, and what to say of it
# ---------------------------------------------------------------------------


def bring(data: bytes, name: str = "", *, on_progress: Callable[[float], None] | None = None) -> Brought:
    """The export in ``data`` as one world. ``name`` is the file's own name: Notion's worlds are named and keyed by it,
    and a SillyTavern lorebook with no name in it is named by it; the others only say it in their report.
    ``on_progress`` is called with how far it is, 0 to 1, never going back."""
    app = recognise(data).app
    said = _Progress(on_progress)
    with tempfile.TemporaryDirectory(prefix="onlyworlds-bring-") as tmp, watching(said.watch):
        out = Path(tmp) / "world"
        said.at(0.02)
        if app == "onlyworlds":
            most = most_unpacked(len(data))
            try:
                read_world_file(data, max_bytes=most).to_folder(out)
            except WorldFileError as exc:
                # ``too_big`` is also a file in it that holds more than it says: that one is broken, whatever its size.
                much = exc.reason == "too_many" or (exc.reason == "too_big" and _says_it_holds(data) > most)
                raise CannotBring("too_large" if much else "refused", str(exc), app=app) from None
            report: Any = None
        else:
            source = Path(tmp) / "in" / _safe_name(name)
            source.parent.mkdir()
            source.write_bytes(data)
            try:
                report = _DOORS[app](source, out_dir=out)
            except (ValueError, zipfile.BadZipFile, RecursionError) as exc:
                reason: Reason = (
                    "damaged"
                    if isinstance(exc, CannotUnpack)
                    else "too_large"
                    if isinstance(exc, TooLarge)
                    else "refused"
                )
                raise CannotBring(reason, str(exc).replace(str(source), name or "the file"), app=app) from None
        folder = read_folder(out)
        said.at(0.7)
        # Its owner's own copy: what is hidden and what is private stays in it, and the report says how much is.
        world_file = world_file_bytes(out, include_private_records=True)
        world = folder.world or {}
        here, twins = _one_an_id(folder)
        media = [p.relative_to(out).as_posix() for p in (out / "media").rglob("*") if p.is_file()]
        told = _told(app, world, here, report, twins, OwnPictures(media))
        with watching(said.end):
            try:
                told["stays_home"] = len({*_stay_home(out), *_kept_back(folder).records})
            except ValueError:
                told["stays_home"] = None  # nobody can say which records are private, so never 0
        if report is not None:
            lines = report.render().replace(str(source), name or "the file").splitlines()
            told["said"] = "\n".join(line for line in lines if str(out) not in line)  # where the folder in between was
        said.at(1.0)
    return Brought(app, world_file, f"{slugify(told['world']['name']) or 'world'}.owworld", told)


def _says_it_holds(data: bytes) -> int:
    """How many bytes a zip says it unpacks to."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return sum(info.file_size for info in zf.infolist())


class _Progress:
    """Where a run stands: the door's own reading first, then the files written, then the files packed."""

    _SPAN: ClassVar[dict[str, tuple[float, float]]] = {
        "open": (0.05, 0.2),
        "convert": (0.2, 0.25),
        "name": (0.25, 0.4),
        "write": (0.4, 0.55),
        "check": (0.6, 0.7),
        "plan": (0.7, 0.85),
        "pack": (0.85, 0.93),
        "tell": (0.93, 0.95),
    }

    def __init__(self, tell: Callable[[float], None] | None):
        self._tell, self._last = tell, 0.0
        self._passes, self._share = 0, 0.0

    def at(self, share: float) -> None:
        if self._tell is not None and share > self._last:
            self._last = share
            self._tell(share)

    def watch(self, what: str, done: int, of: int) -> None:
        a, b = self._SPAN[what]
        self.at(round(a + (b - a) * done / of, 3))

    def end(self, what: str, done: int, of: int) -> None:
        """The last stretch: the folder is gone through four times more, to say what stays home."""
        share = done / of
        if share < self._share:
            self._passes += 1
        self._share = share
        self.at(round(0.95 + 0.0095 * min(self._passes + share, 5), 4))


def _safe_name(name: str) -> str:
    """The file's own name as one plain name: no folder of it, and nothing a disk refuses."""
    base = re.sub(r'[\x00-\x1f<>:"|?*]', "_", re.split(r"[/\\]", name)[-1]).strip(". ")
    return base[-120:] or "export"


def _name(body: Mapping[str, Any]) -> str:
    name = body.get("name")
    return name if isinstance(name, str) else ""


def _one_an_id(folder: Folder) -> tuple[list[FolderElement], list[tuple[dict[str, Any], str]]]:
    """The world's elements, one an id, and each other one that holds an id of theirs, its body and its file. Two ids
    that differ only in upper and lower case are one, as onlyworlds.com counts them. Of two, the one the reader keeps
    stays, the first in the folder's order; a stub (``known_of``) gives way to a whole one."""
    every = [*folder.elements.values(), *folder.legacy.values()]
    first: dict[str, FolderElement] = {}
    for e in sorted(every, key=lambda e: e.known_of):  # stable: the folder's order but for the stubs
        first.setdefault(e.id.lower(), e)
    here = [first[i] for i in dict.fromkeys(i.lower() for i in folder.all_elements())]
    twins = [(e.body, e.path) for e in every if first[e.id.lower()] is not e]
    for d in folder.duplicates:
        twins.append((_outside_json.loads(d.ignored.read_bytes().decode("utf-8-sig")), d.ignored))
    return here, [(body, path.relative_to(folder.root).as_posix()) for body, path in twins]


def _told(
    app: App,
    world: Mapping[str, Any],
    elements: list[FolderElement],
    report: Any,
    twins: list[tuple[dict[str, Any], str]],
    own: OwnPictures,
) -> dict[str, Any]:
    names: dict[str, list[dict[str, Any]]] = {t: [] for t in ELEMENT_TYPES}
    hidden = sum(is_hidden(body) for body, _ in twins)  # no reader shows them, and the world file holds their text
    pictures: set[str] = set()
    passages: list[tuple[int, dict[str, Any]]] = []
    for n, e in enumerate(elements, 1):
        tick("tell", n, len(elements))
        row: dict[str, Any] = {"id": e.id, "name": _name(e.body)}
        if is_hidden(e.body):
            row["hidden"] = True
            hidden += 1
        names[e.type].append(row)
        pictures.update(_pictures(e.body))
        passages.extend(_passages(e))
    examples = _examples(getattr(report, "untouched_starter", []), elements)
    passages = [p for p in passages if p[1]["id"] not in examples]  # the app's own words, not the person's
    passages.sort(key=lambda p: -p[0])  # stable: among equals, in the elements' order
    names = {t: sorted(rows, key=lambda r: (r["name"].casefold(), r["id"])) for t, rows in names.items() if rows}
    return {
        "app": app,
        "world": {"id": world.get("id"), "name": _name(world)},
        "elements": sum(map(len, names.values())),
        "counts": {t: len(rows) for t, rows in names.items()},
        "names": names,
        "hidden": hidden,
        "stays_home": 0,
        "private_marks": PRIVATE_MARKS[app],
        "left": _left(report, [f"{_name(body)}: {file}" for body, file in twins]),
        "pictures_linked": {
            "count": len(pictures),
            "hosts": dict(Counter(urlsplit(p).hostname or "" for p in pictures).most_common()),
        },
        "pictures_in_file": _pictures_in_file(world, elements, own),
        "examples": examples,
        "links": _pairs(elements),
        "passages": [p for _, p in passages[:_PASSAGES]],
        "said": "",
        "instructions": _instructions(elements),
    }


def _pictures_in_file(world: Mapping[str, Any], elements: list[FolderElement], own: OwnPictures) -> dict[str, Any]:
    """Whose own picture is a file under ``media/``, and whose is a path that names none: no reader shows that one."""
    shown, missing = 0, []
    for body in (world, *(e.body for e in elements)):
        if is_own_picture(value := body.get("image_url")):
            if own.file_of(value) is None:
                missing.append(_name(body))
            else:
                shown += body is not world
    return {
        "elements": shown,
        "world": own.file_of(world.get("image_url")) is not None,
        "missing": {"count": len(missing), "examples": missing[:_EXAMPLES]},
    }


def _instructions(elements: list[FolderElement]) -> dict[str, Any]:
    """A row for each element that holds hidden instructions, in the elements' order: where each of them stands, and
    never a word of it. What is past the bounds is counted, a text each, so that nobody's file can fill the report."""
    rows: list[dict[str, Any]] = []
    more = 0
    for e in elements:
        texts, besides = _instruction_texts(e.body, _TEXTS if len(rows) < _ROWS else 0, _LONGEST_PLACE)
        more += besides
        if texts:
            row: dict[str, Any] = {"type": e.type, "id": e.id, "name": _name(e.body), "texts": texts}
            rows.append(row | ({"hidden": True} if is_hidden(e.body) else {}))
    return {"rows": rows, "more": more}


def _left(report: Any, twins: list[str]) -> list[dict[str, Any]]:
    """What did not come along, a line a kind: ``links`` that lead to nothing in the export, ``pictures`` it holds or
    names that no element shows, ``pages`` it lists and does not hold, ``documents`` of a kind the door does not make
    into anything, ``unread``, what could not be read, and ``duplicates``, a second element with an id another one
    has too: it stays in the world file, and no reader shows it. What came along under a name of its own is not
    here."""
    rows: list[tuple[str, list[Any], Callable[[Any], str]]] = [("duplicates", twins, str)]
    if report is not None:
        rows += [
            (
                "links",
                _objects(report, "unresolved"),
                lambda u: f"{getattr(u, 'element', None) or getattr(u, 'source', '')}: {u.where}",
            ),
            ("pictures", _objects(report, "pictures"), lambda p: str(p.element)),
            ("pages", getattr(report, "codex_only", []), lambda page: str(page[1] or page[0])),
            ("documents", _objects(report, "not_imported"), lambda d: f"{d.resource}: {d.document} ({d.kind})"),
            ("unread", getattr(report, "unread", []), lambda u: u if isinstance(u, str) else str(u[0])),
        ]
    return [
        {"what": what, "count": len(them), "examples": [say(x) for x in them[:_EXAMPLES]]}
        for what, them, say in rows
        if them
    ]


def _objects(report: Any, name: str) -> list[Any]:
    """A report's list of findings; Campfire's own ``unresolved`` holds pairs, which are places it kept as text."""
    return [x for x in getattr(report, name, []) if not isinstance(x, tuple)]


_IMAGE = re.compile(r"!\[[^\]\n]{0,300}\]\((https?://[^\s)]{1,2000})", re.I)


def _texts(body: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    for key, value in body.items():
        if isinstance(value, str) and value and not key.startswith("x_") and key not in ("id", "type", "name"):
            yield key, value


def _pictures(body: Mapping[str, Any]) -> Iterator[str]:
    """The addresses of the pictures an element shows from the web."""
    for key, value in _texts(body):
        if key == "image_url":
            if value[:8].lower().startswith(("http://", "https://")):
                yield value
        elif "](" in value:
            yield from (m[1] for m in _IMAGE.finditer(value))


_LINK = re.compile(r"(?<!!)\[((?:\\.|[^\\\]\n]){1,200})\]\((ow://[^\s)]{1,200})\)")
_SENTENCE_END = re.compile("(?<=[.!?\u2026])[\"'\u201d\u2019)]*\\s+|\\n+")


def _passages(e: FolderElement) -> Iterator[tuple[int, dict[str, Any]]]:
    """An element's sentences that hold links, each with how well it shows what a link is for: two of one name that lead
    to two elements first, then one with two links, and of those the shorter. It is a sentence: a heading, a list's line
    or a table's row that holds little but the name is none. A hidden element's are never given."""
    if is_hidden(e.body):
        return
    for key, text in _texts(e.body):
        if "](ow://" not in text:
            continue
        for sentence in _SENTENCE_END.split(text):
            links = [(m[1].casefold(), m[2]) for m in _LINK.finditer(sentence)]
            if not links or len(_LINK.sub(r"\1", sentence)) > _PASSAGE_MAX:
                continue
            text = _LINE_MARK.sub("", sentence.strip())
            if text.startswith("|") or len(re.findall(r"\w+", _LINK.sub(" ", text))) < 3:
                continue
            namesakes = len({a for _, a in links}) - len({n for n, _ in links})
            row = {"type": e.type, "id": e.id, "name": _name(e.body), "field": key, "text": text, **_plain(text)}
            yield (1000 * max(0, namesakes) + 500 * (len(set(links)) > 1) - len(row["plain"]), row)


_LINE_MARK = re.compile(r"\A(?:(?:#{1,6}|[-*+>]|[0-9]{1,9}[.)])[ \t]+)+")
_MARKS = re.compile(r"\\([!-/:-@\[-`{-~])|(\*\*|__|~~|`)")


def _plain(text: str) -> dict[str, Any]:
    """A sentence as a person reads it, ``plain``, and where in it each linked name stands, ``marks``: ``start`` and
    ``end`` counted in UTF-16 units, as a browser counts, and the element's ``id``."""
    out, marks, at = "", [], 0

    def bare(s: str) -> str:
        return _MARKS.sub(lambda m: m[1] or "", s)

    for m in _LINK.finditer(text):
        out += bare(text[at : m.start()])
        start, label = _units(out), bare(m[1])
        out += label
        marks.append({"start": start, "end": start + _units(label), "id": m[2].split("?")[0].rsplit("/", 1)[-1]})
        at = m.end()
    return {"plain": out + bare(text[at:]), "marks": marks}


def _units(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _links(etype: str, key: str) -> bool:
    """Is this field a link: one the schema says, or a Pin's to an element of any type."""
    return key in LINK_TARGETS[etype] or (etype == "pin" and key == "element_id")


def _linked(etype: str, body: Mapping[str, Any]) -> Iterator[str]:
    """The ids an element's link fields hold, and those a door lists as named in its text (``x_<app>_mentions``)."""
    for key, value in body.items():
        if _links(etype, key) or (key.startswith("x_") and key.endswith("_mentions")):
            yield from (v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str))


def _pairs(elements: list[FolderElement]) -> list[list[str]]:
    here = {e.id.lower(): e.id for e in elements}
    pairs: dict[frozenset[str], list[str]] = {}
    for e in elements:
        for named in _linked(e.type, e.body):
            other = here.get(named.lower(), e.id)
            if other != e.id:
                pairs.setdefault(frozenset((e.id, other)), [e.id, other])
    return list(pairs.values())


def _examples(untouched: Collection[str], elements: list[FolderElement]) -> list[str]:
    """The app's own examples, and what was made only of them: a page of an example's hidden details, a relationship
    between two examples. One that ties an example to something of the person's own stays theirs."""
    ids = dict.fromkeys(untouched)
    for e in elements:
        parent = next((v for k, v in e.body.items() if re.fullmatch(r"x_[a-z]+_parent", k)), None)
        own = any(re.fullmatch(r"x_[a-z]+_module", k) for k in e.body)
        ends = set(_linked(e.type, e.body)) if e.type == "relation" else set()
        if (parent in ids and not own) or (ends and ends <= ids.keys()):
            ids[e.id] = None
    return list(ids)


def change(
    world_file: bytes,
    *,
    name: str | None = None,
    without: Collection[str] = (),
    hidden: bool = True,
    media_left_out: list[str] | None = None,
) -> bytes:
    """``world_file`` under another ``name``, and ``without`` some of its elements: their files, every link to them, and
    in a text the link and never the words. An id counts in upper and lower case alike, and every element that holds it
    goes. Everything else keeps its bytes; with nothing to change, all of it does.

    It is its owner's own copy still, with all that is hidden or private. ``hidden=False`` makes one to pass on to
    somebody: no hidden element and no link to one, no records an app marked private, and nothing under ``elements/``
    that is no element. Of several elements with one id only the one a reader shows is passed on, and none of them when
    any is hidden: nobody can say which file's mark is the element's, and an open one may be the copy from before it was
    hidden. Nothing in an element's file or in ``world.json`` names a hidden element either: not a link, not an address
    in a text, whose words stay, and in an ``x_``, ``atlas_`` or ``shadow_`` key no entry that names one at any depth,
    with all that stands beside the name in it (an entry is a member of a list or of an object keyed by ids, or the
    whole value where it is neither). An id in the address of a picture or of a page elsewhere
    stays in a text. A file under ``records/`` that holds a hidden element's id, its own or the one it has in the app
    whose records they are, stays home as a private one does. Of the files under ``media/`` only those go with it that
    an element that is passed on names, or the world's own record (``write_world_file`` says how one is named): a
    picture only a hidden element shows stays behind.
    ``media_left_out``, a list the caller passes, receives the paths of those that stay, sorted."""
    gone = {i.lower() for i in without}
    if name is None and not gone and hidden:
        return world_file
    with tempfile.TemporaryDirectory(prefix="onlyworlds-bring-") as tmp:
        root = Path(tmp) / "world"
        read_world_file(world_file).to_folder(root)
        found = read_folder(root)
        secret = Hidden(())
        if not hidden:
            back = _kept_back(found)
            gone, secret = gone | back.ids, back.secret
            for path in (*back.files, *(root / rel for rel in back.records)):
                path.unlink()
            manifest = root / RECORDS_MANIFEST
            if manifest.is_file() and secret.held_by(manifest.read_bytes()):
                _private_producers(manifest.read_bytes(), manifest)  # refuses one that cannot be read
                rows = _outside_json.loads(manifest.read_bytes().decode("utf-8-sig"))
                manifest.write_bytes(encode([secret.row(row) for row in rows]))
            found = read_folder(root)
        counts = Counter(e.type for e in found.all_elements().values() if e.id.lower() not in gone)
        for d in found.duplicates:
            if d.id.lower() in gone:
                d.ignored.unlink()
        for e in [*found.elements.values(), *found.legacy.values()]:
            if e.id.lower() in gone:
                e.path.unlink()
                continue
            left = _without(e.type, e.body, gone, secret)
            if left is not None:
                e.path.write_bytes(encode(left))
        world = secret.world(found.world or {}) if secret else dict(found.world or {})
        if name is not None:
            world["name"] = name
        world = world_for_disk(world, counts)
        if "format_version" not in (found.world or {}):
            del world["format_version"]  # said at a folder's birth and by nobody after
        if world != found.world:
            (root / "world.json").write_bytes(encode(world))
        for folder in sorted((root / "elements").glob("*")):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        # Without the hidden the package's own rule for a share looks at every file once more.
        return world_file_bytes(
            root, include_private_records=hidden, include_hidden=hidden, media_left_out=media_left_out
        )


@dataclass(frozen=True)
class _KeptBack:
    """What of a folder is not passed on."""

    #: every element file but one an id, the one a reader shows
    files: list[Path]
    #: the ids, in lower case, that none of the files passed on holds any more
    ids: set[str]
    #: those, and the ids of the hidden elements in files no reader shows
    secret: Hidden
    #: the files under ``records/`` that name one of them, as paths inside the folder, sorted
    records: list[str]


def _kept_back(found: Folder) -> _KeptBack:
    """Of each id the one element a reader shows is passed on (a whole one in its stub's stead), and none for an id with
    a hidden element. What is hidden in a file no reader shows (in a folder that is no type, deeper than a type's, under
    another ending) counts as hidden too, unless an element that is passed on has its id."""
    here, twins = _one_an_id(found)
    every = [*found.elements.values(), *found.legacy.values()]
    # Folder format, section 4.8: one hidden file among those that hold an id keeps all of them back.
    out = {body["id"].lower() for body, _ in twins if is_hidden(body)}
    stay = {e.id.lower(): e.path for e in here if not is_hidden(e.body) and e.id.lower() not in out}
    read = {*(e.path for e in every), *(d.ignored for d in found.duplicates)}
    ids = {e.id.lower() for e in every} - stay.keys()
    bodies = [e.body for e in every if e.id.lower() in ids]
    bodies += [body for body, _ in twins if body["id"].lower() in ids]
    for top in ("elements", "spatial"):
        for path in (found.root / top).rglob("*"):
            body = _unread_object(path.read_bytes()) if path not in read and path.is_file() else None
            eid = body.get("id") if body is not None and is_hidden(body) else None
            if body is not None and isinstance(eid, str) and eid and eid.lower() not in stay:
                bodies.append(body)
    secret = Hidden({*ids, *(body["id"] for body in bodies)})
    return _KeptBack(sorted(read - {*stay.values()}), ids, secret, _records_naming(found.root, secret, bodies))


def _records_naming(root: Path, secret: Hidden, bodies: list[dict[str, Any]]) -> list[str]:
    """The files under ``records/`` that hold an id of ``secret``, in their bytes or their path, or name one of
    ``bodies`` as the app does whose records they are: by the id the element has there (``x_<app>_id``,
    ``x_<app>_document``), or as the record the element itself says is its own. The manifest is none of them."""
    if not secret:
        return []
    own = {v for body in bodies for k, v in body.items() if isinstance(v, str) and k.startswith("x_")}
    out = []
    for path in sorted((root / "records").rglob("*")):
        rel = path.relative_to(root).as_posix()
        if not path.is_file() or rel == RECORDS_MANIFEST:
            continue
        app = rel.split("/")[1].lower()
        there = {body.get(f"x_{app}_{key}") for body in bodies for key in ("id", "document")}
        data = path.read_bytes()
        if (
            rel in own
            or secret.held_by(rel.encode("utf-8", "replace"))
            or secret.held_by(data)
            or any(json.dumps(i).encode() in data for i in there if isinstance(i, str) and i)
        ):
            out.append(rel)
    return out


_UUID = re.compile(r"(?<![0-9a-f-])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![0-9a-f-])", re.I)


def _renewed(value: Any, new: Mapping[str, str]) -> Any:
    """``value`` with each id of ``new`` in any of its texts exchanged, as deep as they stand."""
    if isinstance(value, str):
        return _UUID.sub(lambda m: new.get(m[0].lower(), m[0]), value)
    if isinstance(value, list):
        return [_renewed(v, new) for v in value]
    if isinstance(value, dict):
        return {k: _renewed(v, new) for k, v in value.items()}
    return value


#: What a new world takes from the file's own: where it came from, and each field of a World but these four. The server
#: gives the first three; whether anybody may read a world is its owner's to say there, never a file's.
_WORLD_TAKES = frozenset({*WORLD_FIELDS, "producer", "source"} - {"id", "created_at", "updated_at", "public_read"})
_ON_THE_WIRE = {disk: wire for wire, disk in WIRE_TO_DISK_WORLD_KEYS.items()}


#: What the account route refuses a world's own field for, and with it the whole world: a text longer than this, a
#: number past 32 bits, a list of anything but texts (and, for the steps, whole numbers), more than 64 KB kept in all,
#: 16 levels.
_LONGEST = {"image_url": 1024, "time_basic_unit": 128, "length_unit": 64, "mass_unit": 64, "distance_unit": 64}
_NUMBERS = frozenset({"time_range_min", "time_range_max", "time_current"})
_STEPS = ("time_format_names", "time_format_equivalents")
_STORE = 64 * 1024
_LEVELS = 16


def _fits(name: str, value: Any) -> bool:
    """Whether the account route takes ``value`` as a world's ``name`` (by its name on disk)."""
    if name in _NUMBERS:
        return type(value) is int and -(2**31) <= value < 2**31
    if name in _STEPS:
        return isinstance(value, list) and all(
            isinstance(v, str) or (name == "time_format_equivalents" and type(v) is int) for v in value
        )
    if name in ("producer", "source"):
        said = value.get("tool" if name == "producer" else "world", "") if isinstance(value, dict) else None
        return isinstance(said, str) and _levels(value) <= _LEVELS - 2
    if name.startswith(EXTENSION_PREFIXES):
        return _levels(value) <= _LEVELS - 1
    return isinstance(value, str) and len(value) <= _LONGEST.get(name, len(value))


def _levels(value: Any) -> int:
    """How many objects and lists stand in one another, ``value`` itself the first."""
    deepest, open_ = 0, [(value, 1)]
    while open_:
        v, at = open_.pop()
        if isinstance(v, dict | list):
            deepest = max(deepest, at)
            open_ += [(x, at + 1) for x in (v.values() if isinstance(v, dict) else v)]
    return deepest


def _bytes(value: Any) -> int | None:
    """``value`` as compact JSON, in bytes; None when no UTF-8 can hold it (half an emoji)."""
    try:
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())
    except UnicodeEncodeError:
        return None


def _world_sent(world: Mapping[str, Any]) -> dict[str, Any]:
    """The world's own record as an account takes it: what it says of itself, its time and units, its ``x_`` keys. What
    says nothing (null, an empty text or list) stays out, and so does what the route would refuse the whole world
    for, and a picture that is a path in the file."""
    out: dict[str, Any] = {}
    room = _STORE
    for key, value in sorted(world.items(), key=lambda kv: kv[0].startswith(EXTENSION_PREFIXES)):
        name = WIRE_TO_DISK_WORLD_KEYS.get(key, key)
        if name != key and name in world:
            continue  # both spellings in one file: the folder's own counts
        own = name.startswith(EXTENSION_PREFIXES)
        if (
            value in (None, "", [])
            or not (own or name in _WORLD_TAKES)
            or (name == "image_url" and is_own_picture(value))
        ):
            continue
        if name != "name" and not _fits(name, value):
            continue
        size = _bytes({key: value} if own else value)
        if size is None or ((own or not isinstance(value, str | int)) and size > room):
            continue
        room -= size if own or not isinstance(value, str | int) else 0
        out[_ON_THE_WIRE.get(name, name)] = value
    if any(world.get(k) and k not in out for k in _STEPS):
        for k in _STEPS:
            out.pop(k, None)  # the steps and their names say something together only
    return out


def items(world_file: bytes, *, fresh: bool = False) -> dict[str, Any]:
    """``world_file`` as the body of ``POST /api/v2/account/worlds/handover``.

    ``world`` is its ``name``, description and picture, the unit its dates count in and its other settings, its ``x_``
    keys, and where it came from. Never ``public_read``, and nothing the route would refuse the whole world for (a list
    of steps with a half number in it): that stays in the file. So does a picture that lies in the file, the world's or
    an element's: its path (``media/mara.png``) says nothing online, and ``image_url`` is left out. ``items`` holds one
    ``{type, element}`` for each element, as a push sends them, a hidden one marked, and never two of one id: the route
    refuses such a pair, in upper and lower case too. The report's ``left`` names the other (``duplicates``).

    With ``fresh`` every element has a new id, in every link, every address in a text and every ``x_`` key holding one:
    for a world whose ids stand in another world of the account's or somebody else's already (409 ``id_conflict``).
    Each call makes new ones, so a page keeps the answer until it has landed. A world of more than the route's bounds
    (1,000 elements, 2.5 MB) is given all the same; what a stub (``known_of``) names is not in it."""
    with tempfile.TemporaryDirectory(prefix="onlyworlds-bring-") as tmp:
        read_world_file(world_file).to_folder(Path(tmp) / "world")
        found = read_folder(Path(tmp) / "world")
        here, _ = _one_an_id(found)
    world = _world_sent(found.world or {})
    rows = [e for e in here if not e.known_of]
    out: list[dict[str, Any]] = []
    for e in rows:
        element = wire_view(e)
        if is_hidden(e.body):
            element["hidden"] = True
        out.append({"type": e.type, "element": {"id": e.id, **{k: v for k, v in element.items() if k != "id"}}})
    if fresh:
        new = {e.id.lower(): str(uuid.uuid4()) for e in rows}
        out, world = _renewed(out, new), _renewed(world, new)
    return {"world": world, "items": out}


def _without(etype: str, body: Mapping[str, Any], gone: set[str], secret: Hidden) -> dict[str, Any] | None:
    """``body`` with no link to what is gone, and nothing that names what is hidden; None when it holds none."""
    out: dict[str, Any] = {}
    told = body
    if secret:  # first, while a link's words still stand beside its address
        body = secret.element(etype, body)
    changed = body != told
    for key, value in body.items():
        new = value
        if isinstance(value, str):
            if value.lower() in gone and (_links(etype, key) or key.startswith("x_")):
                changed = True
                continue
            if "](ow://" in value:
                new = _LINK.sub(
                    lambda m: m[1] if m[2].split("?")[0].rsplit("/", 1)[-1].lower() in gone else m[0], value
                )
        elif isinstance(value, list):
            new = [v for v in value if not (isinstance(v, str) and v.lower() in gone)]
        changed = changed or new != value
        out[key] = new
    if etype == "pin" and "element_id" in told and "element_id" not in out:
        out.pop("element_type", None)  # it only says what kind the element was
    return out if changed else None


def report_json(brought: Brought) -> str:
    """``brought.report`` as JSON text, for a page that runs this in a worker."""
    return json.dumps(brought.report, ensure_ascii=False)
