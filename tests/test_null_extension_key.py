"""``push`` and an extension key that holds null (the schema distribution's README under "Reading schema.json",
the ruling ``extension-null-is-unset``, serial 158): null says what the key left out says, so a file that holds
``x_mood: null`` and one that leaves the key out plan no patch between them. An empty string, list or object is a
value. The shared cases (``fixtures/folder-reader/null-extension-key.cases.json``, vendored in
``codegen/schema-dist/``) are run through ``plan_push`` both ways: equal is no patch, not equal is one patch."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import write_folder
from onlyworlds.push import plan_push

FIXTURE = (
    Path(__file__).resolve().parents[1] / "codegen/schema-dist/fixtures/folder-reader/null-extension-key.cases.json"
)
FIXTURE_SHA256 = "f4cbc4e42c81bbd37a745a53080cfbccef6357cb433ba1f5c9d19b7821e75709"
W = {"id": "0199b000-0000-7000-8000-000000000001", "name": "W"}


def _data() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_bytes())
    return data


def _patches(a: Path, b: Path) -> int:
    return len(plan_push(a, b).patches)


def test_the_cases_file_is_the_pinned_bytes() -> None:
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256


@pytest.mark.parametrize("case", _data()["folders"], ids=lambda c: c["name"])
def test_folders(case: dict[str, Any]) -> None:
    a, b = FIXTURE.parent / case["a"], FIXTURE.parent / case["b"]
    want = 0 if case["equal"] else 1
    assert (_patches(a, b), _patches(b, a)) == (want, want)


@pytest.mark.parametrize("case", _data()["bodies"], ids=lambda c: c["name"])
def test_bodies(case: dict[str, Any], tmp_path: Path) -> None:
    folders = []
    for side in ("a", "b"):
        body = case[side]
        write_folder(tmp_path / side, W, {body["type"]: [body]})
        folders.append(tmp_path / side)
    want = 0 if case["equal"] else 1
    assert (_patches(*folders), _patches(*reversed(folders))) == (want, want)


def test_every_row_ran() -> None:
    data = _data()
    assert (len(data["folders"]), len(data["bodies"])) == (1, 4)
