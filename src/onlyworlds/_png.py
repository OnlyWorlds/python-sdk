"""A PNG's picture and nothing else of it: written anew from its chunks by a list of what may stay.

Apps put whole texts into a PNG beside the picture: a character card, the words a picture was made from, a camera's
notes. Whoever passes the picture on passes those on too. So what stays is listed here, and everything that is not on
the list goes: every text chunk, EXIF, the time, a chunk nobody knows, and what lies behind the end.

What stays is looked at as well, since a chunk with a good name can hold anything: each has the length the standard
gives it, each stands once, a colour profile is one and loses its own name, and the pixels unpack to exactly the
picture's size, with nothing behind them. The pixels' own chunks are the file's, byte for byte."""

from __future__ import annotations

import struct
import zlib
from collections import Counter
from collections.abc import Iterator

from ._bounded import TooLarge

__all__ = ["NoPicture", "only_the_picture", "walk"]

SIGNATURE = b"\x89PNG\r\n\x1a\n"
#: How many bytes of pixels are unpacked to see that they are whole, the frames of an animated one together.
MOST_PIXELS = 512 * 1024 * 1024
_PIECE, _OUT = 64 * 1024, 1024 * 1024
#: The largest colour profile looked at, unpacked.
_PROFILE = 16 * 1024 * 1024

#: What a colour or a size is said with, and how long each of them is.
_SAYS = {b"sRGB": 1, b"gAMA": 4, b"cHRM": 32, b"cICP": 4, b"mDCV": 24, b"cLLI": 8, b"pHYs": 9}
#: The colour types -> how many values a pixel has, and how many bits each may have.
_KINDS = {0: (1, (1, 2, 4, 8, 16)), 2: (3, (8, 16)), 3: (1, (1, 2, 4, 8)), 4: (2, (8, 16)), 6: (4, (8, 16))}
#: Where each pass of an interlaced picture begins, and how far its steps are: across, down.
_PASSES = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


class NoPicture(ValueError):
    """There is no whole picture in it; the message says what is wrong."""


def walk(data: bytes, most: int) -> Iterator[tuple[bytes, int, int]]:
    """A PNG's chunks in order, its end the last: the name, and where what it holds begins and ends. A file cut short
    ends the walk where it breaks off. ``TooLarge`` past ``most`` chunks."""
    at, size = len(SIGNATURE), len(data)
    for _ in range(most):
        start = at + 8
        end = start + int.from_bytes(data[at : at + 4], "big")
        if start > size or end + 4 > size:
            return
        what = data[at + 4 : start]
        yield what, start, end
        if what == b"IEND":
            return
        at = end + 4
    raise TooLarge(f"a PNG of more than {most} chunks; refused")


def only_the_picture(data: bytes, most: int) -> tuple[bytes, dict[str, int]]:
    """The picture in ``data`` as a PNG of its own, and the chunks that are no part of it: each name, and how many.
    ``NoPicture`` when it is broken or cut short, or holds more than a picture where its pixels are."""
    left: Counter[str] = Counter()
    picture = _Picture(memoryview(data))
    for what, start, end in walk(data, most):
        if not picture.takes(what, start, end):
            left[what.decode("latin-1") if what.isalpha() else "?"] += 1
        if what == b"IEND" and end + 4 < len(data):
            left["behind its end"] += 1
    return picture.written(), dict(sorted(left.items()))


