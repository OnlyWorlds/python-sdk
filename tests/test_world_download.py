"""A whole world's download (the API contract's world-export file: ``format``, ``world``, ``elements``) at the folder's
two doors. ``write_folder`` leaves out a group whose key is no element type, whole, and names it; elements that are no
mapping are refused before the disk is touched. ``read_folder`` says it of a ``world.json`` that is such a file. The
npm SDK's ``worldFolderFiles`` holds the same rules (its test/world-folder-files.test.mjs)."""

from __future__ import annotations

import json
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import WriteReport, doctor, read_folder, write_folder
from onlyworlds.doctor import doctor_folder
from onlyworlds.okf import FolderError, export_okf
from onlyworlds.pack import PackError, pack_folder

DOWNLOAD = Path(__file__).resolve().parent.parent / "codegen" / "schema-dist" / "example" / "world-export.json"
TYPES = (
    "ability, character, collective, construct, creature, event, family, institution, language, law, location, map, "
    "marker, narrative, object, phenomenon, pin, relation, species, title, trait, zone"
)
WHY = (
    "world.json is a whole world's download (its format is \"onlyworlds-world-export\"), not a world folder's "
    "world.json, so nothing in it was read. To make a folder of it, load it as JSON and call "
    'write_folder(new_folder, download["world"], download["elements"])'
)


def download() -> dict[str, Any]:
    doc: dict[str, Any] = json.loads(DOWNLOAD.read_text(encoding="utf-8"))
    return doc


def files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_group_under_no_element_type_is_left_out_whole_and_named(tmp_path: Path) -> None:
    d = download()
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # nothing left out: no word
        plain = write_folder(tmp_path / "plain", d["world"], d["elements"])
    assert plain.left_out == {}
    ship = {"type": "character", "id": "01999999-0000-7000-8000-0000000000a1", "name": "Rocinante"}
    # The body says character and has a good id: it is still never read as one. Nor is what holds no list looked into.
    odd = {"starship": [ship, "no body"], **d["elements"], "Character": [ship], "note": "three", "none": None}
    with pytest.warns(UserWarning) as said:
        report = write_folder(tmp_path / "odd", d["world"], odd)
    assert report.left_out == {"starship": 2, "Character": 1, "note": 0, "none": 0}
    assert report.counts == plain.counts and report.total == 5
    assert files(tmp_path / "odd") == files(tmp_path / "plain")
    assert [str(w.message) for w in said] == [
        "write_folder: left out each group whose key is not an element type: 'starship' (2 elements), 'Character' "
        "(1 element), 'note' (0 elements), 'none' (0 elements). The rest is written, and the report's left_out holds "
        f"these. The types are {TYPES}."
    ]
    assert said[0].filename == __file__  # it points at the caller


def test_a_group_left_out_is_counted_from_any_iterable_as_a_type_s_bodies_are_read(tmp_path: Path) -> None:
    with pytest.warns(UserWarning, match=r"'starship' \(2 elements\)"):
        report = write_folder(
            tmp_path / "w", {"id": "w", "name": "W"}, {"starship": ({"id": str(n)} for n in range(2))}
        )
    assert report.left_out == {"starship": 2} and list(files(tmp_path / "w")) == ["world.json"]


def test_a_warning_made_an_error_leaves_nothing_on_disk(tmp_path: Path) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(UserWarning, match="starship"):
            write_folder(tmp_path / "w", {"id": "w", "name": "W"}, {"starship": []})
    assert list(tmp_path.iterdir()) == []


def test_the_report_s_new_field_is_last_and_empty_by_default() -> None:
    assert WriteReport(Path("w"), {"character": 1}, []).left_out == {}


@pytest.mark.parametrize(
    ("value", "came"),
    [([], "a list"), (7, "the number 7"), (None, "None"), ("character", "a string"), (True, "True")],
    ids=["list", "number", "null", "string", "true"],
)
def test_elements_that_are_no_mapping_are_refused_before_the_disk(tmp_path: Path, value: Any, came: str) -> None:
    with pytest.raises(TypeError) as refused:
        write_folder(tmp_path / "w", download()["world"], value)
    assert str(refused.value) == (
        "write_folder: elements is a mapping from an element type to a list of element bodies, such as "
        f"{{'character': [{{'id': '…', 'name': 'Ada'}}]}}; got {came}."
    )
    assert list(tmp_path.iterdir()) == []


def _renamed(tmp_path: Path, **changes: Any) -> Path:
    root = tmp_path / "world"
    root.mkdir()
    (root / "world.json").write_text(json.dumps({**download(), **changes}), encoding="utf-8")
    return root


def test_a_world_json_that_is_a_whole_download_is_said_and_never_read(tmp_path: Path) -> None:
    root = _renamed(tmp_path)
    before = files(root)
    folder = read_folder(root)
    assert folder.world is None and folder.all_elements() == {}
    assert [(s.path, s.reason) for s in folder.skipped] == [(root / "world.json", WHY)]
    assert files(root) == before
    # The way it names is the way: the folder it makes reads whole.
    d = json.loads((root / "world.json").read_text(encoding="utf-8"))
    write_folder(tmp_path / "new", d["world"], d["elements"])
    made = read_folder(tmp_path / "new")
    assert made.world is not None and len(made.elements) == 5 and made.skipped == []


def test_the_format_line_alone_is_the_mark(tmp_path: Path) -> None:
    """The contract: a reader keys on ``format`` and ignores a top-level key it does not know."""
    assert read_folder(_renamed(tmp_path, elements=None, id="w", name="W")).world is None
    other = tmp_path / "other"
    other.mkdir()
    (other / "world.json").write_text('{"id": "w", "name": "W", "format": "folder"}', encoding="utf-8")
    kept = read_folder(other)
    assert kept.world == {"id": "w", "name": "W", "format": "folder"} and kept.skipped == []


def test_elements_beside_such_a_world_json_are_read_as_ever(tmp_path: Path) -> None:
    root = _renamed(tmp_path)
    (root / "elements" / "character").mkdir(parents=True)
    (root / "elements" / "character" / "a.json").write_text('{"id": "a", "name": "Ada"}', encoding="utf-8")
    folder = read_folder(root)
    assert folder.world is None and list(folder.elements) == ["a"]
    assert doctor_folder(folder).unread == [{"file": "world.json", "why": WHY}]


def test_the_pack_the_bundle_and_the_doctor_say_it(tmp_path: Path) -> None:
    root = _renamed(tmp_path)
    with pytest.raises(PackError) as pack:
        pack_folder(root, tmp_path / "pack")
    assert str(pack.value) == f"{root}: {WHY}"
    with pytest.raises(FolderError) as bundle:
        export_okf(root, tmp_path / "okf")
    assert str(bundle.value) == WHY
    assert sorted(p.name for p in tmp_path.iterdir()) == ["world"]
    ran = subprocess.run(
        [sys.executable, "-m", "onlyworlds.doctor", str(root)], capture_output=True, text=True, encoding="utf-8"
    )
    assert (ran.returncode, ran.stdout, ran.stderr) == (2, "", f"{root}: nothing could be read ({WHY})\n")


def test_the_doctor_gives_the_reason_for_any_world_json_it_could_not_use(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "world.json").write_text("[]", encoding="utf-8")
    assert doctor.main([str(tmp_path)]) == 2
    assert capsys.readouterr().err == f"{tmp_path}: nothing could be read (world.json is not a JSON object)\n"
    (tmp_path / "world.json").unlink()
    assert doctor.main([str(tmp_path)]) == 2
    assert capsys.readouterr().err == f"{tmp_path}: nothing could be read (no world.json, no elements)\n"
