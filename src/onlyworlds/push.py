"""Push a world folder's edits to the wire: changed fields only, against a baseline export.

The loop (from an earlier script, ``push_folder.py``; this is its package-shaped half):

1. ``baseline`` = a folder exported from the wire BEFORE the edits; ``folder`` = the edited one.
2. Field-level diff per element; only fields that differ are sent (PATCH semantics:
   an omitted field is untouched).
3. PATCH with retry (429 / 5xx / no response), honoring ``Retry-After``.
4. Every 200 response is read back against what was sent: a field the server
   stored differently is a MISMATCH, not a success.
5. Every attempt is appended to a jsonl log; a rerun skips a patch that already
   landed (same element, same fields, same values).

What landed is proven by a FRESH export compared with the folder (``verify_level``),
never by the diff that was sent.

The seal: a copy of an element served to a reader who is not served all of the world may carry
``left_out_seal``, an opaque string sealing up to eight of the link ids that copy left out of the element
(which eight is the platform's). A write that sends it back keeps those ids; any others left out, and a
write without it, are as before. It is never part of the diff (``NOT_SENT``), so a seal
that differs between two copies is not a change. Each PATCH carries the BASELINE element's seal beside
the changed fields, when the baseline holds one that is a string that is not empty: a seal and the
values it came with are one copy, and the baseline is the read the folder's values came from. The
folder's seal is never sent, and the read-back does not compare it (an answer may carry a new seal or
none). So after a push, take a fresh export as the next baseline: a baseline used for a second push can
carry a seal older than the world.

Never sent, whatever the diff says: ``id``; the wire's server-managed fields
(``world``, ``type``, ``created_at``, ``updated_at``, ``change_seq``: the npm SDK's
``sanitizePayload`` list; keel ignores ``world`` and 422s the rest); ``created_by`` (and ``changed_by``,
``changed_via``, ``changed_client`` and ``doors``), which keel drops
from a write but still answers with a fresh ``change_seq`` (a folder without the key
would otherwise rewrite every member-made element on every run); Atlas's in-file sync stamps
``local_updated_at`` / ``server_updated_at`` and ``image_media_id`` (spec §5, "not
schema fields: strip them"); Atlas's local-only extension fields (``ATLAS_LOCAL_ONLY_FIELDS``
in Atlas's ``src/core/constants.ts``). Atlas's other ``atlas_*`` fields
(colour, opacity, label, shape, calendar) travel on purpose and are sent like any extension.
Atlas-written pins and markers spell their links ``map_id`` / ``zone_id``; the diff reads
them as the wire's ``map`` / ``zone`` (spec §5). ``known_of`` is never sent either.

A stub is never pushed (folder spec v0.3.10 §4.4 rule 3): an element that is
``known_of: true`` in the folder OR in the baseline is left out of the diff and listed in
``PushPlan.known_of`` (and ``PushResult.known_of``), not in the membership lists: its absent
fields are unknown, not edits, and it is not the folder's to create or delete.

An element whose folder copy carries ``hidden: true`` (the hidden mark) and whose
baseline copy does not is left out of the diff and listed in ``PushPlan.hidden`` (and
``PushResult.hidden``): it is in the baseline, so it exists on the server, visible, and keel drops
``hidden`` from an update (a PATCH, a PUT that replaces); it moves an existing element's mark only
through ``PUT /{type}/{id}/hidden``, so a patch would edit an element every reader still sees. Nothing
is sent for it; the owner hides it on the server first (the site, or a client's hide call), and the
next push patches it as usual. A folder and a baseline that both carry the mark patch normally
(ruled 2026-10-23; folder spec §4.8). ``hidden`` is in ``NOT_SENT``: a patch never
carries it. Since 2026-10-23 a create takes the mark, but a push creates nothing (an element only in
the folder is ``only_in_folder``): an element new to the server goes through ``Client.create``,
``upsert`` or ``bulk``, which send ``hidden: true`` as the folder has it, so it is created hidden
from its first moment, or refused whole (403 ``hidden_not_allowed``) for a key that may not hide.

The room mark ``x_room_of`` keeps a message out of a public world's reading, so a folder that lost the key does
not take it off, as the server's own replace does not: where the baseline holds the mark and the folder's element
has no such key, the patch leaves it out, the element is listed in ``PushPlan.room_mark_kept`` and
``PushResult.notes`` says so. A key that is there and empty (``null``, ``""``) is somebody taking it off, and is sent.

An ``image_url`` that is the path of a file in the folder (``media/mara.png``, folder format, section 4) means something
only beside that folder, so it is never sent, and never taken for a change either: whatever picture the element has
online stays, and a fresh export without the path is level with the folder. The elements are listed in
``PushPlan.pictures_kept_home`` and ``PushResult.pictures_kept_home``, and ``PushResult.notes`` names each. To show such
a picture online, upload it and write the address you get.

A generic link's two halves (Pin's ``element_type`` / ``element_id``) go together when
either changed: keel refuses a write that sets one half. The run stops at the first
answer that refuses the key itself (``stops_run``): every later patch would get the same
answer, and a key or account at keel's wrong-PIN limit refuses every tool that uses it.

A 202 is a patch held as a proposal (the world takes this AI seat's writes as
proposals): the element did not change, so it is neither pushed nor failed. It is counted in
``PushResult.proposed``, logged with ``code: 202`` and its ``proposal`` id, never retried, and a
rerun never sends that same patch again (``PushResult.already_proposed``): it would only file a
second proposal. Whether a keeper accepted it shows in a fresh export (``verify_level``).

The world's ``origin`` (folder format §4.2) is a world's birth line, written once: a
push sets it only on a first fill from a folder made elsewhere, never from a folder exported from
the same world, and never over a first import. After the element patches (not on a dry run, not
after a run that stopped), the push reads ``GET /world``; when its ``origin`` is null in both keys
(a server that serves no ``origin`` counts as set) and the folder's ``source.world`` is not that
world's id (a folder with no ``source`` line passes), it sends the folder's ``source`` and
``producer`` from ``world.json`` as they are, a missing one as null, in one ``PATCH /world``. It
is logged and read back like a patch, landed in ``PushResult.origin``, and a failure is in
``PushResult.failed`` (``type: "world"``). ``Client.patch_world`` sends the two only when named
(``source=``, ``producer=``), never from a folder ``world.json`` handed to it.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import threading
from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ._own_picture import is_own_picture
from ._schema import FIELD_KINDS, GENERIC_PAIRS, ROOM_MARK
from .errors import ApiError
from .folder import Folder, FolderElement, read_folder
from .http import Client, check_kinds
from .room import _has_mark

__all__ = [
    "NOT_SENT",
    "Patch",
    "PushPlan",
    "PushResult",
    "plan_push",
    "push",
    "stops_run",
    "verify_level",
    "wire_view",
]

NOT_SENT = frozenset(
    {
        "id",
        "world",
        "type",
        "created_at",
        "updated_at",
        "change_seq",
        "created_by",
        "changed_by",
        "changed_via",
        "changed_client",
        "doors",
        "came_in",  # a visitor's copy of an open world alone has it
        "known_of",
        "x_served_trimmed",  # the message and lens profiles: served only, kept in the file, never sent
        "left_out_seal",  # never diffed: each patch carries the baseline's (the module docstring, the seal)
        "date_labels",  # the MCP server's words for a date, served beside the numbers; a write carrying it is 422
        "hidden",
        "local_updated_at",
        "server_updated_at",
        "image_media_id",
        "atlas_richtext_json",
        "atlas_aliases",
        "atlas_dismissed_suggestions",
        "atlas_told",
        "atlas_page_blocks",
        "atlas_page_refs",
        "atlas_page_intent",
        "atlas_page_theme",
        "atlas_page_pub",
        "atlas_hidden_shown_online",
        "atlas_baseline_unknown",
    }
)
#: The key a tool sends back with a write (schema-dist ``server_fields.json``, ``sent_back``).
_SEAL = "left_out_seal"


def _seal_of(element: FolderElement) -> str | None:
    """The element's ``left_out_seal`` when it is a string that is not empty, else None."""
    seal = element.body.get(_SEAL)
    return seal if isinstance(seal, str) and seal else None


