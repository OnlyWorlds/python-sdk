"""The typed client calls: what each sends, what it returns, and how it fails. Scripted HTTP, no network."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Mapping
from typing import Any

import pytest
from conftest import FakeTransport, jresp

from onlyworlds import ApiError, Client, PreconditionFailed, Response, parse_retry_after, sanitize_payload, uuid7

ID = "018f0000-0000-7000-8000-000000000001"
V7 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
MakeClient = Callable[..., Client]


def env(status: int, etype: str, code: str, headers: dict[str, str] | None = None) -> Any:
    body = {"error": {"type": etype, "code": code, "message": code, "param": None, "doc_url": f"https://x/{code}"}}
    return jresp(status, body, headers)


# --- what each call sends ----------------------------------------


def test_each_call_uses_its_verb_path_and_no_world(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *a: jresp(200, {"id": ID, "name": "K"}))
    c = make_client(t)
    c.get("character", ID)
    c.upsert("character", ID, {"name": "K"})
    c.patch("character", ID, {"name": "K2"})
    c.edit_links("character", ID, "friends", add=["a"], remove=["b"])
    assert [(x.method, x.url.removeprefix("https://www.onlyworlds.com/api/v2/")) for x in t.calls] == [
        ("GET", f"character/{ID}/"),
        ("PUT", f"character/{ID}/"),
        ("PATCH", f"character/{ID}/"),
        ("POST", f"character/{ID}/links/friends"),
    ]
    assert t.calls[3].body == {"add": ["a"], "remove": ["b"]}
    assert t.calls[0].headers["API-Key"] == "ow_w_testkey" and t.calls[1].headers["API-Pin"] == "1234"


def test_delete_is_204_and_returns_none(make_client: MakeClient) -> None:
    t = FakeTransport(script=[Response(204, b"", {})])
    assert make_client(t).delete("character", ID) is None  # type: ignore[func-returns-value]  # the 204 returns None
    assert (t.calls[0].method, t.calls[0].url.endswith(f"character/{ID}/")) == ("DELETE", True)


def test_writes_strip_what_the_api_rejects_and_keep_extensions(make_client: MakeClient) -> None:
    read_body = {
        "id": ID, "name": "K", "type": "character", "world": "w", "created_at": "a", "updated_at": "b",
        "change_seq": 4, "created_by": None, "x_tool_state": {"keep": [1]}, "atlas_note": "n",
    }  # fmt: skip
    t = FakeTransport(handler=lambda *a: jresp(200, {"id": ID, "name": "K"}))
    c = make_client(t)
    c.upsert("character", ID, read_body)
    c.patch("character", ID, read_body)
    for call in t.calls:
        assert set(call.body) == {"id", "name", "created_by", "x_tool_state", "atlas_note"}
    assert sanitize_payload({"world": 1, "name": "n"}) == {"name": "n"}


def test_list_query_is_built_not_concatenated(make_client: MakeClient) -> None:
    t = FakeTransport(script=[jresp(200, {"data": [], "has_more": False, "next_cursor": None})])
    make_client(t).list_page(
        "character", limit=5, cursor="a b&c=1", expand=["friends", "location"], fields=["name"],
        filter={"name__icontains": "x y", "supertype": "s"},
    )  # fmt: skip
    q = t.calls[0].url.split("?", 1)[1]
    assert q == "limit=5&cursor=a%20b%26c%3D1&expand=friends,location&fields=name&name__icontains=x%20y&supertype=s"


def test_backlinks_sends_its_path_and_query(make_client: MakeClient) -> None:
    page = {"data": [], "has_more": False, "next_cursor": None, "counts": {}, "total": 0}
    t = FakeTransport(handler=lambda *a: jresp(200, page))
    c = make_client(t)
    assert c.backlinks("location", ID) == page
    c.backlinks(
        "location", ID, source_type="character", field="location", fields=["name", "supertype"],
        limit=5, cursor="a b", view_as="public",
    )  # fmt: skip
    paths = [call.url.split("/api/v2/", 1)[1] for call in t.calls]
    assert paths[0] == f"location/{ID}/backlinks?limit={c.page_size}"
    assert paths[1] == (
        f"location/{ID}/backlinks?source_type=character&field=location&fields=name,supertype&limit=5&cursor=a%20b&as=public"
    )
    with pytest.raises(ValueError):
        c.backlinks("location", "a/b")


def test_a_filter_with_an_empty_value_is_sent_as_key_equals(make_client: MakeClient) -> None:
    # keel reads an empty filter value as a filter of its own (0.89.1); outside ``filter`` an empty value is not sent.
    t = FakeTransport(handler=lambda *a: jresp(200, {"data": [], "has_more": False, "next_cursor": None}))
    c = make_client(t)
    c.list_page("narrative", limit=5, filter={"characters": "", "supertype": ""})
    list(c.iter_elements("location", limit=5, filter={"parent_location": ""}))
    c.list_page("character", limit=5, cursor="", filter={"name__icontains": "a"})
    queries = [x.url.split("?", 1)[1] for x in t.calls]
    assert queries == ["limit=5&characters=&supertype=", "limit=5&parent_location=", "limit=5&name__icontains=a"]


def test_view_as_is_sent_as_as_on_get_and_list_and_only_when_given(make_client: MakeClient) -> None:
    page = {"data": [], "has_more": False, "next_cursor": None}
    t = FakeTransport(handler=lambda *a: jresp(200, {"id": ID, "name": "K", **page}))
    c = make_client(t)
    c.list_page("character", limit=5, filter={"supertype": "s"}, view_as="public")
    list(c.iter_elements("character", limit=5, view_as=ID))
    c.get("character", ID, fields=["name"], view_as="public")
    c.list_page("character", limit=5)
    c.get("character", ID)
    queries = [x.url.split("?", 1)[1] if "?" in x.url else "" for x in t.calls]
    assert queries == [
        "limit=5&supertype=s&as=public",
        f"limit=5&as={ID}",
        "fields=name&as=public",
        "limit=5",
        "",
    ]


def test_default_page_size_is_the_clients(make_client: MakeClient) -> None:
    t = FakeTransport(script=[jresp(200, {"data": [], "has_more": False, "next_cursor": None})])
    make_client(t).list_page("map")
    assert t.calls[0].url.endswith("map/?limit=100")


def test_iter_elements_follows_the_cursor_and_refuses_a_missing_one(make_client: MakeClient) -> None:
    pages = [
        jresp(200, {"data": [{"id": "1"}], "has_more": True, "next_cursor": "C1"}),
        jresp(200, {"data": [{"id": "2"}], "has_more": False, "next_cursor": None}),
    ]
    t = FakeTransport(script=list(pages))
    assert [e["id"] for e in make_client(t).iter_elements("character")] == ["1", "2"]
    assert t.calls[1].url.endswith("cursor=C1") or "cursor=C1" in t.calls[1].url
    broken = FakeTransport(script=[jresp(200, {"data": [], "has_more": True, "next_cursor": None})])
    with pytest.raises(ValueError, match="has_more without next_cursor"):
        list(make_client(broken).iter_elements("character"))


def test_path_segments_are_checked(make_client: MakeClient) -> None:
    c = make_client(FakeTransport())
    refused: tuple[Callable[[], object], ...] = (
        lambda: c.get("character/../world", ID),
        lambda: c.get("character", "x/y"),
        lambda: c.get("Character", ID),
        lambda: c.edit_links("character", ID, "a?b", add=[]),
        lambda: c.list_page("a b"),
        lambda: c.draught("x/y"),
        lambda: c.world_lenses("w/1"),
        lambda: c.get("character", "abc\n"),
        lambda: c.get("character\n", ID),
    )
    for call in refused:
        with pytest.raises(ValueError, match="path segment"):
            call()


def test_every_request_path_is_built_from_checked_segments() -> None:
    """A caller's string never changes which route is asked: every value in a path the client
    builds comes from ``_segment`` (refused before the wire when it is not one segment) or from
    ``quote``, or is the query string. Read from the source, so a new route joins the scan."""
    import ast
    import pathlib

    import onlyworlds.http as http

    tree = ast.parse(pathlib.Path(http.__file__).read_text(encoding="utf-8"))
    sends = {"call", "send", "_element_write"}
    seen = 0
    raw: list[str] = []

    def safe_names(fn: ast.AST) -> set[str]:
        out = {"query"}
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                f = node.value.func
                name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
                if name in ("_segment", "_proposals_path"):
                    out |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        return out

    def check(expr: ast.AST, ok: set[str], where: int) -> None:
        if isinstance(expr, ast.JoinedStr):
            for v in expr.values:
                if isinstance(v, ast.FormattedValue):
                    inner = v.value
                    if isinstance(inner, ast.Name) and inner.id in ok:
                        continue
                    if isinstance(inner, ast.Call) and getattr(inner.func, "id", "") == "_segment":
                        continue
                    raw.append(f"line {where}: {ast.unparse(inner)}")
        elif isinstance(expr, ast.BinOp):
            check(expr.left, ok, where)
            right = expr.right
            if isinstance(right, ast.IfExp):  # the "?query" tail
                check(right.body, ok, where)
            else:
                check(right, ok, where)
        elif isinstance(expr, ast.Name):
            if expr.id not in ok | {"path"}:
                raw.append(f"line {where}: {expr.id}")
        elif isinstance(expr, ast.Call) and getattr(expr.func, "attr", "") == "_proposals_path":
            pass
        elif not isinstance(expr, ast.Constant):
            raw.append(f"line {where}: {ast.unparse(expr)}")

    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        ok = safe_names(fn)
        for node in ast.walk(fn):
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "path" for t in node.targets):
                seen += 1
                check(node.value, ok, node.lineno)
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in sends
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "self"
                and len(node.args) >= 2
            ):
                seen += 1
                check(node.args[1], ok, node.lineno)
    assert seen >= 30, f"found {seen} request paths; the scan lost its shape"
    assert raw == [], raw


# --- create, ids and idempotency ----------------------------------------


def test_create_mints_a_v7_id_only_when_missing_and_sends_an_idempotency_key(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *a: jresp(201, {"id": ID, "name": "K"}))
    c = make_client(t)
    c.create("character", {"name": "K"})
    c.create("character", {"name": "K", "id": "my-own-id"}, idempotency_key="k-1")
    assert V7.match(t.calls[0].body["id"])
    assert t.calls[1].body["id"] == "my-own-id"
    assert t.calls[1].headers["Idempotency-Key"] == "k-1"
    assert len(t.calls[0].headers["Idempotency-Key"]) == 36


def test_a_retried_create_repeats_the_same_id_and_key(make_client: MakeClient, sleeps: list[float]) -> None:
    t = FakeTransport(
        script=[env(503, "api_error", "server_busy", {"Retry-After": "5"})], handler=lambda *a: jresp(201, {"id": "x"})
    )
    make_client(t).create("character", {"name": "K"})
    assert len(t.calls) == 2 and sleeps == [5.0]
    assert t.calls[0].body["id"] == t.calls[1].body["id"]
    assert t.calls[0].headers["Idempotency-Key"] == t.calls[1].headers["Idempotency-Key"]


def test_uuid7_layout_and_order() -> None:
    a, b = uuid7(1_700_000_000_000), uuid7(1_700_000_000_001)
    assert V7.match(a) and V7.match(b) and a[:13] < b[:13]
    assert uuid7(0, rand=lambda n: b"\xff" * n).startswith("00000000-0000-7")
    with pytest.raises(ValueError):
        uuid7(-1)
    with pytest.raises(ValueError):
        uuid7(2**48)


# --- bulk and changes ----------------------------------------


def test_bulk_body_flag_key_and_replay(make_client: MakeClient) -> None:
    ok = {"errors": True, "items": [{"status": 201, "id": "a"}, {"status": 409, "error": {"code": "id_conflict"}}]}
    t = FakeTransport(script=[jresp(200, ok, {"idempotent-replay": "true"}), jresp(200, ok)])
    c = make_client(t)
    r = c.bulk([{"type": "character", "element": {"name": "A", "type": "character", "created_at": "x"}}], atomic=True,
               idempotency_key="b-1")  # fmt: skip
    assert r.errors and r.was_replay and r.items[1]["error"]["code"] == "id_conflict"
    sent = t.calls[0].body
    assert uuid.UUID(sent["items"][0]["element"].pop("id")).version == 5  # derived from your key "b-1"
    assert sent == {"items": [{"type": "character", "element": {"name": "A"}}], "atomic": True}
    assert t.calls[0].headers["Idempotency-Key"] == "b-1" and t.calls[0].url.endswith("/bulk/")
    assert c.bulk([]).was_replay is False


def test_bulk_create_only_is_sent_only_when_true(make_client: MakeClient) -> None:
    ok = {"errors": False, "items": [{"status": 201, "id": "a"}]}
    t = FakeTransport(script=[jresp(200, ok), jresp(200, ok), jresp(200, ok)])
    c = make_client(t)
    items = [{"type": "character", "element": {"id": "mine", "name": "A"}}]
    c.bulk(items, create_only=True)
    assert list(t.calls[-1].body) == ["items", "atomic", "create_only"] and t.calls[-1].body["create_only"] is True
    c.bulk(items)
    c.bulk(items, create_only=False)
    assert [list(call.body) for call in t.calls[-2:]] == [["items", "atomic"]] * 2
    sent = len(t.calls)
    for bad in ("true", 1, None):
        with pytest.raises(TypeError, match="create_only is True or False"):
            c.bulk(items, create_only=bad)  # type: ignore[arg-type]
    assert len(t.calls) == sent  # a refused create_only sends nothing


def test_bulk_resend_after_a_lost_answer_names_the_same_elements(make_client: MakeClient) -> None:
    """keel stores a bulk answer only after the batch commits: a 502 after the commit replays
    nothing, so an id-less item resent as id-less would be created twice. Ids given are kept."""
    ok = {"errors": False, "items": [{"status": 201}, {"status": 201}]}
    t = FakeTransport(script=[jresp(502, {}), jresp(200, ok)])
    item = {"name": "A"}
    make_client(t).bulk([{"type": "character", "element": item}, {"type": "character", "element": {"id": "c-1"}}])
    first, second = (call.body["items"] for call in t.calls)
    assert first == second and V7.match(first[0]["element"]["id"]) and first[1]["element"]["id"] == "c-1"
    assert item == {"name": "A"}  # the caller's dict is not touched


def test_your_key_with_the_same_elements_sends_the_same_body(make_client: MakeClient) -> None:
    """Calling again with your own Idempotency-Key must replay, not 409 idempotency_error (staging, 10-06)."""
    ok = {"errors": False, "items": [{"status": 201}, {"status": 201}]}
    t = FakeTransport(
        handler=lambda *_: jresp(200, ok) if _[0] == "POST" and _[1].endswith("/bulk/") else jresp(201, {})
    )
    c = make_client(t)
    items = [{"type": "character", "element": {"name": "A"}}, {"type": "character", "element": {"name": "B"}}]
    c.bulk(items, idempotency_key="k-1")
    c.bulk(items, idempotency_key="k-1")
    c.bulk(items, idempotency_key="k-2")
    c.create("character", {"name": "A"}, idempotency_key="k-1")
    c.create("character", {"name": "A"}, idempotency_key="k-1")
    one, two, other = (call.body["items"] for call in t.calls[:3])
    assert one == two and one[0]["element"]["id"] != one[1]["element"]["id"]
    assert other[0]["element"]["id"] != one[0]["element"]["id"]
    assert t.calls[3].body == t.calls[4].body


def test_rate_limited_429_is_never_retried(make_client: MakeClient, sleeps: list[float]) -> None:
    """keel's only v2 429 is the failed-PIN throttle: each retry is one more failure toward a locked key."""
    t = FakeTransport(script=[jresp(429, {"error": {"code": "rate_limited"}}, {"Retry-After": "900"})])
    with pytest.raises(ApiError) as e:
        make_client(t).get("character", "c-1")
    assert e.value.code == "rate_limited" and len(t.calls) == 1 and sleeps == []


