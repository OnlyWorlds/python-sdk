"""The push loop against a fake transport. No network, no live writes."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from conftest import FakeTransport, jresp

from onlyworlds import Client, plan_push, push, verify_level, write_folder
from onlyworlds.http import Response

WORLD = {"id": "w0000000-0000-7000-8000-000000000000", "name": "W"}
C1 = "c0000000-0000-7000-8000-000000000001"
C2 = "c0000000-0000-7000-8000-000000000002"
P1 = "p0000000-0000-7000-8000-000000000001"

MakeClient = Callable[..., Client]


def wire_char(eid: str, name: str, **kw: Any) -> dict[str, Any]:
    return {
        "id": eid,
        "type": "character",
        "name": name,
        "description": "",
        "species": [],
        "birth_date": None,
        "created_at": "2026-09-01T00:00:00Z",
        "updated_at": "2026-09-01T00:00:00Z",
        "change_seq": 7,
        **kw,
    }


def folders(
    tmp_path: Path, base: dict[str, list[dict[str, Any]]], edited: dict[str, list[dict[str, Any]]]
) -> tuple[Path, Path]:
    write_folder(tmp_path / "base", WORLD, base)
    write_folder(tmp_path / "edit", WORLD, edited)
    return tmp_path / "base", tmp_path / "edit"


def echo(overrides: Mapping[str, Any] | None = None) -> Callable[..., Response]:
    """A server that stores what it is sent (optionally storing something else for some fields)."""

    def handler(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> Response:
        sent = json.loads(body) if body else {}
        stored = {**sent, **(overrides or {})}
        return jresp(200, {"id": url.rstrip("/").rsplit("/", 1)[-1], **stored, "change_seq": 99})

    return handler


def test_plan_is_field_level_and_skips_server_fields(tmp_path: Path) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "Gelon"), wire_char(C2, "Hieron")]},
        {
            "character": [
                wire_char(
                    C1,
                    "Gelon",
                    description="Tyrant of Gela",
                    change_seq=8,
                    updated_at="later",
                    local_updated_at="2026-09-28T00:00:00Z",
                ),
                wire_char(C2, "Hieron"),
            ]
        },
    )
    plan = plan_push(base, edit)
    assert [(p.type, p.id, p.fields) for p in plan.patches] == [("character", C1, {"description": "Tyrant of Gela"})]
    assert not plan.unmatched


def test_plan_cleared_shapes_and_string_empty_is_unset(tmp_path: Path) -> None:
    b = wire_char(C1, "G", description="old", species=["s1"], birth_date=5, x_tool="v", x_empty="")
    e = {k: v for k, v in b.items() if k not in ("description", "species", "birth_date", "x_tool")}
    e["x_empty"] = None  # extension: "" -> null IS a change
    b2 = wire_char(C2, "H", description="")
    e2 = wire_char(C2, "H", description=None)  # text: "" -> null is NOT a change (string-empty-is-unset)
    base, edit = folders(tmp_path, {"character": [b, b2]}, {"character": [e, e2]})
    plan = plan_push(base, edit)
    assert len(plan.patches) == 1
    assert plan.patches[0].fields == {
        "x_empty": None,
        "description": "",
        "species": [],
        "birth_date": None,
        "x_tool": None,
    }


def test_plan_an_absent_multi_link_is_the_empty_list(tmp_path: Path) -> None:
    # A folder that leaves an empty multi-link out, planned against an export that writes it as [],
    # sends nothing: absent, [] and null are one empty list (folder spec, the unset shapes).
    b1 = wire_char(C1, "G", species=[])
    e1 = {k: v for k, v in b1.items() if k != "species"}
    b2 = wire_char(C2, "H", species=[], x_list=[])
    e2 = {k: v for k, v in b2.items() if k not in ("species", "x_list")}
    e2["species"] = None
    base, edit = folders(tmp_path, {"character": [b1, b2]}, {"character": [e1, e2]})
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C2, {"x_list": None})]  # an extension's [] is a value
    # and the other way round: an empty list in the folder against a baseline without the key
    base, edit = folders(tmp_path / "back", {"character": [e1]}, {"character": [b1]})
    assert plan_push(base, edit).patches == []


def test_atlas_link_spelling_reads_as_bare(tmp_path: Path) -> None:
    wire_pin = {"id": P1, "type": "pin", "name": "Pin", "map": "m1", "x": 1}
    atlas_pin = {"id": P1, "type": "pin", "name": "Pin", "map_id": "m1", "x": 2, "server_updated_at": "t"}
    base, edit = folders(tmp_path, {"pin": [wire_pin]}, {"pin": [atlas_pin]})
    plan = plan_push(base, edit)
    assert [p.fields for p in plan.patches] == [{"x": 2}]  # map_id == map: no destructive map:null, no map_id sent


def test_unmatched_membership_refused(tmp_path: Path, make_client: MakeClient) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C2, "B")]})
    with pytest.raises(ValueError, match="membership"):
        push(base, edit, client=make_client(FakeTransport()), log_path=tmp_path / "log.jsonl")


def test_created_by_is_never_sent(tmp_path: Path) -> None:
    """keel drops created_by on a write but still bumps change_seq: sending it rewrites the element for nothing."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", created_by="m-1"), wire_char(C2, "B", created_by="m-1")]},
        {"character": [wire_char(C1, "A"), wire_char(C2, "B2", created_by=None)]},
    )
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C2, {"name": "B2"})]


