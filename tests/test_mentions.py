"""A mention in an export's text comes in as a Markdown link to its element, in the four doors that read mentions.

What must hold: a visible text never links a hidden element; nothing but the links changes a text (each real
export's texts, their links read back as their words, are the texts version 0.203.0 wrote: ``BEFORE``); and a link
is written only where a reader would see one. ``fixtures/kanka-mentions.cases.json`` is a made-up Kanka export
that the npm SDK's ``convertKanka`` runs too, the same bytes; every other export here is made up in place."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from onlyworlds import read_folder
from onlyworlds._mentions import is_markdown_field
from onlyworlds._schema import FIELD_KINDS
from onlyworlds.address import find_ow_links
from onlyworlds.kanka import import_kanka
from onlyworlds.legendkeeper import RecordedSource, import_legendkeeper
from onlyworlds.notion import import_notion
from onlyworlds.worldanvil import import_worldanvil

FIX = Path(__file__).resolve().parent / "fixtures"
CASES = FIX / "kanka-mentions.cases.json"
#: The same bytes as the npm SDK's copy, whose test holds the same hash.
CASES_SHA256 = "5bf1aea9529efce0cd9219536d31b6ef8c0a7ee134beb5d85205d4be3d1edf44"

Door = Callable[[Path, Path], Any]


def bodies(out: Path) -> list[dict[str, Any]]:
    return [e.body for e in read_folder(out).elements.values()]


def by_name(out: Path) -> dict[str, dict[str, Any]]:
    return {b["name"]: b for b in bodies(out)}


def link(label: str, body: dict[str, Any]) -> str:
    return f"[{label}](ow://{body['type']}/{body['id']})"


def zipped(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for rel, text in files.items():
            zf.writestr(rel, text)
    return path


def texts(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [t for v in value.values() for t in texts(v)]
    if isinstance(value, list):
        return [t for v in value for t in texts(v)]
    return [value] if isinstance(value, str) else []


def links_nothing_hidden(out: Path) -> int:
    """No text of a visible element links a hidden one; how many links the folder's texts hold."""
    els = {b["id"]: b for b in bodies(out)}
    n = 0
    for b in els.values():
        for text in texts(b):
            assert text.count("](ow://") == len(_OW_LINK.findall(text)), text  # the one form a link is written in
            for found in find_ow_links(text):
                assert found.reading.id is not None and found.reading.type == els[found.reading.id]["type"]
                assert b.get("hidden") or not els[found.reading.id].get("hidden"), (b["name"], text)
                n += 1
    return n


# --- every real export: only the links are new --------------------------------------------------

_OW_LINK = re.compile(r"\[((?:\\.|[^\\\]\n])*)\]\(ow://[a-z]+/[0-9a-f-]{36}\)")
_PAGE_LINK = re.compile(r"\[([^\]]*)\]\([^)\s]+\.md\)")
_ESCAPED = re.compile(r"\\([\\\[\]()<])")