def test_a_retry_after_past_the_cap_comes_back_at_once(make_client: MakeClient, sleeps: list[float]) -> None:
    """A daily limit's quota_exceeded can name hours: a try after the 120 s cap would be refused again."""
    t = FakeTransport(script=[jresp(429, {"error": {"code": "quota_exceeded"}}, {"Retry-After": "3600"})])
    with pytest.raises(ApiError) as e:
        make_client(t).call("POST", "/media/ticket")
    assert e.value.code == "quota_exceeded" and e.value.retry_after == 3600
    assert len(t.calls) == 1 and sleeps == []
    t = FakeTransport(script=[jresp(503, {"error": {"code": "server_busy"}}, {"Retry-After": "121"})])
    with pytest.raises(ApiError):
        make_client(t).get("character", "c-1")
    assert len(t.calls) == 1 and sleeps == []


def test_a_retry_after_inside_the_cap_is_waited_and_retried(make_client: MakeClient, sleeps: list[float]) -> None:
    """A limit counted over the last 24 hours can free a slot soon: a Retry-After the cap holds is waited."""
    ticket = {"ticket": "t", "upload_url": "https://upload.example/", "exp": 0}
    t = FakeTransport(
        script=[jresp(429, {"error": {"code": "quota_exceeded"}}, {"Retry-After": "120"}), jresp(201, ticket)]
    )
    assert make_client(t).call("POST", "/media/ticket") == ticket
    assert len(t.calls) == 2 and sleeps == [120.0]


def test_the_ticket_routes_carry_the_client_name(make_client: MakeClient) -> None:
    """keel declares X-OW-Client on the image and file tickets (2026-12-16) and names the tool in the
    record of a ticket refused at a world's daily count: the raw call sends it there and nowhere new."""
    t = FakeTransport(handler=lambda *_: jresp(201, {"ticket": "t"}))
    c = make_client(t)
    c.call("POST", "/media/ticket")
    c.call("POST", "/character/0199b6a0-6f0e-7c2a-9d1e-3b5c7a8e4f21/files", {"name": "a.pdf", "size": 3})
    c.call("POST", "media/ticket/?x=1")
    c.call("GET", "/character/0199b6a0-6f0e-7c2a-9d1e-3b5c7a8e4f21/files")
    c.call("POST", "/media/remove-ticket", {"key": "k"})
    c.call("POST", "/character/0199b6a0-6f0e-7c2a-9d1e-3b5c7a8e4f21/files/f-1/other")
    sent = [call.headers.get("X-OW-Client") for call in t.calls]
    assert sent == ["python", "python", "python", None, None, None]