def test_the_served_trimmed_mark_is_never_sent(tmp_path: Path) -> None:
    """A file keeps x_served_trimmed as served, and keel refuses a write that carries it."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A"), wire_char(C2, "B")]},
        {
            "character": [
                wire_char(C1, "A", x_served_trimmed=["characters"]),
                wire_char(C2, "B2", x_served_trimmed=["narrator"]),
            ]
        },
    )
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C2, {"name": "B2"})]


def test_date_labels_are_never_sent(tmp_path: Path) -> None:
    """A body copied from the MCP server can carry date_labels, and keel refuses a write that carries it."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A"), wire_char(C2, "B")]},
        {
            "character": [
                wire_char(C1, "A", date_labels={"birth_date": "Year 3"}),
                wire_char(C2, "B2", date_labels={"birth_date": "Year 4"}),
            ]
        },
    )
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C2, {"name": "B2"})]


def test_changed_by_and_changed_via_are_never_sent(tmp_path: Path) -> None:
    """The last write's author and door are read-only like created_by, and every push restamps them."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", changed_by="m-1", changed_via="api"), wire_char(C2, "B", changed_via="mcp")]},
        {"character": [wire_char(C1, "A", changed_by=None, changed_via="declared"), wire_char(C2, "B2")]},
    )
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C2, {"name": "B2"})]


def test_changed_client_is_never_sent(tmp_path: Path) -> None:
    """The last write's client name is read-only like changed_via, and every push restamps it."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", changed_client="atlas"), wire_char(C2, "B", changed_client=None)]},
        {"character": [wire_char(C1, "A", changed_client="python"), wire_char(C2, "B2", changed_client="lantern")]},
    )
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C2, {"name": "B2"})]


def test_doors_are_never_sent(tmp_path: Path) -> None:
    """The door history is read-only like changed_client, restamped on every write and served to members only:
    a folder copy without it (a public export, an older pull) is no edit."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", doors={"atlas": "2026-10-29T14:31:07Z"}), wire_char(C2, "B")]},
        {"character": [wire_char(C1, "A"), wire_char(C2, "B2", doors={"python": "2026-10-29T15:00:00Z"})]},
    )
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C2, {"name": "B2"})]


def test_the_way_an_element_came_in_is_never_sent(tmp_path: Path) -> None:
    """``came_in`` is served to visitors alone: a visitor's copy laid over one of one's own is no edit by it."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A"), wire_char(C2, "B")]},
        {"character": [wire_char(C1, "A", came_in="seat"), wire_char(C2, "B2", came_in="before")]},
    )
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C2, {"name": "B2"})]


def test_push_patch_carries_the_write_headers(tmp_path: Path) -> None:
    """The push's PATCH is an element write: it names the client and, for an agent, declares it."""
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    t = FakeTransport(handler=echo())
    push(base, edit, client=Client("ow_w_testkey", "1234", transport=t), log_path=tmp_path / "a.jsonl", workers=1)
    assert (t.calls[-1].headers.get("X-OW-Client"), t.calls[-1].headers.get("X-OW-Agent")) == ("python", None)
    t.calls.clear()
    agent = Client("ow_w_testkey", "1234", transport=t, client="toolkit", agent=True)
    push(base, edit, client=agent, log_path=tmp_path / "b.jsonl", workers=1)
    assert (t.calls[-1].headers.get("X-OW-Client"), t.calls[-1].headers.get("X-OW-Agent")) == ("toolkit", "1")


