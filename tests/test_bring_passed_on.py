"""``change(hidden=False)``: nothing in the file to pass on names a hidden element, in a link, a text or any other key,
and nothing that stood beside such a name in an entry is in it. Read on the bytes of the file, each case by hand."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from onlyworlds.bring import bring, change
from onlyworlds.worldfile import read_world_file

FIXTURES = Path(__file__).parent / "fixtures"
WORLD = "0192a000-0000-7000-8000-000000000aaa"
OTHER = "0192a000-0000-7000-8000-000000000bbb"  # another world
ADA, BO, KING = (f"0192a000-0000-7000-8000-0000000000{n}" for n in ("a1", "b2", "c3"))  # the King is hidden
AWAY = "0192a000-0000-7000-8000-0000000000d4"  # an element the file does not hold, and not hidden
SECRET = "The miller is the king"
AT = f"ow://character/{KING}"
OPEN = {"what": "The mill burned", "at": f"ow://character/{BO}"}
TOLD = {"what": SECRET, "at": AT}

#: An address of the King, every way it is written.
SPELLED = {
    "in the world": AT,
    "with the world": f"ow://{WORLD}/character/{KING}",
    "in another case": AT.upper(),
    "the id alone in another case": f"ow://character/{KING.upper()}",
    "percent signs": f"ow%3A%2F%2Fcharacter%2F{KING}",
    "percent signs in the id": f"ow://character/{KING.replace('-', '%2D')}",
    "percent signs twice": f"ow://character/{KING.replace('-', '%252d')}",
    "a moment": f"{AT}@12",
    "a lens": f"{AT}?lens={BO}",
    "a fragment": f"{AT}#youth",
    "a slash behind": f"{AT}/",
    "the site's": f"https://www.onlyworlds.com/w/{WORLD}/character/{KING}",
    "the site's by its slug": f"https://www.onlyworlds.com/w/the-mill/character/{KING}",
    "a copy of the world": f"ow://{OTHER}/character/{KING}",
}


def packed(ada: dict[str, Any], world: dict[str, Any] | None = None, more: dict[str, bytes] | None = None) -> bytes:
    """Ada with more keys, Bo, and the hidden King, in a world with more keys."""
    files = {
        "world.json": json.dumps({"id": WORLD, "name": "W", "format_version": "0.3.36", **(world or {})}).encode(),
        "elements/character/ada.json": json.dumps({"id": ADA, "name": "Ada", **ada}).encode(),
        "elements/character/bo.json": json.dumps({"id": BO, "name": "Bo"}).encode(),
        "elements/character/king.json": json.dumps({"id": KING, "name": "Osric", "hidden": True}).encode(),
        **(more or {}),
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return out.getvalue()


def passed_on(data: bytes) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Ada and the world in the file to pass on, and every byte of its files."""
    entries = read_world_file(change(data, hidden=False)).entries
    whole = b"\n".join(entries.values()).decode()
    return json.loads(entries["elements/character/ada.json"]), json.loads(entries["world.json"]), whole