def test_a_body_the_client_cannot_send_raises_at_once(make_client: MakeClient, sleeps: list[float]) -> None:
    """Only the transport's own exceptions are no response; the client's refusal of a body is never retried."""
    t = FakeTransport()
    c = make_client(t)
    with pytest.raises(TypeError, match="not JSON serializable"):
        c.patch_world({"x_tool": object()})
    with pytest.raises(TypeError, match="not JSON serializable"):
        c.bulk([{"type": "character", "element": {"name": "a", "x_tool": object()}}])
    with pytest.raises(ValueError, match="never carries `world`"):
        c.call("POST", "character/", {"name": "a", "world": "w"})
    assert t.calls == [] and sleeps == []


def test_a_non_finite_number_anywhere_in_a_body_is_refused_by_name_with_its_place(
    make_client: MakeClient, sleeps: list[float]
) -> None:
    """keel answers the bare tokens with a 500; nothing is sent, and the place is named as the npm SDK names it."""
    t = FakeTransport()
    c = make_client(t)
    pid = "11111111-2222-4333-8444-555555555555"
    cases: list[tuple[Callable[[], Any], str]] = [
        (lambda: c.patch("character", pid, {"x_score": float("nan")}), "NaN at x_score"),
        (lambda: c.patch_world({"x_tool": {"scale": [1, 2, float("inf")]}}), "Infinity at x_tool.scale[2]"),
        (
            lambda: c.bulk(
                [
                    {"type": "pin", "element": {"id": pid, "x": 1}},
                    {"type": "pin", "element": {"id": pid, "x_weight": -float("inf")}},
                ]
            ),
            "-Infinity at items[1].element.x_weight",
        ),
    ]
    for call, want in cases:
        with pytest.raises(ValueError, match=re.escape(f"a request body holds {want}")) as got:
            call()
        assert str(got.value).endswith("Nothing was sent.")
    assert t.calls == [] and sleeps == []


def _nest(levels: int) -> Any:
    """``levels - 1`` lists inside the object that holds it: that object is ``levels`` deep."""
    v: Any = 1
    for _ in range(levels - 1):
        v = [v]
    return v


def test_a_body_nested_past_256_levels_past_what_keel_reads_is_refused_by_name_and_256_is_sent(
    make_client: MakeClient,
) -> None:
    ok = {"errors": False, "items": [{"status": 201, "id": "11111111-2222-4333-8444-555555555555"}]}
    t = FakeTransport(script=[jresp(200, {}), jresp(200, ok)])
    c = make_client(t)
    for body in ({"x_tool": _nest(257)}, {"x_tool": _nest(200_000)}, {"x_score": float("nan"), "x_tool": _nest(257)}):
        # Deeper than json.dumps can walk is the same refusal; past the line and holding NaN, the depth is named.
        with pytest.raises(ValueError, match="a request body is nested more than 256 deep") as got:
            c.patch_world(body)
        assert str(got.value).endswith("Nothing was sent.")
    assert t.calls == []
    c.patch_world({"x_tool": _nest(256)})
    assert len(t.calls) == 1
    # A bulk item's element 200 deep is sent (keel stores 16 and refuses it itself; the client's line
    # is the body's 256): the element sits at depth 4 of the body, {"items": [{"element": ...}]}, so
    # the body is 203 deep.
    pid = "11111111-2222-4333-8444-555555555555"
    c.bulk([{"type": "character", "element": {"id": pid, "name": "K", "x_tool": _nest(200)}}])
    assert len(t.calls) == 2


def test_a_transport_refusal_that_is_not_an_exception_is_never_retried(make_client: MakeClient) -> None:
    """A wrapper that refuses a request on purpose raises a BaseException, as the Transport protocol says."""

    class Refused(BaseException):
        pass

    calls: list[str] = []

    def walled(method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float) -> Response:
        calls.append(method)
        raise Refused("not this write")

    with pytest.raises(Refused):
        make_client(walled).patch_world({"x_tool": 1})
    assert calls == ["PATCH"]


def test_a_timeout_then_in_flight_retries_to_the_replay(make_client: MakeClient, sleeps: list[float]) -> None:
    """A retry after a timeout can meet the first request still running (409
    idempotency_in_flight, Retry-After 1); the next try, same key and body, gets the replay."""
    in_flight = {"error": {"type": "idempotency_error", "code": "idempotency_in_flight"}}
    t = FakeTransport(
        script=[
            TimeoutError("read timed out"),
            jresp(409, in_flight, {"Retry-After": "1"}),
            jresp(201, {"id": ID, "name": "A", "type": "character"}, {"Idempotent-Replay": "true"}),
        ]
    )
    made = make_client(t).create("character", {"name": "A"}, idempotency_key="k-9")
    assert made["id"] == ID and len(t.calls) == 3 and sleeps[1] == 1.0
    assert len({c.headers["Idempotency-Key"] for c in t.calls}) == 1
    assert t.calls[0].body == t.calls[1].body == t.calls[2].body


def test_a_key_conflict_409_is_never_retried(make_client: MakeClient, sleeps: list[float]) -> None:
    t = FakeTransport(script=[jresp(409, {"error": {"type": "idempotency_error", "code": "idempotency_error"}})])
    with pytest.raises(ApiError) as e:
        make_client(t).create("character", {"name": "A"}, idempotency_key="k-9")
    assert e.value.is_idempotency_conflict and not e.value.is_idempotency_in_flight and len(t.calls) == 1


def test_bulk_without_items_is_an_error(make_client: MakeClient) -> None:
    with pytest.raises(ValueError, match="no items"):
        make_client(FakeTransport(script=[jresp(200, {"errors": False})])).bulk([])


def test_changes_walk_pages_to_the_tail_and_remembers_the_cursor(make_client: MakeClient) -> None:
    t = FakeTransport(
        script=[
            jresp(200, {"cursor": "C1", "changes": [{"op": "upsert", "id": "1"}], "has_more": True, "head": 9}),
            jresp(200, {"cursor": "C2", "changes": [{"op": "delete", "id": "2"}], "has_more": False, "head": 9}),
        ]
    )
    walk = make_client(t).walk_changes("C0", limit=1)
    assert [op["id"] for op in walk] == ["1", "2"]
    assert (walk.cursor, walk.head, walk.done) == ("C2", 9, True)
    assert "since=C0" in t.calls[0].url and "since=C1" in t.calls[1].url and "limit=1" in t.calls[0].url


def test_changes_after_is_sent_on_every_page_of_a_walk(make_client: MakeClient) -> None:
    t = FakeTransport(
        script=[
            jresp(200, {"cursor": "C1", "changes": [{"op": "upsert", "id": "1"}], "has_more": True, "head": 9}),
            jresp(200, {"cursor": "C2", "changes": [], "has_more": False, "head": 9}),
            jresp(200, {"cursor": "C3", "changes": [], "has_more": False, "head": 9}),
        ]
    )
    client = make_client(t)
    walk = client.walk_changes("C0", after="2026-10-21T09:00:00Z")
    assert [op["id"] for op in walk] == ["1"]
    for call in t.calls[:2]:
        assert "after=2026-10-21T09%3A00%3A00Z" in call.url
    assert "since=C1" in t.calls[1].url
    client.changes(since="C2")
    assert "after=" not in t.calls[2].url


def test_draught_sends_the_seven_policy_keys_and_list_page_the_two_filters(make_client: MakeClient) -> None:
    t = FakeTransport(
        script=[jresp(200, {"world": {"id": "w"}, "cut": {}}), jresp(200, {"world": {}}), jresp(200, {"data": []})]
    )
    client = make_client(t)
    packet = client.draught(
        "c1", components=["self", "events"], mode="act", as_of=453, undated="exclude", since="cur", budget=5, depth=0
    )
    assert packet["cut"] == {}
    url = t.calls[0].url
    assert "/character/c1/context?" in url
    for part in (
        "components=self,events",
        "mode=act",
        "as_of=453",
        "undated=exclude",
        "since=cur",
        "budget=5",
        "depth=0",
    ):
        assert part in url, part
    client.draught("c1")
    assert t.calls[1].url.endswith("/character/c1/context?compact=false")
    client.list_page("character", ids=["a", "b"], created_by="owner")
    assert "ids=a,b" in t.calls[2].url and "created_by=owner" in t.calls[2].url


def test_draught_compact_is_sent_as_true_or_false_and_absent_sends_false(make_client: MakeClient) -> None:
    """As the npm SDK's 'draught: compact' (4.69.0): a refused compact sends nothing."""
    t = FakeTransport(handler=lambda *a: jresp(200, {"world": {"id": "w"}, "character": None}))
    client = make_client(t)
    client.draught("c1", compact=True)
    assert t.calls[0].url.endswith("/character/c1/context?compact=true")
    client.draught("c1", compact=False)
    assert t.calls[1].url.endswith("/character/c1/context?compact=false")
    client.draught("c1")
    assert t.calls[2].url.endswith("/character/c1/context?compact=false")
    client.draught("c1", mode="act", compact=True)
    assert t.calls[3].url.endswith("?mode=act&compact=true")
    for wrong in ("yes", "true", 1, 0):
        with pytest.raises(TypeError, match="compact is True or False"):
            client.draught("c1", compact=wrong)  # type: ignore[arg-type]
    assert len(t.calls) == 4, "a refused compact sends nothing"


def test_draught_sends_lens_and_returns_the_frames(make_client: MakeClient) -> None:
    frames = [
        {"id": "l1", "name": "Harbour watch", "rows": [], "cut": {}, "room_left_out": 0},
        {"id": "l2", "skipped": "retired"},
    ]
    t = FakeTransport(handler=lambda *a: jresp(200, {"world": {"id": "w"}, "character": None, "lenses": frames}))
    client = make_client(t)
    packet = client.draught("c1", lens="l1", compact=True)
    assert packet["lenses"] == frames
    call = t.calls[0]
    assert call.method == "GET" and call.body is None
    assert call.url == "https://www.onlyworlds.com/api/v2/character/c1/context?compact=true&lens=l1"
    assert "API-Pin" not in call.headers and call.headers["API-Key"] == "ow_w_testkey"
    assert not {"X-OW-Agent", "X-OW-Client", "Content-Type"} & set(call.headers)


