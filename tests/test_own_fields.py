"""The standard's own-fields cases (the vendored dist's ``fixtures/folder-reader/own-fields.cases.json``,
serial 153): ``is_own_field`` takes exactly each case's own fields from its body, both ways, and
``draught_text`` never prints a key that is not one on a Character case, as the packet's own element. A
body the case serves with no ``type`` is handed its type, as the case says a reader is. Also: the
generated lists are the file's. The npm SDK's ``test/own-fields.test.mjs`` is its twin."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from onlyworlds import EXTENSION_PREFIXES, SERVER_FIELDS, draught_text, is_own_field
from onlyworlds._schema import SENT_BACK

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "codegen" / "schema-dist" / "fixtures" / "folder-reader" / "own-fields.cases.json"
FILE = ROOT / "codegen" / "schema-dist" / "server_fields.json"
PACKET = Path(__file__).resolve().parent / "fixtures" / "draught-text" / "as-of-453" / "draught.json"

_BYTES = CASES.read_bytes()
_CASES: list[dict[str, Any]] = json.loads(_BYTES.decode("utf-8"))["cases"]
print(f"own-fields cases sha256 {hashlib.sha256(_BYTES).hexdigest()[:12]}, {len(_CASES)} cases")


def test_is_own_field_takes_exactly_each_cases_fields() -> None:
    assert _CASES, "the fixture holds no cases"
    wrong = []
    for i, case in enumerate(_CASES, 1):
        got = [k for k in case["body"] if is_own_field(case["type"], k)]
        if got != case["own_fields"]:
            wrong.append(f"case {i} ({case['name']}): {got}, the case says {case['own_fields']}")
    assert wrong == []
    assert is_own_field("character", "world") is False
    assert is_own_field("spaceship", "name") is False
    assert is_own_field("spaceship", "x_crew") is True
    assert is_own_field(7, "name") is False


def test_draught_text_prints_no_key_that_is_not_a_field() -> None:
    packet = json.loads(PACKET.read_text(encoding="utf-8"))
    wrong = []
    draughts = 0
    for i, case in enumerate(_CASES, 1):
        if case["type"] != "character":
            continue
        draughts += 1
        body = {"type": case["type"], **case["body"]}
        d = copy.deepcopy(packet)
        d["character"]["element"] = body
        lines = [line.removeprefix("  ") for line in draught_text(d).split("\n")]
        for k in body:
            if any(line.startswith(k.replace("_", " ") + ":") for line in lines) and k not in case["own_fields"]:
                wrong.append(f"case {i} ({case['name']}): the draught shows {k}")
    assert wrong == []
    assert draughts > 0


def test_the_lists_are_server_fields_json() -> None:
    data = json.loads(FILE.read_text(encoding="utf-8"))
    assert list(SERVER_FIELDS) == [e if isinstance(e, str) else e["name"] for e in data["server_fields"]]
    assert list(EXTENSION_PREFIXES) == data["extension_prefixes"]
    assert list(SENT_BACK) == [e if isinstance(e, str) else e["name"] for e in data["sent_back"]]
    assert is_own_field("character", "left_out_seal") is False
