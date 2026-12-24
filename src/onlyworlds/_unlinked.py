"""A folder's own files, listed, read and written through no link.

Between a look at a folder and the read of a file in it, either can be swapped for a link (a symbolic link,
a Windows junction or mount point), and a read by path then goes where it leads. So no path is trusted once
it was looked at: what counts is the file that was opened.

On Linux and macOS every part of the way down is opened inside the one before it, and a link is refused by
the open itself. On Windows the system is asked for the final path of the opened file, which must be its own
place in the folder. A drive that gives no final path (some network and memory drives) has each part of the
way looked at after the open, and the file opened there again must be the same file; what is left on such a
drive is a link put in, taken out, put in and taken out again between single steps of one file's reading.

The folder's own path may be a link or lie under one: it is resolved once, when the ``Tree`` is made.
"""

from __future__ import annotations

import errno
import os
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from types import TracebackType
from typing import Any, NamedTuple, Self

if sys.platform == "win32":
    import ctypes
    import msvcrt

#: How many times what was gone at its turn and is there again is read again, and how many times a reader
#: that met a link put in meanwhile starts again, before it fails.
TRIES = 5
#: What an open raises for a file or folder that is not there (any more).
_GONE = (FileNotFoundError, NotADirectoryError)


class Linked(OSError):
    """A link, something reached through one, or another folder, where the folder had its own."""

    def __init__(self, path: Path) -> None:
        super().__init__(
            errno.ELOOP, "a link, or something else, was put in its place while the folder was in use", str(path)
        )


class Entry(NamedTuple):
    """One name in a folder. A link is neither read nor entered: ``folder`` says what it leads to."""

    name: str
    link: bool
    folder: bool
    file: bool


def _entry(e: os.DirEntry[str]) -> Entry:
    link = e.is_symlink() or e.is_junction()
    try:
        folder = e.is_dir()
    except OSError:  # a link that leads nowhere, or in a circle
        folder = False
    return Entry(e.name, link, folder, not link and e.is_file())


def _parts(rel: str) -> list[str]:
    return rel.split("/") if rel else []


if sys.platform == "win32":

    def _kernel32() -> Any:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateFileW.restype = ctypes.c_void_p
        k.CreateFileW.argtypes = [ctypes.c_wchar_p, *[ctypes.c_uint32] * 2, ctypes.c_void_p]
        k.CreateFileW.argtypes += [*[ctypes.c_uint32] * 2, ctypes.c_void_p]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.GetFinalPathNameByHandleW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, *[ctypes.c_uint32] * 2]
        return k

    _k = _kernel32()
    _QUICK = 0x2 | 0x8

    def _final_path(handle: int, how: int = 0) -> str | None:
        """The system's own path of an open file or folder (``\\\\?\\C:\\...``), None on a drive that gives none.
        ``how`` as ``_QUICK`` asks for it by the volume's own name and as it was opened, a fifth of the time."""
        size = 1024
        while True:
            buf = ctypes.create_unicode_buffer(size)
            n = int(_k.GetFinalPathNameByHandleW(handle, buf, size, how))
            if n < size:
                return buf.value if n else None
            size = n + 1

    @contextmanager
    def _held(path: str) -> Iterator[int]:
        """The folder at ``path``, open so that nobody renames or removes it meanwhile: what is at the path is
        what was opened. Where another program has it open to do just that, open without that promise."""
        handle = None
        for share in (0x3, 0x7):  # read and write; and delete
            handle = _k.CreateFileW(path, 0x1, share, None, 3, 0x02000000, None)  # list; existing; a folder too
            if handle != ctypes.c_void_p(-1).value:
                break
            why = ctypes.get_last_error()
            if why != 32 or share == 0x7:  # a sharing violation
                raise ctypes.WinError(why)
        assert handle is not None
        try:
            yield handle
        finally:
            _k.CloseHandle(handle)