def test_set_my_lenses_puts_the_ids_in_order_with_the_pin_and_no_write_headers() -> None:
    me = {"world": {"id": "w", "name": "W"}, "kind": "person", "character": None, "lenses": ["l2", "l1"]}
    t = FakeTransport(handler=lambda *a: jresp(200, me))
    client = Client("ow_w_testkey", "1234", transport=t, agent=True, client="atlas")
    assert client.set_my_lenses(["l2", "l1"]) == me
    client.set_my_lenses(())
    first, second = t.calls
    assert first.method == "PUT" and first.url == "https://www.onlyworlds.com/api/v2/me/lenses"
    assert first.body == {"lenses": ["l2", "l1"]} and second.body == {"lenses": []}
    assert first.headers["API-Key"] == "ow_w_testkey" and first.headers["API-Pin"] == "1234"
    assert first.headers["Content-Type"] == "application/json"
    # keel's document declares no header parameter on PUT /me/lenses
    assert not {"X-OW-Agent", "X-OW-Client"} & set(first.headers)
    # None puts the list back to never chosen (keel's opt-out: [] keeps a seat off its Titles' lenses)
    client.set_my_lenses(None)
    assert t.calls[2].body == {"lenses": None}
    for wrong in ("l1", b"l1", {"l1"}, {"0": "l1"}):
        with pytest.raises(TypeError, match="list of lens ids"):
            client.set_my_lenses(wrong)  # type: ignore[arg-type]
    assert len(t.calls) == 3, "a refused list sends nothing"


def test_keep_my_place_posts_the_cursor_with_the_pin_and_returns_the_answer() -> None:
    answer = {"moved": False, "why": "nothing_past_kept", "kept_cursor": "k1"}
    t = FakeTransport(handler=lambda *a: jresp(200, answer))
    client = Client("ow_w_testkey", "1234", transport=t)
    assert client.keep_my_place("t.abc") == answer
    (call,) = t.calls
    assert call.method == "POST" and call.url == "https://www.onlyworlds.com/api/v2/me/kept"
    assert call.body == {"cursor": "t.abc"}
    assert call.headers["API-Key"] == "ow_w_testkey" and call.headers["API-Pin"] == "1234"
    for wrong in ("", None, 5, b"t"):
        with pytest.raises(TypeError, match="cursor of the last page of a walk"):
            client.keep_my_place(wrong)  # type: ignore[arg-type]
    assert len(t.calls) == 1, "a refused cursor sends nothing"


def test_world_lenses_sends_resolve_and_read_as_without_the_pin() -> None:
    reading = {"rows": [], "cut": {}, "room_left_out": 2, "cut_rows": {}, "reached": 0, "notes_ignored": 0}
    answer = {"data": [{"id": "l1", "name": "Harbour watch", "chosen": True, "reading": reading}], "read_as": "guest"}
    t = FakeTransport(handler=lambda *a: jresp(200, answer))
    client = Client("ow_w_testkey", "1234", transport=t, agent=True, client="atlas")
    assert client.world_lenses("w1", resolve=True, read_as="guest") == answer
    client.world_lenses("w1")
    client.world_lenses("w1", resolve=False)
    first, second, third = t.calls
    assert first.method == "GET" and first.body is None
    assert first.url == "https://www.onlyworlds.com/api/v2/world/w1/lenses?resolve=true&read_as=guest"
    assert set(first.headers) == {"API-Key", "Accept", "User-Agent"}, "a read: the key alone, no PIN, no write header"
    assert second.url == "https://www.onlyworlds.com/api/v2/world/w1/lenses"
    assert third.url.endswith("/world/w1/lenses?resolve=false")
    for wrong in ("yes", 1, 0):
        with pytest.raises(TypeError, match="resolve is True or False"):
            client.world_lenses("w1", resolve=wrong)  # type: ignore[arg-type]
    assert len(t.calls) == 3, "a refused resolve sends nothing"
    t2 = FakeTransport(script=[jresp(200, {"read_as": None})])
    with pytest.raises(ValueError, match="no lens list"):
        Client("ow_w_testkey", transport=t2).world_lenses("w1")


def test_a_numeric_cursor_becomes_the_walks_cursor_as_text(make_client: MakeClient) -> None:
    """keel answers an owner's cursor at the head as a number; the walk keeps it, as a string, to pass back."""
    t = FakeTransport(
        script=[
            jresp(200, {"cursor": 225, "changes": [{"op": "upsert", "id": "1"}], "has_more": True, "head": 226}),
            jresp(200, {"cursor": 226, "changes": [{"op": "upsert", "id": "2"}], "has_more": False, "head": 226}),
            jresp(200, {"cursor": 226, "changes": [], "has_more": False, "head": 226}),
        ]
    )
    client = make_client(t)
    walk = client.walk_changes("C0")
    assert [op["id"] for op in walk] == ["1", "2"]
    assert (walk.cursor, walk.head) == ("226", 226)
    assert "since=225" in t.calls[1].url
    again = client.walk_changes(walk.cursor)
    assert list(again) == [] and "since=226" in t.calls[2].url and again.cursor == "226"


def test_a_feed_that_says_more_without_moving_is_refused(make_client: MakeClient) -> None:
    stuck = jresp(200, {"cursor": "C0", "changes": [], "has_more": True, "head": 1})
    with pytest.raises(ValueError, match="no new cursor"):
        list(make_client(FakeTransport(script=[stuck])).walk_changes("C0"))


# --- the conditional head poll ----------------------------------------------------


def head_body(head: int, epoch: int | None = None, cursor: Any = None) -> dict[str, Any]:
    return {
        "cursor": head if cursor is None else cursor,
        "changes": [],
        "has_more": False,
        "head": head,
        "epoch": epoch,
    }


def not_modified(etag: str) -> Response:
    return Response(304, b"", {"ETag": etag, "Cache-Control": "no-store"})


RESYNC = jresp(409, {"error": {"type": "invalid_request", "code": "resync_required", "reason": "view"}})


def test_head_sends_no_tag_first_and_keeps_the_one_it_got_verbatim(make_client: MakeClient) -> None:
    t = FakeTransport(script=[jresp(200, head_body(821), {"etag": 'W/"821:-"'}), not_modified('"821:-"')])
    client = make_client(t)
    first = client.head()
    assert first == {"head": 821, "cursor": "821", "epoch": None, "unchanged": False}
    assert t.calls[0].method == "GET" and t.calls[0].url.endswith("/changes/?head=true")
    assert "If-None-Match" not in t.calls[0].headers
    second = client.head()
    assert t.calls[1].headers["If-None-Match"] == 'W/"821:-"'  # as received: the weak prefix and the quotes
    assert second == {"head": 821, "cursor": "821", "epoch": None, "unchanged": True}


def test_a_304_answers_what_the_last_200_said_and_a_later_200_replaces_the_tag(make_client: MakeClient) -> None:
    t = FakeTransport(
        script=[
            jresp(200, {**head_body(7, epoch=3, cursor="g:3:7"), "epoch_reason": "view"}, {"ETag": '"7:3"'}),
            not_modified('"7:3"'),
            jresp(200, head_body(9, epoch=3, cursor="g:3:9"), {"ETag": '"9:3"'}),
            not_modified('"9:3"'),
        ]
    )
    client = make_client(t)
    assert client.head() == {"head": 7, "cursor": "g:3:7", "epoch": 3, "epoch_reason": "view", "unchanged": False}
    assert client.head() == {"head": 7, "cursor": "g:3:7", "epoch": 3, "epoch_reason": "view", "unchanged": True}
    assert t.calls[1].body is None  # a 304 has no body, and the poll sends none
    assert client.head() == {"head": 9, "cursor": "g:3:9", "epoch": 3, "unchanged": False}
    assert t.calls[2].headers["If-None-Match"] == '"7:3"'
    assert client.head()["unchanged"] is True
    assert t.calls[3].headers["If-None-Match"] == '"9:3"'


def test_a_200_without_a_tag_leaves_none_to_send(make_client: MakeClient) -> None:
    t = FakeTransport(
        script=[jresp(200, head_body(1), {"ETag": '"1:-"'}), jresp(200, head_body(2)), jresp(200, head_body(2))]
    )
    client = make_client(t)
    client.head()
    assert client.head()["unchanged"] is False
    client.head()
    assert "If-None-Match" not in t.calls[2].headers


def test_a_resync_409_from_any_feed_read_clears_the_tag(make_client: MakeClient) -> None:
    tagged = jresp(200, head_body(5), {"ETag": '"5:-"'})
    walk_page = jresp(200, {"cursor": "C1", "changes": [], "has_more": False, "head": 5})
    t = FakeTransport(
        script=[tagged, RESYNC, tagged, tagged, RESYNC, tagged, tagged, RESYNC, tagged, tagged, walk_page]
    )
    client = make_client(t)
    client.head()
    with pytest.raises(ApiError) as caught:
        client.head()
    assert caught.value.resync_reason == "view"
    client.head()
    assert "If-None-Match" not in t.calls[2].headers  # the poll after a 409 carries no tag

    client.head()
    with pytest.raises(ApiError):
        client.changes(since="C0")
    client.head()
    assert "If-None-Match" not in t.calls[5].headers

    client.head()
    with pytest.raises(ApiError):
        list(client.walk_changes("C0"))
    client.head()
    assert "If-None-Match" not in t.calls[8].headers
    client.head()
    assert t.calls[9].headers["If-None-Match"] == '"5:-"'  # held again after a 200
    assert [op for op in client.walk_changes("C0")] == []


