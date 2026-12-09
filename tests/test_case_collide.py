"""``write_folder`` refuses two elements of one type whose file names, once the collision rule (folder spec 3.2) has
chosen them, are one name under OW-18's fold (NFC, then simple case folding): a case-insensitive disk may keep one
file for both. The shared
cases (the schema distribution's ``fixtures/folder-writer/case-collide.cases.json``, vendored in
``codegen/schema-dist/``; both suites hold its sha256): each refused case is a ValueError in the
case's words and nothing is written, in either input order; each written case gives its paths."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import write_folder

FIXTURE = Path(__file__).resolve().parents[1] / "codegen/schema-dist/fixtures/folder-writer/case-collide.cases.json"
FIXTURE_SHA256 = "8786bbafae84c16268a8f3c9127cce86fd8b8f2ece2650c50bf868768532efce"
W = {"id": "w-1", "name": "W"}


def _data() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_bytes())
    return data


def _by_type(elements: Iterable[Mapping[str, str]]) -> dict[str, list[dict[str, str]]]:
    out: dict[str, list[dict[str, str]]] = {}
    for e in elements:
        out.setdefault(e["type"], []).append({"id": e["id"], "name": e["name"]})
    return out


def _files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def _label(case: Mapping[str, Any]) -> str:
    return ",".join(json.dumps(e["id"]) for e in case["elements"])


def test_the_cases_file_is_the_pinned_bytes() -> None:
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256
    data = _data()
    assert data["version"] == 1
    assert len(data["refused"]) == 21
    assert len(data["written"]) == 12


@pytest.mark.parametrize("reverse", [False, True], ids=["given", "reversed"])
@pytest.mark.parametrize("case", _data()["refused"], ids=_label)
def test_a_refused_pair_writes_nothing(tmp_path: Path, case: dict[str, Any], reverse: bool) -> None:
    out = tmp_path / "out"
    elements = case["elements"][::-1] if reverse else case["elements"]
    with pytest.raises(ValueError, match=f"^{re.escape(case['message'])}$"):
        write_folder(out, W, _by_type(elements))
    assert list(tmp_path.iterdir()) == [], "the target is not made, and no temp folder is left"


@pytest.mark.parametrize("reverse", [False, True], ids=["given", "reversed"])
@pytest.mark.parametrize("case", _data()["written"], ids=_label)
def test_a_written_pair_lands_at_its_paths(tmp_path: Path, case: dict[str, Any], reverse: bool) -> None:
    out = tmp_path / "out"
    elements = case["elements"][::-1] if reverse else case["elements"]
    report = write_folder(out, W, _by_type(elements))
    assert _files(out) == sorted([*case["paths"], "world.json"])
    assert report.total == len(case["elements"]), "one file per element"
    for e in case["elements"]:
        hits = [p for p in case["paths"] if p.startswith(f"elements/{e['type']}/")]
        assert e["id"] in {json.loads((out / p).read_bytes())["id"] for p in hits}


def test_a_pair_among_other_elements_leaves_an_empty_target_as_it_was(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    elements = {
        "ability": [{"id": "a-1", "name": "Fly"}],
        "character": [
            {"id": "c-1", "name": "Ann"},
            {"id": "Ab1", "name": ""},
            {"id": "c-2", "name": "Cy"},
            {"id": "ab1", "name": ""},
        ],
    }
    with pytest.raises(ValueError, match=f"^{re.escape(_data()['refused'][0]['message'])}$"):
        write_folder(out, W, elements)
    assert out.is_dir() and list(out.iterdir()) == []
    assert list(tmp_path.iterdir()) == [out]
