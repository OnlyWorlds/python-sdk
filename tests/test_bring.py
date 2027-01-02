"""Any export in, one world file and what to say of it out (``onlyworlds.bring``): the same bytes each app's own door
writes, on every real export among the fixtures; a file no door reads is named, never guessed at."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import tempfile
import time
import tracemalloc
import zipfile
import zlib
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from test_legendkeeper_calendars import EVENTS, preset
from test_sillytavern import INSTRUCTED

from onlyworlds import bring as module
from onlyworlds._bounded import _PIECE, read_up_to
from onlyworlds.bring import PRIVATE_MARKS, CannotBring, bring, change, items, recognise, report_json
from onlyworlds.campfire import import_campfire
from onlyworlds.cartovox import import_cartovox
from onlyworlds.folder import read_folder, write_folder
from onlyworlds.kanka import import_kanka
from onlyworlds.legendkeeper import import_legendkeeper
from onlyworlds.notion import import_notion
from onlyworlds.sillytavern import import_sillytavern
from onlyworlds.worldanvil import import_worldanvil
from onlyworlds.worldfile import read_world_file, world_file_bytes

FIXTURES = Path(__file__).parent / "fixtures"
DOORS: dict[str, Any] = {
    "kanka": import_kanka,
    "worldanvil": import_worldanvil,
    "legendkeeper": import_legendkeeper,
    "campfire": import_campfire,
    "notion": import_notion,
    "sillytavern": import_sillytavern,
}
EXPORTS = [
    ("kanka", "kanka-4-made.zip"),
    ("kanka", "quay-export-world_20261025_011029.zip"),
    ("worldanvil", "the-quay-world-export-2.scrubbed.html"),
    ("legendkeeper", "the-quay-world.lk"),
    ("legendkeeper", "the-quay-world-3.json"),
    ("campfire", "campfire-export.html"),
    ("notion", "notion-page-export-folders-locations.zip"),
    ("notion", "notion-page-export-with-subpages.zip"),
    ("sillytavern", "ilse-varrow.json"),
    ("sillytavern", "Harrowfen Almanac.json"),
]


def zipped(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return out.getvalue()


def on_disk(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize(("app", "file"), EXPORTS)
def test_every_file_is_the_one_the_apps_own_door_writes(app: str, file: str, tmp_path: Path) -> None:
    source = FIXTURES / app / file
    DOORS[app](source, out_dir=tmp_path / "out")
    brought = bring(source.read_bytes(), file)
    assert brought.app == app
    assert read_world_file(brought.world_file).entries == on_disk(tmp_path / "out")


def test_a_cartovox_backup_too(tmp_path: Path) -> None:
    root = FIXTURES / "cartovox" / "lanternmere"
    data = zipped({p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()})
    (tmp_path / "backup.zip").write_bytes(data)
    import_cartovox(tmp_path / "backup.zip", tmp_path / "out")
    brought = bring(data, "backup.zip")
    assert brought.app == "cartovox"
    assert read_world_file(brought.world_file).entries == on_disk(tmp_path / "out")


def test_a_world_comes_through_as_it_is(tmp_path: Path) -> None:
    write_folder(
        tmp_path / "w", {"id": "w1", "name": "Ferry"}, {"character": [{"id": "a", "name": "Ada", "hidden": True}]}
    )
    packed = world_file_bytes(tmp_path / "w")
    brought = bring(packed, "ferry.owworld")
    assert (brought.app, brought.world_file, brought.file_name) == ("onlyworlds", packed, "ferry.owworld")
    assert (brought.report["hidden"], brought.report["private_marks"]) == (1, "as_is")
    # A folder somebody zipped themselves, with a folder around it.
    plain = zipped({f"My world/{k}": v for k, v in on_disk(tmp_path / "w").items()})
    assert bring(plain).report["counts"] == {"character": 1}


def test_private_records_stay_in_their_owners_copy(tmp_path: Path) -> None:
    write_folder(tmp_path / "w", {"id": "w1", "name": "W"}, {"character": [{"id": "a", "name": "A"}]})
    files = on_disk(tmp_path / "w") | {
        "records/RECORDS.json": json.dumps([{"producer": "x", "path": "records/x", "private": True}]).encode(),
        "records/x/board.json": b"{}",
    }
    assert "records/x/board.json" in read_world_file(bring(zipped(files)).world_file).entries


def test_what_is_hidden_there_is_hidden_here_and_counted(tmp_path: Path) -> None:
    source = FIXTURES / "legendkeeper" / "the-quay-world.lk"
    brought = bring(source.read_bytes(), source.name)
    read_world_file(brought.world_file).to_folder(tmp_path / "w")
    marked = {i for i, e in read_folder(tmp_path / "w").elements.items() if e.body.get("hidden") is True}
    assert marked and brought.report["hidden"] == len(marked)
    assert {r["id"] for rows in brought.report["names"].values() for r in rows if r.get("hidden")} == marked
    # A board that shows a hidden page keeps its private record: this is the owner's own copy.
    assert any(name.startswith("records/legendkeeper/") for name in read_world_file(brought.world_file).entries)


def test_the_report_is_plain_json_and_adds_up() -> None:
    source = FIXTURES / "legendkeeper" / "the-quay-world.lk"
    brought = bring(source.read_bytes(), source.name)
    report = json.loads(report_json(brought))
    assert report == brought.report
    assert report["elements"] == sum(report["counts"].values()) == sum(map(len, report["names"].values()))
    assert report["world"]["name"] and brought.file_name.endswith(".owworld")
    assert report["pictures_linked"]["count"] == sum(report["pictures_linked"]["hosts"].values()) > 0
    assert "assets.legendkeeper.com" in report["pictures_linked"]["hosts"]


@pytest.mark.parametrize(("app", "file"), EXPORTS)
def test_the_doors_own_words_name_the_file_and_no_folder_of_this_run(app: str, file: str) -> None:
    said = bring((FIXTURES / app / file).read_bytes(), file).report["said"]
    assert len(said) > 100 and tempfile.gettempdir() not in said and "onlyworlds-bring-" not in said
    assert file in said or app == "legendkeeper"  # whose report names the project


KANKA = FIXTURES / "kanka" / "quay-export-world_20261025_011029.zip"


def bodies(world_file: bytes) -> dict[str, dict[str, Any]]:
    found = [json.loads(v) for k, v in read_world_file(world_file).entries.items() if k.startswith("elements/")]
    return {b["id"]: b for b in found}


def test_kankas_untouched_examples_are_given_by_id_with_what_hangs_on_them() -> None:
    brought = bring(KANKA.read_bytes(), KANKA.name)
    here = bodies(brought.world_file)
    names = sorted(here[i]["name"] for i in brought.report["examples"])
    assert {"[Allied Character Name]", "[Your Character Name]", "[Your Capital City]", "[Your Kingdom Name]"} <= set(
        names
    )
    assert all(n.startswith("[") for n in names)  # their hidden details and their tie, and nothing of the person's


def edited(name: str, /, **changes: Any) -> bytes:
    """The real export with one example's entity changed, as Kanka would write it a day later."""
    out = {}
    with zipfile.ZipFile(KANKA) as zf:
        for info in zf.infolist():
            data = zf.read(info)
            if not info.is_dir() and info.filename.endswith(".json"):
                row = json.loads(data)
                if isinstance(row, dict) and isinstance(row.get("entity"), dict) and row["entity"].get("name") == name:
                    row["entity"].update(changes)
                    row["name"] = row["entity"]["name"]
                    data = json.dumps(row).encode()
            if not info.is_dir():
                out[info.filename] = data
    return zipped(out)


