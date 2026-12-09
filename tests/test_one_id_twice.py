"""``write_folder`` given one element id more than once. In one type the id is one element, as it was last given
(folder spec 4): one file, its body the last given, and file names made among what is left. Under two or more types
it is written under none of them: a ValueError that names the id, and nothing written. The shared cases (the schema
distribution's ``fixtures/folder-writer/one-id-twice.cases.json``, vendored in ``codegen/schema-dist/``; both suites
hold its sha256) are run in the order they list, never reversed: the order decides a written case's answer."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import write_folder

FIXTURE = Path(__file__).resolve().parents[1] / "codegen/schema-dist/fixtures/folder-writer/one-id-twice.cases.json"
FIXTURE_SHA256 = "3d1b6af84ca0314dedf217a0ef70126f1310789248967ee263c26529eaff4f98"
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
    return ",".join(f"{e['type']}:{e['id']}:{e['name']}" for e in case["elements"])


def test_the_cases_file_is_the_pinned_bytes() -> None:
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256
    data = _data()
    assert data["version"] == 1
    assert len(data["refused"]) == 3
    assert len(data["written"]) == 5


@pytest.mark.parametrize("case", _data()["written"], ids=_label)
def test_one_id_in_one_type_is_written_once_as_last_given(tmp_path: Path, case: dict[str, Any]) -> None:
    out = tmp_path / "out"
    write_folder(out, W, _by_type(case["elements"]))
    assert _files(out) == sorted([*case["paths"], "world.json"])
    last = {(e["type"], e["id"]): e["name"] for e in case["elements"]}
    for p in case["paths"]:
        body = json.loads((out / p).read_bytes())
        assert body["name"] == last[(p.split("/")[1], body["id"])], f"{p} holds the last body given for its id"


@pytest.mark.parametrize("case", _data()["refused"], ids=_label)
def test_one_id_under_two_types_is_refused_and_named(tmp_path: Path, case: dict[str, Any]) -> None:
    out = tmp_path / "out"
    with pytest.raises(ValueError) as err:
        write_folder(out, W, _by_type(case["elements"]))
    for name in case["ids"]:
        assert name in str(err.value), f"the refusal names {name}"
    assert list(tmp_path.iterdir()) == [], "the target is not made, and no temp folder is left"
