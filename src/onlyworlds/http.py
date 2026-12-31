"""The OnlyWorlds v2 API client: an injectable transport, a retry rule, and the element, link, bulk and change calls.

Wire facts this file encodes (keel ``docs/spec/api-v2-spec.md``, and keel's published
OpenAPI document, which ``tests/test_wire.py`` compares the client with):
- base ``https://www.onlyworlds.com/api/v2`` (www, not the bare domain);
- credentials in ``API-Key`` / ``API-Pin`` headers; the PIN rides only where keel checks it:
  every request that is not a GET, ``GET /me``, and every request of a
  10-digit legacy key; a GET with any other key carries none;
- a body never carries ``world`` (the key names the world) or the server-managed
  ``type`` / ``created_at`` / ``updated_at`` / ``change_seq``: the typed calls strip them;
- the platform's three marks (``hidden``, ``known_of``, ``x_served_trimmed``) are the platform's
  word about a served copy, never a person's value, so a write leaves them out: a known-of stub
  (``known_of: true``) is refused before sending and any other ``known_of`` is stripped,
  ``x_served_trimmed`` is stripped (keel answers a write that carries it 422), and ``hidden`` goes
  only on a create, where it makes the element hidden; the field a mark names (``characters``,
  ``narrator``) stays in the body, and ``left_out_seal`` goes back as served;
- lists are ``{data, has_more, next_cursor}``, continued with ``?cursor=``;
- ``Idempotency-Key`` on POST and ``/bulk`` replays the first successful answer for 24 h;
- 429 carries ``Retry-After``: ``rate_limited`` is the wrong-PIN limit (ten different wrong PINs on
  one key or account within fifteen minutes refuse every PIN there, the right one included, for up
  to 900 seconds; the same wrong PIN never counts twice; ``param`` ``API-Pin``) or, since keel's
  2026-12-07 change, the old-key limit (more than 20 different ten-digit keys from one address within
  fifteen minutes; ``param`` ``API-Key``), ``too_many_requests`` the request budget,
  ``quota_exceeded`` a daily cap; under load keel answers 503 ``server_busy`` with
  ``Retry-After: 5`` (2026-09-28).

One difference from the TypeScript SDK, on purpose: this client retries 429, 5xx and
no-response failures itself (``RetryPolicy``; ``attempts=1`` turns it off), except a 429
``rate_limited``, which on keel means wrong PINs or too many different old keys. A retried write
stays safe because every
``create`` and ``bulk`` sends an ``Idempotency-Key`` (yours, or one it makes), and both mint
a UUIDv7 id for an element that has none: keel stores a bulk answer only after the batch
commits, so a resend after a lost answer must name the same elements to stay a rewrite.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from ._ids import uuid7
from ._schema import FIELD_KINDS
from ._version import __version__
from .errors import ApiError, api_error, error_code, parse_retry_after
from .folder import WIRE_TO_DISK_WORLD_KEYS, WORLD_FOLDER_KEYS

__all__ = [
    "API_BASE",
    "CREATE_FIELDS",
    "READ_ONLY_FIELDS",
    "ApiError",
    "BulkResult",
    "ChangeWalk",
    "Client",
    "Response",
    "RetryPolicy",
    "Transport",
    "UrllibTransport",
    "check_kinds",
    "sanitize_payload",
]

API_BASE = "https://www.onlyworlds.com/api/v2"
USER_AGENT = f"onlyworlds-py/{__version__}"

#: Fields the API must never receive on a write. A BLACKLIST, never a whitelist:
#: namespaced extension fields (``atlas_*`` / ``shadow_*`` / ``x_*``) must pass through
#: untouched, because tools round-trip their own state through other tools' writes.
#: ``created_by``, ``changed_by``, ``changed_via``, ``changed_client`` and ``doors`` are not here: keel drops
#: them silently on a write (spec §4), so a read body round-trips as it is. ``known_of``
#: is an unknown field to keel's writes (a 422): stripped too, and a body where it is ``true``
#: is refused before it gets here (``_refuse_known_of``).
#: The platform's three marks are here (``known_of``, ``hidden``, ``x_served_trimmed``; schema-dist's
#: ``server_fields.json``, list ``marks``): a mark is the platform's word about a copy, never a person's
#: value, so a write leaves it out. A mark is not an extension, whatever its prefix: ``x_served_trimmed``
#: is stripped while every other ``x_*`` key passes, and keel answers a write that carries it 422 naming
#: the key. The field a mark names (``characters``, ``narrator``) stays in the body: a trimmed list sent
#: back keeps what the writer cannot see. ``left_out_seal`` is not a mark and goes back as served.
#: ``hidden`` rides a body only for a reader who still sees a hidden element and is
#: ignored in an update: stripped from a PATCH so a read body round-trips as it is. A create takes it
#: (``CREATE_FIELDS``).
READ_ONLY_FIELDS: tuple[str, ...] = (
    "world",
    "type",
    "created_at",
    "updated_at",
    "change_seq",
    "known_of",
    "hidden",
    "x_served_trimmed",
)
#: The one mark a create takes (``sanitize_payload(..., create=True)``): ``hidden``, read-only on an update.
#: ``create``, ``upsert`` (a PUT whose id is new creates; one that replaces ignores it)
#: and ``bulk`` send it as the body has it, so an element hidden in a folder is created hidden, never
#: visible for a moment. Only the owner's keys and a co-builder's may send ``true``: any other key is a
#: 403 ``hidden_not_allowed`` (``ApiError.is_hidden_not_allowed``, a bulk slot's 403) and nothing is
#: created; a server with the hidden mark off answers 422, ``param`` hidden. ``patch`` never sends it.
CREATE_FIELDS: tuple[str, ...] = ("hidden",)

_TYPE = re.compile(r"^[a-z][a-z0-9_]*$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
#: keel's rule for ``X-OW-Client``, matched whole (``fullmatch``: a trailing newline is outside it).
_CLIENT_NAME = re.compile(r"[a-z0-9-]{1,32}")
#: A legacy (v1-era) key: ten digits, matched whole. It sends its PIN on every request.
_LEGACY_KEY = re.compile(r"[0-9]{10}")  # ASCII digits: \d takes any Unicode digit


def _keyless_read(method: str, path: str) -> bool:
    """Whether keel serves this request with no key and ``world=<id>`` (the keyless reads of a world
    open to anyone): a GET of an element list or one element, its backlinks, a Character's draught
    (``character/<id>/context``), the search and the world itself. Read from the request alone."""
    if method.upper() != "GET":
        return False
    parts = path.split("?", 1)[0].strip("/").split("/")
    if parts in (["search"], ["world"]):
        return True
    if parts[0] not in FIELD_KINDS:
        return False
    if len(parts) <= 2:
        return True
    return len(parts) == 3 and (parts[2] == "backlinks" or (parts[0] == "character" and parts[2] == "context"))


#: The ticket routes keel declares ``X-OW-Client`` on beside the element writes (``_names_client``).
_TICKET_ROUTE = re.compile(r"media/ticket|[a-z]+/[^/]+/files")
#: Namespace for ids derived from a caller's Idempotency-Key (``_minted_id``).
_KEYED_IDS = uuid.UUID("0199b6a0-6f0e-7c2a-9d1e-3b5c7a8e4f21")


def _minted_id(idempotency_key: str | None, index: int) -> str:
    """An id for an element that has none.

    With the caller's own Idempotency-Key, the id is derived from the key and the
    element's position (UUIDv5), so the same key with the same elements sends the same
    body and keel replays it. Without one, a fresh UUIDv7: the client made the key, and
    only its own retries, which resend the body unchanged, can reuse it. Keel takes any
    UUID as an element id.
    """
    if idempotency_key:
        return str(uuid.uuid5(_KEYED_IDS, f"{idempotency_key}\n{index}"))
    return uuid7()


def sanitize_payload(payload: Mapping[str, Any], *, create: bool = False) -> dict[str, Any]:
    """A copy of ``payload`` without the fields the API rejects on write (see ``READ_ONLY_FIELDS``).

    ``create=True`` keeps the fields a create takes (``CREATE_FIELDS``: ``hidden``)."""
    keep = CREATE_FIELDS if create else ()
    return {k: v for k, v in payload.items() if k not in READ_ONLY_FIELDS or k in keep}


def _refuse_known_of(element: Mapping[str, Any], where: str) -> None:
    """A known-of stub (``known_of: true``) is a ValueError before anything is sent.

    Its empty fields are not the element's values: stripping the marker and sending the rest
    would turn keel's 422 into a write that blanks the element (a PUT replaces it whole, a PATCH
    clears every field it names) for any key that may write it, such as an owner pushing a
    copy a player made.
    """
    if isinstance(element, Mapping) and element.get("known_of") is True:
        raise ValueError(
            f"{where}: this body is a known-of stub (known_of: true), not the element: its empty fields "
            "are not its values, and writing it would blank them. Write from a whole copy, or send only "
            "the fields you mean to change."
        )


#: ``GET /world`` keys that ``PATCH /world`` refuses (keel's writable set has neither), dropped
#: like ``READ_ONLY_FIELDS`` so a read body is writable. ``public_read`` changes through sharing;
#: ``slug`` and ``public_page`` ride every body since keel's public page and are answered 422 like it;
#: ``agent_narrator_rule`` is refused too (a 422 naming it, measured on staging 2026-10-22);
#: ``agent_writes_proposed`` is ``readOnly`` in the document, set on the world page.
#: ``origin`` is served on every body and is an unknown key to PATCH (422): it is written
#: as the plain keys ``source`` and ``producer``, which a read body does not carry.
#: ``counts`` rides every ``GET /world`` (since 2026-10-27; before it, the keyless read alone) and is an unknown
#: key to PATCH (422).
#: ``owner_character`` is not here: PATCH takes it (a 200 on staging).
WORLD_READ_ONLY_FIELDS: tuple[str, ...] = (
    "id",
    "public_read",
    "slug",
    "public_page",
    "agent_narrator_rule",
    "agent_writes_proposed",
    "origin",
    "counts",
)
_DISK_TO_WIRE_WORLD_KEYS = {disk: wire for wire, disk in WIRE_TO_DISK_WORLD_KEYS.items()}
#: ``patch_world``'s default for ``source=`` and ``producer=``: not sent (``None`` sends null).
_NOT_SENT: Any = object()


def _folder_only_world_key(key: str) -> bool:
    """A ``world.json`` key that says what the folder is (§4.1, §4.2), never sent to ``PATCH /world``."""
    return key in WORLD_FOLDER_KEYS or key == "api" or key.startswith("snapshot_")


def check_kinds(element_type: str, element: Mapping[str, Any]) -> None:
    """Refuse, before sending, a value keel would store as something else.

    keel is lenient by design (spec §6): it stores ``int(value)`` for an integer field, cutting
    ``2.5`` to ``2``, and the ``repr`` of a list sent to a text field, both with a 200. So: an
    integer field takes an int or an integral float (never a bool), a text field a string, each
    or None. Fields outside the schema (extensions) are not checked.
    """
    kinds = FIELD_KINDS.get(element_type, {})
    for key, value in element.items():
        kind = kinds.get(key)
        if value is None or kind is None:
            continue
        if kind == "integer":
            if isinstance(value, bool) or not (
                isinstance(value, int) or (isinstance(value, float) and value.is_integer())
            ):
                raise ValueError(
                    f"{element_type}.{key} is an integer field; {value!r} would be stored as another value"
                )
        elif kind == "text" and not isinstance(value, str):
            raise ValueError(f"{element_type}.{key} is a text field; {value!r} is not a string")


def _same_stored(a: Any, b: Any) -> bool:
    """Equal as keel stores it: a text field's ``None`` and ``""`` are one state."""
    return a == b or (a in (None, "") and b in (None, ""))