def test_another_error_keeps_the_tag(make_client: MakeClient) -> None:
    t = FakeTransport(
        script=[
            jresp(200, head_body(5), {"ETag": '"5:-"'}),
            env(403, "permission_error", "permission_error"),
            not_modified('"5:-"'),
        ]
    )
    client = make_client(t)
    client.head()
    with pytest.raises(ApiError):
        client.head()
    assert client.head()["unchanged"] is True
    assert t.calls[2].headers["If-None-Match"] == '"5:-"'


def test_a_304_with_nothing_held_is_refused(make_client: MakeClient) -> None:
    client = make_client(FakeTransport(script=[not_modified('"5:-"')]))
    with pytest.raises(ValueError, match="304"):
        client.head()


def test_the_tag_is_per_client(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *a: jresp(200, head_body(4), {"ETag": '"4:-"'}))
    one, two = make_client(t), make_client(t)
    one.head()
    two.head()
    assert "If-None-Match" not in t.calls[1].headers


# --- errors ----------------------------------------


@pytest.mark.parametrize(
    ("status", "etype", "code", "flag"),
    [
        (409, "invalid_request", "id_conflict", "is_id_conflict"),
        (409, "invalid_request", "id_deleted", "is_id_deleted"),
        (409, "idempotency_error", "idempotency_error", "is_idempotency_conflict"),
        (403, "permission_error", "not_author", "is_not_author"),
        (403, "permission_error", "owner_only", "is_owner_only"),
        (403, "permission_error", "view_as_owner_only", "is_view_as_owner_only"),
        (403, "permission_error", "hidden_not_allowed", "is_hidden_not_allowed"),
        (503, "api_error", "server_busy", "is_busy"),
        (401, "authentication_error", "key_revoked", "is_auth_error"),
        (422, "invalid_request", "invalid_field", "is_validation_error"),
    ],
)
def test_each_error_has_its_own_flag_and_no_other(
    make_client: MakeClient, status: int, etype: str, code: str, flag: str
) -> None:
    flags = [
        "is_id_conflict",
        "is_id_deleted",
        "is_idempotency_conflict",
        "is_not_author",
        "is_owner_only",
        "is_view_as_owner_only",
        "is_hidden_not_allowed",
        "is_busy",
        "is_auth_error",
        "is_validation_error",
        "is_known_of_not_writable",
        "is_character_played",
    ]
    t = FakeTransport(script=[env(status, etype, code)])
    with pytest.raises(ApiError) as caught:
        make_client(t, attempts=1).patch("character", ID, {"name": "K"})
    e = caught.value
    assert (e.status, e.type, e.code) == (status, etype, code) and e.doc_url == f"https://x/{code}"
    assert [f for f in flags if getattr(e, f)] == [flag]


def test_known_of_not_writable_is_a_validation_error_with_its_own_flag() -> None:
    e = ApiError("PATCH", "x", jresp(422, {"error": {"code": "known_of_not_writable", "param": "known_of"}}))
    assert (e.is_known_of_not_writable, e.is_validation_error, e.param) == (True, True, "known_of")
    other = ApiError("PATCH", "x", jresp(422, {"error": {"code": "invalid_field"}}))
    assert (other.is_known_of_not_writable, other.is_validation_error) == (False, True)


def test_character_played_is_a_validation_error_with_its_own_flag(make_client: MakeClient) -> None:
    t = FakeTransport(script=[env(422, "invalid_request", "character_played")])
    with pytest.raises(ApiError) as caught:
        make_client(t, attempts=1).delete("character", ID)
    assert (caught.value.is_character_played, caught.value.is_validation_error) == (True, True)
    malformed = ApiError("DELETE", "x", jresp(422, {"error": {"code": "invalid_request", "param": "id"}}))
    assert (malformed.is_character_played, malformed.param) == (False, "id")
    elsewhere = ApiError("DELETE", "x", jresp(409, {"error": {"code": "character_played"}}))
    assert elsewhere.is_character_played is False


def test_flat_and_unparseable_envelopes(make_client: MakeClient) -> None:
    flat = ApiError("GET", "x", jresp(403, {"code": "not_author", "type": "permission_error", "param": "name"}))
    assert (flat.code, flat.param, flat.is_not_author) == ("not_author", "name", True)
    bare = ApiError("GET", "x", jresp(403, "forbidden"))
    assert (bare.code, bare.is_not_author, bare.is_auth_error) == (None, False, False)
    html = ApiError("GET", "x", Response(502, b"<html>bad gateway</html>", {}))
    assert html.code is None and "502" in str(html)
    owner_only = ApiError("GET", "x", jresp(403, {"error": {"code": "owner_only"}}))
    assert (owner_only.is_not_author, owner_only.is_owner_only) == (False, True)


def test_a_409_without_a_code_is_neither_conflict() -> None:
    e = ApiError("POST", "x", jresp(409, "conflict"))
    assert (e.is_id_conflict, e.is_idempotency_conflict) == (False, False)


def test_resync_reason_reads_the_409_envelope() -> None:
    """With the hidden mark on, the 409 resync_required says why in ``reason``."""
    for reason in ("role", "view"):
        body = {
            "error": {
                "type": "invalid_request",
                "code": "resync_required",
                "message": "m",
                "param": "since",
                "doc_url": "https://x/resync_required",
                "reason": reason,
            }
        }
        e = ApiError("GET", "changes/", jresp(409, body))
        assert (e.is_resync_required, e.resync_reason) == (True, reason)
    plain = ApiError("GET", "changes/", env(409, "invalid_request", "resync_required"))
    assert (plain.is_resync_required, plain.resync_reason) == (True, None)
    odd = {"error": {"code": "resync_required", "reason": "something"}}
    assert ApiError("GET", "changes/", jresp(409, odd)).resync_reason is None
    other = {"error": {"type": "invalid_request", "code": "id_conflict", "reason": "role"}}
    assert ApiError("POST", "bulk/", jresp(409, other)).resync_reason is None


def test_link_target_names_the_element_a_400_invalid_link_refused() -> None:
    """keel's invalid_link carries the element it names in ``target_type`` and ``target_id``."""
    named = {"error": {"type": "invalid_request", "code": "invalid_link", "target_type": "location", "target_id": "b1"}}
    assert ApiError("POST", "character/", jresp(400, named)).link_target == {"type": "location", "id": "b1"}
    half = {"error": {"type": "invalid_request", "code": "invalid_link", "target_type": "location"}}
    assert ApiError("POST", "character/", jresp(400, half)).link_target is None
    other = {
        "error": {"type": "invalid_request", "code": "invalid_request", "target_type": "location", "target_id": "b1"}
    }
    assert ApiError("POST", "character/", jresp(400, other)).link_target is None


def test_limit_names_the_size_limit_a_422_passed() -> None:
    """keel's size refusals keep the code ``invalid_request`` and name their limit in ``limit``."""
    flags = {
        "element_bytes": "is_element_too_large",
        "element_link_ids": "is_element_too_many_links",
        "extensions_bytes": "is_extensions_too_large",
    }
    for limit, flag in flags.items():
        body = {
            "error": {
                "type": "invalid_request",
                "code": "invalid_request",
                "message": "m",
                "param": None,
                "doc_url": "https://x/invalid_request",
                "limit": limit,
            }
        }
        e = ApiError("POST", "character/", jresp(422, body))
        assert (e.code, e.limit) == ("invalid_request", limit)
        assert {f: getattr(e, f) for f in flags.values()} == {f: f == flag for f in flags.values()}, limit
    # an open string: a value the package does not know is read, and no predicate claims it
    later = {"error": {"type": "invalid_request", "code": "invalid_request", "limit": "element_fields"}}
    unknown = ApiError("POST", "character/", jresp(422, later))
    assert unknown.limit == "element_fields"
    assert not any(getattr(unknown, f) for f in flags.values())
    plain = ApiError("POST", "character/", env(422, "invalid_request", "invalid_request"))
    assert (plain.limit, plain.is_element_too_large) == (None, False)
    # never off a 422
    resync = {"error": {"type": "invalid_request", "code": "resync_required", "limit": "element_bytes"}}
    off = ApiError("GET", "changes/", jresp(409, resync))
    assert (off.limit, off.is_element_too_large) == (None, False)


def test_retry_after_is_strict() -> None:
    assert parse_retry_after("5") == 5.0 and parse_retry_after(" 30 ") == 30.0
    for bad in ["1.5", "-1", "+5", "5.0", "soon", "", None]:
        assert parse_retry_after(bad) is None, bad
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:30 GMT", now=1445412510 - 30) == 30.0
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT", now=1445412480 + 100) == 0.0
    e = ApiError("GET", "x", env(429, "rate_limited", "rate_limited", {"Retry-After": "7"}))
    assert e.retry_after == 7.0
    assert ApiError("GET", "x", env(429, "rate_limited", "rate_limited", {"Retry-After": "1.5"})).retry_after is None


# --- Review findings B1-B5 and the guest feed (2026-10-06) ---------------------------------


