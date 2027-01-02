"""The client against keel's own OpenAPI document.

Set ``OW_OPENAPI`` to the document's URL (``https://www.onlyworlds.com/api/v2/openapi.json``) or a
saved copy; without it these tests skip. The client is run against a recording transport and
what it sends and knows is compared with what the document describes: routes, query parameters,
each type's fields and their kinds, what a write must not carry (a world-meta write too, against
World and WorldPatch), the list envelope's names and the error envelope.

Blind spots, because the document gives no schema for them: the ``/changes`` response (its
parameters, the head poll's ``If-None-Match`` and its 304 are declared and checked here) and
``/bulk`` (request and response). Those are covered by the scripted tests in ``test_client.py``,
not here.
"""

from __future__ import annotations

import gzip
import json
import os
import pathlib
import re
import tempfile
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

import pytest
from conftest import FakeTransport, jresp

import onlyworlds.http as _http
from onlyworlds import ELEMENT_TYPES, FIELD_KINDS, ApiError, Client
from onlyworlds._schema import SENT_BACK
from onlyworlds.push import NOT_SENT

SOURCE = os.environ.get("OW_OPENAPI")
pytestmark = pytest.mark.skipif(not SOURCE, reason="set OW_OPENAPI to keel's OpenAPI document (URL or file)")

ID = "018f0000-0000-7000-8000-000000000001"
# The fields keel keeps that the schema does not carry, read from the package itself, never a list kept
# here: the read-only fields it strips before a write (a hand list missed `known_of` the
# hour it went live), plus the ones keel ignores on write and the id.
# `x_served_trimmed` is stripped from writes (READ_ONLY_FIELDS) but served only where a trim can happen: SERVED_ONLY.
SERVER_MANAGED = (set(_http.READ_ONLY_FIELDS) - {"world", "x_served_trimmed"}) | {
    "id",
    "created_by",
    "changed_by",
    "changed_via",
    "changed_client",
    "doors",
    "came_in",
}
# The message and lens profiles' served-only mark, which keel serves on a Narrative (a message) and a
# Construct (a lens): the package reads it (message.has_unseen_recipients, sender_status, and
# resolve_lens's anchored lens), push never sends it (NOT_SENT), and the typed element writes strip it
# (READ_ONLY_FIELDS): keel answers a write that carries it 422 served_trimmed_not_writable.
SERVED_ONLY = {"narrative": {"x_served_trimmed"}, "construct": {"x_served_trimmed"}}
# The keys a tool keeps as served and sends back with a write (the left-out seal, served on every type
# since 2026-12-10), read from the package: push carries the baseline's, the client sends what it is given.
SENT_BACK_KEYS = set(SENT_BACK)
KIND = {"text": "string", "integer": "integer", "multi_link": "array", "single_link": "string"}