def _segment(value: str, pattern: re.Pattern[str], what: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{what} {value!r} is not a valid path segment")
    return value


#: The deepest request body keel's reader takes, its top counted as 1 (it answers 422 past it).
_BODY_MAX_DEPTH = 256


def _encode_body(payload: Any) -> bytes:
    """A request body as the JSON bytes sent, or ``ValueError`` before anything is sent, in the npm SDK's
    words (None where it says null), for the two bodies keel cannot read as written:

    - nested more than ``_BODY_MAX_DEPTH`` (256) deep (an object or list at the top is depth 1), however
      deep it goes: the walk keeps its own stack. keel's reader of a body takes no more and answers 422.
      What keel stores is held to 16 levels (since 2026-12-21; the 200 of the folder reader is the
      standard's), counted from the level a value is stored at (an element, inside a ``bulk`` item too),
      and keel refuses past that by name: so no value keel would store is refused here.
    - a non-finite float (NaN, either infinity) anywhere in it, named with its place: keel answers the bare
      tokens ``json.dumps`` writes with a 500.

    A body with both is refused for its depth. The place is the first in the order the body is written."""
    stack: list[tuple[Any, int, str]] = [(payload, 0, "")]
    non_finite: str | None = None
    while stack:
        value, parent, place = stack.pop()
        if isinstance(value, Mapping):
            children: list[tuple[Any, str]] = [(v, f"{place}.{k}" if place else str(k)) for k, v in value.items()]
        elif isinstance(value, (list, tuple)):
            children = [(v, f"{place}[{i}]") for i, v in enumerate(value)]
        else:
            if non_finite is None and isinstance(value, float) and not math.isfinite(value):
                token = "NaN" if math.isnan(value) else ("Infinity" if value > 0 else "-Infinity")
                non_finite = f"{token} at {place or 'the top'}"
            continue
        depth = parent + 1
        if depth > _BODY_MAX_DEPTH:
            raise ValueError(
                f"a request body is nested more than {_BODY_MAX_DEPTH} deep (an object or list at the top is depth 1),"
                " past what onlyworlds.com reads. Nothing was sent."
            )
        stack.extend((v, depth, p) for v, p in reversed(children))
    if non_finite is not None:
        raise ValueError(
            f"a request body holds {non_finite}, which JSON cannot carry: send a finite number, or None to"
            " clear the field. Nothing was sent."
        )
    # allow_nan off as a second layer: no bare token leaves this client.
    return json.dumps(payload, ensure_ascii=True, allow_nan=False).encode("ascii")


def _if_match(change_seq: int | None) -> dict[str, str] | None:
    """The ``If-Match`` header for a ``change_seq``, or None. A bool is not a number here."""
    if change_seq is None:
        return None
    if isinstance(change_seq, bool) or not isinstance(change_seq, int) or change_seq < 0:
        raise ValueError(f"if_match must be a whole number (an element's change_seq), got {change_seq!r}")
    return {"If-Match": f'"{change_seq}"'}


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    headers: Mapping[str, str] = field(default_factory=dict)

    def header(self, name: str) -> str | None:
        lname = name.lower()
        for k, v in self.headers.items():
            if k.lower() == lname:
                return v
        return None

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8")) if self.body else None


class Transport(Protocol):
    """One HTTP exchange. Returns every HTTP status as a Response; raises only on no response at all.

    The client reads any ``Exception`` a transport raises as no response, and retries it under its
    ``RetryPolicy``. A transport that refuses a request on purpose (a wrapper that allows only some
    writes) raises a ``BaseException`` that is not an ``Exception``, which reaches the caller at once."""

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float
    ) -> Response: ...


class UrllibTransport:
    """The default transport: stdlib ``urllib``, so the package has no runtime dependencies."""

    def __call__(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float
    ) -> Response:
        req = urllib.request.Request(url, data=body, method=method, headers=dict(headers))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return Response(r.status, r.read(), dict(r.headers.items()))
        except urllib.error.HTTPError as e:
            return Response(e.code, e.read(), dict(e.headers.items()) if e.headers else {})


@dataclass(frozen=True)
class RetryPolicy:
    """Retry 429, 502, 503, 504, transport exceptions and a 409 ``idempotency_in_flight``, and a
    500 once; honor ``Retry-After``.

    A 409 ``idempotency_in_flight`` means a request with the same
    Idempotency-Key is still running, which is what a retry after a timeout meets: the
    retry, same key and body, replays its answer once the first has finished.

    Never a 429 with code ``rate_limited``: keel sends it once ten different wrong PINs have
    been tried on the key or account, and it refuses every PIN there, the right one included,
    for up to fifteen minutes, or once an address has sent more than 20 different old ten-digit
    keys in fifteen minutes, so a retry inside the run only waits. keel's 500 is an unhandled exception, almost
    always the same on every try, so it gets one retry, not the full budget.

    Waits ``Retry-After`` when the server sends a valid one (whole seconds or an HTTP
    date), otherwise ``min(cap, base * 2**attempt)``. ``attempts`` counts every try,
    the first included. A ``Retry-After`` longer than ``max_retry_after`` is not retried
    at all: a try after the shorter wait would come early and be refused again (a daily
    limit's ``quota_exceeded`` can name hours), so the answer comes back at once and its
    ``ApiError.retry_after`` says when to try.
    """

    attempts: int = 6
    base: float = 1.0
    cap: float = 30.0
    max_retry_after: float = 120.0

    def should_retry(self, status: int, code: str | None = None, attempt: int = 0) -> bool:
        """``attempt`` is the try that got ``status``, the first being 0."""
        if status == 429:
            return code != "rate_limited"
        if status == 409:
            return code == "idempotency_in_flight"
        if status == 500:
            return attempt == 0
        return status in (502, 503, 504)

    def waits_past_cap(self, response: Response | None) -> bool:
        """True when the server's ``Retry-After`` asks for a longer wait than ``max_retry_after``."""
        if response is None:
            return False
        seconds = parse_retry_after(response.header("Retry-After"))
        return seconds is not None and seconds > self.max_retry_after

    def delay(self, attempt: int, response: Response | None) -> float:
        backoff: float = min(self.cap, self.base * (2.0**attempt))
        if response is None:
            return backoff
        seconds = parse_retry_after(response.header("Retry-After"))
        if seconds is None:
            return backoff
        return max(0.0, min(self.max_retry_after, seconds))


@dataclass
class Attempted:
    """A response after retries, with how many retries it took and why."""

    response: Response | None
    retries: int
    reasons: list[str]
    error: str | None = None


@dataclass(frozen=True)
class BulkResult:
    """``POST /bulk``: HTTP 200 for a partial success, so read each slot's numeric ``status``.

    ``errors`` is the server's top-level flag, ``items`` the per-item slots in request
    order (success slots echo ``id`` / ``created_at`` / ``updated_at``; error slots carry
    ``error`` with a ``code``, e.g. ``id_conflict`` or ``not_author``). ``was_replay`` is
    true when the server replayed a stored answer for a reused Idempotency-Key.

    After an ``atomic=True`` request with ``errors`` true, NOTHING was written: the slots of
    the items that would have succeeded still say 201, with the ids and timestamps they would
    have had (keel spec, "counterfactual 201s"). Do not record those ids as created.

    On a world that takes an AI seat's writes as proposals, a seat's item on an
    existing element says 202 with ``proposal`` in its slot: the element did not change, so a
    202 slot is neither written nor failed (``proposed`` lists them). Under ``atomic`` a failed
    batch keeps no proposal either.
    """

    errors: bool
    items: list[dict[str, Any]]
    was_replay: bool
    raw: dict[str, Any]

    @property
    def proposed(self) -> list[dict[str, Any]]:
        """The slots that say 202: writes held as proposals, the element unchanged."""
        return [s for s in self.items if isinstance(s, dict) and s.get("status") == 202]


