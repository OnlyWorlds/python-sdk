"""How far a long write has come, for whoever watches (``bring``'s ``on_progress``); nobody watching costs nothing."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

#: (what is being done, how many are done, how many there are)
Watcher = Callable[[str, int, int], None]

_watcher: ContextVar[Watcher | None] = ContextVar("onlyworlds_watcher", default=None)


@contextmanager
def watching(watcher: Watcher | None) -> Iterator[None]:
    token = _watcher.set(watcher)
    try:
        yield
    finally:
        _watcher.reset(token)


def tick(what: str, done: int, of: int) -> None:
    """Said at every 25th and at the last. ``what``: ``open`` (an export's pages), ``convert``, ``name`` (its
    files), ``write``, ``check`` (a folder read back), ``plan`` and ``pack`` (its archive), ``tell`` (what
    ``bring`` says of it)."""
    if done % 25 == 0 or done == of:
        watcher = _watcher.get()
        if watcher is not None:
            watcher(what, done, of)