@pytest.mark.parametrize(
    ("etype", "field", "value"),
    [
        ("pin", "x", 2.5),
        ("pin", "x", True),
        ("pin", "x", "3"),
        ("character", "description", ["a"]),
        ("character", "name", 7),
    ],
)
def test_a_value_keel_would_store_as_another_is_refused_before_sending(
    make_client: MakeClient, etype: str, field: str, value: Any
) -> None:
    """keel stores int(2.5) == 2 and the repr of a list on a text field, both with a 200 (lenient by design)."""
    t = FakeTransport()
    c = make_client(t)
    for write in (
        lambda: c.create(etype, {"name": "n", field: value}),
        lambda: c.upsert(etype, "e-1", {"name": "n", field: value}),
        lambda: c.patch(etype, "e-1", {field: value}),
        lambda: c.bulk([{"type": etype, "element": {"name": "n", field: value}}]),
    ):
        with pytest.raises(ValueError, match=f"{etype}.{field}"):
            write()
    assert t.calls == []


def test_integral_floats_none_and_extensions_pass_the_kind_check(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *_: jresp(200, {"id": "p-1"}))
    make_client(t).patch("pin", "p-1", {"x": 3.0, "y": None, "description": "", "x_tool_n": 2.5})
    assert t.calls[0].body == {"x": 3.0, "y": None, "description": "", "x_tool_n": 2.5}


def test_a_retried_create_that_already_landed_is_read_back(make_client: MakeClient) -> None:
    """The first try committed, its answer was lost, the retry beat keel's replay record: 409 id_conflict."""
    conflict = jresp(409, {"error": {"code": "id_conflict"}})
    stored = {"id": "c-1", "name": "A", "description": "", "type": "character"}
    t = FakeTransport(script=[jresp(502, {}), conflict, jresp(200, stored)])
    assert make_client(t).create("character", {"id": "c-1", "name": "A", "description": None}) == stored
    assert [c.method for c in t.calls] == ["POST", "POST", "GET"]

    other = {**stored, "name": "B"}  # someone else's element under that id: still a conflict
    t = FakeTransport(script=[jresp(502, {}), conflict, jresp(200, other)])
    with pytest.raises(ApiError) as e:
        make_client(t).create("character", {"id": "c-1", "name": "A"})
    assert e.value.is_id_conflict

    t = FakeTransport(script=[conflict])  # no retry: the id was taken before this call
    with pytest.raises(ApiError):
        make_client(t).create("character", {"id": "c-1", "name": "A"})
    assert len(t.calls) == 1


# --- the hidden mark on a create ----------------------------------------------------


def test_a_create_sends_hidden_as_the_element_has_it_and_an_update_never(make_client: MakeClient) -> None:
    t = FakeTransport(
        handler=lambda *a: jresp(201, {"id": ID, "name": "K", "hidden": True, "items": [], "proposal": {"id": ID}})
    )
    c = make_client(t)
    c.create("narrative", {"name": "K", "hidden": True, "change_seq": 3})
    c.upsert("narrative", ID, {"name": "K", "hidden": True})
    c.bulk([{"type": "event", "element": {"name": "A", "hidden": True}}, {"type": "event", "element": {"name": "B"}}])
    c.create("narrative", {"name": "V"})
    c.create("narrative", {"name": "F", "hidden": False})
    c.patch("narrative", ID, {"description": "d", "hidden": True})
    c.propose("narrative", ID, {"description": "d", "hidden": True}, evidence="e")
    create, put, bulk, visible, false, patch, propose = (call.body for call in t.calls)
    assert create["hidden"] is True and "change_seq" not in create
    assert put["hidden"] is True
    assert [i["element"].get("hidden", "absent") for i in bulk["items"]] == [True, "absent"]
    assert "hidden" not in visible, "a visible element's create sends no hidden key"
    assert false["hidden"] is False
    assert patch == {"description": "d"}, "a PATCH never carries hidden"
    assert "hidden" not in json.dumps(propose)
    assert sanitize_payload({"name": "n", "hidden": True}) == {"name": "n"}
    assert sanitize_payload({"name": "n", "hidden": True, "world": 1}, create=True) == {"name": "n", "hidden": True}


def test_every_write_leaves_the_marks_out_and_keeps_what_they_name(make_client: MakeClient) -> None:
    """A served Message sent back whole: no ``x_served_trimmed`` on any write (keel's 422), ``hidden`` only on a
    create, and the fields the mark names, ``left_out_seal`` and an ``x_*`` extension go as served."""
    served = {
        "id": ID,
        "type": "narrative",
        "name": "M",
        "supertype": "Message",
        "characters": ["018f0000-0000-7000-8000-000000000002"],
        "narrator": None,
        "x_served_trimmed": ["characters", "narrator"],
        "left_out_seal": "seal-1",
        "x_tool_note": "kept",
        "hidden": True,
    }
    t = FakeTransport(handler=lambda *a: jresp(201, {"id": ID, "name": "M", "items": [], "proposal": {"id": ID}}))
    c = make_client(t)
    c.create("narrative", served)
    c.upsert("narrative", ID, served)
    c.bulk([{"type": "narrative", "element": served}])
    c.patch("narrative", ID, served)
    c.propose("narrative", ID, served, evidence="e")
    create, put, bulk, patch, propose = (call.body for call in t.calls)
    sent = [create, put, bulk["items"][0]["element"], patch, propose["fields"]]
    for body in sent:
        assert "x_served_trimmed" not in body
        assert body["characters"] == served["characters"] and body["narrator"] is None
        assert body["left_out_seal"] == "seal-1" and body["x_tool_note"] == "kept"
    assert [body.get("hidden", "absent") for body in sent] == [True, True, True, "absent", "absent"]
    assert sanitize_payload({"x_served_trimmed": ["characters"], "x_other": 1}, create=True) == {"x_other": 1}


def test_a_hidden_create_a_key_may_not_make_is_refused_once_and_nothing_is_resent(make_client: MakeClient) -> None:
    """403 hidden_not_allowed: nothing created, never retried, never resent without the mark."""
    t = FakeTransport(script=[env(403, "permission_error", "hidden_not_allowed")])
    with pytest.raises(ApiError) as caught:
        make_client(t).create("narrative", {"name": "K", "hidden": True})
    assert caught.value.is_hidden_not_allowed and not caught.value.is_not_author
    assert len(t.calls) == 1 and t.calls[0].body["hidden"] is True
    off = jresp(422, {"error": {"type": "invalid_request", "code": "invalid_request", "param": "hidden"}})
    t = FakeTransport(script=[off])
    with pytest.raises(ApiError) as caught:
        make_client(t).create("narrative", {"name": "K", "hidden": True})
    assert (caught.value.is_validation_error, caught.value.param, caught.value.is_hidden_not_allowed) == (
        True,
        "hidden",
        False,
    )
    assert len(t.calls) == 1
    slots = {"errors": True, "items": [{"status": 403, "error": {"code": "hidden_not_allowed"}}, {"status": 201}]}
    t = FakeTransport(script=[jresp(200, slots)])
    r = make_client(t).bulk(
        [{"type": "event", "element": {"name": "A", "hidden": True}}, {"type": "event", "element": {"name": "B"}}]
    )
    assert [s["status"] for s in r.items] == [403, 201] and len(t.calls) == 1


def test_a_retried_hidden_create_that_landed_is_read_back_with_its_mark(make_client: MakeClient) -> None:
    conflict = jresp(409, {"error": {"code": "id_conflict"}})
    stored = {"id": "c-1", "name": "A", "type": "narrative", "hidden": True}
    t = FakeTransport(script=[jresp(502, {}), conflict, jresp(200, stored)])
    assert make_client(t).create("narrative", {"id": "c-1", "name": "A", "hidden": True}) == stored
    visible = {k: v for k, v in stored.items() if k != "hidden"}  # landed visible: not this create's
    t = FakeTransport(script=[jresp(502, {}), conflict, jresp(200, visible)])
    with pytest.raises(ApiError):
        make_client(t).create("narrative", {"id": "c-1", "name": "A", "hidden": True})
    t = FakeTransport(script=[jresp(502, {}), conflict, jresp(200, visible)])
    assert make_client(t).create("narrative", {"id": "c-1", "name": "A", "hidden": False}) == visible


@pytest.mark.parametrize(("status", "tries"), [(500, 2), (501, 1), (502, 3), (503, 3), (504, 3), (505, 1)])
def test_which_5xx_are_retried(make_client: MakeClient, status: int, tries: int) -> None:
    """keel's 500 is an unhandled exception, almost always deterministic: once at most."""
    t = FakeTransport(handler=lambda *_: jresp(status, {}))
    with pytest.raises(ApiError):
        make_client(t, attempts=3).get("character", "c-1")
    assert len(t.calls) == tries


def test_permission_and_resync_predicates() -> None:
    def err(status: int, code: str) -> ApiError:
        return ApiError("GET", "x", jresp(status, {"error": {"type": "x", "code": code}}))

    assert err(403, "permission_error").is_permission_error and not err(403, "not_author").is_permission_error
    assert err(409, "resync_required").is_resync_required and not err(409, "id_conflict").is_resync_required


# --- only if unchanged ----------------------------------------------------

PRECONDITION_412 = {
    "error": {
        "type": "invalid_request", "code": "precondition_failed", "param": "If-Match",
        "message": "The element has changed since change_seq 41 (now 44).", "doc_url": "https://x/precondition_failed",
    },
    "current": {"type": "character", "id": ID, "name": "Theirs", "change_seq": 44},
}  # fmt: skip


