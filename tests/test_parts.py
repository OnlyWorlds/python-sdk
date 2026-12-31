"""A world cut into parts (``onlyworlds.bring.parts``), sent to a stand-in that keeps the server's rule: a link to an
element that is not there is refused, and nothing is said of one inside a text."""

from __future__ import annotations

import json
import random
import re
import time
import uuid
from typing import Any

import pytest
from test_bring import EXPORTS, FIXTURES, zipped

from onlyworlds import _parts
from onlyworlds._parts import plan
from onlyworlds._schema import LINK_TARGETS
from onlyworlds.bring import bring, items, parts

ADDRESS = re.compile(r"ow://[a-z]+/([0-9a-f-]{36})")


def blank(value: Any) -> str:
    return re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", "id", repr(value))


class Refused(Exception):
    pass


class Server:
    """What onlyworlds.com does with a part: all of it or nothing, every link checked against what is there."""

    def __init__(self, taken: set[str] | None = None) -> None:
        self.there: dict[str, dict[str, Any]] = {}
        self.taken = taken or set()  # ids another world holds

    def take(self, part: list[dict[str, Any]]) -> None:
        for item in part:
            if item["element"]["id"] in self.taken:
                raise Refused(item["element"]["id"])
        there = {**self.there, **{item["element"]["id"]: item for item in part}}
        for item in part:
            element = item["element"]
            for field in (*LINK_TARGETS[item["type"]], *(["element_id"] if item["type"] == "pin" else [])):
                value = element.get(field)
                for one in value if isinstance(value, list) else [value] if value else []:
                    assert one in there, f"{item['type']} {field} leads to nothing"
            assert ("element_id" in element) == ("element_type" in element), "half a Pin's link"
        self.there = there


def send(rows: list[dict[str, Any]], taken: set[str] | None = None) -> tuple[Server, list[tuple[str, int]]]:
    """Every part in its order; an id refused is exchanged and the same part sent again, as a page would."""
    server, changed, landed = Server(taken), [], 0
    sent, again = plan(rows)
    while landed < len(sent):
        try:
            server.take(sent[landed])
            landed += 1
        except Refused as e:
            changed.append((str(e), landed))
            before = sent[:landed], again
            sent, again = plan(rows, changed)
            assert (sent[:landed], again) == before  # what has landed is not cut anew
    return server, changed


def made(count: int, seed: int) -> list[dict[str, Any]]:
    """A world of people, Locations, Relations and Pins that link each other in every direction and name each other in
    their texts and in a list of a tool's own; every seventh hidden."""
    r = random.Random(seed)
    kinds = ["character", "location", "relation", "pin", "map", "event"]
    all_ = [(kinds[r.randrange(6)], str(uuid.UUID(int=r.getrandbits(128), version=4))) for _ in range(count)]
    of = {k: [i for t, i in all_ if t == k] for k in kinds}
    if not of["map"]:
        return made(count, seed + 1000)
    out = []
    for n, (etype, one) in enumerate(all_):
        t, other = all_[r.randrange(count)]
        body: dict[str, Any] = {"id": one, "name": f"{etype} {n}", "description": f"See [her](ow://{t}/{other}) there."}
        if etype == "character" and of["location"]:
            body["birthplace"] = r.choice(of["location"])
            body["friends"] = r.sample(of["character"], min(3, len(of["character"])))
        if etype == "location" and of["character"]:
            body["founders"] = [r.choice(of["character"])]
        if etype == "pin":
            body |= {"map": r.choice(of["map"]), "x": 1.0, "y": 2.0, "element_type": t, "element_id": other}
        if n % 5 == 0:
            body["x_own_mentions"] = [all_[r.randrange(count)][1]]
        if n % 7 == 0:
            body["hidden"] = True
        out.append({"type": etype, "element": body})
    return out


def test_every_link_text_and_mark_arrives(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_parts, "MAX_ITEMS", 7)
    twice = 0
    for seed in range(12):
        rows = made(60, seed)
        want = {item["element"]["id"]: item for item in rows}
        sent, again = plan(rows)
        assert sorted(i["element"]["id"] for p in sent[:again] for i in p) == sorted(want)
        assert all(len(p) <= 7 for p in sent)
        twice += len(sent) > again
        for part in sent:  # hidden from the first time it is there
            for item in part:
                assert item["element"].get("hidden") == want[item["element"]["id"]]["element"].get("hidden")
        assert send(rows)[0].there == want
        assert made(60, seed) == rows  # and what was handed in is as it was
    assert twice == 12


