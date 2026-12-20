"""A client with no key and ``world=`` reads a world open to anyone, as the public reads it: its reads carry
``world=<id>`` and no credential, and every other call is refused before anything is sent."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import FakeTransport, jresp

from onlyworlds import Client, Response

WORLD = "49501a68-179b-4a3c-8eaf-7f46f73d5fd2"
ID = "c5db7456-030a-4642-84b8-aae8138320b0"


def answer(method: str, url: str, *_: Any) -> Response:
    path = urlsplit(url).path
    if path.endswith("/world/"):
        return jresp(200, {"id": WORLD, "name": "Sikelia"})
    if "/search" in path:
        return jresp(200, {"query": "Gelon", "results": [], "count": 0, "truncated": False})
    if path.endswith("/character/"):
        return jresp(200, {"data": [{"id": ID, "name": "Gelon"}], "has_more": False, "next_cursor": None})
    return jresp(200, {"id": ID, "name": "Gelon", "data": []})


def keyless(t: FakeTransport) -> Client:
    return Client(world=WORLD, transport=t, sleep=lambda _s: None)  # a planted fault fails at once, never waits


READS: list[tuple[str, Callable[[Client], Any]]] = [
    ("world", lambda c: c.get_world()),
    ("list_page", lambda c: c.list_page("character")),
    ("iter_elements", lambda c: list(c.iter_elements("character"))),
    ("get", lambda c: c.get("character", ID)),
    ("backlinks", lambda c: c.backlinks("character", ID)),
    ("search", lambda c: c.search("Gelon")),
    ("draught", lambda c: c.draught(ID)),
]


@pytest.mark.parametrize(("name", "read"), READS, ids=[n for n, _ in READS])
def test_each_read_names_the_world_and_sends_no_credential(name: str, read: Callable[[Client], Any]) -> None:
    t = FakeTransport(handler=answer)
    read(keyless(t))
    assert t.calls, name
    for call in t.calls:
        assert call.method == "GET"
        assert parse_qs(urlsplit(call.url).query)["world"] == [WORLD], call.url
        assert "API-Key" not in call.headers and "API-Pin" not in call.headers


WRITES_AND_OTHERS: list[tuple[str, Callable[[Client], Any]]] = [
    ("me", lambda c: c.me()),
    ("create", lambda c: c.create("character", {"name": "K"})),
    ("patch", lambda c: c.patch("character", ID, {"name": "K"})),
    ("delete", lambda c: c.delete("character", ID)),
    ("changes", lambda c: c.changes()),
    ("head", lambda c: c.head()),
    ("raw call", lambda c: c.call("GET", "world/hidden")),
]


@pytest.mark.parametrize(("name", "act"), WRITES_AND_OTHERS, ids=[n for n, _ in WRITES_AND_OTHERS])
def test_anything_else_is_refused_before_it_is_sent(name: str, act: Callable[[Client], Any]) -> None:
    t = FakeTransport()
    with pytest.raises(TypeError, match="needs a key, and this client holds none"):
        act(keyless(t))
    assert t.calls == [], name


def test_health_still_sends_nothing_and_no_world() -> None:
    t = FakeTransport(handler=lambda *a: jresp(200, {"status": "ok"}))
    keyless(t).call("GET", "health")
    assert "world=" not in t.calls[0].url and "API-Key" not in t.calls[0].headers


def test_a_client_takes_a_key_or_a_world_never_both_and_never_neither() -> None:
    with pytest.raises(ValueError, match="a key or world="):
        Client("ow_r_x", world=WORLD)
    with pytest.raises(ValueError, match="api_key is required, or world="):
        Client()
    with pytest.raises(ValueError, match="api_key is required, or world="):
        Client("")
    for bad in ("", "  "):
        with pytest.raises(ValueError, match="world is a world's id"):
            Client(world=bad)


def test_a_keyed_client_sends_as_before() -> None:
    t = FakeTransport(handler=answer)
    Client("ow_r_x", transport=t).get("character", ID)
    assert "world=" not in t.calls[0].url and t.calls[0].headers["API-Key"] == "ow_r_x"
