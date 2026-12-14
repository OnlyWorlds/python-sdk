"""``push`` and a multi-link's order (the schema distribution's README under "Reading schema.json", the ruling
``multi-link-order-is-value``, serial 161): a list that holds the same ids in another order is another value, so
``plan_push`` compares it place by place and plans one patch that names the field. The shared cases
(``fixtures/folder-reader/multi-link-order.cases.json``, vendored in ``codegen/schema-dist/``) are run both ways:
equal is no patch, not equal is one patch naming Kassad's ``traits``. A folder read and written back keeps the
order it read."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import read_folder, write_folder
from onlyworlds.push import plan_push

FIXTURE = Path(__file__).resolve().parents[1] / "codegen/schema-dist/fixtures/folder-reader/multi-link-order.cases.json"
FIXTURE_SHA256 = "46ad70d45e70305dae46b3191ba5a014b736e233d083d6d4ac053cf3e9944392"
W = {"id": "0199b000-0000-7000-8000-000000000001", "name": "W"}


def _data() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_bytes())
    return data


def _fields(a: Path, b: Path) -> list[list[str]]:
    return [list(p.fields) for p in plan_push(a, b).patches]


def test_the_cases_file_is_the_pinned_bytes() -> None:
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256


@pytest.mark.parametrize("case", _data()["folders"], ids=lambda c: c["name"])
def test_folders(case: dict[str, Any]) -> None:
    a, b = FIXTURE.parent / case["a"], FIXTURE.parent / case["b"]
    want = [] if case["equal"] else [["traits"]]
    assert (_fields(a, b), _fields(b, a)) == (want, want)


@pytest.mark.parametrize("case", _data()["bodies"], ids=lambda c: c["name"])
def test_bodies(case: dict[str, Any], tmp_path: Path) -> None:
    folders = []
    for side in ("a", "b"):
        body = case[side]
        write_folder(tmp_path / side, W, {body["type"]: [body]})
        folders.append(tmp_path / side)
    want = [] if case["equal"] else [["traits"]]
    assert (_fields(*folders), _fields(*reversed(folders))) == (want, want)


def test_a_folder_written_back_keeps_the_order_it_read(tmp_path: Path) -> None:
    src = FIXTURE.parent / _data()["folders"][0]["a"]
    folder = read_folder(src)
    elements: dict[str, list[dict[str, Any]]] = {}
    for el in folder.elements.values():
        elements.setdefault(el.type, []).append(dict(el.body))
    write_folder(tmp_path / "w", dict(folder.world or {}), elements)
    (read,) = (src / "elements" / "character").glob("*.json")
    (written,) = (tmp_path / "w" / "elements" / "character").glob("*.json")
    assert json.loads(written.read_bytes())["traits"] == json.loads(read.read_bytes())["traits"]


def test_every_row_ran() -> None:
    data = _data()
    assert (len(data["folders"]), len(data["bodies"])) == (1, 2)