@pytest.mark.parametrize(("app", "file"), [*EXPORTS, ("cartovox", "lanternmere")])
def test_every_real_export_is_cut_the_same_twice_and_arrives(
    app: str, file: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_parts, "MAX_ITEMS", 2)
    source = FIXTURES / app / file
    data = (
        zipped({p.relative_to(source).as_posix(): p.read_bytes() for p in sorted(source.rglob("*")) if p.is_file()})
        if source.is_dir()
        else source.read_bytes()
    )
    one, other = bring(data, file).world_file, bring(data, file).world_file
    assert parts(one) == parts(other)
    assert parts(one, fresh="7") == parts(other, fresh="7") != parts(one, fresh="8")
    rows = items(one)["items"]
    assert (parts(one)["parts"], parts(one)["again"]) == plan(rows)
    assert send(rows)[0].there == {item["element"]["id"]: item for item in rows}


def test_an_id_met_in_a_later_part_is_exchanged_everywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_parts, "MAX_ITEMS", 7)
    texts_alone = 0
    for seed in range(40):
        rows = made(60, seed)
        sent, again = plan(rows)
        later = [i["element"]["id"] for p in sent[1:again] for i in p]
        taken = set(random.Random(seed).sample(later, 3))
        server, changed = send(rows, taken)
        assert {one for one, _ in changed} == taken
        assert len(server.there) == 60
        assert not taken & server.there.keys()
        told = {one for item in server.there.values() for one in ADDRESS.findall(item["element"]["description"])}
        listed = {one for i in server.there.values() for one in i["element"].get("x_own_mentions", [])}
        assert told | listed <= server.there.keys()  # nothing in a text or a tool's own list leads to nothing
        last, _ = plan(rows, changed)
        twice = [i["element"]["id"] for p in last[again:] for i in p]
        assert len(twice) == len(set(twice))
        texts_alone += sum(map(len, last[again:])) > sum(map(len, sent[again:]))
        by_name = {i["element"]["name"]: i["element"] for i in server.there.values()}
        for item in rows:  # and beside the ids nothing has changed
            assert blank(by_name[item["element"]["name"]]) == blank(item["element"])
    assert texts_alone  # some had landed and named the id in a text alone


def test_changed_reaches_the_world_file_way_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_parts, "MAX_ITEMS", 2)
    world_file = bring((FIXTURES / "kanka" / "kanka-4-made.zip").read_bytes(), "a.zip").world_file
    for fresh in (False, "4711"):
        one = parts(world_file, fresh=fresh)
        late = one["parts"][one["again"] - 1][0]["element"]["id"]
        other = parts(world_file, fresh=fresh, changed=[(late.upper(), 1)])
        assert other["parts"][0] == one["parts"][0] and late not in repr(other["parts"][1:])


def test_an_id_that_has_landed_already_is_no_change(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_parts, "MAX_ITEMS", 7)
    rows = made(60, 1)
    landed = plan(rows)[0][0][0]["element"]["id"]
    with pytest.raises(ValueError, match="in no part after the first 1"):
        plan(rows, [(landed, 1)])


def test_a_small_world_is_one_part_and_an_empty_one_none() -> None:
    rows = made(60, 1)
    sent, again = plan(rows)
    assert (len(sent), again) == (1, 1)
    assert sorted(map(repr, sent[0])) == sorted(map(repr, rows))
    assert plan([]) == ([], 0)


def test_a_part_keeps_under_the_routes_bytes() -> None:
    long = [
        {"type": "character", "element": {"id": str(uuid.uuid4()), "name": f"c{n}", "description": "é" * 100_000}}
        for n in range(12)
    ]
    sent, _ = plan(long)
    assert len(sent) > 1
    assert all(len(json.dumps(part).encode()) <= _parts.MAX_BYTES for part in sent)
    alone = {"type": "character", "element": {"id": str(uuid.uuid4()), "name": "c", "description": "é" * 900_000}}
    assert [len(p) for p in plan([*long[:1], alone, *long[1:2]])[0]] == [1, 1, 1]  # larger than a part: by itself


def test_a_world_of_twenty_thousand_is_cut_in_seconds() -> None:
    rows = made(20_000, 3)
    start = time.perf_counter()
    sent, again = plan(rows)
    middle = sent[again // 2][0]["element"]["id"]
    plan(rows, [(middle, 10)])
    assert again == 80 and time.perf_counter() - start < 15