def _load() -> dict[str, Any]:
    assert SOURCE
    if SOURCE.startswith(("http://", "https://")):
        # The document is 2 MB plain, 181 KB gzipped: ask for gzip (keel's bandwidth watch),
        # and send the last ETag back as received: an unchanged document is a 304 and 0 bytes,
        # served from a cache file beside the system's temp dir. CI has no cache, so it reads fresh once.
        cache = pathlib.Path(tempfile.gettempdir()) / "onlyworlds-wire-openapi.json"
        cached: dict[str, Any] | None = None
        if cache.exists():
            try:
                cached = json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                cached = None
        headers = {"Accept-Encoding": "gzip"}
        if cached and cached.get("url") == SOURCE and cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        req = urllib.request.Request(SOURCE, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                doc: dict[str, Any] = json.loads(raw)
                etag = r.headers.get("ETag")
            if etag:
                cache.write_text(json.dumps({"url": SOURCE, "etag": etag, "body": doc}), encoding="utf-8")
        except urllib.error.HTTPError as e:
            if e.code == 304 and cached and cached.get("body"):
                doc = cached["body"]
            else:
                raise
    else:
        with open(SOURCE, encoding="utf-8") as f:
            doc = json.load(f)
    return doc


@pytest.fixture(scope="module")
def doc() -> dict[str, Any]:
    d = _load()
    assert d["paths"] and d["components"]["schemas"]
    return d


def _norm(url: str) -> str:
    path = url.split("?", 1)[0].removeprefix("https://www.onlyworlds.com").rstrip("/")
    parts = [p for p in path.split("/") if p]
    if len(parts) > 2 and parts[2] in ELEMENT_TYPES:
        if len(parts) > 3:
            parts[3] = "{id}"
        if len(parts) > 5 and parts[4] == "links":
            parts[5] = "{field}"
        if len(parts) > 5 and parts[4] == "proposals":
            parts[5] = "{pid}"
    if len(parts) == 5 and parts[2] == "world" and parts[4] == "lenses":
        parts[3] = "{world_id}"
    return "/" + "/".join(parts)


def _json_type(schema: Mapping[str, Any]) -> str:
    t = schema.get("type")
    kinds = [x for x in (t if isinstance(t, list) else [t]) if x != "null"]
    return "|".join(str(k) for k in kinds)


def _recorder(*, agent: bool = False) -> tuple[Client, FakeTransport]:
    everything = {
        "id": ID,
        "name": "x",
        "data": [],
        "has_more": False,
        "next_cursor": None,
        "items": [],
        "changes": [],
        "head": 0,
        "proposal": {"id": ID},
        "element": {"id": ID},
        "deleted": ID,
    }
    t = FakeTransport(handler=lambda *a: jresp(200, everything))
    return Client("ow_w_testkey", "1234", transport=t, agent=agent), t


def _every_call(c: Client) -> None:
    """Every call the client makes, each optional header it can add switched on once."""
    c.health()
    c.me()
    c.get_world()
    c.patch_world({"name": "x"})
    c.bulk([{"type": "character", "element": {"name": "x"}}])
    c.changes(since="c", limit=1, after="2026-10-22T00:00:00Z")
    c.head()
    c.world_proposals(state="all", since="2026-10-22T00:00:00Z", element=ID, limit=1, cursor="c")
    c.draught(
        ID, components=["self"], mode="act", as_of=1, undated="exclude", since="c", budget=5, depth=0, compact=True
    )
    c.draught(ID, lens=ID, compact=True)
    c.set_my_lenses([ID])
    c.world_lenses(ID, resolve=True, read_as="guest")
    for ty in ELEMENT_TYPES:
        c.list_page(
            ty, limit=1, cursor="c", expand=["a"], fields=["name"], filter={"name__icontains": "a", "supertype": "b"}
        )
        c.get(ty, ID, expand=["a"], fields=["name"])
        c.backlinks(
            ty, ID, source_type="character", field="location", fields=["name"], limit=1, cursor="c", view_as="public"
        )
        c.create(ty, {"name": "x"})
        c.upsert(ty, ID, {"name": "x"})
        c.patch(ty, ID, {"name": "x"}, if_match=3)
        c.delete(ty, ID, if_match=3)
        c.edit_links(ty, ID, "friends", add=[ID], if_match=3)
        c.propose(ty, ID, {"name": "x"}, evidence="e", expires="2026-12-01T00:00:00Z")
        c.list_proposals(ty, ID, state="all", since="2026-10-22T00:00:00Z", limit=1, cursor="c")
        c.accept_proposal(ty, ID, ID)
        c.decline_proposal(ty, ID, ID, reason="r")
        c.withdraw_proposal(ty, ID, ID)
        c.review_new_element(ty, ID, "accept")
        c.review_new_element(ty, ID, "decline", reason="r")


def _declared_headers(doc: dict[str, Any], op: Mapping[str, Any]) -> set[str]:
    """An operation's header parameters, and the headers of its security schemes (the credentials)."""
    schemes = doc["components"]["securitySchemes"]
    declared = {p["name"] for p in op.get("parameters", []) if p["in"] == "header"}
    return declared | {
        schemes[name]["name"]
        for alternative in op.get("security", doc.get("security") or [])
        for name in alternative
        if schemes[name].get("in") == "header"
    }


def test_every_route_and_query_parameter_the_client_sends_exists(doc: dict[str, Any]) -> None:
    c, t = _recorder()
    _every_call(c)
    problems: list[str] = []
    for call in t.calls:
        op = doc["paths"].get(_norm(call.url), {}).get(call.method.lower())
        if op is None:
            problems.append(f"{call.method} {_norm(call.url)} is not in the document")
            continue
        if call.method == "GET":
            listed = {p["name"] for p in op.get("parameters", []) if p["in"] == "query"}
            sent = {q.split("=")[0] for q in call.url.split("?", 1)[1].split("&")} if "?" in call.url else set()
            problems += [f"{call.method} {_norm(call.url)} sends ?{q}, not listed" for q in sorted(sent - listed)]
    assert not problems, "\n".join(problems[:20])


#: HTTP's own headers, which no operation declares.
HTTP_OWN = {"Accept", "User-Agent", "Content-Type"}


def test_every_header_the_client_sends_is_declared_on_its_operation(doc: dict[str, Any]) -> None:
    """Every call, as an agent too, sends only headers its operation declares: a header parameter or a
    credential of its security schemes. A header keel reads but the document does not declare shows here."""
    problems: list[str] = []
    for agent in (False, True):
        c, t = _recorder(agent=agent)
        _every_call(c)
        for call in t.calls:
            op = doc["paths"][_norm(call.url)][call.method.lower()]
            extra = set(call.headers) - HTTP_OWN - _declared_headers(doc, op)
            problems += [f"{call.method} {_norm(call.url)} sends {h}, not declared" for h in sorted(extra)]
    assert not problems, "\n".join(sorted(set(problems))[:20])


def test_an_agent_client_sends_x_ow_agent_wherever_its_operation_declares_it(doc: dict[str, Any]) -> None:
    """The other way of the test above, for the agent declaration: an ``agent=True`` client sends
    ``X-OW-Agent`` on every operation it reaches that the document declares it on, read per operation
    (a hand list of element writes missed propose, accept and review for four days after the document
    declared it there), and it reaches at least one."""
    c, t = _recorder(agent=True)
    _every_call(c)
    declared = [
        call
        for call in t.calls
        if "X-OW-Agent" in _declared_headers(doc, doc["paths"][_norm(call.url)][call.method.lower()])
    ]
    assert declared, "no call reaches an operation that declares X-OW-Agent: the test has nothing to hold"
    unsent = sorted({f"{call.method} {_norm(call.url)}" for call in declared if "X-OW-Agent" not in call.headers})
    assert not unsent, "declared X-OW-Agent, not sent by an agent client:\n" + "\n".join(unsent[:20])


def test_every_operation_that_takes_if_match_is_one_the_client_sends_it_on(doc: dict[str, Any]) -> None:
    """The operations that read ``If-Match`` are the document's own list, never one kept
    here (a hand list of two missed DELETE the hour keel gave it the header). Each one a world's key
    opens must be reached by a call that sends it, and the client sends it nowhere else (the test
    above). An operation that takes only an account's sign-in is not this client's: it holds a key."""
    takes = {
        (route, method.upper())
        for route, ops in doc["paths"].items()
        for method, op in ops.items()
        if isinstance(op, Mapping) and {"If-Match", "API-Key"} <= _declared_headers(doc, op)
    }
    assert takes, "the document declares If-Match on nothing a key opens: the reference moved, not the client"
    c, t = _recorder()
    _every_call(c)
    sends = {(_norm(call.url), call.method) for call in t.calls if "If-Match" in call.headers}
    missing = sorted(f"{m} {r}" for r, m in takes - sends)
    assert not missing, "the document takes If-Match where the client cannot send it:\n" + "\n".join(missing[:20])


def test_the_proposal_calls_send_only_declared_headers_and_bodies(doc: dict[str, Any]) -> None:
    """Each proposal call's extra headers are parameters of its operation, and each body's
    keys are properties of its request schema (which allow no others)."""
    c, t = _recorder()
    c.propose("location", ID, {"name": "x"}, evidence="e", expires="2026-12-01T00:00:00Z")
    c.accept_proposal("location", ID, ID)
    c.decline_proposal("location", ID, ID, reason="r")
    c.withdraw_proposal("location", ID, ID)
    c.review_new_element("location", ID, "accept")
    c.review_new_element("location", ID, "decline", reason="r")
    base = set(c._headers) | {"Content-Type"}
    problems: list[str] = []
    for call in t.calls:
        op = doc["paths"][_norm(call.url)][call.method.lower()]
        # Credentials (API-Pin since the PIN rides only where checked) are the operation's security schemes.
        declared = _declared_headers(doc, op)
        problems += [
            f"{call.method} {_norm(call.url)} sends {h}, not declared" for h in set(call.headers) - base - declared
        ]
        if call.body is not None:
            schema = op["requestBody"]["content"]["application/json"]["schema"]
            problems += [
                f"{_norm(call.url)} sends `{k}`, not in its body" for k in set(call.body) - set(schema["properties"])
            ]
    assert not problems, "\n".join(problems)
    assert "Idempotency-Key" in t.calls[0].headers and "X-OW-Client" in t.calls[1].headers


def test_the_202_and_the_five_codes_are_what_the_client_reads(doc: dict[str, Any]) -> None:
    """A held write answers 202 with the Proposed shape on PUT, PATCH and links, and a /bulk slot may say
    202 beside a `proposal`; each code a predicate names has the status that predicate checks."""
    from onlyworlds import ProposedError

    paths, schemas = doc["paths"], doc["components"]["schemas"]
    for route, method in [("/api/v2/location/{id}", "put"), ("/api/v2/location/{id}", "patch"),
                          ("/api/v2/location/{id}/links/{field}", "post")]:  # fmt: skip
        got = paths[route][method]["responses"]["202"]["content"]["application/json"]["schema"]
        assert got == {"$ref": "#/components/schemas/Proposed"}, (route, method)
    assert schemas["Proposed"]["required"] == ["proposal"]
    assert {"proposal", "status", "id"} <= set(schemas["BulkResult"]["properties"]["items"]["items"]["properties"])
    codes = schemas["Error"]["x-ow-error-codes"]
    predicates = {
        "field_not_visible": (422, "is_field_not_visible"),
        "too_many_open": (422, "is_too_many_open"),
        "stale_proposal": (409, "is_stale_proposal"),
        "proposed_only": (403, "is_proposed_only"),
        "own_proposal": (403, "is_own_proposal"),
        "not_proposed": (422, "is_not_proposed"),
        "review_by_another": (403, "is_review_by_another"),
    }
    for code, (status, flag) in predicates.items():
        assert codes[code]["status"] == status, code
        assert getattr(ApiError("POST", "x", jresp(status, {"error": {"code": code}})), flag), code
    accepted = paths["/api/v2/location/{id}/proposals/{pid}/accept"]["post"]["responses"]["409"]
    beside = accepted["content"]["application/json"]["schema"]["allOf"][1]
    assert set(beside["required"]) == {"conflicts", "current"}
    t = FakeTransport(handler=lambda *a: jresp(202, {"proposal": {"id": ID}}))
    with pytest.raises(ProposedError):
        Client("ow_w_testkey", "1234", transport=t).patch("location", ID, {"name": "x"})


def test_me_documents_the_front_door_keys_the_document_declares(doc: dict[str, Any]) -> None:
    """``Client.me``'s docstring names the front door's keys and a ``my_seats`` row's keys, in the
    document's order; a key keel adds or drops fails here until the docstring follows."""
    me = doc["paths"]["/api/v2/me"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    door = me["properties"]["front_door"]
    text = " ".join((Client.me.__doc__ or "").split())
    named = re.search(r"``front_door`` is ``\{([^}]*)\}``", text)
    assert named, "me's docstring lists no front_door keys"
    assert [k.strip() for k in named.group(1).split(",")] == list(door["properties"])
    row = re.search(r"``my_seats``.*?each ``\{([^}]*)\}``", text)
    assert row, "me's docstring lists no my_seats row keys"
    assert [k.strip() for k in row.group(1).split(",")] == list(door["properties"]["my_seats"]["items"]["properties"])


def test_the_lens_calls_send_the_bodies_their_operations_take(doc: dict[str, Any]) -> None:
    """``set_my_lenses`` sends exactly the body PUT /me/lenses requires (it allows no other key), and the
    two lens reads reach their operations; ``me`` names ``lenses``, which GET /me serves."""
    c, t = _recorder()
    c.set_my_lenses([ID])
    c.world_lenses(ID, resolve=True)
    put = doc["paths"][_norm(t.calls[0].url)]["put"]
    schema = put["requestBody"]["content"]["application/json"]["schema"]
    assert schema.get("additionalProperties") is False
    assert set(t.calls[0].body) == set(schema["properties"]) == set(schema["required"]) == {"lenses"}
    assert "get" in doc["paths"][_norm(t.calls[1].url)]
    me = doc["paths"]["/api/v2/me"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert "lenses" in me["required"] and "lenses" in (Client.me.__doc__ or "")


def test_the_lens_words_name_every_key_of_a_reading_and_a_frame(doc: dict[str, Any]) -> None:
    """``world_lenses`` and ``draught`` list the keys of a lens's reading and of a frame, optional ones with ``?``.
    Every key the document declares is among them, and ``?`` stands exactly where the document may leave one out."""
    answer = doc["paths"]["/api/v2/world/{world_id}/lenses"]["get"]["responses"]["200"]
    lens = answer["content"]["application/json"]["schema"]["properties"]["data"]["items"]
    frame = doc["components"]["schemas"]["Draught"]["properties"]["lenses"]["items"]
    for method, start, schema in (
        (Client.world_lenses, "rows, cut", lens["properties"]["reading"]),
        (Client.draught, "id, name", frame),
    ):
        listed = re.search(r"``\{(" + start + r"[^}]*)\}``", " ".join((method.__doc__ or "").split()))
        assert listed, f"{method.__name__}'s docstring lists no keys"
        words = {w.strip() for w in listed.group(1).split(",")}
        declared = {k if k in schema["required"] else f"{k}?" for k in schema["properties"]}
        assert declared <= words, sorted(declared - words)
        assert not words - declared, sorted(words - declared)


def test_the_kept_place_calls_and_words_are_the_documents(doc: dict[str, Any]) -> None:
    """``keep_my_place`` sends exactly the body POST /me/kept requires, and the docstrings name the answer's
    keys and the walk's block as the document serves them, each word of ``kept.from`` and ``kept.why``."""
    c, t = _recorder()
    c.keep_my_place("t.abc")
    post = doc["paths"][_norm(t.calls[0].url)]["post"]
    schema = post["requestBody"]["content"]["application/json"]["schema"]
    assert schema.get("additionalProperties") is False
    assert set(t.calls[0].body) == set(schema["properties"]) == set(schema["required"]) == {"cursor"}
    answer = post["responses"]["200"]["content"]["application/json"]["schema"]
    keep = " ".join((Client.keep_my_place.__doc__ or "").split())
    assert "``{" + ", ".join(answer["properties"]) + "}``" in keep
    for word in answer["properties"]["why"]["enum"]:
        assert word is None or f"``{word}``" in keep, word
    kept = doc["components"]["schemas"]["ChangesPage"]["properties"]["kept"]
    walk = " ".join((Client.changes.__doc__ or "").split())
    assert "``{" + ", ".join(kept["properties"]) + "}``" in walk
    for key in ("from", "why"):
        for word in kept["properties"][key]["enum"]:
            assert word is None or f"``{word}``" in walk, (key, word)
    me = doc["paths"]["/api/v2/me"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert "kept_cursor" in me["properties"] and "``kept_cursor``" in (Client.me.__doc__ or "")


def test_the_proposal_list_envelope_is_the_one_the_walk_follows(doc: dict[str, Any]) -> None:
    props = doc["components"]["schemas"]["ProposalList"]["properties"]
    assert set(props) == {"data", "has_more", "next_cursor"}
    world = doc["components"]["schemas"]["World"]["properties"]["agent_writes_proposed"]
    assert world.get("readOnly") is True and "agent_writes_proposed" in _http.WORLD_READ_ONLY_FIELDS


def test_the_queue_rows_are_the_two_kinds_the_doctor_tells_apart(doc: dict[str, Any]) -> None:
    """The queue's rows are a oneOf told apart by ``kind``; the doctor reads ``new_element``
    as a marked new element and every other row as a proposal."""
    from onlyworlds import doctor

    rows = doc["components"]["schemas"]["ProposalList"]["properties"]["data"]["items"]["oneOf"]
    resolved = [doc["components"]["schemas"][r["$ref"].rsplit("/", 1)[1]] if "$ref" in r else r for r in rows]
    kinds = {k for r in resolved for k in r["properties"]["kind"]["enum"]}
    assert kinds == {"proposal", doctor._NEW_ELEMENT}
    assert all("kind" in r["required"] for r in resolved)
    assert "omitted" in doc["components"]["schemas"]["Proposal"]["required"]


def test_every_proposal_and_review_operation_is_reached_and_answers_what_review_reads(doc: dict[str, Any]) -> None:
    """Every operation on a ``/proposals`` or ``/review`` route in the document is one a call reaches, on all
    22 types; the review body's decisions are the two ``review_new_element`` takes, and its 200 is the
    ``element`` or ``deleted`` it reads."""
    ops = {
        (route, method.upper())
        for route, by in doc["paths"].items()
        for method in by
        if ("/proposals" in route or route.endswith("/review")) and method in ("get", "post", "put", "patch", "delete")
    }
    assert any(r.endswith("/review") for r, _ in ops), "the document has no review route: the reference moved"
    c, t = _recorder()
    _every_call(c)
    reached = {(_norm(call.url), call.method) for call in t.calls}
    missing = sorted(f"{m} {r}" for r, m in ops - reached)
    assert not missing, "the document has proposal routes no call reaches:\n" + "\n".join(missing[:20])
    review = doc["paths"]["/api/v2/location/{id}/review"]["post"]
    body = review["requestBody"]["content"]["application/json"]["schema"]
    assert set(body["properties"]["decision"]["enum"]) == {"accept", "decline"}
    answers = review["responses"]["200"]["content"]["application/json"]["schema"]["oneOf"]
    assert sorted(a["required"] for a in answers) == [["deleted"], ["element"]]


def test_the_head_poll_header_and_its_304_are_declared(doc: dict[str, Any]) -> None:
    """``head()`` sends ``If-None-Match`` and reads a 304 with an ``ETag`` on GET /changes."""
    t = FakeTransport(
        script=[jresp(200, {"head": 3, "cursor": 3, "epoch": None}, {"ETag": '"3:-"'}), _http.Response(304, b"", {})]
    )
    c = Client("ow_w_testkey", "1234", transport=t)
    c.head()
    c.head()
    sent = set(t.calls[1].headers) - set(t.calls[0].headers)
    op = doc["paths"][_norm(t.calls[1].url)]["get"]
    declared = {p["name"] for p in op.get("parameters", []) if p["in"] == "header"}
    assert sent == {"If-None-Match"} and sent <= declared
    assert "ETag" in op["responses"]["304"].get("headers", {})


def test_fields_and_kinds_equal_the_read_schemas_both_ways(doc: dict[str, Any]) -> None:
    schemas = doc["components"]["schemas"]
    problems: list[str] = []
    for ty in ELEMENT_TYPES:
        props = schemas[ty.capitalize()]["properties"]
        known = set(FIELD_KINDS[ty]) | SERVER_MANAGED | SERVED_ONLY.get(ty, set()) | SENT_BACK_KEYS
        problems += [
            f"{ty}: the document returns `{k}`, the package does not know it" for k in sorted(set(props) - known)
        ]
        problems += [
            f"{ty}: the package knows `{k}`, the document does not return it" for k in sorted(known - set(props))
        ]
        for field, kind in FIELD_KINDS[ty].items():
            if field in props and _json_type(props[field]) != KIND[kind]:
                problems.append(f"{ty}.{field}: package says {kind}, document says {_json_type(props[field])}")
        required = sorted(schemas[ty.capitalize() + "Write"].get("required", []))
        if required != ["name"]:
            problems.append(f"{ty}: the write schema requires {required}, the package assumes ['name']")
    assert not problems, "\n".join(problems[:20])


def test_the_served_trimmed_mark_is_served_only_and_never_sent(doc: dict[str, Any]) -> None:
    schemas = doc["components"]["schemas"]
    for ty, marks in SERVED_ONLY.items():
        for mark in marks:
            assert schemas[ty.capitalize()]["properties"][mark].get("readOnly") is True, (ty, mark)
            assert mark in NOT_SENT
            assert mark in _http.READ_ONLY_FIELDS
            body = {"name": "x", "characters": [], mark: ["characters"]}
            assert _http.sanitize_payload(body) == {"name": "x", "characters": []}
            assert _http.sanitize_payload(body, create=True) == {"name": "x", "characters": []}


def test_a_write_never_carries_what_the_write_schema_refuses(doc: dict[str, Any]) -> None:
    schemas = doc["components"]["schemas"]
    c, t = _recorder()
    body = {
        "name": "x",
        "world": "w",
        "type": "t",
        "created_at": "a",
        "updated_at": "b",
        "change_seq": 1,
        "created_by": None,
        "hidden": True,  # a create takes it, so the write schema must name it
    }
    for ty in ELEMENT_TYPES:
        # Every property the read schema returns is offered too, so a field the document turns
        # read-only is caught (a fixed body saw only the fields known when it was written).
        full = {**{k: None for k in schemas[ty.capitalize()]["properties"]}, **body, "known_of": False}
        c.upsert(ty, ID, full)
        refused = set(schemas[ty.capitalize()]["properties"]) - set(schemas[ty.capitalize() + "Write"]["properties"])
        leaked = refused & set(t.calls[-1].body)
        assert not leaked, f"{ty}: a write still carries {sorted(leaked)}"
        assert t.calls[-1].body["hidden"] is True
        assert "boolean" in schemas[ty.capitalize() + "Write"]["properties"]["hidden"]["type"], ty
        # The same body through patch(), against the type's own Patch schema.
        c.patch(ty, ID, full)
        patchable = set(schemas[ty.capitalize() + "Patch"]["properties"])
        leaked_p = set(t.calls[-1].body) - patchable
        assert not leaked_p, f"{ty}: a patch still carries {sorted(leaked_p)}"


def test_patch_world_takes_back_every_key_the_world_body_serves(doc: dict[str, Any]) -> None:
    """A ``GET /world`` body with every key the World schema serves, handed back to ``patch_world``,
    sends only what WorldPatch takes (its properties and its extension pattern): the next read-only
    key keel adds to the World (like ``origin``) fails here, not as a caller's 422."""
    schemas = doc["components"]["schemas"]
    world, patch = schemas["World"], schemas["WorldPatch"]
    assert patch.get("additionalProperties") is False
    (pattern,) = patch["patternProperties"]
    c, t = _recorder()
    c.patch_world({**dict.fromkeys(world["properties"], None), "id": "w", "x_names": None})
    sent = set(t.calls[-1].body)
    leaked = {k for k in sent - set(patch["properties"]) if not re.match(pattern, k)}
    assert not leaked, f"patch_world still sends {sorted(leaked)}"
    assert "x_names" in sent
    # The named pair goes under WorldPatch's own keys, each nullable there.
    c.patch_world({"name": "x"}, source={"world": "w0"}, producer=None)
    assert set(t.calls[-1].body) == {"name", "source", "producer"}
    assert all("null" in patch["properties"][k]["type"] for k in ("source", "producer"))


def test_the_list_envelope_names_are_the_ones_iter_elements_follows(doc: dict[str, Any]) -> None:
    names: dict[str, str] = {}
    for key, schema in doc["components"]["schemas"]["CharacterList"]["properties"].items():
        kinds = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        names["data" if "array" in kinds else "more" if "boolean" in kinds else "next"] = key
    assert set(names) == {"data", "more", "next"}
    pages = [
        jresp(200, {names["data"]: [{"id": "1"}], names["more"]: True, names["next"]: "CURSOR-1"}),
        jresp(200, {names["data"]: [{"id": "2"}], names["more"]: False, names["next"]: None}),
    ]
    t = FakeTransport(script=list(pages))
    got = [e["id"] for e in Client("ow_w_testkey", transport=t).iter_elements("character")]
    assert got == ["1", "2"] and "cursor=CURSOR-1" in t.calls[1].url


def test_every_key_of_the_error_envelope_reaches_apierror(doc: dict[str, Any]) -> None:
    err = doc["components"]["schemas"]["Error"]["properties"]["error"]
    five = {"type", "code", "message", "param", "doc_url"}
    # With the hidden mark on, a 409 resync_required's envelope also carries `reason`; an AI use's
    # 422 answer_not_parsed carries `refusals`; a 422 on a read's `fields` list carries
    # `unknown_fields`, `types_with_field` and `allowed_fields`; a 422 for a size limit carries
    # `limit`, a key of info.x-ow-limits; a 400 invalid_link carries `target_type` and `target_id`.
    # Each is allowed only when declared, and then read.
    fields_keys = ("unknown_fields", "types_with_field", "allowed_fields")
    assert set(err["properties"]) - five <= {"reason", "refusals", "limit", "target_type", "target_id", *fields_keys}
    assert five <= set(err["properties"])
    declared = [k for k in fields_keys if k in err["properties"]]
    if declared:
        # each probe value is built from the kind the document declares; an unknown kind fails here
        probe: dict[str, Any] = {}
        for k in declared:
            d = err["properties"][k]
            if d.get("type") == "array":
                assert d["items"] == {"type": "string"}, k
                probe[k] = [f"probe-{k}-1", f"probe-{k}-2"]
            else:
                assert d.get("type") == "object", k
                assert d["additionalProperties"] == {"type": "array", "items": {"type": "string"}}, k
                probe[k] = {f"probe-{k}": ["probe-type-1", "probe-type-2"]}
        probe.setdefault("unknown_fields", ["probe-name"])
        refused_fields = {
            "error": {
                "type": "invalid_request",
                "code": "invalid_request",
                "message": "m",
                "param": "fields",
                "doc_url": "https://x/e",
                **probe,
            }
        }
        got_fields = ApiError("GET", "x", jresp(422, refused_fields)).fields_refusal
        assert got_fields is not None
        for k in declared:
            assert got_fields[k] == probe[k], k
    if "refusals" in err["properties"]:
        refused = {
            "error": {
                "type": "invalid_request",
                "code": "answer_not_parsed",
                "message": "m",
                "param": None,
                "doc_url": "https://x/e",
                "refusals": [{"word": "not_json", "stop_reason": "max_tokens", "output_tokens": 512}],
            }
        }
        got = ApiError("POST", "x", jresp(422, refused)).refusals
        assert got == [{"word": "not_json", "stop_reason": "max_tokens", "output_tokens": 512}]
    if "reason" in err["properties"]:
        resync = {
            "error": {
                "type": "invalid_request",
                "code": "resync_required",
                "message": "m",
                "param": "since",
                "doc_url": "https://x/e",
                "reason": "role",
            }
        }
        assert ApiError("GET", "x", jresp(409, resync)).resync_reason == "role"
    if "limit" in err["properties"]:
        limits = doc["info"].get("x-ow-limits", {})
        flags = {
            "element_bytes": "is_element_too_large",
            "element_link_ids": "is_element_too_many_links",
            "extensions_bytes": "is_extensions_too_large",
        }
        for name, flag in flags.items():
            assert name in limits, f"{name} is not a key of info.x-ow-limits"
            sized = {"error": {"type": "invalid_request", "code": "invalid_request", "message": "m", "limit": name}}
            sized_err = ApiError("POST", "x", jresp(422, sized))
            assert (sized_err.limit, getattr(sized_err, flag)) == (name, True), name
    if "target_type" in err["properties"] or "target_id" in err["properties"]:
        refused = {
            "error": {
                "type": "invalid_request",
                "code": "invalid_link",
                "message": "m",
                "param": "friends",
                "target_type": "probe-type",
                "target_id": "probe-id",
            }
        }
        assert ApiError("POST", "x", jresp(400, refused)).link_target == {"type": "probe-type", "id": "probe-id"}
    first_type = err["properties"]["type"]["enum"][0]
    body = {"error": {"type": first_type, "code": "probe", "message": "m", "param": "p", "doc_url": "https://x/e"}}
    e = ApiError("GET", "x", jresp(422, body))
    assert (e.type, e.code, e.api_message, e.param, e.doc_url) == (first_type, "probe", "m", "p", "https://x/e")
