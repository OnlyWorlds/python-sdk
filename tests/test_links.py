"""A world folder is read, packed and written through no link, one put in at the worst moment included.

Links are junctions on Windows, which need no rights, and symbolic links elsewhere. Each swap is placed at an
exact moment by a patched open, never by a wait. A pathlib read (``io.open``) is watched too, so the same swap
falls at the same moment in a reader that opens files by their path."""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import _unlinked, read_folder, write_folder
from onlyworlds.doctor import doctor_folder
from onlyworlds.doctor import main as doctor_main
from onlyworlds.folder import Folder, _read_tree
from onlyworlds.okf import FolderError, build_bundle, write_bundle
from onlyworlds.pack import pack_folder
from onlyworlds.push import push
from onlyworlds.worldfile import WorldFile, WorldFileError, world_file_bytes, write_world_file

WINDOWS = sys.platform == "win32"
OUTSIDE = "Text From Outside The World"
on_windows = pytest.mark.skipif(not WINDOWS, reason="a drive without final paths is Windows' own case")


def link_dir(target: Path, at: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(at))
    else:
        os.symlink(target, at)


def link_file(target: Path, at: Path) -> None:
    try:
        os.symlink(target, at)
    except OSError as exc:  # Windows, without the right to make one
        pytest.skip(f"this account may not make a file link: {exc}")


def unlink_dir(at: Path) -> None:
    if WINDOWS:
        os.rmdir(at)
    else:
        os.unlink(at)


def put(path: Path, body: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(body).encode())


