"""The Kanka door (onlyworlds.kanka) on a real Kanka JSON export.

``fixtures/kanka/quay-export-world_20261023_074706.zip`` is the file Kanka 3.15 gave on 2026-10-23
for a campaign made on a free account and typed in Kanka's own editor (read for keys,
tokens, mail and sessions, none found), its account identifiers scrubbed by script:
the username, the user id and the campaign id each a placeholder
of the same length, so the campaign id that keys the ids is 910001; every other byte as exported.
What was typed: two Characters (Ada Okafor, Ferry clerk; Mara Voss, Route planner), two Locations
(The quay; The ferry crossing, under The quay), one Organisation (The Ferry Guild), one Note (The
ledger of the first crossing), a two-way "friend" relationship Ada to Mara, and a post on Ada; the
relationship and the post were made twice by a script rerun. Kanka seeded four starter entries in
the new campaign, and they are in the file. Variants (a private entity, a hidden post) are the
same file with one key changed.

``fixtures/kanka/quay-export-world_20261024_180340.zip`` is the same campaign's second export
(Kanka 3.15, 2026-10-24), its account identifiers scrubbed the same way (the same placeholder
campaign id). It adds a private Character (Orla Pike) with a post not visible to all, a tag
(lamp-keeper) that she carries, and a ``gallery/`` of six uploads, one of them her portrait and five
named by no entity. What it lacks (a tag on a visible element, a private tag, an ``image_uuid`` that
names no upload) is planted in the first export.

``fixtures/kanka/quay-export-world_20261025_011029.zip`` is the third (Kanka 3.15, 2026-10-25),
scrubbed the same way. It adds a public Character (Perrin Shaw) with three posts, one at each
visibility Kanka's menu offers short of all: Only me (``visibility_id`` 4), Members of the campaign
(5) and Admins (2), each post's own text naming the visibility it was set to. The hidden post on a
visible element, planted in the first export, read on a real file.

``fixtures/kanka/kanka-4-made.zip`` is made, not exported: the first export with what a real Kanka 4.0
export (2026-11-27, not committed: it carries the account's ids) showed in two places, made by hand
by ``fixtures/kanka/make_kanka_4_made.py``. Mara Voss is dead by ``entity.status_id`` 3, and a family
(The Voss line) holds her under ``pivotMembers``; ``info.json`` names 4.0. The npm SDK holds its door
to the Python door's output on it, as on the three real ones.
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import uuid
import zipfile
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

import pytest
from conftest import MadeCheck

from onlyworlds import read_folder, write_folder
from onlyworlds.folder import FORMAT_VERSION
from onlyworlds.kanka import (
    KANKA_NAMESPACE,
    MADE_NAMES,
    PRODUCER_INPUT,
    ImportReport,
    Picture,
    Unresolved,
    Untagged,
    html_to_markdown,
    import_kanka,
    main,
)

ROOT = Path(__file__).resolve().parents[1]
LINT = ROOT / "codegen" / "schema-dist" / "walk" / "lint_folder.py"
EXPORT = Path(__file__).resolve().parent / "fixtures" / "kanka" / "quay-export-world_20261023_074706.zip"
SHA256 = "b900ea8161fd2a32b971a53f71f208734d33d39a6a8f75f7cf9eac8adf10e5e4"
CAMPAIGN = 910001  # the scrubbed campaign id (a real user's ids are keyed on their own)

# entity ids (the number in each filename)
ADA, MARA, QUAY, CROSSING, GUILD, LEDGER = 10074602, 10074603, 10074604, 10074605, 10074606, 10074607
YOU, ALLIED, KINGDOM, CAPITAL = 10074596, 10074597, 10074594, 10074595
TYPED = {
    "Ada Okafor": "character",
    "Mara Voss": "character",
    "The quay": "location",
    "The ferry crossing": "location",
    "The Ferry Guild": "institution",
    "The ledger of the first crossing": "narrative",
}
STARTER = ["[Allied Character Name]", "[Your Character Name]", "[Your Capital City]", "[Your Kingdom Name]"]
ADA_FILE, MARA_FILE = "characters/ada-okafor_10074602.json", "characters/mara-voss_10074603.json"
YOU_FILE = "characters/your-character-name_10074596.json"
QUAY_FILE, LEDGER_FILE = "locations/the-quay_10074604.json", "notes/the-ledger-of-the-first-crossing_10074607.json"

# the second export
EXPORT2 = EXPORT.parent / "quay-export-world_20261024_180340.zip"
SHA256_2 = "597a3b053d33d7c7db692527fa9a9b989b8240397ae0d899bed248e1a0798ae4"
ORLA, LAMP_KEEPER = 10080178, 10080176
PORTRAIT = "01a16f11-cf47-727c-bb5f-26753402b503"  # the one upload an entity names
TAG_ROW = 619734  # the tags row's id, what entityTags names

# the third export
EXPORT3 = EXPORT.parent / "quay-export-world_20261025_011029.zip"
SHA256_3 = "f80f00559fefe1abcd400510c2fc7623f585e1b5eef00103e1898df42d6e7574"
PERRIN = 10080339
PERRIN_POSTS = {
    1577355: ("A note, only me", 4, "Only me"),
    1577356: ("A note, members of the campaign", 5, "Members of the campaign"),
    1577357: ("A note, admins", 2, "Admins"),
}

# the fourth: the first export with Kanka 4.0's two changes made by hand (fixtures/kanka/make_kanka_4_made.py)
EXPORT4 = EXPORT.parent / "kanka-4-made.zip"
SHA256_4 = "6ede34b66f2b3114292cc3678c24f3186fcc66c82ebc339d9fd6649aaac2fb65"
VOSS_LINE = 10074650

# planted in the first export: a tag shaped like the second export's, and gallery uploads
KEEPER, KEEPER_ROW, KEEPER_FILE = 10074699, 346600, "tags/keeper_10074699.json"
UP1, UP2, UP3 = (f"00000000-0000-7000-8000-00000000000{n}" for n in (1, 2, 3))


def eid(entity_id: int) -> str:
    return str(uuid.uuid5(KANKA_NAMESPACE, f"kanka:{CAMPAIGN}:{entity_id}"))


def files() -> dict[str, bytes]:
    with zipfile.ZipFile(EXPORT) as zf:
        return {i.filename: zf.read(i) for i in zf.infolist()}


def variant(tmp: Path, change: Callable[[dict[str, Any]], None], path: str, name: str = "variant.zip") -> Path:
    """The real export with one file's JSON changed."""
    data = files()
    doc = json.loads(data[path])
    change(doc)
    data[path] = json.dumps(doc).encode()
    out = tmp / name
    with zipfile.ZipFile(out, "w") as zf:
        for rel, raw in data.items():
            zf.writestr(rel, raw)
    return out


