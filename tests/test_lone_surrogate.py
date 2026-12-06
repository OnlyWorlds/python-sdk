"""A name that is not well-formed Unicode, one that holds half of a surrogate pair, is refused by the archive's name
check (folder spec 4.7, ruled after serial 150): no archive can carry it, and written out as UTF-8 it becomes another
name. ``write_folder``'s id check follows with no word of its own, since it asks the name check of ``<id>.json``. The
same words as the npm SDK's ``test/lone-surrogate.test.mjs``."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from onlyworlds import write_folder
from onlyworlds.folder import _unsafe_id_why
from onlyworlds.worldfile import WorldFileError, _segment_fault, world_file_bytes

HIGH = chr(0xD800)
LOW = chr(0xDC00)
FFFD = chr(0xFFFD)
WHY = "is not well-formed Unicode: it holds half of a surrogate pair"
W = {"id": "w-1", "name": "W"}


@pytest.mark.parametrize("name", [f"abc{HIGH}.json", f"abc{LOW}.json", f"{LOW}{HIGH}.json", f"a{HIGH}b.json"])
def test_the_name_check_refuses_half_of_a_surrogate_pair(name: str) -> None:
    assert _segment_fault(name) == WHY


def test_a_whole_astral_character_passes(tmp_path: Path) -> None:
    face = chr(0x1F600)
    assert _segment_fault(f"abc{face}.json") is None
    write_folder(tmp_path / "w", W, {"character": [{"id": f"abc{face}", "name": ""}]})
    assert [p.name for p in (tmp_path / "w" / "elements" / "character").iterdir()] == [f"abc{face}.json"]


def test_the_id_check_follows_the_name_check(tmp_path: Path) -> None:
    lone = f"abc{HIGH}"
    # The half pair is quoted as JSON.stringify writes it, six ASCII characters, so the text is the npm SDK's and
    # can be printed: a raw half pair has no UTF-8 form, and printing the refusal raised in 0.165.0.
    assert _unsafe_id_why(lone) == f'as "abc\\ud800.json" it {WHY}'
    with pytest.raises(ValueError, match=WHY) as refused:
        write_folder(tmp_path / "a", W, {"character": [{"id": lone, "name": ""}]})
    assert 'character element id "abc\\ud800" cannot be a file name' in str(refused.value)
    str(refused.value).encode("utf-8")
    assert not (tmp_path / "a").exists()
    write_folder(tmp_path / "b", W, {"character": [{"id": f"abc{FFFD}", "name": ""}]})
    assert [p.name for p in (tmp_path / "b" / "elements" / "character").iterdir()] == [f"abc{FFFD}.json"]


@pytest.mark.skipif(sys.platform != "win32", reason="only a disk with UTF-16 names (NTFS) can hold such a file name")
def test_the_packer_refuses_a_folder_holding_such_a_file_name(tmp_path: Path) -> None:
    folder = tmp_path / "w"
    (folder / "elements" / "character").mkdir(parents=True)
    (folder / "world.json").write_text('{"id": "w-1", "name": "W"}\n', encoding="utf-8")
    (folder / "elements" / "character" / f"abc{HIGH}.json").write_bytes(b'{"id": "abc\\ud800"}\n')
    (folder / "elements" / "character" / f"abc{FFFD}.json").write_text(
        json.dumps({"id": f"abc{FFFD}"}, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    with pytest.raises(WorldFileError, match=WHY):
        world_file_bytes(folder)
