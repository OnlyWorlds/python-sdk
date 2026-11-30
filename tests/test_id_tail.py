"""An element file's id tail (folder spec 3.2): the last 8 code points of its id, never UTF-16 units, and dashes kept
unless the cut of eight begins with one or holds two, when the tail is cut from the id with every dash removed. The
cases are the schema distribution's ``fixtures/folder-writer/id-tail.cases.json``, vendored in ``codegen/schema-dist/``,
which the npm SDK runs too: each is one element of type character written alone into an empty folder, and
``write_folder`` writes exactly the path given."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import write_folder
from onlyworlds.folder import element_filename

FIXTURE = Path(__file__).resolve().parents[1] / "codegen/schema-dist/fixtures/folder-writer/id-tail.cases.json"
FIXTURE_SHA256 = "9684866ecf54bbf19901bc8579cc4b05f0b5bf3e1bbeb5036b609edfeb7bf06c"


def _cases() -> list[dict[str, str]]:
    data: dict[str, Any] = json.loads(FIXTURE.read_bytes())
    cases: list[dict[str, str]] = data["written"]
    return cases


def test_the_cases_file_is_the_pinned_bytes() -> None:
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256
    data = json.loads(FIXTURE.read_bytes())
    assert data["version"] == 1
    assert len(data["written"]) == 9


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["id"])
def test_the_tail_of_eight_code_points(tmp_path: Path, case: dict[str, str]) -> None:
    folder, _, name = case["path"].rpartition("/")
    assert folder == "elements/character"
    assert element_filename(case["id"], case["name"]) == name
    out = tmp_path / "world"
    write_folder(out, {"id": "w-1", "name": "W"}, {"character": [{"id": case["id"], "name": case["name"]}]})
    assert [p.name for p in (out / "elements" / "character").iterdir()] == [name]
