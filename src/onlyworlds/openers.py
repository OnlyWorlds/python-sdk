"""The Open with menu: the rows that open a world, or one element of it, in a tool, in order.

Each row carries the word it says when it cannot open now. Pure: a menu draws these rows and decides no word
of its own, and a game, the npm SDK's ``openersFor`` and a test read the same rows. The rows come from the
OnlyWorlds tools list (``github.com/OnlyWorlds/tools``, ``tools.json`` format 1, its README's "Open with"),
baked into the package as ``TOOLS`` (``_tools.py``). The shared fixture, ``tests/fixtures/openers.fixture.json``,
is this module's own test, and ``openersFor`` answers every case the same way.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NoReturn, NotRequired, TypedDict
from urllib.parse import quote

from ._marks import ELEMENT_MARKS, marks_of
from ._schema import ELEMENT_TYPES
from .address import _ADDRESS_KEYS, AddressReading, element_address

__all__ = ["Opener", "OpenerSkip", "Tool", "ToolOpen", "openers_for"]


class ToolOpen(TypedDict):
    """A tool's ``open`` in the tools list: its link templates and what they need first. ``world`` holds
    ``{world}`` (the world's id); ``element`` holds ``{id}`` and, if it needs them, ``{world}`` and ``{type}``
    (the type word); either may hold ``{from}`` (see ``openers_for``); either None without one. ``needs`` is what
    the person must have first: ``account`` (signed in to the tool), ``device`` (the world already in the tool on
    this device), or None for nothing.
    A public page offers those rows, and an ``account`` row only as one that opens nothing ("Needs an account")."""

    world: str | None
    element: str | None
    needs: Literal["account", "device"] | None
    #: What the element door does not open, in the graph section's words; absent (a list older than the key) or
    #: [] when it opens every element.
    element_skips: NotRequired[list[str]]
    #: The element types the element door opens, as type words (``character``); None or absent (a list older than the
    #: key) when it opens every type.
    element_types: NotRequired[list[str] | None]
    #: True when the links open a public world for someone not signed in, though ``needs`` is ``account`` for a
    #: private one: a public page offers the row live. Only beside ``needs: account``; absent or False: as
    #: ``needs`` says.
    opens_public: NotRequired[bool]
    #: The only worlds the links open, as world ids (UUIDs in lower case), for a tool that carries a few worlds of
    #: its own: a menu offers the row only on those worlds and their elements. None or absent (a list older than the
    #: key): any world.
    worlds: NotRequired[list[str] | None]


class Tool(TypedDict):
    """The keys of one tools list row that ``openers_for`` reads; a row straight from ``tools.json`` carries more,
    and they are ignored. ``client`` is the tool's client name (``X-OW-Client``), which a surface names itself
    by; ``listed`` rows are offered, ``built`` and ``delisted`` rows never are; ``open`` None is never offered."""

    id: str
    name: str
    url: str
    client: str | None
    rung: Literal["built", "listed", "delisted"]
    open: ToolOpen | None


class Opener(TypedDict):
    """One row of the menu: ``id`` (``onlyworlds`` for the site's own row, else the tool's id in the list),
    ``name`` (``onlyworlds.com``, or the tool's name), ``href``, and ``state``, the row's word, None when it opens
    now and says nothing."""

    id: str
    name: str
    href: str
    state: str | None


class OpenerSkip(TypedDict):
    """A tools row ``openers_for`` left out because it cannot be read, as ``on_skip`` is handed it: ``id``, the
    row's ``id`` when it is a string, else None; ``index``, its place in the tools list, from 0; ``reason``, what
    is wrong with it, in the words a refusal of it would carry (``tool skiff: open.world begins with its scheme``)."""

    id: str | None
    index: int
    reason: str


_SURFACE_KEYS = ("tool", "audience", "signed_in", "browser", "phone", "online")
_NEEDS = ("account", "device", None)
#: A world's id as keel serves it, in ``open.worlds``: a UUID in lower case.
_WORLD_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_PLACEHOLDER = re.compile(r"\{(world|type|id)\}")
_FROM = "{from}"
#: ``{from}``'s one form: a query parameter's whole value, ``?NAME={from}`` or ``&NAME={from}``, then ``&``, ``#`` or
#: the end.
_FROM_PARAM = re.compile(r"([?&])[A-Za-z0-9_.\-]+=\{from\}(?=[&#]|\Z)")
# A web address: its scheme is http or https. Read from the row's filled href.
_WEB = re.compile(r"https?:", re.IGNORECASE)
_OFFLINE = "Needs a connection"
_NO_ACCOUNT = "Needs an account"


def _fail(what: str) -> NoReturn:
    raise TypeError(f"openers_for: {what}")


class _RowFault(Exception):
    """A tools row's own fault: the row is left out and the rest of the menu answered. Never leaves
    ``openers_for``."""


def _row_fail(what: str) -> NoReturn:
    raise _RowFault(what)


_NO_APP = ("javascript", "data", "vbscript", "file", "blob", "about")
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")


def _template(row: str, key: str, value: object) -> str | None:
    """A template string or None. A template begins with its scheme (a browser drops leading spaces before
    reading one), and a scheme that opens no app (a press would run what the link carries) is refused, in
    any case."""
    if value is None:
        return None
    if not isinstance(value, str):
        _row_fail(f"tool {row}: open.{key} is a link template or None")
    m = _SCHEME.match(value)
    if m is None:
        _row_fail(f"tool {row}: open.{key} begins with its scheme")
    scheme = m.group(1).lower()
    if scheme in _NO_APP:
        _row_fail(f"tool {row}: open.{key} is a {scheme}: link, which opens no app")
    froms = value.count(_FROM)
    if froms > 1 or (froms == 1 and _FROM_PARAM.search(value) is None):
        _row_fail(
            f"tool {row}: open.{key} holds {{from}} only as a query parameter's whole value, once: "
            "?NAME={from} or &NAME={from}, then &, # or the end"
        )
    return value


def _fill_from(template: str, tool: str | None) -> str:
    """A template's ``{from}`` parameter filled with ``tool`` percent-encoded (``A-Z a-z 0-9 - . _ ~`` stay, every
    other UTF-8 byte is ``%XX``), or, when ``tool`` is None or empty, removed with the separator before it, a ``&``
    it leaves first or a ``?`` it leaves dangling mended. A template without one as is."""
    m = _FROM_PARAM.search(template)
    if m is None:
        return template
    before, after = template[: m.start()], template[m.end() :]
    if tool:
        return before + m.group(0)[: -len(_FROM)] + quote(tool, safe="") + after
    if m.group(1) == "?":
        return f"{before}?{after[1:]}" if after.startswith("&") else before + after
    if before.endswith("?") and (after == "" or after.startswith("#")):
        return before[:-1] + after
    if before.endswith("?") and after.startswith("&"):
        return before + after[1:]
    return before + after


@dataclass(frozen=True)
class _ReadRow:
    """One tools row as ``openers_for`` reads it."""

    row: Mapping[str, Any]
    world_door: str | None
    element_door: str | None
    needs: str | None
    opens_public: bool
    skips: list[Any]
    types: list[Any] | None
    worlds: list[Any] | None


def _read_row(r: object) -> _ReadRow | None:
    """One tools row read, or None for a row with ``open`` None (never offered). A row the list's format does not
    allow raises ``_RowFault``, which ``openers_for`` turns into a skip."""
    if not isinstance(r, Mapping) or not isinstance(r.get("id"), str) or not isinstance(r.get("name"), str):
        _row_fail("each tools row is a mapping with an id and a name")
    rid = r["id"]
    o = r.get("open")
    if o is None:
        return None
    if not isinstance(o, Mapping):
        _row_fail(f"tool {rid}: open is a mapping or None")
    world_door = _template(rid, "world", o.get("world"))
    element_door = _template(rid, "element", o.get("element"))
    needs = o.get("needs")
    if needs not in _NEEDS:
        _row_fail(f"tool {rid}: open.needs is 'account', 'device' or None; got {needs!r}")
    opens_public = o.get("opens_public", False)
    if not isinstance(opens_public, bool):
        _row_fail(f"tool {rid}: open.opens_public is True or False; got {opens_public!r}")
    if opens_public and needs != "account":
        _row_fail(f"tool {rid}: open.opens_public is True only beside needs 'account'; got needs {needs!r}")
    skips = o.get("element_skips")
    skips = [] if skips is None else skips
    if not isinstance(skips, list) or any(s not in ELEMENT_MARKS for s in skips):
        words = ", ".join(ELEMENT_MARKS)
        _row_fail(f"tool {rid}: open.element_skips is a list of {words}; got {o.get('element_skips')!r}")
    if element_door is None and skips:
        _row_fail(f"tool {rid}: open.element_skips names what an element door leaves out, and the row has none")
    types = o.get("element_types")
    if types is not None and (
        not isinstance(types, list)
        or not types
        or len(set(map(repr, types))) != len(types)
        or any(not isinstance(t, str) or t not in ELEMENT_TYPES for t in types)
    ):
        words = ", ".join(ELEMENT_TYPES)
        _row_fail(
            f"tool {rid}: open.element_types is None or a non-empty list of distinct type words ({words}); "
            f"got {types!r}"
        )
    if element_door is None and types is not None:
        _row_fail(f"tool {rid}: open.element_types names what an element door opens, and the row has none")
    worlds = o.get("worlds")
    if worlds is not None and (
        not isinstance(worlds, list)
        or not worlds
        or any(not isinstance(w, str) or not _WORLD_ID.fullmatch(w) for w in worlds)
        or len(set(worlds)) != len(worlds)
    ):
        _row_fail(
            f"tool {rid}: open.worlds is None or a non-empty list of distinct world ids (UUIDs in lower case); "
            f"got {worlds!r}"
        )
    return _ReadRow(r, world_door, element_door, needs, opens_public, skips, types, worlds)


def _skip_warning(skipped: list[OpenerSkip]) -> str:
    """The one warning for the rows a call left out, when the caller gave no ``on_skip``."""
    each = "; ".join(f"{s['id'] if s['id'] is not None else '#' + str(s['index'])} ({s['reason']})" for s in skipped)
    return f"openers_for: left out tools rows (on_skip takes them): {each}"


def openers_for(
    tools: Sequence[Mapping[str, Any]],
    kind: str,
    address: Mapping[str, Any] | AddressReading,
    surface: Mapping[str, Any],
    *,
    element: Mapping[str, Any] | None = None,
    on_skip: Callable[[OpenerSkip], None] | None = None,
) -> list[Opener]:
    """The rows of the Open with menu for a world (``kind="world"``) or one element of it (``"element"``), in order.

    First the site's own row (id ``onlyworlds``, name ``onlyworlds.com``, the world's or the element's page on
    www.onlyworlds.com, for every audience, its one word "You are here" when ``surface["tool"]`` is ``onlyworlds``
    (the site itself), else "Needs a connection" when offline), then one row per
    ``tools`` row, in the list's order, that is ``listed`` and has a door for this kind. ``tools`` is the tools
    list's rows, ``TOOLS`` or the list as served; ``address`` is an ``AddressReading`` from ``parse_ow_link`` or
    what ``element_address`` takes, with the world's id. A lens and a moment on it ride on no href.

    A row with ``open`` None, or with no door for this kind, is not there. On an element, a tool with only a world
    door is a row to its world door that says "Opens the world". On an element given as ``element`` (the element as
    served, the mark flat on it), a row whose ``open.element_skips`` names a mark the element carries (room, hidden,
    proposed, map space, a reading aid, each read as ``world_graph`` reads it) is not there: its door cannot open
    it. Without ``element`` every row is there. On an element's menu, a row whose ``open.element_types`` is a list
    that does not hold the address's type word is not there either, world door or not: the tool opens other kinds of
    element (read from the address, so no element body is needed; a world's menu reads no element types). A row
    whose ``open.worlds`` is a list that does not hold the address's world (read in lowercase) is not there, on a
    world's menu or an element's: the tool opens only the worlds it lists. For the ``public`` audience (the
    signed-out reader) a row whose ``open.needs`` is ``device`` is not there, since a visitor's device holds no
    world of this one's, and a row
    whose ``needs`` is ``account`` is there and says it needs one, unless its ``open.opens_public`` is True: its links
    open a public world with nothing signed in, so on a public page it needs nothing and reads as a live row.
    Anywhere else the row reads as its ``needs`` says.

    ``surface`` is a mapping of what the surface knows, and nothing is guessed: ``audience`` (``member``, a seat in
    the world, a guest included, or ``public``, the signed-out reader; required), ``signed_in`` (True, False, or
    None or absent when the surface cannot know), ``browser`` (False in a desktop app, which cannot see the
    browser's sign-in; default True), ``phone`` (default False), ``online`` (False when the device has no
    connection; default True) and ``tool`` (the client name of the surface's own tool, when it is a listed tool).

    A template may hold ``{from}`` as a query parameter's whole value, once (``?NAME={from}`` or ``&NAME={from}``,
    then ``&``, ``#`` or the end, in a fragment's own query too): it is filled with ``surface["tool"]``
    percent-encoded (every byte but ``A-Z a-z 0-9 - . _ ~``), the surface's own row included; when the tool is None,
    absent or empty the parameter goes with the separator before it (``X?from={from}&a=1`` is ``X?a=1``,
    ``X?from={from}#top`` is ``X#top``). Then ``{world}``, ``{type}`` and ``{id}`` are filled.

    Each row's ``state``, the first that holds: "You are here" for the surface's own tool (its ``client`` is
    ``tool``); then, when ``online`` is False, "Needs a connection" for a row whose href is a web address (scheme
    ``http:`` or ``https:``; a row whose link opens an app on the device is unaffected, and the href stays in the row
    either way); then, for the ``public`` audience, "Needs an account" for a row whose ``needs`` is ``account``,
    whatever ``signed_in`` says (the href stays in the row; a surface draws it as a row that opens nothing); then
    what ``needs`` asks of this surface: ``account`` outside a browser "Opens in your browser", in a
    browser signed out "Sign in to <name> first" (none when ``signed_in`` is None: a word shows only when the
    surface knows it is true), ``device`` on a phone "Needs the world on this phone"; then "Opens the world" (a
    world door on an element: a sign-in the row needs is the more urgent word); else None.

    Raises ``AddressError`` for whatever ``element_address`` refuses of the whole address, in its own form (the
    site's when it has none): a form, type, id, pairing, moment or lens (``bad_moment``, ``bad_lens``), and a slug
    or anything else for the world's id (``bad_world``); and for an address without a world (``no_world``), the
    text form inside a world included, since every row needs one. A ``TypeError`` names the rest: a
    ``kind`` that is neither, an element's openers asked of an address with no element, an unknown key on the
    address or the surface, a missing or unknown ``audience``, a surface value of the wrong type, an ``element`` for a
    world's menu or naming another element than the address, an ``on_skip`` that is not callable, and a ``tools``
    that is not a sequence. An element whose own id is held in upper case, the address's lowercase id otherwise its
    own, is no refusal: no address can name it, so the answer is no rows, and a surface draws its mark with an empty
    menu. The npm SDK's ``openersFor`` gives the same rows.

    A tools row that is not one is left out, and the rest of the menu answered as if it were not in the list: a row
    that is not a mapping or has no string ``id`` or ``name``, an ``open`` that is not a mapping, a template that is
    not a string, does not begin with its scheme, uses one that opens no app, or holds ``{from}`` in any other form
    or more than once, a ``needs``, an ``element_skips`` or an ``element_types`` word outside the list's format, an
    empty ``element_types``, skips or types on a row with no element door, an ``opens_public`` that is not True or
    False, or True beside a ``needs`` other than ``account``, or a ``worlds`` that is not None or a non-empty list of
    distinct lowercase world ids. An unknown key in ``open`` is no fault: the format grows that way, and it is passed
    over. Each row left out is handed to ``on_skip``, in the list's order before the function returns, as an
    ``OpenerSkip``: ``id`` (the row's ``id`` when it is a string, else None), ``index`` (its place in the list, from
    0) and ``reason`` (what is wrong with it). With no ``on_skip``, the call says it once with ``warnings.warn`` (a
    ``UserWarning``), one message naming every row left out (its ``id``, or ``#index``) and why. The site's own row
    is the function's, never read from the list.
    """
    if isinstance(tools, str | bytes) or not isinstance(tools, Sequence):
        _fail("tools is the tools list's rows, a sequence")
    if kind not in ("world", "element"):
        _fail(f"kind is 'world' or 'element'; got {kind!r}")
    a: Mapping[str, Any]
    if isinstance(address, AddressReading):
        a = {k: getattr(address, k) for k in _ADDRESS_KEYS}
    elif isinstance(address, Mapping):
        a = address
    else:
        _fail("the address is a mapping (form, world, type, id), as parse_ow_link reads it")
    for key in a:
        if key not in _ADDRESS_KEYS:
            _fail(f"unknown key {key!r} in the address. The keys are {', '.join(_ADDRESS_KEYS)}.")
    # The address's checks are the writer's: the whole address in its own form, so a bad form, a slug, a bad type,
    # id, moment or lens refuse as there; then the site's page, where a missing world refuses.
    element_address({**a, "form": "human" if a.get("form") is None else a["form"]})
    page = element_address({"form": "human", "world": a.get("world"), "type": a.get("type"), "id": a.get("id")})
    world = str(a["world"]).lower()
    has_element = a.get("type") is not None
    if kind == "element" and not has_element:
        _fail("an element's openers need an address with its type and id")
    values = {
        "world": world,
        "type": str(a["type"]) if has_element else "",
        "id": str(a["id"]).lower() if has_element else "",
    }

    if not isinstance(surface, Mapping):
        _fail("the surface is a mapping (audience, ...)")
    for key in surface:
        if key not in _SURFACE_KEYS:
            _fail(f"unknown key {key!r} in the surface. The keys are {', '.join(_SURFACE_KEYS)}.")
    tool = surface.get("tool")
    audience = surface.get("audience")
    signed_in = surface.get("signed_in")
    browser = surface.get("browser", True)
    phone = surface.get("phone", False)
    online = surface.get("online", True)
    if audience not in ("member", "public"):
        _fail(f"surface audience is 'member' or 'public'; got {audience!r}")
    if tool is not None and not isinstance(tool, str):
        _fail("surface tool is a client name or None")
    if signed_in is not None and not isinstance(signed_in, bool):
        _fail("surface signed_in is True, False or None")
    if not isinstance(browser, bool):
        _fail("surface browser is a boolean")
    if not isinstance(phone, bool):
        _fail("surface phone is a boolean")
    if not isinstance(online, bool):
        _fail("surface online is a boolean")

    if on_skip is not None and not callable(on_skip):
        _fail("on_skip is a function or None")
    marks: list[str] = []
    unnamed = False
    if element is not None:
        if not isinstance(element, Mapping):
            _fail("element is the element as served, a mapping, or None")
        if kind != "element":
            _fail("element is for an element's menu; a world's menu takes none")
        eid = element.get("id")
        # The address is a door, so its id is read in either case and taken in lowercase; the element's own id
        # is read as written (the address profile's same-id rule): an element held as 019A... is not the
        # element 019a... names.
        if not isinstance(eid, str) or eid.lower() != values["id"]:
            _fail("element is the element the address names: its id differs")
        # An element held in upper case is one no address can name, so no door opens it: no rows (answered at the
        # end, after every check has run), and a surface still draws its mark. Not a caller's mistake, so no
        # refusal; only an id that differs by more than case is one.
        unnamed = eid != values["id"]
        marks = marks_of(element)

    def fill(template: str) -> str:
        # ``{from}`` first, then ``{world}``, ``{type}`` and ``{id}``.
        return _PLACEHOLDER.sub(lambda m: values[m.group(1)], _fill_from(template, tool))

    def offline(href: str) -> bool:
        return not online and _WEB.match(href) is not None

    site = page if kind == "element" else element_address({"form": "human", "world": world})
    rows: list[Opener] = [
        {
            "id": "onlyworlds",
            "name": "onlyworlds.com",
            "href": site,
            "state": "You are here" if tool == "onlyworlds" else _OFFLINE if offline(site) else None,
        }
    ]
    skipped: list[OpenerSkip] = []
    for index, r in enumerate(tools):
        try:
            read = _read_row(r)
        except _RowFault as fault:
            rid = r.get("id") if isinstance(r, Mapping) else None
            skipped.append({"id": rid if isinstance(rid, str) else None, "index": index, "reason": str(fault)})
            continue
        if read is None:
            continue
        rid, name = read.row["id"], read.row["name"]
        world_door, element_door, needs = read.world_door, read.element_door, read.needs
        opens_public, skips, types, worlds = read.opens_public, read.skips, read.types, read.worlds
        if read.row.get("rung") != "listed":
            continue
        # A tool that opens only the worlds it lists is no door on another world, nor on an element of one.
        if worlds is not None and world not in worlds:
            continue
        if audience == "public" and needs == "device":
            continue
        template = world_door if kind == "world" or element_door is None else element_door
        if template is None:
            continue
        # An element door that cannot open this element is no door (a row with skips has one: left out above).
        if kind == "element" and any(m in skips for m in marks):
            continue
        # A tool that opens other kinds of element is no door for this one, and offers no world fallback either.
        if kind == "element" and types is not None and values["type"] not in types:
            continue
        # The first that holds. A word the row needs (it cannot open now) comes before "Opens the world" (it
        # opens, somewhere else), so a world door alone that needs a sign-in says the sign-in. With no connection a
        # web link opens nothing, whatever else it needs.
        href = fill(template)
        # What the row needs on this surface: a public page shows a public world, which a row that opens one opens
        # with nothing signed in.
        need = None if audience == "public" and opens_public else needs
        state: str | None = None
        if tool is not None and read.row.get("client") == tool:
            state = "You are here"
        elif offline(href):
            state = _OFFLINE
        elif audience == "public" and need == "account":
            state = _NO_ACCOUNT
        elif need == "account" and not browser:
            state = "Opens in your browser"
        elif need == "account" and signed_in is False:
            state = f"Sign in to {name} first"
        elif need == "device" and phone:
            state = "Needs the world on this phone"
        elif kind == "element" and element_door is None:
            state = "Opens the world"
        rows.append({"id": rid, "name": name, "href": href, "state": state})
    # Never silent: each row left out goes to the caller's handler, or, with none, one warning.
    if on_skip is not None:
        for skip in skipped:
            on_skip(skip)
    elif skipped:
        warnings.warn(_skip_warning(skipped), UserWarning, stacklevel=2)
    return [] if unnamed else rows