GONE = object()
#: a value of an extension key, and what is left of it
VALUES: dict[str, tuple[Any, Any]] = {
    "an entry with its address": ([TOLD, OPEN], [OPEN]),
    "an entry with its bare id": ([{"what": SECRET, "who": KING}, OPEN], [OPEN]),
    "deep in an entry": ([{"what": SECRET, "more": {"at": [[{"x": [1, AT]}]]}}, OPEN], [OPEN]),
    "an object keyed by ids": ({BO: {"x": 1}, KING: {"what": SECRET}, AWAY: {"x": 2}}, {BO: {"x": 1}, AWAY: {"x": 2}}),
    "its only key": ({KING: SECRET}, {}),
    "keyed by addresses": ({AT: SECRET, AT.upper(): 1, f"ow://character/{BO}": 2}, {f"ow://character/{BO}": 2}),
    "keyed deep in an object": ({"zoom": 2, "at": {KING: SECRET, BO: 3}}, {"zoom": 2, "at": {BO: 3}}),
    "keyed in an entry": ([{"what": "All of us", "at": {KING: SECRET, BO: 3}}], [{"what": "All of us", "at": {BO: 3}}]),
    "an entry with nothing but its key": ([{KING: SECRET}, OPEN], [{}, OPEN]),
    "keyed, and named beside it": ({KING: 1, "king": AT, "what": SECRET}, GONE),
    "named under another's key": ({BO: {"what": SECRET, "of": KING}, AWAY: {"x": 2}}, {AWAY: {"x": 2}}),
    "named under its only key": ({BO: {"what": SECRET, "of": KING}}, {}),
    "named under another's key, in words": ({BO: f"{SECRET} ({KING})", AWAY: "sings"}, {AWAY: "sings"}),
    "a list under another's key": ({BO: [KING, AWAY], AWAY: [SECRET, KING]}, {BO: [AWAY]}),
    "keyed, in a list": ([{BO: TOLD, AWAY: 2}, OPEN], [{AWAY: 2}, OPEN]),
    "keyed, in what is keyed": ({BO: {AWAY: TOLD, BO: 1}}, {BO: {BO: 1}}),
    "named, and one key is no id": ({BO: TOLD, "zoom": 2}, GONE),
    "keyed, in an object that is not": ({"zoom": 2, "at": {BO: TOLD, AWAY: 2}}, GONE),
    "a key with more than the id in it": ([{f"note on {KING}": SECRET}, OPEN], [OPEN]),
    "an entry that is a text": ([f"{SECRET}, see [him]({AT})", f"{SECRET}: {KING}", "Bo sings"], ["Bo sings"]),
    "the only entry": ([TOLD], []),
    "a list of links": ([KING, BO, AT, AWAY], [BO, AWAY]),
    "a list of links in a list": ([[KING, BO], [AT], [AWAY]], [[BO], [AWAY]]),
    "objects in a list in a list": ([[TOLD, OPEN], [TOLD]], [[OPEN]]),
    "three lists deep": ([[[KING, BO], [KING]], [[AWAY]]], [[[BO]], [[AWAY]]]),
    "a row, its words beside the id": ([[SECRET, KING], ["Bo sings", BO]], [["Bo sings", BO]]),
    "a row, its words in an object": ([[{"what": SECRET}, KING], [OPEN]], [[OPEN]]),
    "a row with a number": ([[3, KING], [4, BO]], [[4, BO]]),
    "an empty list stays": ([[], KING], [[]]),
    "one object": (TOLD, GONE),
    "one object with a list": ({"what": SECRET, "who": [BO, KING]}, GONE),
    "one id": (KING, GONE),
    "one id in another case, a space beside it": (f" {KING.upper()} ", GONE),
    "one id without its hyphens": (KING.replace("-", ""), GONE),
    "one address": (AT, GONE),
    "one link and nothing more": (f"[Osric the miller]({AT})", GONE),
    "an entry with the id in its words, in another case": ([f"{SECRET} ({KING.upper()})", OPEN], [OPEN]),
    "an object written as a text": (json.dumps(TOLD), GONE),
    "an object written as a text, cut short": (json.dumps(TOLD)[:-1], GONE),
    "a list written as a text": (json.dumps([SECRET, AT]), GONE),
    "a list written as a text, too deep to read": ("[" * 300 + json.dumps([SECRET, AT]) + "]" * 300, GONE),
    "a path with the id in it": (f"character/{KING}.json", GONE),
    "a picture with the id in it": ([{"what": SECRET, "picture": f"media/{KING}.png"}, OPEN], [OPEN]),
    "a running text": (f"Ada met [the stranger]({AT}) and [Bo](ow://character/{BO}).", None),
}
VALUES["a running text"] = (VALUES["a running text"][0], f"Ada met the stranger and [Bo](ow://character/{BO}).")