def planted(
    tmp: Path,
    add: dict[str, Any] | None = None,
    change: dict[str, Callable[[dict[str, Any]], None]] | None = None,
    name: str = "planted.zip",
) -> Path:
    """The first export with files added (JSON, or bytes as they are) and files' JSON changed."""
    data = files()
    for path, fn in (change or {}).items():
        doc = json.loads(data[path])
        fn(doc)
        data[path] = json.dumps(doc).encode()
    for path, value in (add or {}).items():
        data[path] = value if isinstance(value, bytes) else json.dumps(value).encode()
    out = tmp / name
    with zipfile.ZipFile(out, "w") as zf:
        for rel, raw in data.items():
            zf.writestr(rel, raw)
    return out


def a_tag(is_private: int = 0) -> dict[str, Any]:
    """A tags row shaped like the second export's."""
    return {
        "id": KEEPER_ROW,
        "name": "keeper",
        "is_private": is_private,
        "colour": "",
        "icon": None,
        "is_auto_applied": False,
        "is_hidden": False,
        "entity": {"id": KEEPER, "entity_id": KEEPER_ROW, "parent_id": None, "name": "keeper", "type": "Role"},
    }


def tagged(*tag_ids: int) -> Callable[[dict[str, Any]], None]:
    def change(doc: dict[str, Any]) -> None:
        doc["entity"]["entityTags"] = [{"tag_id": t} for t in tag_ids]

    return change


def an_upload(uid: str, name: str) -> dict[str, Any]:
    """A gallery upload's JSON shaped like the second export's."""
    return {
        "id": uid,
        "campaign_id": CAMPAIGN,
        "name": name,
        "ext": "png",
        "size": 1,
        "visibility_id": 1,
        "metadata": {"width": 96, "height": 96},
    }


def run(tmp: Path, src: Path = EXPORT, name: str = "world", **kw: Any) -> tuple[Path, ImportReport]:
    out = tmp / name
    return out, import_kanka(src, out, **kw)


def bodies(out: Path) -> dict[str, dict[str, Any]]:
    return {e.id: e.body for e in read_folder(out).elements.values()}


def by_name(out: Path) -> dict[str, dict[str, Any]]:
    return {b["name"]: b for b in bodies(out).values() if b["type"] != "relation"}


def relations(out: Path) -> list[dict[str, Any]]:
    return sorted((b for b in bodies(out).values() if b["type"] == "relation"), key=lambda b: b["name"])


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# ---------------------------------------------------------------------------


def test_the_fixture_is_the_real_file() -> None:
    assert hashlib.sha256(EXPORT.read_bytes()).hexdigest() == SHA256


def test_namespace_is_pinned() -> None:
    """Changing it would give every element of every re-imported campaign a new id."""
    assert str(KANKA_NAMESPACE) == str(uuid.uuid5(uuid.NAMESPACE_URL, "https://onlyworlds.com/ns/kanka"))
    assert PRODUCER_INPUT == "kanka-export"


#: The door's tables and wording: the same bytes as the npm SDK's ``src/convert/kanka.json``, its test this hash too.
DATA_SHA256 = "ac453c68f54e0d96217e08763169fee7bf53ced6b43f7b24f7054d67f3a8880e"


def test_the_data_file_is_the_bytes_the_npm_sdk_reads() -> None:
    data = ROOT / "src" / "onlyworlds" / "convert" / "kanka.json"
    assert hashlib.sha256(data.read_bytes()).hexdigest() == DATA_SHA256
    assert json.loads(data.read_bytes())["producer_input"] == PRODUCER_INPUT


def test_what_was_typed_is_what_comes_out(tmp_path: Path) -> None:
    """Six typed entities and Kanka's four starters, each its module's type; one Relation a pair;
    the two starters' hidden personality traits in two hidden Narratives."""
    out, report = run(tmp_path)
    assert report.counts == {"character": 4, "institution": 1, "location": 4, "narrative": 3, "relation": 2}
    els = by_name(out)
    for name, etype in TYPED.items():
        assert els[name]["type"] == etype, name
    shown = [n for n, b in els.items() if not b.get("hidden")]
    assert sorted(n for n in shown if n not in TYPED) == sorted(STARTER)
    assert sorted(n for n, b in els.items() if b.get("hidden")) == [
        "[Allied Character Name]: hidden details",
        "[Your Character Name]: hidden details",
    ]
    assert {(m.folder, m.type, m.entities, m.status) for m in report.modules} == {
        ("characters", "character", 4, "proven"),
        ("locations", "location", 4, "proven"),
        ("notes", "narrative", 1, "proven"),
        ("organisations", "institution", 1, "proven"),
    }
    ada = els["Ada Okafor"]
    assert ada["id"] == eid(ADA)
    assert ada["supertype"] == "Ferry clerk"
    assert ada["x_kanka_title"] == "Keeper of the quay ledger"  # Character has no title field
    assert (ada["x_kanka_id"], ada["x_kanka_entity_id"], ada["x_kanka_module"]) == (2607496, ADA, "characters")
    assert els["The Ferry Guild"]["supertype"] == "Guild"
    ledger = els["The ledger of the first crossing"]
    assert ledger["story"] == "The first entry reads: one crossing, eleven passengers, no losses."
    assert "description" not in ledger