_LEGACY_LINK_SPELLINGS: Mapping[str, Mapping[str, str]] = {
    "pin": {"map_id": "map", "zone_id": "zone"},
    "marker": {"map_id": "map", "zone_id": "zone"},
}


def wire_view(element: FolderElement) -> dict[str, Any]:
    """The element's writable fields as the wire names them, without an ``image_url`` that is a path in the folder's own
    ``media/``. Never mutates the body."""
    renames = _LEGACY_LINK_SPELLINGS.get(element.type, {})
    out: dict[str, Any] = {}
    for key, value in element.body.items():
        if key in NOT_SENT or (key == "image_url" and is_own_picture(value)):
            continue
        bare = renames.get(key)
        if bare is not None:
            if bare in element.body:
                continue  # both spellings present: the bare one is the spec's
            out[bare] = value
        else:
            out[key] = value
    return out


def _same(a: Any, b: Any) -> bool:
    """JSON equality: bool is not a number, key order inside objects is not content."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    return type(a) is type(b) and a == b


def _equal_on_wire(etype: str, key: str, a: Any, b: Any) -> bool:
    """``_same``, plus the empty shapes a reader folds (folder spec §3, the unset shapes):
    for a schema TEXT field ``""``, ``null`` and absent are one state on the wire (the
    ruling ``string-empty-is-unset``); for a schema MULTI LINK ``[]``, ``null`` and absent
    are one empty list (the server stores ``null`` as ``[]``). A single link or integer
    reads absent as ``null`` already. Extension fields get no such leniency: there ``""``,
    ``[]`` and ``null`` are different values."""
    kind = FIELD_KINDS.get(etype, {}).get(key)
    if kind == "text" and a in (None, "") and b in (None, ""):
        return True
    if kind == "multi_link" and (a is None or a == []) and (b is None or b == []):
        return True
    return _same(a, b)


def _cleared(etype: str, key: str) -> Any:
    """The wire's one empty shape per kind (api-v2 spec, PATCH semantics): text ``""``,
    multi link ``[]``, single link / integer / anything else ``null``."""
    kind = FIELD_KINDS.get(etype, {}).get(key)
    if kind == "text":
        return ""
    if kind == "multi_link":
        return []
    return None


@dataclass(frozen=True)
class Patch:
    type: str
    id: str
    fields: dict[str, Any]

    @property
    def fingerprint(self) -> str:
        """Identifies this exact patch, so a rerun skips it only if nothing about it changed."""
        canon = json.dumps([self.type, self.id, self.fields], sort_keys=True, ensure_ascii=True)
        return hashlib.sha256(canon.encode("ascii")).hexdigest()


@dataclass
class PushPlan:
    patches: list[Patch]
    #: ids present only in the baseline (deleted in the folder?) — a PATCH loop cannot express these
    only_in_baseline: list[str] = field(default_factory=list)
    #: ids present only in the folder (created?) — a PATCH loop cannot express these
    only_in_folder: list[str] = field(default_factory=list)
    #: ids whose type differs between baseline and folder — type is not writable
    type_changed: list[str] = field(default_factory=list)
    #: ids that are a stub (``known_of: true``) in the folder or the baseline — never pushed (§4.4);
    #: a skip, not a membership difference, so they never make the plan ``unmatched``
    known_of: list[str] = field(default_factory=list)
    #: ids whose folder copy carries ``hidden: true`` and whose baseline copy does not: nothing is
    #: sent for them (an existing element's mark moves only by its own route, so a patch would edit a
    #: visible element)
    hidden: list[str] = field(default_factory=list)
    #: ids whose baseline copy holds the room mark ``x_room_of`` and whose folder copy has no such key: the
    #: mark is left out of the patch, so the server keeps it; never a difference still to send
    room_mark_kept: list[str] = field(default_factory=list)
    #: ids whose ``image_url`` in the folder is the path of a file there: it is not sent, and what the element
    #: shows online stays; never a difference still to send
    pictures_kept_home: list[str] = field(default_factory=list)

    @property
    def unmatched(self) -> bool:
        return bool(self.only_in_baseline or self.only_in_folder or self.type_changed)

    def field_counts(self) -> Counter[tuple[str, str]]:
        return Counter((p.type, k) for p in self.patches for k in p.fields)


def _elements(x: Folder | str | os.PathLike[str]) -> dict[str, FolderElement]:
    folder = x if isinstance(x, Folder) else read_folder(x)
    return folder.all_elements()


def _with_removed_notes(before: Any, after: Any) -> Any:
    """A lens's ``x_lens`` as sent, with each note the baseline held and the folder no longer does named
    with null (since 0.166.0). The server keeps a note a write leaves out of ``x_lens.notes`` and removes
    one only when its key is sent with null, so a note the person removed goes as null. It is worked out
    against the baseline, the copy that was read, never the world's current state: a note that came into
    view since the pull is in neither copy and is never named."""
    if not isinstance(before, dict) or not isinstance(after, dict) or not isinstance(before.get("notes"), dict):
        return after
    kept = after.get("notes", {})
    if not isinstance(kept, dict):
        return after
    removed = {k: None for k in before["notes"] if k not in kept}
    return {**after, "notes": {**kept, **removed}} if removed else after


def plan_push(baseline: Folder | str | os.PathLike[str], folder: Folder | str | os.PathLike[str]) -> PushPlan:
    """Field-level diff: for each id in both, the fields whose folder value differs from the baseline.

    A field present in the baseline and absent from the folder is sent as its kind's
    empty shape (PATCH has no "remove"): ``""`` for text, ``[]`` for a multi link,
    ``null`` otherwise, extension fields included (keel keeps a null extension key), but for a
    room mark the folder lost, which is not sent (``PushPlan.room_mark_kept``), and a picture
    that lies in the folder (``PushPlan.pictures_kept_home``). Patches
    are sorted by (type, id), fields in the folder's key order. A stub on either side
    (``known_of: true``, §4.4) is left out of every list but ``known_of``.
    """
    base, edited = _elements(baseline), _elements(folder)
    stubs = {eid for side in (base, edited) for eid, el in side.items() if el.known_of}
    base = {eid: el for eid, el in base.items() if eid not in stubs}
    edited = {eid: el for eid, el in edited.items() if eid not in stubs}
    plan = PushPlan(
        known_of=sorted(stubs),
        patches=[],
        only_in_baseline=sorted(set(base) - set(edited)),
        only_in_folder=sorted(set(edited) - set(base)),
    )
    for eid in sorted(set(base) & set(edited), key=lambda i: (edited[i].type, i)):
        b, f = base[eid], edited[eid]
        if b.type != f.type:
            plan.type_changed.append(eid)
            continue
        if f.body.get("hidden") is True and b.body.get("hidden") is not True:
            plan.hidden.append(eid)
            continue
        old, new = wire_view(b), wire_view(f)
        if ROOM_MARK not in new and _has_mark(old.get(ROOM_MARK)):
            del old[ROOM_MARK]  # lost, not taken off: the server keeps the mark a write does not name
            plan.room_mark_kept.append(eid)
        if is_own_picture(f.body.get("image_url")):
            old.pop("image_url", None)  # the folder says nothing of the picture online
            plan.pictures_kept_home.append(eid)
        keys = list(new) + [k for k in old if k not in new]
        changed = {
            k: new[k] if k in new else _cleared(f.type, k)
            for k in keys
            if not _equal_on_wire(f.type, k, new.get(k), old.get(k))
        }
        if f.type == "construct" and "x_lens" in changed:
            changed["x_lens"] = _with_removed_notes(old.get("x_lens"), changed["x_lens"])
        for pair in GENERIC_PAIRS.get(f.type, ()):
            if any(k in changed for k in pair):
                for k in pair:
                    changed.setdefault(k, new[k] if k in new else _cleared(f.type, k))
        if changed:
            plan.patches.append(Patch(f.type, eid, changed))
    plan.patches.sort(key=lambda p: (p.type, p.id))
    return plan


@dataclass
class PushResult:
    planned: int
    already_done: int
    attempted: int = 0
    ok: int = 0
    failed: list[dict[str, Any]] = field(default_factory=list)
    retries: int = 0
    log_path: Path | None = None
    #: why the run stopped early (``stops_run``); patches it never sent are not logged, so a rerun sends them
    aborted: str | None = None
    #: the stubs left out (``PushPlan.known_of``, §4.4): never pushed
    known_of: list[str] = field(default_factory=list)
    #: the elements marked hidden in the folder and not on the server (``PushPlan.hidden``): nothing sent
    hidden: list[str] = field(default_factory=list)
    #: the elements whose own picture is a file of the folder (``PushPlan.pictures_kept_home``): the path is not sent
    pictures_kept_home: list[str] = field(default_factory=list)
    #: what the push did other than the diff says, a line each: the elements whose room mark the folder
    #: lost and the server keeps (``PushPlan.room_mark_kept``), and those whose picture stayed in the folder
    notes: list[str] = field(default_factory=list)
    #: patches answered 202 this run: held as proposals, the element unchanged; not in ``ok``
    proposed: int = 0
    #: patches a previous run's log shows proposed (202), not sent again: a resend would file a second proposal
    already_proposed: int = 0
    #: the ``{source, producer}`` this run set as the world's ``origin`` (a first fill, see the module
    #: docstring), read back as sent; None when it sent none or it did not land
    origin: dict[str, Any] | None = None


_ORIGIN_KEYS = ("source", "producer")


def _origin_to_send(world: Mapping[str, Any], folder_world: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The ``PATCH /world`` body that sets ``world``'s origin from the folder's ``world.json``, or None.

    Only on a first fill: the served ``origin`` null in both keys (absent counts as set: an older
    server), and the folder not exported from this same world (``source.world`` is not its id).
    """
    origin = world.get("origin")
    if not isinstance(origin, dict) or any(k not in origin or origin[k] is not None for k in _ORIGIN_KEYS):
        return None
    body = {k: (folder_world or {}).get(k) for k in _ORIGIN_KEYS}
    if all(v is None for v in body.values()):
        return None
    source = body["source"]
    if isinstance(source, dict) and source.get("world") == world.get("id"):
        return None
    return body


