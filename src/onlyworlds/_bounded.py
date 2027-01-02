"""A file read up to a bound, in pieces: ``read(bound + 1)`` in one call sets the whole bound aside in memory first,
256 MB for a file of a few pages, which a phone's browser does not have to give."""

from __future__ import annotations

import zipfile
import zlib
from collections.abc import Iterable, Mapping
from contextlib import suppress
from typing import Any, Protocol, Self

#: What unpacking an entry ends with when it can't be done. A RuntimeError is one with a password, or packed in a way
#: this Python has no reader for.
_CANNOT: tuple[type[Exception], ...] = (EOFError, OSError, RuntimeError, zlib.error)
with suppress(ImportError):  # a Python made for a browser can be without it
    from lzma import LZMAError

    _CANNOT += (LZMAError,)

_PIECE = 1024 * 1024
#: For an entry packed otherwise than zips mostly are: some Pythons unpack all they were handed of one at once.
_SMALL_PIECE = 4096

#: What a zip may unpack to, all its entries together, and how many times its own size where that is more: pictures
#: and films, which a large export is made of, hardly pack at all.
MOST_UNPACKED, _TIMES_ITSELF = 256 * 1024 * 1024, 4


#: How many characters an import may write of what stands once in an export and is said again and again: a page with a
#: name of a million letters, mentioned in a hundred thousand places, is a small file and would be a hundred gigabytes.
MOST_SAID = 64 * 1024 * 1024
#: A text shorter than this is not looked at when what is said again is counted.
_LONG = 100
_TOO_OFTEN = f"the export says its names so often that they fill more than {MOST_SAID} characters; refused"


class Readable(Protocol):
    def read(self, size: int, /) -> bytes: ...


class CannotUnpack(ValueError):
    """A packed file that breaks off, or is broken inside."""


class TooLarge(ValueError):
    """More than is read of anybody's file."""


class Said(list[str]):
    """The lines an import writes of its own, with the export's names in them: ``TooLarge`` when they are more than
    ``MOST_SAID``. With ``cut`` they end there with a word that they do, for a report that is only read. A copy of them,
    a pickled one too, is a plain list: nobody counts on."""

    def __init__(self, lines: Iterable[str] = (), *, cut: bool = False) -> None:
        super().__init__()
        self._left, self._cut = MOST_SAID, cut
        self.extend(lines)

    def __reduce__(self) -> tuple[type[list[str]], tuple[list[str]]]:
        return list, (list(self),)

    def take(self, text: str) -> str:
        """``text``, counted with the lines though it is none of them: a name written into an element."""
        self._left -= len(text)
        if self._left < 0:
            raise TooLarge(_TOO_OFTEN)
        return text

    def append(self, line: str) -> None:
        if not self._cut:
            super().append(self.take(line))
        elif self._left >= 0:
            self._left -= len(line)
            super().append(line if self._left >= 0 else "(The report is cut here: the rest is too long to read.)")

    def extend(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.append(line)
            if self._left < 0:
                return  # cut: the rest is not even made

    def __iadd__(self, lines: Iterable[str]) -> Self:  # type: ignore[override, misc]
        self.extend(lines)
        return self


class Nesting:
    """How much text may be put together while HTML becomes Markdown. Each element's text is put together again in the
    one round it, and a list or a quote sets in every line of what stands in it: a small page of lists in lists, three
    hundred deep, would be written out as more than a memory holds. People's pages come to some ten times their size."""

    def __init__(self) -> None:
        self._left = 256 * 1024 * 1024

    def page(self, html: str) -> None:
        """One more page is to be read."""
        self._left += 50 * len(html)

    def take(self, text: str) -> None:
        self._left -= len(text)
        if self._left < 0:
            raise TooLarge(
                "the export's pages hold elements in elements so deep that too much is written of them; refused"
            )


def not_too_often[T: Mapping[str, Any]](elements: T) -> T:
    """``elements``, when what they say again and again is no more than ``MOST_SAID``: each long text, and each long
    key, counted wherever it stands after the first. In memory it is one; in the files it is written out each time."""
    seen: set[int] = set()
    again = 0
    stack: list[Any] = list(elements.values())
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            if len(value) > _LONG:
                again += len(value) if id(value) in seen else 0
                seen.add(id(value))
        elif isinstance(value, dict):
            stack += value.keys()
            stack += value.values()
        elif isinstance(value, list | tuple):
            stack += value
        if again > MOST_SAID:
            raise TooLarge(_TOO_OFTEN)
    return elements


def read_up_to(fh: Readable, most: int) -> bytes:
    """The bytes left in ``fh``, and one more than ``most`` when it holds more than that."""
    pieces: list[bytes] = []
    left = most + 1
    while left > 0:
        piece = fh.read(min(_PIECE, left))
        if not piece:
            break
        pieces.append(piece)
        left -= len(piece)
    return b"".join(pieces)


def most_unpacked(size: int) -> int:
    """What a zip of ``size`` bytes may unpack to."""
    return max(MOST_UNPACKED, _TIMES_ITSELF * size)


class Unpacked:
    """What has come out of one zip, all its entries together, a zip inside it with its own entries too. Counted as it
    comes out, whatever size an entry says it has; an entry read again counts once."""

    def __init__(self, source: object, size: int) -> None:
        self.source = source
        self.most = most_unpacked(size)
        self._sizes: dict[int, int] = {}
        self._sum = 0

    def entry(self, zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> Entry:
        return Entry(self, zf, info)

    def read(self, entry: Entry, *, keep: bool = True) -> bytes:
        """The entry's bytes; nothing of them with ``keep`` off, when only their number is asked. ``TooLarge`` as soon
        as more has come out than may."""
        before = self._sizes.get(id(entry.info), 0)
        left = self.most - self._sum + before
        usual = entry.info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
        pieces: list[bytes] = []
        size = 0
        try:
            with entry.zf.open(entry.info) as fh:
                while piece := fh.read(_PIECE if usual else _SMALL_PIECE):
                    size += len(piece)
                    if size > left:
                        raise TooLarge(f"{self.source}: the export unpacks to more than {self.most} bytes; refused")
                    if keep:
                        pieces.append(piece)
        except _CANNOT as exc:
            why = f"{type(exc).__name__}: {exc}"
            raise CannotUnpack(f"{self.source}: cannot read {entry.info.filename!r} in the export ({why})") from None
        self._sizes[id(entry.info)] = size
        self._sum += size - before
        return b"".join(pieces)

    def room_for(self, entries: Iterable[Entry]) -> None:
        """``TooLarge`` when these entries would not fit in what may still come out, before any of them is used. What
        they say of themselves is asked first, since a zip's reader gives no more than that; where that is too much,
        each is unpacked and dropped to see what it holds."""
        new = [e for e in entries if id(e.info) not in self._sizes]
        if self._sum + sum(e.info.file_size for e in new) > self.most:
            for e in new:
                self.read(e, keep=False)


class Entry:
    """One entry of a zip, unpacked each time it is called for."""

    def __init__(self, unpacked: Unpacked, zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> None:
        self.unpacked, self.zf, self.info = unpacked, zf, info

    def __call__(self) -> bytes:
        return self.unpacked.read(self)