def test_an_example_somebody_made_their_own_is_no_example() -> None:
    before = bring(KANKA.read_bytes()).report["examples"]
    brought = bring(edited("[Your Capital City]", name="Saltmere", updated_at="2026-10-24T08:00:00.000000Z"))
    here = bodies(brought.world_file)
    assert "Saltmere" in {b["name"] for b in here.values()}
    assert "Saltmere" not in {here[i]["name"] for i in brought.report["examples"]}
    assert len(brought.report["examples"]) == len(before) - 1


def test_the_examples_left_out_leave_no_trace(tmp_path: Path) -> None:
    brought = bring(KANKA.read_bytes(), KANKA.name)
    out = brought.report["examples"]
    less = change(brought.world_file, without=out)
    was, now = bodies(brought.world_file), bodies(less)
    assert now.keys() == was.keys() - set(out)
    text = "".join(json.dumps({k: v for k, v in b.items() if not isinstance(v, dict)}) for b in now.values())
    assert not any(i in text for i in out)
    read_world_file(less).to_folder(tmp_path / "w")
    assert not read_folder(tmp_path / "w").skipped


@pytest.mark.parametrize("said", [None, "0.3.20"])
def test_a_change_never_says_a_folder_format_the_world_did_not(said: str | None) -> None:
    world = {"id": "01a2bedc-b770-752a-8437-362fe6c84aee", "name": "W"} | ({"format_version": said} if said else {})
    ada = {"id": "01a2bedc-b770-752a-8437-362fe6c84aef", "type": "character", "name": "Ada"}
    data = zipped({"w/world.json": json.dumps(world).encode(), "w/elements/character/a.json": json.dumps(ada).encode()})
    for changed in (change(data, name="Two"), change(data, hidden=False), change(data, without=[ada["id"]])):
        with zipfile.ZipFile(io.BytesIO(changed)) as zf:
            got = json.loads(zf.read(next(n for n in zf.namelist() if n.endswith("world.json"))))
        assert got.get("format_version") == said


def test_a_change_touches_only_what_it_must(tmp_path: Path) -> None:
    write_folder(
        tmp_path / "w",
        {"id": "w1", "name": "W"},
        {
            "character": [
                {
                    "id": "a",
                    "name": "A",
                    "description": f"[Rose](ow://character/{ROSE}) at the [Rose](ow://location/{INN}).",
                    "location": INN,
                    "species": ["s1", "s2"],
                    "x_kanka_mentions": [ROSE, INN],
                },
                {"id": "b", "name": "B", "description": f"{ROSE} as a word stays", "x_note": 1.50},
                {"id": ROSE, "name": "Rose"},
            ],
            "location": [{"id": INN, "name": "Rose"}],
        },
    )
    packed = world_file_bytes(tmp_path / "w")
    assert change(packed) is packed
    renamed = read_world_file(change(packed, name="The Ferry"))
    before = read_world_file(packed).entries
    assert renamed.world["name"] == "The Ferry" and renamed.world["id"] == "w1"
    assert {k: v for k, v in renamed.entries.items() if k != "world.json"} == {
        k: v for k, v in before.items() if k != "world.json"
    }
    after = change(packed, without=[INN])
    a = bodies(after)["a"]
    assert a["description"] == f"[Rose](ow://character/{ROSE}) at the Rose."
    assert "location" not in a and a["species"] == ["s1", "s2"] and a["x_kanka_mentions"] == [ROSE]
    entries = read_world_file(after).entries
    same = {k: v for k, v in entries.items() if k.startswith("elements/character/b--") or "/rose--" in k}
    assert len(same) == 2 and all(before[k] == v for k, v in same.items())


@pytest.mark.parametrize("fresh", [False, True])
def test_a_whole_world_as_an_account_takes_it(fresh: bool) -> None:
    source = FIXTURES / "legendkeeper" / "the-quay-world.lk"
    brought = bring(source.read_bytes(), source.name)
    was = bodies(brought.world_file)
    got = items(brought.world_file, fresh=fresh)
    assert got["world"] == {"name": brought.report["world"]["name"], "producer": got["world"]["producer"]}
    assert len(got["items"]) == len(was) and all(i.keys() == {"type", "element"} for i in got["items"])
    now = {i["element"]["id"]: i for i in got["items"]}
    assert sum(i["element"].get("hidden") is True for i in got["items"]) == brought.report["hidden"]
    assert not any({"type", "created_at", "change_seq"} & i["element"].keys() for i in got["items"])
    if not fresh:
        assert now.keys() == was.keys()
        return
    text = json.dumps(got)
    assert not now.keys() & was.keys() and not any(i in text for i in was)
    # The same world under other ids: put the old ones back, by the elements' order, and it is the first answer.
    plain = items(brought.world_file)
    for a, z in zip(got["items"], plain["items"], strict=True):
        text = text.replace(a["element"]["id"], z["element"]["id"])
    assert json.loads(text) == plain
    assert items(brought.world_file, fresh=True) != got


def test_a_world_keeps_what_it_says_of_itself(tmp_path: Path) -> None:
    sent = {
        "name": "W",
        "description": f"Begin at [the inn](ow://location/{INN}).",
        "image_url": "https://example.com/w.png",
        "time_basic_unit": "day",
        "time_format_names": ["Day", "Year"],
        "time_format_equivalents": [1, 365],
        "time_range_min": 0,
        "time_range_max": 900,
        "length_unit": "m",
        "x_start": {"at": INN},
        "atlas_theme": "dusk",
        "producer": {"tool": "t"},
    }
    not_sent = {
        "id": "w1",
        "public_read": True,
        "created_at": "2026-01-01T00:00:00Z",
        "owner_character": INN,
        "mass_unit": "",
        "distance_unit": None,
        "snapshot_of": {"world": "w1"},
        "made_up": 1,
    }
    write_folder(
        tmp_path / "w",
        {**not_sent, **sent, "time_current": 12},
        {"location": [{"id": INN, "name": "Inn"}]},
    )
    file = world_file_bytes(tmp_path / "w")
    assert items(file)["world"] == {**sent, "time_range_current": 12}
    got = items(file, fresh=True)
    new = got["items"][0]["element"]["id"]
    assert new != INN and got["world"]["x_start"] == {"at": new} and f"location/{new})" in got["world"]["description"]