#: The 403 codes about one element, not the key: the run goes on to the next patch.
#: ``not_author`` (a contributor's change to an element someone else made), ``keeper_only``
#: (a world's Charter and the elements it names change only by the owner and co-builders),
#: ``review_by_another`` (a review mark below co-builder) and ``not_reader`` (another reader's Read mark).
ELEMENT_403 = frozenset({"not_author", "keeper_only", "review_by_another", "not_reader"})


def stops_run(error: ApiError) -> bool:
    """An answer about the key, not the element: every later patch would get it too.

    401 (``invalid_credentials``, ``key_revoked``), 429 ``rate_limited`` (keel's failed-PIN
    throttle, or its old-key count by address), and any 403 whose code is not in ``ELEMENT_403``.
    """
    if error.status == 401 or (error.status == 429 and error.code == "rate_limited"):
        return True
    return error.status == 403 and error.code not in ELEMENT_403


def _load_done(log_path: Path) -> tuple[set[str], set[str], set[str]]:
    """(fingerprints that landed, ids that landed under a log line with no fingerprint,
    fingerprints that were proposed: a 202).

    The second set reads logs written by the original script, which keyed on id alone.
    """
    prints: set[str] = set()
    legacy_ids: set[str] = set()
    proposed: set[str] = set()
    if not log_path.is_file():
        return prints, legacy_ids, proposed
    with log_path.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("code") == 202 and "patch_sha256" in rec:
                proposed.add(rec["patch_sha256"])
                continue
            if rec.get("code") != 200 or rec.get("mismatch"):
                continue
            if "patch_sha256" in rec:
                prints.add(rec["patch_sha256"])
            else:
                legacy_ids.add(rec["id"])
    return prints, legacy_ids, proposed