def test_atlas_local_only_fields_stay_home(tmp_path: Path) -> None:
    """Atlas's ATLAS_LOCAL_ONLY_FIELDS never reach the wire; its wire extensions (atlas_color...) do."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A")]},
        {
            "character": [
                wire_char(
                    C1,
                    "A",
                    atlas_aliases=["Al"],
                    atlas_page_pub=True,
                    atlas_told={"event": C2, "length": 12, "print": "1a2b3c"},
                    atlas_hidden_shown_online=False,
                    atlas_baseline_unknown=True,
                    atlas_color="#fff",
                )
            ]
        },
    )
    plan = plan_push(base, edit)
    assert [(p.id, p.fields) for p in plan.patches] == [(C1, {"atlas_color": "#fff"})]


def test_generic_pair_is_sent_whole(tmp_path: Path) -> None:
    """keel 422s a PATCH that carries one half of a generic link ("must be set together")."""
    m1 = "m0000000-0000-7000-8000-000000000001"

    def pin(eid: str, et: str) -> dict[str, Any]:
        return {"id": P1, "type": "pin", "name": "p", "map": m1, "element_type": et, "element_id": eid}

    base, edit = folders(tmp_path, {"pin": [pin(C1, "character")]}, {"pin": [pin(C2, "character")]})
    assert plan_push(base, edit).patches[0].fields == {"element_id": C2, "element_type": "character"}
    base, edit = folders(tmp_path / "2", {"pin": [pin(C1, "character")]}, {"pin": [pin(C1, "creature")]})
    assert plan_push(base, edit).patches[0].fields == {"element_type": "creature", "element_id": C1}


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "invalid_credentials"),
        (401, "key_revoked"),
        (429, "rate_limited"),
        (403, "permission_error"),
        (403, "guest_not_supported"),
        (403, "a_code_keel_adds_later"),
    ],
)
def test_a_refused_key_stops_the_run(tmp_path: Path, make_client: MakeClient, status: int, code: str) -> None:
    """A refused key refuses every later patch too: the run stops at the first."""
    chars = [wire_char(f"c0000000-0000-7000-8000-00000000000{i}", "A") for i in range(5)]
    edited = [{**c, "name": "B"} for c in chars]
    base, edit = folders(tmp_path, {"character": chars}, {"character": edited})
    t = FakeTransport(handler=lambda *_: jresp(status, {"error": {"code": code}}))
    log = tmp_path / "log.jsonl"
    res = push(base, edit, client=make_client(t), log_path=log, workers=1)
    assert len(t.calls) == 1 and res.attempted == 1 and res.aborted and str(status) in res.aborted
    t2 = FakeTransport(handler=echo())
    assert push(base, edit, client=make_client(t2), log_path=log, workers=1).ok == 5  # nothing was marked done


@pytest.mark.parametrize("code", ["not_author", "keeper_only", "review_by_another", "not_reader"])
def test_an_element_403_does_not_stop_the_run(tmp_path: Path, make_client: MakeClient, code: str) -> None:
    base, edit = folders(
        tmp_path, {"character": [wire_char(C1, "A"), wire_char(C2, "A")]},
        {"character": [wire_char(C1, "B"), wire_char(C2, "B")]},
    )  # fmt: skip
    t = FakeTransport(script=[jresp(403, {"error": {"code": code}})], handler=echo())
    res = push(base, edit, client=make_client(t), log_path=tmp_path / "log.jsonl", workers=1)
    assert (res.ok, len(res.failed), res.aborted) == (1, 1, None)


def test_429_then_success_honors_retry_after(tmp_path: Path, make_client: MakeClient, sleeps: list[float]) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    t = FakeTransport(script=[jresp(429, {"error": {}}, {"Retry-After": "7"})], handler=echo())
    res = push(base, edit, client=make_client(t), log_path=tmp_path / "log.jsonl", workers=1)
    assert (res.ok, res.retries, res.failed) == (1, 1, [])
    assert sleeps == [7.0]
    call = t.calls[-1]
    assert call.method == "PATCH" and call.url == f"https://www.onlyworlds.com/api/v2/character/{C1}/"
    assert call.body == {"name": "B"}
    assert call.headers["API-Key"] == "ow_w_testkey" and call.headers["API-Pin"] == "1234"
    assert call.headers["User-Agent"].startswith("onlyworlds-py/")


def test_503_server_busy_then_exception_then_success(
    tmp_path: Path, make_client: MakeClient, sleeps: list[float]
) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    busy = jresp(503, {"error": {"code": "server_busy"}}, {"retry-after": "5"})
    t = FakeTransport(script=[busy, TimeoutError("read timed out")], handler=echo())
    res = push(base, edit, client=make_client(t), log_path=tmp_path / "log.jsonl", workers=1)
    assert res.ok == 1 and res.retries == 2
    assert sleeps == [5.0, 2.0]  # Retry-After honored; then exponential backoff (base 1 * 2**1)
    rec = json.loads((tmp_path / "log.jsonl").read_text(encoding="utf-8"))
    assert rec["retry_reasons"] == ["503", "TimeoutError: read timed out"]


def test_gives_up_and_logs_failure(tmp_path: Path, make_client: MakeClient) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    t = FakeTransport(handler=lambda *a: jresp(502, {}))
    res = push(base, edit, client=make_client(t, attempts=3), log_path=tmp_path / "log.jsonl")
    assert res.ok == 0 and len(res.failed) == 1 and len(t.calls) == 3
    assert res.failed[0]["code"] == 502 and "gave up after 2 retries" in res.failed[0]["error"]


def test_4xx_is_not_retried(tmp_path: Path, make_client: MakeClient) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    t = FakeTransport(handler=lambda *a: jresp(422, {"error": {"param": "name"}}))
    res = push(base, edit, client=make_client(t), log_path=tmp_path / "log.jsonl")
    assert len(t.calls) == 1 and res.failed[0]["code"] == 422 and "param" in res.failed[0]["error"]


def test_mismatch_is_a_failure_and_is_retried_on_rerun(tmp_path: Path, make_client: MakeClient) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", birth_date=None)]},
        {"character": [wire_char(C1, "A", birth_date=12)]},
    )
    t = FakeTransport(handler=echo({"birth_date": 1}))  # the server stored something else
    log = tmp_path / "log.jsonl"
    res = push(base, edit, client=make_client(t), log_path=log)
    assert res.ok == 0 and res.failed[0]["mismatch_fields"] == ["birth_date"]
    t2 = FakeTransport(handler=echo())
    res2 = push(base, edit, client=make_client(t2), log_path=log)
    assert res2.already_done == 0 and res2.ok == 1  # a mismatch never counts as landed


def test_rerun_skips_what_landed_but_not_a_new_edit(tmp_path: Path, make_client: MakeClient) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A"), wire_char(C2, "B")]},
        {"character": [wire_char(C1, "A2"), wire_char(C2, "B2")]},
    )
    log = tmp_path / "log.jsonl"
    t = FakeTransport(script=[jresp(200, {"name": "A2"})], handler=lambda *a: jresp(500, {}))
    res = push(base, edit, client=make_client(t, attempts=1), log_path=log, workers=1)
    assert (res.ok, len(res.failed)) == (1, 1)

    t2 = FakeTransport(handler=echo())
    res2 = push(base, edit, client=make_client(t2), log_path=log)
    assert (res2.already_done, res2.attempted, res2.ok) == (1, 1, 1)
    assert [c.url.rsplit("/", 2)[-2] for c in t2.calls] == [C2]

    # the same element edited again: a different patch, so it is sent again
    edit3 = tmp_path / "edit3"
    write_folder(edit3, WORLD, {"character": [wire_char(C1, "A3"), wire_char(C2, "B2")]})
    t3 = FakeTransport(handler=echo())
    res3 = push(base, edit3, client=make_client(t3), log_path=log)
    assert (res3.already_done, res3.ok) == (1, 1)
    assert t3.calls[0].body == {"name": "A3"}


def test_reads_original_log_format(tmp_path: Path, make_client: MakeClient) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    log = tmp_path / "log.jsonl"
    log.write_text(json.dumps({"id": C1, "type": "character", "code": 200, "mismatch": False, "retries": 0}) + "\n")
    res = push(base, edit, client=make_client(FakeTransport()), log_path=log)
    assert res.already_done == 1 and res.attempted == 0


def test_dry_run_and_key_pin_parameters(tmp_path: Path) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    res = push(base, edit, api_key="k", pin="p", log_path=tmp_path / "log.jsonl", dry_run=True)
    assert res.planned == 1 and res.attempted == 0 and not (tmp_path / "log.jsonl").exists()
    with pytest.raises(ValueError, match="client"):
        push(base, edit, log_path=tmp_path / "log.jsonl")


# origin is a world's birth line, written once: a push sets it only on a first
# fill from a folder made elsewhere, never from a folder exported from the same world, and never over
# a first import.
NO_ORIGIN = {"source": None, "producer": None}
PRODUCER = {"tool": "converter", "version": "1.0", "input": "notes"}
ELSEWHERE = {"server": "https://www.onlyworlds.com", "world": "x0000000-0000-7000-8000-000000000009", "at": "a"}
HERE = {**ELSEWHERE, "world": WORLD["id"]}
ABSENT = object()


def _origin_push(tmp_path: Path, served: Any, folder_keys: Mapping[str, Any]) -> tuple[Any, list[Any]]:
    """Push one element edit to a world serving ``served`` as its origin (``ABSENT``: no key);
    the folder's world.json carries ``folder_keys``. The result and the world calls made."""
    write_folder(tmp_path / "base", WORLD, {"character": [wire_char(C1, "A")]})
    write_folder(tmp_path / "edit", {**WORLD, **folder_keys}, {"character": [wire_char(C1, "B")]})
    elements = echo()

    def handler(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> Response:
        if not url.endswith("/world/"):
            return elements(method, url, headers, body)
        world: dict[str, Any] = {**WORLD} if served is ABSENT else {**WORLD, "origin": served}
        if method == "PATCH":
            sent = json.loads(body or b"{}")
            world["origin"] = {"source": sent.get("source"), "producer": sent.get("producer")}
        return jresp(200, world)

    t = FakeTransport(handler=handler)
    res = push(
        tmp_path / "base",
        tmp_path / "edit",
        client=Client("ow_w_testkey", "1234", transport=t),
        log_path=tmp_path / "a.jsonl",
        workers=1,
    )
    assert res.ok == 1 and not res.failed
    return res, [(c.method, c.body) for c in t.calls if c.url.endswith("/world/")]


@pytest.mark.parametrize(
    "folder_keys",
    [
        {"source": ELSEWHERE, "producer": PRODUCER, "origin": NO_ORIGIN},  # exported from another world
        {"producer": PRODUCER},  # a converter's first output: no source line at all
    ],
)
def test_a_first_fill_sets_the_worlds_origin(tmp_path: Path, folder_keys: dict[str, Any]) -> None:
    res, calls = _origin_push(tmp_path, NO_ORIGIN, folder_keys)
    sent = {"source": folder_keys.get("source"), "producer": PRODUCER}
    assert calls == [("GET", None), ("PATCH", sent)]  # only the two keys: never origin, never the folder's own
    assert res.origin == sent


def test_a_push_never_writes_over_a_first_import(tmp_path: Path) -> None:
    res, calls = _origin_push(tmp_path, {"source": None, "producer": PRODUCER}, {"source": ELSEWHERE})
    assert calls == [("GET", None)] and res.origin is None


def test_a_push_never_sets_origin_from_the_same_worlds_export(tmp_path: Path) -> None:
    res, calls = _origin_push(tmp_path, NO_ORIGIN, {"source": HERE, "producer": PRODUCER, "origin": NO_ORIGIN})
    assert calls == [("GET", None)] and res.origin is None


def test_a_server_that_serves_no_origin_is_sent_none(tmp_path: Path) -> None:
    res, calls = _origin_push(tmp_path, ABSENT, {"source": ELSEWHERE, "producer": PRODUCER})
    assert calls == [("GET", None)] and res.origin is None


def test_a_contributors_push_is_not_failed_by_the_owners_origin(tmp_path: Path) -> None:
    write_folder(tmp_path / "base", WORLD, {"character": [wire_char(C1, "A")]})
    write_folder(
        tmp_path / "edit", {**WORLD, "source": ELSEWHERE, "producer": PRODUCER}, {"character": [wire_char(C1, "B")]}
    )
    elements = echo()

    def handler(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> Response:
        if not url.endswith("/world/"):
            return elements(method, url, headers, body)
        if method == "PATCH":
            err = {"type": "permission_error", "code": "owner_only", "message": "Only the owner.", "param": None}
            return jresp(403, {"error": err})
        return jresp(200, {**WORLD, "origin": NO_ORIGIN})

    t = FakeTransport(handler=handler)
    res = push(
        tmp_path / "base",
        tmp_path / "edit",
        client=Client("ow_w_testkey", "1234", transport=t),
        log_path=tmp_path / "a.jsonl",
        workers=1,
    )
    assert res.ok == 1 and not res.failed and res.origin is None  # the element landed; origin was not its to set
    logged = [json.loads(line) for line in (tmp_path / "a.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(r.get("type") == "world" and r.get("skipped") == "owner_only" for r in logged)


def test_client_never_sends_world() -> None:
    c = Client("k", transport=FakeTransport())
    with pytest.raises(ValueError, match="world"):
        c.request("PATCH", "character/x/", {"world": "w", "name": "n"})
    assert "k" not in repr(c)


def test_verify_level(tmp_path: Path) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    assert len(verify_level(base, edit).patches) == 1
    fresh = tmp_path / "fresh"
    write_folder(fresh, WORLD, {"character": [wire_char(C1, "B", change_seq=100, updated_at="now")]})
    assert verify_level(fresh, edit).patches == []


def test_a_value_keel_would_store_as_another_is_not_pushed(tmp_path: Path, make_client: MakeClient) -> None:
    """A folder holding 2.5 in an integer field: keel would store 2 with a 200, so push refuses it locally."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A"), wire_char(C2, "A")]},
        {"character": [wire_char(C1, "B"), wire_char(C2, "A", birth_date=2.5)]},
    )
    t = FakeTransport(handler=echo())
    res = push(base, edit, client=make_client(t), log_path=tmp_path / "log.jsonl", workers=1)
    assert res.ok == 1 and len(res.failed) == 1 and "birth_date" in res.failed[0]["error"]
    assert [c.url.rsplit("/", 2)[-2] for c in t.calls] == [C1]


PROPOSAL_ID = "019a0000-0000-7000-8000-0000000000aa"


def held(*ids: str) -> Callable[..., Response]:
    """A world that takes an AI seat's writes as proposals answers these ids 202."""
    stored = echo()

    def handler(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> Response:
        eid = url.rstrip("/").rsplit("/", 1)[-1]
        if eid in ids:
            return jresp(202, {"proposal": {"id": PROPOSAL_ID, "element_id": eid, "state": "open"}})
        return stored(method, url, headers, body)

    return handler


def test_a_202_is_proposed_counted_apart_and_never_pushed(tmp_path: Path, make_client: MakeClient) -> None:
    base, edit = folders(
        tmp_path, {"character": [wire_char(C1, "A"), wire_char(C2, "A")]},
        {"character": [wire_char(C1, "B"), wire_char(C2, "B")]},
    )  # fmt: skip
    log = tmp_path / "log.jsonl"
    failures: list[dict[str, Any]] = []
    t = FakeTransport(handler=held(C1))
    res = push(base, edit, client=make_client(t), log_path=log, workers=1, on_failure=failures.append)
    assert (res.attempted, res.ok, res.proposed, res.failed, res.aborted) == (2, 1, 1, [], None)
    assert failures == [] and len(t.calls) == 2  # one PATCH each: a 202 is never retried
    recs = {r["id"]: r for r in map(json.loads, log.read_text(encoding="utf-8").splitlines())}
    assert (recs[C1]["code"], recs[C1]["proposal"], recs[C1]["mismatch"]) == (202, PROPOSAL_ID, False)
    assert "proposal" not in recs[C2]


def test_a_rerun_never_proposes_the_same_patch_twice(tmp_path: Path, make_client: MakeClient) -> None:
    base, edit = folders(tmp_path, {"character": [wire_char(C1, "A")]}, {"character": [wire_char(C1, "B")]})
    log = tmp_path / "log.jsonl"
    assert push(base, edit, client=make_client(FakeTransport(handler=held(C1))), log_path=log).proposed == 1
    t2 = FakeTransport(handler=echo())
    res2 = push(base, edit, client=make_client(t2), log_path=log)
    assert (res2.already_proposed, res2.already_done, res2.attempted, res2.proposed) == (1, 0, 0, 0)
    assert t2.calls == []
    # an edited patch is a new one, so it is sent
    edit2 = tmp_path / "edit2"
    write_folder(edit2, WORLD, {"character": [wire_char(C1, "C")]})
    t3 = FakeTransport(handler=echo())
    res3 = push(base, edit2, client=make_client(t3), log_path=log)
    assert (res3.already_proposed, res3.ok) == (0, 1)


def test_an_element_hidden_only_in_the_folder_is_withheld(tmp_path: Path, make_client: MakeClient) -> None:
    # keel takes the hidden mark only by its own route: a patch would edit a visible element
    # (as ruled)
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "Gelon"), wire_char(C2, "Hieron")]},
        {
            "character": [
                wire_char(C1, "Gelon", description="Tyrant of Gela", hidden=True),
                wire_char(C2, "Hieron", description="Of Syracuse"),
            ]
        },
    )
    plan = plan_push(base, edit)
    assert plan.hidden == [C1]
    assert [p.id for p in plan.patches] == [C2]
    assert not plan.unmatched
    t = FakeTransport(handler=echo())
    res = push(base, edit, client=make_client(t), log_path=tmp_path / "log.jsonl")
    assert res.hidden == [C1]
    assert res.ok == 1 and not res.failed
    assert not [c for c in t.calls if C1 in c.url]
    assert [c.method for c in t.calls if C2 in c.url].count("PATCH") == 1


def test_an_element_hidden_on_both_sides_patches_as_usual(tmp_path: Path) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "Gelon", hidden=True)]},
        {"character": [wire_char(C1, "Gelon", description="Tyrant of Gela", hidden=True)]},
    )
    plan = plan_push(base, edit)
    assert plan.hidden == []
    assert [(p.id, p.fields) for p in plan.patches] == [(C1, {"description": "Tyrant of Gela"})]
    t = FakeTransport(handler=echo())
    res = push(base, edit, client=Client("ow_w_k", "1", transport=t), log_path=tmp_path / "log.jsonl")
    assert res.ok == 1 and [c.body for c in t.calls if c.method == "PATCH"] == [{"description": "Tyrant of Gela"}]