def test_the_folders_spelling_of_now_counts(tmp_path: Path) -> None:
    world = {"id": "w1", "name": "W", "time_range_current": 1, "time_current": 2}
    write_folder(tmp_path / "w", world, {"location": [{"id": INN, "name": "Inn"}]})
    assert items(world_file_bytes(tmp_path / "w"))["world"] == {"name": "W", "time_range_current": 2}


@pytest.mark.parametrize(
    ("key", "bad", "good"),
    [
        ("time_format_equivalents", [1, 365.25], [1, "365"]),
        ("time_format_equivalents", [1, True], [1, 7]),
        ("time_format_names", ["Day", 7], ["Day", "Week"]),
        ("time_range_max", 2**31, 2**31 - 1),
        ("time_range_min", -(2**31) - 1, -(2**31)),
        ("time_range_max", 9.5, 9),
        ("time_range_min", True, 0),
        ("time_basic_unit", "d" * 129, "d" * 128),
        ("length_unit", "m" * 65, "m" * 64),
        ("image_url", "u" * 1025, "u" * 1024),
        ("image_url", {"at": "u"}, "u"),
        ("description", ["a"], "a" * 70_000),
        ("description", "half \ud83d", "whole"),
        ("producer", {"tool": 1}, {"version": "1"}),
        ("source", "a server", {"world": "w"}),
        ("x_k", "a" * 65_527, "a" * 65_526),
    ],
)
def test_what_the_account_would_refuse_the_world_for_stays_out(key: str, bad: Any, good: Any) -> None:
    base = {"id": "w1", "name": "W"}
    assert module._world_sent({**base, key: bad}) == {"name": "W"}
    assert module._world_sent({**base, key: good}) == {"name": "W", key: good}


def test_steps_and_their_names_go_together() -> None:
    world = {"name": "W", "time_format_names": ["Day", "Year"], "time_format_equivalents": [1, 365.25]}
    assert module._world_sent(world) == {"name": "W"}
    alone = {"name": "W", "time_format_names": ["Day"]}
    assert module._world_sent({**alone, "time_format_equivalents": []}) == alone


def test_a_worlds_own_keys_share_one_room_and_nest_so_deep() -> None:
    big = {"x_a": "a" * 40_000, "x_b": "b" * 40_000, "x_c": 1}
    assert module._world_sent({"name": "W", **big}).keys() == {"name", "x_a", "x_c"}

    def nested(levels: int) -> Any:
        value: Any = []
        for _ in range(levels - 1):
            value = {"in": value}
        return value

    assert module._world_sent({"x_k": nested(15), "producer": nested(14)}).keys() == {"x_k", "producer"}
    assert module._world_sent({"x_k": nested(16), "producer": nested(15)}) == {}


def test_dates_counted_in_days_say_so() -> None:
    """LegendKeeper's dates are days of its calendar; a world that names no unit counts in years."""
    doc = {
        "id": "tl1",
        "name": "History",
        "type": "time",
        "calendarId": "exandria",
        "content": {"lanes": [], "events": EVENTS},
    }
    export = {
        "version": 1,
        "exportId": "x",
        "exportedAt": "2026-10-25T00:00:00Z",
        "resources": [{"id": "realm", "name": "The Realm", "pos": "a", "tags": [], "documents": [doc]}],
        "calendars": [preset("Exandria")],
        "resourceCount": 1,
    }
    got = items(bring(gzip.compress(json.dumps(export).encode()), "realm.lk").world_file)
    assert any("start_date" in i["element"] for i in got["items"])
    assert got["world"]["time_basic_unit"] == "day"


def test_fresh_ids_reach_into_a_text_and_an_extension(tmp_path: Path) -> None:
    other = "0192a000-0000-7000-8000-0000000000ff"
    write_folder(
        tmp_path / "w",
        {"id": "w1", "name": "W"},
        {
            "character": [
                {
                    "id": ROSE,
                    "name": "Rose",
                    "description": f"[In](ow://location/{INN}) and {other}",
                    "x_k": {"at": [INN.upper()]},
                }
            ],
            "location": [{"id": INN, "name": "Inn"}, {"id": ADA, "name": "Far", "known_of": True}],
        },
    )
    got = items(world_file_bytes(tmp_path / "w"), fresh=True)["items"]
    rose, inn = (next(i["element"] for i in got if i["element"]["name"] == n) for n in ("Rose", "Inn"))
    assert rose["description"] == f"[In](ow://location/{inn['id']}) and {other}" and rose["x_k"] == {"at": [inn["id"]]}
    assert len(got) == 2


def test_each_pair_of_linked_elements_once(tmp_path: Path) -> None:
    write_folder(
        tmp_path / "w",
        {"id": "w1", "name": "W"},
        {
            "character": [
                {"id": "a", "name": "A", "friends": ["b", "a", "gone"], "location": "l"},
                {"id": "b", "name": "B", "friends": ["a"], "x_kanka_mentions": ["l"], "description": "a"},
            ],
            "location": [{"id": "l", "name": "L"}],
            "pin": [{"id": "p", "name": "P", "element_type": "location", "element_id": "l"}],
        },
    )
    links = bring(world_file_bytes(tmp_path / "w")).report["links"]
    assert sorted(map(sorted, links)) == [["a", "b"], ["a", "l"], ["b", "l"], ["l", "p"]]
    pin = bodies(change(world_file_bytes(tmp_path / "w"), without=["l"]))["p"]
    assert pin == {"id": "p", "name": "P", "type": "pin"} or pin == {"id": "p", "name": "P"}


ROSE, INN, ADA = (f"0192a000-0000-7000-8000-00000000000{n}" for n in (1, 2, 3))


def world_of(**files: dict[str, Any]) -> bytes:
    """A world file made by hand, one file for each element given: the key is its file, ``__`` a folder's end."""
    return zipped(
        {"world.json": b'{"id": "w1", "name": "W"}'}
        | {f"{k.replace('__', '/')}.json": json.dumps(v).encode() for k, v in files.items()}
    )