def push(
    baseline: Folder | str | os.PathLike[str],
    folder: Folder | str | os.PathLike[str],
    *,
    client: Client | None = None,
    api_key: str | None = None,
    pin: str | None = None,
    log_path: str | os.PathLike[str],
    workers: int = 4,
    limit: int | None = None,
    dry_run: bool = False,
    allow_unmatched: bool = False,
    on_failure: Callable[[dict[str, Any]], None] | None = None,
) -> PushResult:
    """PATCH the folder's field-level edits against ``baseline``. See the module docstring.

    Give either ``client`` or ``api_key`` (+ ``pin``). Refuses to run when the two
    folders do not hold the same elements (``PushPlan.unmatched``) unless
    ``allow_unmatched``: creations and deletions are not a PATCH loop's to guess.
    ``workers`` defaults to 4 (keel runs at most 6 requests at once per worker
    process and queues beyond that; 4 is the shape it was sized for). A first fill also sets the
    world's ``origin`` from the folder's ``world.json`` (the module docstring; ``PushResult.origin``).
    """
    edited = folder if isinstance(folder, Folder) else read_folder(folder)
    base = baseline if isinstance(baseline, Folder) else read_folder(baseline)
    plan = plan_push(base, edited)
    # The seal each patch carries: the baseline's, never the folder's (the module docstring, the seal).
    seals = {eid: s for eid, el in base.all_elements().items() if (s := _seal_of(el)) is not None}
    if plan.unmatched and not allow_unmatched:
        raise ValueError(
            f"baseline and folder differ in membership: {len(plan.only_in_baseline)} only in baseline, "
            f"{len(plan.only_in_folder)} only in folder, {len(plan.type_changed)} changed type "
            "(pass allow_unmatched=True to push the rest anyway)"
        )
    elements = edited.all_elements()

    def called(eid: str) -> str:
        return f"{elements[eid].type} {elements[eid].body.get('name') or '(unnamed)'} ({eid})"

    log = Path(log_path)
    prints, legacy_ids, proposed = _load_done(log)
    landed = sum(1 for p in plan.patches if p.fingerprint in prints or p.id in legacy_ids)
    todo = [p for p in plan.patches if p.fingerprint not in prints and p.id not in legacy_ids]
    held = sum(1 for p in todo if p.fingerprint in proposed)
    todo = [p for p in todo if p.fingerprint not in proposed]
    result = PushResult(
        planned=len(plan.patches),
        already_done=landed,
        already_proposed=held,
        log_path=log,
        known_of=plan.known_of,
        hidden=plan.hidden,
        pictures_kept_home=plan.pictures_kept_home,
        notes=[
            *(f"kept the room mark on {called(eid)}, which the folder no longer has" for eid in plan.room_mark_kept),
            *(f"left the picture of {called(eid)} in the folder, its path not sent" for eid in plan.pictures_kept_home),
        ],
    )
    work = todo[:limit] if limit is not None else todo
    if dry_run:
        return result
    if client is None:
        if not api_key:
            raise ValueError("push needs a client, or an api_key (+ pin)")
        client = Client(api_key, pin)

    lock = threading.Lock()
    stop = threading.Event()
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8", newline="\n") as fh:

        def one(p: Patch) -> None:
            if stop.is_set():
                return
            try:
                check_kinds(p.type, p.fields)
            except ValueError as exc:
                refused = {"id": p.id, "type": p.type, "code": 0, "fields": sorted(p.fields), "error": str(exc)}
                with lock:
                    result.failed.append(refused)
                    if on_failure:
                        on_failure(refused)
                return
            # An element write: the client's name and any agent declaration ride it, and the baseline's
            # seal beside the fields. The read-back below compares the fields only, never the seal.
            seal = seals.get(p.id)
            sent = {**p.fields, _SEAL: seal} if seal is not None else p.fields
            got = client.send("PATCH", f"{p.type}/{p.id}/", sent, client._writing())
            code = got.response.status if got.response is not None else 0
            mismatch_fields: list[str] = []
            if code == 200 and got.response is not None:
                try:
                    data = got.response.json()
                except ValueError:
                    data = None
                if not isinstance(data, dict):
                    mismatch_fields = ["<response is not an object>"]
                else:
                    mismatch_fields = [k for k, v in p.fields.items() if not _equal_on_wire(p.type, k, data.get(k), v)]
            rec: dict[str, Any] = {
                "at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
                "id": p.id,
                "type": p.type,
                "code": code,
                "mismatch": bool(mismatch_fields),
                "mismatch_fields": mismatch_fields,
                "retries": got.retries,
                "retry_reasons": got.reasons,
                "fields": sorted(p.fields),
                "patch_sha256": p.fingerprint,
            }
            if code == 202 and got.response is not None:
                # Held as a proposal, the element unchanged. Not a failure, not pushed.
                try:
                    held_as = got.response.json()
                except ValueError:
                    held_as = None
                row = held_as.get("proposal") if isinstance(held_as, dict) else None
                rec["proposal"] = row.get("id") if isinstance(row, dict) else None
            elif code != 200:
                body = got.response.body[:300].decode("utf-8", "replace") if got.response is not None else ""
                rec["error"] = got.error or body
                if got.response is not None and stops_run(ApiError("PATCH", f"{p.type}/{p.id}/", got.response)):
                    stop.set()
                    with lock:
                        if result.aborted is None:
                            result.aborted = f"{code}: {body[:200]}"
            with lock:
                fh.write(json.dumps(rec, ensure_ascii=True) + "\n")
                fh.flush()
                result.attempted += 1
                result.retries += got.retries
                if code == 202:
                    result.proposed += 1
                elif code == 200 and not mismatch_fields:
                    result.ok += 1
                else:
                    result.failed.append(rec)
                    if on_failure:
                        on_failure(rec)

        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            list(ex.map(one, work))
        if result.aborted is None:
            _set_first_origin(client, edited.world, result, fh, on_failure)
    return result


