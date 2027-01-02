"""An ``image_url`` that is the path of a file in the folder's own ``media/`` (folder format, section 4): which file it
names, and that it never goes online."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
from conftest import FakeTransport, jresp

from onlyworlds import (
    Client,
    plan_push,
    push,
    read_folder,
    read_world_file,
    verify_level,
    world_file_bytes,
    write_folder,
)
from onlyworlds._own_picture import OwnPictures, is_own_picture
from onlyworlds.bring import bring, change, items
from onlyworlds.http import Response

NFC = "media/th\u00e9.png"
NFD = "media/the\u0301.png"
ADA, BO, CY = (f"0192a000-0000-7000-8000-00000000000{n}" for n in (1, 2, 3))
WEB = "https://example.com/media/mara.png"


@pytest.mark.parametrize(
    ("files", "value", "named"),
    [
        (["media/mara.png"], "media/mara.png", "media/mara.png"),
        (["media/by the sea/a b.png"], "media/by the sea/a b.png", "media/by the sea/a b.png"),
        (["media/by the sea/a b.png"], "media/by%20the%20sea/a%20b.png", "media/by the sea/a b.png"),
        (["media/a b.png", "media/a%20b.png"], "media/a%20b.png", "media/a%20b.png"),  # as written comes first
        (["media/a%20b.png"], "media/a%2520b.png", "media/a%20b.png"),  # decoded once
        (["media/a b.png"], "media/a%2520b.png", None),
        (["media/50%.png"], "media/50%.png", "media/50%.png"),
        (["media/50% off.png"], "media/50%%20off.png", "media/50% off.png"),
        ([NFC], "media/th%C3%A9.png", NFC),
        ([NFC], "media/th%E9.png", None),  # no UTF-8
        (["media/th\ufffd.png"], "media/th%E9.png", None),  # and not the sign that stands for none
        (["media/a%20b.png"], "media/%FF", None),
        (["media/mara.png"], "media/Mara.png", None),  # letter case counts
        (["media/mara.png"], "media/mara.PNG", None),
        (["media/mara.png"], "media/gone.png", None),
        (["media/mara.png"], "media/mara.png?v=2", None),
        (["media/mara.png"], "media/mara.png ", None),
        (["media/a+b.png"], "media/a+b.png", "media/a+b.png"),
        (["media/a b.png"], "media/a+b.png", None),
        (["media/letter.txt"], "media/letter.txt", "media/letter.txt"),  # what it holds is not asked
        (["media/mara.png"], "media/", None),
        (["media/mara.png"], "media//mara.png", None),
        (["media/mara.png"], "media/./mara.png", None),
        (["media/mara.png"], "media/x/../mara.png", None),
        (["media/mara.png"], "media/x/%2e%2E/mara.png", None),
        (["media/mara.png"], "media%2Fmara.png", None),  # does not begin with media/
        (["media/x/mara.png"], "media/x%2Fmara.png", "media/x/mara.png"),
        (["media/x\\mara.png"], "media/x\\mara.png", None),
        (["media/x\\mara.png"], "media/x%5Cmara.png", None),
        ([NFD], NFC, NFD),
        ([NFC], NFD, NFC),
        ([NFD], "media/th%C3%A9.png", NFD),
        ([NFC, NFD], NFC, NFC),  # its own before one that is only alike
        ([NFC, NFD], NFD, NFD),
        ([NFD], NFC.replace("th", "Th"), None),
        (["media/a\u0323\u0307.png", "media/a\u0307\u0323.png"], "media/\u1ea1\u0307.png", None),  # two alike, none it
        (["elements/mara.png"], "elements/mara.png", None),
        (["media/mara.png"], WEB, None),
        (["media/mara.png"], "/media/mara.png", None),
        (["media/mara.png"], "Media/mara.png", None),
        (["media/mara.png"], ["media/mara.png"], None),
        (["media/mara.png"], None, None),
        ([], "media/mara.png", None),
    ],
)
def test_the_file_a_value_names(files: list[str], value: object, named: str | None) -> None:
    assert OwnPictures(files).file_of(value) == named


#: The schema distribution's own cases, vendored at the pin: small folders, and what each ``image_url`` in them names.
SHARED: list[dict[str, Any]] = json.loads(
    Path(__file__)
    .resolve()
    .parents[1]
    .joinpath("codegen", "schema-dist", "fixtures", "folder-reader", "element-picture.cases.json")
    .read_text(encoding="utf-8")
)["cases"]


def test_the_distributions_cases_are_all_here() -> None:
    assert len(SHARED) == 17


@pytest.mark.parametrize("case", SHARED, ids=[c["name"] for c in SHARED])
def test_the_distributions_cases(tmp_path: Path, case: dict[str, Any]) -> None:
    for rel, value in case["files"].items():
        path = tmp_path.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = value["raw"] if value.keys() == {"raw"} else json.dumps(value)
        path.write_bytes(raw.encode())
    found = read_folder(tmp_path)
    bodies = {"world": found.world or {}, **{i: e.body for i, e in found.all_elements().items()}}
    shown = {who: body["image_url"] for who, body in bodies.items() if "image_url" in body}
    own = OwnPictures(case["files"])
    assert {who: own.file_of(url) for who, url in shown.items() if is_own_picture(url)} == case["names"]
    assert sorted(who for who, url in shown.items() if not is_own_picture(url)) == sorted(case["as_before"])


def test_the_two_accents_are_two_names() -> None:
    assert NFC != NFD and unicodedata.normalize("NFC", NFD) == NFC


def test_a_path_is_known_by_its_beginning_alone() -> None:
    assert [is_own_picture(v) for v in ("media/", "media/../x", "media", " media/a", "MEDIA/a", WEB, "", None, 5)] == [
        *(True, True),
        *(False,) * 7,
    ]


# --- a share and a file to pass on ------------------------------------------------------------------------------------


def folder(root: Path, elements: list[dict[str, Any]], files: Mapping[str, bytes], **world: Any) -> Path:
    write_folder(root, {"id": "w1", "name": "W", **world}, {"character": elements})
    for rel, data in files.items():
        path = root.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


def media(world_file: bytes) -> list[str]:
    return sorted(p for p in read_world_file(world_file).entries if p.startswith("media/"))


def test_a_share_carries_what_an_image_url_names_by_the_rule_and_a_text_only_sign_for_sign(tmp_path: Path) -> None:
    files = {NFD: b"1", "media/ro\u0302le.png": b"2", "media/w\u0301.png": b"3", "media/hid\u0301e.png": b"4"}
    root = folder(
        tmp_path / "w",
        [
            {"id": ADA, "name": "Ada", "image_url": NFC},
            {"id": BO, "name": "Bo", "description": "See media/r\u00f4le.png."},
            {"id": CY, "name": "Cy", "image_url": "media/hi\u1e0f.png", "hidden": True},
        ],
        files,
        image_url="media/%E1%BA%83.png".replace("%E1%BA%83", "w%CC%81"),
    )
    left: list[str] = []
    share = world_file_bytes(root, include_hidden=False, media_left_out=left)
    assert media(share) == sorted([NFD, "media/w\u0301.png"]) and left == sorted(set(files) - set(media(share)))
    assert media(change(world_file_bytes(root), hidden=False)) == media(share)
    assert media(world_file_bytes(root)) == sorted(files)


# --- online -----------------------------------------------------------------------------------------------------------


def test_a_world_handed_to_an_account_names_no_file_of_its_own(tmp_path: Path) -> None:
    people = [
        {"id": ADA, "name": "Ada", "image_url": "media/mara.png", "description": "Look: media/mara.png"},
        {"id": BO, "name": "Bo", "image_url": WEB},
        {"id": CY, "name": "Cy", "image_url": "media/gone.png"},
    ]
    root = folder(tmp_path / "w", people, {"media/mara.png": b"1"}, image_url="media/mara.png")
    file = world_file_bytes(root)
    for fresh in (False, True):
        sent = items(file, fresh=fresh)
        assert "image_url" not in sent["world"]
        by_name = {i["element"]["name"]: i["element"] for i in sent["items"]}
        assert "image_url" not in by_name["Ada"] and "image_url" not in by_name["Cy"]
        assert by_name["Bo"]["image_url"] == WEB and by_name["Ada"]["description"] == "Look: media/mara.png"
    web = folder(tmp_path / "v", people, {}, image_url=WEB)
    assert items(world_file_bytes(web))["world"]["image_url"] == WEB


def test_the_report_says_which_pictures_stay_in_the_file(tmp_path: Path) -> None:
    def said(*urls: object, files: tuple[str, ...] = ("media/mara.png",), **world: Any) -> dict[str, Any]:
        root = tmp_path / str(len(list(tmp_path.iterdir())))
        people: list[dict[str, Any]] = [
            {"id": ADA[:-3] + f"{n:03}", "name": f"P{n}", "image_url": url} for n, url in enumerate(urls)
        ]
        report = bring(world_file_bytes(folder(root, people, dict.fromkeys(files, b"1"), **world))).report
        found: dict[str, Any] = report["pictures_in_file"]
        assert report["pictures_linked"]["count"] == sum(u == WEB for u in urls)
        return found

    none = {"count": 0, "examples": []}
    assert said(WEB, "", None) == {"elements": 0, "world": False, "missing": none}
    assert said("media/mara.png", "media/mara.png", WEB) == {"elements": 2, "world": False, "missing": none}
    assert said(WEB, image_url="media/mara.png") == {"elements": 0, "world": True, "missing": none}
    assert said("media/Mara.png", "media/../x", image_url="media/gone.png") == {
        "elements": 0,
        "world": False,
        "missing": {"count": 3, "examples": ["W", "P0", "P1"]},
    }
    many = said(*["media/gone.png"] * 60)
    assert many["missing"]["count"] == 60 and len(many["missing"]["examples"]) == 50


# --- push -------------------------------------------------------------------------------------------------------------

MakeClient = Callable[..., Client]


def pushed(
    tmp_path: Path, make_client: MakeClient, before: dict[str, Any], after: dict[str, Any]
) -> tuple[Any, Any, list[Any]]:
    """Ada as an export had her and as the folder has her: the plan, the result, and what was sent."""
    ada = {"id": ADA, "type": "character", "name": "Ada"}
    write_folder(tmp_path / "base", {"id": "w1", "name": "W"}, {"character": [{**ada, **before}]})
    write_folder(tmp_path / "edit", {"id": "w1", "name": "W"}, {"character": [{**ada, **after}]})

    def echo(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> Response:
        return jresp(200, {"id": ADA, **(json.loads(body) if body else {})})

    transport = FakeTransport(handler=echo)
    plan = plan_push(tmp_path / "base", tmp_path / "edit")
    result = push(tmp_path / "base", tmp_path / "edit", client=make_client(transport), log_path=tmp_path / "log.jsonl")
    return plan, result, [c.body for c in transport.calls]


@pytest.mark.parametrize("online", [{}, {"image_url": ""}, {"image_url": WEB}])
def test_a_path_is_never_sent_and_never_clears_what_is_online(
    online: dict[str, Any], tmp_path: Path, make_client: MakeClient
) -> None:
    plan, result, sent = pushed(tmp_path, make_client, online, {"image_url": "media/mara.png"})
    assert plan.patches == [] and sent == [] and plan.pictures_kept_home == [ADA] and not plan.unmatched
    assert result.pictures_kept_home == [ADA] and result.planned == 0
    assert result.notes == [f"left the picture of character Ada ({ADA}) in the folder, its path not sent"]
    # A fresh export is level with the folder: the path that is not online is nothing still to send.
    assert verify_level(tmp_path / "base", tmp_path / "edit").patches == []


def test_beside_a_real_change_the_change_goes_alone(tmp_path: Path, make_client: MakeClient) -> None:
    after = {"image_url": "media/gone.png", "description": "Older."}  # a file that is not there makes no odds
    plan, result, sent = pushed(tmp_path, make_client, {"image_url": WEB}, after)
    assert sent == [{"description": "Older."}] and result.ok == 1 and plan.pictures_kept_home == [ADA]


@pytest.mark.parametrize(
    ("before", "after", "sent"),
    [
        ({"image_url": WEB}, {"image_url": ""}, [{"image_url": ""}]),  # somebody took it off
        ({"image_url": WEB}, {}, [{"image_url": ""}]),
        ({"image_url": "media/mara.png"}, {"image_url": WEB}, [{"image_url": WEB}]),  # the path became an address
        ({"image_url": "media/mara.png"}, {}, []),  # it was never online
    ],
)
def test_every_other_change_of_a_picture_goes_as_before(
    before: dict[str, Any], after: dict[str, Any], sent: list[Any], tmp_path: Path, make_client: MakeClient
) -> None:
    plan, result, was_sent = pushed(tmp_path, make_client, before, after)
    assert was_sent == sent and plan.pictures_kept_home == [] and result.notes == []