def test_a_second_element_with_an_id_is_named_and_not_sent() -> None:
    data = world_of(
        elements__character__a={"id": ROSE, "name": "Rose", "location": INN.upper()},
        elements__character__b={"id": ROSE, "name": "Rose the elder"},
        elements__character__c={"id": ROSE.upper(), "name": "ROSE", "friends": [ADA]},
        elements__character__d={"id": ADA, "name": "Ada", "friends": [ROSE, ROSE.upper()]},
        elements__location__a={"id": INN, "name": "Inn"},
        spatial__marker__a={"id": INN, "name": "Old inn"},
    )
    brought = bring(data, "w.owworld")
    report = brought.report
    assert report["counts"] == {"character": 2, "location": 1} and report["elements"] == 3
    (row,) = report["left"]
    assert (row["what"], row["count"]) == ("duplicates", 3)
    assert sorted(row["examples"]) == [
        "Old inn: spatial/marker/a.json",
        "ROSE: elements/character/c.json",
        "Rose the elder: elements/character/b.json",
    ]
    assert sorted(map(sorted, report["links"])) == [[ROSE, INN], [ROSE, ADA]]
    assert json.loads(report_json(brought)) == report
    sent = items(brought.world_file)["items"]
    assert sorted(i["element"]["name"] for i in sent) == ["Ada", "Inn", "Rose"]
    assert len({i["element"]["id"].lower() for i in items(brought.world_file, fresh=True)["items"]}) == 3
    # Left out by its id, in either case, it goes whole: no second one comes up in its stead.
    for without in ([ROSE, INN], [ROSE.upper(), INN.upper()]):
        less = bring(change(brought.world_file, without=without)).report
        assert less["counts"] == {"character": 1} and less["left"] == [] and less["links"] == []
        (ada,) = (i["element"] for i in items(change(brought.world_file, without=without))["items"])
        assert ada["friends"] == []


#: Where the second of two elements with one id can stand, and its id as it is written there.
SECOND = {
    "the same folder": ("elements__marker__b", ROSE),
    "another type": ("elements__pin__a", ROSE),
    "the older layout": ("spatial__marker__a", ROSE),
    "another case": ("elements__marker__b", ROSE.upper()),
}
BRAM = "0192a000-0000-7000-8000-00000000000b"


def two_of_one_id(first: bool, second: bool, where: str | None) -> bytes:
    """Ada, who links Rose and the hidden Bram; Rose, hidden or not; and a second element with Rose's id, or none."""
    file, twin = SECOND[where or "the same folder"]
    text = f"[Rose](ow://marker/{ROSE}) met [somebody](ow://character/{BRAM})."
    files: dict[str, dict[str, Any]] = {
        "elements__character__a": {"id": ADA, "name": "Ada", "description": text, "x_tool_mentions": [ROSE, BRAM]},
        "elements__character__b": {"id": BRAM, "name": "Bram", "description": "BRAMTEXT", "hidden": True},
        "elements__marker__a": {"id": ROSE, "name": "Rose", "description": "FIRSTTEXT", "hidden": first},
    }
    if where:
        files[file] = {"id": twin, "name": "Rose the elder", "description": "SECONDTEXT", "hidden": second}
    return world_of(**files)


TWO = [(first, second, where) for where in SECOND for first in (False, True) for second in (False, True)]


@pytest.mark.parametrize(("first", "second", "where"), TWO)
def test_a_hidden_second_element_with_an_id_counts_as_hidden(first: bool, second: bool, where: str) -> None:
    report = bring(two_of_one_id(first, second, where), "w.owworld").report
    assert report["hidden"] == 1 + first + second
    assert report["elements"] == 3 and [(r["what"], r["count"]) for r in report["left"]] == [("duplicates", 1)]


@pytest.mark.parametrize(("first", "second", "where"), [*TWO, (False, False, None), (True, False, None)])
def test_an_id_with_one_hidden_element_is_not_passed_on(first: bool, second: bool, where: str | None) -> None:
    out = first or second  # nobody can say which file's mark is the element's
    passed = change(two_of_one_id(first, second, where), hidden=False)
    entries = read_world_file(passed).entries
    whole = b"\n".join(entries.values()).decode()
    assert ("FIRSTTEXT" in whole) is not out
    assert "SECONDTEXT" not in whole and "Rose the elder" not in whole  # no reader showed it, hidden or not
    assert "BRAMTEXT" not in whole and BRAM not in whole
    assert sum(k.startswith(("elements/", "spatial/")) for k in entries) == 2 - out
    ada = bodies(passed)[ADA]
    rose = "Rose" if out else f"[Rose](ow://marker/{ROSE})"
    assert ada["description"] == f"{rose} met somebody."
    assert ada["x_tool_mentions"] == ([] if out else [ROSE])
    report = bring(passed, "w.owworld").report
    assert (report["elements"], report["hidden"], report["left"]) == (2 - out, 0, [])
    assert change(passed, hidden=False) == passed


KING = {"id": ROSE, "name": "The King", "description": "KINGTEXT", "hidden": True}
NO_ID = {k: v for k, v in KING.items() if k != "id"}
BOARD = "records/legendkeeper/boards/b.json"


def records(private: object) -> dict[str, bytes]:
    row = {"producer": "legendkeeper", "format": "boards", "version": "1", "deltas": False, "private": private}
    return {"records/RECORDS.json": json.dumps([row]).encode(), BOARD: b'{"shapes": ["KINGTEXT"]}'}


#: what lies in the world file beside Ada: (its files, what ``hidden`` counts, what stays home)
HOME: dict[str, tuple[dict[str, bytes], int, int]] = {
    "nothing more": ({}, 0, 0),
    "a record that is not private": (records(False), 0, 0),
    "a picture nobody names": ({"media/a.png": b"png"}, 0, 0),
    "a hidden element": ({"elements/character/k.json": json.dumps(KING).encode()}, 1, 1),
    "hidden, and no id": ({"elements/character/k.json": json.dumps(NO_ID).encode()}, 0, 1),
    "hidden, in a folder that is no type": ({"elements/faction/k.json": json.dumps(KING).encode()}, 0, 1),
    "hidden, and cut short": ({"elements/character/k.json": json.dumps(KING).encode()[:-1]}, 0, 1),
    "a private record": (records(True), 0, 1),
    "a hidden element and a private record": (
        {"elements/character/k.json": json.dumps(KING).encode()} | records(True),
        1,
        2,
    ),
}


@pytest.mark.parametrize("case", HOME)
def test_what_stays_home_is_what_the_file_to_pass_on_lacks(case: str) -> None:
    more, hidden, home = HOME[case]
    ada = {"elements/character/a.json": json.dumps({"id": ADA, "name": "Ada"}).encode()}
    brought = bring(zipped({"world.json": b'{"id": "w1", "name": "W"}'} | ada | more), "w.owworld")
    assert (brought.report["hidden"], brought.report["stays_home"]) == (hidden, home)
    full, passed = (read_world_file(f).entries for f in (brought.world_file, change(brought.world_file, hidden=False)))
    assert len([k for k in full.keys() - passed.keys() if not k.startswith("media/")]) == home
    secret = b"KINGTEXT"
    assert any(secret in v for v in full.values()) is (home > 0 or BOARD in more)
    assert any(secret in v for v in passed.values()) is (home == 0 and BOARD in more)