@pytest.mark.parametrize("key", ["x_grew_from", "atlas_notes", "shadow_notes", "not_of_the_standard"])
@pytest.mark.parametrize("case", VALUES)
def test_an_entry_that_names_a_hidden_element_goes_whole(case: str, key: str) -> None:
    value, left = VALUES[case]
    ada, world, whole = passed_on(packed({key: value, "x_after": 1}, {key: value, "x_after": 1}))
    for body in (ada, world):
        assert body.get(key, GONE) == left and body["x_after"] == 1
    for name in (KING, KING.replace("-", ""), SECRET, "Osric"):
        assert name not in whole.lower() and name not in whole


@pytest.mark.parametrize("spelled", SPELLED)
def test_an_address_counts_however_it_is_written(spelled: str) -> None:
    at = SPELLED[spelled]
    told = {"x_list": [{"what": SECRET, "at": at}, OPEN], "x_one": at, "x_all": {"what": SECRET, "at": at}}
    text = {"description": f"Ada met [the stranger]({at}), or {at}, twice.", "x_text": f"Look at <{at}>."}
    ada, world, whole = passed_on(packed(told | text, told | text))
    for body in (ada, world):
        assert body["x_list"] == [OPEN] and not body.keys() & {"x_one", "x_all"}
        assert body["description"] == "Ada met the stranger, or , twice."
        assert body["x_text"] == "Look at ."
    assert SECRET not in whole and KING[-12:] not in whole.lower()


@pytest.mark.parametrize(
    ("text", "left"),
    [
        (f'[The king]({AT} "Osric") rode.', "The king rode."),
        (f"[The king](<{AT}>) rode.", "The king rode."),
        (f"![The king]({AT}) rode.", "The king rode."),
        (f"[the [old] king]({AT})", "[the [old] king]()"),
        (f"The king ({KING}) rode.", "The king () rode."),
        (f"The king ({KING.upper()}) rode.", "The king () rode."),
        (f"[The king]({KING}) rode.", "The king rode."),
        (f"[Bo](ow://character/{BO}) and [Far](ow://{OTHER}/character/{AWAY}) rode.", None),
        (f"![His shield](https://pictures.example/{KING}.png)", None),
        (f"![His shield](media/{KING}.png)", None),
        (f"{BO} rode to ow://character/{BO}.", None),
    ],
)
def test_in_a_text_the_words_stay(text: str, left: str | None) -> None:
    """None: the text keeps every byte. The address of a picture or of a page elsewhere is no name of the element."""
    ada, world, _ = passed_on(packed({"description": text}, {"description": text}))
    assert ada["description"] == world["description"] == (text if left is None else left)


def test_what_names_something_else_stays_to_the_byte() -> None:
    far = {
        "x_far": [{"what": "Not here", "at": f"ow://character/{AWAY}"}, f"ow://{OTHER}/character/{AWAY}"],
        "x_home": f"ow://{OTHER}/character/{BO}",
        "atlas_x": {BO: {"x": 1.50}},
        "x_hash": KING.replace("-", "") + "0" * 8,  # forty digits are no id
        "species": [AWAY],
    }
    data = packed(far, far)
    was, now = (read_world_file(f).entries for f in (data, change(data, hidden=False)))
    assert now == {k: v for k, v in was.items() if "king" not in k}


def test_a_link_field_however_it_is_written() -> None:
    ada, world, whole = passed_on(
        packed({"birthplace": AT, "species": [AT, KING.upper(), AWAY]}, {"owner_character": KING})
    )
    assert "birthplace" not in ada and ada["species"] == [AWAY] and "owner_character" not in world
    assert KING not in whole


def test_a_pin_on_a_hidden_element_says_nothing_of_it() -> None:
    pin = {"id": AWAY, "name": "Here", "element_type": "character", "element_id": AT}
    data = packed({}, more={"elements/pin/pin.json": json.dumps(pin).encode()})
    entries = read_world_file(change(data, hidden=False)).entries
    assert json.loads(entries["elements/pin/pin.json"]) == {"id": AWAY, "name": "Here"}


