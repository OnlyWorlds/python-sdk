"""What an element or a world says, without what names a hidden element: for a file passed on to somebody.

A hidden element is named by its id, or by an address of it. The address reader (``address.py``) takes an address only
as the profile writes it, and a person or a tool also writes one in upper case, with percent signs, with a moment or a
title behind it, or on another page of the site. So what is looked for here is the id itself, in any case, with or
without its hyphens, percent signs read: that finds every one of those spellings. Whatever world stands before the id
does not matter, since a hidden element's id is the same element's in a copy of its world. An id that is no UUID is
found as a whole string and at the end of an address.

What goes:

- A link field that names one, and of a list of links those that do.
- In a running text the link or the address, never the words: ``[the king](ow://character/<id>)`` becomes ``the king``.
  An id in the address of a picture or of a page elsewhere stays: it names that file.
- Of an object whose keys are ids or addresses (a layout: a place for each element) the member under one of theirs, at
  any depth. The object stays, empty when it held nothing else, and so does what stands beside it. Only what is left
  then is looked at for names.
- In any other key (``x_``, ``atlas_``, ``shadow_``, and one the standard does not know), the whole entry that names
  one, at any depth, with all that stands beside the name, since that is what gives a secret away. An entry is a
  member of a list. Where the value is no list, it is the value with its key; only a running text there is treated
  like the element's own, and a text that holds JSON is not running text.
- Of a list in a list the members are the entries when they are all ids and addresses, all objects, or all lists;
  a list left with nothing goes too. Any other list in a list is one entry, as ``["the king's name", "<id>"]`` is.
- An object whose keys are all ids and addresses is a list of entries as well, each under its key.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from typing import Any
from urllib.parse import unquote

from . import _outside_json
from ._schema import FIELD_KINDS, LINK_TARGETS, WORLD_FIELDS

__all__ = ["Hidden"]

_HEX = re.compile(r"[0-9a-f]{32}")
#: An id wherever it stands, each looked for from every character on, so none is passed over behind another.
_ID = re.compile(r"(?=([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])))", re.I)
_WHOLE_ID = re.compile(r"[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}", re.I)
#: Where an address of an element starts: in a text, or on any page of the site but where its pictures lie.
_ADDRESS = re.compile(r"ow://|(?:https?://)?(?:[a-z0-9-]{1,40}\.)?(?<!media\.)\bonlyworlds\.com/", re.I)
_PATH = re.compile(r"(?:ow://|onlyworlds\.com/w/)([^\s?#@()<>\[\]\"'|]+)", re.I)
#: A file or a page elsewhere, which an id in it names.
_ELSEWHERE = re.compile(r"https?://|\bmedia/", re.I)
_LINK = re.compile(
    r"!?\[((?:\\.|[^\\\]\n]){0,200})\]"
    r"\(\s{0,20}(<[^<>\n]{1,2000}>|[^\s()<>]{1,2000})(?:\s{1,20}(?:\"[^\"\n]{0,300}\"|'[^'\n]{0,300}'))?\s{0,20}\)"
)
_WORD = re.compile(r"<([^\s()<>\[\]\"'`|{},;\\]+)>|[^\s()<>\[\]\"'`|{},;\\]+")
#: How often percent signs are read: an address in an address in an address has them coded anew each time.
_CODED = 8
_PERCENT = re.compile(rb"%([0-9a-fA-F]{2})")

_OUT: Any = object()


def _decoded(text: str) -> str:
    for _ in range(_CODED):
        if "%" not in text:
            break
        plain = unquote(text)
        if plain == text:
            break
        text = plain
    return text


class Hidden:
    """The ids of the elements that stay home because they are hidden, and what is left of a body without them."""

    def __init__(self, ids: Collection[str]) -> None:
        self._ids = frozenset(i.strip().lower() for i in ids)
        self._hex = frozenset(h for h in (i.replace("-", "") for i in self._ids) if _HEX.fullmatch(h))

    def __bool__(self) -> bool:
        return bool(self._ids)

    def element(self, etype: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """``body``, an element of the type ``etype``, naming none of them."""
        texts = {k for k, kind in FIELD_KINDS[etype].items() if kind == "text"}
        links = {*LINK_TARGETS[etype], *(["element_id"] if etype == "pin" else [])}
        return self._body(body, texts - links, links)

    def world(self, world: Mapping[str, Any]) -> dict[str, Any]:
        """``world``, a ``world.json``, naming none of them. Its own lists (the steps of its time) are texts."""
        return self._body(world, {*WORLD_FIELDS}, {"owner_character"})

    def row(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """An entry of the records' manifest without each of its values that names one."""
        return self._body(row, (), ())

    def held_by(self, data: bytes) -> bool:
        """Whether a file's bytes hold one of the ids, whatever kind of file it is. An id that is no UUID is looked
        for as a text of JSON; what is packed is not unpacked."""
        data = data.replace(b"\0", b"")  # the zeros: UTF-16
        for _ in range(_CODED):
            plain = _PERCENT.sub(lambda m: bytes([int(m[1], 16)]), data)
            if plain == data:
                break
            data = plain
        text = data.decode("utf-8", "replace")
        if self._in_plain(text):
            return True
        lower = text.lower()
        return any(json.dumps(i, ensure_ascii=a) in lower for i in self._ids for a in (True, False))

    def _body(self, body: Mapping[str, Any], texts: Collection[str], links: Collection[str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in body.items():
            left = value
            if key in texts and isinstance(value, str):
                left = value if key == "id" else self._words(value)
            elif key in texts and isinstance(value, list) and all(isinstance(v, str | int | float) for v in value):
                left = [self._words(v) if isinstance(v, str) else v for v in value]
            elif key in links and isinstance(value, str):
                left = _OUT if self._in(value) else value
            elif key != "id":
                left = _OUT if self._in(key) else self._said(value)
            if left is not _OUT:
                out[key] = left
        return out

    # --- does it name one

    def _in(self, text: str) -> bool:
        """Whether ``text`` names one anywhere."""
        return self._in_plain(_decoded(text))

    def _in_plain(self, text: str) -> bool:
        if text.strip().lower() in self._ids:
            return True
        if self._hex and any(m[1].replace("-", "").lower() in self._hex for m in _ID.finditer(text)):
            return True
        ends = (m[1].rstrip("/.,;:!*_~").rsplit("/", 1)[-1].lower() for m in _PATH.finditer(text))
        return any(end in self._ids for end in ends)

    def _within(self, value: Any) -> bool:
        """Whether ``value`` names one at any depth, in a text or by a key."""
        stack = [value]
        while stack:
            v = stack.pop()
            if isinstance(v, str):
                if self._in(v):
                    return True
            elif isinstance(v, dict):
                stack += [*v.keys(), *v.values()]
            elif isinstance(v, list):
                stack += v
        return False

    # --- what is left without it

    def _said(self, value: Any) -> Any:
        """A value that is neither a text nor a link of the standard's; ``_OUT`` when it goes with its key."""
        if self._within(value):
            value = self._unkeyed(value)
        if not self._within(value):
            return value
        if isinstance(value, list):
            return self._entries(value)
        if self._is_keyed(value):
            return self._members(value)
        if not isinstance(value, str) or _holds_json(value):
            return _OUT
        link = _LINK.fullmatch(value.strip())
        if not re.search(r"\s", value.strip()) or (link is not None and self._names(link[2])):
            return _OUT  # one word, or a link and nothing more, whose words are the name: no running text
        words = self._words(value)
        # Nothing but the address, or an id in the address of a file, which no words are left of.
        return _OUT if not re.search(r"\w", words) or self._in(words) else words

    def _unkeyed(self, value: Any) -> Any:
        """``value`` without each member of an object in it whose key is one of theirs, and nothing more."""
        if isinstance(value, dict):
            return {k: self._unkeyed(v) for k, v in value.items() if not (self._is_name(k) and self._in(k))}
        if isinstance(value, list):
            return [self._unkeyed(v) for v in value]
        return value

    def _entries(self, values: list[Any]) -> list[Any]:
        return [left for v in values if (left := self._entry(v)) is not _OUT]

    def _members(self, value: dict[str, Any]) -> dict[str, Any]:
        return {k: left for k, v in value.items() if (left := self._entry(v)) is not _OUT}

    def _entry(self, value: Any) -> Any:
        """What is left of one entry, ``_OUT`` when it goes whole."""
        if not self._within(value):
            return value
        if isinstance(value, list) and self._is_list_of_entries(value):
            return self._entries(value) or _OUT
        return self._members(value) if self._is_keyed(value) else _OUT

    def _is_keyed(self, value: Any) -> bool:
        return isinstance(value, dict) and all(self._is_name(k) for k in value)

    def _is_list_of_entries(self, values: list[Any]) -> bool:
        return (
            all(isinstance(v, dict) for v in values)
            or all(isinstance(v, list) for v in values)
            or all(isinstance(v, str) and self._is_name(v) for v in values)
        )

    def _is_name(self, text: str) -> bool:
        """Whether ``text`` is an id or an address and nothing more, a hidden element's or not."""
        text = _decoded(text).strip()
        if _WHOLE_ID.fullmatch(text) or text.lower() in self._ids:
            return True
        return _ADDRESS.match(text) is not None and not re.search(r"\s", text)

    def _words(self, text: str) -> str:
        """A running text without its links to them and their addresses, every word in its place."""
        if not self._in(text):
            return text
        text = _LINK.sub(lambda m: m[1] if self._names(m[2]) else m[0], text)
        return _WORD.sub(self._bare, text)

    def _names(self, target: str) -> bool:
        """Whether an address in a text is one of theirs, and no picture's or other page's with an id in it."""
        if not self._in(target):
            return False
        plain = _decoded(target)
        return _ADDRESS.search(plain) is not None or _ELSEWHERE.search(plain) is None

    def _bare(self, m: re.Match[str]) -> str:
        """A word of a text: without the address or the id in it, the full stop behind it kept."""
        word = m[1] or m[0]
        if not self._names(word):
            return m[0]
        end = word[len(word.rstrip(".:!?*_~")) :]
        address = _ADDRESS.search(word)
        if address is not None:
            return _WORD.sub(self._bare, word[: address.start()]) + end
        if _ADDRESS.search(_decoded(word)) is not None:
            return end
        theirs = [found.span(1) for found in _ID.finditer(word) if found[1].replace("-", "").lower() in self._hex]
        if not theirs:
            return end if "%" in word else m[0]  # an id that is no UUID is a word like any other here
        kept, at = [], 0
        for start, stop in theirs:
            kept.append(word[at:start])
            at = max(at, stop)
        return "".join([*kept, word[at:]])


def _holds_json(text: str) -> bool:
    """Whether a text is an object or a list written as JSON: an entry of somebody's, and no running text. One that
    starts as an object is taken for one even where it breaks off; a list's bracket may be a link's."""
    start = text.lstrip()[:1]
    if start != "[":
        return start == "{"
    try:
        _outside_json.loads(text)
    except json.JSONDecodeError:
        return False
    except ValueError:  # JSON, and nested too deep or with a number no reader holds
        return True
    return True