def _set_first_origin(
    client: Client,
    folder_world: Mapping[str, Any] | None,
    result: PushResult,
    fh: Any,
    on_failure: Callable[[dict[str, Any]], None] | None,
) -> None:
    """Set the world's ``origin`` from the folder on a first fill (``_origin_to_send``); log and read it back.
    A folder with neither ``source`` nor ``producer`` has nothing to send: no call at all."""
    if all((folder_world or {}).get(k) is None for k in _ORIGIN_KEYS):
        return
    rec: dict[str, Any] = {"at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"), "type": "world"}
    try:
        world = client.get_world()
        body = _origin_to_send(world, folder_world)
        if body is None:
            return
        rec.update(id=world["id"], fields=sorted(body), patch_sha256=Patch("world", world["id"], body).fingerprint)
        data = client.call("PATCH", "world/", body)
    except (ApiError, ConnectionError, ValueError) as exc:
        rec.update(code=exc.status if isinstance(exc, ApiError) else 0, error=str(exc)[:300])
        if isinstance(exc, ApiError) and exc.status == 403 and exc.code == "owner_only":
            # A contributor's or guest's key: the world's origin is the owner's and co-builders'
            # to write. Logged as not theirs, never a failure of a push that did its own work.
            rec["skipped"] = "owner_only"
    else:
        served = data.get("origin") if isinstance(data, dict) else None
        wrong = [k for k in _ORIGIN_KEYS if not isinstance(served, dict) or not _same(served.get(k), body[k])]
        rec.update(code=200, mismatch=bool(wrong), mismatch_fields=wrong)
        if not wrong:
            result.origin = body
    fh.write(json.dumps(rec, ensure_ascii=True) + "\n")
    fh.flush()
    if (rec.get("code") != 200 or rec.get("mismatch")) and not rec.get("skipped"):
        result.failed.append(rec)
        if on_failure:
            on_failure(rec)


def verify_level(fresh_export: Folder | str | os.PathLike[str], folder: Folder | str | os.PathLike[str]) -> PushPlan:
    """Diff a FRESH export (taken after a push) against the folder. An empty plan means level.

    The same diff as ``plan_push``: it is what a push would still have to send.
    """
    return plan_push(fresh_export, folder)
