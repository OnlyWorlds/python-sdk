"""The Open with menu's rows: ``openers_for`` on every case of ``tests/fixtures/openers.fixture.json``, the same bytes
as the npm SDK's ``test/fixtures/openers.fixture.json`` (both suites hold its sha256), every expected row written by
hand. Then ``TOOLS``, the baked tools list, through the same function. A missing fixture fails, never skips."""

from __future__ import annotations

import hashlib
import json
import warnings
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import TOOLS, AddressError, OpenerSkip, openers_for, parse_ow_link

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "openers.fixture.json"
FIXTURE_SHA256 = "097c2aa3535cc283b97b6648d8fe7e0ec2b91f614999da7313c3881495cd740a"
CASES = 144
WORLD = "0199c3a1-7b2e-7c3d-8e4f-5a6b7c8d9e0f"
ELEMENT = "0199c3a1-7b2e-7c3d-8e4f-5a6b7c8d9e1a"


def skip_as_wanted(s: OpenerSkip, want: list[dict[str, Any]]) -> dict[str, Any]:
    """A skip in the fixture's shape: its reason as ``names`` when it holds the case's words for that row, else as
    given."""
    w = next((x for x in want if x["index"] == s["index"]), None)
    if w is not None and w["names"] in s["reason"]:
        return {"id": s["id"], "index": s["index"], "names": w["names"]}
    return dict(s)