def test_the_parent_resolves_through_the_entity_id(tmp_path: Path) -> None:
    """The ferry crossing's parent_id is The quay's entity id (10074604), not its row id (2270244)."""
    out, _ = run(tmp_path)
    els = by_name(out)
    crossing = els["The ferry crossing"]
    assert crossing["parent_location"] == eid(QUAY) == els["The quay"]["id"]
    assert crossing["x_kanka_parent"] == eid(QUAY)
    assert "parent_location" not in els["The quay"]


def test_a_two_way_relationship_is_one_relation(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    friends = [r for r in relations(out) if r["name"] == "friend"]
    assert len(friends) == 1
    (rel,) = friends
    assert rel["actor"] == eid(ADA) and rel["characters"] == [eid(MARA)]
    assert rel["x_kanka_source"] == eid(ADA) and rel["x_kanka_target"] == eid(MARA)
    assert rel["x_kanka_two_way"] is True and rel["x_kanka_id"] == 1158037
    assert "x_kanka_mirror" not in rel  # the two sides say the same
    assert rel["id"] == str(uuid.uuid5(KANKA_NAMESPACE, f"kanka:{CAMPAIGN}:relation:1158037"))
    assert report.relations == {"friend": 1, "[Friend/Mentor/Rival]": 1}
    starter = next(r for r in relations(out) if r["name"] == "[Friend/Mentor/Rival]")
    assert "x_kanka_two_way" not in starter and starter["x_kanka_attitude"] == 0


def test_exact_duplicates_fold_and_are_reported(tmp_path: Path) -> None:
    out, report = run(tmp_path)
    ada = by_name(out)["Ada Okafor"]
    assert ada["description"].count("## The night of the long crossing") == 1
    assert ada["description"].count("lamplight") == 1
    folded = {(f.element, f.what, f.name, f.copies) for f in report.folded}
    assert folded == {
        ("Ada Okafor", "post", "The night of the long crossing", 2),
        ("Ada Okafor", "relationship", "friend", 2),
        ("[Allied Character Name]", "trait", "Trait 2", 2),  # Kanka's own starter carries it twice
        ("[Your Character Name]", "trait", "Trait 2", 2),
    }
    text = report.render()
    assert "2 identical posts 'The night of the long crossing', kept once" in text
    assert "2 identical relationships 'friend', kept once" in text


def test_a_near_duplicate_is_kept(tmp_path: Path) -> None:
    def change(doc: dict[str, Any]) -> None:
        doc["entity"]["posts"][1]["entry"] = "<p>The rope held.</p>"
        doc["entity"]["relationships"][1]["relation"] = "old friend"

    out, report = run(tmp_path, variant(tmp_path, change, ADA_FILE))
    ada = by_name(out)["Ada Okafor"]
    assert ada["description"].count("## The night of the long crossing") == 2
    assert {r["name"] for r in relations(out)} == {"friend", "old friend", "[Friend/Mentor/Rival]"}
    old = next(r for r in relations(out) if r["name"] == "old friend")
    assert old["x_kanka_mirror"] == {"relation": "friend"}  # Mara's side still says friend
    assert not any(f.element == "Ada Okafor" for f in report.folded)


def test_a_time_with_no_offset_is_read_as_utc(tmp_path: Path) -> None:
    """A campaign's created_at with no offset beside entities' with one (or the other way) compares, read as UTC."""

    def naive(doc: dict[str, Any], holder: str | None = None) -> None:
        row = doc[holder] if holder else doc
        assert row["created_at"].endswith(".000000Z"), row["created_at"]
        row["created_at"] = row["created_at"][: -len(".000000Z")]

    campaign = variant(tmp_path, naive, "campaign.json", "naive-campaign.zip")
    _, report = run(tmp_path, campaign, "naive-campaign")
    assert sorted(report.possibly_starter) == sorted(STARTER)
    you = "characters/your-character-name_10074596.json"
    entity = variant(tmp_path, lambda d: naive(d, "entity"), you, "naive-entity.zip")
    _, report = run(tmp_path, entity, "naive-entity")
    assert sorted(report.possibly_starter) == sorted(STARTER)


def test_starter_entries_are_imported_and_named(tmp_path: Path) -> None:
    """Nothing in the data marks them, so they travel; the report names them as possible starters."""
    out, report = run(tmp_path)
    assert sorted(report.possibly_starter) == sorted(STARTER)
    assert all(name in by_name(out) for name in STARTER)
    assert "Possibly Kanka's starter content" in report.render()
    allied = by_name(out)["[Allied Character Name]"]
    assert allied["location"] == eid(CAPITAL)  # entityLocations names the Location's row id, 2270241
    you = f"[\\[Your Character Name\\]](ow://character/{eid(YOU)})"
    assert f"helps or travels with {you}." in allied["description"]  # [entity:10074596]
    assert allied["x_kanka_mentions"] == [eid(YOU)]
    assert "1. [Skill 1: Combat/Magic/Healing/Crafting]" in allied["description"]  # the post's list
    assert (
        allied["physicality"]
        == "Build: [Lean/Average/Muscular]\nNotable features: [Scares, tattoos, distinctive clothing]"
    )
    kingdom = by_name(out)["[Your Kingdom Name]"]
    assert kingdom["x_kanka_capital"] == "[Your Capital City]" and kingdom["x_kanka_mentions"] == [eid(CAPITAL)]
    assert kingdom["x_kanka_population"] == "~50'000"


def test_a_second_location_is_kept_beside_the_single_link(tmp_path: Path) -> None:
    """A Character's `location` takes one place; a second in entityLocations is kept, never dropped."""

    def change(doc: dict[str, Any]) -> None:
        doc["entity"]["entityLocations"].append({"location_id": 2270244})  # The quay's row id

    src = variant(tmp_path, change, "characters/allied-character-name_10074597.json")
    out, report = run(tmp_path, src)
    allied = by_name(out)["[Allied Character Name]"]
    assert allied["location"] == eid(CAPITAL)
    assert allied["x_kanka_locations"] == [eid(CAPITAL), eid(10074604)]
    assert "location links one; every place kept" in report.render()


def test_personality_not_visible_to_players_is_hidden_not_dropped(tmp_path: Path) -> None:
    """The starters' is_personality_visible is false: their personality traits go to a hidden Narrative."""
    out, report = run(tmp_path)
    els = by_name(out)
    you = els["[Your Character Name]"]
    assert "mentality" not in you and "hidden" not in you
    details = els["[Your Character Name]: hidden details"]
    assert details["hidden"] is True and details["type"] == "narrative"
    assert (
        details["story"]
        == "## Personality\n\nTrait 1: [Brave/Cautious/Ambitious]\nTrait 2: [Loyal/Independant/Cunning]"
    )
    assert details["characters"] == [eid(YOU)] and details["x_kanka_parent"] == eid(YOU)
    assert details["id"] == str(uuid.uuid5(KANKA_NAMESPACE, f"kanka:{CAMPAIGN}:hidden:{YOU}"))
    assert (report.hidden.personality, report.hidden.details) == (4, 2)  # Trait 2 folded on each first
    assert "2 hidden-details Narratives holding 4 personality traits" in report.render()
    assert "mentality" not in els["Ada Okafor"]  # Ada has no traits; her personality is visible


def test_a_private_entity_is_hidden_not_dropped(tmp_path: Path) -> None:
    def change(doc: dict[str, Any]) -> None:
        doc["entity"]["is_private"] = True

    out, report = run(tmp_path, variant(tmp_path, change, MARA_FILE))
    mara = by_name(out)["Mara Voss"]
    assert mara["hidden"] is True and mara["id"] == eid(MARA)
    assert mara["description"].startswith("Mara plans the ferry routes")  # whole, not cut
    assert "hidden" not in by_name(out)["Ada Okafor"]
    friend = next(r for r in relations(out) if r["name"] == "friend")
    assert friend["hidden"] is True  # it touches a hidden entity
    assert (report.hidden.entities, report.hidden.relationships) == (1, 1)
    assert report.counts["relation"] == 2 and report.unresolved == []
    assert "1 private entity (is_private)" in report.render()


def test_a_private_post_is_its_own_hidden_narrative(tmp_path: Path) -> None:
    def change(doc: dict[str, Any]) -> None:
        for post in doc["entity"]["posts"]:
            post["visibility_id"] = 2
        for rel in doc["entity"]["relationships"]:
            rel["visibility_id"] = 2

    out, report = run(tmp_path, variant(tmp_path, change, ADA_FILE))
    els = by_name(out)
    ada = els["Ada Okafor"]
    assert "hidden" not in ada and "lamplight" not in ada["description"]  # the visible text only
    assert ada["description"].startswith("Ada keeps the quay ledger")
    post = els["The night of the long crossing"]
    assert post["hidden"] is True and post["type"] == "narrative"
    assert post["story"] == "The rope held, the ledger got wet, and Ada wrote it all down by lamplight anyway."
    assert post["characters"] == [eid(ADA)] and post["x_kanka_parent"] == eid(ADA)
    assert (post["x_kanka_id"], post["x_kanka_visibility_id"]) == (1575114, 2)
    assert post["id"] == str(uuid.uuid5(KANKA_NAMESPACE, f"kanka:{CAMPAIGN}:post:1575114"))
    friend = next(r for r in relations(out) if r["name"] == "friend")
    assert friend["hidden"] is True and friend["x_kanka_mirror"] == {"visibility_id": 1}  # Mara's side
    assert (report.hidden.posts, report.hidden.relationships) == (1, 1)  # each folded first
    assert "1 post not visible to all, its own Narrative (visibility_id)" in report.render()


def test_what_has_no_name_is_named_and_counted(tmp_path: Path, made_in: MadeCheck) -> None:
    """Ada with no name, her posts hidden and nameless, her relationships with no text."""

    def change(doc: dict[str, Any]) -> None:
        doc["name"] = doc["entity"]["name"] = ""
        for post in doc["entity"]["posts"]:
            post.update(name="", visibility_id=2)
        for rel in doc["entity"]["relationships"]:
            rel["relation"] = ""

    out, report = run(tmp_path, variant(tmp_path, change, ADA_FILE))
    named = made_in(MADE_NAMES, report.made_names, out)
    assert named["untitled-entity"] == 1 and bodies(out)[eid(ADA)]["name"] == f"Untitled ({ADA})"
    assert named["untitled-post"] == 1  # her two posts, now alike, fold into one
    assert named["untitled-relationship"] == report.relations["Relationship"] >= 1
    assert named["hidden-details"] == 2  # the two starter characters', as on the real file
    assert "  - untitled-entity, any type 'Untitled (<entity id>)': 1 (ours: the export gives it no name)" in (
        report.render()
    )


def test_folder_lint_passes_with_the_hidden_mark(tmp_path: Path) -> None:
    """The dist's lint on the output: no problem at all, the ``hidden`` mark included (a folder key
    since schema-dist serial 53), and its count line the output's count."""
    pytest.importorskip("yaml", reason="the dist's lint decodes the schema YAML")

    def private(doc: dict[str, Any]) -> None:
        doc["entity"]["is_private"] = True

    for name, src in (("real", EXPORT), ("private", variant(tmp_path, private, MARA_FILE))):
        out, report = run(tmp_path, src, name=name)
        r = subprocess.run([sys.executable, str(LINT), str(out)], capture_output=True, text=True)
        lines = r.stdout.strip().splitlines()
        assert str(report.total) in lines[-1]
        problems = [line for line in lines[:-1] if not line.startswith("walk note:")]
        hidden = sum(1 for b in bodies(out).values() if b.get("hidden") is True)
        assert hidden, r.stdout
        assert problems == [], r.stdout + r.stderr
        assert r.returncode == 0, r.stdout + r.stderr
    # with nothing hidden, the lint is green outright
    data = files()
    for rel in ("characters/your-character-name_10074596.json", "characters/allied-character-name_10074597.json"):
        doc = json.loads(data[rel])
        doc["is_personality_visible"] = True
        data[rel] = json.dumps(doc).encode()
    shown = tmp_path / "shown.zip"
    with zipfile.ZipFile(shown, "w") as zf:
        for rel, raw in data.items():
            zf.writestr(rel, raw)
    out, report = run(tmp_path, shown, name="shown")
    assert not any(b.get("hidden") for b in bodies(out).values())
    r = subprocess.run([sys.executable, str(LINT), str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"checked {report.total} element files" in r.stdout


def test_deterministic(tmp_path: Path) -> None:
    """The same zip twice gives byte-equal folders; the unzipped directory gives the same one."""
    run(tmp_path, name="one")
    run(tmp_path, name="two")
    unzipped = tmp_path / "unzipped"
    for rel, raw in files().items():
        (unzipped / rel).parent.mkdir(parents=True, exist_ok=True)
        (unzipped / rel).write_bytes(raw)
    run(tmp_path, unzipped, name="three")
    assert tree(tmp_path / "one") == tree(tmp_path / "two") == tree(tmp_path / "three")


def test_ids_do_not_move_with_the_supertype(tmp_path: Path) -> None:
    """No tool name in a supertype (as ruled): the real export's ids are those
    0.41.0 gave (the sha256 of the sorted ids, one a line; 0.41.0 run on the scrubbed file, whose
    campaign id moved the ids from those it gave on the unscrubbed one)."""
    out, _ = run(tmp_path)
    ids = sorted(bodies(out))
    assert len(ids) == 14
    assert hashlib.sha256("\n".join(ids).encode()).hexdigest() == (
        "18a80950ae202537f882f17ed9d793e17d0dcb837f834bdd13b9b63714828530"
    )


def test_a_module_with_no_type_is_an_article_narrative(tmp_path: Path) -> None:
    """No module of the real export lacks a type: a planted timelines/ file, the note's own shape."""
    data = files()
    doc = json.loads(data["notes/the-ledger-of-the-first-crossing_10074607.json"])
    doc["id"], doc["name"] = 346499, "The crossing timeline"
    doc["entity"].update(id=10074699, entity_id=346499, name="The crossing timeline")
    data["timelines/the-crossing-timeline_10074699.json"] = json.dumps(doc).encode()
    src = tmp_path / "planted.zip"
    with zipfile.ZipFile(src, "w") as zf:
        for rel, raw in data.items():
            zf.writestr(rel, raw)
    out, report = run(tmp_path, src)
    timeline = by_name(out)["The crossing timeline"]
    assert timeline["type"] == "narrative"
    assert (timeline["supertype"], timeline["subtype"]) == ("Article", "timelines")  # what it is, never kanka
    assert timeline["x_kanka_type"] == "Ledger"  # the module's own type word, kept
    assert "supertype Article, subtype 'timelines'" in report.render()


def test_round_trip_is_byte_equal(tmp_path: Path) -> None:
    out, _ = run(tmp_path)
    folder = read_folder(out)
    assert not folder.skipped and folder.world is not None
    by_type: dict[str, list[dict[str, Any]]] = {}
    for el in folder.elements.values():
        by_type.setdefault(el.type, []).append(el.body)
    again = tmp_path / "again"
    write_folder(again, folder.world, by_type)
    assert tree(again) == tree(out)


def test_plan_writes_nothing(tmp_path: Path) -> None:
    out = tmp_path / "planned"
    report = import_kanka(EXPORT, out, plan_only=True)
    assert not out.exists() and report.out is None
    assert report.total == 14
    assert "Plan only: nothing written." in report.render()


def test_world_json(tmp_path: Path) -> None:
    out, _ = run(tmp_path)
    world = json.loads((out / "world.json").read_text(encoding="utf-8"))
    assert world["id"] == str(uuid.uuid5(KANKA_NAMESPACE, f"kanka:{CAMPAIGN}"))
    assert world["name"] == "crew-export-user's world"  # the scrubbed username's
    assert world["producer"]["tool"] == "onlyworlds" and world["producer"]["input"] == "kanka-export"
    assert world["format_version"] == FORMAT_VERSION
    assert "description" not in world  # the campaign has no entry


def test_the_report_names_every_key_not_placed(tmp_path: Path) -> None:
    _, report = run(tmp_path)
    unplaced = {(u.element, u.key): u.kept_as for u in report.unplaced}
    assert unplaced[("Ada Okafor", "title")] == "x_kanka_title"
    assert unplaced[("Ada Okafor", "status_id")] == "x_kanka_status_id"
    assert unplaced[("[Your Kingdom Name]", "Capital")] == "x_kanka_capital"
    assert report.unresolved == []
    assert any(n.startswith("Kanka 3.15, export version 3.15") for n in report.notes)


def test_an_attribute_named_like_a_field_fills_it(tmp_path: Path) -> None:
    def change(doc: dict[str, Any]) -> None:
        doc["entity"]["entityAttributes"] = [
            {"id": 1, "name": "Architecture", "value": "Stone and slate", "is_private": False, "is_hidden": False},
            {"id": 2, "name": "Elevation", "value": "high", "is_private": False, "is_hidden": False},
            {"id": 3, "name": "Founding date", "value": "-40", "is_private": False, "is_hidden": False},
            {"id": 4, "name": "Rival", "value": "[entity:10074594]", "is_private": False, "is_hidden": False},
            {"id": 5, "name": "Secret", "value": "a tunnel", "is_private": True, "is_hidden": False},
        ]

    out, report = run(tmp_path, variant(tmp_path, change, "locations/the-quay_10074604.json"))
    quay = by_name(out)["The quay"]
    assert quay["architecture"] == "Stone and slate" and quay["founding_date"] == -40
    assert quay["rival"] == eid(KINGDOM) and "x_kanka_mentions" not in quay
    assert quay["x_kanka_elevation"] == "high" and "elevation" not in quay
    assert "x_kanka_secret" not in quay and "a tunnel" not in json.dumps(quay)
    details = by_name(out)["The quay: hidden details"]
    assert details["hidden"] is True and details["locations"] == [eid(QUAY)]
    assert details["story"] == "## Attributes\n\nSecret: a tunnel"
    assert (report.hidden.attributes, report.hidden.details) == (1, 3)


def test_html_to_markdown() -> None:
    html = (
        "<h2>Head</h2><p>One <strong>bold</strong> and <em>soft</em> &amp; <a href='https://x.y'>a link</a>"
        "<br>next line</p><ul><li>a</li><li>b<ul><li>c</li></ul></li></ul><ol start='3'><li>three</li></ol>"
        "<blockquote><p>said</p></blockquote><hr><p><s>gone</s> <code>x = 1</code></p>"
        "<table><tr><th>k</th><th>v</th></tr><tr><td>a|b</td><td>2</td></tr></table>"
    )
    assert html_to_markdown(html) == (
        "## Head\n\nOne **bold** and *soft* & [a link](https://x.y)\nnext line\n\n- a\n- b\n  - c\n\n3. three"
        "\n\n> said\n\n---\n\n~~gone~~ `x = 1`\n\n| k | v |\n| --- | --- |\n| a\\|b | 2 |"
    )
    assert html_to_markdown(None) == "" and html_to_markdown("plain text") == "plain text"


def test_not_a_kanka_export(tmp_path: Path) -> None:
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("notes.md", "# hello")
    with pytest.raises(ValueError, match=r"campaign\.json"):
        import_kanka(bad, tmp_path / "x")


# --- the second export: a private Character, a tag, a gallery ----------------


def test_the_second_fixture_is_the_real_file() -> None:
    assert hashlib.sha256(EXPORT2.read_bytes()).hexdigest() == SHA256_2


def test_second_export_the_private_character_comes_in_hidden_whole(tmp_path: Path) -> None:
    out, report = run(tmp_path, EXPORT2)
    assert report.counts == {"character": 5, "institution": 1, "location": 4, "narrative": 4, "relation": 2}
    orla = by_name(out)["Orla Pike"]
    assert orla["hidden"] is True and orla["id"] == eid(ORLA)
    assert orla["description"].startswith("Orla lights the lamp")
    assert "## The late tally" in orla["description"]  # her post travels inside her hidden element
    assert orla["x_kanka_posts_meta"] == [{"name": "The late tally", "visibility_id": 4}]
    assert report.hidden.entities == 1 and report.unresolved == []


def test_second_export_the_gallery_is_an_image_store(tmp_path: Path) -> None:
    """Her portrait is followed by its uuid; the five unused uploads give no note, and nothing is copied."""
    out, report = run(tmp_path, EXPORT2)
    orla = by_name(out)["Orla Pike"]
    assert orla["x_kanka_image"] == {"uuid": PORTRAIT, "name": "lamp", "ext": "png"}
    assert "image_url" not in orla
    assert not any(b.get("x_kanka_image") for n, b in by_name(out).items() if n != "Orla Pike")
    assert not any("gallery/" in n for n in report.notes)
    assert (report.uploads, report.uploads_named) == (6, 1)
    assert report.pictures == [Picture("Orla Pike", PORTRAIT, f"gallery/{PORTRAIT}.png", "lamp.png")]
    assert not any(u.key == "image_uuid" for u in report.unplaced)
    assert not [p for p in out.rglob("*") if p.suffix.lower() == ".png"]
    text = report.render()
    assert "gallery/: 6 uploads read as Kanka's image store; 1 named by an entity." in text
    assert f"  - 'Orla Pike': gallery/{PORTRAIT}.png (lamp.png)" in text


def test_second_export_a_visible_tag_does_not_link_its_hidden_carrier(tmp_path: Path) -> None:
    out, report = run(tmp_path, EXPORT2)
    els = by_name(out)
    tag = els["lamp-keeper"]
    assert "hidden" not in tag and tag["id"] == eid(LAMP_KEEPER)
    assert (tag["supertype"], tag["subtype"]) == ("Article", "tags")
    assert eid(ORLA) not in json.dumps(tag)  # no link from the visible tag to the hidden Character
    assert els["Orla Pike"]["x_kanka_entity_tags"] == [{"tag_id": TAG_ROW}]
    assert [(u.tag, u.element) for u in report.untagged] == [("lamp-keeper", "Orla Pike")]
    assert "'lamp-keeper' on 'Orla Pike': the element is hidden and the tag is not" in report.render()


def test_second_export_deterministic_and_lint_clean(tmp_path: Path) -> None:
    run(tmp_path, EXPORT2, name="one")
    run(tmp_path, EXPORT2, name="two")
    assert tree(tmp_path / "one") == tree(tmp_path / "two")
    pytest.importorskip("yaml", reason="the dist's lint decodes the schema YAML")
    r = subprocess.run([sys.executable, str(LINT), str(tmp_path / "one")], capture_output=True, text=True)
    problems = [line for line in r.stdout.strip().splitlines()[:-1] if not line.startswith("walk note:")]
    assert problems == [] and r.returncode == 0, r.stdout + r.stderr


# --- the third export: posts at each visibility on a public Character ----------


def test_the_third_fixture_is_the_real_file() -> None:
    assert hashlib.sha256(EXPORT3.read_bytes()).hexdigest() == SHA256_3


def test_third_export_each_post_not_visible_to_all_is_its_own_hidden_narrative(tmp_path: Path) -> None:
    out, report = run(tmp_path, EXPORT3)
    assert report.counts == {"character": 6, "institution": 1, "location": 4, "narrative": 7, "relation": 2}
    els = by_name(out)
    perrin = els["Perrin Shaw"]
    assert "hidden" not in perrin and perrin["id"] == eid(PERRIN) and perrin["supertype"] == "Dockhand"
    assert perrin["description"].startswith("Perrin tends the rope")
    assert "visible to" not in json.dumps(perrin)  # no post's text reaches the visible element
    for pid, (name, vis, words) in PERRIN_POSTS.items():
        post = els[name]
        assert post["hidden"] is True and post["type"] == "narrative"
        assert post["story"] == f"A note on the rope, visible to: {words}."
        assert post["characters"] == [eid(PERRIN)] and post["x_kanka_parent"] == eid(PERRIN)
        assert (post["x_kanka_id"], post["x_kanka_visibility_id"]) == (pid, vis)
        assert post["id"] == str(uuid.uuid5(KANKA_NAMESPACE, f"kanka:{CAMPAIGN}:post:{pid}"))
    assert report.hidden.posts == 3 and report.hidden.entities == 1 and report.unresolved == []
    assert "3 posts not visible to all, each its own Narrative (visibility_id)" in report.render()


def test_third_export_deterministic_and_lint_clean(tmp_path: Path) -> None:
    run(tmp_path, EXPORT3, name="one")
    run(tmp_path, EXPORT3, name="two")
    assert tree(tmp_path / "one") == tree(tmp_path / "two")
    pytest.importorskip("yaml", reason="the dist's lint decodes the schema YAML")
    r = subprocess.run([sys.executable, str(LINT), str(tmp_path / "one")], capture_output=True, text=True)
    problems = [line for line in r.stdout.strip().splitlines()[:-1] if not line.startswith("walk note:")]
    assert problems == [] and r.returncode == 0, r.stdout + r.stderr


# --- the fourth: Kanka 4.0's shapes, made from the first ---------------------------


def test_the_fourth_fixture_is_the_made_file() -> None:
    assert hashlib.sha256(EXPORT4.read_bytes()).hexdigest() == SHA256_4


def test_kanka_4_a_dead_status_marks_the_character_deceased(tmp_path: Path) -> None:
    """status_id 3, the shared `dead` row, is what is_dead was; 1 (alive) and none mark nothing."""
    out, _ = run(tmp_path, EXPORT4)
    people = by_name(out)
    assert people["Mara Voss"]["physicality"] == "[Deceased]"
    assert people["Mara Voss"]["x_kanka_status_id"] == 3
    assert "physicality" not in people["Ada Okafor"] and people["Ada Okafor"]["x_kanka_status_id"] == 1
    out1, _ = run(tmp_path, EXPORT, name="first")
    assert "physicality" not in by_name(out1)["Mara Voss"]


def test_kanka_4_a_status_that_is_not_the_shared_dead_marks_nothing(tmp_path: Path) -> None:
    """A campaign's own status, or a 3 that is not a whole number, is kept and read as nothing more."""
    for value in (2, 4, 3.0, True, None, "x"):

        def change(doc: dict[str, Any], v: Any = value) -> None:
            doc["entity"]["status_id"] = v

        src = variant(tmp_path, change, MARA_FILE, name=f"status-{value!r}.zip")
        out, _ = run(tmp_path, src, name=f"status-{value!r}")
        assert "physicality" not in by_name(out)["Mara Voss"], value
    src = variant(tmp_path, lambda doc: doc["entity"].update(status_id="3"), MARA_FILE, name="status-digits.zip")
    out, _ = run(tmp_path, src, name="status-digits")
    assert by_name(out)["Mara Voss"]["physicality"] == "[Deceased]"  # an id written as digits, as every id here


def test_kanka_4_a_familys_pivot_members_are_kept_with_their_reason(tmp_path: Path) -> None:
    out, report = run(tmp_path, EXPORT4)
    line = by_name(out)["The Voss line"]
    assert line["id"] == eid(VOSS_LINE) and line["type"] == "family"
    assert line["x_kanka_pivot_members"] == [{"character_id": 2607497, "family_id": 2607510}]
    text = report.render()
    assert "'The Voss line' / 'pivotMembers': who belongs, as Kanka 4.0 writes it" in text
    assert "families/ (1): family; read on a real export" in text
    assert "proven on" not in text  # 4.0 is a version this door was proven on


def test_pivot_members_on_any_module_are_kept_never_dropped(tmp_path: Path) -> None:
    """The organisation's members feed its links; a pivotMembers beside them is kept all the same."""

    def change(doc: dict[str, Any]) -> None:
        doc["pivotMembers"] = [{"character_id": 2607497, "organisation_id": 1}]

    src = variant(tmp_path, change, "organisations/the-ferry-guild_10074606.json")
    out, _ = run(tmp_path, src)
    assert by_name(out)["The Ferry Guild"]["x_kanka_pivot_members"] == [{"character_id": 2607497, "organisation_id": 1}]


def test_an_export_version_not_proven_names_both_that_were(tmp_path: Path) -> None:
    def change(doc: dict[str, Any]) -> None:
        doc["export_version"] = "4.1"

    src = variant(tmp_path, change, "info.json")
    _, report = run(tmp_path, src)
    assert "(this door was proven on 3.15 and 4.0)" in report.render()


def test_fourth_export_deterministic_and_lint_clean(tmp_path: Path) -> None:
    run(tmp_path, EXPORT4, name="one")
    run(tmp_path, EXPORT4, name="two")
    assert tree(tmp_path / "one") == tree(tmp_path / "two")
    pytest.importorskip("yaml", reason="the dist's lint decodes the schema YAML")
    r = subprocess.run([sys.executable, str(LINT), str(tmp_path / "one")], capture_output=True, text=True)
    problems = [line for line in r.stdout.strip().splitlines()[:-1] if not line.startswith("walk note:")]
    assert problems == [] and r.returncode == 0, r.stdout + r.stderr


# --- the gallery, planted ------------------------------------------------------


def test_only_the_upload_an_entity_names_is_followed(tmp_path: Path) -> None:
    """Three uploads, one named: one report line for the store, no note per file."""
    uploads: dict[str, Any] = {}
    for uid, name in ((UP1, "harbour"), (UP2, "portrait"), (UP3, "harbour")):
        uploads[f"gallery/{uid}.json"] = an_upload(uid, name)
        uploads[f"gallery/{uid}.png"] = b"\x89PNG\r\n\x1a\n"

    def portrait(doc: dict[str, Any]) -> None:
        doc["entity"]["image_uuid"] = UP2

    src = planted(tmp_path, uploads, {ADA_FILE: portrait})
    out, report = run(tmp_path, src)
    els = by_name(out)
    assert els["Ada Okafor"]["x_kanka_image"] == {"uuid": UP2, "name": "portrait", "ext": "png"}
    assert "image_url" not in els["Ada Okafor"] and "x_kanka_image" not in els["Mara Voss"]
    assert report.counts["character"] == 4 and not any("gallery/" in n for n in report.notes)
    assert (report.uploads, report.uploads_named) == (3, 1)
    assert report.pictures == [Picture("Ada Okafor", UP2, f"gallery/{UP2}.png", "portrait.png")]
    assert "gallery/: 3 uploads read as Kanka's image store; 1 named by an entity." in report.render()
    assert not [p for p in out.rglob("*") if p.suffix.lower() == ".png"]
    run(tmp_path, src, name="again")
    assert tree(out) == tree(tmp_path / "again")


def test_an_image_uuid_that_names_no_upload_keeps_the_uuid_alone(tmp_path: Path) -> None:
    def portrait(doc: dict[str, Any]) -> None:
        doc["entity"]["image_uuid"] = UP3

    src = planted(tmp_path, {f"gallery/{UP1}.json": an_upload(UP1, "harbour")}, {ADA_FILE: portrait})
    out, report = run(tmp_path, src)
    ada = by_name(out)["Ada Okafor"]
    assert ada["x_kanka_image"] == {"uuid": UP3} and "image_url" not in ada
    assert report.pictures == [Picture("Ada Okafor", UP3, None, None)]
    assert (report.uploads, report.uploads_named) == (1, 0)
    assert f"  - 'Ada Okafor': upload {UP3} is not visible to all; the uuid kept alone" not in report.render()
    assert f"  - 'Ada Okafor': upload {UP3} is not in gallery/; the uuid kept alone" in report.render()


def test_an_upload_not_visible_to_all_keeps_its_name_off_a_visible_element(tmp_path: Path) -> None:
    """An upload at visibility 4 (only me) named by a visible Character: the uuid alone, no name or ext."""
    up = an_upload(UP2, "secret-portrait")
    up["visibility_id"] = 4

    def portrait(doc: dict[str, Any]) -> None:
        doc["entity"]["image_uuid"] = UP2

    src = planted(
        tmp_path, {f"gallery/{UP2}.json": up, f"gallery/{UP2}.png": b"\x89PNG\r\n\x1a\n"}, {ADA_FILE: portrait}
    )
    out, report = run(tmp_path, src)
    ada = by_name(out)["Ada Okafor"]
    assert "hidden" not in ada and ada["x_kanka_image"] == {"uuid": UP2}
    assert "secret-portrait" not in json.dumps(ada)
    assert report.pictures == [Picture("Ada Okafor", UP2, None, None, private=True)]
    assert (report.uploads, report.uploads_named) == (1, 1)
    assert "is not visible to all; its name and file stay out of this visible element" in report.render()
    assert not [
        p for p in out.rglob("*") if p.is_file() and "secret-portrait" in p.read_text(encoding="utf-8", errors="ignore")
    ]


# --- tags, planted -------------------------------------------------------------


def test_a_visible_tag_links_its_visible_carriers_only(tmp_path: Path) -> None:
    """Characters in entity id order (Your Character Name before Ada, though Ada's file sorts first),
    a Location in locations; the hidden Mara, the Narrative ledger and a tag id with no row are named."""

    def private(doc: dict[str, Any]) -> None:
        doc["entity"]["is_private"] = True
        tagged(KEEPER_ROW)(doc)

    change = {
        ADA_FILE: tagged(KEEPER_ROW, 999),
        YOU_FILE: tagged(KEEPER_ROW),
        MARA_FILE: private,
        QUAY_FILE: tagged(KEEPER_ROW),
        LEDGER_FILE: tagged(KEEPER_ROW),
    }
    src = planted(tmp_path, {KEEPER_FILE: a_tag()}, change)
    out, report = run(tmp_path, src)
    els = by_name(out)
    tag = els["keeper"]
    assert "hidden" not in tag and tag["id"] == eid(KEEPER)
    assert tag["characters"] == [eid(YOU), eid(ADA)]
    assert tag["locations"] == [eid(QUAY)]
    assert eid(MARA) not in json.dumps(tag)
    assert els["Mara Voss"]["hidden"] is True
    assert els["Mara Voss"]["x_kanka_entity_tags"] == [{"tag_id": KEEPER_ROW}]
    assert els["Ada Okafor"]["x_kanka_entity_tags"] == [{"tag_id": KEEPER_ROW}, {"tag_id": 999}]
    assert report.untagged == [
        Untagged(
            "keeper", "Mara Voss", "the element is hidden and the tag is not; the element keeps x_kanka_entity_tags"
        ),
        Untagged(
            "keeper",
            "The ledger of the first crossing",
            "Narrative has no field for a narrative; the element keeps x_kanka_entity_tags",
        ),
    ]
    assert Unresolved("Ada Okafor", "entityTags", "999", "no tags row") in report.unresolved
    assert "Tags not linked to an element that carries them (2):" in report.render()
    run(tmp_path, src, name="again")
    assert tree(out) == tree(tmp_path / "again")


def test_a_private_tag_is_hidden_whole_and_links_hidden_carriers(tmp_path: Path) -> None:
    def private(doc: dict[str, Any]) -> None:
        doc["entity"]["is_private"] = True
        tagged(KEEPER_ROW)(doc)

    src = planted(tmp_path, {KEEPER_FILE: a_tag(is_private=1)}, {ADA_FILE: tagged(KEEPER_ROW), MARA_FILE: private})
    out, report = run(tmp_path, src)
    tag = by_name(out)["keeper"]
    assert tag["hidden"] is True
    assert tag["characters"] == [eid(ADA), eid(MARA)]
    assert report.untagged == []
    assert report.hidden.entities == 2  # the tag and Mara


# --- the command line --------------------------------------------------------


def test_cli(tmp_path: Path) -> None:
    out = tmp_path / "cli"
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert main([str(EXPORT), str(out), "--plan"]) == 0
    assert "Plan only" in buf.getvalue() and not out.exists()
    with redirect_stdout(io.StringIO()):
        assert main([str(EXPORT), str(out)]) == 0
    assert by_name(out)["[Your Character Name]: hidden details"]["hidden"] is True
    err = io.StringIO()
    with redirect_stderr(err):
        assert main([str(EXPORT), str(out)]) == 2  # not empty
        assert main([str(tmp_path / "missing.zip"), "--plan"]) == 2
        assert main([str(EXPORT)]) == 2  # no OUT-DIR, no --plan
