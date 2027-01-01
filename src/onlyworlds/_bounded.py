"""A file read up to a bound, in pieces: ``read(bound + 1)`` in one call sets the whole bound aside in memory first,
256 MB for a file of a few pages, which a phone's browser does not have to give."""

from __future__ import annotations

from typing import Protocol

_PIECE = 1024 * 1024


class Readable(Protocol):
    def read(self, size: int, /) -> bytes: ...


class CannotUnpack(ValueError):
    """A packed file that breaks off, or is broken inside."""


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