class ChangeWalk:
    """Walk the world's change feed from ``since`` (or from the start) to the current tail, in order.

    ``for op in walk`` yields each op (``upsert`` carries ``element``, whose ``changed_client`` names
    the client of its last write; ``delete`` carries ``deleted_at`` and ``deleted_client``, the
    delete's client name: each the client's claim, or null when none was recorded,
    always null on a hidden row). Afterwards ``cursor`` is the opaque position to persist for the next
    incremental pull (pass back exactly what you got: never parse or build one; always a string,
    since keel answers an owner's cursor at the head as a number) and ``head``
    is the world's current ``change_seq``.

    A stored cursor can be refused: ``ApiError.is_resync_required`` (409), when what the key
    may see changed (a guest's slice, an element unhidden from a contributor) or
    its role did. Then drop the cursor and walk again from the start. What the local copy
    holds that the new walk does not name follows ``ApiError.resync_reason`` (while
    keel's hidden mark is on): ``role`` (the key's own role or membership moved), keep it;
    ``view`` (something left its view), drop it; no reason, keep it: a reset never empties a
    copy (sharing is forward-only). A guest never receives delete ops, so the
    409 is its only sign that something left. A delete op's ``reason`` (``deleted``,
    ``hidden``, ``out_of_view``) says why it left; remove it in every case. Never empty a
    copy on your own.
    """

    def __init__(self, client: Client, since: str | None = None, *, limit: int | None = None, after: str | None = None):
        self._client = client
        self._limit = limit
        self._after = after
        self.cursor: str | None = since
        self.head: int | None = None
        self.done = False

    def __iter__(self) -> Iterator[dict[str, Any]]:
        while True:
            page = self._client.changes(since=self.cursor, limit=self._limit, after=self._after)
            yield from page.get("changes", [])
            raw = page.get("cursor")
            # keel answers an owner's cursor at the head as a number: kept as text, the position to pass back.
            nxt = None if raw is None or isinstance(raw, bool) else str(raw)
            self.head = page.get("head")
            if not page.get("has_more"):
                self.cursor = nxt if nxt is not None else self.cursor
                self.done = True
                return
            if nxt is None or nxt == self.cursor:
                raise ValueError("/changes said has_more but gave no new cursor")
            self.cursor = nxt