class Tree:
    """The folder at ``root``. Every ``rel`` below is a path inside it, ``/`` between its parts, ``""`` the folder
    itself; errors name the path as the caller's ``root`` spells it. Use it in a ``with``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        if sys.platform == "win32":
            with _held(str(root)) as handle:
                final = _final_path(handle)
            self.place = final or str(root.resolve())
            #: ``place`` as the final paths of its files begin, None on a drive that gives none
            self._base = None
            if final is not None:
                with _held(final) as handle:  # as its files will be opened, so the two are spelled alike
                    if _final_path(handle) != final:
                        raise Linked(root)
                    self._base = _final_path(handle, _QUICK)
            self._id = os.stat(self.place)
        else:
            self._fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                self.place = str(root.resolve())
                self._id = os.stat(self.place)
            except BaseException:
                self.close()
                raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None:
        self.close()

    def close(self) -> None:
        if sys.platform != "win32":
            os.close(self._fd)

    # --- what a reader and a writer ask

    def entries(self, rel: str) -> list[Entry] | None:
        """The names in a folder, or None when it is gone. ``Linked`` when it is reached through a link."""
        return self._settled(self._list, rel)

    def read(self, rel: str) -> bytes | None:
        """A file's bytes, or None when it is gone. ``Linked`` when it is reached through a link."""
        return self._settled(self._read, rel)

    def read_all(self, rels: Iterable[str]) -> dict[str, bytes]:
        """The bytes of many files. One that is gone at its turn is left out, as if its folder had been listed a
        moment later; one that is there again when the others were read (a save that removes a file and writes
        it anew, the whole folder renamed away and back) was not deleted, and it alone is read again."""
        wanted = list(rels)
        out: dict[str, bytes] = {}
        rest = wanted
        for _ in range(TRIES):
            for rel in rest:
                try:
                    out[rel] = self._read(rel)
                except _GONE:
                    continue
            rest = [rel for rel in wanted if rel not in out and self._there(rel)]
            if not rest:
                return out
        raise FileNotFoundError(errno.ENOENT, "gone and there again each time it was read", str(self._shown(rest[0])))

    def write(self, rel: str, data: bytes) -> None:
        """Write a new file, and the folders it needs. ``Linked`` when it would land anywhere else, before any of
        ``data`` is written."""
        with self._named(rel):
            if sys.platform == "win32":
                os.makedirs(os.path.dirname(os.path.join(self.place, *_parts(rel))), exist_ok=True)
            with open(self._open(rel, os.O_WRONLY | os.O_CREAT | os.O_EXCL), "wb") as fh:
                fh.write(data)

    # --- how

    def _shown(self, rel: str) -> Path:
        return self.root.joinpath(*_parts(rel))

    @contextmanager
    def _named(self, rel: str) -> Iterator[None]:
        """An error in here names the path as the caller spelled it, never ``place`` or a bare file name."""
        try:
            yield
        except OSError as exc:
            exc.filename = str(self._shown(rel))
            raise

    def _settled[T](self, act: Callable[[str], T], rel: str) -> T | None:
        for n in range(1, TRIES + 1):
            try:
                return act(rel)
            except _GONE:
                if not self._there(rel):
                    return None
                if n == TRIES:
                    raise
        raise AssertionError("not reached")

    def _there(self, rel: str) -> bool:
        """Whether a file that was gone is there. The folder itself is looked at on both sides of it: renamed
        away it takes its files with it, and that is an error, never a file less."""
        self._in_place()
        there = os.path.lexists(os.path.join(self.place, *_parts(rel)))
        self._in_place()
        return there

    def _in_place(self) -> None:
        with self._named(""):
            if not os.path.samestat(os.stat(self.place), self._id):
                raise Linked(self.root)

    def _read(self, rel: str) -> bytes:
        with self._named(rel), open(self._open(rel, os.O_RDONLY), "rb") as fh:
            return fh.read()

    if sys.platform == "win32":

        def _list(self, rel: str) -> list[Entry]:
            path = os.path.join(self.place, *_parts(rel))
            with self._named(rel), _held(path) as handle:
                sure = self._own(handle, rel)
                with os.scandir(path) as names:
                    found = [_entry(e) for e in names]
                if not sure:
                    self._look(rel)
                return found

        def _own(self, handle: int, rel: str) -> bool:
            """True when the open file or folder is the one at its own place, letters' case aside, False on a drive
            that cannot say. ``Linked`` when it is another."""
            final = _final_path(handle, _QUICK) if self._base else None
            if self._base is None or final is None:
                self._look(rel)
                return False
            if os.path.normcase(final) != os.path.normcase(os.path.join(self._base, *_parts(rel))):
                raise Linked(self._shown(rel))
            return True

        def _look(self, rel: str) -> None:
            """``Linked`` when a part of the way down is a link now, or the folder itself is another."""
            self._in_place()
            path = self.place
            for part in _parts(rel):
                path = os.path.join(path, part)
                if os.path.islink(path) or os.path.isjunction(path):
                    raise Linked(self._shown(rel))

        def _open(self, rel: str, flags: int) -> int:
            path = os.path.join(self.place, *_parts(rel))
            fd = os.open(path, flags | os.O_BINARY | os.O_NOINHERIT)
            landed = None
            try:
                if not self._own(msvcrt.get_osfhandle(fd), rel):
                    # Two numbers of open files are compared, never one of an open file with one of a path: some
                    # drives give those differently. Nobody removes a file that is open here, so a save cannot
                    # come between the two.
                    again = os.open(path, os.O_RDONLY | os.O_NOINHERIT)
                    try:
                        same = os.path.samestat(os.fstat(fd), os.fstat(again))
                    finally:
                        os.close(again)
                    self._look(rel)
                    if not same:
                        raise Linked(self._shown(rel))
            except BaseException:
                if flags & os.O_CREAT:
                    landed = _final_path(msvcrt.get_osfhandle(fd))
                os.close(fd)
                if landed is not None:
                    os.unlink(landed)  # the empty file this call made, wherever it is
                raise
            return fd

    else:

        def _list(self, rel: str) -> list[Entry]:
            with self._named(rel):
                fd = self._open(rel, os.O_RDONLY)
                try:
                    with os.scandir(fd) as names:
                        return [_entry(e) for e in names]
                finally:
                    os.close(fd)

        def _open(self, rel: str, flags: int) -> int:
            at = self._fd
            parts = _parts(rel) or ["."]
            try:
                for n, part in enumerate(parts, 1):
                    last = n == len(parts)
                    if flags & os.O_CREAT and not last:
                        with suppress(FileExistsError):
                            os.mkdir(part, dir_fd=at)
                    # O_NONBLOCK: a pipe put in a file's place answers empty, and never waits for a writer
                    how = (flags if last else os.O_RDONLY) | os.O_NOFOLLOW | os.O_NONBLOCK
                    into = os.open(part, how, 0o666, dir_fd=at)
                    if at != self._fd:
                        os.close(at)
                    at = into
            except BaseException as exc:
                if at != self._fd:
                    os.close(at)
                if isinstance(exc, OSError) and exc.errno in (errno.ELOOP, errno.EMLINK):
                    raise Linked(self._shown(rel)) from None
                raise
            return at