def answer(doc: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
    """One case's answer in the fixture's own shape: ``{"expect": ..., "skips": ...}`` or ``{"refuse": ...}``. Every
    skip is collected through ``on_skip``."""
    skips: list[OpenerSkip] = []
    try:
        options = c.get("options", {})
        rows = openers_for(
            doc["lists"][c["tools"]], c["kind"], c["address"], c["surface"], on_skip=skips.append, **options
        )
        return {"expect": rows, "skips": [skip_as_wanted(s, c.get("skips", [])) for s in skips]}
    except AddressError as err:
        return {"refuse": {"error": "address", "reason": err.reason}}
    except TypeError as err:
        refuse = c.get("refuse")
        if refuse is not None and refuse["error"] == "type":
            # This package's own words for a key it does not take (the options are keywords, so Python's
            # own words for an unknown one); any other refusal is of a value.
            unknown = (f"unknown key '{refuse['names']}'", f"unexpected keyword argument '{refuse['names']}'")
            kind = "unknown_key" if any(w in str(err) for w in unknown) else "bad_value"
            if refuse["names"] in str(err):
                return {"refuse": {"error": "type", "names": refuse["names"], "kind": kind}}
            return {"refuse": {"error": "type", "message": str(err)}}
        return {"threw": repr(err)}


def test_every_case_of_the_shared_fixture() -> None:
    data = FIXTURE.read_bytes()
    assert hashlib.sha256(data).hexdigest() == FIXTURE_SHA256
    doc = json.loads(data.decode("utf-8"))
    wrong = []
    for c in doc["cases"]:
        assert c["tools"] in doc["lists"], c["name"]
        want = {"refuse": c["refuse"]} if "refuse" in c else {"expect": c["expect"], "skips": c.get("skips", [])}
        got = answer(doc, c)
        if got != want:
            wrong.append(f"{c['name']}: gave {got}, want {want}")
    for line in wrong:
        print(line)
    assert wrong == []
    assert len(doc["cases"]) == CASES


def test_a_reading_from_parse_ow_link_gives_the_same_rows() -> None:
    link = f"https://www.onlyworlds.com/w/{WORLD}/character/{ELEMENT}@3?lens={ELEMENT}"
    plain = {"form": "text", "world": WORLD, "type": "character", "id": ELEMENT}
    surface = {"audience": "member", "signed_in": False}
    assert openers_for(TOOLS, "element", parse_ow_link(link), surface) == openers_for(TOOLS, "element", plain, surface)


def test_tools_gives_the_sites_row_then_each_listed_tool_with_a_door_in_the_lists_order() -> None:
    assert len(TOOLS) >= 1
    member = openers_for(TOOLS, "world", {"form": "human", "world": WORLD}, {"audience": "member", "signed_in": True})
    # A row whose open["worlds"] names worlds opens only on those (Windrose's row since 0.174.0).
    offered = [
        t
        for t in TOOLS
        if t["rung"] == "listed"
        and t["open"] is not None
        and t["open"]["world"] is not None
        and ((w := t["open"].get("worlds")) is None or WORLD in w)
    ]
    assert [r["id"] for r in member] == ["onlyworlds", *(t["id"] for t in offered)]
    assert member[0]["href"] == f"https://www.onlyworlds.com/w/{WORLD}"
    for r in member[1:]:
        assert r["href"].startswith("https://") and WORLD in r["href"] and "{" not in r["href"], r["href"]
    public = openers_for(TOOLS, "world", {"form": "human", "world": WORLD}, {"audience": "public"})
    # The public: a tool that needs the device is not there; one that needs an account says so.
    shown = [t for t in offered if t["open"] is not None and t["open"]["needs"] != "device"]
    assert [r["id"] for r in public] == ["onlyworlds", *(t["id"] for t in shown)]
    for r, t in zip(public[1:], shown, strict=True):
        o = t["open"]
        want = (
            "Needs an account"
            if o is not None and o["needs"] == "account" and o.get("opens_public") is not True
            else None
        )
        assert r["state"] == want, r["id"]
    # On one of its own worlds, a row limited by open["worlds"] is offered.
    for t in TOOLS:
        o = t["open"]
        own_worlds = o.get("worlds") if o is not None else None
        if t["rung"] == "listed" and o is not None and o["world"] is not None and own_worlds:
            own = openers_for(
                TOOLS, "world", {"form": "human", "world": own_worlds[0]}, {"audience": "member", "signed_in": True}
            )
            assert any(r["id"] == t["id"] for r in own), f"{t['id']} is offered on its own world"


@pytest.mark.parametrize("value", ["no", None, 0, 1, "false"])
def test_online_that_is_not_a_boolean_is_refused_by_name(value: object) -> None:
    with pytest.raises(TypeError, match="surface online is a boolean"):
        openers_for(TOOLS, "world", {"form": "human", "world": WORLD}, {"audience": "member", "online": value})


def test_online_false_keeps_every_href_and_true_is_the_default() -> None:
    address = {"form": "human", "world": WORLD}
    online = openers_for(TOOLS, "world", address, {"audience": "member", "signed_in": True})
    offline = openers_for(TOOLS, "world", address, {"audience": "member", "signed_in": True, "online": False})
    assert openers_for(TOOLS, "world", address, {"audience": "member", "signed_in": True, "online": True}) == online
    assert [r["href"] for r in offline] == [r["href"] for r in online]
    for r in offline:
        web = r["href"].lower().startswith(("http:", "https:"))
        assert r["state"] == ("Needs a connection" if web else None), r


def test_an_element_held_in_upper_case_has_no_rows_and_a_real_mismatch_is_still_refused() -> None:
    eid = "0199c3a1-7b2e-7c3d-8e4f-5a6b7c8d9e1a"
    surface = {"audience": "member", "signed_in": True}

    def at(aid: str) -> dict[str, Any]:
        return {"form": "text", "world": WORLD, "type": "location", "id": aid}

    def el(i: str) -> dict[str, Any]:
        return {"id": i, "type": "location", "name": "The element"}

    # Held in upper case, no address can name it: no rows, whichever case the address is written in.
    for aid in (eid, eid.upper()):
        assert openers_for(TOOLS, "element", at(aid), surface, element=el(eid.upper())) == []
    # An id that differs by more than case is the caller's mistake, and still refused.
    with pytest.raises(TypeError, match="its id differs"):
        openers_for(TOOLS, "element", at(eid), surface, element=el(eid.replace("1a", "1b")))
    # The empty answer comes after every check: a bad tools row is left out and handed to on_skip for a held-upper
    # element too.
    skips: list[OpenerSkip] = []
    bad = [{"id": "x", "name": "X", "open": {"needs": "nope"}}]
    assert openers_for(bad, "element", at(eid), surface, element=el(eid.upper()), on_skip=skips.append) == []
    assert skips == [{"id": "x", "index": 0, "reason": "tool x: open.needs is 'account', 'device' or None; got 'nope'"}]


GOOD = {
    "id": "heron",
    "name": "Heron",
    "url": "https://heron.example",
    "client": None,
    "rung": "listed",
    "open": {"world": "https://heron.example/{world}", "element": None, "needs": None},
}
BAD_LINK = {
    "id": "skiff",
    "name": "Skiff",
    "rung": "listed",
    "open": {"world": "javascript:x//{world}", "element": None, "needs": None},
}


def test_a_bad_row_with_no_on_skip_warns_once_per_call_naming_every_row_left_out() -> None:
    tools: list[Any] = [None, GOOD, BAD_LINK]
    address = {"form": "human", "world": WORLD}
    with pytest.warns(UserWarning) as caught:
        rows = openers_for(tools, "world", address, {"audience": "member"})
    assert [r["id"] for r in rows] == ["onlyworlds", "heron"]
    assert [str(w.message) for w in caught] == [
        "openers_for: left out tools rows (on_skip takes them): "
        "#0 (each tools row is a mapping with an id and a name); "
        "skiff (tool skiff: open.world is a javascript: link, which opens no app)"
    ]
    assert caught[0].filename == __file__, "the warning points at the caller"
    with pytest.warns(UserWarning) as again:
        openers_for(tools, "world", address, {"audience": "member"})
    assert len(again) == 1
    # No warning for a call that leaves nothing out, nor with a handler, which hears each row once, in order.
    heard: list[OpenerSkip] = []
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        openers_for([GOOD], "world", address, {"audience": "member"})
        openers_for(tools, "world", address, {"audience": "member"}, on_skip=heard.append)
    assert [(s["id"], s["index"]) for s in heard] == [(None, 0), ("skiff", 2)]


@pytest.mark.parametrize("value", ["warn", 1, True, {}, []])
def test_an_on_skip_that_is_not_callable_is_refused_by_name(value: object) -> None:
    with pytest.raises(TypeError, match=r"^openers_for: on_skip is a function"):
        openers_for(TOOLS, "world", {"form": "human", "world": WORLD}, {"audience": "member"}, on_skip=value)  # type: ignore[arg-type]


def test_tools_the_baked_list_leaves_out_no_row() -> None:
    skips: list[OpenerSkip] = []
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        openers_for(
            TOOLS,
            "world",
            {"form": "human", "world": WORLD},
            {"audience": "member", "signed_in": True},
            on_skip=skips.append,
        )
        openers_for(TOOLS, "world", {"form": "human", "world": WORLD}, {"audience": "public"}, on_skip=skips.append)
        for t in ("character", "location", "map"):
            address = {"form": "human", "world": WORLD, "type": t, "id": ELEMENT}
            openers_for(TOOLS, "element", address, {"audience": "member"}, on_skip=skips.append)
        openers_for(TOOLS, "world", {"form": "human", "world": WORLD}, {"audience": "member"})
    assert skips == []
