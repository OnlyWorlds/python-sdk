"""The CartoVox door (onlyworlds.cartovox) on a backup made by hand.

``fixtures/cartovox/lanternmere/`` is what stands inside a small CartoVox project backup, written for these tests in the
shape a real one has (``schema_version`` 1): no text of a real export is in it. Every sentence of the program's in it
reads ``PROGRAM PROSE``. ``pack`` zips it, with a test's own changes; the names in it say what they are for: two towns
called Twinford, a hidden page (Vesna Unseen), a realm renamed from Realm of Pell.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

import pytest
from conftest import MadeCheck

from onlyworlds import cartovox, read_folder
from onlyworlds.cartovox import MADE_NAMES, PRODUCER_INPUT, ImportReport, import_cartovox, main
from onlyworlds.family_tree import family_tree
from onlyworlds.lint import lint
from onlyworlds.location_ties import location_ties

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "cartovox" / "lanternmere"
LORE = "project/lore_overrides.json"
SUMMARY = "project/world_summary.json"
CHRONICLE = "project/historical_map.json"
PINS = "project/overrides.json"
TIES = "project/relations.json"
WORLD = "project/world.json"
HEAD = "atlas-project.json"
TIB = "project/codex/characters/Tib.md"
BATCH = "project/codex/Imported lore/lore-00112233445566778899aabbccddeeff/"

#: What stands on the fixture's character pages in place of CartoVox's own placeholder line, which is not repeated here.
PLACEHOLDER = "*PLACEHOLDER: say here who this is.*"


@pytest.fixture(autouse=True)
def _the_fixture_s_placeholder(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cartovox, "_CHARACTER_PLACEHOLDER", hashlib.sha256(PLACEHOLDER.encode()).hexdigest())


#: a backup's members: a JSON file as its value, any other as its text
Members = dict[str, Any]
Edit = Callable[[Members], object]


def members() -> Members:
    out: Members = {}
    for path in sorted(p for p in FIXTURE.rglob("*") if p.is_file()):
        text = path.read_text(encoding="utf-8")
        out[path.relative_to(FIXTURE).as_posix()] = json.loads(text) if path.suffix == ".json" else text
    return out


def pack(path: Path, edit: Edit | None = None) -> Path:
    inside = members()
    if edit is not None:
        edit(inside)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, value in inside.items():
            raw = value if isinstance(value, str | bytes) else json.dumps(value, ensure_ascii=False)
            zf.writestr(name, raw)
    return path


class World:
    """A converted backup: its report, its folder, and its elements by name."""

    def __init__(self, tmp_path: Path, edit: Edit | None = None, name: str = "w") -> None:
        self.out = tmp_path / name
        self.report: ImportReport = import_cartovox(pack(tmp_path / f"{name}.cartovox", edit), self.out)
        self.text = self.report.render()
        folder = read_folder(self.out)
        self.world = json.loads((self.out / "world.json").read_text(encoding="utf-8"))
        self.bodies = [e.body for e in folder.elements.values()]
        assert lint(self.out).problems == []

    def all(self, name: str, etype: str = "") -> list[dict[str, Any]]:
        return [
            b for b in self.bodies if b["name"] == name and (b["type"] == etype or (not etype and b["type"] != "pin"))
        ]

    def one(self, name: str, etype: str = "") -> dict[str, Any]:
        (body,) = self.all(name, etype)
        return body

    def id(self, name: str) -> str:
        return str(self.one(name)["id"])

    def visible(self) -> str:
        return json.dumps([self.world, *(b for b in self.bodies if not b.get("hidden"))], ensure_ascii=False)


@pytest.fixture
def made(tmp_path: Path) -> World:
    return World(tmp_path)


def fields(body: dict[str, Any]) -> dict[str, Any]:
    kept: dict[str, Any] = body.get("x_cartovox_fields", {})
    return kept


def note(slug: str, text: str, **meta: Any) -> Edit:
    """An edit that writes one more entry."""

    def edit(m: Members) -> None:
        m[LORE]["notes"][slug] = text
        if meta:
            m[LORE]["note_meta"][slug] = meta

    return edit


# --- what the person wrote ---------------------------------------------------------------------------------


def test_every_entry_page_event_and_pin_stands_with_its_type(made: World) -> None:
    types = {
        "The Heron Post": ("institution", None),
        "Ilse Marrow": ("character", None),
        "The Lock House": ("location", None),
        "The Barge Day": ("event", None),
        "The Quiet Faith": ("institution", "Religion"),
        "The Long Low Water": ("event", "Era"),
        "Lampwork": ("construct", "Magic"),
        "Mudskate": ("species", None),
        "Brass Key": ("object", None),
        "Lake Glow": ("phenomenon", None),
        "A loose thought": ("narrative", "Note"),
        "no-title-here": ("narrative", "Note"),
        "Vesna Unseen": ("character", None),
        "Tib": ("character", None),
        "Dov": ("character", None),
        "Pike Warden": ("character", None),
        "Pike Watch": ("institution", None),
        "The Reed War": ("event", "war"),
        "Heron Light": ("location", "Landmark"),
    }
    assert {n: (made.one(n)["type"], made.one(n).get("supertype")) for n in types} == types
    mine = [b for b in made.bodies if "x_cartovox_id" in b and "x_cartovox_generated" not in b]
    assert len([b for b in mine if b["type"] != "relation"]) == len(types), "and nothing else as the person's"


def test_the_fields_go_where_their_rows_say(made: World) -> None:
    post, ilse, house = made.one("The Heron Post"), made.one("Ilse Marrow"), made.one("The Lock House")
    assert (post["subtype"], post["founding_date"], post["doctrine"]) == ("Guild", 212, "Every letter by dusk")
    assert fields(post) == {"Members": "Sixty"}, "a field that became a value or a link leaves the kept ones"
    assert ilse["birth_date"] == 190
    assert ilse["institutions"] == [made.id("The Quiet Faith"), made.id("Lakehold")]
    assert "location" not in ilse and fields(ilse) == {"Role": "Postmaster"}
    assert made.one("The Reedfolk")["characters"] == [ilse["id"]]
    assert ilse["objects"] == [made.id("Brass Key")]
    assert house["subtype"] == "House" and house["primary_power"] == post["id"]
    assert fields(house) == {"Region": "Fenmarch", "Founded": "about 200"}, "a second ruler and a year that is none"
    assert made.id("Fenmarch") in house["x_cartovox_mentions"]
    assert "'The Lock House' has another ruling power, so its Region stays as words" in made.text
    key = made.one("Brass Key")
    assert (key["utility"], key["origins"]) == ("Opens the lock", "Maker: Old hands\nMade: In 201")
    assert made.one("The Quiet Faith")["doctrine"] == "Silence"
    skate = made.one("Mudskate")
    assert (skate["life_span"], skate["locations"], fields(skate)) == (40, [made.id("Oldmere")], {"Diet": "Mud"})
    era = made.one("The Long Low Water")
    assert (era["start_date"], era["institutions"]) == (100, [made.id("Fenmarch")])
    assert "end_date" not in era and fields(era) == {"Ended": "about 150", "Defining event": "The Barge Day"}
    glow = made.one("Lake Glow")
    assert (glow["environments"], glow["effects"]) == ([made.id("Oldmere")], "Fish come up")
    lamp = made.one("Lampwork")
    assert (lamp["characters"], lamp["institutions"]) == ([ilse["id"]], [post["id"]])


def test_a_side_that_names_nothing_keeps_the_words_beside_the_links(made: World) -> None:
    day = made.one("The Barge Day")
    assert (day["institutions"], day["characters"]) == ([made.id("The Heron Post")], [made.id("Ilse Marrow")])
    assert (day["locations"], day["consequences"]) == ([made.id("Reedwick")], "One barge sank")
    assert fields(day) == {
        "Date": "212, midsummer",
        "Sides": "The Heron Post, Ilse Marrow and the bargees",
    }


def test_a_region_that_is_a_place_is_the_parent_and_one_that_rules_alone_is_the_power(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        note("a-pier", "# A pier\n", category="place", fields={"Region": "Reedwick"})(m)
        note("a-fen", "# A fen\n", category="place", fields={"Region": "Fenmarch"})(m)

    w = World(tmp_path, edit)
    assert w.one("A pier")["parent_location"] == w.id("Reedwick") and fields(w.one("A pier")) == {}
    assert w.one("A fen")["primary_power"] == w.id("Fenmarch") and fields(w.one("A fen")) == {}


def test_homes_seats_and_kin_read_back_by_the_readers_of_their_profiles(made: World) -> None:
    ties = location_ties(made.world, made.bodies)
    assert ties.home_of(made.id("Ilse Marrow")) == made.id("Oldmere")
    assert ties.bases_of(made.id("The Heron Post")) == [made.id("Reedwick")]
    assert made.one("Ilse Marrow lives at Oldmere")["supertype"] == "Home"
    leads = made.one("Ilse Marrow leads The Heron Post")
    assert (leads["supertype"], leads["subtype"]) == ("Membership", "Leader")
    assert (leads["actor"], leads["institutions"]) == (made.id("Ilse Marrow"), [made.id("The Heron Post")])
    holy = made.one("The Drowned Bell is holy to The Quiet Faith")
    assert holy["locations"] == [made.id("The Drowned Bell")]
    assert made.id("Dov") in repr(family_tree(made.bodies).of(made.id("Tib"))["parents"])
    assert made.one("Tib")["languages"] == [made.id("Reedish")]
    assert fields(made.one("Tib")) == {"pronouns": "she/her"}


def test_a_spouse_said_on_both_pages_is_one_marriage(tmp_path: Path, made_in: MadeCheck) -> None:
    def edit(m: Members) -> None:
        m[TIB] = m[TIB].replace("born: 201", "born: 201\nspouses: Dov")
        m["project/codex/characters/Dov.md"] = "---\nname: Dov\nspouses: [Tib, Nobody Yet]\n---\n\n# Dov\n"

    w = World(tmp_path, edit)
    (wed,) = [b for b in w.bodies if b.get("subtype") == "Marriage"]
    assert wed["characters"] == sorted([w.id("Tib"), w.id("Dov")]) and "actor" not in wed
    assert fields(w.one("Dov")) == {"spouses": ["Tib", "Nobody Yet"]} and "'Nobody Yet'" in w.text
    seen = made_in(MADE_NAMES, w.report.made_names, w.out)
    assert seen == {
        "secret-block": 3,
        "home": 2,
        "seat": 1,
        "leader": 1,
        "holy-place": 1,
        "parent": 2,
        "spouse": 1,
        "tie": 2,
    }


def test_the_parent_and_what_an_entry_applies_to(made: World) -> None:
    assert made.one("The Heron Post")["parent_institution"] == made.id("The Quiet Faith")
    house = made.one("The Lock House")
    assert house["parent_location"] == made.id("Reedwick"), "one of the program's as a parent"
    assert house["x_cartovox_scope"] == [made.id("Fenmarch")]
    assert made.one("Brass Key")["x_cartovox_parent"] == house["id"]
    assert made.one("The Quiet Faith")["x_cartovox_scope"] == [made.id("Reedwick")], "an Institution has no such link"
    assert "x_cartovox_scope" not in made.one("The Barge Day")
    w = made.one("The Barge Day")["locations"]
    assert w == [made.id("Reedwick")], "an Event has one, and it is there once"


def test_a_scope_alone_fills_the_event_s_own_link(tmp_path: Path) -> None:
    scope = {"entries": [{"id": "cities:C2", "name": "Oldmere"}]}
    w = World(tmp_path, note("a-fair", "# A fair\n", category="event", scope=scope))
    assert w.one("A fair")["locations"] == [w.id("Oldmere")] and "x_cartovox_scope" not in w.one("A fair")


def test_ties_and_relationships(made: World) -> None:
    owes = made.one("Lakehold: owes fish to Fenmarch")
    assert owes["institutions"] == [made.id("Lakehold"), made.id("Fenmarch")]
    assert (owes["x_cartovox_source"], owes["x_cartovox_target"]) == (made.id("Lakehold"), made.id("Fenmarch"))
    member = made.one("Pike Warden: member of Pike Watch")
    assert (member["actor"], member["institutions"]) == (made.id("Pike Warden"), [made.id("Pike Watch")])
    assert made.one("Pike Warden")["institutions"] == [made.id("Pike Watch")], "and the direct link"
    assert (member["supertype"], member["x_cartovox_label"]) == ("Membership", "member_of")
    assert "supertype" not in owes, "what a drawn tie means is its author's to say"


@pytest.mark.parametrize(
    ("kind", "ends", "holder", "fname"),
    [
        ("located_in", ("place", "place"), 0, "parent_location"),
        ("located_in", ("creature", "place"), 0, "locations"),
        ("rules", ("faction", "place"), 1, "primary_power"),
        ("allied_with", ("faction", "faction"), 0, None),
        ("rules", ("character", "place"), 1, None),
    ],
)
def test_a_typed_relationship_fills_the_direct_link_where_the_type_has_one(
    tmp_path: Path, kind: str, ends: tuple[str, str], holder: int, fname: str | None
) -> None:
    def edit(m: Members) -> None:
        for page, etype in zip(m[BATCH + ".import/report.json"]["pages"], ends, strict=True):
            page["entity_type"] = etype
        m[BATCH + ".import/relationships.json"]["links"][0]["type"] = kind

    w = World(tmp_path, edit)
    pair = [w.one("Pike Warden"), w.one("Pike Watch")]
    links = {f: v for f, v in pair[holder].items() if pair[1 - holder]["id"] in (v if isinstance(v, list) else [v])}
    links.pop("x_cartovox_mentions", None)
    assert list(links) == ([fname] if fname else [])
    tie = w.one(f"Pike Warden: {kind.replace('_', ' ')} Pike Watch")
    assert tie["type"] == "relation" and "supertype" not in tie


def test_an_event_s_last_year_is_the_one_before_its_end(made: World) -> None:
    war = made.one("The Reed War")
    assert (war["start_date"], war["end_date"]) == (205, 206)
    assert war["institutions"] == [made.id("Lakehold"), made.id("Fenmarch")]
    assert fields(war) == {"participants": ["Lakehold", "Fenmarch", "the herons"]}


# --- the program's --------------------------------------------------------------------------------------------


def test_nothing_the_program_wrote_comes_over(made: World) -> None:
    assert "PROGRAM PROSE" not in "".join(p.read_text(encoding="utf-8") for p in made.out.rglob("*.json"))
    assert len(made.all("The Reed War")) == 1 and "PROGRAM PROSE" not in made.text
    assert "events in the Chronicle's draft: 3" in made.text


def test_a_field_with_a_status_is_the_person_s_only_when_it_says_author(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        m[LORE]["realms"]["realm_2"] = {
            "motto": "Mine",
            "capital": "PROGRAM PROSE",
            "disputes": "PROGRAM PROSE",
            "field_status": {"motto": "author", "capital": "generated", "disputes": "author_intent"},
        }

    w = World(tmp_path, edit)
    assert w.one("Fenmarch")["description"] == "Motto: Mine" and fields(w.one("Fenmarch")) == {}


def test_what_the_words_name_comes_along_bare_and_once(made: World) -> None:
    came = {b["name"]: b for b in made.bodies if b.get("x_cartovox_generated")}
    assert set(came) == {
        *("Reedwick", "Oldmere", "Lakehold", "Fenmarch", "The Reedfolk", "The Fenners", "The Drowned Bell", "Reedish"),
        *("Quietland", "Nobodyton"),
    }
    assert set(came["Reedwick"]) == {"type", "id", "name", "supertype", "x_cartovox_generated", "x_cartovox_id"}
    assert came["Reedwick"]["supertype"] == "Settlement" and "supertype" not in came["Fenmarch"]
    assert "towns: 2 of 5" in made.text and "provinces: 2 of 2" in made.text


def test_a_province_named_is_an_administrative_region(tmp_path: Path) -> None:
    w = World(tmp_path, note("a-toll", "# A toll\n\nTaken in [[Reed March]].\n"))
    march = w.one("Reed March")
    assert (march["type"], march["supertype"]) == ("location", "Administrative Region")


def test_a_renamed_realm_keeps_its_id_its_old_name_and_the_person_s_values(tmp_path: Path) -> None:
    def before(m: Members) -> None:
        m[LORE]["renames"] = {}
        m["project/name_choices.json"]["entities"] = {}
        m[SUMMARY]["names"]["realms"]["C1"] = m["project/world_lore.json"]["realms"][0]["name"] = "Realm of Pell"
        for row in m[LORE]["note_meta"].values():
            row.pop("scope", None)

    def without_the_first_names(m: Members) -> None:
        del m["project/world_names.generated.json"]

    now, old = World(tmp_path), World(tmp_path, before, "old")
    assert now.id("Lakehold") == old.id("Realm of Pell")
    assert World(tmp_path, without_the_first_names, "bare").id("Lakehold") == now.id("Lakehold")
    realm = now.one("Lakehold")
    assert realm["description"] == "Motto: Row on" and realm["x_cartovox_former_names"] == ["Realm of Pell"]
    assert "[[Realm of Pell]]" in now.one("Ilse Marrow")["description"], "the text keeps the old name"
    assert now.one("Ilse Marrow")["x_cartovox_mentions"] == [realm["id"]]


def test_another_town_at_the_same_place_in_the_list_is_another_town(tmp_path: Path) -> None:
    def rebuilt(m: Members) -> None:
        for names in (m[SUMMARY]["names"], m["project/world_names.generated.json"]):
            names["cities"] = {"C1": "Oldmere", "C2": "Reedwick"}

    one, two = World(tmp_path), World(tmp_path, rebuilt, "two")
    assert one.id("Reedwick") != two.id("Oldmere") and one.id("Reedwick") != two.id("Reedwick")


# --- names ---------------------------------------------------------------------------------------------------


def test_a_name_two_things_have_makes_no_link(made: World) -> None:
    thought = made.one("A loose thought")
    assert thought["story"] == "Who owns [[Twinford]]?" and "x_cartovox_mentions" not in thought
    assert made.all("Twinford") == [] and made.report.ambiguous == [("Twinford", "'A loose thought'", "town, town")]


def _one_name(name: str, category: str, **meta: Any) -> Edit:
    """The person's own page under a name one of the program's towns has, and pages that name it."""

    def edit(m: Members) -> None:
        note("own", f"# {name}\n\nOlder than [[{name}]].\n", category=category, **meta)(m)
        note("walker", f"# Walker\n\nBorn by [[{name}]].\n", category="character", fields={"Home": name})(m)

    return edit


def test_a_person_s_page_comes_before_a_town_of_its_name(tmp_path: Path) -> None:
    w = World(tmp_path, _one_name("Reedwick", "place"))
    own, town = w.all("Reedwick")
    if "x_cartovox_generated" in own:
        own, town = town, own
    assert "x_cartovox_generated" in town and own["description"].startswith("Older than")
    assert w.one("Walker")["x_cartovox_mentions"] == [own["id"]] and fields(w.one("Walker")) == {}
    assert w.one("Walker lives at Reedwick")["locations"] == [own["id"]]
    assert own["x_cartovox_mentions"] == [town["id"]], "on the page itself the name is the town's"
    assert "'Reedwick' is a page of yours and a town of CartoVox's" in w.text and "more than one thing" in w.text


def test_a_field_takes_the_one_of_two_that_fits_it(tmp_path: Path) -> None:
    w = World(tmp_path, _one_name("Reedwick", "note"))
    town = w.one("Reedwick", "location")
    assert w.one("Walker lives at Reedwick")["locations"] == [town["id"]]
    assert w.one("Walker")["x_cartovox_mentions"] == [w.one("Reedwick", "narrative")["id"]]


def test_a_visible_text_does_not_reach_for_the_hidden_one_of_two(tmp_path: Path) -> None:
    w = World(tmp_path, _one_name("Reedwick", "place", gm_only=True))
    (hidden,) = [b for b in w.all("Reedwick") if b.get("hidden")]
    assert hidden["id"] not in w.visible() and w.one("Walker")["x_cartovox_mentions"]
    assert "page of yours and" not in w.text


def test_two_pages_of_the_person_s_with_one_name_make_no_link(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        _one_name("Reedwick", "place")(m)
        note("other", "# Reedwick\n", category="place")(m)

    w = World(tmp_path, edit)
    assert "x_cartovox_mentions" not in w.one("Walker") and fields(w.one("Walker")) == {"Home": "Reedwick"}
    assert ("Reedwick", "entry (place), entry (place)") in [(n, what) for n, _, what in w.report.ambiguous]


def test_a_name_nothing_has_is_reported_once(tmp_path: Path) -> None:
    w = World(tmp_path, note("again", "# Again\n\n[[lost page]], [[Lost Page#Two]]\n"))
    assert [n for n, _ in w.report.unmatched if n.casefold() == "lost page"] == ["Lost Page"]
    assert w.text.casefold().count("'lost page'") == 1


def test_the_is_left_out_only_when_the_name_as_written_finds_nothing(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        m[SUMMARY]["names"]["cities"]["t2"] = "Fenners"  # beside the people The Fenners
        note("a", "# A\n\n[[Fenners]]\n")(m)
        note("b", "# B\n\n[[the fenners]]\n")(m)
        note("c", "# C\n\n[[Heron Post]]\n")(m)

    w = World(tmp_path, edit)
    assert w.one("A")["x_cartovox_mentions"] == [w.id("Fenners")]
    assert w.one("B")["x_cartovox_mentions"] == [w.id("The Fenners")]
    assert w.one("C")["x_cartovox_mentions"] == [w.id("The Heron Post")]


# --- the text ------------------------------------------------------------------------------------------------


def test_a_text_loses_its_title_line_and_its_secret_and_nothing_else(made: World) -> None:
    assert made.one("The Heron Post")["description"] == (
        "Carries letters across [[Reedwick]] and [[Oldmere|the old town]].\n\nIt never sleeps. See [[Lost Page]]."
    )
    assert made.one("no-title-here")["story"] == "Only a line."
    assert made.one("Tib")["description"] == "She mends nets.\n\nAsk her about [[The Fenners]]."
    assert "description" not in made.one("Dov"), "the program's own headings and its line are no text"


def test_a_long_blank_stretch_in_a_text_is_read_at_once(tmp_path: Path) -> None:
    start = time.monotonic()
    w = World(tmp_path, note("s", "# S\n\na" + " " * 100_000 + "b" + "\n" * 100_000 + "c\n"))
    assert w.one("S")["story"].endswith("c") and time.monotonic() - start < 20, "a scan for each blank takes minutes"


def test_an_imported_page_does_not_say_its_fields_twice(tmp_path: Path) -> None:
    w = World(tmp_path)
    warden = w.one("Pike Warden")
    assert warden["description"] == "Watches the pike." and fields(warden) == {"hat": "tall"}
    assert warden["x_cartovox_aliases"] == ["The Pikeman"]
    assert w.one("Pike Watch")["description"] == "Four people and a net."

    def edited(m: Members) -> None:
        page = BATCH + "Pike Warden.md"
        m[page] = m[page].replace("character", "ghost").replace("tall", "wide").replace("[[Pike Watch]]", "[[No One]]")

    text = World(tmp_path, edited, "edited").one("Pike Warden")["description"]
    assert "**Kind:** ghost" in text and "**hat:** wide" in text and "Related names: [[No One]]" in text
    assert "**Aliases:**" not in text


# --- what is secret -------------------------------------------------------------------------------------------


def test_a_secret_block_is_a_hidden_narrative_of_its_own(made: World) -> None:
    secret = made.one("The Heron Post: Secret")
    assert secret["type"] == "narrative" and secret["hidden"] is True
    assert secret["story"] == "They read every letter from [[Quietland]] for Vesna Unseen."
    assert secret["institutions"] == [secret["x_cartovox_parent"]] == [made.id("The Heron Post")]
    nested = made.one("The Lock House: Secret")
    assert nested["story"] == "The key is under the heron."
    assert made.one("The Lock House")["description"] == "> The keeper says:\n>\n> Come in."
    assert made.world["description"] == "A lake world." and made.one("Lanternmere: Secret")["story"]


def test_nothing_secret_is_in_what_is_visible_or_in_the_report(made: World) -> None:
    for word in ("read every letter", "under the heron", "a lid", "Nobody may know", "She is the heron", "Quietland"):
        assert word not in made.visible() and word not in made.text, word
    for word in ("Vesna", "Hidden-Kin", "Nobodyton"):
        assert word not in made.visible() and word not in made.text, word
    assert made.one("Vesna Unseen")["hidden"] is True
    assert made.one("Vesna Unseen lives at Nobodyton")["hidden"] is True
    assert made.one("Quietland")["hidden"] is True, "a thing of the program's that only a secret names"
    kin = made.one("Vesna Hidden-Kin is the parent of Tib")
    assert kin["hidden"] is True and kin["characters"] == [made.id("Tib")]
    assert "3 secrets taken out of visible texts" in made.text


def test_a_secret_parent_leaves_the_line_that_stays(tmp_path: Path) -> None:
    w = World(tmp_path, lambda m: m.update({TIB: m[TIB].replace("parents: Dov,", "parents: Dov, Zed,")}))
    assert fields(w.one("Tib"))["parents"] == "Dov, Zed", "Zed has no page, so the words stay, less the secret one"
    assert "Hidden-Kin" not in w.visible() + w.text and w.one("Vesna Hidden-Kin is the parent of Tib")["hidden"]


@pytest.mark.parametrize("mark", [{"gm_only": True}, {"hidden": True}, {"secret": True}, {"gm_only": "yes"}])
def test_every_mark_hides_whatever_carries_it(tmp_path: Path, mark: dict[str, Any]) -> None:
    def edit(m: Members) -> None:
        note("marked", "# Marked\n\nQuiet words.\n", **mark)(m)
        m[PINS]["custom_pois"][0] |= mark
        m[TIES]["relations"][0] |= mark
        m[CHRONICLE]["eras"][0]["events"][3] |= mark

    w = World(tmp_path, edit)
    for name in ("Marked", "Heron Light", "Lakehold: owes fish to Fenmarch", "The Reed War"):
        assert w.one(name)["hidden"] is True and name not in w.text, name
    assert w.one("Heron Light", "pin")["hidden"] is True


@pytest.mark.parametrize(
    ("text", "seen", "secret"),
    [
        ("> [!secret]\n> one\n\n> two", "> two", "one"),
        ("> [!SECRET]- A title\n> one\n>\n> two\n\nafter", "after", "A title\none\n\ntwo"),
        ("before\n\n> [!secret]\n> one\nruns on\n\nafter", "before\n\nafter", "one\nruns on"),
        ("> [!secret]\n> one\n# A head", "# A head", "one"),
        ("> a\n> > b\n> > > [!secret]\n> > > one\n> >\n> > c", "> a\n> > b\n> >\n> > c", "one"),
        ("- item\n  > [!secret]\n  > one\n\n- next", "- item\n\n- next", "one"),
        ("> [!note]\n> kept", "> [!note]\n> kept", None),
        ("a\r\n\r\n> [!secret]\r\n> one\r\n\r\nb", "a\r\n\r\nb", "one"),
    ],
)
def test_where_a_secret_block_begins_and_ends(tmp_path: Path, text: str, seen: str, secret: str | None) -> None:
    w = World(tmp_path, note("s", f"# S\n\n{text}\n"))
    assert w.one("S")["story"] == seen
    assert [b["story"] for b in w.all("S: Secret")] == ([] if secret is None else [secret])


def test_a_secret_in_a_field_is_taken_out_of_the_field(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        note("f", "# F\n", category="faction", fields={"Members": "Six\n\n> [!secret]\n> and a seventh"})(m)
        m[LORE]["realms"]["realm_2"] = {"ruler": {"name": "Aud", "secret_motive": "wants the lake"}}

    w = World(tmp_path, edit)
    assert fields(w.one("F")) == {"Members": "Six"} and w.one("F: Secret")["story"] == "Members: and a seventh"
    assert "a seventh" not in w.visible() + w.text and "wants the lake" not in w.visible() + w.text
    assert "wants the lake" in w.one("Fenmarch: Secret")["story"]


# --- the map -------------------------------------------------------------------------------------------------


def test_one_map_and_a_pin_for_each_place(made: World) -> None:
    (globe,) = [b for b in made.bodies if b["type"] == "map"]
    assert (globe["name"], globe["width"], globe["height"]) == ("Lanternmere", 3600, 1800)
    pins = {b["name"]: b for b in made.bodies if b["type"] == "pin"}
    assert set(pins) == {"Heron Light", "Reedwick", "Oldmere", "The Drowned Bell", "Nobodyton"}
    assert (pins["Reedwick"]["x"], pins["Reedwick"]["y"]) == (2001, 1000)
    assert (pins["Heron Light"]["x"], pins["Heron Light"]["y"]) == (1700, 905)
    assert pins["Reedwick"]["element_id"] == made.id("Reedwick") and pins["Reedwick"]["map"] == globe["id"]


def test_a_world_that_is_no_globe_gets_no_map(tmp_path: Path) -> None:
    w = World(tmp_path, lambda m: m[WORLD]["resolved_config"].update(world_shape="ring"))
    assert not [b for b in w.bodies if b["type"] in ("map", "pin")] and "no map was made" in w.text


# --- the same folder, and what is refused --------------------------------------------------------------------


def _bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_the_same_backup_gives_the_same_bytes(tmp_path: Path) -> None:
    assert _bytes(World(tmp_path).out) == _bytes(World(tmp_path, name="again").out)


def test_a_rename_of_the_world_keeps_every_id(tmp_path: Path) -> None:
    def renamed(m: Members) -> None:
        m[WORLD] |= {"id": "candlemere-0a1b2c3d", "name": "Candlemere"}

    one, two = World(tmp_path), World(tmp_path, renamed, "two")
    assert one.world["id"] == two.world["id"] and {b["id"] for b in one.bodies} == {b["id"] for b in two.bodies}
    other = World(tmp_path, lambda m: m[WORLD].update(id="lanternmere-ffffffff"), "three")
    assert not {b["id"] for b in one.bodies} & {b["id"] for b in other.bodies}


def test_only_the_members_it_needs_are_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    real = zipfile.ZipFile.open

    def spy(self: zipfile.ZipFile, name: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append(name if isinstance(name, str) else name.filename)
        return real(self, name, *args, **kwargs)

    path = pack(tmp_path / "a.cartovox", lambda m: m.update({"project/world_data.npz": "x" * 1000}))
    monkeypatch.setattr(zipfile.ZipFile, "open", spy)
    import_cartovox(path, None, plan_only=True)
    assert "project/world_data.npz" not in opened and not [n for n in opened if "_generated/" in n]
    assert opened.count(LORE) == 1


@pytest.mark.parametrize(
    ("edit", "says"),
    [
        (lambda m: m[HEAD].update(schema_version=2), "version 2"),
        (lambda m: m[HEAD].pop("schema_version"), "version None"),
        (lambda m: m[HEAD].update(format="something-else"), "not a CartoVox backup"),
        (lambda m: m.pop(HEAD), "not a CartoVox backup"),
        (lambda m: m.update({WORLD: "{"}), "no world in it"),
        (lambda m: m.update({"project/../../evil.json": "{}"}), "leads out"),
        (lambda m: m.update({"/evil.json": "{}"}), "leads out"),
        (lambda m: m.update({"C:evil.json": "{}"}), "leads out"),
        (lambda m: m.update({"project/..\\evil.json": "{}"}), "leads out"),
    ],
)
def test_a_file_it_does_not_know_is_refused_in_one_sentence(tmp_path: Path, edit: Edit, says: str) -> None:
    path = pack(tmp_path / "a.cartovox", edit)
    err = io.StringIO()
    with redirect_stderr(err):
        assert main([str(path), str(tmp_path / "out")]) == 2
    assert says in err.getvalue() and err.getvalue().count("\n") == 1 and not (tmp_path / "out").exists()


def test_a_member_too_large_is_refused_and_so_is_no_zip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert cartovox.MAX_MEMBER_BYTES == 200_000_000
    path = pack(tmp_path / "a.cartovox", lambda m: m.update({"project/big.bin": "x" * 100_001}))
    monkeypatch.setattr(cartovox, "MAX_MEMBER_BYTES", 100_000)
    with pytest.raises(ValueError, match="unpacks to more than"):
        import_cartovox(path, tmp_path / "out")
    (tmp_path / "b.cartovox").write_text("not a zip", encoding="utf-8")
    with pytest.raises(ValueError, match="not a CartoVox backup"):
        import_cartovox(tmp_path / "b.cartovox", tmp_path / "out")
    with pytest.raises(FileNotFoundError):
        import_cartovox(tmp_path / "none.cartovox", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_member_that_cannot_be_read_is_named_and_the_rest_goes_on(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        m[TIES], m[CHRONICLE], m[TIB] = "{ broken", [1], b"\xff\xfe\xff"

    w = World(tmp_path, edit)
    assert {n for n, _ in w.report.unread} == {TIES, CHRONICLE, TIB} and TIES in w.text
    assert w.one("Ilse Marrow") and w.all("Tib") == []


def test_a_backup_with_almost_nothing_in_it_is_a_world(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        for name in [n for n in m if n not in (HEAD, WORLD)]:
            del m[name]
        del m[WORLD]["notes"]

    w = World(tmp_path, edit)
    assert w.bodies == [] and w.world["name"] == "Lanternmere" and w.report.unread == []
    assert w.world["producer"]["input"] == PRODUCER_INPUT


# --- what stays behind ----------------------------------------------------------------------------------------


def test_what_does_not_come_is_named_with_its_count(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        m["project/bestiary.json"] = {"schema": 1, "creatures": [{"name": "a"}, {"name": "b"}]}
        m["project/dynasties.json"] = {"schema": 1, "houses": []}
        m["project/linked_scenes/hall.atlas-scene"] = "{}"
        m[CHRONICLE]["eras"][0]["events"][3]["led_from"] = ["event_before"]
        m[LORE]["lineages"] = {"realm_1": [1, 2]}
        m[LORE]["renames"]["rivers"] = {"R1": "The Slow"}
        m[LORE]["settlements"]["C9"] = {"notes": "x"}
        m[TIES]["relations"].append({"id": "x", "from": "realms:C1", "to": "rivers:R1", "label": "fears"})

    w = World(tmp_path, edit)
    for line in (
        "bestiary (bestiary.json): 2",
        "the book 'The Low Water': 1 chapter, 4 words",
        "1 story pin switched off",
        "lineages you wrote (1)",
        "'The Slow'",
        "settlements:C9",
        "a tie (fears)",
        "1 linked scene",
        "'The Reed War': participants, led_from",
    ):
        assert line in w.text, line
    assert "dynasties" not in w.text and w.all("Switched Off") == []


def test_what_an_entry_says_beside_its_text_is_kept_or_said(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        note("odd", "# Odd\n\nWords.\n", category="recipe", tags=["fish", "lake"], parent="lore:note:gone")(m)
        m[CHRONICLE]["eras"].append({"id": "era_mine", "title": "Mine", "events": []})

    w = World(tmp_path, edit)
    odd = w.one("Odd")
    assert (odd["type"], odd["subtype"], odd["x_cartovox_tags"]) == ("narrative", "recipe", ["fish", "lake"])
    assert odd["x_cartovox_parent_ref"] == "lore:note:gone"
    assert "'Odd': the category 'recipe' is not known here, so it is a note" in w.text
    assert "'Odd': its parent page is not in the backup" in w.text
    assert "1 era of the Chronicle that may be your own" in w.text


def test_a_tie_that_is_the_program_s_stays_and_one_that_is_over_makes_no_link(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        tie = {"from": "realms:C1", "to": "realms:C2", "label": "PROGRAM PROSE", "canon_status": "generated"}
        m[TIES]["relations"].append({"id": "theirs", **tie})
        m[BATCH + ".import/relationships.json"]["links"][0] |= {"since": 200, "until": 204}

    w = World(tmp_path, edit)
    assert "PROGRAM PROSE" not in w.visible() + w.text
    member = w.one("Pike Warden: member of Pike Watch")
    assert (member["supertype"], member["start_date"], member["end_date"]) == ("Membership", 200, 204)
    assert "institutions" not in w.one("Pike Warden"), "a tie that is over is told by the Relation alone"


@pytest.mark.parametrize(("status", "subtype"), [("adopted", "Parent"), ("disputed", "Blood")])
def test_a_parent_somebody_doubts_is_blood_and_no_parent(tmp_path: Path, status: str, subtype: str) -> None:
    kin = json.dumps({"links": [{"id": "Tib", "name": "Tib", "kind": "parent", "status": status}]})
    page = f"---\nname: Dov\nfamily_links: {kin}\n---\n\n# Dov\n"
    w = World(tmp_path, lambda m: m.update({"project/codex/characters/Dov.md": page}))
    assert w.one("Tib is the parent of Dov")["subtype"] == subtype


def test_what_was_not_seen_filled_in_is_converted_where_it_is_plain(tmp_path: Path) -> None:
    def edit(m: Members) -> None:
        m[LORE]["timeline"]["append"] = [
            {"id": "t1", "event": "The Thaw", "year": 90, "location": "Oldmere", "result": "Floods"},
            {"event": "PROGRAM PROSE", "canon_status": "generated_suggestion"},
        ]
        m[LORE]["story_hooks"]["append"] = [{"title": "Who drains the lake", "synopsis": "Ask [[Tib]]."}]
        m[LORE]["diplomacy"]["pairs"] = {"realm_1|realm_2": "rivalry"}
        m[LORE]["note_meta"]["lampwork"]["magic_system"] = {"tiers": 3}

    w = World(tmp_path, edit)
    thaw = w.one("The Thaw")
    assert (thaw["start_date"], thaw["consequences"], thaw["locations"]) == (90, "Floods", [w.id("Oldmere")])
    assert w.one("Who drains the lake")["x_cartovox_mentions"] == [w.id("Tib")]
    assert w.one("Lakehold: rivalry Fenmarch")["type"] == "relation"
    assert fields(w.one("Lampwork"))["magic_system"] == {"tiers": 3}
    assert "PROGRAM PROSE" not in w.visible()


# --- the command -----------------------------------------------------------------------------------------------


def test_the_plan_says_the_same_and_writes_nothing(tmp_path: Path) -> None:
    path = pack(tmp_path / "a.cartovox")
    said = io.StringIO()
    with redirect_stdout(said):
        assert main([str(path), str(tmp_path / "out"), "--plan"]) == 0
    assert not (tmp_path / "out").exists() and said.getvalue().endswith("Plan only: nothing written.\n")
    done = subprocess.run(
        [sys.executable, "-m", "onlyworlds.cartovox", str(path), str(tmp_path / "out")],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    assert done.stdout.splitlines()[:-1] == said.getvalue().splitlines()[:-1]
    assert main([str(path), str(tmp_path / "out")]) == 2, "never over a folder"
    assert main([str(path)]) == 2


def test_the_fixture_is_not_changed_by_a_test() -> None:
    first = members()
    assert copy.deepcopy(first) == members() and first[HEAD]["schema_version"] == 1
