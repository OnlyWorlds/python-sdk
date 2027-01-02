"""An element's own picture in ``media/`` (folder format, section 4): an ``image_url`` that is the path of a file in
the folder, and which file it names. The one place that reads such a value; the npm SDK's ``src/own-picture.ts`` reads
it the same. The path means something only beside its folder, so nothing sends it online (``wire_view``)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TypeGuard
from urllib.parse import unquote

__all__ = ["OwnPictures", "is_own_picture"]

_MEDIA = "media/"


def is_own_picture(value: object) -> TypeGuard[str]:
    """Is an ``image_url`` a path in the folder: it begins with ``media/``, exactly so. Every other value is an address,
    or whatever it was before. Says nothing of a file behind it."""
    return isinstance(value, str) and value.startswith(_MEDIA)


class OwnPictures:
    """Which of a folder's files an ``image_url`` names. ``paths`` are its files, from the folder, with ``/`` between
    the parts; only those under ``media/`` can be named."""

    def __init__(self, paths: Iterable[str]) -> None:
        self._files = frozenset(p for p in paths if p.startswith(_MEDIA))
        self._alike: dict[str, set[str]] | None = None

    def file_of(self, value: object) -> str | None:
        """The path of the file ``value`` names; None when it is no path in the folder, or one that names nothing. It is
        taken as written first, then percent-decoded, then both once more in NFC, where the file's own name is the
        answer. Two files that are only alike are nobody's to choose between."""
        if not is_own_picture(value):
            return None
        readings = [r for r in _readings(value) if not _leads_nowhere(r)]
        for reading in readings:
            if reading in self._files:
                return reading
        for reading in readings:
            found = self._in_nfc(reading)
            if len(found) == 1:
                return next(iter(found))
        return None

    def _in_nfc(self, reading: str) -> set[str]:
        from .worldfile import nfc  # worldfile imports this module

        if self._alike is None:
            self._alike = {}
            for path in self._files:
                self._alike.setdefault(nfc(path), set()).add(path)
        return self._alike.get(nfc(reading), set()) if self._alike else set()


def _readings(value: str) -> list[str]:
    """As written, and percent-decoded as UTF-8: a percent sign that begins no escape stays, and escapes that are not
    UTF-8 are no reading at all."""
    if "%" not in value:
        return [value]
    try:
        return [value, unquote(value, errors="strict")]
    except UnicodeDecodeError:
        return [value]


def _leads_nowhere(path: str) -> bool:
    return "\\" in path or any(part in ("", ".", "..") for part in path.split("/"))