class World:
    """A world of three Characters and a Location, and beside it the same files saying something else."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.root = base / "world"
        self.chars = self.root / "elements" / "character"
        self.outside = base / "outside"
        self.moved = base / "moved"
        put(self.root / "world.json", {"id": "w", "name": "W"})
        put(self.root / "elements" / "location" / "l.json", {"id": "l", "name": "L"})
        put(self.outside / "world.json", {"id": "w", "name": OUTSIDE})
        for i in "abc":
            put(self.chars / f"{i}.json", {"id": i, "name": i.upper()})
            put(self.outside / f"{i}.json", {"id": i, "name": OUTSIDE})

    def swap_in(self, at: Path | None = None) -> None:
        (at or self.chars).rename(self.moved)
        link_dir(self.outside, at or self.chars)

    def swap_out(self, at: Path | None = None) -> None:
        unlink_dir(at or self.chars)
        self.moved.rename(at or self.chars)


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def names(folder: Folder) -> dict[str, str]:
    return {eid: el.body["name"] for eid, el in folder.all_elements().items()}


def links(folder: Folder) -> list[str]:
    return [s.path.relative_to(folder.root).as_posix() for s in folder.skipped if s.reason.startswith("a link:")]


WHOLE = {"a": "A", "b": "B", "c": "C", "l": "L"}
Act = Callable[[], object]


def nothing() -> None:
    pass


def at_open(
    monkeypatch: pytest.MonkeyPatch,
    before: Act,
    after: Act = nothing,
    *,
    file: str = "a.json",
    way: bool = True,
    once: bool = True,
) -> None:
    """``before`` runs when ``file`` is about to be opened, ``after`` when that open has ended. Where the way down
    is opened part by part, that moment is when the type folder is opened again after its listing (``way=False``:
    only the file itself)."""
    seen: list[str] = []
    state = {"done": False, "busy": False}

    def due(name: str) -> bool:
        listed = name in seen
        seen.append(name)
        if state["busy"] or (once and state["done"]):
            return False
        return name == file or (way and name == "character" and listed)

    def watched(real: Callable[..., Any]) -> Callable[..., Any]:
        def opened(path: Any, *args: Any, **kwargs: Any) -> Any:
            if state["busy"] or not isinstance(path, (str, os.PathLike)) or not due(os.path.basename(os.fspath(path))):
                return real(path, *args, **kwargs)
            state["busy"], state["done"] = True, True
            try:
                before()
                try:
                    return real(path, *args, **kwargs)
                finally:
                    after()
            finally:
                state["busy"] = False

        return opened

    monkeypatch.setattr(os, "open", watched(os.open))
    monkeypatch.setattr(io, "open", watched(io.open))


# --- a link that stands there


def test_a_type_folder_that_is_a_link_is_named_and_not_followed(w: World) -> None:
    w.swap_in()
    folder = read_folder(w.root)
    assert names(folder) == {"l": "L"}
    assert links(folder) == ["elements/character"]


def test_elements_that_is_a_link_is_named_and_not_followed(w: World) -> None:
    link_dir(w.outside, w.outside / "character")  # so the link leads to Characters
    w.swap_in(w.root / "elements")
    folder = read_folder(w.root)
    assert folder.world is not None and names(folder) == {}
    assert links(folder) == ["elements"]


def test_spatial_and_its_type_folder_that_are_links_are_named_and_not_followed(w: World) -> None:
    put(w.base / "s" / "pin" / "p.json", {"id": "p", "name": OUTSIDE})
    link_dir(w.base / "s", w.root / "spatial")
    folder = read_folder(w.root)
    assert names(folder) == WHOLE and links(folder) == ["spatial"]
    assert links(read_folder(w.root, legacy=False)) == []  # not asked for, not looked at
    unlink_dir(w.root / "spatial")
    (w.root / "spatial").mkdir()
    link_dir(w.base / "s" / "pin", w.root / "spatial" / "pin")
    folder = read_folder(w.root)
    assert names(folder) == WHOLE and links(folder) == ["spatial/pin"]


def test_a_link_to_a_folder_where_a_file_would_be_is_named(w: World) -> None:
    (w.root / "world.json").unlink()
    link_dir(w.outside, w.root / "world.json")
    link_dir(w.outside, w.chars / "d.json")
    folder = read_folder(w.root)
    assert folder.world is None and names(folder) == WHOLE
    assert links(folder) == ["world.json", "elements/character/d.json"]


def test_a_link_to_a_file_is_named_and_not_followed(w: World) -> None:
    (w.root / "world.json").unlink()
    (w.chars / "a.json").unlink()
    link_file(w.outside / "world.json", w.root / "world.json")
    link_file(w.outside / "a.json", w.chars / "a.json")
    folder = read_folder(w.root)
    assert folder.world is None and names(folder) == {"b": "B", "c": "C", "l": "L"}
    assert links(folder) == ["world.json", "elements/character/a.json"]


def test_a_link_that_leads_nowhere_is_named(w: World) -> None:
    w.swap_in()
    shutil.rmtree(w.outside)
    assert links(read_folder(w.root)) == ["elements/character"]


def test_a_world_reached_through_a_link_reads(w: World) -> None:
    link_dir(w.root, w.base / "to-world")
    link_dir(w.base, w.base.parent / f"{w.base.name}-up")
    try:
        for root in (w.base / "to-world", w.base.parent / f"{w.base.name}-up" / "world"):
            folder = read_folder(root)
            assert folder.root == root and names(folder) == WHOLE and folder.skipped == []
            assert folder.elements["a"].path == root / "elements" / "character" / "a.json"
            assert world_file_bytes(root) == world_file_bytes(w.root)
    finally:
        unlink_dir(w.base.parent / f"{w.base.name}-up")


# --- a link put in while the folder is read


def test_a_type_folder_swapped_after_its_listing_is_not_read_through(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    at_open(monkeypatch, w.swap_in)
    folder = read_folder(w.root)
    assert names(folder) == {"l": "L"}
    assert links(folder) == ["elements/character"]


def test_a_type_folder_swapped_in_and_out_is_read_as_it_is(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    at_open(monkeypatch, w.swap_in, w.swap_out)
    folder = read_folder(w.root)
    assert names(folder) == WHOLE and folder.skipped == []


def test_elements_swapped_after_its_listing_is_not_read_through(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    elements = w.root / "elements"
    other = w.base / "other"
    shutil.copytree(w.outside, other / "character")
    w.outside = other
    at_open(monkeypatch, lambda: w.swap_in(elements))
    folder = read_folder(w.root)
    # Where the way down is opened part by part, `elements` was open already and its files are its own.
    assert OUTSIDE not in names(folder).values()
    assert links(folder) == ["elements"] or names(folder) == WHOLE


def test_a_link_put_in_at_every_start_ends_in_an_error_that_names_the_path(
    w: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    at_open(monkeypatch, w.swap_in, w.swap_out, once=False)
    with pytest.raises(OSError, match="a link") as info:
        read_folder(w.root)
    assert Path(info.value.filename).is_relative_to(w.chars)


@pytest.mark.parametrize("back", [False, True])
def test_a_type_folder_swapped_before_its_listing(w: World, monkeypatch: pytest.MonkeyPatch, back: bool) -> None:
    (w.outside / "b.json").unlink()  # a listing of it would miss one, and name none that is not in the world
    (w.outside / "world.json").unlink()
    real = _unlinked.Tree.entries
    todo = [w.swap_in]

    def entries(tree: _unlinked.Tree, rel: str) -> list[_unlinked.Entry] | None:
        swapped = rel == "elements/character" and bool(todo)
        if swapped:
            todo.pop()()
        try:
            return real(tree, rel)
        finally:
            if swapped and back:
                w.swap_out()

    monkeypatch.setattr(_unlinked.Tree, "entries", entries)
    folder = read_folder(w.root)
    assert names(folder) == (WHOLE if back else {"l": "L"})
    assert links(folder) == ([] if back else ["elements/character"])


def test_a_folder_is_not_swapped_under_its_listing(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows the folder is held while it is listed, elsewhere the open folder is what is listed."""
    (w.outside / "b.json").unlink()
    real = os.scandir
    tried: list[bool] = []

    def scandir(path: Any = ".") -> Any:
        shown = path if isinstance(path, str) else os.readlink(f"/proc/self/fd/{path}") if path_known else "?"
        if tried or os.path.basename(shown) != "character":
            return real(path)
        try:
            w.swap_in()
            tried.append(True)
        except PermissionError:
            tried.append(False)
        try:
            return real(path)
        finally:
            if tried[0]:
                w.swap_out()

    path_known = WINDOWS or os.path.isdir("/proc/self/fd")
    if not path_known:
        pytest.skip("this system does not say which folder an open one is")
    monkeypatch.setattr(os, "scandir", scandir)
    folder = read_folder(w.root)
    assert tried == [not WINDOWS]
    assert names(folder) == WHOLE and folder.skipped == []