def test_if_match_sends_a_quoted_change_seq_on_patch_and_links_and_nothing_without(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *a: jresp(200, {"id": ID, "name": "K", "change_seq": 45}))
    c = make_client(t)
    c.patch("character", ID, {"name": "Mine"}, if_match=44)
    c.edit_links("character", ID, "friends", add=["a"], if_match=7)
    c.patch("character", ID, {"name": "Mine"})
    assert t.calls[0].headers["If-Match"] == '"44"'
    assert t.calls[1].headers["If-Match"] == '"7"'
    assert "If-Match" not in t.calls[2].headers


def test_if_match_on_delete_keel_563(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *a: Response(204, b"", {}))
    c = make_client(t)
    c.delete("character", ID, if_match=44)
    c.delete("character", ID)
    assert t.calls[0].method == "DELETE" and t.calls[0].headers["If-Match"] == '"44"'
    assert "If-Match" not in t.calls[1].headers


@pytest.mark.parametrize("bad", [4.5, -1, "44", True, None.__class__])
def test_an_if_match_that_is_not_a_whole_number_raises_before_sending(make_client: MakeClient, bad: Any) -> None:
    t = FakeTransport(handler=lambda *a: jresp(200, {}))
    with pytest.raises(ValueError, match="if_match"):
        make_client(t).patch("character", ID, {"name": "K"}, if_match=bad)
    assert t.calls == []


def test_a_412_is_precondition_failed_carrying_current(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *a: jresp(412, PRECONDITION_412))
    with pytest.raises(PreconditionFailed) as got:
        make_client(t).patch("character", ID, {"name": "Mine"}, if_match=41)
    e = got.value
    assert isinstance(e, ApiError) and e.is_precondition_failed and e.status == 412
    assert e.current == PRECONDITION_412["current"] and e.param == "If-Match"
    assert not e.is_validation_error and not e.is_id_conflict
    assert not ApiError("PATCH", "x", jresp(409, {"error": {"code": "id_conflict"}})).is_precondition_failed


def test_a_412_without_current_still_parses(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *a: jresp(412, {"error": PRECONDITION_412["error"]}))
    with pytest.raises(PreconditionFailed) as got:
        make_client(t).patch("character", ID, {"name": "Mine"}, if_match=41)
    assert got.value.current is None


def test_patch_world_takes_back_a_get_world_body_and_a_folder_spelling(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *_: jresp(200, {"id": "w"}))
    body = {"id": "w", "name": "W", "public_read": True, "created_at": "a", "updated_at": "b", "time_current": 5}
    make_client(t).patch_world(body)
    assert t.calls[0].body == {"name": "W", "time_range_current": 5}


def test_patch_world_drops_the_read_only_keys_keel_refuses(make_client: MakeClient) -> None:
    # slug and public_page ride every GET /world and PATCH answers them 422;
    # agent_narrator_rule is refused the same way (measured on staging), and agent_writes_proposed is readOnly in the
    # document; owner_character is accepted, so it is sent
    t = FakeTransport(handler=lambda *_: jresp(200, {"id": "w"}))
    body = {
        "id": "w",
        "name": "W",
        "slug": "w-world",
        "public_page": {"on": True, "palette": "ink", "hero": None, "sections": [], "pin": None, "index": True},
        "agent_narrator_rule": False,
        "agent_writes_proposed": False,  # read-only on GET /world, set on the world page
        "owner_character": None,
        # served on every GET /world, an unknown key to PATCH (written as source and producer)
        "origin": {"source": {"server": "https://www.onlyworlds.com", "world": "w0", "at": "a"}, "producer": None},
        # a keyless read's counts, an unknown key to PATCH
        "counts": {"total": 1, "types": {"character": 1}},
        "came_in": {"seat": 1, "before": 0},  # the same, where the owner shows it
    }
    make_client(t).patch_world(body)
    assert t.calls[0].body == {"name": "W", "owner_character": None}


def test_patch_world_sends_a_get_world_bodys_extension_keys(make_client: MakeClient) -> None:
    # The World's x_*, atlas_* and shadow_* keys are served at the top level and PATCH sets them
    # (null removes one), so a read body handed back sends them as given, beside the fields
    t = FakeTransport(handler=lambda *_: jresp(200, {"id": "w"}))
    names = {"version": 1, "types": {"character": {"one": "Employee", "many": "Employees"}}}
    body = {
        "id": "w",
        "name": "W",
        "origin": {"source": None, "producer": None},
        "x_names": names,
        "x_gone": None,
        "atlas_calendar": {"months": 12},
        "shadow_note": "n",
    }
    make_client(t).patch_world(body)
    assert t.calls[0].body == {
        "name": "W",
        "x_names": names,
        "x_gone": None,
        "atlas_calendar": {"months": 12},
        "shadow_note": "n",
    }


def test_patch_world_never_sends_what_only_a_folder_carries(make_client: MakeClient) -> None:
    # a folder's world.json handed back whole: its own keys (§4.1, §4.2) say what the folder is, and the
    # origin an export carries (v0.3.16, as GET /world served it) is not writable as itself
    t = FakeTransport(handler=lambda *_: jresp(200, {"id": "w"}))
    folder_world = {
        "id": "w",
        "name": "W",
        "format_version": "0.3.14",
        "writable": False,
        "source": {"server": "https://www.onlyworlds.com", "world": "w", "at": "2026-10-22T10:00:00.000Z"},
        "exported_as": {"kind": "owner", "role": "owner", "character": None},
        "producer": {"tool": "onlyworlds", "version": "0.16.0", "input": "server"},
        "api": {"world_id": "w"},
        "snapshot_of": "w0",
        "snapshot_counts": {"character": 1},
        "origin": {"source": None, "producer": {"tool": "atlas", "version": "1.82.0", "input": "folder"}},
        "x_calendar": {"months": 12},
    }
    make_client(t).patch_world(folder_world)
    assert t.calls[0].body == {"name": "W", "x_calendar": {"months": 12}}


def test_patch_world_sends_source_and_producer_only_when_named(make_client: MakeClient) -> None:
    # A client's world patch passes the pair through as given; a folder world.json's own
    # pair (in the partial) names the folder's maker and is still left out.
    t = FakeTransport(handler=lambda *_: jresp(200, {"id": "w"}))
    c = make_client(t)
    src = {"server": "https://www.onlyworlds.com", "world": "w0", "at": "2026-10-22T10:00:00.000Z"}
    made = {"tool": "converter", "version": "2.0", "input": "notion"}
    folders = {"source": {"world": "folder"}, "producer": {"tool": "folder"}}
    c.patch_world({"name": "W", **folders}, source=src, producer=made)
    c.patch_world({"name": "W"}, source=None)
    c.patch_world({"name": "W"}, producer=None)
    c.patch_world({"name": "W", **folders})
    assert [x.body for x in t.calls] == [
        {"name": "W", "source": src, "producer": made},
        {"name": "W", "source": None},
        {"name": "W", "producer": None},
        {"name": "W"},
    ]


# --- the agent declaration ------------------------------------------------


def test_agent_header_on_the_six_element_writes_only(make_client: MakeClient) -> None:
    body = {"id": ID, "name": "K", "type": "character", "items": [], "data": [], "has_more": False}
    t = FakeTransport(handler=lambda *a: jresp(200, body))
    make_client(t).patch("character", ID, {"name": "K2"})
    assert "X-OW-Agent" not in t.calls[-1].headers  # off by default
    agent = Client("ow_w_testkey", "1234", transport=t, agent=True)
    t.calls.clear()
    agent.create("character", {"name": "A"})
    agent.upsert("character", ID, {"name": "K"})
    agent.patch("character", ID, {"name": "K2"}, if_match=3)
    agent.edit_links("character", ID, "friends", add=["a"])
    agent.bulk([{"type": "character", "element": {"name": "B"}}])
    agent.delete("character", ID)
    assert [(c.method, c.headers.get("X-OW-Agent")) for c in t.calls] == [
        ("POST", "1"),
        ("PUT", "1"),
        ("PATCH", "1"),
        ("POST", "1"),
        ("POST", "1"),
        ("DELETE", "1"),
    ]
    assert t.calls[2].headers["If-Match"] == '"3"'  # the write's own headers survive
    t.calls.clear()
    agent.get("character", ID)
    agent.list_page("character")
    agent.get_world()
    agent.patch_world({"name": "W"})
    assert [c.headers.get("X-OW-Agent") for c in t.calls] == [None, None, None, None]


# --- the client's name -----------------------------------------------------


def _six_writes(c: Client) -> None:
    c.create("character", {"name": "A"})
    c.upsert("character", ID, {"name": "K"})
    c.patch("character", ID, {"name": "K2"}, if_match=3)
    c.edit_links("character", ID, "friends", add=["a"])
    c.bulk([{"type": "character", "element": {"name": "B"}}])
    c.delete("character", ID)


def test_client_name_on_the_six_element_writes_only(make_client: MakeClient) -> None:
    body = {"id": ID, "name": "K", "type": "character", "items": [], "data": [], "has_more": False}
    t = FakeTransport(handler=lambda *a: jresp(200, body))
    _six_writes(make_client(t))
    assert [(c.method, c.headers.get("X-OW-Client")) for c in t.calls] == [
        ("POST", "python"),
        ("PUT", "python"),
        ("PATCH", "python"),
        ("POST", "python"),
        ("POST", "python"),
        ("DELETE", "python"),
    ]
    assert t.calls[2].headers["If-Match"] == '"3"'  # the write's own headers survive
    assert "X-OW-Agent" not in t.calls[0].headers  # the name is not the agent declaration
    t.calls.clear()
    c = make_client(t)
    c.get("character", ID)
    c.list_page("character")
    c.get_world()
    c.patch_world({"name": "W"})
    assert [c.headers.get("X-OW-Client") for c in t.calls] == [None, None, None, None]