def test_records_that_do_not_say_which_are_private_are_never_called_none() -> None:
    files = {"world.json": b'{"id": "w1", "name": "W"}', "records/RECORDS.json": b"not json", BOARD: b"{}"}
    brought = bring(zipped(files), "w.owworld")
    assert brought.report["stays_home"] is None
    with pytest.raises(ValueError, match="cannot tell which records are private"):
        change(brought.world_file, hidden=False)


@pytest.mark.parametrize("hidden", [None, 0, 1, 2])
def test_of_three_with_an_id_one_hidden_keeps_all_from_being_passed_on(hidden: int | None) -> None:
    names = ["Rose", "The heir", "Rose the elder"]
    three = [{"id": ROSE, "name": name, "hidden": n == hidden} for n, name in enumerate(names)]
    data = world_of(elements__character__a=three[0], elements__character__b=three[1], elements__character__c=three[2])
    assert bring(data).report["hidden"] == (hidden is not None)
    assert [b["name"] for b in bodies(change(data, hidden=False)).values()] == (["Rose"] if hidden is None else [])
    assert bodies(change(data, without=[ROSE], hidden=False)) == {}


@pytest.mark.parametrize(("app", "file"), EXPORTS)
def test_a_file_to_pass_on_holds_everything_visible_and_nothing_else(app: str, file: str) -> None:
    world_file = bring((FIXTURES / app / file).read_bytes(), file).world_file
    was, now = bodies(world_file), bodies(change(world_file, name="Theirs", hidden=False))
    assert now.keys() == {i for i, b in was.items() if not b.get("hidden")}
    text = json.dumps(now)
    assert not any(i in text for i, b in was.items() if b.get("hidden"))


def test_private_records_and_files_that_are_no_element_are_not_passed_on() -> None:
    files = {
        "world.json": b'{"id": "w1", "name": "W"}',
        "elements/character/old/heir.json": json.dumps({"id": ADA, "name": "The heir", "hidden": True}).encode(),
        "records/RECORDS.json": json.dumps([{"producer": "x", "path": "records/x", "private": True}]).encode(),
        "records/x/board.json": b"{}",
    }
    world_file = zipped(files)
    assert files.keys() <= read_world_file(change(world_file, name="V")).entries.keys()
    assert read_world_file(change(world_file, hidden=False)).entries.keys() == {"world.json", "records/RECORDS.json"}


def test_a_stub_gives_way_to_the_whole_element_it_stands_for() -> None:
    data = world_of(
        elements__character__a={"id": ROSE.upper() + "-A", "name": "Far", "known_of": True},
        elements__character__b={"id": ROSE + "-a", "name": "Rose"},
    )
    brought = bring(data)
    assert [r["name"] for r in brought.report["names"]["character"]] == ["Rose"]
    assert brought.report["left"] == [
        {"what": "duplicates", "count": 1, "examples": ["Far: elements/character/a.json"]}
    ]
    assert [i["element"]["name"] for i in items(data)["items"]] == ["Rose"]


def stub_and_whole(*, stub_hidden: bool = False, whole_hidden: bool = False) -> bytes:
    """A stub in ``elements/`` and the whole element in ``spatial/``, one id, both linked with Ada."""
    return world_of(
        elements__character__a={"id": ADA, "name": "Ada", "x_tool_mentions": [ROSE]},
        elements__marker__a={"id": ROSE, "name": "Far", "known_of": True, "hidden": stub_hidden},
        spatial__marker__a={"id": ROSE, "name": "Rose", "x_tool_mentions": [ADA], "hidden": whole_hidden},
    )


def test_a_whole_element_in_the_older_layout_is_not_lost_behind_its_stub() -> None:
    data = stub_and_whole()
    report = bring(data).report
    assert report["elements"] == 2 and [r["name"] for r in report["names"]["marker"]] == ["Rose"]
    assert report["left"] == [{"what": "duplicates", "count": 1, "examples": ["Far: elements/marker/a.json"]}]
    assert sorted(i["element"]["name"] for i in items(data)["items"]) == ["Ada", "Rose"]
    entries = read_world_file(change(data, hidden=False)).entries
    assert "spatial/marker/a.json" in entries and "elements/marker/a.json" not in entries
    assert bodies(change(data, hidden=False))[ADA]["x_tool_mentions"] == [ROSE]


def test_the_whole_element_loses_its_links_to_what_is_left_out() -> None:
    (rose,) = (i["element"] for i in items(change(stub_and_whole(), without=[ADA]))["items"])
    assert (rose["name"], rose["x_tool_mentions"]) == ("Rose", [])


@pytest.mark.parametrize(("stub", "whole"), [(False, True), (True, False), (True, True)])
def test_a_stub_or_its_whole_element_hidden_keeps_both_from_being_passed_on(stub: bool, whole: bool) -> None:
    data = stub_and_whole(stub_hidden=stub, whole_hidden=whole)
    assert bring(data).report["hidden"] == stub + whole
    sent = {i["element"]["name"]: i["element"].get("hidden", False) for i in items(data)["items"]}
    assert sent == {"Ada": False, "Rose": whole}
    passed = change(data, hidden=False)
    assert read_world_file(passed).entries.keys() == {"world.json", "elements/character/a.json"}
    assert bodies(passed)[ADA]["x_tool_mentions"] == []


@pytest.mark.parametrize(("app", "file"), EXPORTS)
def test_no_door_writes_two_of_one_id(app: str, file: str) -> None:
    left = bring((FIXTURES / app / file).read_bytes(), file).report["left"]
    assert "duplicates" not in {row["what"] for row in left}


def test_what_is_known_of_private_things_is_said_for_every_app() -> None:
    assert set(PRIVATE_MARKS) == {*DOORS, "cartovox", "onlyworlds"}
    assert {app for app, kept in PRIVATE_MARKS.items() if kept == "none"} == {"campfire", "notion", "sillytavern"}
    for app, file in EXPORTS:
        assert bring((FIXTURES / app / file).read_bytes(), file).report["private_marks"] == PRIVATE_MARKS[app]


ALL_KINDS = ["system_prompt", "post_history_instructions", "creator_notes", "depth_prompt"]


Row = dict[str, Any]


def followed(brought: Any, *, more: int = 0) -> list[Row]:
    """The rows of ``instructions``, each ``at`` followed in the world file to its text: always one with words in it."""
    said, here = brought.report["instructions"], bodies(brought.world_file)
    assert said.keys() == {"rows", "more"} and said["more"] == more
    assert len(said["rows"]) <= 200
    for row in said["rows"]:
        assert 0 < len(row["texts"]) <= 50
        order = [ALL_KINDS.index(t["kind"]) for t in row["texts"]]
        assert order == sorted(order) and len({json.dumps(t["at"]) for t in row["texts"]}) == len(order)
        for t in row["texts"]:
            value: Any = here[row["id"]]
            for step in t["at"]:
                assert isinstance(value, dict if isinstance(step, str) else list)
                value = value[step]
            assert isinstance(value, str) and value.strip() and json.dumps(value) not in json.dumps(said)
    rows: list[Row] = said["rows"]
    return rows