# --- other programs at work in the folder: no link, and no error


def gone(folder: Folder) -> list[str]:
    return [p.relative_to(folder.root).as_posix() for p in folder.gone]


def test_a_file_deleted_meanwhile_is_left_out(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    at_open(monkeypatch, (w.chars / "b.json").unlink)
    folder = read_folder(w.root)
    assert names(folder) == {"a": "A", "c": "C", "l": "L"} and folder.skipped == []
    assert gone(folder) == ["elements/character/b.json"]


def test_a_folder_that_stands_still_has_nothing_gone(w: World) -> None:
    (w.chars / ".b.json").write_bytes(b"{}")
    (w.chars / "D.JSON").write_bytes(b"{}")
    assert gone(read_folder(w.root)) == []
    assert gone(read_folder(w.base / "no-such-folder")) == []


def test_a_world_file_deleted_meanwhile_is_said(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    at_turn(monkeypatch, "world.json", (w.root / "world.json").unlink)
    folder = read_folder(w.root)
    assert folder.world is None and names(folder) == WHOLE and folder.skipped == []
    assert gone(folder) == ["world.json"]


@pytest.mark.parametrize("back", [False, True])
def test_a_type_folder_gone_before_its_own_listing_is_said(
    w: World, monkeypatch: pytest.MonkeyPatch, back: bool
) -> None:
    """Nothing in it was listed yet, so the folder itself is what went away. One that is back when the folder is
    listed again (since another file was gone too) is read as ever."""
    away = w.root / "elements" / "location"
    real = _unlinked.Tree.entries
    state = {"met": False}

    def entries(tree: _unlinked.Tree, rel: str) -> list[_unlinked.Entry] | None:
        if rel == "elements/location" and not state["met"]:
            state["met"] = True
            away.rename(w.moved)
            try:
                return real(tree, rel)
            finally:
                if back:
                    w.moved.rename(away)
                    (w.chars / "b.json").unlink()
        return real(tree, rel)

    monkeypatch.setattr(_unlinked.Tree, "entries", entries)
    folder = read_folder(w.root)
    if back:
        assert names(folder) == {"a": "A", "c": "C", "l": "L"} and gone(folder) == ["elements/character/b.json"]
    else:
        assert names(folder) == {"a": "A", "b": "B", "c": "C"} and gone(folder) == ["elements/location"]


def test_the_files_of_a_folder_whose_place_a_link_took_are_gone(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    at_open(monkeypatch, w.swap_in)
    folder = read_folder(w.root)
    assert links(folder) == ["elements/character"]
    assert gone(folder) == [f"elements/character/{i}.json" for i in "abc"]


def test_a_type_folder_deleted_meanwhile_is_left_out(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    at_open(monkeypatch, lambda: shutil.rmtree(w.root / "elements" / "location"))
    folder = read_folder(w.root)
    assert names(folder) == {"a": "A", "b": "B", "c": "C"} and gone(folder) == ["elements/location/l.json"]


def test_a_file_removed_and_written_anew_meanwhile_is_read(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    b = w.chars / "b.json"

    def anew() -> None:
        put(b, {"id": "b", "name": "B again"})

    # `b` is away at its turn, and there again after it
    at_open(monkeypatch, b.unlink, anew, file="b.json", way=False)
    folder = read_folder(w.root)
    assert names(folder) == {**WHOLE, "b": "B again"} and folder.skipped == [] and gone(folder) == []


def at_turn(monkeypatch: pytest.MonkeyPatch, file: str, act: Act) -> list[str]:
    """``act`` runs once, when ``file`` is about to be read. Returns the paths read, as they are read."""
    real = _unlinked.Tree._read
    reads: list[str] = []

    def read(tree: _unlinked.Tree, rel: str) -> bytes:
        first = rel.endswith(file) and rel not in reads
        reads.append(rel)
        if first:
            act()
        return real(tree, rel)

    monkeypatch.setattr(_unlinked.Tree, "_read", read)
    return reads


def files(folder: Folder) -> list[str]:
    return [el.path.name for el in folder.elements.values()]


def test_a_file_renamed_at_its_turn_is_read_under_its_new_name(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    reads = at_turn(monkeypatch, "b.json", lambda: (w.chars / "b.json").rename(w.chars / "bo.json"))
    folder = read_folder(w.root)
    assert names(folder) == WHOLE and files(folder) == ["a.json", "bo.json", "c.json", "l.json"]
    assert folder.duplicates == [] and folder.skipped == [] and gone(folder) == ["elements/character/b.json"]
    assert sorted(reads) == sorted({*reads})  # nothing is read twice


def test_a_file_read_already_and_then_renamed_is_there_once(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def rename() -> None:
        (w.chars / "a.json").rename(w.chars / "ada.json")
        (w.chars / "b.json").unlink()

    at_turn(monkeypatch, "b.json", rename)
    folder = read_folder(w.root)
    assert names(folder) == {"a": "A", "c": "C", "l": "L"} and files(folder) == ["ada.json", "c.json", "l.json"]
    assert folder.duplicates == [] and folder.skipped == []
    assert gone(folder) == ["elements/character/a.json", "elements/character/b.json"]


def test_only_the_files_that_were_gone_are_read_again(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    b = w.chars / "b.json"
    body = b.read_bytes()
    real = _unlinked.Tree._read
    reads: list[str] = []

    def read(tree: _unlinked.Tree, rel: str) -> bytes:
        reads.append(rel)
        if rel.endswith("b.json") and reads.count(rel) <= 4:
            b.unlink()
            try:
                return real(tree, rel)
            finally:
                b.write_bytes(body)
        return real(tree, rel)

    monkeypatch.setattr(_unlinked.Tree, "_read", read)
    assert names(read_folder(w.root)) == WHOLE
    assert reads.count("elements/character/b.json") == 5 and len(reads) == 5 + 4


def test_a_file_gone_and_there_again_each_time_is_an_error(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def read(tree: _unlinked.Tree, rel: str) -> bytes:
        if rel.endswith("b.json"):
            raise FileNotFoundError(rel)
        return b'{"id": "x"}'

    monkeypatch.setattr(_unlinked.Tree, "_read", read)
    with pytest.raises(FileNotFoundError, match="gone each time") as info:
        read_folder(w.root)
    assert Path(info.value.filename) == w.chars / "b.json"


def test_the_world_folder_renamed_away_and_back_is_read_whole(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    at_open(monkeypatch, lambda: w.root.rename(w.moved), lambda: w.moved.rename(w.root))
    folder = read_folder(w.root)
    assert names(folder) == WHOLE and folder.world is not None


@pytest.mark.parametrize("at", ["elements", "elements/character"])
def test_the_world_folder_renamed_away_and_back_while_it_is_listed(
    w: World, monkeypatch: pytest.MonkeyPatch, at: str
) -> None:
    real = _unlinked.Tree._list
    turns: list[str] = []

    def listing(tree: _unlinked.Tree, rel: str) -> list[_unlinked.Entry]:
        turns.append(rel)
        if rel != at or turns.count(rel) > 1:
            return real(tree, rel)
        w.root.rename(w.moved)
        try:
            return real(tree, rel)
        finally:
            w.moved.rename(w.root)

    monkeypatch.setattr(_unlinked.Tree, "_list", listing)
    assert names(read_folder(w.root)) == WHOLE


@pytest.mark.parametrize("gone", ["renamed", "deleted", "replaced"])
def test_the_world_folder_away_for_good_is_never_a_smaller_world(
    w: World, monkeypatch: pytest.MonkeyPatch, gone: str
) -> None:
    def away() -> None:
        if gone == "deleted":
            return shutil.rmtree(w.root)
        w.root.rename(w.moved)
        if gone == "replaced":
            w.root.mkdir()

    at_open(monkeypatch, away)
    try:
        folder = read_folder(w.root)
    except OSError as exc:
        assert Path(exc.filename) == w.root
    else:  # the folder that was opened is read on, wherever it is now
        assert gone != "deleted" and names(folder) == WHOLE


# --- a drive that gives no final path, or numbers its files its own way


@on_windows
@pytest.mark.parametrize("back", [False, True])
def test_no_final_path_and_a_type_folder_swapped(w: World, monkeypatch: pytest.MonkeyPatch, back: bool) -> None:
    monkeypatch.setattr(_unlinked, "_final_path", lambda *how: None)
    assert names(read_folder(w.root)) == WHOLE
    at_open(monkeypatch, w.swap_in, w.swap_out if back else nothing)
    folder = read_folder(w.root)
    assert names(folder) == (WHOLE if back else {"l": "L"})
    assert links(folder) == ([] if back else ["elements/character"])


@on_windows
def test_no_final_path_and_the_world_folder_swapped(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_unlinked, "_final_path", lambda *how: None)
    other = w.base / "other"
    shutil.copytree(w.root, other)
    put(other / "elements" / "character" / "a.json", {"id": "a", "name": OUTSIDE})
    w.outside = other
    at_open(monkeypatch, lambda: w.swap_in(w.root))
    with pytest.raises(OSError, match="a link"):
        read_folder(w.root)


@pytest.mark.parametrize("final", [True, False])
def test_a_drive_that_numbers_open_files_otherwise_reads(
    w: World, monkeypatch: pytest.MonkeyPatch, final: bool
) -> None:
    real = os.fstat

    class Other:
        def __init__(self, fd: int) -> None:
            st = real(fd)
            self.st_dev, self.st_ino, self.st_mode, self.st_size = st.st_dev, st.st_ino + 1, st.st_mode, st.st_size

    monkeypatch.setattr(os, "fstat", Other)
    if not final:
        monkeypatch.setattr(_unlinked, "_final_path", lambda *how: None, raising=False)
    at_open(monkeypatch, (w.chars / "b.json").unlink)
    assert names(read_folder(w.root)) == {"a": "A", "c": "C", "l": "L"}


# --- the archive


@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("keep", [False, True])
def test_the_archive_refuses_a_link_put_in_while_it_is_written(
    w: World, monkeypatch: pytest.MonkeyPatch, back: bool, keep: bool
) -> None:
    out = w.base / "w.owworld"
    if keep:  # nothing is read before the archive is written: the type folder is swapped then
        at_open(monkeypatch, w.swap_in, w.swap_out if back else nothing)
        with pytest.raises(WorldFileError, match="elements/character") as info:
            write_world_file(w.root, out, include_author_fields=True)
    else:  # the reader has read the elements, and a file it does not serve is read again by the writer
        put(w.chars / "z.json", {"name": "no id"})
        put(w.outside / "z.json", {"name": OUTSIDE})
        real = _unlinked.Tree.read

        def read(tree: _unlinked.Tree, rel: str) -> bytes | None:
            if not rel.endswith("z.json"):
                return real(tree, rel)
            w.swap_in()
            try:
                return real(tree, rel)
            finally:
                if back:
                    w.swap_out()

        monkeypatch.setattr(_unlinked.Tree, "read", read)
        with pytest.raises(WorldFileError, match="elements/character") as info:
            write_world_file(w.root, out)
    assert info.value.reason == "link"
    assert sorted(p.name for p in w.base.iterdir() if "owworld" in p.name) == []


def test_the_archive_refuses_a_media_folder_swapped_before_it_is_written(
    w: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = w.root / "media"
    media.mkdir()
    (media / "m.png").write_bytes(b"own")
    (w.outside / "m.png").write_bytes(OUTSIDE.encode())
    real = _unlinked.Tree.read
    todo = [True]

    def read(tree: _unlinked.Tree, rel: str) -> bytes | None:
        if rel == "media/m.png" and todo:
            todo.pop()
            w.swap_in(media)
        return real(tree, rel)

    monkeypatch.setattr(_unlinked.Tree, "read", read)
    with pytest.raises(WorldFileError, match="media") as info:
        world_file_bytes(w.root)
    assert info.value.reason == "link"


def test_the_archive_refuses_a_type_folder_that_is_a_link(w: World) -> None:
    w.swap_in()
    with pytest.raises(WorldFileError) as info:
        world_file_bytes(w.root)
    assert info.value.reason == "link"


@pytest.mark.parametrize("inside", [False, True])
def test_a_link_in_a_tools_folder_stops_a_copy_and_no_share(w: World, inside: bool) -> None:
    """A share carries nothing of the folder, so what a link in it leads to is not asked."""
    if inside:
        put(w.root / ".tool" / "a.json", {"name": "own"})
        link_dir(w.outside, w.root / ".tool" / "deep")
    else:
        link_dir(w.outside, w.root / ".tool")
    told: list[str] = []
    share = world_file_bytes(w.root, private_dir=".tool", include_hidden=False, tool_files_left_out=told)
    assert share == world_file_bytes(w.root, include_hidden=False)
    assert told == ([".tool/a.json"] if inside else [])
    with pytest.raises(WorldFileError, match=r"\.tool") as info:
        world_file_bytes(w.root, private_dir=".tool")
    assert info.value.reason == "link"


def test_the_archive_says_so_when_a_listed_file_is_gone(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    at_open(monkeypatch, (w.chars / "b.json").unlink)
    with pytest.raises(FileNotFoundError) as info:
        write_world_file(w.root, w.base / "w.owworld", include_author_fields=True)
    assert Path(info.value.filename) == w.chars / "b.json"
    assert not (w.base / "w.owworld").exists()


def before_the_elements_are_read(monkeypatch: pytest.MonkeyPatch, act: Act) -> None:
    """``act`` runs when the archive has listed the folder and the folder reader is about to read it."""

    def read_tree(tree: _unlinked.Tree) -> Folder:
        act()
        return _read_tree(tree)

    monkeypatch.setattr("onlyworlds.worldfile._read_tree", read_tree)


@pytest.mark.parametrize("share", [False, True])
def test_the_archive_says_so_when_a_listed_file_is_renamed(
    w: World, monkeypatch: pytest.MonkeyPatch, share: bool
) -> None:
    before_the_elements_are_read(monkeypatch, lambda: (w.chars / "b.json").rename(w.chars / "bo.json"))
    with pytest.raises(FileNotFoundError) as info:
        world_file_bytes(w.root, include_hidden=not share)
    assert Path(info.value.filename) == w.chars / "b.json"


@pytest.mark.parametrize("share", [False, True])
def test_the_archive_refuses_a_link_the_folder_reader_met(
    w: World, monkeypatch: pytest.MonkeyPatch, share: bool
) -> None:
    before_the_elements_are_read(monkeypatch, w.swap_in)
    with pytest.raises(WorldFileError, match="elements/character") as info:
        world_file_bytes(w.root, include_hidden=not share)
    assert info.value.reason == "link"


# --- the writers


def _swap_the_temp_folder(w: World, part: str) -> Act:
    def swap() -> None:
        (tmp,) = w.base.glob(".new.tmp-*")
        at = tmp / part if part else tmp
        at.rename(w.moved)
        link_dir(w.outside, at)

    return swap


@pytest.mark.parametrize("part", ["elements/character", "elements", ""])
@pytest.mark.parametrize("door", ["write_folder", "to_folder"])
def test_a_writer_puts_nothing_outside_its_folder(
    w: World, monkeypatch: pytest.MonkeyPatch, door: str, part: str
) -> None:
    shutil.rmtree(w.outside)
    (w.outside / "elements" / "character").mkdir(parents=True)
    (w.outside / "character").mkdir()
    (w.outside / "character" / "own.json").write_bytes(b"{}")
    bodies = [{"id": f"{i}{i}{i}", "name": ""} for i in "abc"]  # aaa.json, bbb.json, ccc.json
    entries = {"world.json": b'{"id": "w", "name": "W"}'}
    entries |= {f"elements/character/{b['id']}.json": json.dumps(b).encode() for b in bodies}
    at_open(monkeypatch, _swap_the_temp_folder(w, part), file="bbb.json")
    new = w.base / "new"
    try:
        if door == "write_folder":
            write_folder(new, {"id": "w", "name": "W"}, {"character": bodies})
        else:
            WorldFile(world_id="w", name="W", world={"id": "w", "name": "W"}, entries=entries).to_folder(new)
    except OSError:
        assert not new.exists()
    assert w.moved.exists()  # the swap was made
    assert [p.name for p in w.outside.rglob("*") if p.is_file()] == ["own.json"]


@pytest.mark.parametrize("writer", ["bundle", "pack"])
def test_a_bundle_and_a_pack_write_through_no_link(w: World, monkeypatch: pytest.MonkeyPatch, writer: str) -> None:
    """Their folder is swapped for a link once its first file stands: the second is not written where it leads."""
    real = _unlinked.Tree.write
    out, moved, away = w.base / "out", w.base / "out-moved", w.base / "away"
    away.mkdir()
    done: list[str] = []

    def then_swap(tree: _unlinked.Tree, rel: str, data: bytes) -> None:
        if len(done) == 1:
            at = out / "character" if writer == "bundle" else out
            at.rename(moved)
            link_dir(away, at)
        done.append(rel)
        real(tree, rel, data)

    monkeypatch.setattr(_unlinked.Tree, "write", then_swap)
    with pytest.raises(OSError):
        if writer == "bundle":
            write_bundle({"character/a.md": "a", "character/b.md": "b"}, out)
        else:
            pack_folder(w.root, out)
    assert len(done) == 2 and moved.exists()
    assert list(away.iterdir()) == []


# --- the readers that go through read_folder say it too


def test_the_other_readers_name_the_link(w: World, capsys: pytest.CaptureFixture[str]) -> None:
    before = w.base / "before"
    shutil.copytree(w.root, before)
    w.swap_in()
    assert [u["file"] for u in doctor_folder(read_folder(w.root)).unread] == ["elements/character"]
    assert any(n.startswith("elements/character: a link:") for n in pack_folder(w.root, w.base / "pack").notes)
    assert any(n.startswith("elements/character: a link:") for n in build_bundle(w.root)[1].notes)
    with pytest.raises(ValueError, match="3 only in baseline"):  # never read as three deletions
        push(before, w.root, log_path=w.base / "log", dry_run=True)

    shutil.rmtree(w.root / "elements" / "location")
    (w.root / "world.json").unlink()
    link_dir(w.outside, w.root / "world.json")
    with pytest.raises(FolderError, match="a link:"):
        build_bundle(w.root)
    assert doctor_main([str(w.root)]) == 2
    assert "elements/character, world.json: a link, not followed" in capsys.readouterr().err
