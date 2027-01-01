"""What a share carries (folder format spec §4.8): the second file of an id, and the files under ``media/``.

A share is a world file made to hand to somebody else, ``include_hidden=False``.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from types import FrameType
from typing import Any

import pytest

from onlyworlds import _unlinked, read_folder, read_world_file, world_file_bytes, write_world_file
from onlyworlds.bring import change
from onlyworlds.worldfile import _named_in

# The same bytes as the npm SDK's test/fixtures/share-carries.cases.json (both suites hold its sha256).
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "share-carries.cases.json"
FIXTURE_SHA256 = "3fef0ad9539799e05c848e512dcb588391030a75cb72e57ba3d5f714eef1417b"
CASES: list[dict[str, Any]] = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
IDS = [c["name"] for c in CASES]

WORLD = {"id": "w1", "name": "W"}
PNG = {"raw": "PNG"}


def made(root: Path, files: dict[str, Any]) -> Path:
    """A folder of ``files``: each value the JSON in the file, or its text under ``raw``."""
    for rel, value in {"world.json": WORLD, **files}.items():
        at = root.joinpath(*rel.split("/"))
        at.parent.mkdir(parents=True, exist_ok=True)
        text = value["raw"] if isinstance(value, dict) and set(value) == {"raw"} else json.dumps(value)
        at.write_bytes(text.encode("utf-8"))
    return root


def tool_folders(case: dict[str, Any]) -> set[str]:
    """The names of the case's dot-folders beside the world's own, a tool's each."""
    return {p.split("/")[0] for p in case.get("outside", ()) if p.startswith(".") and "/" in p}


def shared(folder: Path) -> tuple[list[str], list[str], list[str], list[str]]:
    """What a share of the folder carries, and its three lists: the hidden, the unread, the files under ``media/``."""
    hidden: list[str] = []
    unread: list[str] = []
    media: list[str] = []
    data = world_file_bytes(
        folder, include_hidden=False, hidden_left_out=hidden, unread_left_out=unread, media_left_out=media
    )
    return sorted(read_world_file(data).entries), hidden, unread, media


def test_the_shared_cases_are_the_same_bytes_in_both_packages() -> None:
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256
    assert len(CASES) == 40


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_share_carries_what_the_case_says_and_names_the_rest(tmp_path: Path, case: dict[str, Any]) -> None:
    folder = made(tmp_path / "w", case["files"])
    carries, hidden, unread, media = shared(folder)
    assert carries == case["carries"]
    assert hidden == case["hidden"]
    assert unread == [p for p in case["left_out"] if not p.startswith("media/")]
    assert media == [p for p in case["left_out"] if p.startswith("media/")]
    # To a file, the same bytes and the same list.
    again: list[str] = []
    written = write_world_file(folder, tmp_path / "s.owworld", include_hidden=False, media_left_out=again)
    assert written.read_bytes() == world_file_bytes(folder, include_hidden=False) and again == media


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_copy_carries_every_file_of_the_case(tmp_path: Path, case: dict[str, Any]) -> None:
    folder = made(tmp_path / "w", case["files"])
    media: list[str] = []
    entries = read_world_file(world_file_bytes(folder, media_left_out=media)).entries
    assert dict(entries) == {
        rel: (folder / rel).read_bytes() for rel in case["files"] if rel not in case.get("outside", ())
    }
    assert media == []


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_file_to_pass_on_carries_what_a_share_carries(tmp_path: Path, case: dict[str, Any]) -> None:
    whole = world_file_bytes(made(tmp_path / "w", case["files"]))
    media: list[str] = []
    assert sorted(read_world_file(change(whole, hidden=False, media_left_out=media)).entries) == case["carries"]
    assert media == [p for p in case["left_out"] if p.startswith("media/")]
    # Its owner's own copy keeps them all, and says nothing.
    own: list[str] = []
    entries = read_world_file(change(whole, name="Another", media_left_out=own)).entries
    assert {p for p in entries if p.startswith("media/")} == {
        p for p in case["files"] if p.startswith("media/") and p not in case.get("outside", ())
    }
    assert own == []