def places(**held: Any) -> list[tuple[str, list[str | int]]]:
    """Kind and place of each instruction told of one element that holds these."""
    data = world_of(elements__character__a={"id": ADA, "name": "Ada", **held})
    return [(t["kind"], t["at"]) for row in followed(bring(data, "w.owworld")) for t in row["texts"]]


def test_hidden_instructions_are_told_and_never_their_text() -> None:
    data = {k: "never told" for k in ALL_KINDS if k != "depth_prompt"}
    data |= {"name": "Ada", "extensions": {"depth_prompt": {"prompt": "never told", "depth": 4}}}  # type: ignore[dict-item]
    brought = bring(json.dumps({"spec": "chara_card_v2", "data": data}).encode(), "ada.json")
    (ada,) = brought.report["names"]["character"]
    ats = [[f"x_card_{k}"] for k in ALL_KINDS[:3]] + [["x_card_extensions", "depth_prompt", "prompt"]]
    texts = [{"kind": k, "at": at} for k, at in zip(ALL_KINDS, ats, strict=True)]
    row = {"type": "character", "id": ada["id"], "name": "Ada", "texts": texts}
    assert followed(brought) == [row]
    assert b"never told" in b"".join(read_world_file(brought.world_file).entries.values())
    assert "never told" not in report_json(brought)
    # Saved, and brought back another day: no door runs, and they are in it all the same.
    again = bring(brought.world_file, "ada.owworld")
    assert (again.app, followed(again)) == ("onlyworlds", [row])


@pytest.mark.parametrize(("app", "file"), EXPORTS)
def test_an_app_that_has_none_says_no_rows(app: str, file: str) -> None:
    rows = followed(bring((FIXTURES / app / file).read_bytes(), file))
    note = {"kind": "creator_notes", "at": ["x_card_creator_notes"]}
    assert [(r["name"], r["texts"]) for r in rows] == ([("Ilse Varrow", [note])] if file == "ilse-varrow.json" else [])


def test_a_hidden_elements_instructions_are_marked_for_they_stay_home() -> None:
    prompt = {"x_card_system_prompt": "s"}
    data = world_of(
        elements__character__a={"id": ADA, "name": "Ada", **prompt},
        elements__character__b={"id": ROSE, "name": "Rose", "hidden": True, **prompt},
        elements__location__a={"id": INN, "name": "Inn"},
    )
    texts = {"texts": [{"kind": "system_prompt", "at": ["x_card_system_prompt"]}]}
    assert followed(bring(data, "w.owworld")) == [
        {"type": "character", "id": ADA, "name": "Ada", **texts},
        {"type": "character", "id": ROSE, "name": "Rose", **texts, "hidden": True},
    ]


@pytest.mark.parametrize(
    "held",
    [
        {"x_card_system_prompt": " "},
        {"x_card_system_prompt": 5},
        {"x_card_creator_notes_multilingual": {"de": "", "fr": [None]}},
        {"x_card_extensions": {"depth_prompt": {"prompt": "", "role": "system"}}},
        {"x_card_extensions": "depth_prompt", "x_card_outer": "system_prompt", "x_card_other": ["creator_notes"]},
        {"x_other_system_prompt": "another app's"},
    ],
    ids=repr,
)
def test_only_what_has_words_in_it_is_an_instruction(held: dict[str, Any]) -> None:
    assert places(**held) == []


@pytest.mark.parametrize(("kind", "data"), INSTRUCTED)
def test_every_place_a_card_can_hold_one_leads_to_its_text(kind: str, data: dict[str, Any]) -> None:
    (row,) = followed(bring(json.dumps(data).encode(), "ada.json"))
    assert [t["kind"] for t in row["texts"]] == [kind]


def test_each_text_is_told_by_its_own_place() -> None:
    notes = {"de": "Hallo", "fr": " ", "en": "Hello", "es": "Hola"}
    assert places(x_card_creator_notes_multilingual=notes) == [
        ("creator_notes", ["x_card_creator_notes_multilingual", lang]) for lang in ("de", "en", "es")
    ]
    deep = {"a": [1, "one", {"b": ["", "two"]}], "c": None, "d": "three"}
    assert places(x_card_system_prompt=deep) == [
        ("system_prompt", ["x_card_system_prompt", *at]) for at in (["a", 1], ["a", 2, "b", 1], ["d"])
    ]
    assert places(x_card_extensions={"depth_prompt": "in no object"}) == [
        ("depth_prompt", ["x_card_extensions", "depth_prompt"])
    ]
    assert places(x_card_extensions={"depth_prompt": {"role": "system", "prompt": ["a", "b"]}}) == [
        ("depth_prompt", ["x_card_extensions", "depth_prompt", "prompt", n]) for n in (0, 1)
    ]


def test_the_kinds_come_in_their_order_and_the_rest_as_the_element_holds_it() -> None:
    assert places(
        x_card_other={"creatorcomment": "1", "system_prompt": "2"},
        x_card_extensions={"depth_prompt": {"prompt": "3"}},
        x_card_creator_notes="4",
        x_card_outer={"extensions": {"depth_prompt": {"prompt": "5"}}, "creator_notes": "6", "chat": "no kind"},
        x_card_system_prompt="7",
    ) == [
        ("system_prompt", ["x_card_other", "system_prompt"]),
        ("system_prompt", ["x_card_system_prompt"]),
        ("creator_notes", ["x_card_other", "creatorcomment"]),
        ("creator_notes", ["x_card_creator_notes"]),
        ("creator_notes", ["x_card_outer", "creator_notes"]),
        ("depth_prompt", ["x_card_extensions", "depth_prompt", "prompt"]),
        ("depth_prompt", ["x_card_outer", "extensions", "depth_prompt", "prompt"]),
    ]


def test_a_card_made_up_to_fill_the_report_does_not() -> None:
    many = {"x_card_system_prompt": [f"s{i}" for i in range(60)], "x_card_creator_notes": "the last"}
    data = world_of(elements__character__a={"id": ADA, "name": "Ada", **many})
    (row,) = followed(bring(data, "w.owworld"), more=11)
    assert [t["at"][1] for t in row["texts"]] == list(range(50))  # the first ones
    people = {
        f"elements__character__c{i:03}": {"id": ADA[:-3] + f"{i:03}", "name": "A", "x_card_system_prompt": ["a", "b"]}
        for i in range(203)
    }
    rows = followed(bring(world_of(**people), "w.owworld"), more=6)
    assert len(rows) == 200 and all(len(r["texts"]) == 2 for r in rows)
    long = {"x_card_system_prompt": {"k" * 980: "told", "k" * 981: "not told", "short": "told too"}}
    data = world_of(elements__character__a={"id": ADA, "name": "Ada", **long})
    (row,) = followed(bring(data, "w.owworld"), more=1)
    assert [len(t["at"][1]) for t in row["texts"]] == [980, 5]