def _words(value: Any) -> Any:
    """Every link to an element as its words. A named exception to "nothing else moves": a Notion page's relative
    link to another page (now that page's element) or to itself (now its label) is read as its words on both sides,
    since the dead target is what goes."""
    if isinstance(value, dict):
        return {k: _words(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_words(v) for v in value]
    if isinstance(value, str):
        return _PAGE_LINK.sub(r"\1", _OW_LINK.sub(lambda m: _ESCAPED.sub(r"\1", m[1]), value))
    return value


def digest(out: Path) -> str:
    """Every element file's path and content, links as words, in path order."""
    h = hashlib.sha256()
    for p in sorted((out / "elements").rglob("*.json")):
        body = _words(json.loads(p.read_text(encoding="utf-8")))
        h.update(f"{p.relative_to(out).as_posix()}\0{json.dumps(body, ensure_ascii=False)}\0".encode())
    return h.hexdigest()


def _recorded(source: Path, out: Path) -> Any:
    """The project recorded through LegendKeeper's API: its one page with mentions."""
    a = json.loads(source.read_text(encoding="utf-8"))
    tree = json.loads((source.parent / "map-search-tags-tree.json").read_text(encoding="utf-8"))["resources"]
    p, aldric = "/projects/sikelia0", "i7xzob1r"
    answers: dict[str, Any] = {p: {"id": "sikelia0", "name": "Sikelia"}, f"{p}/resources": tree}
    for row in tree["data"]:
        answers[f"{p}/resources/{row['id']}"] = {**row, "documents": [], "properties": []}
    answers[f"{p}/resources/{aldric}"] = {**a["aldric_resource"], "properties": a["props"]["data"]}
    answers[f"{p}/resources/{aldric}/docs/z3kj5ubq/blocks"] = a["aldric_blocks"]
    return import_legendkeeper(RecordedSource(answers), "sikelia0", out)


def _file(source: Path, out: Path) -> Any:
    return import_legendkeeper(source, out_dir=out)


#: export: (its door, its digest as 0.203.0 wrote it, the links its texts hold now)
BEFORE: dict[str, tuple[Door, str, int]] = {
    "kanka/kanka-4-made.zip": (import_kanka, "c3668db9ad104654c3cda6d9f43de18514155125f9d4e9d2e5b19eb45fa51235", 1),
    "kanka/quay-export-world_20261023_074706.zip": (
        import_kanka,
        "d59bab002446b393d616e5c15c15bf7e54dc58b14c9677538a223f4fbfd5a02e",
        1,
    ),
    "kanka/quay-export-world_20261024_180340.zip": (
        import_kanka,
        "3ff1242ab282d78c88ba159b8dea3ac649fae37481bcc68f42a0cab8a1fd5151",
        1,
    ),
    "kanka/quay-export-world_20261025_011029.zip": (
        import_kanka,
        "4b2983ce563a949eaf1b794785124fcadedd03b128a9bf025c38b5bce428e02b",
        1,
    ),
    "worldanvil/the-quay-world-export-1.scrubbed.html": (
        import_worldanvil,
        "cee095ea479fcf24e820b9a88d464d704003ad1d48157da235777ed4dafd9019",
        0,
    ),
    "worldanvil/the-quay-world-export-2.scrubbed.html": (
        import_worldanvil,
        "f4e4b293195adf03312c41d611fee41ddaaf38bc6232fec56668e86037b0d634",
        2,
    ),
    "notion/notion-page-export-folders-locations.zip": (
        import_notion,
        "ca615179988723fa66dab339d4d38e1e568192c0d9c4f7166e07732cd4aed955",
        2,
    ),
    "notion/notion-page-export-with-subpages.zip": (
        import_notion,
        "fabdc07cea416cb7ae02ad98b0e9c59c2fd8bed81351fa80da138b934eec96eb",
        2,
    ),
    "legendkeeper/the-quay-world-3.json": (
        _file,
        "974e5f789d56cc08874dfd9d1d6230a43f57aa2fcf74c05131f8dd57d479c901",
        18,
    ),
    "legendkeeper/the-quay-world.lk": (_file, "3dfa2c21d88da37f1c1400ec6516b0c3b537048633b05204bf861e211de5123a", 16),
    "legendkeeper/aldric-and-properties.json": (
        _recorded,
        "6186acbe53d3e0fa18e8df484909d534a463916351ac3d881de754854bce75ac",
        2,
    ),
}


@pytest.mark.parametrize("name", sorted(BEFORE))
def test_only_the_links_are_new_in_a_real_export(tmp_path: Path, name: str) -> None:
    door, before, links = BEFORE[name]
    out = tmp_path / "world"
    door(FIX / name, out)
    assert digest(out) == before
    assert links_nothing_hidden(out) == links


def test_which_fields_hold_links() -> None:
    """The npm SDK's ``isMarkdownField``: every text field but the seven a reader keeps on one line."""
    bare = {(t, f) for t, kinds in FIELD_KINDS.items() for f, k in kinds.items() if k == "text"} - {
        (t, f) for t, kinds in FIELD_KINDS.items() for f in kinds if is_markdown_field(t, f)
    }
    one_line = {(t, f) for t in FIELD_KINDS for f in ("name", "supertype", "subtype", "image_url")}
    assert bare == one_line | {("map", "background_color"), ("pin", "element_type"), ("zone", "shape")}
    assert not is_markdown_field("character", "x_notes") and not is_markdown_field("world", "description")
    assert not is_markdown_field("character", "birthplace") and is_markdown_field("narrative", "story")


# --- Kanka: the made-up export both packages read -------------------------------------------------


def test_the_kanka_cases(tmp_path: Path) -> None:
    raw = CASES.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == CASES_SHA256
    doc = json.loads(raw)
    src = zipped(tmp_path / "made.zip", {rel: json.dumps(row) for rel, row in doc["files"].items()})
    out = tmp_path / "world"
    report = import_kanka(src, out)
    named = by_name(out)
    of_entity = {
        b["x_kanka_entity_id"]: b for b in named.values() if b.get("x_kanka_module") in ("characters", "locations")
    }
    at = {key: of_entity[n] for key, n in doc["elements"].items()}

    def filled(value: Any) -> Any:
        if isinstance(value, list):
            return [filled(v) for v in value]
        if isinstance(value, str):
            if value.startswith("@") and value[1:] in at:
                return at[value[1:]]["id"]
            return re.sub(r"@(\w+)@", lambda m: f"ow://{at[m[1]]['type']}/{at[m[1]]['id']}", value)
        return value

    for name, want in doc["want"].items():
        assert {key: named[name].get(key) for key in want} == {key: filled(v) for key, v in want.items()}, name
    assert links_nothing_hidden(out) > 0
    assert "'Tale': visible text mentions the hidden 'Vale' by name" in report.notes


# --- World Anvil --------------------------------------------------------------------------------

WA_ROSE, WA_INN, WA_VALE = (str(uuid.UUID(int=n)) for n in (1, 2, 3))


def _wa_link(article: str, text: str, privacy: str = "public") -> str:
    return (
        f'<a class="article-explorer-link" href="/a" data-article-id="{article}" data-article-privacy="{privacy}">'
        f"{text}</a>"
    )


def _wa_article(aid: str, name: str, template: str, body: str, right: str = "", visibility: str = "Public") -> str:
    rows = "".join(
        f'<div class="row"><div class="metadata-label">{k}</div><div class="metadata-value">{v}</div></div>'
        for k, v in (("Article template", template), ("Visibility", visibility))
    )
    return (
        f'<div class="article-print-container" id="article-{aid}"><div class="article-title"><h1>{name}</h1></div>'
        f'<div class="article-content-left">{body}</div><div class="article-content-right">{right}</div>'
        f'<div id="metadata">{rows}</div></div>'
    )


def _wa_field(heading: str, value: str) -> str:
    return f'<div class="section-title">{heading}</div><div class="section-payload">{value}</div>'


def test_world_anvil_links_articles(tmp_path: Path) -> None:
    rose, inn = _wa_link(WA_ROSE, "Rose"), _wa_link(WA_INN, "The [old] Rose")
    vale = _wa_link(WA_VALE, "Vale", "private")
    ghost = _wa_link(str(uuid.UUID(int=9)), "Ghost")
    page = "".join(
        (
            '<h1 class="world-title">Two Roses</h1>',
            f'<span data-clipboard-text="[worldblock:{uuid.UUID(int=8)}]"></span>',
            _wa_article(
                WA_ROSE,
                "Rose",
                "Character",
                f"<p>{rose} keeps {inn}, with {vale} and {ghost}.</p><p><code>{inn}</code></p>"
                f'<div class="secret"><p>{rose} hides {vale}.</p></div>',
                _wa_field("Motivations", f"To keep {inn}")
                + _wa_field("Best seat", f"By the fire in {inn}")
                + _wa_field("Image url", inn),
            ),
            _wa_article(WA_INN, "The Rose", "Geographic Location", "<p>An inn.</p>"),
            _wa_article(WA_VALE, "Vale", "Character", f"<p>Brother of {rose}.</p>", visibility="Private"),
        )
    )
    src = tmp_path / "made.html"
    src.write_text(page, encoding="utf-8")
    out = tmp_path / "world"
    report = import_worldanvil(src, out)
    named = by_name(out)
    r, i, v = named["Rose"], named["The Rose"], named["Vale"]
    old = link("The \\[old\\] Rose", i)
    assert r["description"] == f"Rose keeps {old}, with Vale and Ghost.\n\n`The [old] Rose`"
    assert r["motivations"] == f"To keep {old}"
    assert r["image_url"] == "The [old] Rose"
    assert r["x_worldanvil_best_seat"] == "By the fire in The [old] Rose"
    assert r["x_worldanvil_mentions"] == [i["id"], v["id"]]
    assert v["hidden"] and v["description"] == f"Brother of {link('Rose', r)}."
    secret = named["Rose: Secret"]
    assert secret["hidden"] and secret["story"] == f"{link('Rose', r)} hides {link('Vale', v)}."
    assert secret["x_worldanvil_mentions"] == [v["id"]]
    assert links_nothing_hidden(out) == 5
    assert "'Rose': visible text mentions the hidden 'Vale' by name" in report.notes


# --- LegendKeeper -------------------------------------------------------------------------------


def _lk_mention(rid: str, text: str) -> dict[str, Any]:
    return {"mention": {"resourceId": rid, "documentId": None, "text": text}}


def test_legendkeeper_links_pages(tmp_path: Path) -> None:
    rose, inn, vale = (
        _lk_mention("rose0001", "Rose"),
        _lk_mention("inn00001", "The [old]\nRose"),
        _lk_mention("vale0001", "Vale"),
    )

    def text(t: str, **marks: Any) -> dict[str, Any]:
        return {"text": t, **marks}

    def paragraph(*runs: dict[str, Any]) -> dict[str, Any]:
        return {"kind": "paragraph", "content": list(runs)}

    cell = {"kind": "tableCell", "children": [paragraph(_lk_mention("inn00001", "A|B"))]}
    blocks = [
        paragraph(rose, text(" keeps "), inn, text(", with "), vale, text(" and "), _lk_mention("ghost001", "Ghost")),
        paragraph(
            text("the [inn]", link="lk://resources/inn00001/docs/d1", bold=True),
            text(", "),
            text("her brother", link="lk://resources/vale0001"),
            text(", "),
            text("herself", link="lk://resources/rose0001"),
            text(", "),
            text("a page", link="https://example.org/a"),
        ),
        paragraph(text("Look!"), inn, text(" [see "), inn, text("](https://example.org)")),
        {"kind": "table", "children": [{"kind": "tableRow", "children": [cell]}]},
        {"kind": "secret", "title": None, "children": [paragraph(rose, text(" hides "), vale)]},
    ]
    rows = [
        {"key": "Motivations", "content": [text("To keep "), inn]},
        {"key": "Best seat", "content": [text("By the fire in "), inn]},
        {"key": "subtype", "content": [inn]},
        {"key": "image_url", "content": [_lk_mention("inn00001", "A|B")]},
        {"key": "name", "content": [_lk_mention("inn00001", "A|B")]},
        {"key": "x_note", "content": [inn]},
    ]
    fields = [
        {"kind": "keyValue", "id": "k", "title": None, "rows": rows},
        {"kind": "textField", "id": "b", "title": "Background", "children": [paragraph(text("Born at "), inn)]},
        {"kind": "textField", "id": "s", "title": "Songs", "children": [paragraph(text("Sung at "), inn)]},
    ]
    p = "/projects/made0001"
    tree = [
        {"id": rid, "name": name, "parentId": None, "tags": [tag], "aliases": [], "isHidden": hidden, "documents": docs}
        for rid, name, tag, hidden, docs in (
            ("rose0001", "Rose", "character", False, [{"id": "page0001", "name": "Main", "type": "page"}]),
            ("inn00001", "The Rose", "location", False, []),
            ("vale0001", "Vale", "character", True, [{"id": "page0002", "name": "Main", "type": "page"}]),
        )
    ]
    answers: dict[str, Any] = {
        p: {"id": "made0001", "name": "Two Roses"},
        f"{p}/resources": {"data": tree, "hasMore": False, "nextCursor": None},
        f"{p}/resources/rose0001/docs/page0001/blocks": {"blocks": blocks},
        f"{p}/resources/vale0001/docs/page0002/blocks": {"blocks": [paragraph(text("Brother of "), rose, vale)]},
        **{
            f"{p}/resources/{row['id']}": {**row, "properties": fields if row["id"] == "rose0001" else []}
            for row in tree
        },
    }
    out = tmp_path / "world"
    report = import_legendkeeper(RecordedSource(answers), "made0001", out)
    named = by_name(out)
    r, i, v = named["Rose"], named["The Rose"], named["Vale"]
    old = link("The \\[old\\] Rose", i)
    assert r["description"].split("\n\n") == [
        f"Rose keeps {old}, with Vale and Ghost",
        f"{link('**the \\[inn\\]**', i)}, [her brother](lk://resources/vale0001), herself, [a page](https://example.org/a)",
        "Look!The [old]\nRose [see The [old]\nRose](https://example.org)",
        f"| {link('A\\|B', i)} |\n| --- |",
    ]
    assert r["motivations"] == f"To keep {old}" and r["background"] == f"Born at {old}"
    assert r["x_legendkeeper_best_seat"] == "By the fire in The [old]\nRose"
    assert r["x_legendkeeper_songs"] == "Sung at The [old]\nRose"
    assert r["name"] == "Rose" and r["image_url"] == r["x_legendkeeper_name"] == "A|B"
    assert r["subtype"] == r["x_note"] == "The [old]\nRose"
    assert r["x_legendkeeper_mentions"] == [i["id"], v["id"]]
    assert v["hidden"] and v["description"] == f"Brother of {link('Rose', r)}Vale"
    secret = named["Rose: Secret"]
    assert secret["hidden"] and secret["story"] == f"{link('Rose', r)} hides {link('Vale', v)}"
    assert links_nothing_hidden(out) == 8
    assert "'Rose': visible text mentions the hidden 'Vale' by name" in report.notes


def test_legendkeeper_keeps_an_address_a_push_wrote(tmp_path: Path) -> None:
    """A text pushed from OnlyWorlds holds its links as they were typed, and comes back with the same bytes."""
    pushed = "Sworn to [the \\[old\\] Order](ow://institution/00000000-0000-7000-8000-000000000001), `[a](b)`."
    p = "/projects/made0001"
    row: dict[str, Any] = {"id": "rose0001", "name": "Rose", "parentId": None, "tags": [], "isHidden": False}
    row["documents"] = [{"id": "page0001", "name": "Main", "type": "page"}]
    answers: dict[str, Any] = {
        p: {"id": "made0001", "name": "Two Roses"},
        f"{p}/resources": {"data": [row], "hasMore": False, "nextCursor": None},
        f"{p}/resources/rose0001": {**row, "properties": []},
        f"{p}/resources/rose0001/docs/page0001/blocks": {
            "blocks": [{"kind": "paragraph", "content": [{"text": pushed}]}]
        },
    }
    import_legendkeeper(RecordedSource(answers), "made0001", tmp_path / "world")
    assert by_name(tmp_path / "world")["Rose"]["description"] == pushed


# --- Notion -------------------------------------------------------------------------------------


def test_notion_links_pages(tmp_path: Path) -> None:
    tale, inn = "a" * 32, "b" * 32
    at = f"The%20%28old%29%20Rose%20{inn}.md"
    text = (
        f'# Tale\n\nAt [the *old* Rose]({at}), [again]({at}#door "The door"), [itself](Tale%20{tale}.md), '
        f"![a picture]({at}), `[in code]({at})`, \\[no link]({at}), [Ghost](Ghost%20{'c' * 32}.md), "
        f"[out](https://example.org/x.md).\n\n```\n[in a block]({at})\n```\n\n[after]({at})\n"
    )
    src = zipped(
        tmp_path / "made.zip",
        {f"Tale {tale}.md": text, f"The (old) Rose {inn}.md": "# The (old) Rose\n\nAn inn.\n"},
    )
    out = tmp_path / "world"
    import_notion(src, out)
    named = by_name(out)
    to = f"ow://narrative/{named['The (old) Rose']['id']}"
    assert named["Tale"]["description"] == (
        f"At [the *old* Rose]({to}), [again]({to}), itself, ![a picture]({at}), `[in code]({at})`, "
        f"\\[no link]({at}), [Ghost](Ghost%20{'c' * 32}.md), [out](https://example.org/x.md).\n\n"
        f"```\n[in a block]({at})\n```\n\n[after]({to})"
    )