@pytest.mark.parametrize("case", [c for c in CASES if tool_folders(c)], ids=lambda c: c["name"])
def test_a_share_leaves_a_tools_folder_out_whoever_asks_for_it(tmp_path: Path, case: dict[str, Any]) -> None:
    folder = made(tmp_path / "w", case["files"])
    for private_dir in sorted(tool_folders(case)):
        its = sorted(p for p in case["outside"] if p.startswith(f"{private_dir}/"))
        told: list[str] = []
        share = world_file_bytes(folder, private_dir=private_dir, include_hidden=False, tool_files_left_out=told)
        assert sorted(read_world_file(share).entries) == case["carries"] and told == its
        assert share == world_file_bytes(folder, include_hidden=False), "the share nobody asked for it in"
        again: list[str] = []
        written = write_world_file(
            folder, tmp_path / "s.owworld", private_dir=private_dir, include_hidden=False, tool_files_left_out=again
        )
        assert written.read_bytes() == share and again == its
        # A copy carries the one it is handed, byte for byte, and tells of nothing.
        own: list[str] = []
        entries = read_world_file(world_file_bytes(folder, private_dir=private_dir, tool_files_left_out=own)).entries
        assert {p: entries[p] for p in its} == {p: (folder / p).read_bytes() for p in its} and own == []
        # And a file to pass on, made from that copy, holds none of it.
        whole = world_file_bytes(folder, private_dir=private_dir)
        assert sorted(read_world_file(change(whole, hidden=False)).entries) == case["carries"]


def test_a_dot_folder_under_records_is_its_producers_and_travels(tmp_path: Path) -> None:
    """Byte for byte, unless the producer's records are private. Under the other parts no file carries one."""
    deep = ["records/.cache/a.json", "records/lab/.cache/b/c.json", "records/lab/.undo/d.json"]
    never = [
        "elements/.cache/e.json",
        "elements/character/.trash/e.json",
        "media/.thumbs/f.png",
        "spatial/pin/.old/g.json",
    ]
    kept = ["records/lab/.cursor", "records/lab/r.json", "world.json"]
    files = {p: {"id": "h", "hidden": True} for p in [*deep, *never, *kept[:2]]}
    folder = made(tmp_path / "w", {**files, ".atlas/.deep/x.json": PNG, ".other/y.json": PNG})
    told: list[str] = []
    share = world_file_bytes(folder, private_dir=".atlas", include_hidden=False, tool_files_left_out=told)
    assert dict(read_world_file(share).entries) == {p: (folder / p).read_bytes() for p in [*deep, *kept]}
    assert told == [".atlas/.deep/x.json"]
    made(folder, {"records/RECORDS.json": [{"producer": "lab", "path": "records/lab", "private": True}]})
    private = read_world_file(world_file_bytes(folder, include_hidden=False)).entries
    assert sorted(private) == ["records/.cache/a.json", "records/RECORDS.json", "world.json"]


@pytest.mark.parametrize("name", ["atlas", ".a/b", "..", ""])
def test_a_private_dir_that_is_no_dot_folder_name_is_refused_for_a_share_too(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="private_dir"):
        world_file_bytes(made(tmp_path / "w", {}), private_dir=name, include_hidden=False)


def test_of_an_id_in_several_files_the_one_read_folder_serves_travels(tmp_path: Path) -> None:
    folder = made(
        tmp_path / "w",
        {
            "elements/pin/z.json": {"id": "x", "name": "Served"},
            "elements/zone/a.json": {"id": "x", "name": "Another type"},
            "spatial/map/a.json": {"id": "x", "name": "The old layout"},
            "spatial/pin/a.json": {"id": "x", "name": "The old layout again"},
        },
    )
    served = read_folder(folder).all_elements()["x"].path.relative_to(folder).as_posix()
    carries, hidden, unread, _ = shared(folder)
    assert carries == [served, "world.json"] and hidden == []
    assert unread == ["elements/zone/a.json", "spatial/map/a.json", "spatial/pin/a.json"]