def test_a_lorebook_with_no_name_is_named_by_its_file() -> None:
    data = json.dumps({"entries": {"0": {"key": ["quay"], "content": "Old stone."}}}).encode()
    assert bring(data, "C:/mine/The Quay.json").report["world"]["name"] == "The Quay"
    assert bring(data, "The Quay.json").file_name == "the-quay.owworld"


CASES = json.loads((FIXTURES / "export-files.cases.json").read_text(encoding="utf-8"))["cases"]


def answer(case: dict[str, Any]) -> dict[str, str]:
    """What ``recognise`` says of a shared case, in the words both packages are held to."""
    if "zip" in case:
        data = zipped({k: v.encode() for k, v in case["zip"].items()})
    else:
        data = bytes.fromhex(case["hex"]) if "hex" in case else case["text"].encode()
    return answer_of(data)


def answer_of(data: bytes) -> dict[str, str]:
    try:
        app = recognise(data).app
    except CannotBring as e:
        if e.reason == "other_format":
            return {"kind": "wrong-format", "app": str(e.app), "found": e.found, "choose": e.choose}
        if e.reason == "notes":
            return {"kind": "notes", "in": "text"} | ({"found": e.found} if e.found else {})
        if e.reason == "document":
            return {"kind": "notes", "in": e.found}
        return {"kind": e.reason}
    return {"kind": "world"} if app == "onlyworlds" else {"kind": "export", "app": app}


@pytest.mark.parametrize("case", CASES, ids=[c["what"] for c in CASES])
def test_which_file_it_is(case: dict[str, Any]) -> None:
    assert answer(case) == case["is"]


def test_a_world_kept_as_notes_is_never_an_empty_world() -> None:
    """It came in as a world with nothing in it, and no word. Who holds one is told how to get it here."""
    note = b"---\nid: 019a8000-0000-7000-8000-000000000001\n---\nA keeper."
    data = zipped({"Tower/world.json": b'{"id": "w", "name": "Tower"}', "Tower/Character/Ada.md": note})
    with pytest.raises(CannotBring) as e:
        bring(data, "Tower.zip")
    assert (e.value.reason, e.value.found, e.value.app) == ("notes", "onlyworlds", None)
    assert "Export as OnlyWorlds folder" in str(e.value)


def test_many_worlds_and_folders_in_a_zip_are_told_in_no_time() -> None:
    deep = "elements/" * 3000
    files = {f"{n}/world.json": b"" for n in range(6000)} | {f"{n}/a/{deep}{n}.json": b"" for n in range(40)}
    data = zipped(files | {f"{n}/{n}.md": b"" for n in range(6000)})
    began = time.perf_counter()
    assert answer_of(data) == {"kind": "notes", "in": "text"}
    assert time.perf_counter() - began < 5


@pytest.mark.parametrize(
    ("head", "size", "tail", "known"),
    [
        ('{"x":"', 5, '","spec":"chara_card_v2","data":{}}', True),
        ('{"spec":"chara_card_v2","data":{"x":"', 5, '"', False),  # cut short at its very end
        ('{"spec":"chara_card_v2","data":{"x":"', 65, '"}}', True),  # past what is read for it: told from its beginning
        ('{"x":"', 65, '","spec":"chara_card_v2","data":{}}', False),
    ],
)
def test_a_long_card_is_read_whole_to_be_told(head: str, size: int, tail: str, known: bool) -> None:
    data = head.encode() + b" " * size * 1024 * 1024 + tail.encode()
    assert answer_of(data) == ({"kind": "export", "app": "sillytavern"} if known else {"kind": "unknown"})


def test_the_cases_are_the_npm_sdks_too() -> None:
    data = (FIXTURES / "export-files.cases.json").read_bytes()
    assert hashlib.sha256(data).hexdigest() == "9757244ae4c0df4935a0360afd2e44ed66e3674d6ef18561852474f3f25c988b"


@pytest.mark.parametrize(("app", "file"), EXPORTS)
def test_every_real_export_is_known(app: str, file: str) -> None:
    assert recognise((FIXTURES / app / file).read_bytes()).app == app


@pytest.mark.parametrize(
    ("data", "app"),
    [
        (zipped({"campaign.json": b"{", "info.json": b"{}"}), "kanka"),
        (gzip.compress(b'{"exportId": "q", "resources": {}}'), "legendkeeper"),
        (zipped({"world.json": b"{"}), "onlyworlds"),
        (b'{"spec": "chara_card_v2"}', "sillytavern"),
        (b'{"spec": "chara_card_v2", "data": {"name": ' + b"[" * 200 + b"]" * 200 + b"}}", "sillytavern"),
    ],
)
def test_an_export_its_door_refuses(data: bytes, app: str) -> None:
    with pytest.raises(CannotBring) as e:
        bring(data, "x.bin")
    assert (e.value.reason, e.value.app) == ("refused", app)
    assert tempfile.gettempdir() not in str(e.value)


