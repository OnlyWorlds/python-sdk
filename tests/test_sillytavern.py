"""The SillyTavern door (onlyworlds.sillytavern): character cards and lorebooks.

Two files SillyTavern 1.20 gave, both written for this purpose, are in ``fixtures/sillytavern``: ``ilse-varrow.json``, a
card with a book of three entries, and ``Harrowfen Almanac.json``, a lorebook of five (one always on, one with a pattern
for a key, one with a second set of keys, one switched off, one with no title). Everything else here is made up: a PNG
is built round a card, and each key a file can have is planted.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from conftest import MadeCheck
from test_png import END, WORDS, chunk, made, pixels, rows

from onlyworlds import ELEMENT_TYPES, read_folder, sillytavern
from onlyworlds._bounded import TooLarge
from onlyworlds._png import SIGNATURE
from onlyworlds._version import __version__
from onlyworlds.folder import FORMAT_VERSION
from onlyworlds.lint import lint
from onlyworlds.sillytavern import (
    ENTRY_KEYS,
    INSTRUCTION_KINDS,
    MADE_NAMES,
    PRODUCER_INPUT,
    SILLYTAVERN_NAMESPACE,
    ImportReport,
    Instructions,
    Picture,
    import_sillytavern,
    main,
)

FIX = Path(__file__).resolve().parent / "fixtures" / "sillytavern"
CARD, BOOK = FIX / "ilse-varrow.json", FIX / "Harrowfen Almanac.json"
SHA256 = {
    CARD: "0a60410fcf9608a4bdd80cbbcb1413d60f89bd52f662543c882e0843fa900fa5",
    BOOK: "a4e5d7a9e7717341c50048a95278226f44029bb97b9a3178ccdcf66fd122b47d",
}
DASH = "\u2014"
OLD_ID, OLD_WORLD = "0192f0c1-0000-7000-8000-000000000001", "0192f0c1-0000-7000-8000-000000000002"


def put(tmp: Path, data: Any, name: str = "file.json") -> Path:
    path = tmp / name
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())
    return path


def run(tmp: Path, data: Any, name: str = "file.json", out: str = "world") -> tuple[Path, ImportReport]:
    return tmp / out, import_sillytavern(put(tmp, data, name), tmp / out)


def bodies(out: Path) -> list[dict[str, Any]]:
    return [e.body for e in read_folder(out).elements.values()]


def by_name(out: Path) -> dict[str, dict[str, Any]]:
    return {b["name"]: b for b in bodies(out)}


def world(out: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((out / "world.json").read_text(encoding="utf-8"))
    return found


def character(out: Path) -> dict[str, Any]:
    (found,) = (b for b in bodies(out) if b["type"] == "character")
    return found


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def card(spec: str = "chara_card_v2", **data: Any) -> dict[str, Any]:
    return {"spec": spec, "spec_version": spec[-1] + ".0", "data": {"name": "Ada", **data}}


def booked(*entries: Any, **book: Any) -> dict[str, Any]:
    return card(character_book={"entries": list(entries), **book})


def lorebook(*entries: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"entries": {str(i): {"key": [], "content": "", **e} for i, e in enumerate(entries)}, **more}


def png(*texts: tuple[str, Any], after: bytes = b"", picture: bytes = made()) -> bytes:
    """A PNG with these texts in it, behind the picture as SillyTavern puts them."""
    out = picture.removesuffix(END)
    for name, value in texts:
        text = value if isinstance(value, bytes) else base64.b64encode(json.dumps(value).encode())
        out += chunk(b"tEXt", name.encode() + b"\0" + text)
    return out + END + after


# --- the two real files -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", SHA256, ids=lambda p: p.name)
def test_the_fixtures_are_the_files_sillytavern_gave(path: Path) -> None:
    assert hashlib.sha256(path.read_bytes()).hexdigest() == SHA256[path]


def test_a_real_card(tmp_path: Path, made_in: MadeCheck) -> None:
    out = tmp_path / "world"
    report = import_sillytavern(CARD, out)
    raw = json.loads(CARD.read_text(encoding="utf-8"))["data"]
    ilse = character(out)
    assert (ilse["name"], ilse["description"], ilse["mentality"]) == (
        raw["name"],
        raw["description"],
        raw["personality"],
    )
    assert ilse["x_card_mes_example"] == raw["mes_example"] and ilse["x_card_extensions"] == raw["extensions"]
    there = by_name(out)
    assert there[f"Ilse Varrow {DASH} Scenario"]["story"] == raw["scenario"]
    assert there[f"Ilse Varrow {DASH} Opening"]["story"] == raw["first_mes"]
    assert there[f"Ilse Varrow {DASH} Alternate opening 1"]["story"] == raw["alternate_greetings"][0]
    for entry in raw["character_book"]["entries"]:
        body = there[entry["comment"]]
        assert (body["type"], body["supertype"], body["description"]) == ("narrative", "Article", entry["content"])
        assert body["characters"] == [ilse["id"]] and body["x_card_enabled"] == entry["enabled"]
    assert report.counts == {"character": 1, "narrative": 6} and report.entries == 3 and report.switched_off == 1
    assert report.placeholders == {"{{char}}": 1, "{{user}}": 1}
    assert world(out) == {
        "id": str(uuid.uuid5(SILLYTAVERN_NAMESPACE, f"{report_key(CARD)}:world")),
        "name": "Ilse Varrow",
        "x_card_book_name": "Brindlemere",
        "format_version": FORMAT_VERSION,
        "producer": {"tool": "onlyworlds", "version": __version__, "input": PRODUCER_INPUT},
    }
    assert not lint(out).problems
    seen = made_in(MADE_NAMES, report.made_names, out)
    assert (seen["scenario"], seen["greeting"], seen["alternate-greeting"]) == (1, 1, 1)


def report_key(path: Path) -> str:
    imp = sillytavern._Importer(sillytavern._open(path), path)
    imp.run()
    assert len(imp.key) == 64
    return imp.key


def test_a_real_lorebook(tmp_path: Path) -> None:
    out = tmp_path / "world"
    report = import_sillytavern(BOOK, out)
    there = by_name(out)
    assert set(there) == {"The Fen Law", "The Ferrymen", "The Low-Water Bell", "The Drowned Market", "peat lantern"}
    assert all(b["type"] == "narrative" and b["supertype"] == "Article" for b in there.values())
    assert not any("characters" in b or "order" in b for b in there.values())  # a book of nobody's
    assert there["The Fen Law"]["x_card_constant"] is True
    assert there["The Ferrymen"]["x_card_keys"] == ["/ferry(man|men)?/i", "Osk's Landing"]
    bell = there["The Low-Water Bell"]
    assert bell["x_card_secondary_keys"] == ["chapel", "wedding"] and bell["x_card_other"]["selectiveLogic"] == 2
    assert [n for n, b in there.items() if b["x_card_enabled"] is False] == ["The Drowned Market"]
    assert (report.switched_off, report.names_from_keys, report.entries) == (1, 1, 5)
    assert report.instructions == [] and report.pictures == [] and report.made_names == {}
    assert world(out)["name"] == "Harrowfen Almanac"  # the file's: the book in it has none
    assert "1 entry was switched off in SillyTavern" in report.render()
    assert not lint(out).problems


# --- the same file, the same world ------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", SHA256, ids=lambda p: p.name)
def test_the_same_file_gives_the_same_bytes(path: Path, tmp_path: Path) -> None:
    for out in ("a", "b"):
        import_sillytavern(path, tmp_path / out)
    assert tree(tmp_path / "a") == tree(tmp_path / "b") != {}


@pytest.mark.parametrize("date", [None, "2023-5-12 @21h 32m 29s 228ms", 1735650000, "", "soon"])
def test_the_same_bytes_with_no_date_anybody_can_read(date: Any, tmp_path: Path) -> None:
    data = card(description="A.") | ({} if date is None else {"create_date": date})
    for out in ("a", "b"):
        run(tmp_path, data, out=out)
    assert tree(tmp_path / "a") == tree(tmp_path / "b")
    written = b"".join(tree(tmp_path / "a").values())
    assert b"created_at" not in written and b"updated_at" not in written
    assert character(tmp_path / "a").get("x_card_create_date") == (date or None)


def test_a_cards_png_and_its_json_are_one_world(tmp_path: Path) -> None:
    raw = json.loads(CARD.read_text(encoding="utf-8"))
    import_sillytavern(CARD, tmp_path / "json")
    _, report = run(tmp_path, png(("chara", raw), ("ccv3", raw)), "x.png", out="png")
    ours, its = tree(tmp_path / "json"), tree(tmp_path / "png")
    assert its.pop(report.picture) == made() and report.pictures == []  # the picture alone sets them apart
    (name,) = (n for n in ours if n.startswith("elements/character/"))
    with_it, without = json.loads(its.pop(name)), json.loads(ours.pop(name))
    assert with_it.pop("image_url") == report.picture and with_it == without and its == ours
    assert not any("chunk" in n for n in report.notes)


def test_a_changed_word_is_another_world_and_a_date_or_a_setting_is_not(tmp_path: Path) -> None:
    def ids(**change: Any) -> set[str]:
        data = card(description="A.", character_book={"entries": [{"keys": ["k"], "content": "C"}]}, **change)
        out, _ = run(tmp_path, data, out=uuid.uuid4().hex)
        return {world(out)["id"], *(b["id"] for b in bodies(out))}

    was = ids()
    assert len(was) == 3
    assert ids(creation_date=5, extensions={"fav": True, "depth_prompt": {"prompt": "", "depth": 9}}) == was
    for change in ({"creator": "B"}, {"system_prompt": "x"}, {"extensions": {"depth_prompt": {"prompt": "x"}}}):
        assert not ids(**change) & was


# --- a card, key by key -----------------------------------------------------------------------------------------------


def test_scenario_and_greetings(tmp_path: Path) -> None:
    out, _ = run(tmp_path, card(scenario="S", first_mes="F", alternate_greetings=["G", "  ", "H"]))
    ada = character(out)["id"]
    told = {b["name"]: b for b in bodies(out) if b["type"] == "narrative"}
    assert {n: b["story"] for n, b in told.items()} == {
        f"Ada {DASH} Scenario": "S",
        f"Ada {DASH} Opening": "F",
        f"Ada {DASH} Alternate opening 1": "G",
        f"Ada {DASH} Alternate opening 2": "H",
    }
    for b in told.values():  # no sentence of ours, no protagonist, no place in a row
        assert set(b) == {"type", "id", "name", "story", "characters"} and b["characters"] == [ada]


def test_greetings_that_are_one_text_are_one_greeting(tmp_path: Path) -> None:
    out, _ = run(tmp_path, card(alternate_greetings="Good morning"))
    assert [b["story"] for b in bodies(out) if b["type"] == "narrative"] == ["Good morning"]


def test_what_a_card_says_beside_is_kept(tmp_path: Path) -> None:
    kept: dict[str, Any] = {
        "nickname": "A",
        "creator": "B",
        "character_version": "1",
        "tags": ["t", "u"],
        "mes_example": "<START>\r\nx",
        "system_prompt": "s",
        "post_history_instructions": "p",
        "creator_notes": "n",
        "creator_notes_multilingual": {"de": "N"},
        "group_only_greetings": ["g"],
        "source": ["https://example.com/a"],
        "creation_date": 1,
        "modification_date": 2,
        "extensions": {"talkativeness": "0.5", "world": "W", "another_tool": {"a": [1, None, ""]}},
    }
    out, report = run(tmp_path, card("chara_card_v3", **kept, something={"new": 1}) | {"create_date": "today"})
    ada = character(out)
    assert {k: ada[f"x_card_{k}"] for k in kept} == kept
    assert (ada["x_card_spec"], ada["x_card_spec_version"]) == ("chara_card_v3", "3.0")
    assert ada["x_card_create_date"] == "today" and ada["x_card_other"] == {"something": {"new": 1}}
    assert report.other == {"something": 1}
    assert not lint(out).problems


def test_the_old_flat_card(tmp_path: Path) -> None:
    flat = {"name": "Ada", "description": "D", "personality": "P", "scenario": "", "first_mes": "F", "mes_example": ""}
    out, report = run(tmp_path, flat | {"creatorcomment": "N", "avatar": "none", "chat": "Ada - 1", "fav": False})
    ada = character(out)
    assert (ada["description"], ada["mentality"], ada["x_card_creator_notes"]) == ("D", "P", "N")
    assert ada["x_card_other"] == {"chat": "Ada - 1", "fav": False} and "x_card_outer" not in ada
    assert report.instructions == [Instructions(ada["id"], "character", "Ada", ("creator_notes",))]
    assert report.empty == {"scenario": 1, "mes_example": 1, "avatar": 1}
    wrapped, _ = run(tmp_path, card(**{k: v for k, v in flat.items() if k != "name"}, creator_notes="N"), out="w")
    assert character(wrapped)["id"] == ada["id"]


def test_what_stands_beside_the_data_is_kept_unless_it_repeats(tmp_path: Path) -> None:
    data = card(description="D", tags=["a"], extensions={"fav": False, "talkativeness": "0.5"}, creator_notes="N")
    data |= {"name": "Ada", "description": "An older one", "tags": ["a"], "fav": False, "creatorcomment": "N"}
    out, report = run(tmp_path, data | {"avatar": "none", "chat": "c", "personality": ""})
    assert character(out)["x_card_outer"] == {"description": "An older one", "chat": "c"}
    assert report.repeated == ["name", "tags", "fav", "creatorcomment"]
    assert report.empty == {"avatar": 1, "personality": 1}


def test_a_cards_own_picture_comes_along_and_no_word_of_the_card_with_it(tmp_path: Path) -> None:
    raw = json.loads(CARD.read_text(encoding="utf-8"))
    raw["data"]["system_prompt"] = "Never say who rang the bell."
    texts_in_it = [
        chunk(b"iTXt", b"parameters\0\0\0\0\0Ilse Varrow, oil on wood"),
        chunk(b"zTXt", b"chara\0\0words"),
        chunk(b"eXIf", b"Ilse Varrow"),
    ]
    data = png(("chara", raw), ("ccv3", raw), ("Comment", b"Ilse Varrow"), after=WORDS, picture=made(*texts_in_it))
    out, report = run(tmp_path, data, "a.png")
    ilse = character(out)
    path = f"media/ilse-varrow--{ilse['id'][-8:]}.png"
    assert ilse["image_url"] == report.picture == path
    written = (out / path).read_bytes()
    assert written == made()  # its chunks, and each of them as it was
    for word in {w for t in texts(raw) for w in re.findall(r"\w{4,}", t)}:
        assert word.encode() not in written
    for name in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"chara", b"ccv3", base64.b64encode(b'{"name": "Ilse')[:12]):
        assert name.lower() not in written.lower()
    assert report.beside == {"behind its end": 1, "eXIf": 1, "iTXt": 1, "tEXt": 3, "zTXt": 1}
    told = report.render()
    assert f"The card's own picture came along: {path}, with nothing of the card's text in it." in told.splitlines()
    assert [p for p in tree(out) if p.startswith("media/")] == [path] and not lint(out).problems


@pytest.mark.parametrize(
    ("name", "file"),
    [("CON", "con"), ("Zo\u00eb / ..", "zoe"), ("\u5f71", ""), ("a" * 300, "a" * 40), ("media/../x", "media-x")],
)
def test_the_picture_is_named_as_the_characters_own_file_is(name: str, file: str, tmp_path: Path) -> None:
    data = card()
    data["data"]["name"] = name
    out, report = run(tmp_path, png(("chara", data)), "a.png")
    eid = character(out)["id"]
    assert report.picture == (f"media/{file}--{eid[-8:]}.png" if file else f"media/{eid}.png")
    assert (out / report.picture).read_bytes() == made()
    assert [p.stem for p in (out / "elements/character").iterdir()] == [Path(report.picture).stem]


@pytest.mark.parametrize(
    ("picture", "why"),
    [
        (made().replace(pixels(rows(5, 3)), pixels(rows(5, 2))), "its pixels are cut short"),
        (made().replace(pixels(rows(5, 3)), b""), "its pixels are cut short"),
        (SIGNATURE + END, "its first chunk is not a picture's"),
    ],
)
def test_a_broken_picture_stays_behind_and_the_card_comes_in(picture: bytes, why: str, tmp_path: Path) -> None:
    out, report = run(tmp_path, png(("chara", card(description="D")), picture=picture), "a.png")
    ada = character(out)
    assert ada["description"] == "D" and "image_url" not in ada and not (out / "media").exists()
    assert report.picture == "" and report.pictures == [Picture("Ada", f"the PNG's own picture: {why}")]


def test_a_card_cut_short_behind_its_text_comes_in_without_its_picture(tmp_path: Path) -> None:
    data = png(("chara", card())).removesuffix(END)
    out, report = run(tmp_path, data, "a.png")
    assert character(out)["name"] == "Ada" and [p.what for p in report.pictures] == [
        "the PNG's own picture: it is cut short"
    ]


def test_a_plan_writes_no_picture_and_says_where_it_would_go(tmp_path: Path) -> None:
    source = put(tmp_path, png(("chara", card())), "a.png")
    report = import_sillytavern(source, None, plan_only=True)
    assert report.picture.startswith("media/ada--") and list(tmp_path.iterdir()) == [source]


def test_pictures_are_counted_and_stay_behind(tmp_path: Path) -> None:
    assets = [
        {"type": "icon", "uri": "ccdefault:", "name": "main", "ext": "png"},
        {"type": "background", "uri": "https://example.com/b.png", "name": "sea"},
        {"type": "emotion", "uri": "data:image/png;base64,SECRETBYTES", "name": "joy"},
        "no asset",
    ]
    out, report = run(tmp_path, png(("ccv3", card("chara_card_v3", assets=assets))), "a.png")
    assert [p.what for p in report.pictures] == [
        "asset 2, 'background' 'sea', 'https://example.com/b.png'",
        "asset 3, 'emotion' 'joy', held in the card",
    ]
    assert report.unread == ["asset 4: no object"]
    assert report.notes == ["asset 1 'icon' 'main' is the card's own picture, which came along"]
    assert "Pictures left behind (2):" in report.render() and "SECRETBYTES" not in report.render()
    assert character(out)["x_card_assets"] == [assets[1]]  # the one on the web, as it was written
    assert b"SECRETBYTES" not in b"".join(tree(out).values()) and [p for p in tree(out) if not p.endswith(".json")] == [
        report.picture
    ]
    # A JSON card has no picture in it, so what names it stays behind.
    _, report = run(tmp_path, card("chara_card_v3", assets=assets[:1]), out="json")
    assert [p.what for p in report.pictures] == ["asset 1, 'icon' 'main', the card's own picture"]


@pytest.mark.parametrize(
    ("uri", "kept"),
    [
        ("http://example.com/a.png", True),
        ("HTTPS://example.com/a.png", True),
        ("ccdefault:", False),
        ("DATA:image/png;base64,AA", False),
        ("embeded://assets/a.png", False),
        ("httpx://a", False),
        ("", False),
        (None, False),
    ],
)
def test_only_an_address_on_the_web_is_kept_of_an_asset(uri: Any, kept: bool, tmp_path: Path) -> None:
    asset = {"type": "icon", "uri": uri, "name": "main"}
    out, report = run(tmp_path, card("chara_card_v3", assets=[asset]))
    assert character(out).get("x_card_assets") == ([asset] if kept else None)
    assert len(report.pictures) == 1


def test_what_is_not_what_the_spec_says_is_kept_all_the_same(tmp_path: Path) -> None:
    data = card(
        description=["a", "b"], scenario=7, first_mes={"x": 1}, alternate_greetings=["G", 5], character_book="B"
    )
    out, report = run(tmp_path, data)
    ada = character(out)
    assert (ada["x_card_description"], ada["x_card_scenario"], ada["x_card_first_mes"]) == (["a", "b"], 7, {"x": 1})
    assert ada["x_card_alternate_greetings"] == [5] and ada["x_card_character_book"] == "B"
    assert set(report.misfits) == {"description", "scenario", "first_mes", "alternate_greetings", "character_book"}
    assert not lint(out).problems


def test_a_card_with_no_name(tmp_path: Path, made_in: MadeCheck) -> None:
    data = card(description="D")
    data["data"]["name"] = " "
    out, report = run(tmp_path, data)
    assert character(out)["name"] == "Untitled character"
    assert made_in(MADE_NAMES, report.made_names, out)["untitled-character"] == 1


def test_placeholders_stay_and_are_counted(tmp_path: Path) -> None:
    out, report = run(tmp_path, card(description="{{char}} and {{User}}", extensions={"a": ["{{char}}"]}))
    assert character(out)["description"] == "{{char}} and {{User}}"
    assert report.placeholders == {"{{char}}": 2, "{{user}}": 1}


# --- hidden instructions ----------------------------------------------------------------------------------------------


SECRET = "never in a report"


INSTRUCTED: list[tuple[str, dict[str, Any]]] = [
    ("system_prompt", card(system_prompt=SECRET)),
    ("post_history_instructions", card(post_history_instructions=SECRET)),
    ("creator_notes", card(creator_notes=SECRET)),
    ("creator_notes", card(creator_notes_multilingual={"de": SECRET})),
    ("creator_notes", card() | {"creatorcomment": SECRET}),
    ("depth_prompt", card(extensions={"depth_prompt": {"prompt": SECRET, "depth": 4, "role": "system"}})),
    ("depth_prompt", card(extensions={"depth_prompt": SECRET})),
    ("system_prompt", card(system_prompt=[SECRET])),
    ("system_prompt", card() | {"system_prompt": SECRET}),
    ("depth_prompt", card() | {"extensions": {"depth_prompt": {"prompt": SECRET}}}),
]


@pytest.mark.parametrize(("kind", "data"), INSTRUCTED)
def test_each_kind_of_hidden_instruction_is_told_and_never_its_text(
    kind: str, data: dict[str, Any], tmp_path: Path
) -> None:
    out, report = run(tmp_path, data)
    ada = character(out)
    assert SECRET in json.dumps(ada)  # it came along
    assert report.instructions == [Instructions(ada["id"], "character", "Ada", (kind,))]
    text = report.render()
    assert "Hidden instructions came along (1)" in text and f"  - 'Ada': {kind}" in text.splitlines()
    assert SECRET not in text and SECRET not in repr(report)


def test_the_kinds_come_in_one_order_and_empty_ones_are_none(tmp_path: Path) -> None:
    empty: dict[str, Any] = {"system_prompt": " ", "post_history_instructions": "", "creator_notes": None}
    _, report = run(tmp_path, card(**empty, extensions={"depth_prompt": {"prompt": "", "depth": 4}}))
    assert report.instructions == [] and "Hidden instructions" not in report.render()
    full: dict[str, Any] = {k: "x" for k in reversed(INSTRUCTION_KINDS) if k != "depth_prompt"}
    _, report = run(tmp_path, card(extensions={"depth_prompt": {"prompt": "x"}}, **full), out="b")
    assert [i.kinds for i in report.instructions] == [INSTRUCTION_KINDS]


# --- an entry, key by key ---------------------------------------------------------------------------------------------


def test_both_shapes_of_an_entry_read_alike(tmp_path: Path) -> None:
    """A card's book and a standalone one name the same things differently: one table, SillyTavern's own."""
    of_card = {
        "keys": ["k"],
        "secondary_keys": ["s"],
        "comment": "T",
        "content": "C",
        "constant": True,
        "selective": False,
        "insertion_order": 7,
        "position": "after_char",
        "enabled": False,
        "id": 3,
        "case_sensitive": True,
        "extensions": {"depth": 4},
    }
    alone = {
        "key": ["k"],
        "keysecondary": ["s"],
        "comment": "T",
        "content": "C",
        "constant": True,
        "selective": False,
        "order": 7,
        "position": "after_char",
        "disable": True,
        "uid": 3,
        "caseSensitive": True,
        "extensions": {"depth": 4},
    }
    a, _ = run(tmp_path, booked(of_card), out="a")
    b, _ = run(tmp_path, lorebook(alone), out="b")
    one, two = by_name(a)["T"], by_name(b)["T"]
    assert one.pop("characters") == [character(a)["id"]] and one.pop("id") != two.pop("id")
    assert one == two
    assert (two["x_card_enabled"], two["x_card_insertion_order"], two["x_card_id"]) == (False, 7, 3)
    assert set(ENTRY_KEYS) >= {*of_card, *alone}


@pytest.mark.parametrize(
    ("entry", "name", "comment", "from_key"),
    [
        ({"name": "N", "comment": "T", "keys": ["k"]}, "N", "T", 0),
        ({"name": "N", "comment": "N", "keys": ["k"]}, "N", None, 0),
        ({"name": "", "comment": "T", "keys": ["k"]}, "T", None, 0),
        ({"comment": " ", "keys": ["", "k", "l"]}, "k", None, 1),
        ({"keys": "k"}, "k", None, 1),
    ],
)
def test_the_name_of_an_entry(
    entry: dict[str, Any], name: str, comment: str | None, from_key: int, tmp_path: Path
) -> None:
    out, report = run(tmp_path, booked({"content": "C", **entry}))
    (body,) = (b for b in bodies(out) if b.get("supertype") == "Article")
    assert (body["name"], body.get("x_card_comment"), report.names_from_keys) == (name, comment, from_key)
    assert body["x_card_keys"] == entry["keys"]


def test_an_entry_with_text_and_no_name_has_one_made(tmp_path: Path, made_in: MadeCheck) -> None:
    out, report = run(tmp_path, booked({"keys": ["a"], "content": "A"}, {"keys": [], "content": "C"}))
    assert by_name(out)["Untitled (2)"]["description"] == "C"
    assert made_in(MADE_NAMES, report.made_names, out)["untitled-entry"] == 1


def test_an_entry_with_nothing_in_it_is_left_and_said(tmp_path: Path) -> None:
    out, report = run(tmp_path, booked({"keys": [], "content": "", "enabled": True}, "no entry", {"keys": ["k"]}))
    assert report.entries == 1 and "k" in by_name(out)
    assert report.notes == ["1 entries with no title, key or text, left behind"]
    assert report.unread == ["entry 2: no object"]


def test_switched_off_entries_come_along_open_and_are_counted(tmp_path: Path) -> None:
    out, report = run(tmp_path, lorebook(*({"comment": f"E{i}", "disable": i < 3} for i in range(5))))
    there = by_name(out)
    assert [there[f"E{i}"]["x_card_enabled"] for i in range(5)] == [False] * 3 + [True] * 2
    assert not any("hidden" in b or "status" in b for b in there.values())
    assert report.switched_off == 3 and "3 entries were switched off in SillyTavern" in report.render()


def test_keys_make_no_links(tmp_path: Path) -> None:
    out, _ = run(tmp_path, lorebook({"comment": "A", "key": ["B"]}, {"comment": "B", "content": "near A"}))
    assert not any(isinstance(v, list) and k != "x_card_keys" for b in bodies(out) for k, v in b.items())


# --- an entry from one of our worlds ----------------------------------------------------------------------------------


def ours(name: str, etype: Any = "location", ending: str | None = None, **more: Any) -> dict[str, Any]:
    told = f" (OnlyWorlds {str(etype).capitalize()})" if ending is None else ending
    there = {"element_id": OLD_ID, "element_type": etype, "world_id": OLD_WORLD, **more}
    return {"comment": name + told, "content": "C", "key": [name], "extensions": {"onlyworlds": there, "depth": 4}}


@pytest.mark.parametrize("etype", ELEMENT_TYPES)
def test_an_entry_from_a_world_has_its_type_and_its_name_back(etype: str, tmp_path: Path) -> None:
    out, report = run(tmp_path, lorebook(ours("Quay", etype)))
    (body,) = bodies(out)
    assert (body["type"], body["name"], body["description"]) == (etype, "Quay", "C")
    assert body["id"] != OLD_ID and (body["x_card_element_id"], body["x_card_world_id"]) == (OLD_ID, OLD_WORLD)
    assert "supertype" not in body and body["x_card_extensions"] == {"depth": 4} and report.typed_again == 1
    assert not lint(out).problems


@pytest.mark.parametrize("etype", ["place", "Location", "", None, 5, ["location"]])
def test_a_type_that_is_none_of_the_22_is_an_article(etype: Any, tmp_path: Path) -> None:
    out, report = run(tmp_path, lorebook(ours("Quay", etype, " (OnlyWorlds Place)")))
    (body,) = bodies(out)
    assert (body["type"], body["supertype"], body["name"]) == ("narrative", "Article", "Quay (OnlyWorlds Place)")
    assert body["x_card_element_id"] == OLD_ID and report.typed_again == 0
    assert body["x_card_extensions"] == {"onlyworlds": {"element_type": etype}, "depth": 4}  # as it was written


@pytest.mark.parametrize(
    "ending", ["", " (OnlyWorlds Object)", " (OnlyWorlds location)", "(OnlyWorlds Location)", " (Location)"]
)
def test_only_the_ending_the_way_out_writes_is_cut(ending: str, tmp_path: Path) -> None:
    out, _ = run(tmp_path, lorebook(ours("Quay", "location", ending)))
    assert [b["name"] for b in bodies(out)] == [f"Quay{ending}"]


def test_the_ending_alone_says_nothing(tmp_path: Path) -> None:
    out, _ = run(tmp_path, lorebook({"comment": "Quay (OnlyWorlds Location)", "content": "C"}))
    assert [(b["type"], b["name"]) for b in bodies(out)] == [("narrative", "Quay (OnlyWorlds Location)")]


def test_in_a_cards_book_such_an_entry_is_tied_where_its_type_can_be(tmp_path: Path) -> None:
    out, report = run(tmp_path, booked(ours("Quay"), ours("Flood", "event")))
    there = by_name(out)
    assert there["Flood"]["characters"] == [character(out)["id"]] and "characters" not in there["Quay"]
    assert report.notes == [
        "entries not linked to the card's Character, since their type has no field for one (1): location 1"
    ]
    assert not lint(out).problems


# --- the book ---------------------------------------------------------------------------------------------------------


def test_what_a_cards_book_says_of_itself_is_on_the_world(tmp_path: Path) -> None:
    told = {"description": "D", "scan_depth": 3, "token_budget": 0, "recursive_scanning": False, "extensions": {"a": 1}}
    out, _ = run(tmp_path, booked({"keys": ["k"]}, name="B", **told, odd="o"))
    w = world(out)
    assert w["name"] == "Ada" and "description" not in w
    assert {k: w[f"x_card_book_{k}"] for k in told} == told
    assert w["x_card_book_name"] == "B" and w["x_card_book_other"] == {"odd": "o"}
    assert not lint(out).problems


def test_the_world_of_a_lorebook_is_named_by_the_book_and_else_by_its_file(tmp_path: Path) -> None:
    named, _ = run(tmp_path, lorebook({"key": ["k"]}, name="The Book", description="D"), "file.json", out="a")
    assert (world(named)["name"], world(named)["description"]) == ("The Book", "D")
    for n, name in enumerate(("", None, " ")):
        out, _ = run(tmp_path, lorebook({"key": ["k"]}, name=name), "My File.json", out=f"b{n}")
        assert world(out)["name"] == "My File"


def test_the_v3_specs_own_lorebook(tmp_path: Path) -> None:
    book = {"name": "B", "entries": [{"keys": ["k"], "content": "C", "enabled": True, "insertion_order": 1}]}
    out, report = run(tmp_path, {"spec": "lorebook_v3", "data": book, "more": "m"})
    assert (report.kind, report.spec, world(out)["name"]) == ("lorebook", "lorebook_v3", "B")
    assert world(out)["x_card_spec"] == "lorebook_v3" and world(out)["x_card_outer"] == {"more": "m"}
    assert by_name(out)["k"]["description"] == "C"


def test_the_book_as_it_once_was_is_never_read(tmp_path: Path) -> None:
    """SillyTavern keeps the book a card brought beside the entries, and leaves it as it was when one is edited."""
    was = {"id": 0, "keys": ["quay"], "comment": "Old Quay", "content": "Old text.", "enabled": True}
    gone = {"id": 1, "keys": ["mill"], "comment": "Old Mill", "content": "Old too.", "enabled": True}
    before = {"name": "Old Book", "entries": [was, gone]}
    now = {"uid": 0, "key": ["harbour"], "comment": "New Quay", "content": "New text.", "disable": True}
    said = (
        "originalData, not read and left behind: the book as it came in with a card (2 entries), before any edit since"
    )
    shapes: dict[str, dict[str, Any]] = {
        "alone": lorebook(now, originalData=before),
        "v3": {"spec": "lorebook_v3", "data": lorebook(now, originalData=before)},
        "card": card(character_book=lorebook(now, originalData=before)),
    }
    for shape, data in shapes.items():
        out, report = run(tmp_path, data, out=shape)
        (body,) = (b for b in bodies(out) if b.get("supertype") == "Article")
        assert (body["name"], body["description"], body["x_card_keys"]) == ("New Quay", "New text.", ["harbour"])
        assert body["x_card_enabled"] is False and report.entries == 1
        assert b"Old" not in b"".join(tree(out).values())
        assert report.notes == [said] and said in report.render()


# --- nothing is dropped in silence ------------------------------------------------------------------------------------


def planted(keys: list[str], where: str) -> dict[str, Any]:
    return {k: f"planted {where} {k}" for k in keys}


ENTRY = [*ENTRY_KEYS, "an unknown key", "probability"]
CARD_KEYS = re.findall(
    r"\S+",
    "name description personality scenario first_mes mes_example creator_notes system_prompt post_history_instructions"
    " creator character_version nickname creator_notes_multilingual source group_only_greetings creation_date"
    " modification_date create_date creatorcomment tags talkativeness fav avatar chat spec spec_version unknown",
)


def test_every_key_is_placed_or_kept_or_named(tmp_path: Path) -> None:
    """A text of its own under every key a card, its book and its entries can have: each is in the folder, whole."""
    data = {
        **planted([k for k in CARD_KEYS if k not in ("spec", "data")], "outer"),
        "spec": "chara_card_v3",
        "data": {
            **planted(CARD_KEYS, "data"),
            "alternate_greetings": ["planted greeting"],
            "extensions": planted(["a", "depth_prompt"], "extensions"),
            "character_book": {
                **planted(["name", "description", "scan_depth", "token_budget", "recursive_scanning", "odd"], "book"),
                "extensions": planted(["a"], "book extensions"),
                "entries": [{**planted(ENTRY, "entry"), "extensions": planted(["a"], "entry extensions")}],
            },
        },
    }
    out, _ = run(tmp_path, data)
    written = b"".join(tree(out).values()).decode()
    assert [t for t in texts(data) if t not in written] == []


def test_every_key_of_a_lorebook_too(tmp_path: Path) -> None:
    entry = {**planted([k for k in ENTRY if k not in ("keys", "id")], "entry"), "extensions": planted(["a"], "ext")}
    data = {"entries": {"0": entry}, **planted(["name", "description", "scan_depth", "odd", "spec"], "book")}
    out, _ = run(tmp_path, data)
    written = b"".join(tree(out).values()).decode()
    assert [t for t in texts(data) if t not in written] == []


def texts(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [t for v in value.values() for t in texts(v)]
    if isinstance(value, list):
        return [t for v in value for t in texts(v)]
    return [value] if isinstance(value, str) else []


@pytest.mark.parametrize(
    "odd", ["zz", 77, 0.5, ["zz"], [1, None, {"a": "zz"}], {"a": "zz"}, {"entries": ["zz"]}], ids=repr
)
def test_an_odd_value_under_any_key_is_kept_or_named(odd: Any, tmp_path: Path) -> None:
    flat = {"name": "Ada", "first_mes": "F", "mes_example": "M"}
    entry = {"key": ["k"], "content": "C"}
    files: list[tuple[str, dict[str, Any]]] = []
    for key in [*CARD_KEYS, "alternate_greetings", "extensions", "character_book", "assets"]:
        files.append((key, {"spec": "chara_card_v3", "data": {**flat, key: odd}}))
        if key not in ("spec", "first_mes", "mes_example", "name"):
            files += [(key, {**flat, key: odd}), (key, {"spec": "chara_card_v3", "data": flat, key: odd})]
    for key in ("name", "description", "scan_depth", "extensions", "odd", "originalData"):
        files += [(key, booked(entry, **{key: odd})), (key, {"entries": {"0": entry}, key: odd})]
    for key in ("name", "description", "entries", "odd"):
        files.append((key, {"spec": "lorebook_v3", "data": {"entries": [entry], "name": "B", key: odd}}))
    for key in ENTRY:
        files += [(key, booked({**entry, key: odd})), (key, {"entries": {"0": {**entry, key: odd}}})]
    says = json.dumps(odd)
    for key, data in files:
        path = put(tmp_path, data)
        try:
            imp = sillytavern._Importer(sillytavern._open(path), path)
            written = json.dumps([imp.run(), imp.world])
        except ValueError:
            assert key == "entries"  # no entry in it, so no lorebook
            continue
        report = imp.report
        whole = says in written or (texts(odd) and all(t in written for t in texts(odd)))
        assert whole or key in report.render() or report.unread or report.pictures, (key, data)


@pytest.mark.parametrize("nothing", [None, "", "  ", [], {}])
def test_what_is_empty_is_not_written_and_is_named(nothing: Any, tmp_path: Path) -> None:
    keys = [k for k in CARD_KEYS if k not in ("name", "spec", "spec_version", "creatorcomment")]
    keys += ["alternate_greetings", "extensions", "character_book", "assets"]
    out, report = run(tmp_path, card(**dict.fromkeys(keys, nothing)))
    assert set(character(out)) == {"type", "id", "name", "x_card_spec", "x_card_spec_version"}
    assert report.empty == dict.fromkeys(report.empty, 1) and set(report.empty) == set(keys)
    assert all(k in report.render() for k in keys)


# --- a PNG ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["chara", "Chara", "CHARA", "ccv3", "CCV3"])
def test_the_chunks_name_counts_in_any_case(name: str, tmp_path: Path) -> None:
    out, _ = run(tmp_path, png((name, card())), "a.png")
    assert character(out)["name"] == "Ada"


def test_the_v3_chunk_counts_and_what_the_other_says_otherwise_is_named(tmp_path: Path) -> None:
    v2, v3 = card(description="old", creator="C", tags=[]), card("chara_card_v3", description="new", creator="C")
    out, report = run(tmp_path, png(("chara", v2), ("ccv3", v3), ("chara", v2)), "a.png")
    assert character(out)["description"] == "new"
    assert report.notes == [
        "1 more chara chunk(s) in the PNG, not read: the first counts",
        "the PNG holds the card twice and its chara chunk says something else, left behind, in: description",
    ]


def test_a_second_chunk_nobody_can_read_is_named(tmp_path: Path) -> None:
    _, report = run(tmp_path, png(("chara", b"AAAAA"), ("ccv3", card())), "a.png")
    assert len(report.notes) == 1 and report.notes[0].startswith("the PNG's chara chunk cannot be read (no base64")


@pytest.mark.parametrize(
    "data",
    [
        png(),
        png(("other", card()), ("charas", card())),
        png(("chara", card()))[:150],
        png(("chara", card())).replace(b"tEXt", b"zTXt"),
        png(after=chunk(b"tEXt", b"chara\0e30=")),
        b"\x89PNG\r\n\x1a\n",
    ],
    ids=["none", "other names", "cut short", "packed", "behind its end", "nothing"],
)
def test_a_png_with_no_card_is_refused(data: bytes, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="a PNG with no character card in it"):
        run(tmp_path, data, "a.png")


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (b"AAAAA", "no base64"),
        (base64.b64encode(b"\xff\xfe"), "no UTF-8"),
        (base64.b64encode(b"{"), "cannot be read"),
        (base64.b64encode(b'{"hello": "world"}'), "holds no character card"),
        (base64.b64encode(json.dumps(lorebook({"key": ["k"]})).encode()), "holds no character card"),
    ],
)
def test_a_png_whose_card_cannot_be_read_is_refused(text: bytes, why: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=why) as e:
        run(tmp_path, png(("chara", text)), "a.png")
    assert str(e.value).startswith(str(tmp_path))


def test_base64_as_the_tools_write_it(tmp_path: Path) -> None:
    text = base64.b64encode(json.dumps(card(description="\u00fc?>~" * 20), ensure_ascii=False).encode())
    assert b"+" in text or b"/" in text
    wrapped = b"\n".join(text[i : i + 60] for i in range(0, len(text), 60))
    for n, form in enumerate((text, text.rstrip(b"="), text.replace(b"+", b"-").replace(b"/", b"_"), wrapped)):
        out, _ = run(tmp_path, png(("chara", form)), "a.png", out=str(n))
        assert character(out)["description"] == "\u00fc?>~" * 20


def test_a_png_has_its_bounds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = png(("chara", card()))
    monkeypatch.setattr(sillytavern, "MAX_CHUNKS", 2)
    with pytest.raises(TooLarge, match="more than 2 chunks"):
        run(tmp_path, data, "a.png")
    monkeypatch.setattr(sillytavern, "MAX_CHUNKS", 100)
    monkeypatch.setattr(sillytavern, "MAX_CHUNK_BYTES", 50)
    with pytest.raises(TooLarge, match="the card in the PNG is more than 50 bytes"):
        run(tmp_path, data, "a.png")
    monkeypatch.setattr(sillytavern, "MAX_EXPORT_BYTES", 100)
    with pytest.raises(TooLarge, match="holds more than 100 bytes"):
        run(tmp_path, data, "a.png")


# --- what is none of it -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        {"hello": "world"},
        [],
        [card()],
        "text",
        {"name": "Ada", "description": "no card"},
        {"entries": []},
        {"entries": {}},
        {"entries": {"0": {"key": ["k"]}}},
        {"entries": {"0": {"key": ["k"], "content": "C"}, "1": "x"}},
        {"spec": "lorebook_v3", "data": {"name": "B"}},
        {"spec": "another_v1", "data": {"name": "Ada"}},
        {"spec": ["chara_card_v2"]},
        b"{",
        b"not JSON",
        b"\xff\xfe{}",
    ],
)
def test_any_other_json_is_refused(data: Any, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no SillyTavern character card and no lorebook"):
        run(tmp_path, data)
    assert not (tmp_path / "world").exists()


@pytest.mark.parametrize(
    ("data", "what"),
    [
        ({"spec": "chara_card_v2", "data": {}}, "a character card with nothing in it"),
        (
            {"spec": "chara_card_v2", "data": {"name": "", "extensions": {"fav": False}}},
            "a character card with nothing",
        ),
        (lorebook({"comment": "", "disable": False}), "a lorebook with nothing in it"),
        ({"spec": "lorebook_v3", "data": {"entries": []}}, "a lorebook with nothing in it"),
    ],
)
def test_a_file_with_nothing_in_it_is_refused(data: Any, what: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=what):
        run(tmp_path, data)


def test_a_byte_order_mark_is_no_matter(tmp_path: Path) -> None:
    plain = json.dumps(card(description="D")).encode()
    a, _ = run(tmp_path, plain, out="a")
    b, _ = run(tmp_path, b"\xef\xbb\xbf" + plain, out="b")
    assert tree(a) == tree(b)


def test_half_an_emoji_is_written_as_it_was(tmp_path: Path) -> None:
    out, report = run(tmp_path, b'{"spec": "chara_card_v2", "data": {"name": "A\\ud83d", "system_prompt": "\\ud83d"}}')
    assert character(out)["name"] == "A\ud83d"
    report.render().encode()  # a terminal takes it


def test_the_input_is_left_as_it_was(tmp_path: Path) -> None:
    raw = booked(ours("Quay"), {"keys": ["k"]})
    file = sillytavern._File(copy.deepcopy(raw), "card")
    sillytavern._Importer(file, tmp_path).run()
    assert file.raw == raw


# --- the command line -------------------------------------------------------------------------------------------------


def test_the_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "w"
    assert main([str(CARD), "--plan"]) == 0
    assert capsys.readouterr().out.endswith("Plan only: nothing written.\n")
    assert main([str(CARD), str(out)]) == 0 and capsys.readouterr().out.endswith(f"Wrote {out}.\n")
    assert main([str(CARD), str(out)]) == 2 and "not an empty directory" in capsys.readouterr().err
    assert main([str(CARD)]) == 2 and main([str(tmp_path / "none.json"), str(tmp_path / "x")]) == 2
    done = subprocess.run(
        [sys.executable, "-m", "onlyworlds.sillytavern", str(BOOK), "--plan"], capture_output=True, encoding="utf-8"
    )
    assert done.returncode == 0 and done.stdout.startswith("SillyTavern lorebook ")
