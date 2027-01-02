"""The world file, ``.owworld`` (folder format spec §4.7): the fixture set, the fold, the writer.

The fixture set is the schema distribution's (``codegen/schema-dist/fixtures/owworld/``,
vendored; ``OW_OWWORLD_FIXTURES`` points at another copy): every zip on disk has a verdict,
every verdict's zip is on disk, and the package's reader gives each one its verdict and cause.
"""

from __future__ import annotations

import hashlib
import importlib
import io
import json
import os
import re
import shutil
import sys
import unicodedata
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import (
    WORLD_FILE_MEDIA_TYPE,
    WorldFile,
    WorldFileError,
    _outside_json,
    _unlinked,
    read_folder,
    read_world_file,
    world_file_bytes,
    write_world_file,
)
from onlyworlds._jsonfmt import encode
from onlyworlds._schema import AUTHOR_FIELDS as _AUTHOR
from onlyworlds.bring import change
from onlyworlds.folder import slugify
from onlyworlds.worldfile import (
    REASONS,
    WORLD_FILE_MAX_BYTES,
    WORLD_FILE_MAX_ENTRIES,
    nfc,
    simple_case_fold,
    without_author_fields,
)

REPO = Path(__file__).resolve().parent.parent
SET_ROOT = Path(os.environ.get("OW_OWWORLD_FIXTURES") or REPO / "codegen" / "schema-dist" / "fixtures" / "owworld")
FIXTURES = SET_ROOT if (SET_ROOT / "verdicts.json").is_file() else SET_ROOT / "fixtures"
#: Causes the package names before the vendored set lists them, at the end of REASONS.
AHEAD_OF_THE_SET: tuple[str, ...] = ()
CASE_FOLDING = REPO / "codegen" / "schema-dist" / "fixtures" / "owworld" / "CaseFolding-15.1.0.txt"
# Unicode's conformance file as published (unicode.org/Public/15.1.0/ucd/NormalizationTest.txt), byte for byte.
NORMALIZATION_TEST = REPO / "tests" / "fixtures" / "NormalizationTest-15.1.0.txt"
HYPERION = REPO / "codegen" / "schema-dist" / "example" / "hyperion"
WID = "0192a000-aaaa-7bbb-8ccc-000000000001"


def refuses(reason: str, source: Any, **kw: Any) -> WorldFileError:
    with pytest.raises(WorldFileError) as info:
        read_world_file(source, **kw)
    assert info.value.reason == reason, f"expected {reason}, got {info.value.reason}: {info.value}"
    return info.value