def test_an_export_that_breaks_off_is_damaged_and_never_a_fault_of_ours() -> None:
    data = (FIXTURES / "legendkeeper" / "the-quay-world.lk").read_bytes()
    broken = data[:20006] + b"\xff\xff" + data[20008:]
    with pytest.raises(zlib.error):  # no ValueError, and no OSError either
        gzip.decompress(broken)
    for cut in (data[:-1], data[: len(data) // 2], data[:-8] + bytes(8), broken):
        assert recognise(cut).app == "legendkeeper"  # told by its beginning
        with pytest.raises(CannotBring) as e:
            bring(cut, "realm.lk")
        assert (e.value.reason, e.value.app) == ("damaged", "legendkeeper")
        assert str(e.value).startswith("realm.lk: cannot read the export (")


def test_a_gzip_that_is_something_else_is_not_legendkeepers() -> None:
    for data, reason in ((gzip.compress(b"a letter"), "unknown"), (gzip.compress(b"a letter" * 9)[:20], "damaged")):
        with pytest.raises(CannotBring) as e:
            bring(data, "x.gz")
        assert (e.value.reason, e.value.app) == (reason, None)


def test_a_small_gzip_that_would_unpack_to_a_great_deal_is_told_from_its_beginning() -> None:
    keys = b'{"exportId":"q","resources":[]}'
    bomb = gzip.compress(b" " * 200_000_000 + keys, 1)
    began = time.perf_counter()
    tracemalloc.start()
    with pytest.raises(CannotBring) as e:
        recognise(bomb)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert e.value.reason == "unknown" and time.perf_counter() - began < 2 and peak < 64 * 1024 * 1024
    with pytest.raises(CannotBring) as e:
        recognise(bomb[:-20])  # its end is never looked at, so that it's missing isn't seen
    assert e.value.reason == "unknown"
    noise = " ".join(hashlib.sha256(str(n).encode()).hexdigest() for n in range(9_000)).encode()
    for level in (0, 1, 9):
        assert recognise(gzip.compress(b'{"a":"' + noise + b'",' + keys[1:], level)).app == "legendkeeper"


def test_a_world_beside_kankas_file_names_is_the_world(tmp_path: Path) -> None:
    write_folder(tmp_path / "w", {"id": "w1", "name": "Ferry"}, {"character": [{"id": "a", "name": "Ada"}]})
    brought = bring(zipped(on_disk(tmp_path / "w") | {"campaign.json": b"{}", "info.json": b"{}"}), "ferry.zip")
    assert (brought.app, brought.report["counts"]) == ("onlyworlds", {"character": 1})


def test_a_long_text_is_told_in_no_time() -> None:
    began = time.perf_counter()
    for text in (
        '"' * 3_000_000,
        "<title>" * 400_000,
        "<meta" + " " * 3_000_000,
        '"' + " " * 3_000_000,
        "```" * 1_000_000,
    ):
        with pytest.raises(CannotBring):
            recognise(text.encode())
    assert time.perf_counter() - began < 5


def test_a_file_is_told_by_what_is_in_it_and_its_name_is_only_a_name() -> None:
    data = (FIXTURES / "legendkeeper" / "the-quay-world.lk").read_bytes()
    assert recognise(data).app == "legendkeeper"
    for name in ("notes.txt", "", "../../x", "C:\\Users\\a\\con?.lk", "..", "a" * 400):
        assert bring(data, name).report["counts"]


def test_the_bar_only_goes_on_and_ends_full() -> None:
    seen: list[float] = []
    bring((FIXTURES / "legendkeeper" / "the-quay-world.lk").read_bytes(), "x.lk", on_progress=seen.append)
    assert len(seen) > 15 and seen == sorted(set(seen)) and seen[0] > 0 and seen[-1] == 1.0
    assert max(b - a for a, b in pairwise(seen)) < 0.2


def test_nothing_is_left_on_the_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    bring((FIXTURES / "campfire" / "campfire-export.html").read_bytes(), "x.html")
    with pytest.raises(CannotBring):
        bring(zipped({"campaign.json": b"{", "info.json": b"{}"}), "x.zip")
    assert not list(tmp_path.iterdir())


def test_a_bounded_read_never_asks_for_the_whole_bound() -> None:
    asked: list[int] = []

    class Fh:
        def __init__(self, data: bytes) -> None:
            self.fh = io.BytesIO(data)

        def read(self, size: int, /) -> bytes:
            asked.append(size)
            return self.fh.read(size)

    data = bytes(range(256)) * 9000  # 2.3 MB
    assert read_up_to(Fh(data), 256 * _PIECE) == data
    assert max(asked) <= _PIECE
    assert read_up_to(Fh(data), 1000) == data[:1001] and read_up_to(Fh(data), len(data)) == data


def passages(tmp_path: Path, *bodies: dict[str, Any]) -> list[dict[str, Any]]:
    write_folder(
        tmp_path / "w",
        {"id": "w1", "name": "W"},
        {"character": [{"id": f"c{n}", "name": f"C{n}", **b} for n, b in enumerate(bodies)]},
    )
    found: list[dict[str, Any]] = bring(world_file_bytes(tmp_path / "w")).report["passages"]
    return found


def test_two_of_one_name_are_the_first_passage(tmp_path: Path) -> None:
    rose = f"I left [Rose](ow://character/{ROSE}) at the [Rose](ow://location/{INN})."
    found = passages(
        tmp_path,
        {"description": f"She knows [Ada](ow://character/{ADA}) and [Rose](ow://character/{ROSE}). No link here."},
        {"description": f"It rained. {rose} Nobody saw it."},
        {"description": "No link at all."},
        {"description": f"[Rose](ow://character/{ROSE}) and once more [Rose](ow://character/{ROSE}) again."},
    )
    assert [p["text"] for p in found][:2] == [
        rose,
        f"She knows [Ada](ow://character/{ADA}) and [Rose](ow://character/{ROSE}).",
    ]
    assert found[0]["id"] == "c1" and found[0]["field"] == "description"


def test_a_sentence_says_where_its_names_stand_as_a_browser_counts(tmp_path: Path) -> None:
    text = f"\U0001f339 **I** left [Rose \\[the elder\\]](ow://character/{ROSE}) at the [Rose](ow://location/{INN})."
    (row,) = passages(tmp_path, {"description": text})
    assert row["plain"] == "\U0001f339 I left Rose [the elder] at the Rose."
    units = row["plain"].encode("utf-16-le")
    said = [(units[2 * m["start"] : 2 * m["end"]].decode("utf-16-le"), m["id"]) for m in row["marks"]]
    assert said == [("Rose [the elder]", ROSE), ("Rose", INN)]


@pytest.mark.parametrize(
    "little", ["{} ", "# {}", "- see {}", "| {} | an old inn by the water |", "1. The {}", "> {} and {}"]
)
def test_a_line_that_holds_little_but_the_name_is_no_sentence(tmp_path: Path, little: str) -> None:
    assert passages(tmp_path, {"description": little.replace("{}", f"[Rose](ow://character/{ROSE})")}) == []


def test_a_sentence_in_a_list_loses_the_lists_mark(tmp_path: Path) -> None:
    (row,) = passages(tmp_path, {"description": f"- > [Rose](ow://character/{ROSE}) kept the lamp there"})
    assert row["plain"] == "Rose kept the lamp there" and row["marks"][0]["start"] == 0


def test_an_untouched_examples_sentence_is_not_the_persons() -> None:
    report = bring(KANKA.read_bytes(), KANKA.name).report
    assert not {p["id"] for p in report["passages"]} & set(report["examples"])


def test_a_hidden_elements_sentence_is_never_shown(tmp_path: Path) -> None:
    text = f"[Rose](ow://character/{ROSE}) did it, and nobody knows."
    assert passages(tmp_path, {"description": text, "hidden": True}) == []


def test_a_picture_is_counted_once_and_only_from_the_web(tmp_path: Path) -> None:
    pic = "https://img.example/a.png"
    write_folder(
        tmp_path / "w",
        {"id": "w1", "name": "W"},
        {
            "character": [
                {"id": "a", "name": "A", "image_url": pic, "description": f"![x]({pic}) ![y](media/b.png)"},
                {"id": "b", "name": "B", "image_url": "media/c.png"},
            ]
        },
    )
    assert bring(world_file_bytes(tmp_path / "w")).report["pictures_linked"] == {
        "count": 1,
        "hosts": {"img.example": 1},
    }


def test_the_module_says_what_it_can_refuse() -> None:
    for reason in ("empty", "other_format", "notes", "document", "damaged", "refused", "too_large", "unknown"):
        assert f"- ``{reason}``" in (module.__doc__ or "")