def test_an_id_that_is_no_uuid() -> None:
    hidden = {"elements/character/k.json": json.dumps({"id": "The-Heir", "name": "H", "hidden": True}).encode()}
    told = {
        "x_a": ["the-heir", {"what": SECRET, "at": "ow://character/The-Heir"}, OPEN],
        "x_b": "the-heir",
        "description": "[She](ow://character/the-heir) is the-heir, a word.",
    }
    ada, _, whole = passed_on(packed(told, more=hidden))
    assert ada == {"id": ADA, "name": "Ada", "x_a": [OPEN], "description": "She is the-heir, a word."}
    assert SECRET not in whole


@pytest.mark.parametrize("where", ["elements/faction/k.json", "elements/character/old/k.json", "spatial/k.JSON"])
def test_a_hidden_element_no_reader_shows_is_not_named_either(where: str) -> None:
    lost = {"id": AWAY, "name": "Lost", "hidden": True}
    told = {"x_a": [{"what": SECRET, "at": f"ow://character/{AWAY}"}, OPEN], "species": [AWAY]}
    data = packed(told, more={where: json.dumps(lost).encode()})
    ada, _, whole = passed_on(data)
    assert ada["x_a"] == [OPEN] and ada["species"] == [] and AWAY not in whole
    open_too = packed(told, more={where: json.dumps(lost | {"id": BO}).encode()})
    assert passed_on(open_too)[0]["x_a"] == told["x_a"]  # Bo is shown, and the file with his id is only left out


def test_its_owners_copy_keeps_what_an_entry_says() -> None:
    """Leaving an element out is no hiding: links to it go, and what an entry tells of it stays."""
    told = {"x_a": [TOLD, KING, OPEN], "x_b": TOLD}
    entries = read_world_file(change(packed(told, told), without=[KING])).entries
    assert json.loads(entries["elements/character/ada.json"])["x_a"] == [TOLD, OPEN]
    assert json.loads(entries["elements/character/ada.json"])["x_b"] == TOLD
    assert json.loads(entries["world.json"])["x_a"] == told["x_a"]


def test_left_out_and_not_hidden_is_no_secret() -> None:
    told = {"x_a": [OPEN, BO], "description": f"[Bo](ow://character/{BO}), {BO}"}
    data = packed(told)
    entries = read_world_file(change(data, without=[BO], hidden=False)).entries
    ada = json.loads(entries["elements/character/ada.json"])
    assert ada["x_a"] == [OPEN] and ada["description"] == f"Bo, {BO}"


def test_how_much_stays_home_is_counted_in_files_as_before() -> None:
    plain, told = (bring(packed(more, more)).report["stays_home"] for more in ({}, {"x_a": [TOLD], "x_b": TOLD}))
    assert plain == told == 1


def recorded(files: dict[str, bytes], **row: Any) -> dict[str, bytes]:
    manifest = [{"producer": "lab", "format": "f", "version": "1", "deltas": False, **row}]
    return {"records/RECORDS.json": json.dumps(manifest).encode(), **files}


#: what of a record names the King, whose app calls him k-77
RECORD: dict[str, tuple[str, bytes]] = {
    "by his id": ("records/lab/a.json", json.dumps({"who": KING, "what": SECRET}).encode()),
    "by an address": ("records/lab/a.txt", f"{SECRET} {AT.upper()}".encode()),
    "in percent signs": ("records/lab/a.txt", f"{SECRET} {KING.replace('-', '%2D')}".encode()),
    "in UTF-16": ("records/lab/a.txt", f"{SECRET} {KING}".encode("utf-16")),
    "among bytes that are no text": ("records/lab/a.bin", b"\xff\x00\x81" + KING.encode() + b"\xfe"),
    "in its path": (f"records/lab/boards/{KING}.json", b"{}"),
    "by the app's own id": ("records/lab/b.json", b'{"resourceId":"k-77"}'),
    "as his own record": ("records/lab/his.json", b"{}"),
}