class _Picture:
    def __init__(self, data: memoryview) -> None:
        self._data = data
        self._out: list[bytes | memoryview] = [SIGNATURE]
        self._seen: set[bytes] = set()
        self._left = MOST_PIXELS
        self._palette = 0
        #: the pixels being read: the picture's, then each frame's
        self._pixels: _Pixels | None = None
        #: how many frames it says it has, those begun, and the number the next chunk of theirs must have
        self._frames, self._begun, self._next = 0, 0, 0
        self._ended = False

    def takes(self, what: bytes, start: int, end: int) -> bool:
        """Is this chunk a part of the picture. ``NoPicture`` when it is one and broken."""
        size, held = end - start, self._data[start:end]
        if not self._seen and what != b"IHDR":
            raise NoPicture("its first chunk is not a picture's")
        if what == b"IHDR":
            self._header(held)
        elif what == b"IDAT":
            if self._kind == 3 and not self._palette:
                raise NoPicture("it has no palette")
            if self._pixels is not self._first:
                raise NoPicture("its pixels stand behind a frame")
            self._seen.add(what)
            self._first.feed(held)
        elif what == b"IEND":
            self._ended = True
        elif what in (b"fcTL", b"fdAT") and self._frames:
            self._frame(what, held)
        elif what in self._seen or b"IDAT" in self._seen:
            return False  # said before, or too late to count
        elif what == b"acTL":
            self._frames = int.from_bytes(held[:4], "big") if size == 8 else 0
            if not self._frames:
                return False
        elif what == b"PLTE" and self._kind == 3:
            if size % 3 or not 0 < size <= 3 << self._bits:
                raise NoPicture("its palette is broken")
            self._palette = size // 3
        elif what == b"tRNS":
            if not (size == {0: 2, 2: 6}.get(self._kind) or (self._kind == 3 and 0 < size <= self._palette)):
                return False
        elif what == b"iCCP":
            profile = _profile(held)
            if profile is None:
                return False
            self._seen.add(what)
            self._out.append(_chunk(what, profile))
            return True
        elif _SAYS.get(what) != size:
            return False
        if zlib.crc32(self._data[start - 4 : end]) != int.from_bytes(self._data[end : end + 4], "big"):
            raise NoPicture(f"its {what.decode('latin-1')} chunk is damaged")
        self._seen.add(what)
        self._out.append(self._data[start - 8 : end + 4])
        return True

    def _header(self, held: memoryview) -> None:
        if self._seen or len(held) != 13:
            raise NoPicture("its head is broken")
        self._size = (width, height) = struct.unpack(">II", held[:8])
        self._bits, self._kind, packed, filtered, self._laced = held[8:]
        values, may = _KINDS.get(self._kind, (0, ()))
        if not (0 < width < 2**31 and 0 < height < 2**31) or self._bits not in may or packed or filtered:
            raise NoPicture("its head is broken")
        if self._laced > 1:
            raise NoPicture("its head is broken")
        self._bits_a_pixel = values * self._bits
        self._first = self._pixels = self._room_for(width, height)

    def _room_for(self, width: int, height: int) -> _Pixels:
        passes = []
        for x, y, across, down in _PASSES if self._laced else ((0, 0, 1, 1),):
            columns, rows = -(-(width - x) // across), -(-(height - y) // down)
            if columns > 0 and rows > 0:
                passes.append((1 + (columns * self._bits_a_pixel + 7) // 8, rows))
        self._left -= sum(row * rows for row, rows in passes)
        if self._left < 0:
            raise NoPicture(f"its pixels are more than {MOST_PIXELS} bytes")
        return _Pixels(passes)

    def _frame(self, what: bytes, held: memoryview) -> None:
        """A frame's head, or a piece of its pixels. The first one may be the picture itself."""
        if int.from_bytes(held[:4], "big") != self._next or len(held) < 4:
            raise NoPicture("its frames are out of order")
        self._next += 1
        drawn = b"IDAT" in self._seen
        if what == b"fdAT":
            if not drawn or self._pixels is None or self._pixels is self._first:
                raise NoPicture("its frames are out of order")
            self._pixels.feed(held[4:])
            return
        if len(held) != 26:
            raise NoPicture("the head of a frame is broken")
        width, height, x, y = struct.unpack(">IIII", held[4:20])
        fits = width > 0 and x + width <= self._size[0] and height > 0 and y + height <= self._size[1]
        whole = (width, height, x, y) == (*self._size, 0, 0)
        if not fits or held[24] > 2 or held[25] > 1 or (not drawn and (self._begun or not whole)):
            raise NoPicture("the head of a frame is broken")
        self._begun += 1
        if drawn:
            self._end_of_pixels()
            self._pixels = self._room_for(width, height)

    def _end_of_pixels(self) -> None:
        if self._pixels is not None:
            self._pixels.end()

    def written(self) -> bytes:
        if not self._ended:
            raise NoPicture("it is cut short")
        self._end_of_pixels()
        if self._begun != self._frames:
            raise NoPicture("it has not the frames it says")
        return b"".join(self._out)


class _Pixels:
    """Packed pixels, unpacked in pieces and dropped: as many as the rows need, each row begun as one may be."""

    def __init__(self, passes: list[tuple[int, int]]) -> None:
        #: what is still to come: how long a row is, and how many bytes all of them
        self._passes = [(row, row * rows) for row, rows in reversed(passes)]
        self._at = 0  # in the pass
        self._unpack = zlib.decompressobj()

    def feed(self, packed: memoryview) -> None:
        for n in range(0, len(packed), _PIECE):
            piece: bytes | memoryview = packed[n : n + _PIECE]
            if self._unpack.eof:
                raise NoPicture("something stands behind its pixels")
            out = b""
            while len(piece) or len(out) == _OUT:
                try:
                    out = self._unpack.decompress(piece, _OUT)
                except zlib.error:
                    raise NoPicture("its pixels are damaged") from None
                self._rows(out)
                piece = self._unpack.unconsumed_tail
            if self._unpack.unused_data:
                raise NoPicture("something stands behind its pixels")

    def _rows(self, out: bytes) -> None:
        at = 0
        while at < len(out):
            if not self._passes:
                raise NoPicture("something stands behind its pixels")
            row, size = self._passes[-1]
            here = min(size - self._at, len(out) - at)
            if max(out[at + -self._at % row : at + here : row], default=0) > 4:
                raise NoPicture("its pixels are damaged")
            at += here
            self._at += here
            if self._at == size:
                self._passes.pop()
                self._at = 0

    def end(self) -> None:
        if self._passes or not self._unpack.eof:
            raise NoPicture("its pixels are cut short")


def _profile(held: memoryview) -> bytes | None:
    """A colour profile without the name somebody gave it; None when it is none."""
    name, zero, rest = bytes(held).partition(b"\0")
    if not zero or len(name) > 79 or rest[:1] != b"\0":
        return None
    unpack = zlib.decompressobj()
    try:
        profile = unpack.decompress(rest[1:], _PROFILE)
    except zlib.error:
        return None
    if not unpack.eof or unpack.unused_data or profile[36:40] != b"acsp":
        return None
    if int.from_bytes(profile[:4], "big") != len(profile):
        return None
    return b"ICC profile\0" + rest


def _chunk(what: bytes, held: bytes) -> bytes:
    return len(held).to_bytes(4, "big") + what + held + zlib.crc32(what + held).to_bytes(4, "big")
