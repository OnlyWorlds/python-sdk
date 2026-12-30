"""Who a message is from, in words: ``sender_status``'s ``reason`` and ``hand``, ``sender_line`` and
``sender_sentence`` on every case of ``tests/fixtures/sender-line.cases.json``, the same file byte for byte as the npm
SDK's ``test/fixtures/sender-line.cases.json`` (both suites hold its sha256), the answers written by hand."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import SenderPiece, SenderRead, sender_line, sender_sentence, sender_status

RAW = (Path(__file__).resolve().parent / "fixtures" / "sender-line.cases.json").read_bytes()
DOC: dict[str, Any] = json.loads(RAW.decode("utf-8"))
CASES: list[dict[str, Any]] = DOC["cases"]


def _members(case: dict[str, Any]) -> Any:
    return case["members"] if "members" in case else DOC["members"]


def test_the_cases_file_is_the_pinned_bytes() -> None:
    assert hashlib.sha256(RAW).hexdigest() == "db6bb13cc192fec5ceae17772960aa026e906bc54d5cf8db3959c461ee48b247"
    assert len(CASES) == 91


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_sender(case: dict[str, Any]) -> None:
    assert asdict(sender_status(case["message"], _members(case))) == case["sender"]
    line = sender_line(case["message"], _members(case))
    assert [asdict(piece) for piece in line] == case["line"]
    assert sender_sentence(line, DOC["names"].get) == case["sentence"]


def test_the_cases_hold_every_status_reason_kind_of_hand_and_kind_of_piece() -> None:
    hands = [c["sender"]["hand"] for c in CASES if c["sender"]["hand"] is not None]
    assert {c["sender"]["status"] for c in CASES} == {"verified", "mismatch", "unverifiable", "unseen"}
    assert {c["sender"]["reason"] for c in CASES} == {
        "no_created_by",
        "no_members_list",
        "author_not_listed",
        "character_not_shown",
        None,
    }
    assert {hand["kind"] for hand in hands} == {"owner", "person", "agent", "player", "robot", None}
    assert {piece["kind"] for c in CASES for piece in c["line"]} == {"text", "name", "character"}


def test_with_no_name_known_no_line_shows_an_id_and_none_says_a_seat_has_no_character() -> None:
    lookups: tuple[Callable[[str], str | None], ...] = (lambda _: None, lambda _: "", lambda i: i)
    for case in CASES:
        for name_of in lookups:
            said = sender_sentence(sender_line(case["message"], _members(case)), name_of)
            assert not re.search(r"c-|None|null|no character", said, re.IGNORECASE), case["name"]


@pytest.mark.parametrize("opening", ["\x1b]", "\x1bP", "\x9d", "\x90", "\x1b[0", "\x1b "])
def test_a_long_name_of_openings_that_never_end_is_read_in_a_moment(opening: str) -> None:
    members = [{"id": "m", "kind": "agent", "name": opening * 100_000}]
    began = time.perf_counter()
    sender_line({"narrator": "a", "created_by": "m"}, members)
    assert time.perf_counter() - began < 2


def test_the_answers_from_before_the_two_fields_still_build_and_compare() -> None:
    assert SenderRead("unverifiable", "a") == SenderRead("unverifiable", "a", None, None, None)
    assert SenderPiece("text", "From ") == SenderPiece(kind="text", value="From ")