def test_client_name_is_the_callers_and_rides_beside_the_agent_header() -> None:
    body = {"id": ID, "name": "K", "type": "character", "items": [], "data": [], "has_more": False}
    t = FakeTransport(handler=lambda *a: jresp(200, body))
    _six_writes(Client("ow_w_testkey", "1234", transport=t, client="atlas", agent=True))
    assert {(c.headers.get("X-OW-Client"), c.headers.get("X-OW-Agent")) for c in t.calls} == {("atlas", "1")}
    t.calls.clear()
    longest = "a-9" + "z" * 29
    Client("ow_w_testkey", "1234", transport=t, client=longest).delete("character", ID)
    assert t.calls[0].headers["X-OW-Client"] == longest


@pytest.mark.parametrize("bad", ["Atlas", "", "a" * 33, "a b", " atlas", "atlas\n", "atlas_1", "atlás"])
def test_client_name_outside_the_rule_is_refused_at_construction(bad: str) -> None:
    with pytest.raises(ValueError, match=r"client.*\[a-z0-9-\]\{1,32\}"):
        Client("ow_w_testkey", "1234", client=bad)


@pytest.mark.parametrize("bad", [None, 1, b"atlas", ["atlas"]])
def test_client_name_not_a_string_is_a_type_error(bad: Any) -> None:
    with pytest.raises(TypeError, match=r"client.*\[a-z0-9-\]\{1,32\}"):
        Client("ow_w_testkey", "1234", client=bad)


def _me_body(kind: str, seats: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "world": {"id": ID, "name": "W"},
        "scope": "write",
        "kind": kind,
        "role": "contributor",
        "membership": "m2",
        "character": "c2",
        "front_door": {
            "sponsor": None,
            "sponsor_character": None,
            "my_character": "c2",
            "my_seats": seats,
            "charter": None,
            "charter_skill": [],
        },
    }


def test_me_reads_front_door_my_seats_through_agent_seats_first() -> None:
    seats: list[dict[str, Any]] = [
        {"id": "m7", "kind": "agent", "name": "Quill", "character": "c7"},
        {"id": "m8", "kind": "agent", "name": "Wren", "character": None},
        {"id": "m9", "kind": "player", "name": None, "character": "c9"},
    ]
    body = _me_body("person", seats)
    t = FakeTransport(script=[jresp(200, body)])
    got = Client("ow_w_testkey", "1234", transport=t).me()
    assert got == body
    assert got["front_door"]["my_seats"] == seats
    assert [s["kind"] for s in got["front_door"]["my_seats"]] == ["agent", "agent", "player"]
    assert t.calls[0].method == "GET" and t.calls[0].url.rstrip("/").endswith("/api/v2/me")


def test_me_keeps_an_empty_my_seats_for_a_seats_own_key() -> None:
    body = _me_body("agent", [])
    t = FakeTransport(script=[jresp(200, body)])
    got = Client("ow_w_testkey", "1234", transport=t).me()
    assert got["front_door"]["my_seats"] == []
    assert got == body


def _refused(rows: Any, code: str = "answer_not_parsed", status: int = 422) -> ApiError:
    env = {"error": {"type": "invalid_request", "code": code, "message": "m", "param": None, "doc_url": "https://x/e"}}
    if rows is not ...:
        env["error"]["refusals"] = rows
    return ApiError("POST", "x", jresp(status, env))


def test_refusals_reads_an_answer_not_parsed_envelope_in_order() -> None:
    rows = [
        {"word": "empty", "stop_reason": "end_turn", "output_tokens": 0},
        {"word": "not_json", "stop_reason": "max_tokens", "output_tokens": 1024},
    ]
    assert _refused(rows).refusals == rows


def test_refusals_is_none_for_any_other_error_and_when_none_is_sent() -> None:
    row = [{"word": "empty", "stop_reason": "end_turn", "output_tokens": 0}]
    assert _refused(row, code="ask_failed", status=502).refusals is None
    assert _refused(row, status=400).refusals is None
    assert _refused(...).refusals is None
    assert _refused("not a list").refusals is None


def test_refusals_leaves_out_a_row_not_in_its_shape() -> None:
    good = {"word": "not_json", "stop_reason": "max_tokens", "output_tokens": 7}
    bad = [
        "a string",
        {"word": "x", "stop_reason": "y"},
        {"word": 1, "stop_reason": "y", "output_tokens": 1},
        {"word": "x", "stop_reason": "y", "output_tokens": True},
        {"word": "x", "stop_reason": "y", "output_tokens": 1.5},
        {"word": "x", "stop_reason": "y", "output_tokens": 2**53},
    ]
    assert _refused([*bad, good]).refusals == [good]


def test_refusals_keeps_a_whole_number_written_with_a_fraction_or_an_exponent() -> None:
    # JSON's 7.0 and 1e3 are the numbers 7 and 1000, which the npm SDK's Number.isSafeInteger keeps; Python
    # parses them as floats, and the row reads back with an int.
    rows = [
        {"word": "not_json", "stop_reason": "max_tokens", "output_tokens": 7.0},
        {"word": "empty", "stop_reason": "end_turn", "output_tokens": 1e3},
        {"word": "x", "stop_reason": "y", "output_tokens": float(2**53)},
    ]
    got = _refused(rows).refusals
    assert got == [
        {"word": "not_json", "stop_reason": "max_tokens", "output_tokens": 7},
        {"word": "empty", "stop_reason": "end_turn", "output_tokens": 1000},
    ]
    assert got is not None and all(type(r["output_tokens"]) is int for r in got)


def _fields_refused(status: int = 422, **changes: Any) -> ApiError:
    """The server's answer to fields=name,story,hidden,narrator,nonsuch on a Character list, its
    allowed list cut to four names; a change of ``...`` removes that key."""
    error: dict[str, Any] = {
        "type": "invalid_request",
        "code": "invalid_request",
        "message": "Unknown fields in ?fields: story, hidden, narrator, nonsuch",
        "param": "fields",
        "doc_url": "https://onlyworlds.github.io/api/errors/#invalid_request",
        "unknown_fields": ["story", "hidden", "narrator", "nonsuch"],
        "types_with_field": {"story": ["narrative"], "narrator": ["narrative"]},
        "allowed_fields": ["id", "name", "description", "supertype"],
    }
    for key, value in changes.items():
        if value is ...:
            del error[key]
        else:
            error[key] = value
    return ApiError("GET", "x", jresp(status, {"error": error}))


def test_fields_refusal_reads_the_three_keys_of_a_422_on_fields_as_served() -> None:
    assert _fields_refused().fields_refusal == {
        "unknown_fields": ["story", "hidden", "narrator", "nonsuch"],
        "types_with_field": {"story": ["narrative"], "narrator": ["narrative"]},
        "allowed_fields": ["id", "name", "description", "supertype"],
    }


def test_fields_refusal_is_none_on_any_other_error_each_condition_alone() -> None:
    assert _fields_refused(unknown_fields=...).fields_refusal is None
    assert _fields_refused(param="expand").fields_refusal is None
    assert _fields_refused(status=400).fields_refusal is None
    assert _fields_refused(unknown_fields="story").fields_refusal is None


def test_fields_refusal_leaves_out_what_is_not_in_shape_and_answers_empty_for_a_missing_key() -> None:
    odd = _fields_refused(
        unknown_fields=["story", 7, None],
        types_with_field={"story": ["narrative", 3], "narrator": "narrative"},
        allowed_fields=["id", {}, "name"],
    )
    assert odd.fields_refusal == {
        "unknown_fields": ["story"],
        "types_with_field": {"story": ["narrative"]},
        "allowed_fields": ["id", "name"],
    }
    thin = _fields_refused(types_with_field=..., allowed_fields=...)
    assert thin.fields_refusal == {
        "unknown_fields": ["story", "hidden", "narrator", "nonsuch"],
        "types_with_field": {},
        "allowed_fields": [],
    }
    as_list = _fields_refused(types_with_field=[["story", ["narrative"]]]).fields_refusal
    assert as_list is not None
    assert as_list["types_with_field"] == {}


def test_search_sends_q_and_each_option_under_its_wire_name(make_client: MakeClient) -> None:
    """As the npm SDK's search (4.150.0): GET /search, q always, type, limit and as only when given."""
    answer = {"query": "APP-142", "results": [], "count": 0, "truncated": False}
    t = FakeTransport(handler=lambda *a: jresp(200, answer))
    client = make_client(t)
    assert client.search("APP-142") == answer
    assert t.calls[0].method == "GET"
    assert t.calls[0].url.endswith("/search?q=APP-142")
    client.search("copper mine", element_type="location", limit=200, view_as="public")
    assert t.calls[1].url.endswith("/search?q=copper%20mine&type=location&limit=200&as=public")


def test_search_refuses_a_q_that_is_not_a_string_before_sending(make_client: MakeClient) -> None:
    t = FakeTransport(handler=lambda *a: jresp(200, {}))
    client = make_client(t)
    for bad in (None, 42, ["harbour"]):
        with pytest.raises(TypeError):
            client.search(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        client.search("harbour", element_type="locations/../me")
    assert t.calls == []