def zip_of(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def world_json(**extra: Any) -> bytes:
    return encode({"id": WID, "name": "W", **extra})


def make_folder(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        target = root.joinpath(*rel.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# --- the fixture set -----------------------------------------------------------------------


def test_the_owworld_fixture_set_every_verdict_and_every_cause(tmp_path: Path) -> None:
    assert (FIXTURES / "verdicts.json").is_file(), f"no verdicts.json at {SET_ROOT} or under its fixtures/"
    doc = json.loads((FIXTURES / "verdicts.json").read_text(encoding="utf-8"))
    # The package may know a cause before the vendored set does (name_case, folder spec 4.8, until the serial that
    # vendors its cases); once the set lists it, AHEAD_OF_THE_SET is emptied at that repin, or this goes red.
    set_reasons = tuple(doc["reasons"])
    if set_reasons == REASONS:
        assert not AHEAD_OF_THE_SET or os.environ.get("OW_OWWORLD_FIXTURES"), (
            f"the vendored set now lists {AHEAD_OF_THE_SET}: empty AHEAD_OF_THE_SET"
        )
    else:
        assert set_reasons + AHEAD_OF_THE_SET == REASONS, "the set's causes are the package's, in the spec's order"
    assert doc["floor"] == {"entries": WORLD_FILE_MAX_ENTRIES, "bytes": WORLD_FILE_MAX_BYTES}
    assert doc["marker"] == WORLD_FILE_MEDIA_TYPE
    on_disk = sorted(p.name for p in FIXTURES.iterdir() if p.suffix in (".owworld", ".zip"))
    listed = sorted(v["file"] for v in doc["fixtures"] if v.get("status") != "not_generated")
    assert on_disk == listed, "the zips on disk and the verdicts listed"
    diffs: list[str] = []
    run = 0
    for v in doc["fixtures"]:
        if v.get("status") == "not_generated":
            continue
        run += 1
        got, reason = "accept", ""
        try:
            r = read_world_file(FIXTURES / v["file"])
            if v.get("strips"):
                key = v["strips"]
                if key in r.world or key in json.loads(r.entries["world.json"]):
                    got = "refuse"
            if v.get("roundtrip"):
                folder = r.to_folder(tmp_path / v["file"])
                # A private copy's dot-folder travels only when handed in (OW-7): hand in the one it has.
                dots = sorted({p.split("/")[0] for p in r.entries if p.startswith(".")})
                assert len(dots) <= 1, dots
                again = read_world_file(
                    world_file_bytes(folder, top_dir="abbey", private_dir=dots[0] if dots else None)
                )
                if again.entries != r.entries or list(again.entries) != list(r.entries):
                    got = "refuse"
        except WorldFileError as exc:
            got, reason = "refuse", exc.reason
        if got != v["reader"]:
            diffs.append(f"{v['file']}: expected {v['reader']}, got {got} {reason}")
        elif got == "refuse" and reason != v["reason"]:
            diffs.append(f"{v['file']}: {v['reason']} -> {reason}")
    print(f"the .owworld set: {run} fixtures run, {len(diffs)} disagreeing, from {FIXTURES}")
    for d in diffs:
        print(f"  disagrees: {d}")
    assert diffs == []
    # After the verdicts, so a red count never hides a disagreeing fixture.
    assert run == len(on_disk) == 133, f"the set holds {run} fixtures"  # serial 185: who wrote an element


# Serial 58's three cases (ruled 2026-10-24), named on their own: the deflate stream read to its
# declared end, and the U+11383 pair two names at Unicode 15.1.
SERIAL_58_CASES = {
    "fail-OW-14-deflate-early-end.owworld": "not_openable",
    "fail-OW-14-deflate-no-end.owworld": "not_openable",
    "pass-OW-18-nfc-unassigned.owworld": None,
}


@pytest.mark.parametrize("file", sorted(SERIAL_58_CASES))
def test_serial_58s_three_cases_the_deflate_stream_to_its_declared_end_and_the_nfc_pair(file: str) -> None:
    data = (FIXTURES / file).read_bytes()
    reason = SERIAL_58_CASES[file]
    if reason:
        refuses(reason, data)
    else:
        assert read_world_file(data).entries


def test_the_private_case_both_sides_of_the_writer(tmp_path: Path) -> None:
    """OW-8's private clause (§4.5 rule 11), the set's two-sided case: the source world rebuilt from
    the asked side (it carries every source file, each checked against ``sources.private``), written
    with the default and when asked, each equal entry for entry to its side's fixture and to neither
    of the two a conforming writer never emits. Entries, not zip bytes (one zlib build's)."""
    doc = json.loads((FIXTURES / "verdicts.json").read_text(encoding="utf-8"))
    source = doc["sources"]["private"]
    cases = {v["file"]: v for v in doc["fixtures"] if v.get("source") == "private"}
    assert sorted(cases) == [
        "fail-OW-8-private-manifest-rewritten.owworld",
        "fail-OW-8-private-partial.owworld",
        "pass-OW-8-private-asked.owworld",
        "pass-OW-8-private-left-out.owworld",
    ]
    assert all(v["role"] == "writer" for v in cases.values())
    side = {v.get("side"): read_world_file(FIXTURES / f).entries for f, v in cases.items() if v["writer"] == "accept"}
    never = [read_world_file(FIXTURES / f).entries for f, v in cases.items() if v["writer"] == "refuse"]
    assert set(side) == {"default", "asked"} and len(never) == 2

    asked = read_world_file(FIXTURES / "pass-OW-8-private-asked.owworld")
    assert {p: hashlib.sha256(b).hexdigest() for p, b in asked.entries.items()} == source["files"]
    src = asked.to_folder(tmp_path / "abbey")
    assert source["private"] == ["fold"] and any(p.startswith("records/fold/") for p in asked.entries)

    default = read_world_file(world_file_bytes(src, top_dir=source["top"])).entries
    carried = read_world_file(write_world_file(src, tmp_path / "a.owworld", include_private_records=True)).entries
    assert default == side["default"] and list(default) == list(side["default"])
    assert carried == side["asked"] and list(carried) == list(side["asked"])
    assert not any(p.startswith("records/fold/") for p in default), "the private directory left out whole"
    assert default["records/RECORDS.json"] == asked.entries["records/RECORDS.json"], "the manifest byte-exact"
    for bad in never:
        assert default != bad and carried != bad


def test_the_share_case_both_sides_of_the_writer(tmp_path: Path) -> None:
    """OW-23 (§4.8), the set's share case: the source world rebuilt from the copy's side (it carries every
    source file, each checked against ``sources.hidden``), written as a copy and as a share, each equal
    entry for entry to its side's fixture, the share to none of those a writer never makes, and its three
    lists of what stays home the case's own."""
    doc = json.loads((FIXTURES / "verdicts.json").read_text(encoding="utf-8"))
    source = doc["sources"]["hidden"]
    cases = [v for v in doc["fixtures"] if v.get("source") == "hidden" and v["role"] == "writer"]
    sides = {v["side"]: v for v in cases if v["writer"] == "accept"}
    never = [v["file"] for v in cases if v["writer"] == "refuse"]
    assert set(sides) == {"share", "copy"} and len(never) == len(cases) - 2 >= 7

    whole = read_world_file(FIXTURES / sides["copy"]["file"])
    assert {p: hashlib.sha256(b).hexdigest() for p, b in whole.entries.items()} == source["files"]
    src = whole.to_folder(tmp_path / "abbey")
    assert dict(read_world_file(world_file_bytes(src, top_dir=source["top"])).entries) == dict(whole.entries)

    told: dict[str, list[str]] = {"hidden": [], "unread": [], "media": []}
    share = read_world_file(
        world_file_bytes(
            src,
            top_dir=source["top"],
            include_hidden=False,
            hidden_left_out=told["hidden"],
            unread_left_out=told["unread"],
            media_left_out=told["media"],
        )
    ).entries
    assert dict(share) == dict(read_world_file(FIXTURES / sides["share"]["file"]).entries)
    assert told == sides["share"]["left_out"]
    for file in never:
        assert dict(share) != dict(read_world_file(FIXTURES / file).entries), file


def test_the_author_case_both_sides_of_the_writer(tmp_path: Path) -> None:
    """OW-26, who wrote an element: the source world rebuilt from the asked side (it carries every source file,
    each checked against ``sources.authored``), written as a copy, as a share and when asked. A file that lost a
    key is compared as values, since how a writer indents is its own; every other one by its bytes."""
    doc = json.loads((FIXTURES / "verdicts.json").read_text(encoding="utf-8"))
    source = doc["sources"]["authored"]
    cases = [v for v in doc["fixtures"] if v.get("source") == "authored" and v["role"] == "writer"]
    sides = {v["side"]: v["file"] for v in cases if v["writer"] == "accept"}
    never = [v["file"] for v in cases if v["writer"] == "refuse"]
    assert set(sides) == {"default", "asked"} and len(never) == len(cases) - 2 >= 3

    whole = read_world_file(FIXTURES / sides["asked"])
    assert {p: hashlib.sha256(b).hexdigest() for p, b in whole.entries.items()} == source["files"]
    src = whole.to_folder(tmp_path / "abbey")

    def held(entries: Mapping[str, bytes]) -> dict[str, Any]:
        return {p: json.loads(b) if p in source["bare"] else hashlib.sha256(b).hexdigest() for p, b in entries.items()}

    want = {**source["files"], **source["bare"]}
    assert held(read_world_file(FIXTURES / sides["default"]).entries) == want
    for share in (False, True):
        written = held(read_world_file(world_file_bytes(src, top_dir=source["top"], include_hidden=not share)).entries)
        if share:  # a share carries no picture that nothing in it names
            assert "media/a.png" not in written
            written["media/a.png"] = want["media/a.png"]
        assert written == want
        for file in never:
            assert written != held(read_world_file(FIXTURES / file).entries), file
    for share in (False, True):  # asked for: every file byte for byte, in a share too
        asked = world_file_bytes(src, top_dir=source["top"], include_hidden=not share, include_author_fields=True)
        gone = {"media/a.png"} if share else set()
        assert dict(read_world_file(asked).entries) == {p: b for p, b in whole.entries.items() if p not in gone}


def test_a_manifest_under_another_spelling_both_sides_of_the_writer(tmp_path: Path) -> None:
    """OW-8: ``records/records.json`` says nothing of what is private, so the writer makes no world file of that
    world, a copy or a share, and names the file; asked for the private records it goes through byte for byte."""
    doc = json.loads((FIXTURES / "verdicts.json").read_text(encoding="utf-8"))
    source = doc["sources"]["misnamed"]
    cases = {v["side"]: v for v in doc["fixtures"] if v.get("source") == "misnamed"}
    assert {s: v["writer"] for s, v in cases.items()} == {"default": "refuse", "asked": "accept"}
    whole = read_world_file(FIXTURES / cases["asked"]["file"])
    assert {p: hashlib.sha256(b).hexdigest() for p, b in whole.entries.items()} == source["files"]
    src = whole.to_folder(tmp_path / "abbey")
    for share in (False, True):
        with pytest.raises(WorldFileError) as refused:
            world_file_bytes(src, top_dir=source["top"], include_hidden=not share)
        assert refused.value.reason == "name_case" and source["misnamed"] in str(refused.value)
    asked = read_world_file(world_file_bytes(src, top_dir=source["top"], include_private_records=True))
    assert dict(asked.entries) == dict(whole.entries)


def test_a_manifest_cut_short_both_sides_of_the_writer(tmp_path: Path) -> None:
    """OW-8: a list nobody can read does not say that nothing is private, so the writer makes no world file, a copy
    or a share, and names the list; asked for the private records the world goes through byte for byte."""
    doc = json.loads((FIXTURES / "verdicts.json").read_text(encoding="utf-8"))
    source = doc["sources"]["cut"]
    cases = {v["side"]: v for v in doc["fixtures"] if v.get("source") == "cut"}
    assert {s: v["writer"] for s, v in cases.items()} == {"default": "refuse", "asked": "accept"}
    whole = read_world_file(FIXTURES / cases["asked"]["file"])
    assert {p: hashlib.sha256(b).hexdigest() for p, b in whole.entries.items()} == source["files"]
    src = whole.to_folder(tmp_path / "abbey")
    for share in (False, True):
        with pytest.raises(ValueError, match=r"RECORDS\.json"):
            world_file_bytes(src, top_dir=source["top"], include_hidden=not share)
    asked = read_world_file(world_file_bytes(src, top_dir=source["top"], include_private_records=True))
    assert dict(asked.entries) == dict(whole.entries)


def test_an_api_block_comes_out_beside_a_number_no_double_holds(tmp_path: Path) -> None:
    text = (
        '{"id":"01a2b49c-0000-7000-8000-000000000001","name":"W","api":{"api_key":"planted"},'
        '"came_in":{"seat":1},"x_n":9007199254740993}'
    )
    src = tmp_path / "w"
    src.mkdir()
    (src / "world.json").write_bytes(text.encode())
    for hidden, authors in ((True, False), (False, False), (True, True)):
        made = world_file_bytes(src, top_dir="w", include_hidden=hidden, include_author_fields=authors)
        with zipfile.ZipFile(io.BytesIO(made)) as z:
            out = z.read("w/world.json").decode()
        assert "planted" not in out and '"api"' not in out
        assert "9007199254740993" in out


def _members(path: Path) -> dict[str, bytes]:
    """An archive's own entries, read with zipfile and not with the reader under test, inside its top folder."""
    with zipfile.ZipFile(path) as z:
        return {n.split("/", 1)[1]: z.read(n) for n in z.namelist() if "/" in n and not n.endswith("/")}


def test_every_reader_cases_left_out_is_read(tmp_path: Path) -> None:
    """``left_out`` on a reader case names what the reader leaves out of what it holds, by reason. ``junk``
    (OW-4, serial 169) is checked here, path for path against the archive's own entries; ``too_deep``
    (OW-25) by the depth tests. A reason this test does not know fails, so a new one is never passed over."""
    doc = json.loads((FIXTURES / "verdicts.json").read_text(encoding="utf-8"))
    readers = [v for v in doc["fixtures"] if v["role"] == "reader" and v.get("left_out")]
    assert {k for v in readers for k in v["left_out"]} <= {"junk", "too_deep"}
    junk = [v for v in readers if "junk" in v["left_out"]]
    assert [v["file"] for v in junk] == ["pass-OW-4-junk-inside-records.owworld"]
    for v in junk:
        held = read_world_file(FIXTURES / v["file"]).entries
        members = _members(FIXTURES / v["file"])
        out = v["left_out"]["junk"]
        assert out and set(out) <= set(members), "every path left out is in the archive"
        assert not set(out) & set(held), "none of them is held"
        assert held == {p: b for p, b in members.items() if p not in out}, "everything else held byte for byte"


def test_the_junk_case_both_sides_of_the_writer(tmp_path: Path) -> None:
    """OW-4 (serial 169), the writer's side: the source world rebuilt from the reader case's own entries
    (read with zipfile, since the reader leaves the junk out; each checked against ``sources.junk``),
    written, and its entries, names and bytes, equal to the accepted fixture's and not to the refused
    one's. Compared on the archives' own entries: the reader would make the two sides look equal."""
    doc = json.loads((FIXTURES / "verdicts.json").read_text(encoding="utf-8"))
    source = doc["sources"]["junk"]
    cases = {v["file"]: v for v in doc["fixtures"] if v.get("source") == "junk"}
    assert sorted(cases) == [
        "fail-OW-4-junk-written.owworld",
        "pass-OW-4-junk-inside-records-written.owworld",
        "pass-OW-4-junk-inside-records.owworld",
    ]
    files = _members(FIXTURES / "pass-OW-4-junk-inside-records.owworld")
    assert {p: hashlib.sha256(b).hexdigest() for p, b in files.items()} == source["files"]
    assert set(source["junk"]) < set(files)
    src = make_folder(tmp_path / source["top"], files)
    write_world_file(src, tmp_path / "w.owworld", top_dir=source["top"])
    written = _members(tmp_path / "w.owworld")
    accept = [f for f, v in cases.items() if v["role"] == "writer" and v["writer"] == "accept"]
    refuse = [f for f, v in cases.items() if v["role"] == "writer" and v["writer"] == "refuse"]
    assert accept == ["pass-OW-4-junk-inside-records-written.owworld"] and refuse == ["fail-OW-4-junk-written.owworld"]
    assert written == _members(FIXTURES / accept[0])
    assert written == {p: b for p, b in files.items() if p not in source["junk"]}
    assert written != _members(FIXTURES / refuse[0])


def test_a_records_manifest_the_writer_cannot_read_refuses_unless_asked(tmp_path: Path) -> None:
    base = {"world.json": world_json(), "records/fold/spine.jsonl": b"{}\n", "records/lab/ledger.bin": b"L"}
    for name, manifest in (
        ("object", encode({"producer": "fold", "private": True})),
        ("array-of-strings", encode(["fold"])),
        ("not-json", b"[{"),
        ("nan", b'[{"producer": "fold", "x": NaN}]'),
        ("not-utf8", b'[{"producer": "f\xffold"}]'),
        ("bad-producer", encode([{"producer": "../lab", "private": True}])),
        ("no-producer", encode([{"private": True}])),
    ):
        folder = make_folder(tmp_path / name, {**base, "records/RECORDS.json": manifest})
        with pytest.raises(ValueError) as info:
            world_file_bytes(folder)
        assert not isinstance(info.value, WorldFileError), "a plain ValueError, not a thirteenth reader cause"
        assert "RECORDS.json" in str(info.value) and "include_private_records" in str(info.value), str(info.value)
        with pytest.raises(ValueError):
            write_world_file(folder, tmp_path / f"{name}.owworld")
        assert not (tmp_path / f"{name}.owworld").exists()
        entries = read_world_file(world_file_bytes(folder, include_private_records=True)).entries
        assert entries["records/RECORDS.json"] == manifest
        assert "records/fold/spine.jsonl" in entries and "records/lab/ledger.bin" in entries


def test_only_the_json_boolean_true_marks_records_private(tmp_path: Path) -> None:
    entries: list[dict[str, Any]] = [
        {"producer": "fold", "private": True},
        {"producer": "text", "private": "true"},
        {"producer": "one", "private": 1},
        {"producer": "no", "private": False},
        {"producer": "lab"},
    ]
    files = {f"records/{e['producer']}/a.bin": b"x" for e in entries}
    folder = make_folder(tmp_path / "f", {"world.json": world_json(), "records/RECORDS.json": encode(entries), **files})
    got = read_world_file(world_file_bytes(folder)).entries
    assert sorted(p for p in got if p.startswith("records/")) == [
        "records/RECORDS.json",
        "records/lab/a.bin",
        "records/no/a.bin",
        "records/one/a.bin",
        "records/text/a.bin",
    ]
    assert got["records/RECORDS.json"] == encode(entries)


def test_a_private_producer_matches_its_directory_by_the_fold(tmp_path: Path) -> None:
    # On a disk that ignores case, `Fold` names `fold`: an exact match would let it travel.
    # A decomposed é in the manifest names the composed directory the same way (NFC first).
    decomposed, composed = "cafe" + chr(0x301), "caf" + chr(0xE9)
    entries = [{"producer": "Fold", "private": True}, {"producer": decomposed, "private": True}, {"producer": "lab"}]
    files = {"records/fold/a.bin": b"x", f"records/{composed}/n.txt": b"y", "records/lab/a.bin": b"z"}
    folder = make_folder(tmp_path / "f", {"world.json": world_json(), "records/RECORDS.json": encode(entries), **files})
    got = read_world_file(world_file_bytes(folder)).entries
    assert sorted(p for p in got if p.startswith("records/")) == ["records/RECORDS.json", "records/lab/a.bin"]


# --- the fold (OW-18) ------------------------------------------------------------------------


def test_the_fold_is_casefolding_15_1_c_and_s_rows_for_every_code_point() -> None:
    table: dict[int, int] = {}
    for line in CASE_FOLDING.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([0-9A-F]+); ([CS]); ([0-9A-F]+);", line)
        if m:
            table[int(m.group(1), 16)] = int(m.group(3), 16)
    assert len(table) == 1457, "the C and S rows of 15.1"
    wrong = []
    for c in range(0x110000):
        if 0xD800 <= c <= 0xDFFF:
            continue
        got = ord(simple_case_fold(chr(c)))
        if got != table.get(c, c):
            wrong.append(f"U+{c:04X} -> U+{got:04X}")
    assert wrong[:20] == [], f"{len(wrong)} code points fold otherwise than the table says"
    # Simple, not full: sharp s stays apart from ss (str.casefold would join them), dotless i from i.
    assert simple_case_fold(chr(0xDF)) == chr(0xDF)
    assert simple_case_fold(chr(0x131)) == chr(0x131)
    assert simple_case_fold("Map" + chr(0x3A3)) == "map" + chr(0x3C3)


def test_the_generated_fold_table_is_current() -> None:
    sys.path.insert(0, str(REPO / "codegen"))
    try:
        generate_casefold = importlib.import_module("generate_casefold")  # codegen/ is no package: found by path
    finally:
        sys.path.pop(0)
    expected = generate_casefold.render(generate_casefold.rows(CASE_FOLDING.read_text(encoding="utf-8")))
    assert (REPO / "src" / "onlyworlds" / "_casefold.py").read_text(encoding="utf-8") == expected


# --- the NFC before the fold (OW-18, serial 57) ------------------------------------------------


def test_the_nfc_is_unicode_15_1_on_every_line_of_normalization_test() -> None:
    data = NORMALIZATION_TEST.read_bytes()
    assert hashlib.sha256(data).hexdigest() == "871238e37e3be0696ec2bd0891119a041b052da1a84485eda05a5438724b223e"
    part, lines, wrong = "", 0, []
    listed: set[int] = set()
    for line in data.decode("utf-8").splitlines():
        if line.startswith("@Part"):
            part = line.split()[0]
            continue
        if not line or line.startswith("#"):
            continue
        c = ["".join(chr(int(h, 16)) for h in col.split()) for col in line.split(";")[:5]]
        lines += 1
        if part == "@Part1":
            listed.add(ord(c[0]))
        # The file's NFC invariants: c2 == NFC(c1) == NFC(c2) == NFC(c3), c4 == NFC(c4) == NFC(c5).
        for source, want in ((0, 1), (1, 1), (2, 1), (3, 3), (4, 3)):
            got = nfc(c[source])
            if got != c[want]:
                wrong.append(f"line {lines}: NFC(c{source + 1}) is {got.encode('unicode_escape')!r}")
    assert lines == 19074, "the test lines of NormalizationTest 15.1"
    assert wrong[:20] == [], f"{len(wrong)} disagreements with NormalizationTest-15.1.0.txt"
    # And the file's rule for the rest: every code point Part 1 does not list is its own NFC.
    moved = [f"U+{c:04X}" for c in range(0x110000) if c not in listed and nfc(chr(c)) != chr(c)]
    assert moved[:20] == [], f"{len(moved)} code points outside Part 1 change under NFC"


# The 20 code points Unicode 16.0 assigns with a canonical decomposition and 15.1 leaves unassigned
# (measured): Todhri, Tulu-Tigalari, Gurung Khema, Kirat Rai.
UNASSIGNED_IN_15_1 = {
    0x105C9: (0x105D2, 0x0307),
    0x105E4: (0x105DA, 0x0307),
    0x11383: (0x11382, 0x113C9),
    0x11385: (0x11384, 0x113BB),
    0x1138E: (0x1138B, 0x113C2),
    0x11391: (0x11390, 0x113C9),
    0x113C5: (0x113C2, 0x113C2),
    0x113C7: (0x113C2, 0x113B8),
    0x113C8: (0x113C2, 0x113C9),
    0x16121: (0x1611E, 0x1611E),
    0x16122: (0x1611E, 0x16129),
    0x16123: (0x1611E, 0x1611F),
    0x16124: (0x16129, 0x1611F),
    0x16125: (0x1611E, 0x16120),
    0x16126: (0x16121, 0x1611F),
    0x16127: (0x16122, 0x1611F),
    0x16128: (0x16121, 0x16120),
    0x16D68: (0x16D67, 0x16D67),
    0x16D69: (0x16D63, 0x16D67),
    0x16D6A: (0x16D69, 0x16D67),
}


def test_the_nfc_is_the_pinned_one_not_the_interpreters() -> None:
    # On Unicode 16.0 (Python 3.14) unicodedata joins each pair; at 15.1 they are two names.
    joined_here = int(unicodedata.unidata_version.split(".")[0]) >= 16
    for composite, parts in UNASSIGNED_IN_15_1.items():
        one, two = chr(composite), "".join(map(chr, parts))
        assert nfc(one) == one and nfc(two) == two, f"U+{composite:04X}"
        if joined_here:
            assert unicodedata.normalize("NFC", two) == one, (
                f"U+{composite:04X} under Unicode {unicodedata.unidata_version}"
            )
        read_world_file(zip_of({"w/world.json": world_json(), f"w/media/{one}.png": b"1", f"w/media/{two}.png": b"2"}))
    # What 15.1 assigns still joins, Hangul by arithmetic included.
    for one, two in ((chr(0x1EC7), "ệ"), (chr(0xD55C), "한")):
        refuses("collision", zip_of({"w/world.json": world_json(), f"w/media/{one}": b"1", f"w/media/{two}": b"2"}))


def test_the_generated_nfc_tables_are_current() -> None:
    sys.path.insert(0, str(REPO / "codegen"))
    try:
        generate_nfc = importlib.import_module("generate_nfc")  # codegen/ is no package: found by path
    finally:
        sys.path.pop(0)
    expected, _ = generate_nfc.build()
    assert (REPO / "src" / "onlyworlds" / "_nfc.py").read_text(encoding="utf-8") == expected


# --- the reader --------------------------------------------------------------------------------


def test_reads_a_world_in_one_folder_entries_in_code_point_order() -> None:
    astral, fullwidth = chr(0x1F600), chr(0xFF21)
    zf = zip_of(
        {
            "w/world.json": world_json(),
            f"w/media/{astral}.png": b"A",
            f"w/media/{fullwidth}.png": b"B",
            "w/elements/character/a.json": b"{}",
        }
    )
    r = read_world_file(zf)
    assert (r.world_id, r.name, r.top) == (WID, "W", "w")
    # UTF-16 order would put the astral name first; the spec's order is the code point's (OW-13).
    assert list(r.entries) == [
        "elements/character/a.json",
        f"media/{fullwidth}.png",
        f"media/{astral}.png",
        "world.json",
    ]


def test_a_world_at_the_root_and_a_name_it_does_not_have() -> None:
    r = read_world_file(zip_of({"world.json": encode({"id": WID}), "elements/character/a.json": b"{}"}))
    assert (r.top, r.name) == (None, "")


def test_the_api_block_is_stripped_and_never_returned_otherwise_the_bytes_are_kept() -> None:
    linked = encode({"id": WID, "name": "L", "api": {"world_id": "srv", "api_key": "ow_w_secret"}, "x": 1})
    r = read_world_file(zip_of({"l/world.json": linked}))
    assert r.world == {"id": WID, "name": "L", "x": 1}
    assert b"ow_w_secret" not in r.entries["world.json"]
    assert r.entries["world.json"] == encode({"id": WID, "name": "L", "x": 1})
    odd = ('{"name":"Kept as is","id":"' + WID + '"}').encode()
    assert read_world_file(zip_of({"w/world.json": odd})).entries["world.json"] == odd


def test_the_budget_by_count_and_by_declared_size_and_skip_still_counts() -> None:
    zf = zip_of({"w/world.json": world_json(), "w/.atlas/a": b"1", "w/.atlas/b": b"2"})
    refuses("too_many", zf, max_entries=2, skip=lambda p: p.startswith(".atlas/"))
    refuses("too_big", zf, max_bytes=len(world_json()))
    r = read_world_file(zf, skip=lambda p: p.startswith(".atlas/"))
    assert list(r.entries) == ["world.json"]


def test_not_a_zip_and_a_cut_short_zip() -> None:
    refuses("not_openable", b"just some text")
    refuses("not_openable", b"")
    whole = zip_of({"w/world.json": world_json()})
    refuses("not_openable", whole[:-30])


def test_to_folder_writes_every_entry_byte_for_byte_and_never_over_a_folder(tmp_path: Path) -> None:
    r = read_world_file(zip_of({"w/world.json": world_json(), "w/records/lab/.cursor": b"7", "w/media/a.png": b"P"}))
    out = r.to_folder(tmp_path / "out")
    assert tree(out) == r.entries
    with pytest.raises(FileExistsError):
        r.to_folder(out)
    assert [p.name for p in tmp_path.iterdir()] == ["out"], "no temp directory left behind"
    forged = WorldFile(world_id=WID, name="W", world={}, entries={"../evil.json": b"x", "world.json": b"{}"})
    with pytest.raises(WorldFileError) as info:
        forged.to_folder(tmp_path / "forged")
    assert info.value.reason == "unsafe_path"
    assert not (tmp_path / "evil.json").exists() and not (tmp_path / "forged").exists()


# A dot-folder is never a world, wherever it sits: OW-5 does not look under one. The same five
# cases, in the same order, are in the npm SDK's test/world-file.test.mjs.
ABBEY = "0192a000-aaaa-7bbb-8ccc-0000000000ab"
ADA = "0192a000-aaaa-7bbb-8ccc-0000000000a1"
ELSEWHERE = encode({"id": "0192a000-aaaa-7bbb-8ccc-0000000000ef", "name": "Elsewhere"})


def abbey_tree(more: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """Abbey's world folder, path -> bytes: its world.json, one character, and ``more``."""
    return {
        "world.json": encode({"id": ABBEY, "name": "Abbey"}),
        "elements/character/ada.json": encode({"id": ADA, "name": "Ada"}),
        **(more or {}),
    }


def abbey_zip(files: dict[str, bytes]) -> bytes:
    """The tree zipped under one top-level folder ``abbey/``, built here: the writer never emits a
    dot-folder unprompted."""
    return zip_of({f"abbey/{rel}": data for rel, data in files.items()})


def folder_view(root: Path) -> dict[str, Any]:
    """What ``read_folder`` makes of a folder, every path relative to it."""
    folder = read_folder(root)

    def rel(p: Path) -> str:
        return p.relative_to(root).as_posix()

    return {
        "world": folder.world,
        "elements": sorted(
            (el.layout, rel(el.path), el.id, el.type, encode(el.body)) for el in folder.all_elements().values()
        ),
        "skipped": [(rel(s.path), s.reason) for s in folder.skipped],
        "duplicates": [(d.id, rel(d.kept), rel(d.ignored)) for d in folder.duplicates],
        "ignored_dirs": [rel(p) for p in folder.ignored_dirs],
    }


def reads_as_its_folder(files: dict[str, bytes], tmp_path: Path) -> None:
    """The file is accepted as abbey, carries every entry, and reads to exactly what the folder reads to."""
    r = read_world_file(abbey_zip(files))
    assert (r.world_id, r.name, r.top) == (ABBEY, "Abbey", "abbey")
    assert list(r.entries) == sorted(files)
    from_file = folder_view(r.to_folder(tmp_path / "from-file"))
    assert [e[1] for e in from_file["elements"]] == ["elements/character/ada.json"]
    assert from_file == folder_view(make_folder(tmp_path / "folder", files))


def test_ow5_a_tools_world_json_in_a_dot_folder_at_the_root_is_no_second_world(tmp_path: Path) -> None:
    reads_as_its_folder(
        abbey_tree({".atlas/world.json": ELSEWHERE, ".atlas/world-prefs.json": encode({"zoom": 2})}), tmp_path
    )


def test_ow5_a_dot_folder_deeper_in_the_world_is_no_second_world_either(tmp_path: Path) -> None:
    reads_as_its_folder(abbey_tree({"elements/character/.trash/world.json": ELSEWHERE}), tmp_path)


def test_ow5_a_name_that_is_dots_and_more_is_a_dot_folder_name(tmp_path: Path) -> None:
    reads_as_its_folder(abbey_tree({"..atlas/world.json": ELSEWHERE}), tmp_path)


def test_ow5_still_refused_each_by_its_own_reason() -> None:
    refuses("more_than_one", abbey_zip(abbey_tree({"inner/world.json": ELSEWHERE})))
    refuses("unsafe_path", abbey_zip(abbey_tree({"inner/.atlas/../world.json": ELSEWHERE})))
    refuses("unsafe_path", abbey_zip(abbey_tree({".atlas/./world.json": ELSEWHERE})))
    # Only a folder's name counts: the dot-folder beside it is skipped, inner/world.json is not, and a
    # dot file is no folder.
    for beside in ({"inner/.hidden/world.json": ELSEWHERE}, {"inner/.hidden": b"x"}):
        error = refuses("more_than_one", abbey_zip(abbey_tree({**beside, "inner/world.json": ELSEWHERE})))
        assert str(error) == "A second world.json sits inside the world: abbey/inner/world.json."


def test_ow5_records_is_still_excepted() -> None:
    r = read_world_file(abbey_zip(abbey_tree({"records/lab/world.json": ELSEWHERE})))
    assert r.world_id == ABBEY
    assert list(r.entries) == ["elements/character/ada.json", "records/lab/world.json", "world.json"]


# --- the writer --------------------------------------------------------------------------------


def central(data: bytes) -> list[zipfile.ZipInfo]:
    return zipfile.ZipFile(io.BytesIO(data)).infolist()


def test_marker_first_and_stored_1980_stamps_utf8_byte_order_json_deflated(tmp_path: Path) -> None:
    astral, fullwidth = chr(0x1F600), chr(0xFF21)
    folder = make_folder(
        tmp_path / "anything",
        {
            "world.json": world_json(),
            f"media/{astral}.png": b"A",
            "elements/character/b.json": b"{}",
            f"media/{fullwidth}.png": b"B",
            "elements/character/a.json": b"{}",
        },
    )
    data = world_file_bytes(folder, top_dir="w")
    cd = central(data)
    assert [e.filename for e in cd] == [
        "mimetype",
        "w/elements/character/a.json",
        "w/elements/character/b.json",
        f"w/media/{fullwidth}.png",
        f"w/media/{astral}.png",
        "w/world.json",
    ]
    marker = cd[0]
    assert (marker.header_offset, marker.compress_type, marker.extra) == (0, zipfile.ZIP_STORED, b"")
    assert data[30 : 30 + 8] == b"mimetype"
    assert data[38 : 38 + len(WORLD_FILE_MEDIA_TYPE)] == WORLD_FILE_MEDIA_TYPE.encode()
    assert all(e.date_time == (1980, 1, 1, 0, 0, 0) for e in cd)
    assert [e.compress_type for e in cd] == [0, 8, 8, 0, 0, 8]
    assert all(e.flag_bits & 0x0800 for e in cd if not e.filename.isascii()), "non-ASCII names carry the UTF-8 flag"
    assert all(e.external_attr == 0o100644 << 16 and e.create_system == 3 for e in cd), "a regular file, on any host"


def test_the_same_folder_twice_gives_the_same_bytes_wherever_it_sits(tmp_path: Path) -> None:
    a = shutil.copytree(HYPERION, tmp_path / "a" / "hyperion")
    b = shutil.copytree(HYPERION, tmp_path / "somewhere-else")
    first = world_file_bytes(a)
    assert world_file_bytes(a) == first
    assert world_file_bytes(b) == first, "the top folder comes from world.json, never from the folder's path"
    written = write_world_file(a, tmp_path / "h.owworld")
    assert written.read_bytes() == first
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "h.owworld", "somewhere-else"], "no temp file left"


def test_round_trip_folder_to_archive_to_folder_every_file_byte_equal(tmp_path: Path) -> None:
    src = shutil.copytree(HYPERION, tmp_path / "src")
    r = read_world_file(write_world_file(src, tmp_path / "h.owworld", include_author_fields=True))
    back = r.to_folder(tmp_path / "back")
    assert tree(back) == tree(src)
    a, b = read_folder(src), read_folder(back)
    assert a.world == b.world
    assert {k: v.body for k, v in a.elements.items()} == {k: v.body for k, v in b.elements.items()}
    assert r.top == f"{slugify(r.name) or 'world'}-{r.world_id[:8]}", "Atlas and Lantern's <slug>-<id8>"


def test_only_world_json_and_the_parts_travel_and_a_handed_dot_folder(tmp_path: Path) -> None:
    folder = make_folder(
        tmp_path / "f",
        {
            "world.json": world_json(),
            "elements/character/a.json": b"{}",
            "spatial/map/m.json": b"{}",
            "media/a.png": b"P",
            "records/lab/world.json": encode({"id": "lab"}),
            "records/lab/.hidden": b"kept",
            "records/lab/x.meta": b"kept",
            ".atlas/charts.json": b"[]",
            ".git/HEAD": b"no",
            "README.md": b"# no",
            "notes/todo.txt": b"no",
            "media/.DS_Store": b"no",
            "media/a.png.meta": b"no",
            "elements/.cache/x.json": b"no",
        },
    )
    portable = read_world_file(world_file_bytes(folder))
    assert list(portable.entries) == [
        "elements/character/a.json",
        "media/a.png",
        "records/lab/.hidden",
        "records/lab/world.json",
        "records/lab/x.meta",
        "spatial/map/m.json",
        "world.json",
    ]
    private = read_world_file(world_file_bytes(folder, private_dir=".atlas"))
    assert next(iter(private.entries)) == ".atlas/charts.json"
    assert ".git/HEAD" not in private.entries
    with pytest.raises(ValueError):
        world_file_bytes(folder, private_dir="atlas")


def test_ow4_the_writer_never_emits_the_three_operating_system_names(tmp_path: Path) -> None:
    folder = make_folder(
        tmp_path / "j",
        {
            "world.json": world_json(),
            "elements/character/a.json": b"{}",
            "elements/character/Thumbs.db": b"os",
            "media/a.png": b"P",
            "media/Thumbs.db": b"os",
            "media/.DS_Store": b"os",
            "records/lab/data.json": b'{"a":1}',
            "records/lab/Thumbs.db": b"os",
            "records/lab/.DS_Store": b"os",
            "records/lab/__MACOSX/x": b"os",
            "records/Thumbs.db/x.json": b"os",
            ".atlas/.DS_Store": b"os",
            ".atlas/charts.json": b"[]",
        },
    )
    # The entries' own names: a read back cannot show this, since the reader ignores the three names too.
    names = zipfile.ZipFile(io.BytesIO(world_file_bytes(folder, private_dir=".atlas"))).namelist()
    assert [n.split("/", 1)[1] for n in names if n != "mimetype"] == [
        ".atlas/charts.json",
        "elements/character/a.json",
        "media/a.png",
        "records/lab/data.json",
        "world.json",
    ]
    # Compared as written, with no folding: a name that only folds to one of the three travels.
    near = make_folder(tmp_path / "n", {"world.json": world_json(), "records/lab/thumbs.db": b"os"})
    near_names = zipfile.ZipFile(io.BytesIO(world_file_bytes(near))).namelist()
    assert any(n.endswith("/records/lab/thumbs.db") for n in near_names)


def test_world_json_travels_verbatim_provenance_included_and_api_never(tmp_path: Path) -> None:
    raw = encode(
        {
            "id": WID,
            "name": "W",
            "format_version": "0.3.9",
            "producer": {"tool": "atlas", "version": "1.0.0", "input": "bare"},
            "source": {"server": "https://www.onlyworlds.com", "world": WID, "at": "2026-10-01T00:00:00Z"},
        }
    )
    r = read_world_file(world_file_bytes(make_folder(tmp_path / "v", {"world.json": raw})))
    assert r.entries["world.json"] == raw
    linked = encode({"id": WID, "name": "L", "producer": {"tool": "x"}, "api": {"world_id": WID, "api_key": "k"}})
    data = world_file_bytes(make_folder(tmp_path / "l", {"world.json": linked}))
    assert b'"api_key"' not in zipfile.ZipFile(io.BytesIO(data)).read("l-0192a000/world.json")
    assert read_world_file(data).world == {"id": WID, "name": "L", "producer": {"tool": "x"}}


def test_the_writer_refuses(tmp_path: Path) -> None:
    def wr(folder: Path, reason: str, **kw: Any) -> None:
        with pytest.raises(WorldFileError) as info:
            world_file_bytes(folder, **kw)
        assert info.value.reason == reason, str(info.value)

    ok = make_folder(tmp_path / "ok", {"world.json": world_json()})
    wr(make_folder(tmp_path / "none", {"elements/character/a.json": b"{}"}), "not_a_world")
    wr(make_folder(tmp_path / "broken", {"world.json": b'{ "id": "x", "api": {"api_key": "s"} broken'}), "not_a_world")
    wr(make_folder(tmp_path / "noid", {"world.json": encode({"name": "no id"})}), "not_a_world")
    wr(ok, "unsafe_path", top_dir="../w")
    wr(ok, "unsafe_path", top_dir="a/b")
    wr(ok, "unsafe_path", top_dir="mimetype")  # the marker's name: a file and a folder
    wr(ok, "collision", top_dir="MimeType")
    wr(ok, "name", top_dir="w.")
    wr(ok, "name", top_dir="aux")


@pytest.mark.skipif(sys.platform == "win32", reason="NTFS cannot hold the two names (or the name) to begin with")
def test_the_writer_refuses_what_a_case_sensitive_disk_can_hold(tmp_path: Path) -> None:
    for files, reason in (
        ({"media/A.png": b"1", "media/a.png": b"2"}, "collision"),
        (
            {"media/caf" + unicodedata.normalize("NFD", chr(0xE9)) + ".png": b"1", "media/caf\xe9.png": b"2"},
            "collision",
        ),
        ({"media/aux.png": b"1"}, "name"),
        ({"media/a\\b.png": b"1"}, "unsafe_path"),
    ):
        folder = make_folder(tmp_path / reason / str(len(files)), {"world.json": world_json(), **files})
        with pytest.raises(WorldFileError) as info:
            world_file_bytes(folder)
        assert info.value.reason == reason


@pytest.mark.skipif(not hasattr(os, "symlink") or sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_the_writer_refuses_a_link_where_a_carried_file_would_be(tmp_path: Path) -> None:
    folder = make_folder(tmp_path / "f", {"world.json": world_json()})
    (tmp_path / "secret").write_bytes(b"s")
    (folder / "media").mkdir()
    os.symlink(tmp_path / "secret", folder / "media" / "s.png")
    with pytest.raises(WorldFileError) as info:
        world_file_bytes(folder)
    assert info.value.reason == "link"


# --- hidden elements: kept in a copy, left out of a share (folder format §4.8; as ruled)


def test_a_hidden_element_travels_byte_for_byte_unless_the_file_is_a_share(tmp_path: Path) -> None:
    secret = b'{\n  "id": "c-2",\n  "name": "Cy",\n  "hidden": true\n}\n'
    files = {
        "world.json": world_json(),
        "elements/character/ann--c-1.json": encode(
            {"id": "c-1", "name": "Ann", "friends": ["c-2"], "description": "media/hidden.json"}
        ),
        "elements/character/cy--c-2.json": secret,
        "elements/character/dee--c-3.json": encode({"id": "c-3", "name": "Dee", "hidden": False}),
        "spatial/pin/p--p-1.json": encode({"id": "p-1", "name": "P", "hidden": True}),
        "elements/character/notes.json": b"[1, 2]",  # not an element object: a copy carries it, a share cannot read it
        "media/hidden.json": encode({"hidden": True}),  # not an element file; an open element names it
    }
    src = make_folder(tmp_path / "w", files)
    kept = read_world_file(world_file_bytes(src)).entries
    assert kept["elements/character/cy--c-2.json"] == secret and len(kept) == len(files)
    left: list[str] = []
    unread: list[str] = []
    share = world_file_bytes(src, include_hidden=False, hidden_left_out=left, unread_left_out=unread)
    assert left == ["elements/character/cy--c-2.json", "spatial/pin/p--p-1.json"]
    assert unread == ["elements/character/notes.json"]  # listed apart from the hidden (since 0.144.0; carried before)
    entries = read_world_file(share).entries
    assert set(kept) - set(entries) == {*left, *unread}
    assert all(entries[p] == kept[p] for p in entries), "nothing else rewritten"
    assert b'"c-2"' in entries["elements/character/ann--c-1.json"]  # the link id dangles, as ruled
    assert world_file_bytes(src, include_hidden=False) == share and world_file_bytes(src) == world_file_bytes(src)
    again: list[str] = []
    again_unread: list[str] = []
    written = write_world_file(
        src, tmp_path / "share.owworld", include_hidden=False, hidden_left_out=again, unread_left_out=again_unread
    )
    assert written.read_bytes() == share and again == left and again_unread == unread


def _shared(folder: Path) -> tuple[set[str], list[str], list[str]]:
    """A share of the folder: the paths it carries beside world.json, the hidden left out, the unread left out."""
    left: list[str] = []
    unread: list[str] = []
    data = world_file_bytes(folder, include_hidden=False, hidden_left_out=left, unread_left_out=unread)
    return set(read_world_file(data).entries) - {"world.json"}, left, unread


def test_a_share_carries_under_the_element_folders_only_what_the_reader_serves(tmp_path: Path) -> None:
    """Ruled 2026-11-23: on a share nothing under elements/ or spatial/ travels except a file read as an
    element with no mark, and "read as an element" is the folder reader's own verdict. A file that holds
    a mark is unread too when the reader does not serve it. The npm SDK's test holds the same list."""
    marked = {"name": "H", "hidden": True, "changed_by": "m-1"}
    plain = {"name": "P", "changed_by": "m-1"}
    unread: dict[str, bytes] = {
        # Cut short, not UTF-8, not an object.
        "elements/character/broken.json": b'{"id": "x", "hidden": true',
        "elements/character/latin.json": bytes([0x7B, 0x22, 0xE9, 0x22, 0x3A, 0x31, 0x7D]),
        "elements/character/list.json": b'[{"hidden": true}]',
        # The extension in another spelling, another extension, a swap file.
        "spatial/pin/cut.JSON": b'{"id": "p"',
        "elements/map/M.JSON": encode({"id": "M", **marked}),
        "elements/map/N.JSON": encode({"id": "N", **plain}),
        "elements/character/notes.txt": encode({"id": "t", **marked}),
        "spatial/pin/notes.txt": encode({"id": "t2", **marked}),
        "elements/character/x.json.crswap": encode({"id": "sw", **marked}),
        # Deeper than a type folder (a hidden element's file moved into old/ by hand), directly under
        # elements/, and in a folder that is no type or no legacy type.
        "elements/character/old/s.json": encode({"id": "s", **marked}),
        "elements/top.json": encode({"id": "top", **marked}),
        "elements/widgets/w.json": encode({"id": "w", **marked}),
        "elements/Relation/c.json": encode({"id": "C", **plain}),
        "spatial/character/x.json": encode({"id": "sc", **plain}),
        # No id: absent, empty, not a string; with a mark and without.
        "elements/character/noid-h.json": encode(marked),
        "elements/character/noid.json": encode(plain),
        "elements/character/empty-id.json": encode({"id": "", **plain}),
        "elements/character/number-id.json": encode({"id": 7, **plain}),
        # Text after the one JSON value.
        "elements/character/two.json": b'{"id": "c-9"} {"hidden": true}',
        "elements/character/tail.json": b'{"id": "c-8"} x',
        # An id two files hold travels in neither, in either order and across the two layouts.
        "elements/event/t1-first.json": encode({"id": "t1", **marked}),
        "elements/event/t1-second.json": encode({"id": "t1", **plain}),
        "elements/event/t2-first.json": encode({"id": "t2", **plain}),
        "elements/event/t2-second.json": encode({"id": "t2", **marked}),
        "elements/pin/both.json": encode({"id": "b1", **marked}),
        "spatial/pin/both.json": encode({"id": "b1", **plain}),
    }
    control = {"world.json": world_json(), "elements/character/a.json": encode({"id": "a"})}
    whole = make_folder(tmp_path / "whole", {**control, **unread})
    assert _shared(whole) == ({"elements/character/a.json"}, [], sorted(unread))
    # One at a time too, so no file's verdict rests on another's (the pairs go together).
    paths = list(unread)
    groups = [[p] for p in paths[:20]] + [paths[20:22], paths[22:24], paths[24:26]]
    assert sum(len(g) for g in groups) == len(unread) == 26
    for n, group in enumerate(groups):
        alone = make_folder(tmp_path / f"alone-{n}", {"world.json": world_json(), **{p: unread[p] for p in group}})
        assert _shared(alone) == (set(), [], sorted(group)), group
    # A copy carries each of them byte for byte. One that leaves author fields out carries them all too,
    # and removes them from every one that is one JSON object by the reader's own JSON rules, read as
    # an element or not (since 0.150.1: the folder spec's guidance; 0.145.0 to 0.150.0 kept them); a file
    # that is no such object travels byte for byte.
    copy = read_world_file(world_file_bytes(whole, include_author_fields=True)).entries
    assert all(copy[p] == data for p, data in unread.items())
    assert set(copy) == {*control, *unread}
    not_objects = {
        "elements/character/broken.json",
        "elements/character/latin.json",
        "elements/character/list.json",
        "spatial/pin/cut.JSON",
        "elements/character/two.json",
        "elements/character/tail.json",
    }
    assert not_objects <= set(unread)
    bare = read_world_file(world_file_bytes(whole)).entries
    assert set(bare) == {*control, *unread}
    for p, data in unread.items():
        if p in not_objects:
            assert bare[p] == data, p
            continue
        rest = json.loads(data)
        assert rest.pop("changed_by") == "m-1", p
        assert bare[p] == encode(rest), f"{p}: the file the reader passed over loses its author field"
    # Kept: a null mark, a nested mark, whitespace after the value, a byte order mark, hidden: true
    # outside the element folders, and one UUID in two spellings, which is two ids, each judged by its own mark.
    keep: dict[str, bytes] = {
        "elements/character/n.json": encode({"id": "n", "hidden": None}),
        "elements/character/deep.json": encode({"id": "d", "x_meta": {"hidden": True, "file": "media/m.json"}}),
        "elements/character/space.json": b'{"id": "sp"} \n\t\r\n',
        "elements/character/bom.json": b"\xef\xbb\xbf" + b'{"id": "bom"}',
        "elements/trait/lower.json": encode({"id": "abcdef00-0000-4000-8000-00000000000a"}),
        "media/m.json": encode({"hidden": True}),
        "records/lab/r.json": encode({"hidden": True}),
    }
    kept = make_folder(tmp_path / "kept", {"world.json": world_json(), **keep})
    assert _shared(kept) == (set(keep), [], [])
    upper = "elements/trait/UPPER.json"
    (kept / upper).write_bytes(encode({"id": "ABCDEF00-0000-4000-8000-00000000000A", "hidden": True}))
    assert _shared(kept) == (set(keep), [upper], []), "another spelling is another id"


# --- author fields: which member and which tool wrote each element, left out of a file handed on

# The same bytes as the npm SDK's test/fixtures/author-fields.fixture.json (both suites hold its sha256).
AUTHOR_FIXTURE = REPO / "tests" / "fixtures" / "author-fields.fixture.json"
AUTHOR_FIXTURE_SHA256 = "9d038a6b46656c10514fc51f1aad0392af7f2f2115c97ac4e7c5b03f2508ac75"
AUTHOR_CASES = 11
AUTHOR_FIELDS = ["created_by", "changed_by", "changed_via", "changed_client", "doors", "came_in"]


def author_cases() -> list[dict[str, Any]]:
    data = AUTHOR_FIXTURE.read_bytes()
    assert hashlib.sha256(data).hexdigest() == AUTHOR_FIXTURE_SHA256
    doc = json.loads(data.decode("utf-8"))
    assert doc["fields"] == AUTHOR_FIELDS
    assert len(doc["cases"]) == AUTHOR_CASES
    cases: list[dict[str, Any]] = doc["cases"]
    return cases


def test_the_author_fields_are_the_standards() -> None:
    """The list is the one ``server_fields.json`` gives the kind ``author``, so a key it gains is left out too."""
    data = json.loads((REPO / "codegen" / "schema-dist" / "server_fields.json").read_text(encoding="utf-8"))
    assert [e["name"] for e in data["server_fields"] if e["kind"] == "author"] == AUTHOR_FIELDS == list(_AUTHOR)


def test_author_fields_every_case_of_the_shared_fixture(tmp_path: Path) -> None:
    """Left out by default, every file byte for byte when asked; the npm SDK runs the same file."""
    for n, case in enumerate(author_cases()):
        files = {rel: text.encode("utf-8") for rel, text in case["files"].items()}
        src = make_folder(tmp_path / str(n), files)
        default = read_world_file(world_file_bytes(src)).entries
        assert {rel: b.decode("utf-8") for rel, b in default.items()} == case["default"], case["name"]
        changed = [rel for rel in files if default[rel] != files[rel] and rel != "world.json"]
        assert len(changed) == case["stripped"], case["name"]
        asked = read_world_file(world_file_bytes(src, include_author_fields=True)).entries
        assert asked == files, f"{case['name']}: asked, byte for byte"
        written = write_world_file(src, tmp_path / f"{n}.owworld")
        assert written.read_bytes() == world_file_bytes(src), case["name"]


def test_a_body_without_its_author_fields_is_what_the_writer_makes_of_it() -> None:
    """``without_author_fields`` on each element file's object gives the object the writer's file holds, key for key
    and in order, so a tool that writes the files itself ends with the same ones."""
    changed = kept = 0
    for case in author_cases():
        for rel, text in case["files"].items():
            if rel.split("/")[0] not in ("elements", "spatial"):
                continue
            try:
                body, want = (
                    _outside_json.loads(text.removeprefix("\ufeff")),
                    _outside_json.loads(case["default"][rel].removeprefix("\ufeff")),
                )
            except ValueError:  # what the package's own reader refuses is never a body
                continue
            if not isinstance(body, dict):
                continue
            before = json.dumps(body)
            got = without_author_fields(body)
            assert encode(got) == encode(want), f"{case['name']}: {rel}"  # in the folder's own form
            assert got is not body and json.dumps(body) == before, "a fresh dict, the caller's own untouched"
            changed += got != body
            kept += got == body and any(k in body for k in AUTHOR_FIELDS)  # an integer no double holds
    assert changed >= 5 and kept >= 1, f"{changed} changed, {kept} kept whole"


def test_author_fields_asked_is_the_archive_without_the_option(tmp_path: Path) -> None:
    """With the option, the plan is the folder's files as they are: the same zip bytes as a folder
    holding no author field gives by default, file for file."""
    for n, case in enumerate(author_cases()):
        src = make_folder(tmp_path / str(n), {rel: t.encode("utf-8") for rel, t in case["files"].items()})
        same = make_folder(tmp_path / f"{n}-default", {rel: t.encode("utf-8") for rel, t in case["default"].items()})
        assert world_file_bytes(same, include_author_fields=True) == world_file_bytes(same), case["name"]
        if case["files"] == case["default"]:
            assert world_file_bytes(src, include_author_fields=True) == world_file_bytes(src), case["name"]


def test_author_fields_the_example_world_hyperion(tmp_path: Path) -> None:
    src = shutil.copytree(HYPERION, tmp_path / "src")
    files = tree(src)
    asked = read_world_file(world_file_bytes(src, include_author_fields=True)).entries
    assert asked == files
    default = read_world_file(world_file_bytes(src)).entries
    rewritten = 0
    for rel, raw in files.items():
        if not rel.startswith("elements/"):
            assert default[rel] == raw, rel
            continue
        body = json.loads(raw)
        want = {k: v for k, v in body.items() if k not in AUTHOR_FIELDS}
        got = json.loads(default[rel])
        assert got == want and list(got) == list(want), rel
        assert "created_at" in got and "updated_at" in got, rel
        assert default[rel] == (raw if want == body else encode(want)), rel
        rewritten += default[rel] != raw
    assert rewritten > 0, "the example carries author fields"


def test_author_fields_a_share_and_a_tools_dot_folder(tmp_path: Path) -> None:
    src = make_folder(
        tmp_path / "w",
        {
            "world.json": world_json(),
            "elements/character/ada.json": encode({"id": "a", "hidden": True, "created_by": "u"}),
            "elements/character/bo.json": encode({"id": "b", "changed_by": "u"}),
            ".atlas/elements/character/c.json": encode({"id": "c", "created_by": "u"}),
            "elements/character/latin.json": b'{"\xe9":1}',
        },
    )
    left: list[str] = []
    unread: list[str] = []
    tool: list[str] = []
    share = world_file_bytes(
        src,
        private_dir=".atlas",
        include_hidden=False,
        hidden_left_out=left,
        unread_left_out=unread,
        tool_files_left_out=tool,
    )
    out = read_world_file(share).entries
    assert left == ["elements/character/ada.json"]
    assert unread == ["elements/character/latin.json"]  # not UTF-8: its mark cannot be told
    assert list(out) == ["elements/character/bo.json", "world.json"]
    assert tool == [".atlas/elements/character/c.json"]  # handed in, and still no part of a share
    copy = read_world_file(world_file_bytes(src, private_dir=".atlas")).entries
    assert copy["elements/character/latin.json"] == b'{"\xe9":1}'  # a copy carries it byte for byte
    assert out["elements/character/bo.json"] == encode({"id": "b"})
    assert copy[".atlas/elements/character/c.json"] == encode({"id": "c", "created_by": "u"})


def test_a_world_json_that_is_there_and_cannot_be_read_says_why_in_world_fault() -> None:
    """``world_fault`` names what is wrong with a ``world.json`` the reader cannot read; any other refusal has None."""
    wid = "0192a000-aaaa-7bbb-8ccc-000000000001"
    deep = '{"id":"' + wid + '","name":"Deep","x":' + "[" * 200 + "]" * 200 + "}"
    cases = [
        ({"w/world.json": deep.encode()}, "too_deep"),
        ({"w/world.json": b"{nope"}, "not_json"),
        ({"w/world.json": ('{"id":"' + wid + '","n":1e400}').encode()}, "number_out_of_range"),
        ({"w/elements/a.json": b"{}"}, None),
        ({"w/world.json": encode({"name": "no id"})}, None),
        ({"w/world.json": encode([wid])}, None),
    ]
    for files, fault in cases:
        assert refuses("not_a_world", zip_of(files)).world_fault == fault, files


@pytest.mark.parametrize("saved_at", [1, 2, 3])
def test_a_share_carries_what_it_judged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, saved_at: int) -> None:
    """A file saved as hidden while the share is made: its new words never travel, whichever read came next."""
    src = tmp_path / "w"
    (src / "elements" / "character").mkdir(parents=True)
    (src / "world.json").write_bytes(encode({"id": WID, "name": "W"}))
    ada = src / "elements" / "character" / "ada.json"
    eid = "0192a000-bbbb-7bbb-8ccc-000000000001"
    ada.write_bytes(encode({"id": eid, "type": "character", "name": "Ada", "description": "seen"}))
    real, reads = _unlinked.Tree._read, 0

    def read(tree: _unlinked.Tree, rel: str) -> bytes:
        nonlocal reads
        if rel.endswith("ada.json"):
            reads += 1
            if reads == saved_at:
                new = {"id": eid, "type": "character", "name": "Ada", "hidden": True, "description": "SECRET"}
                ada.write_bytes(encode({**new, "created_by": "m1"}))
        return real(tree, rel)

    monkeypatch.setattr(_unlinked.Tree, "_read", read)
    left: list[str] = []
    data = world_file_bytes(src, include_hidden=False, hidden_left_out=left)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        held = [zf.read(n) for n in zf.namelist() if n.endswith("ada.json")]
    assert not any(b"SECRET" in h for h in held)
    assert (left == ["elements/character/ada.json"]) == (held == [])
    # The control: a copy of the same folder, hidden now, does carry it, without who wrote it.
    with zipfile.ZipFile(io.BytesIO(world_file_bytes(src))) as zf:
        copy = [zf.read(n) for n in zf.namelist() if n.endswith("ada.json")]
    assert (b"SECRET" in copy[0]) == (saved_at <= reads) and b"created_by" not in copy[0]


@pytest.mark.parametrize("name", ["records.json", "Records.json", "RECORDS.JSON"])
@pytest.mark.parametrize("share", [False, True])
def test_a_list_of_records_under_another_spelling_is_refused(name: str, share: bool, tmp_path: Path) -> None:
    """Nothing would say which records are private, and each of them would travel."""
    files = {
        "world.json": world_json(),
        f"records/{name}": encode([{"producer": "diary", "private": True}]),
        "records/diary/secret.txt": b"mine",
        "records/open/records.json": b"[]",
    }
    folder = make_folder(tmp_path / "f", files)
    with pytest.raises(WorldFileError, match=rf"^records/{name} has to be called RECORDS\.json") as info:
        world_file_bytes(folder, include_hidden=not share)
    assert info.value.reason == "name_case"
    with pytest.raises(WorldFileError):
        write_world_file(folder, tmp_path / "w.owworld", include_hidden=not share)
    assert not (tmp_path / "w.owworld").exists()
    asked = world_file_bytes(folder, include_hidden=not share, include_private_records=True)
    assert "records/diary/secret.txt" in read_world_file(asked).entries
    with pytest.raises(WorldFileError):
        change(asked, hidden=False)
    (folder / "records" / name).rename(folder / "records" / "list")
    (folder / "records" / "list").rename(folder / "records" / "RECORDS.json")
    got = read_world_file(world_file_bytes(folder, include_hidden=not share)).entries
    assert "records/diary/secret.txt" not in got and "records/open/records.json" in got