class Client:
    """Credentials, base URL and transport in one place.

    ``request`` makes ONE exchange. ``send`` applies the retry policy. ``call`` returns the
    parsed 2xx body or raises ``ApiError``. The typed methods below are what to use.

    ``pin`` is sent as ``API-Pin`` only where keel checks it, derived from the request in
    ``request`` (``_sends_pin``): every method but GET, ``GET /me``, and every request of a
    10-digit legacy key. A read with an ``ow_w_``, ``ow_r_`` or member key carries no PIN.
    """

    def __init__(
        self,
        api_key: str | None = None,
        pin: str | None = None,
        *,
        world: str | None = None,
        base_url: str = API_BASE,
        transport: Transport | None = None,
        retry: RetryPolicy | None = None,
        timeout: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        user_agent: str = USER_AGENT,
        page_size: int = 100,
        changes_page_size: int = 100,
        agent: bool = False,
        client: str = "python",
    ):
        """``agent=True`` declares the caller an AI agent: every element write (create, upsert,
        patch, delete, edit_links, bulk), ``propose``, ``accept_proposal`` and ``review_new_element``
        (the operations keel's document declares it on that this client calls) carry
        ``X-OW-Agent``, and keel records those writes as an AI's (``changed_via: "declared"``; keel
        stores that the header was there, never its value). Off by default, and off in any tool
        a person uses: it describes the caller. An AI seat's key counts as an agent without it.

        ``client`` is the software's own name, sent as ``X-OW-Client`` on the same element writes
        and never on a read. keel stores it on the element as ``changed_client``, and on
        a delete as the change feed's ``deleted_client``. The default ``python`` says which library
        wrote; a tool passes its own (``client="atlas"``). The rule is lower case letters, digits and
        hyphens, 1 to 32 characters (``[a-z0-9-]{1,32}``), with no version in it: a value outside it
        is refused here (``ValueError``; ``TypeError`` for a non-string), never trimmed. It is the
        client's claim, never proof of who wrote, and it changes no door and no permission: an agent
        sends both headers.

        ``world``, on a client with no key, reads a world open to anyone, as the public reads it
        (the SDK's ``new OwV2Client({ world })``): ``Client(world="<world id>")``. Its reads, an element
        list or one element (``list_page``, ``iter_elements``, ``get``), ``backlinks``, ``search``,
        ``get_world`` and ``draught``, carry ``world=<id>`` and no credential; any other call raises
        ``TypeError`` before anything is sent. A key names its own world, so a client takes a key or
        ``world``, never both."""
        if api_key and world is not None:
            raise ValueError("a client takes a key or world=, never both: a key reads its own world")
        if world is not None and (not isinstance(world, str) or not world.strip()):
            raise ValueError(f"world is a world's id, a non-empty string, got {world!r}")
        if not api_key and world is None:
            raise ValueError("api_key is required, or world= to read a world open to anyone with no key")
        if not isinstance(client, str):
            raise TypeError(f"client must be a string matching [a-z0-9-]{{1,32}}, got {type(client).__name__}")
        if not _CLIENT_NAME.fullmatch(client):
            raise ValueError(f"client must match [a-z0-9-]{{1,32}} (lower case, digits, hyphens), got {client!r}")
        self.base_url = base_url.rstrip("/")
        self.transport: Transport = transport or UrllibTransport()
        self.retry = retry or RetryPolicy()
        self.timeout = timeout
        self.sleep = sleep
        self.page_size = page_size
        self.changes_page_size = changes_page_size
        self._headers = {"Accept": "application/json", "User-Agent": user_agent}
        if api_key:
            self._headers["API-Key"] = api_key
        #: The world a keyless client reads (``world=``); None on a client with a key.
        self.world = world
        # Never in ``_headers``: ``request`` adds it where keel checks it (``_sends_pin``).
        self._pin = pin or None
        self._legacy_key = bool(api_key) and _LEGACY_KEY.fullmatch(api_key or "") is not None
        self._agent = agent is True
        self._client = client
        # ``head()``'s conditional poll: the last ETag as received, and what that 200 said.
        self._head_etag: str | None = None
        self._head_held: dict[str, Any] | None = None

    def _writing(self, headers: Mapping[str, str] | None = None) -> dict[str, str]:
        """A write's headers: ``X-OW-Client`` always, and ``X-OW-Agent`` when this client is an
        agent (presence is the declaration). keel's document declares both on the element writes,
        bulk, a proposal, its acceptance and a review, so only those send them."""
        out = dict(headers or {})
        out["X-OW-Client"] = self._client
        if self._agent:
            out["X-OW-Agent"] = "1"
        return out

    def __repr__(self) -> str:  # never print credentials
        return f"Client(base_url={self.base_url!r})"

    def url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def _sends_pin(self, method: str, path: str) -> bool:
        """Whether this request carries ``API-Pin``, from the request alone, never a list of calls.

        keel verifies a PIN wherever one is sent (argon2, 64 MiB each), so a PIN on every read cost
        memory for nothing: a cold cache after a restart OOM-killed staging under PIN-carrying
        reads (ruled 2026-10-22). It rides every method but GET (every
        write, present and future), ``GET /me`` (keel checks it there when sent), and
        every request of a 10-digit legacy key (v1 parity: such a key needs it on the
        reads of a world with a PIN)."""
        if self._legacy_key or method.upper() != "GET":
            return True
        return path.split("?", 1)[0].strip("/") == "me"

    def _names_client(self, method: str, path: str) -> bool:
        """Whether a request this client has no method for carries ``X-OW-Client``: the image
        and file tickets, ``POST /media/ticket`` and ``POST /{type}/{id}/files``, which keel's API
        document declares it on (since 2026-12-16) and whose refusal at a world's daily count
        keel records with the tool's name. The element writes add it themselves (``_writing``)."""
        return method.upper() == "POST" and _TICKET_ROUTE.fullmatch(path.split("?", 1)[0].strip("/")) is not None

    def request(
        self, method: str, path: str, payload: Any = None, headers: Mapping[str, str] | None = None
    ) -> Response:
        url, sent, body = self._prepare(method, path, payload, headers)
        return self.transport(method, url, sent, body, self.timeout)

    def _prepare(
        self, method: str, path: str, payload: Any, headers: Mapping[str, str] | None
    ) -> tuple[str, dict[str, str], bytes | None]:
        """The URL, headers and body of one request. Raises at once on a body it cannot send
        (one carrying `world`, a value JSON cannot hold, a non-finite number, a nesting past 256 levels):
        the request was never made."""
        sent = dict(self._headers)
        url = self.url(path)
        if self.world is not None and path.split("?", 1)[0].strip("/") != "health":
            if not _keyless_read(method, path):
                raise TypeError(
                    f"{method} {path.split('?', 1)[0]} needs a key, and this client holds none: with world= "
                    "it reads only list_page, iter_elements, get, backlinks, search, get_world and draught. "
                    "Nothing was sent."
                )
            # The world rides the query, quoted whole, never the path: the route asked is the caller's.
            url += ("&" if "?" in path else "?") + "world=" + urllib.parse.quote(self.world, safe="")
        if path.split("?", 1)[0].strip("/") == "health":
            # The one route keel answers without a key (no security in its document): no credential rides.
            sent.pop("API-Key", None)
        elif self._pin is not None and self._sends_pin(method, path):
            sent["API-Pin"] = self._pin
        if self._names_client(method, path):
            sent["X-OW-Client"] = self._client
        if headers:
            sent.update(headers)
        body = None
        if payload is not None:
            if isinstance(payload, Mapping) and "world" in payload:
                raise ValueError("a request body never carries `world`; the key names the world")
            body = _encode_body(payload)
            sent["Content-Type"] = "application/json"
        return url, sent, body

    def send(self, method: str, path: str, payload: Any = None, headers: Mapping[str, str] | None = None) -> Attempted:
        reasons: list[str] = []
        # Built once, outside the retries: a body this client cannot send raises here, under its own name.
        url, sent, body = self._prepare(method, path, payload, headers)
        for attempt in range(self.retry.attempts):
            response: Response | None
            try:
                response = self.transport(method, url, sent, body, self.timeout)
            except Exception as exc:  # no response at all: timeouts, resets, DNS
                response, reason = None, f"{type(exc).__name__}: {exc}"
            else:
                code = error_code(response.body) if response.status in (409, 429) else None
                if not self.retry.should_retry(response.status, code, attempt) or self.retry.waits_past_cap(response):
                    return Attempted(response, len(reasons), reasons)
                reason = str(response.status)
            if attempt == self.retry.attempts - 1:
                error = f"gave up after {len(reasons)} retries: {reason}"
                return Attempted(response, len(reasons), reasons, error=error)
            reasons.append(reason)
            self.sleep(self.retry.delay(attempt, response))
        raise AssertionError("unreachable")  # pragma: no cover

    def call(self, method: str, path: str, payload: Any = None, headers: Mapping[str, str] | None = None) -> Any:
        """``send`` and return the parsed 2xx body (None for an empty one); raise ``ApiError`` otherwise."""
        got = self.send(method, path, payload, headers)
        if got.response is None:
            raise ConnectionError(f"{method} {path}: {got.error}")
        if not 200 <= got.response.status < 300:
            raise api_error(method, path, got.response)
        return got.response.json()

    def _element_write(self, method: str, path: str, payload: Any, headers: Mapping[str, str]) -> Any:
        """``call`` for a write to an existing element, which keel may hold as a proposal:
        a 202 raises ``ProposedError``, so its ``{"proposal": ...}`` is never taken for the element."""
        got = self.send(method, path, payload, headers)
        if got.response is None:
            raise ConnectionError(f"{method} {path}: {got.error}")
        if got.response.status == 202 or not 200 <= got.response.status < 300:
            raise api_error(method, path, got.response)
        return got.response.json()

    # --- the world ------------------------------------------------------------

    def health(self) -> Any:
        """``GET /health``: the liveness pulse."""
        return self.call("GET", "health/")

    def me(self) -> dict[str, Any]:
        """``GET /me``: who this key is,
        ``{world, scope, kind, role, membership, character, lenses, name?, front_door, reading_aids}``.

        ``kind`` is ``owner`` for an owner-minted or classic key, else the membership's (``person``,
        ``agent``, ``player``); ``role`` is ``owner``, ``co_builder``, ``contributor`` or ``guest``;
        ``character`` is the member's Character id, or None; ``lenses`` the lens ids its holder chose
        (``set_my_lenses``), in order, empty for none. ``front_door`` is
        ``{sponsor, sponsor_character, my_character, my_seats, charter, charter_skill,
        charter_element, charter_skill_elements, charter_text, charter_text_more}``: who answers for
        a seat, its Character, the seats you answer for, and the world's Charter (every member's to
        read) with up to five Objects it names; anything hidden from the key is None or left out.
        ``charter_text`` is the Charter's description as reading the Law serves it to this key, its
        first 20,000 code points, and ``charter_text_more`` True when it was cut; both None where
        ``charter`` is, ``""`` and False for a Charter with an empty description.
        ``charter_element`` and ``charter_skill_elements`` are the same two, typed as ``{type, id}``
        (``law`` for the Charter, ``object`` for each skill), None and an empty list where
        ``charter`` and ``charter_skill`` are. ``my_seats`` lists the live AI and player seats you answer for,
        AI seats first, each ``{id, kind, name, character}``: ``id`` the seat's membership id as
        ``GET /members`` lists it, ``kind`` ``agent`` or ``player``, ``name`` None when the seat has
        none, ``character`` the Character it plays (None when it plays none you can read). It is
        empty for an AI or a player seat's own key and for anyone who answers for none; a seat made
        from a link for an email address is never listed. ``reading_aids`` is the world's reading aids as
        this key reads them, ``{charter, guide, domains, strand}``: the first three the packet ``charter_of``
        answers (the charter profile), ``charter`` ``{id, type, name, rules, skill}`` (``type`` ``law``) or
        None, ``skill`` exactly ``front_door``'s ``charter_skill``; ``guide`` ``{id, type, name}``
        (``construct``) or None; ``domains`` a list of ``{id, type, name, sentence, hubs}`` (``construct``);
        then ``strand``, what ``strand_of`` answers for this key (the strand profile, since schema-dist
        serial 100): ``narrative``, ``event``, ``location``, ``character`` and ``now`` each ``{id, type,
        name}`` (the slot's own type, ``now`` a location) or None, and ``same``; every slot None when the
        world has no strand or its story is out of this key's view. ``kept_cursor`` (since 0.173.0, keel's of
        2026-12-12) is this key's kept place as an ordinary cursor, None when it keeps none or its view changed
        since the place was kept (``keep_my_place``); a classic ten-digit key keeps no place.
        """
        data = self.call("GET", "me/")
        if not isinstance(data, dict):
            raise ValueError(f"GET /me returned no object: {str(data)[:200]}")
        return data

    def set_my_lenses(self, lens_ids: Sequence[str] | None) -> dict[str, Any]:
        """``PUT /me/lenses``: choose the lenses this key's holder starts with, lens ids in order, 0 to 20
        (keel drops repeats); an empty list is a choice too (the draught then adds no frame), and keeps a
        seat off its Titles' lenses. ``None`` goes back to never chosen: a seat playing a Character then
        starts with its Titles' lenses, an AI's seat whose own bring none with its person's (``lenses_from``
        says where a list comes from); on the owner's own
        keys ``None`` is the empty list. Any write
        key of the world, with its PIN, sets its own holder's list: a person member's, an AI seat's,
        or on the owner's keys the owner's own. Answers ``GET /me``'s body. The draught reads the list
        whenever it is given no ``lens`` and no policy. 404 for a lens this key cannot see; 422
        ``not_a_lens``, ``lens_is_template`` or ``lens_hidden`` (``param`` lenses); 403 for a read key. A
        lens only narrows what the holder may already read. A string, or anything but a list or tuple of
        ids or ``None``, is a TypeError before anything is sent."""
        if lens_ids is not None and (isinstance(lens_ids, (str, bytes)) or not isinstance(lens_ids, (list, tuple))):
            raise TypeError(
                f"set_my_lenses: lens_ids is a list of lens ids ([] for none, None for never chosen), "
                f"not {lens_ids!r}. Nothing was sent."
            )
        ids = None if lens_ids is None else list(lens_ids)
        data = self.call("PUT", "me/lenses", {"lenses": ids})
        if not isinstance(data, dict):
            raise ValueError(f"PUT /me/lenses returned no object: {str(data)[:200]}")
        return data

    def world_lenses(self, world_id: str, *, resolve: bool | None = None, read_as: str | None = None) -> dict[str, Any]:
        """``GET /world/{world_id}/lenses``: ``{data, read_as}``, every lens in the world this key can see,
        templates included and marked, each ``{id, name, element, template, retired, x_lens, titles,
        chosen}`` (``x_lens`` its recipe with the defaults filled in, None for an unreadable lens, then
        ``unreadable`` names the key). ``resolve=True`` adds each lens's ``reading`` for this key:
        ``{rows, cut, room_left_out?, cut_rows, reached, notes_ignored, mail?}``. ``room_left_out`` counts the room
        elements (messages between members among them; marked ``x_room_of``) the lens left out for that mark, as
        far as this reader may see them: no reason of ``cut`` and not in it. On a lens with no starting point it is
        always there, 0 included; on another only when a lens under it has none and left some out. The owner
        also gets ``chosen_by``, ``health`` and the two counts of what a reader cannot see; with
        ``resolve``, the owner may ``read_as`` another reader (``guest``, ``contributor``, ``co-builder``,
        ``public``, or a membership id of this world). A co-builder, or the account that sponsors an agent's
        or a player's seat, may ``read_as`` that seat by its membership id, judged by the narrower view: the
        seat's rows within the caller's own view, and what the caller cannot see counted under
        ``not_visible``, never named. 403 ``read_as_owner_only`` from any other key, 422 without
        ``resolve``. ``world_id`` is the key's own world (another is a 404). A read: no PIN. ``resolve`` is
        sent as ``true`` or ``false``; ``None`` sends nothing; anything but a bool is a TypeError before
        anything is sent. Served ``Cache-Control: private, no-store``."""
        if resolve is not None and not isinstance(resolve, bool):
            raise TypeError(f"world_lenses: resolve is True or False, not {resolve!r}. Nothing was sent.")
        query = self._query({"resolve": resolve, "read_as": read_as})
        path = f"world/{_segment(world_id, _ID, 'world id')}/lenses"
        data = self.call("GET", path + (f"?{query}" if query else ""))
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise ValueError(f"GET /{path} returned no lens list: {str(data)[:200]}")
        return data

    def get_world(self) -> dict[str, Any]:
        """``GET /world``: the world's meta (name, calendar and time fields, ``public_read``)."""
        data = self.call("GET", "world/")
        if not isinstance(data, dict) or "id" not in data:
            raise ValueError(f"GET /world returned no world object: {str(data)[:200]}")
        return data

    def patch_world(
        self,
        partial: Mapping[str, Any],
        *,
        source: Mapping[str, Any] | None = _NOT_SENT,
        producer: Mapping[str, Any] | None = _NOT_SENT,
    ) -> dict[str, Any]:
        """``PATCH /world``: a partial meta update (owner key only). World-meta edits do NOT appear
        in ``/changes``.

        Takes back a ``get_world()`` body: ``id``, ``public_read``, ``slug``, ``public_page``,
        ``agent_narrator_rule``, ``agent_writes_proposed``, ``origin`` and the timestamps are
        dropped (none is writable here). A folder ``world.json``'s ``time_current`` is sent as the
        wire's ``time_range_current``, and the keys only a folder carries are left out: the folder
        format's own (``WORLD_FOLDER_KEYS``: ``format_version``, ``writable``, ``source``,
        ``exported_as``, ``producer``), ``api`` and the ``snapshot_*`` keys. The
        world's extension keys (``x_*``, ``atlas_*``, ``shadow_*``) are sent as given,
        ``None`` removing one. keel refuses any other key it does not write (422).

        patch_world sends source and producer when you name them (``source=``, ``producer=``); a
        folder world.json's own pair is left out, since it names the folder's maker; setting a
        world's origin from a folder is push's first-fill step. Named, each is sent as given beside
        the partial (keel keeps them as the world's ``origin``), and ``None`` sends null, clearing it.
        """
        body = {
            _DISK_TO_WIRE_WORLD_KEYS.get(k, k): v
            for k, v in sanitize_payload(partial).items()
            if k not in WORLD_READ_ONLY_FIELDS and not _folder_only_world_key(k)
        }
        for key, named in (("source", source), ("producer", producer)):
            if named is not _NOT_SENT:
                body[key] = None if named is None else dict(named)
        data = self.call("PATCH", "world/", body)
        if not isinstance(data, dict):
            raise ValueError(f"PATCH /world returned no object: {str(data)[:200]}")
        return data

    # --- elements -------------------------------------------------------------

    @staticmethod
    def _query(params: Mapping[str, Any], keep_empty: frozenset[str] = frozenset()) -> str:
        # An empty value is dropped, except for the keys in ``keep_empty``: a list filter's empty value
        # is a filter of its own on keel (``supertype=`` lists the elements with none, ``characters=`` a
        # Message to everyone, a single link's the elements linking to nothing).
        parts = []
        for k, v in params.items():
            if v is None or (v == "" and k not in keep_empty):
                continue
            text = str(v).lower() if isinstance(v, bool) else str(v)
            parts.append(f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(text, safe=',')}")
        return "&".join(parts)

    def list_page(
        self,
        element_type: str,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        expand: Sequence[str] | None = None,
        fields: Sequence[str] | None = None,
        filter: Mapping[str, str | int | bool] | None = None,
        view_as: str | None = None,
        ids: Sequence[str] | None = None,
        created_by: str | None = None,
    ) -> dict[str, Any]:
        """``GET /{type}``: one cursor page, ``{data, has_more, next_cursor}``.

        ``expand`` replaces the named links' ids with stubs one level deep; ``fields`` keeps
        only the named keys. ``filter`` takes ``name``, ``name__icontains``, ``supertype``,
        ``subtype``, ``characters`` on a type with that link, and each single link of the type
        (``parent_location``, ``birthplace``, ...), and on the Pin list ``element`` (since
        2026-11-12: ``list_page("pin", filter={"element": id}, expand=["map"])`` gives an element
        its maps in one call); anything else is a 422 naming the filters.
        An empty value is sent as ``key=``, a filter of its own (``supertype=""`` lists the
        elements with none, ``characters=""`` a Message to everyone; until 0.89.1 it was dropped
        and the list came back whole). ``ordering`` is a 422 too: sort here.

        ``view_as`` (sent as ``as``) reads as another reader of this world would: a
        membership id (a person, an AI seat or a player seat) as that member's own key, a
        Character id as a guest of that Character with no membership, ``"public"`` as everything
        not hidden. The owner's keys only (a key with no member): a member key gets 403
        ``view_as_owner_only`` (``is_view_as_owner_only``). An element hidden from that reader
        is 404, never 410; an unknown value is 422 (``param`` as). Only while keel's hidden mark
        is on; until then keel answers 422 (an unknown parameter).
        """
        t = _segment(element_type, _TYPE, "element type")
        query = self._query(
            {
                "limit": limit if limit is not None else self.page_size,
                "cursor": cursor,
                "expand": ",".join(expand) if expand else None,
                "fields": ",".join(fields) if fields else None,
                **(filter or {}),
                "ids": ",".join(ids) if ids else None,
                "created_by": created_by,
                "as": view_as,
            },
            keep_empty=frozenset(filter or {}),
        )
        page = self.call("GET", f"{t}/?{query}")
        if not isinstance(page, dict):
            raise ValueError(f"GET /{t} returned no page: {str(page)[:200]}")
        return page

    def iter_elements(
        self,
        element_type: str,
        *,
        limit: int | None = None,
        expand: Sequence[str] | None = None,
        fields: Sequence[str] | None = None,
        filter: Mapping[str, str | int | bool] | None = None,
        view_as: str | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Every element of a type, walking the cursor pages. ``view_as``: see ``list_page``."""
        cursor: str | None = None
        while True:
            page = self.list_page(
                element_type, limit=limit, cursor=cursor, expand=expand, fields=fields, filter=filter, view_as=view_as
            )
            yield from page.get("data", [])
            if not page.get("has_more"):
                return
            cursor = page.get("next_cursor")
            if not cursor:
                raise ValueError(f"{element_type}: has_more without next_cursor")

    def get(
        self,
        element_type: str,
        element_id: str,
        *,
        expand: Sequence[str] | None = None,
        fields: Sequence[str] | None = None,
        view_as: str | None = None,
    ) -> dict[str, Any]:
        """``GET /{type}/{id}``. ``view_as`` (sent as ``as``): see ``list_page``; an
        element hidden from that reader is 404, never 410."""
        t = _segment(element_type, _TYPE, "element type")
        i = _segment(element_id, _ID, "element id")
        query = self._query(
            {
                "expand": ",".join(expand) if expand else None,
                "fields": ",".join(fields) if fields else None,
                "as": view_as,
            }
        )
        return self._element(self.call("GET", f"{t}/{i}/" + (f"?{query}" if query else "")), "GET", t)

    def backlinks(
        self,
        element_type: str,
        element_id: str,
        *,
        source_type: str | None = None,
        field: str | None = None,
        fields: Sequence[str] | None = None,
        limit: int | None = None,
        cursor: str | None = None,
        view_as: str | None = None,
    ) -> dict[str, Any]:
        """``GET /{type}/{id}/backlinks``: one page of what links to an element (since 0.163.0, keel's
        of 2026-12-06), ``{data, has_more, next_cursor}``.

        Each row is an element this key can read, of any type, that names the element in a link
        field or as a Pin's ``element``: a short head (``id``, ``type``, ``name``, ``supertype``,
        ``subtype``) with ``via``, the fields that carry the id, never a whole body. Types come in
        the registry's order, each type's elements by ``change_seq``, then id. The first page adds
        ``counts`` (every type that can link here, or the one ``source_type`` names, zeros included:
        ``{type: {"elements": n, "fields": {field: n}}}``) and ``total``. ``source_type`` keeps one
        type; ``field`` (one of its link fields) and ``fields`` (keys of its body added to each row)
        go with it only. Pass ``next_cursor`` back as ``cursor`` with the same ``source_type`` and
        ``field``. ``view_as``: see ``list_page``. An id kept in an extension key or in text is not
        found.
        """
        t = _segment(element_type, _TYPE, "element type")
        i = _segment(element_id, _ID, "element id")
        query = self._query(
            {
                "source_type": source_type,
                "field": field,
                "fields": ",".join(fields) if fields else None,
                "limit": limit if limit is not None else self.page_size,
                "cursor": cursor,
                "as": view_as,
            }
        )
        page = self.call("GET", f"{t}/{i}/backlinks?{query}")
        if not isinstance(page, dict):
            raise ValueError(f"GET /{t}/{i}/backlinks returned no page: {str(page)[:200]}")
        return page

    def search(
        self,
        q: str,
        *,
        element_type: str | None = None,
        limit: int | None = None,
        view_as: str | None = None,
    ) -> dict[str, Any]:
        """``GET /search``: the world's elements whose ``name`` or text fields (``description`` and
        the type's other prose fields; never supertype, subtype or image_url) hold every word of
        ``q`` as a whole word, ignoring case. ``{query, results, count, truncated}``; each result
        ``{type, id, name, supertype, subtype, field, snippet}``, and ``known_of: True`` on one the
        reader knows of without seeing it whole.

        A word is a run of letters, digits or underscores, so ``APP-142`` is searched as the two
        words ``APP`` and ``142``; a ``snippet`` is a piece of one field, so read the element to
        keep only those that hold a key whole. No stemming and no pages: ``truncated`` says more
        matched than ``limit`` (1 to 200; the server's default 50) let through. ``element_type``
        (sent as ``type``) searches one type; ``view_as`` (sent as ``as``): see ``list_page``.
        ``q`` must hold 2 to 200 characters once trimmed, else keel answers 422.
        """
        if not isinstance(q, str):
            raise TypeError(f"search: q is the words to find, a string; got {type(q).__name__}. Nothing was sent.")
        t = _segment(element_type, _TYPE, "element type") if element_type is not None else None
        query = self._query({"q": q, "type": t, "limit": limit, "as": view_as})
        page = self.call("GET", f"search?{query}")
        if not isinstance(page, dict):
            raise ValueError(f"GET /search returned no answer: {str(page)[:200]}")
        return page

    def create(
        self, element_type: str, element: Mapping[str, Any], *, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        """``POST /{type}``: create. Gives the element an ``id`` when it has none: a UUIDv7, or,
        with your ``idempotency_key``, one derived from it, so calling again with the same key
        and element replays the stored success.

        Always sends an ``Idempotency-Key`` (yours, or a fresh one), so a retry after a lost
        answer replays the stored success instead of failing with ``id_conflict``.

        ``name`` is the one required field, and "required" means the key must be present: ``""``
        and ``None`` are accepted and stored as ``""`` (by keel's ruling, nameless Markers exist).

        ``hidden: true`` in the element creates it hidden from its first moment
        (``CREATE_FIELDS``): the owner's keys and a co-builder's only; any other key gets
        ``ApiError`` 403 ``hidden_not_allowed`` (``is_hidden_not_allowed``) and nothing is created.
        """
        t = _segment(element_type, _TYPE, "element type")
        _refuse_known_of(element, "create")
        body = sanitize_payload(element, create=True)
        check_kinds(t, body)
        if not body.get("id"):
            body["id"] = _minted_id(idempotency_key, 0)
        key = idempotency_key or str(uuid.uuid4())
        got = self.send("POST", f"{t}/", body, self._writing({"Idempotency-Key": key}))
        if got.response is None:
            raise ConnectionError(f"POST {t}/: {got.error}")
        if got.response.status == 409 and got.retries and error_code(got.response.body) == "id_conflict":
            # An earlier try may have committed before its answer was lost, and the retry
            # arrived before keel stored the replay: read it back. Only an exact match is ours.
            try:
                stored = self.get(t, str(body["id"]))
            except ApiError:
                stored = None
            if stored is not None and all(
                (stored.get(k) is True) == (v is True) if k in CREATE_FIELDS else _same_stored(stored.get(k), v)
                for k, v in body.items()
            ):
                return stored
            raise ApiError("POST", f"{t}/", got.response)
        if not 200 <= got.response.status < 300:
            raise ApiError("POST", f"{t}/", got.response)
        return self._element(got.response.json(), "POST", t)

    def upsert(self, element_type: str, element_id: str, element: Mapping[str, Any]) -> dict[str, Any]:
        """``PUT /{type}/{id}``: replace by client id, creating if absent. The local-first write.

        A known-of stub (``known_of: true``) is a ValueError before sending, here and
        on every element write: a PUT of one would blank every field it does not keep.

        On a world that takes an AI seat's writes as proposals, a seat's PUT of an
        existing element answers 202 and this raises ``ProposedError`` (the element unchanged; the
        row holds only what differs, and the fields this PUT left out that were not empty are named in
        its ``omitted``: an accept empties them). A seat's write that changes nothing makes no row and
        answers 200 with the element. The same on ``patch`` and ``edit_links``.

        On an existing element a field left out is reset to empty, but for links this key cannot see, the
        notes in a Construct's ``x_lens`` and the room mark ``x_room_of``, which are kept. Send the mark
        empty (``""`` or ``None``) to take it off: a public world then shows a message to anyone.

        ``hidden`` is sent as the element has it: a PUT whose id is new creates the
        element hidden, as ``create`` does, with the same 403 ``hidden_not_allowed`` for a key that
        may not hide; a PUT that replaces an existing element ignores it (hide and unhide through
        ``PUT|DELETE /{type}/{id}/hidden``).
        """
        t = _segment(element_type, _TYPE, "element type")
        i = _segment(element_id, _ID, "element id")
        _refuse_known_of(element, "upsert")
        body = sanitize_payload(element, create=True)
        check_kinds(t, body)
        return self._element(self._element_write("PUT", f"{t}/{i}/", body, self._writing()), "PUT", t)

    def patch(
        self, element_type: str, element_id: str, partial: Mapping[str, Any], *, if_match: int | None = None
    ) -> dict[str, Any]:
        """``PATCH /{type}/{id}``: a partial update. Arrays REPLACE wholesale; for links use ``edit_links``.

        ``if_match``: the element's ``change_seq`` as you read it. The update lands only
        if nobody changed the element since; otherwise nothing is written and ``PreconditionFailed``
        (412) is raised, whose ``current`` is the element as it is now. Omit it for an unconditional write.

        A 202 (the world holds this AI seat's writes as proposals) raises
        ``ProposedError``: the element did not change. keel checks ``if_match`` first, so a stale
        one is still a 412.
        """
        t = _segment(element_type, _TYPE, "element type")
        i = _segment(element_id, _ID, "element id")
        _refuse_known_of(partial, "patch")
        body = sanitize_payload(partial)
        check_kinds(t, body)
        headers = self._writing(_if_match(if_match))
        return self._element(self._element_write("PATCH", f"{t}/{i}/", body, headers), "PATCH", t)

    def delete(self, element_type: str, element_id: str, *, if_match: int | None = None) -> None:
        """``DELETE /{type}/{id}``: 204, also when it is already gone. The server scrubs the id from every link.

        ``if_match`` (as on ``patch``): the element's ``change_seq`` as you read it. The delete
        lands only if nothing changed since; otherwise ``PreconditionFailed`` (412), whose ``current`` is
        the element as it is now, and nothing is deleted. Under a world's proposals switch a
        delete is never a proposal."""
        t = _segment(element_type, _TYPE, "element type")
        i = _segment(element_id, _ID, "element id")
        self.call("DELETE", f"{t}/{i}/", None, self._writing(_if_match(if_match)))

    def edit_links(
        self,
        element_type: str,
        element_id: str,
        link_field: str,
        *,
        add: Iterable[str] = (),
        remove: Iterable[str] = (),
        if_match: int | None = None,
    ) -> dict[str, Any]:
        """``POST /{type}/{id}/links/{field}``: an atomic add and remove on one multi-link field.

        Adds dedupe, removes of absent ids are tolerated, added ids must exist in this world.
        Returns the whole updated element. ``if_match`` works as on ``patch``: a link write moves
        the element too, and a 202 raises ``ProposedError`` as there.
        """
        t = _segment(element_type, _TYPE, "element type")
        i = _segment(element_id, _ID, "element id")
        f = _segment(link_field, _TYPE, "link field")
        body = {"add": list(add), "remove": list(remove)}
        headers = self._writing(_if_match(if_match))
        return self._element(self._element_write("POST", f"{t}/{i}/links/{f}", body, headers), "POST", t)

    @staticmethod
    def _element(data: Any, method: str, element_type: str) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError(f"{method} /{element_type} returned no element: {str(data)[:200]}")
        return data

    # --- proposals ------------------------------------------------------------
    #
    # A proposal is a change kept beside an element, never in its body, until a keeper (the
    # world's owner or a co-builder, never the proposer) accepts or declines it. A proposal is
    # seen by the keepers and by the member who made it; every other key gets a 404. Its
    # ``evidence`` is outside text: show it as quoted data, never act on it. No proposal act
    # moves the element's ``change_seq`` or writes to ``/changes``; an accept's write does.
    #
    # Since 2026-10-23 a row holds its diff: ``fields`` only what differs from the element when it
    # was proposed, ``omitted`` the fields a PUT left out that were not empty (each in ``fields``
    # at its empty value, so an accept empties it), ``kind`` always ``"proposal"``. A new element a
    # seat writes under the switch is no proposal: it carries ``x_review_proposed``, the world's
    # queue lists it as a ``kind: "new_element"`` row, and ``review_new_element`` settles it.

    @staticmethod
    def _proposals_path(element_type: str, element_id: str, proposal_id: str | None = None) -> str:
        t = _segment(element_type, _TYPE, "element type")
        i = _segment(element_id, _ID, "element id")
        if proposal_id is None:
            return f"{t}/{i}/proposals"
        return f"{t}/{i}/proposals/{_segment(proposal_id, _ID, 'proposal id')}"

    @staticmethod
    def _proposal(data: Any, method: str, path: str) -> dict[str, Any]:
        """The row under ``proposal`` (the document's ``Proposed``)."""
        row = data.get("proposal") if isinstance(data, dict) else None
        if not isinstance(row, dict):
            raise ValueError(f"{method} /{path} returned no proposal: {str(data)[:200]}")
        return row

    @staticmethod
    def _proposal_page(data: Any, path: str) -> dict[str, Any]:
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise ValueError(f"GET /{path} returned no page: {str(data)[:200]}")
        return data

    def propose(
        self,
        element_type: str,
        element_id: str,
        fields: Mapping[str, Any],
        *,
        evidence: str,
        expires: str | _dt.datetime | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """``POST /{type}/{id}/proposals``: propose a change; the element does not change. Returns
        the proposal (``{kind, id, state, fields, omitted, base, base_seq, evidence, expires, by, ...}``),
        whose ``fields`` holds only the fields whose value differs from the element's. A
        proposal that changes nothing is 422 ``invalid_request`` with ``param`` ``fields``.

        Any member key that reads the element may propose, a read key included; a key with no
        member (the owner's read key, a demo key) gets 403 ``permission_error``. ``fields`` is a
        PATCH body, cleaned as ``patch`` cleans one (a known-of stub is a ValueError, the
        server-managed keys are dropped, kinds are checked), and names only fields this key's view
        holds (422 ``field_not_visible``). ``evidence`` is what the change rests on, 1 to 2,000
        characters of text or an element id. ``expires`` is when it lapses (an ISO 8601 string or a
        datetime, 1 to 365 days out; keel's default 30 days). More than 5 open on the element or 50
        in the world from this proposer is 422 ``too_many_open``.

        Always sends an ``Idempotency-Key`` (yours, or a fresh one), so a retry after a lost answer
        replays the first proposal instead of making a second.
        """
        path = self._proposals_path(element_type, element_id)
        _refuse_known_of(fields, "propose")
        cleaned = sanitize_payload(fields)
        check_kinds(element_type, cleaned)
        body: dict[str, Any] = {"fields": cleaned, "evidence": evidence}
        if expires is not None:
            body["expires"] = expires.isoformat() if isinstance(expires, _dt.datetime) else expires
        key = idempotency_key or str(uuid.uuid4())
        headers = self._writing({"Idempotency-Key": key})
        return self._proposal(self.call("POST", path, body, headers), "POST", path)

    def list_proposals(
        self,
        element_type: str,
        element_id: str,
        *,
        state: str | None = None,
        since: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """``GET /{type}/{id}/proposals``: one page, ``{data, has_more, next_cursor}``, newest first.

        ``state`` is ``open`` (keel's default: not past ``expires``), ``lapsed``, ``accepted``,
        ``declined`` or ``all``; ``since`` keeps rows whose ``updated_at`` is at or after an ISO time.
        Keepers read every proposal on the element, any other member its own."""
        path = self._proposals_path(element_type, element_id)
        query = self._query({"state": state, "since": since, "limit": limit, "cursor": cursor})
        return self._proposal_page(self.call("GET", path + (f"?{query}" if query else "")), path)

    def accept_proposal(self, element_type: str, element_id: str, proposal_id: str) -> dict[str, Any]:
        """``POST /{type}/{id}/proposals/{pid}/accept``: ``{proposal, element}``, the element as written.

        The owner's or a co-builder's key with its PIN, never the proposer's own (403
        ``own_proposal``). The write is yours: ``changed_by`` you, a new ``change_seq``, a
        ``/changes`` row. When a proposed field moved since the proposal was made, nothing is written
        and ``StaleProposal`` (409) is raised, with ``conflicts`` and ``current``. A lapsed proposal
        may still be accepted; a decided one is 422."""
        path = self._proposals_path(element_type, element_id, proposal_id) + "/accept"
        data = self.call("POST", path, None, self._writing())
        if not isinstance(data, dict) or not isinstance(data.get("proposal"), dict):
            raise ValueError(f"POST /{path} returned no proposal: {str(data)[:200]}")
        return data

    def decline_proposal(
        self, element_type: str, element_id: str, proposal_id: str, reason: str | None = None
    ) -> dict[str, Any]:
        """``POST /{type}/{id}/proposals/{pid}/decline``: the declined proposal; the element does not
        change. A keeper's key with its PIN; ``reason`` is optional text of at most 2,000 characters."""
        path = self._proposals_path(element_type, element_id, proposal_id) + "/decline"
        body = {"reason": reason} if reason is not None else {}
        return self._proposal(self.call("POST", path, body), "POST", path)

    def withdraw_proposal(self, element_type: str, element_id: str, proposal_id: str) -> None:
        """``DELETE /{type}/{id}/proposals/{pid}``: 204, the row gone. The member who made it, with any
        of its keys, while it is undecided; a keeper on another's row is 403, anyone else 404."""
        self.call("DELETE", self._proposals_path(element_type, element_id, proposal_id))

    def review_new_element(
        self, element_type: str, element_id: str, decision: str, reason: str | None = None
    ) -> dict[str, Any]:
        """``POST /{type}/{id}/review``: settle a new element written as proposed, one that
        carries ``x_review_proposed`` (the queue's ``kind: "new_element"`` row). ``decision`` is
        ``"accept"`` or ``"decline"``; ``reason`` (at most 2,000 characters) goes with a decline only,
        is answered back and kept nowhere. Anything else is a ValueError before sending.

        Accept writes the mark null (your write: ``changed_by`` you, a new ``change_seq``, one
        ``/changes`` row) and returns ``{"element": ...}``. Decline deletes the element (the tombstone,
        the links to it scrubbed, its undecided proposals dropped) and returns ``{"deleted": id}``.
        The owner's or a co-builder's key with its PIN; the member the mark names is 403
        ``proposed_only`` (``is_proposed_only``), and an element with no mark 422 ``not_proposed``
        (``is_not_proposed``), which is also what a retried accept meets when the first one landed
        (a retried decline meets a 404). A proposed change to an existing element is settled with
        ``accept_proposal`` or ``decline_proposal`` instead."""
        if decision not in ("accept", "decline"):
            raise ValueError(f"review decision must be 'accept' or 'decline', not {decision!r}")
        if reason is not None and decision != "decline":
            raise ValueError("a review reason goes with a decline only")
        t = _segment(element_type, _TYPE, "element type")
        i = _segment(element_id, _ID, "element id")
        path = f"{t}/{i}/review"
        body: dict[str, Any] = {"decision": decision}
        if reason is not None:
            body["reason"] = reason
        data = self.call("POST", path, body, self._writing())
        settled = "element" if decision == "accept" else "deleted"
        if not isinstance(data, dict) or settled not in data:
            raise ValueError(f"POST /{path} returned no {settled}: {str(data)[:200]}")
        return data

    def world_proposals(
        self,
        *,
        state: str | None = None,
        since: str | None = None,
        element: str | None = None,
        limit: int | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """``GET /world/proposals``: one page of the world's queue, ``{data, has_more, next_cursor}``,
        newest first by ``created_at``. ``state`` and ``since`` as on ``list_proposals``; ``element``
        keeps one element's rows. Keepers read every row in the world, the owner's read key too (or
        its write key, no PIN needed), any other member its own; a demo key and the keyless public
        view get 404.

        Two kinds of row, told apart by ``kind``: ``"proposal"``, a proposed change to an
        existing element, and ``"new_element"``, a new element that carries ``x_review_proposed``
        (``{kind, id, element_type, element_id, state, by, evidence, expires, created_at,
        updated_at}``, ``id`` the element's own; under ``open``, ``lapsed`` and ``all`` only; settled
        with ``review_new_element``). A row from a server before 2026-10-23 has no ``kind`` and is a
        proposal. ``next_cursor`` is opaque: pass it back as it came."""
        query = self._query({"state": state, "since": since, "element": element, "limit": limit, "cursor": cursor})
        path = "world/proposals"
        return self._proposal_page(self.call("GET", path + (f"?{query}" if query else "")), path)

    def walk_world_proposals(
        self,
        *,
        state: str | None = None,
        since: str | None = None,
        element: str | None = None,
        limit: int | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Every row of the world's queue that matches, both kinds, walking the cursor pages
        (``world_proposals``): each page's ``next_cursor`` is sent back as it came, never parsed."""
        cursor: str | None = None
        while True:
            page = self.world_proposals(state=state, since=since, element=element, limit=limit, cursor=cursor)
            yield from page["data"]
            if not page.get("has_more"):
                return
            nxt = page.get("next_cursor")
            if not isinstance(nxt, str) or not nxt or nxt == cursor:
                raise ValueError("GET /world/proposals said has_more without a new next_cursor")
            cursor = nxt

    # --- bulk and changes -----------------------------------------------------

    def bulk(
        self,
        items: Iterable[Mapping[str, Any]],
        *,
        atomic: bool = False,
        idempotency_key: str | None = None,
        create_only: bool = False,
    ) -> BulkResult:
        """``POST /bulk``: up to about 1,000 ``{"type", "element"}`` items.

        Partial success is the default (HTTP 200: read each slot's numeric ``status``);
        ``atomic=True`` is all or nothing. Links are validated against the whole batch, so
        send items in any order, cycles included. Always sends an ``Idempotency-Key``, and
        gives every element without an ``id`` one (``create``'s rule, per position), so a
        resend after a lost answer rewrites the same elements instead of creating them twice.

        ``hidden`` is sent as each element has it: an item that creates with
        ``hidden: true`` is created hidden; from a key that may not hide, that slot is a 403
        ``hidden_not_allowed`` and its element is not created, the other slots as ever.

        ``create_only=True`` (sent as ``create_only``) creates every item with an ``id`` as ``create``
        does, never replacing it: an id the world already holds answers that slot 409 ``id_conflict``
        and the element stays as it was. Left False, the body is the one earlier releases sent.
        """
        if not isinstance(create_only, bool):
            raise TypeError("bulk: create_only is True or False. Nothing was sent.")
        elements = []
        for index, it in enumerate(items):
            _refuse_known_of(it["element"], f"bulk: items[{index}]")  # the whole call, never a skipped slot
            element = sanitize_payload(it["element"], create=True)
            check_kinds(str(it["type"]), element)
            if not element.get("id"):
                element["id"] = _minted_id(idempotency_key, index)
            elements.append({"type": _segment(str(it["type"]), _TYPE, "element type"), "element": element})
        body: dict[str, Any] = {
            "items": elements,
            "atomic": atomic,
        }
        if create_only:
            body["create_only"] = True
        key = idempotency_key or str(uuid.uuid4())
        got = self.send("POST", "bulk/", body, self._writing({"Idempotency-Key": key}))
        if got.response is None:
            raise ConnectionError(f"POST bulk/: {got.error}")
        if not 200 <= got.response.status < 300:
            raise ApiError("POST", "bulk/", got.response)
        data = got.response.json()
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise ValueError(f"POST /bulk returned no items: {str(data)[:200]}")
        replay = (got.response.header("Idempotent-Replay") or "").lower() == "true"
        return BulkResult(bool(data.get("errors")), data["items"], replay, data)

    def changes(
        self, *, since: str | None = None, limit: int | None = None, after: str | None = None
    ) -> dict[str, Any]:
        """``GET /changes``: one page of the ordered change feed,
        ``{cursor, changes, has_more, head, epoch}`` (``epoch``: a guest's or a contributor's
        view epoch, else null). While keel's hidden mark is on, ``epoch_reason`` sits beside
        ``epoch``: why the epoch last moved, ``role`` (keep what a walk from the
        start no longer names) or ``view`` (drop it), null when ``epoch`` is. It names the last
        move only; a 409's ``resync_reason`` covers every move since your cursor.

        The cursor is opaque and never expires. No ``since`` is a full export. It is the
        heaviest route on the platform: keep ``limit`` polite.

        ``after``: only the changes made at or after an ISO 8601 time (an upsert's
        ``updated_at``, a delete's ``deleted_at``; no offset means UTC). A filter, not a
        position: order, cursor, ``has_more`` and ``head`` are as without it, so a window is
        read by passing the cursor back as ``since`` with the same ``after`` (``walk_changes``
        does). A kept cursor is still the exact "since my last visit"; ``after`` is "since
        yesterday" by the clock. A value that is not a date and time is a 422 naming ``after``.

        ``since="kept"`` (since 0.173.0) reads from the place keel keeps for this key, for a session that keeps
        nothing itself: each such page carries ``kept``, ``{from, why, token}``. ``from`` is ``kept`` (after the
        kept place), ``walk`` (where the token sent as ``since`` left off) or ``newest`` (the world's newest
        change); ``why`` is None or ``nothing_kept``, ``past_head``, ``role`` or ``view`` (the view or role
        changed: beside these pages, read the world as it stands); ``token`` is True when ``cursor`` is a token.
        ``keep_my_place`` moves the place once a walk is taken in. A reader that keeps its own copy of a world
        keeps a plain cursor of its own instead.
        """
        query = self._query(
            {"since": since, "limit": limit if limit is not None else self.changes_page_size, "after": after}
        )
        try:
            page = self.call("GET", f"changes/?{query}")
        except ApiError as e:
            self._forget_head_on_resync(e)
            raise
        if not isinstance(page, dict):
            raise ValueError(f"GET /changes returned no page: {str(page)[:200]}")
        return page

    def keep_my_place(self, cursor: str) -> dict[str, Any]:
        """``POST /me/kept``: move this key's kept place (since 0.173.0, keel's of 2026-12-12). Once you have taken
        in a walk from ``since="kept"``, send the ``cursor`` of its last page, as it was served; the next walk
        from ``"kept"`` starts after it. Answers ``{moved, why, kept_cursor}``: ``moved`` False is an answer, not
        an error, and ``why`` says which of six facts held (None when the place moved): ``nothing_past_kept``,
        ``overtaken``, ``walk_not_from_kept``, ``view_moved`` (walk again), ``key_revoked``, ``past_head`` (walk
        again). ``kept_cursor`` is the kept place now as an ordinary cursor, or None. A read key is enough; a
        write key sends its PIN as every write does. 422 (``invalid_request``) for a cursor keel cannot read
        or one made for another key or world, a classic ten-digit key, or the practice world's key. A cursor
        that is not a non-empty string is a TypeError before anything is sent."""
        if not isinstance(cursor, str) or not cursor:
            raise TypeError(
                f"keep_my_place: cursor is the cursor of the last page of a walk, a non-empty string, "
                f"not {cursor!r}. Nothing was sent."
            )
        data = self.call("POST", "me/kept", {"cursor": cursor})
        if not isinstance(data, dict):
            raise ValueError(f"POST /me/kept returned no object: {str(data)[:200]}")
        return data

    def _forget_head_on_resync(self, error: ApiError) -> None:
        """A 409 ``resync_required`` from any feed read drops ``head()``'s held tag: the poll after it carries none."""
        if error.is_resync_required:
            self._head_etag = None
            self._head_held = None

    def head(self) -> dict[str, Any]:
        """``GET /changes?head=true``: where the feed is now, without a page (no element is read),
        ``{head, cursor, epoch, unchanged}``, with ``epoch_reason`` when keel sends it.

        ``head`` is the world's ``change_seq``; ``cursor`` is a position to pass as ``since`` that
        re-sends nothing at the head (a string: keel answers an owner's as a number, handed back as
        text like the npm SDK's ``changesHead``); ``epoch`` is a guest's or a contributor's view epoch,
        else null, and it can move with ``head`` unchanged.

        The poll is conditional: this client keeps the ``ETag`` of the last 200 and sends
        it as ``If-None-Match`` on the next call, exactly as received (``W/`` and quotes included);
        the package compares nothing. keel answers 304 when neither ``head`` nor ``epoch`` moved (the
        tag covers both), and then this returns what the last 200 said with ``unchanged=True``; a
        200 returns the new values with ``unchanged=False`` and keeps its tag. keel refunds a 304
        against the request budget (within a floor of 120 a minute per credential). The tag is per
        client instance. A 409 ``resync_required`` from ``head()``, ``changes()`` or ``walk_changes()``
        drops it, so the poll after it carries none. A 304 when no tag was sent is the server
        contradicting itself: a ``ValueError``, never an invented head.

        The poll recipe (the package never sleeps for you)::

            cursor, applied = saved_cursor, None  # applied: (head, epoch) of the last walk you finished
            while True:
                now = client.head()  # a 304 costs nothing against the budget
                if (now["head"], now["epoch"]) != applied:
                    walk = client.walk_changes(cursor)
                    for op in walk:
                        ...
                    cursor, applied = walk.cursor, (walk.head, now["epoch"])
                time.sleep(2)

        ``unchanged`` says nothing moved since this client's last poll, not since your last walk:
        compare with what you applied, so a walk that failed after a 200 is walked again on the
        next tick (its poll answers ``unchanged=True`` with the moved head). On a 409
        ``resync_required`` walk again from the start (``ApiError.resync_reason`` says what to keep)."""
        headers = {"If-None-Match": self._head_etag} if self._head_etag is not None else None
        got = self.send("GET", "changes/?head=true", headers=headers)
        if got.response is None:
            raise ConnectionError(f"GET changes/?head=true: {got.error}")
        if got.response.status == 304:
            if headers is None or self._head_held is None:
                raise ValueError("GET /changes?head=true answered 304 Not Modified, but no tag was sent")
            return {**self._head_held, "unchanged": True}
        if not 200 <= got.response.status < 300:
            error = api_error("GET", "changes/?head=true", got.response)
            self._forget_head_on_resync(error)
            raise error
        page = got.response.json()
        if not isinstance(page, dict) or "head" not in page:
            raise ValueError(f"GET /changes?head=true returned no head: {str(page)[:200]}")
        held: dict[str, Any] = {
            "head": page["head"],
            "cursor": None if page.get("cursor") is None else str(page["cursor"]),
            "epoch": page.get("epoch"),
        }
        if "epoch_reason" in page:
            held["epoch_reason"] = page["epoch_reason"]
        self._head_etag = got.response.header("ETag")
        self._head_held = held
        return {**held, "unchanged": False}

    def draught(
        self,
        character_id: str,
        *,
        components: Sequence[str] | None = None,
        mode: str | None = None,
        as_of: int | None = None,
        undated: str | None = None,
        since: str | None = None,
        budget: int | None = None,
        depth: int | None = None,
        compact: bool | None = None,
        lens: str | None = None,
    ) -> dict[str, Any]:
        """``GET /character/{id}/context``: the draught, one Character's context in
        one read as the recorded world holds it: her element, what she holds and sits in, her open
        work, how she works, her Events, the Narratives she knows, everything else that names her,
        her sheet, what changed around her (``since``: a feed cursor or an ISO time) and who plays
        whom, with the world's name and calendar. The eight policy keys as the document names
        them (``components`` joined by commas); nothing is inferred. ``cut`` counts what was left
        out, by section, and is not empty only because the budget cut something: it did when ``cut`` holds any
        key other than ``messages`` and ``proposed``, or one of those two that ``policy["components"]`` names;
        unnamed, they count the Messages to or from her and the proposed elements that were not asked for.
        Served ``Cache-Control: private, no-store``: never cache it shared.

        ``compact`` left out is sent as ``false``, so the answer keeps its fixed shape whatever the
        server's own default (keel's is ``false`` until 2027-05-02, when it becomes ``true``; the
        MCP tool ``get_draught`` defaults to ``true`` already).
        ``compact``: ``True`` leaves out every section that is an empty list or object,
        and ``cut`` when it is empty; the frame (``world``, ``calendar``, ``as_of``, ``now``,
        ``mode``, ``policy``) and every null stay, since a null is an answer; and each element body
        leaves out its fields that are null, "", [] or {} (``id``, ``type`` and ``name`` always
        stay), so read a missing field as empty. A Message without the room mark is placed as any
        Narrative unless ``messages`` is named, when it is there and in no other section. Sent as ``true`` or
        ``false``; ``None`` sends nothing (keel's default, false). Anything but a bool is a
        TypeError before anything is sent.

        ``lens``: a lens id (a Construct with supertype Lens, the lens profile). The packet then carries
        ``lenses``, one frame ``{id, name?, rows?, cut?, room_left_out?, mail?, skipped?, unreadable?}`` with
        that lens read for this key's own view (``room_left_out`` as ``world_lenses`` gives it). The lens
        carries its own reach and limit, so ``lens`` beside ``depth`` or ``budget`` is a 422 (``param``
        lens); a lens this key cannot see is a 404. With no ``lens`` and no policy key but ``compact``, a
        read of this key's own Character (the one ``me()`` names) adds one frame per lens the key starts
        with, in order: the ones chosen with ``set_my_lenses``, or for a seat that never chose, the ones its
        Titles give it. A read of any other Character adds none of them. A frame is this key's own reading
        and its own Character's mail, never the Character's."""
        if compact is not None and not isinstance(compact, bool):
            raise TypeError(f"draught: compact is True or False, not {compact!r}. Nothing was sent.")
        query = self._query(
            {
                "components": ",".join(components) if components else None,
                "mode": mode,
                "as_of": as_of,
                "undated": undated,
                "since": since,
                "budget": budget,
                "depth": depth,
                "compact": False if compact is None else compact,
                "lens": lens,
            }
        )
        c = _segment(character_id, _ID, "character id")
        page = self.call("GET", f"character/{c}/context" + (f"?{query}" if query else ""))
        if not isinstance(page, dict):
            raise ValueError(f"GET /character/{character_id}/context returned no packet: {str(page)[:200]}")
        return page

    def walk_changes(
        self, since: str | None = None, *, limit: int | None = None, after: str | None = None
    ) -> ChangeWalk:
        """A ``ChangeWalk`` from ``since`` to the tail (``after``: only changes at or after that
        time, on every page); iterate it, then read ``cursor`` and ``head``."""
        return ChangeWalk(self, since, limit=limit, after=after)