@pytest.mark.parametrize("case", RECORD)
def test_a_record_that_names_a_hidden_element_stays_home(case: str) -> None:
    path, held = RECORD[case]
    king = {"id": KING, "name": "Osric", "hidden": True, "x_lab_id": "k-77", "x_lab_board": "records/lab/his.json"}
    rest = {
        "records/lab/open.json": json.dumps({"who": BO, "n": "k-777"}).encode(),
        "records/other/c.json": b'["k-77"]',
    }
    more = recorded({path: held, **rest}) | {"elements/character/king.json": json.dumps(king).encode()}
    data = packed({}, more=more)
    was, now = (read_world_file(f).entries for f in (data, change(data, hidden=False)))
    assert was.keys() - now.keys() == {"elements/character/king.json", path}
    assert all(now[k] == was[k] for k in now), "what travels keeps its bytes, the manifest too"
    assert bring(data).report["stays_home"] == 2
    assert path in read_world_file(change(data, name="Mine")).entries, "its owner's own copy keeps it"


def test_a_private_record_that_names_one_is_counted_once() -> None:
    files = {"records/lab/a.json": json.dumps(KING).encode(), "records/lab/b.json": b"{}"}
    data = packed({}, more=recorded(files, private=True))
    assert bring(data).report["stays_home"] == 3
    assert not [k for k in read_world_file(change(data, hidden=False)).entries if k.startswith("records/lab/")]


@pytest.mark.parametrize("private", [True, False])
def test_the_manifests_row_loses_only_what_names_one(private: bool) -> None:
    data = packed(
        {}, more=recorded({"records/lab/b.json": b"{}"}, private=private, of=AT, about={"what": SECRET, "id": KING})
    )
    entries = read_world_file(change(data, hidden=False)).entries
    row = {"producer": "lab", "format": "f", "version": "1", "deltas": False, "private": private}
    assert json.loads(entries["records/RECORDS.json"]) == [row]
    assert ("records/lab/b.json" in entries) is not private
    assert bring(data).report["stays_home"] == 1 + private


def test_a_board_that_shows_a_page_hidden_since_stays_home() -> None:
    """LegendKeeper's boards name a page by its id there, and were marked private only for what was hidden in the
    export."""
    made = bring((FIXTURES / "legendkeeper" / "the-quay-world.lk").read_bytes()).world_file
    entries = dict(read_world_file(made).entries)
    (board,) = (k for k in entries if k.startswith("records/") and not k.endswith("RECORDS.json"))
    assert board in read_world_file(change(made, hidden=False)).entries
    shown = {k: b for k, v in entries.items() if k.startswith("elements/") for b in [json.loads(v)]}
    path, page = next((k, b) for k, b in shown.items() if f'"{b.get("x_legendkeeper_id")}"'.encode() in entries[board])
    entries[path] = json.dumps(page | {"hidden": True}).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    assert board not in read_world_file(change(out.getvalue(), hidden=False)).entries


def test_a_record_and_an_id_that_is_no_uuid() -> None:
    heir = {"elements/character/k.json": json.dumps({"id": "The-Heir", "name": "H", "hidden": True}).encode()}
    files = {"records/lab/a.json": b'{"who": "the-heir"}', "records/lab/b.json": b'{"text": "is the-heir, a word"}'}
    entries = read_world_file(change(packed({}, more=recorded(files) | heir), hidden=False)).entries
    assert "records/lab/a.json" not in entries and "records/lab/b.json" in entries


def test_a_name_given_to_the_file_is_kept_as_given() -> None:
    entries = read_world_file(change(packed({}, {"x_a": TOLD}), name=f"W {KING}", hidden=False)).entries
    world = json.loads(entries["world.json"])
    assert world["name"] == f"W {KING}" and "x_a" not in world


def test_a_picture_only_a_secret_entry_shows_stays_home() -> None:
    told = {"x_a": [{"what": SECRET, "at": AT, "picture": "media/crown.png"}], "image_url": "media/ada.png"}
    left: list[str] = []
    data = packed(told, more={"media/crown.png": b"crown", "media/ada.png": b"ada"})
    assert "media/ada.png" in read_world_file(change(data, hidden=False, media_left_out=left)).entries
    assert left == ["media/crown.png"]