@pytest.mark.parametrize("which", ["a", "b"])
@pytest.mark.parametrize("saved_at", [1, 2, 3])
@pytest.mark.parametrize("now", [{"id": "x", "name": "N", "hidden": True}, {"id": "y", "name": "N"}, {"raw": "{"}])
def test_a_file_of_an_id_saved_while_the_share_is_made_is_judged_as_it_travels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, which: str, saved_at: int, now: dict[str, Any]
) -> None:
    """Whichever of two files is hidden between two reads of it, neither of them travels from then on."""
    folder = made(
        tmp_path / "w",
        {"elements/character/a.json": {"id": "x", "name": "A"}, "elements/character/b.json": {"id": "x", "name": "B"}},
    )
    real, reads = _unlinked.Tree._read, 0

    def read(tree: _unlinked.Tree, rel: str) -> bytes:
        nonlocal reads
        if rel == f"elements/character/{which}.json":
            reads += 1
            if reads == saved_at:
                made(folder, {rel: now})
        return real(tree, rel)

    monkeypatch.setattr(_unlinked.Tree, "_read", read)
    carries, _, _, _ = shared(folder)
    if saved_at > reads:  # saved after the last look at it
        assert carries == ["elements/character/a.json", "world.json"]
    elif saved_at > 1 or now.get("hidden"):
        assert carries == ["world.json"]


def test_only_a_map_has_a_picture_by_its_id(tmp_path: Path) -> None:
    note, picture = "media/m1/base-image/p.meta.json", "media/m1/base-image/p.png"
    body = {"id": "m1", "name": "M", "image_media_id": "p"}
    pair = {note: {"id": "p", "filename": "p.png"}, picture: PNG}
    assert shared(made(tmp_path / "pin", {"elements/pin/m.json": body, **pair}))[3] == [note, picture]
    # A declared type counts before the folder's, as the reader has it.
    declared = {"elements/pin/m.json": {**body, "type": "map"}, **pair}
    assert shared(made(tmp_path / "declared", declared))[3] == []
    other = {"elements/map/m.json": {**body, "type": "pin"}, **pair}
    assert shared(made(tmp_path / "other", other))[3] == [note, picture]
    assert shared(made(tmp_path / "spatial", {"spatial/map/m.json": body, **pair}))[3] == []
    assert shared(made(tmp_path / "world", {"world.json": {**WORLD, "image_media_id": "p"}, **pair}))[3] == [
        note,
        picture,
    ]


@pytest.mark.parametrize("held", [None, "", 7, True, ["p"], {"p": "p"}, "P", "q"])
def test_a_picture_id_that_is_no_text_or_another_names_nothing(tmp_path: Path, held: Any) -> None:
    note, picture = "media/p.meta.json", "media/p.png"
    files = {"elements/map/m.json": {"id": "m1", "name": "M", "image_media_id": held}}
    folder = made(tmp_path / "w", {**files, note: {"id": "p", "filename": "p.png"}, picture: PNG})
    assert shared(folder)[3] == [note, picture]


@pytest.mark.parametrize(
    "filename", ["", ".", "..", "gone.png", "P.PNG", "sub/p.png", "sub\\p.png", "../p.png", "a..b.png", None, ["p.png"]]
)
def test_a_note_that_names_no_picture_beside_it_stays_out(tmp_path: Path, filename: Any) -> None:
    beside = ["media/m/a..b.png", "media/m/p.meta.json", "media/m/p.png", "media/m/sub/p.png", "media/p.png"]
    files: dict[str, Any] = {"elements/map/m.json": {"id": "m1", "name": "M", "image_media_id": "p"}}
    files |= dict.fromkeys(beside, PNG) | {"media/m/p.meta.json": {"id": "p", "filename": filename}}
    assert shared(made(tmp_path / "w", files))[3] == beside