def test_a_patch_never_carries_the_mark_even_when_the_folder_unhid_it(tmp_path: Path) -> None:
    """An update's ``hidden`` is dropped by keel (only a create takes it): the mark moves only by its own route."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "Gelon", hidden=True)]},
        {"character": [wire_char(C1, "Gelon", description="Tyrant of Gela", hidden=False)]},
    )
    t = FakeTransport(handler=echo())
    push(base, edit, client=Client("ow_w_k", "1", transport=t), log_path=tmp_path / "log.jsonl")
    assert [c.body for c in t.calls if c.method == "PATCH"] == [{"description": "Tyrant of Gela"}]


def test_a_push_creates_nothing_so_a_hidden_element_new_to_the_server_is_never_sent(tmp_path: Path) -> None:
    """keel takes the mark on a create, but a push is a PATCH loop: an element only in the folder
    is ``only_in_folder``, never created (``Client.create``/``upsert``/``bulk`` send the mark)."""
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C2, "Hieron")]},
        {"character": [wire_char(C1, "Gelon", hidden=True), wire_char(C2, "Hieron", description="Of Syracuse")]},
    )
    plan = plan_push(base, edit)
    assert (plan.only_in_folder, plan.hidden) == ([C1], [])
    t = FakeTransport(handler=echo())
    push(base, edit, client=Client("ow_w_k", "1", transport=t), log_path=tmp_path / "log.jsonl", allow_unmatched=True)
    assert not [c for c in t.calls if C1 in c.url or (c.body and "hidden" in json.dumps(c.body))]


K1 = "k0000000-0000-7000-8000-000000000001"


def message(**kw: Any) -> dict[str, Any]:
    return wire_char(C1, "Supper", type="narrative", supertype="Message", story="At eight.", **kw)


def pushed(tmp_path: Path, make_client: MakeClient, base: Any, edit: Any) -> tuple[Any, Any, list[Any]]:
    b, e = folders(tmp_path, {"narrative": [base]}, {"narrative": [edit]})
    t = FakeTransport(handler=echo())
    result = push(b, e, client=make_client(t), log_path=tmp_path / "log.jsonl")
    assert not result.failed
    return plan_push(b, e), result, [c.body for c in t.calls]


KEPT = f"kept the room mark on narrative Supper ({C1}), which the folder no longer has"


@pytest.mark.parametrize("mark", ["letter", 7, False, ["a"], {"of": "a room"}])
def test_a_room_mark_the_folder_lost_is_not_sent_and_is_named(
    tmp_path: Path, make_client: MakeClient, mark: Any
) -> None:
    """The key lost alone: nothing is sent, and the report names the element."""
    plan, result, bodies = pushed(tmp_path, make_client, message(x_room_of=mark), message())
    assert bodies == [] and plan.patches == [] and result.planned == 0
    assert plan.room_mark_kept == [C1] and not plan.unmatched
    assert result.notes == [KEPT]
    dry = push(tmp_path / "base", tmp_path / "edit", log_path=tmp_path / "dry.jsonl", dry_run=True)
    assert dry.notes == [KEPT], "a dry run says it too"


def test_a_lost_room_mark_beside_a_real_change_sends_the_change_alone(tmp_path: Path, make_client: MakeClient) -> None:
    base = message(x_room_of="letter", x_mood="grim")
    plan, result, bodies = pushed(tmp_path, make_client, base, message(description="Come early."))
    # another extension key the folder lost is cleared as before
    assert bodies == [{"description": "Come early.", "x_mood": None}]
    assert plan.room_mark_kept == [C1] and result.ok == 1 and result.notes == [KEPT]


@pytest.mark.parametrize("empty", [None, ""])
def test_a_room_mark_emptied_in_the_folder_is_sent(tmp_path: Path, make_client: MakeClient, empty: Any) -> None:
    plan, result, bodies = pushed(tmp_path, make_client, message(x_room_of="letter"), message(x_room_of=empty))
    assert bodies == [{"x_room_of": empty}]
    assert plan.room_mark_kept == [] and result.notes == []


def test_an_element_that_never_had_a_room_mark_is_not_named(tmp_path: Path, make_client: MakeClient) -> None:
    plan, result, bodies = pushed(tmp_path, make_client, message(), message(description="Come early."))
    assert bodies == [{"description": "Come early."}]
    assert plan.room_mark_kept == [] and result.notes == []


def lens(notes: Any, **x: Any) -> dict[str, Any]:
    """A lens Construct whose x_lens holds `notes` (left out of x_lens when `notes` is ...)."""
    x_lens: dict[str, Any] = {"depth": 1, **x}
    if notes is not ...:
        x_lens["notes"] = notes
    return {"id": K1, "type": "construct", "name": "The spine", "supertype": "Lens", "x_lens": x_lens}


def test_plan_sends_a_lens_note_removed_since_the_baseline_as_null(tmp_path: Path) -> None:
    # The server keeps a note a write leaves out, and removes one only when its key is sent with null: a note
    # the baseline held and the folder no longer does was removed by the person, so it goes as null.
    base, edit = folders(tmp_path, {"construct": [lens({C1: "a", C2: "b"})]}, {"construct": [lens({C1: "a2"})]})
    (patch,) = plan_push(base, edit).patches
    assert patch.fields == {"x_lens": {"depth": 1, "notes": {C1: "a2", C2: None}}}


def test_plan_sends_no_null_for_a_note_the_baseline_never_held(tmp_path: Path) -> None:
    # A note the folder adds goes as sent; one neither copy holds (not served at the pull) is never named.
    base, edit = folders(tmp_path, {"construct": [lens({C1: "a"})]}, {"construct": [lens({C1: "a", C2: "c"}, depth=2)]})
    (patch,) = plan_push(base, edit).patches
    assert patch.fields == {"x_lens": {"depth": 2, "notes": {C1: "a", C2: "c"}}}


def test_plan_nulls_every_baseline_note_when_the_folder_drops_notes(tmp_path: Path) -> None:
    base, edit = folders(tmp_path, {"construct": [lens({C1: "a", C2: "b"})]}, {"construct": [lens(..., depth=2)]})
    (patch,) = plan_push(base, edit).patches
    assert patch.fields == {"x_lens": {"depth": 2, "notes": {C1: None, C2: None}}}


def test_plan_leaves_an_unchanged_lens_alone(tmp_path: Path) -> None:
    base, edit = folders(tmp_path, {"construct": [lens({C1: "a"})]}, {"construct": [lens({C1: "a"})]})
    assert plan_push(base, edit).patches == []


# The seal: a copy served to a reader who is not served all of the world may carry ``left_out_seal``, an
# opaque string sealing the link ids that copy left out. A write that sends it back keeps those ids. It is
# never diffed; each PATCH carries the baseline's seal, the read the folder's values came from.
SEAL_OLD = "AAECAwQFBgcICQoLDA0ODw"
SEAL_NEW = "EBESExQVFhcYGRobHB0eHw"


def patch_bodies(base: Path, edit: Path, tmp_path: Path, overrides: Mapping[str, Any] | None = None) -> list[Any]:
    t = FakeTransport(handler=echo(overrides))
    res = push(base, edit, client=Client("ow_w_k", "1", transport=t), log_path=tmp_path / "seal.jsonl", workers=1)
    assert res.failed == [] and res.ok == len([c for c in t.calls if c.method == "PATCH"])
    return [c.body for c in t.calls if c.method == "PATCH"]


def test_a_patch_carries_the_baselines_seal(tmp_path: Path) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", left_out_seal=SEAL_OLD)]},
        {"character": [wire_char(C1, "A", description="Tyrant of Gela", left_out_seal=SEAL_OLD)]},
    )
    assert patch_bodies(base, edit, tmp_path) == [{"description": "Tyrant of Gela", "left_out_seal": SEAL_OLD}]


def test_a_baseline_without_a_seal_sends_none(tmp_path: Path) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A")]},
        {"character": [wire_char(C1, "A", description="Tyrant of Gela", left_out_seal=SEAL_NEW)]},
    )
    assert patch_bodies(base, edit, tmp_path) == [{"description": "Tyrant of Gela"}]


def test_a_seal_that_differs_alone_is_no_change(tmp_path: Path) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", left_out_seal=SEAL_OLD), wire_char(C2, "B", left_out_seal=SEAL_OLD)]},
        {"character": [wire_char(C1, "A", left_out_seal=SEAL_NEW), wire_char(C2, "B")]},
    )
    assert plan_push(base, edit).patches == []
    assert patch_bodies(base, edit, tmp_path) == []


def test_the_baselines_seal_is_sent_never_the_folders(tmp_path: Path) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", left_out_seal=SEAL_OLD)]},
        {"character": [wire_char(C1, "A2", left_out_seal=SEAL_NEW)]},
    )
    (patch,) = plan_push(base, edit).patches
    assert patch.fields == {"name": "A2"}
    assert patch_bodies(base, edit, tmp_path) == [{"name": "A2", "left_out_seal": SEAL_OLD}]


@pytest.mark.parametrize("seal", ["", None, 7, ["x"], {"s": "x"}, True])
def test_a_seal_that_is_not_a_string_or_is_empty_is_not_sent(tmp_path: Path, seal: Any) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", left_out_seal=seal)]},
        {"character": [wire_char(C1, "A", description="Tyrant of Gela", left_out_seal=seal)]},
    )
    assert patch_bodies(base, edit, tmp_path) == [{"description": "Tyrant of Gela"}]


@pytest.mark.parametrize("answer", [{"left_out_seal": SEAL_NEW}, {"left_out_seal": None}])
def test_the_read_back_never_compares_the_seal(tmp_path: Path, answer: dict[str, Any]) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", left_out_seal=SEAL_OLD)]},
        {"character": [wire_char(C1, "A", description="Tyrant of Gela", left_out_seal=SEAL_OLD)]},
    )
    assert patch_bodies(base, edit, tmp_path, answer) == [{"description": "Tyrant of Gela", "left_out_seal": SEAL_OLD}]


def test_verify_level_never_reports_the_seal(tmp_path: Path) -> None:
    base, edit = folders(
        tmp_path,
        {"character": [wire_char(C1, "A", left_out_seal=SEAL_OLD)]},
        {"character": [wire_char(C1, "B", left_out_seal=SEAL_OLD)]},
    )
    assert len(verify_level(base, edit).patches) == 1  # the name changed: not level
    fresh = tmp_path / "fresh"
    write_folder(fresh, WORLD, {"character": [wire_char(C1, "B", change_seq=100, left_out_seal=SEAL_NEW)]})
    assert verify_level(fresh, edit).patches == []
    write_folder(tmp_path / "fresh2", WORLD, {"character": [wire_char(C1, "B", change_seq=101)]})
    assert verify_level(tmp_path / "fresh2", edit).patches == []