def test_a_note_travels_as_it_was_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    note = "media/p.meta.json"
    files = {"elements/map/m.json": {"id": "m1", "name": "M", "image_media_id": "p"}, "media/p.png": PNG}
    folder = made(tmp_path / "w", {**files, note: {"id": "p", "filename": "p.png"}})
    before, real, reads = (folder / note).read_bytes(), _unlinked.Tree._read, 0

    def read(tree: _unlinked.Tree, rel: str) -> bytes:
        nonlocal reads
        data = real(tree, rel)
        if rel == note:
            reads += 1
            made(folder, {note: {"id": "p", "filename": "secret.png"}})
        return data

    monkeypatch.setattr(_unlinked.Tree, "_read", read)
    assert read_world_file(world_file_bytes(folder, include_hidden=False)).entries[note] == before and reads == 1


def test_what_names_a_file_under_media(tmp_path: Path) -> None:
    """In any string of an element, as deep as it stands, beside other text or other paths."""
    names = ["a", "a.png", "a.png.webp", "100%.png", "50%25.png", "b c.png", "é.png", "d/e.png", "f.png", "media/g.png"]
    names += ["key.png", "M.png", "none.png", "record.png"]
    body = {
        "id": "b",
        "name": "B",
        "description": "media/a.png, media/100%.png media/50%25.png",
        "x_tool": {"deep": [{"is": ["https://example.org/media%2Fb%20c.png?x=%FF%"]}], "media/key.png": 1},
        "image_url": "media/%C3%A9.png|media/d/e.pngmedia/f.png",
        "story": "media/media/g.png media/m.png MEDIA/none.png",
    }
    folder = made(
        tmp_path / "w",
        {
            "elements/character/b.json": body,
            "records/tool/r.json": {"image": "media/record.png"},
            **{f"media/{n}": PNG for n in names},
        },
    )
    carries, _, _, media = shared(folder)
    out = ["media/M.png", "media/a", "media/a.png.webp", "media/key.png", "media/none.png", "media/record.png"]
    assert media == out
    assert "records/tool/r.json" in carries


def test_the_longest_path_at_a_place_is_the_one_named() -> None:
    paths = {"media/ab", "media/abc-z", "media/abcd", "media/b", "media/"}
    assert _named_in(["media/abd"], paths) == {"media/ab"}
    assert _named_in(["x media/abcd"], paths) == {"media/abcd"}
    assert _named_in(["media/abcd", "media/abd"], paths) == {"media/abcd", "media/ab"}, "one named before, near by"
    assert _named_in(["media/abcd media/ab"], paths) == {"media/abcd", "media/ab"}, "each place names its own"
    assert _named_in(["media/xyz"], paths) == {"media/"}
    assert _named_in(["media", "medi", "", "Media/b"], paths) == set()
    assert _named_in(["media/b"], set()) == set()


def _steps(many: int) -> int:
    """How many lines one search runs: ``many`` texts, each with a path in it, among ``many`` paths. No clock in it."""
    paths = {f"media/a page/picture {n}.png" for n in range(many)}
    texts = [f"A long description. ![](media/a%20page/picture%20{n}.png)" for n in range(many)]
    ran = 0

    def step(frame: FrameType, event: str, arg: object) -> Any:
        nonlocal ran
        ran += event == "line"
        return step

    before = sys.gettrace()
    sys.settrace(step)
    try:
        found = _named_in(texts, paths)
    finally:
        sys.settrace(before)
    assert found == paths
    return ran


def test_the_search_does_not_grow_with_texts_times_files() -> None:
    # Four times the texts and four times the files: four times the work, where each text held against each file is 16.
    assert _steps(800) < 6 * _steps(200)
