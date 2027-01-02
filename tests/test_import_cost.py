"""What an export costs to read grows with its size, not with the square of it, whatever stands in it; and a small file
unpacks to no more than a bound and writes no more than one. Each case here took its text again and again before.

A cost is measured in this process's own time, for a text and for one four times as long: four times the work is fine,
sixteen times is not. It is measured again up to three times before it is red, since a busy machine has its moments."""

from __future__ import annotations

import base64
import contextlib
import copy
import dataclasses
import gzip
import io
import json
import pickle
import re
import time
import tracemalloc
import zipfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from test_png import made, piece_by_piece

from onlyworlds import _bounded, campfire, cartovox, legendkeeper, notion, sillytavern, worldanvil
from onlyworlds._bounded import CannotUnpack, Said, TooLarge, Unpacked, not_too_often
from onlyworlds._made import Once
from onlyworlds._mentions import Mention, write_mentions
from onlyworlds._own_picture import OwnPictures
from onlyworlds._png import only_the_picture
from onlyworlds._unnamed import Hidden
from onlyworlds.bring import CannotBring, bring, recognise
from onlyworlds.campfire import import_campfire
from onlyworlds.cartovox import import_cartovox
from onlyworlds.folder import write_folder
from onlyworlds.kanka import html_to_markdown, import_kanka
from onlyworlds.legendkeeper import import_legendkeeper
from onlyworlds.notion import import_notion
from onlyworlds.sillytavern import import_sillytavern
from onlyworlds.worldanvil import import_worldanvil
from onlyworlds.worldfile import read_world_file, world_file_bytes

Call = Callable[[], object]
WORLD_FILES = Path(__file__).resolve().parent.parent / "codegen" / "schema-dist" / "fixtures" / "owworld"
ID = "0123456789abcdef0123456789abcdef"
AID = "0123abcd-0000-4000-8000-{:012x}"


def zipped(files: dict[str, Any]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data if isinstance(data, str | bytes) else json.dumps(data))
    return out.getvalue()


def entity(i: int, **ent: Any) -> dict[str, Any]:
    return {"id": i, "name": f"E{i}", "entity": {"id": i, "name": f"E{i}", **ent}}


def kanka(**characters: Any) -> bytes:
    files = {"campaign.json": {"id": 1, "name": "C"}, "info.json": {"export_version": "4.0"}}
    return zipped(files | {f"characters/{k}.json": v for k, v in characters.items()})


def anvil(articles: str) -> str:
    return (
        f'<div data-clipboard-text="[worldblock:{AID.format(1)}]"></div><div id="world-toc">World Codex</div>{articles}'
    )


def article(i: int, body: str) -> str:
    return (
        f'<div class="article-print-container" id="article-{AID.format(i)}">'
        f'<div class="article-title"><h1>A{i}</h1></div>{body}</div>'
    )


def link(i: int, text: str = "x") -> str:
    return f'<a class="article-explorer-link" data-article-id="{AID.format(i)}">{text}</a>'


def backup(lore: Any = None, more: dict[str, Any] | None = None) -> bytes:
    head = {"format": "cartovox-project-backup", "schema_version": 1, "source_world_id": "w-0123abcd"}
    files = {"atlas-project.json": head, "project/world.json": {"id": "w-0123abcd", "name": "W"}}
    return zipped(files | {"project/lore_overrides.json": lore or {}} | (more or {}))


def note(text: str, **meta: Any) -> bytes:
    return backup({"notes": {"a": text}, "note_meta": {"a": {"category": "faction", **meta}}})


def imported(text: str, pages: list[dict[str, Any]]) -> bytes:
    top = "project/codex/Imported lore/b/"
    files = {f"{top}{p['file']}": text for p in pages}
    return backup(more=files | {f"{top}.import/report.json": {"pages": pages}})


DOORS: dict[str, Callable[..., Any]] = {
    "kanka": import_kanka,
    "notion": import_notion,
    "worldanvil": import_worldanvil,
    "campfire": import_campfire,
    "cartovox": import_cartovox,
    "legendkeeper": lambda source, out, **kw: import_legendkeeper(source, None, out, **kw),
    "sillytavern": import_sillytavern,
}


def door(app: str, make: Callable[[int], str | bytes]) -> Callable[[int, Path], Call]:
    """The whole import of one made-up export, but for the writing: a disk has costs of its own."""

    def ready(n: int, tmp: Path) -> Call:
        data, source = make(n), tmp / f"{n}.zip"
        source.write_bytes(data.encode() if isinstance(data, str) else data)

        def run() -> object:
            try:
                return DOORS[app](source, None, plan_only=True)
            except (ValueError, RecursionError) as e:
                return e

        return run

    return ready


def call(make: Callable[[int], Call]) -> Callable[[int, Path], Call]:
    return lambda n, tmp: make(n)


def cell(text: Callable[[int], str]) -> Callable[[int, Path], Call]:
    return call(lambda n: partial(notion._cell_items, text(n)))


def page(text: Callable[[int], str]) -> Callable[[int, Path], Call]:
    return door("notion", lambda n: zipped({f"Page {ID}.md": f"# Page\n\n{text(n)}"}))


def rows(n: int, row: Callable[[int], str] = lambda i: f"r{i}", head: str = "Name") -> str:
    return "\n".join([head, *(row(i) for i in range(n))]) + "\n"


def table(n: int) -> list[dict[str, Any]]:
    return [{"id": f"r{i}", "parentId": f"r{i + 1}"} for i in range(n)]


def case_of(i: int) -> str:
    return "".join(c.upper() if i >> k & 1 else c for k, c in enumerate("abcdefghijklmn")) + ".png"


def attachments(n: int) -> Call:
    imp = notion._Importer(notion._Tree("x", {}, []), Path("x"))
    return lambda: [imp._media_dest(case_of(i)) for i in range(n)]


def sections(n: int) -> str:
    made = (f'<h3 class="section-title">H</h3><div class="section-payload">{i}</div>' for i in range(n))
    return anvil(article(1, f'<div class="article-content-right">{"".join(made)}</div>'))


def typed(n: int) -> Call:
    """Characters whose place is a name somebody typed, and no link."""

    def one(i: int) -> str:
        template = f'<i class="metadata-value">{"Character" if i % 2 else "Location"}</i>'
        return f'<div id="metadata"><p><b class="metadata-label">Article Template</b>{template}</p></div>'

    imp = worldanvil._Importer(anvil("".join(article(i, one(i)) for i in range(1, n))), Path("x"))
    imp.collect()
    people = [i for i in imp.items if i.etype == "character"]
    assert len(people) == n // 2
    return lambda: [imp._place(i, "Location", "Nowhere") for i in people]


def linked(n: int) -> worldanvil._Importer:
    imp = worldanvil._Importer(anvil("".join(article(i, left(link(i))) for i in range(1, n))), Path("x"))
    imp.collect()
    return imp


def keeper(resources: list[dict[str, Any]]) -> str:
    return json.dumps({"version": 1, "exportId": "e", "resources": resources})


def resource(i: int, **more: Any) -> dict[str, Any]:
    return {"id": f"r{i}", "name": f"R{i}", "pos": str(i), **more}


def board(shows: list[tuple[str, str]]) -> dict[str, Any]:
    shapes = [
        {"id": f"s{i}", "type": "element", "props": {"resourceId": r, "documentId": d}}
        for i, (r, d) in enumerate(shows)
    ]
    return {"id": "b", "name": "B", "type": "board", "content": {"shapes": shapes}}


def mentions(n: int) -> str:
    runs = [{"type": "mention", "attrs": {"id": f"r{i}", "text": "m"}} for i in range(1, n)]
    page = {"id": "d", "type": "page", "content": {"content": [{"type": "paragraph", "content": runs}]}}
    return keeper([resource(0, documents=[page]), *(resource(i, isHidden=True) for i in range(1, n))])


def cards(n: int) -> str:
    pages = [{"id": f"d{i}", "name": "D", "type": "page", "content": {}} for i in range(n)]
    shown = board([("r1", f"d{i}") for i in range(n)])
    return keeper([resource(0, documents=[shown]), resource(1, documents=pages)])


def boards(n: int) -> str:
    return keeper([resource(i, documents=[board([(f"r{i + 1}", "b")])]) for i in range(n)])


def offer(n: int) -> Call:
    rows = [resource(i, parentId=legendkeeper.TEMPLATES_PARENT, tags=["city"]) for i in range(n)]
    snap = legendkeeper.Snapshot("p", {}, rows)
    return lambda: legendkeeper._offer(snap, {}, legendkeeper.ImportMap("x", {"city": "location"}, frozenset()))


def named_alike(n: int) -> bytes:
    """Pages of one name, and one that names it."""
    return backup({"notes": {f"n{i}": "# Same" for i in range(n)}, "note_meta": {}})


def panels(n: int) -> str:
    made = (f'<div class="panel-section"><div class="panel-header">P</div><p>{i}</p></div>' for i in range(n))
    return f'<section class="export-item"><h1 class="item-title">A</h1>{"".join(made)}</section>'


def left(body: str) -> str:
    return f'<div class="article-content-left">{body}</div>'


def card(**data: Any) -> str:
    return json.dumps({"spec": "chara_card_v3", "data": {"name": "Ada", **data}})


def book(entries: list[dict[str, Any]]) -> str:
    return json.dumps({"entries": {str(i): {"key": [f"k{i}"], "content": "C", **e} for i, e in enumerate(entries)}})


def chunk(what: bytes, data: bytes, size: int | None = None) -> bytes:
    return (len(data) if size is None else size).to_bytes(4, "big") + what + data + bytes(4)


def png(*chunks: bytes) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunks) + chunk(b"IEND", b"")


def in_png(text: str) -> bytes:
    return chunk(b"tEXt", b"ccv3\0" + base64.b64encode(text.encode()))


def name_each(n: int) -> None:
    own = OwnPictures([f"media/{i} the\u0301.png" for i in range(n)])
    assert [own.file_of(f"media/{i} th%C3%A9.png") is None for i in (0, n - 1, n)] == [False, False, True]
    for i in range(2 * n):
        own.file_of(f"media/{i} th%C3%A9.png")


def said(app: str, make: Callable[[int], str | bytes]) -> Callable[[int, Path], Call]:
    """``door``, and its report written out too."""

    def ready(n: int, tmp: Path) -> Call:
        run = door(app, make)(n, tmp)
        return lambda: getattr(run(), "render", str)()

    return ready


def known(make: Callable[[int], str | bytes], times: int = 1) -> Callable[[int, Path], Call]:
    """Which file it is, asked of it alone, and so many times where once is over too soon to be measured."""

    def ready(n: int) -> Call:
        data = make(n)
        raw = data.encode() if isinstance(data, str) else data

        def run() -> None:
            for _ in range(times):
                with contextlib.suppress(CannotBring):
                    recognise(raw)

        return run

    return call(ready)


#: a name -> how large the smaller of the two is, and what makes the call
CASES: dict[str, tuple[int, Callable[[int, Path], Call]]] = {
    "kanka: mentions never closed": (1000, door("kanka", lambda n: kanka(a_1=entity(1, entry="[entity:1|" * n)))),
    "kanka: an attribute of them": (
        600,
        door(
            "kanka", lambda n: kanka(a_1=entity(1, entityAttributes=[{"name": "location", "value": "[entity:1|" * n}]))
        ),
    ),
    "kanka: end tags of nothing open": (
        1700,
        door("kanka", lambda n: kanka(a_1=entity(1, entry="<x>" * n + "</y>" * n))),
    ),
    "kanka: attributes of one name": (
        1000,
        door(
            "kanka",
            lambda n: kanka(a_1=entity(1, entityAttributes=[{"name": "x", "value": str(i)} for i in range(n)])),
        ),
    ),
    "a mention's words, a long run of blanks": (
        4000,
        call(lambda n: lambda: write_mentions("m", [Mention(0, 1, "a" + " " * n + "b", "ow://character/x")])),
    ),
    "mentions in one line that begins like a table's": (
        700,
        call(
            lambda n: (
                lambda: write_mentions(
                    "> " * n + "m " * n,
                    [Mention(2 * n + 2 * i, 2 * n + 2 * i + 1, "a|b", "ow://character/x") for i in range(n)],
                )
            )
        ),
    ),
    "notion: [": (5000, page(lambda n: "[" * n)),
    "notion: [ and one ]": (30_000, page(lambda n: "[" * n + "] ")),
    "notion: [a](x": (3000, page(lambda n: "[a](x" * n)),
    "notion, a cell: [,": (30_000, cell(lambda n: "[," * n)),
    "notion, a cell: [a](b,": (1500, cell(lambda n: "[a](b," * n)),
    "notion, a cell: blanks": (8000, cell(lambda n: "a" + " " * n + "b")),
    "notion, a cell: (.md.md": (1500, cell(lambda n: "a (" + ".md" * n)),
    "notion, a cell: (000": (2500, cell(lambda n: "a (" + "0" * n)),
    "notion: a file name of blanks": (2500, call(lambda n: lambda: notion.parse_name("a" + " " * n + "b"))),
    "notion: a wide head over short rows": (
        150,
        door("notion", lambda n: zipped({f"Things {ID}.csv": rows(n, head="Name" + ",a" * n * 20)})),
    ),
    "notion: columns of one name": (
        900,
        door("notion", lambda n: zipped({f"Things {ID}.csv": "Name" + ",a" * n + "\nx\n"})),
    ),
    "notion: a long title and short rows": (
        170,
        door("notion", lambda n: zipped({f"Things {ID}.csv": rows(n), "p.md": "# " + "a" * n * 300 + "\n"})),
    ),
    "notion: a page whose lines fit each row": (
        900,
        door(
            "notion",
            lambda n: zipped(
                {
                    f"Things {ID}.csv": rows(n, lambda i: "t,x (y.md)", "Name,A"),
                    "p.md": "# t\n\n" + "A: x  (y.md)\n" * n,
                }
            ),
        ),
    ),
    "notion: a folder of rows and other pages": (
        220,
        door(
            "notion",
            lambda n: zipped({f"Things {ID}.csv": rows(n), **{f"Things {ID}/q{i}.md": f"# q{i}\n" for i in range(n)}}),
        ),
    ),
    "notion: pages each in a folder of its own": (
        180,
        door(
            "notion",
            lambda n: zipped(
                {
                    f"Page {ID}.md": "# Page\n",
                    **{f"q{i}/p{i}.md": "a" for i in range(n)},
                    **{f"z{i}.md": "a" for i in range(n)},
                }
            ),
        ),
    ),
    "notion: databases beside folders": (
        190,
        door(
            "notion",
            lambda n: zipped(
                {
                    f"Page {ID}.md": "# Page\n",
                    **{f"D{i}.csv": "Name\na\n" for i in range(n)},
                    **{f"F{i}/p.md": "# p\n" for i in range(n)},
                }
            ),
        ),
    ),
    "notion: attachments of one name": (300, call(attachments)),
    "worldanvil: articles and links, their types": (900, call(lambda n: linked(n)._type)),
    "worldanvil: articles and links, what is hidden": (900, call(lambda n: linked(n)._privacy)),
    "worldanvil: links to nothing": (
        1500,
        door("worldanvil", lambda n: anvil(article(1, left("".join(link(9 + i) for i in range(n)))))),
    ),
    "worldanvil: places typed by name": (1000, call(typed)),
    "worldanvil: one in another in another": (
        60,
        door("worldanvil", lambda n: anvil(article(1, "<i>" * n + "<br>" * n * 90))),
    ),
    "worldanvil: links to hidden ones": (
        1800,
        door(
            "worldanvil",
            lambda n: anvil(
                article(
                    1, left("".join(link(i).replace("<a ", '<a data-article-privacy="private" ') for i in range(2, n)))
                )
                + "".join(article(i, "") for i in range(2, n))
            ),
        ),
    ),
    "worldanvil: fields of one heading": (2500, door("worldanvil", sections)),
    "campfire: panels of one name": (900, door("campfire", panels)),
    "legendkeeper: a page in a page in a page": (1000, call(lambda n: lambda: legendkeeper._split_hidden(table(n)))),
    "legendkeeper: mentions of hidden pages": (7000, door("legendkeeper", mentions)),
    "legendkeeper: cards of one page's documents": (900, door("legendkeeper", cards)),
    "legendkeeper: a board on a board on a board": (3500, door("legendkeeper", boards)),
    "legendkeeper: templates": (1200, call(offer)),
    "cartovox: pages of one name": (5000, door("cartovox", named_alike)),
    "cartovox: a list in a page's head": (
        12_000,
        door(
            "cartovox",
            lambda n: backup(more={"project/codex/characters/a.md": "---\nk:\n" + "- a\n" * n + "---\n"}),
        ),
    ),
    "cartovox: a long text in a page's head": (
        25_000,
        door(
            "cartovox",
            lambda n: backup(more={"project/codex/characters/a.md": "---\nk: a\n" + "some words\n" * n + "---\n"}),
        ),
    ),
    "cartovox: a field of many links": (
        2500,
        door("cartovox", lambda n: note("# A\n", fields={"Leader": ",".join(f"[[n{i}]]" for i in range(n))})),
    ),
    "sillytavern: many entries": (6000, said("sillytavern", lambda n: book([{}] * n))),
    "sillytavern: many entries in a card's book": (
        6000,
        said("sillytavern", lambda n: card(character_book={"entries": [{"keys": ["k"], "content": "C"}] * n})),
    ),
    "sillytavern: many keys in one entry": (
        60_000,
        said("sillytavern", lambda n: book([{f"o{i}": i for i in range(n)}])),
    ),
    "sillytavern: many empty keys in one entry": (
        40_000,
        said("sillytavern", lambda n: book([{f"o{i}": "" for i in range(n)}])),
    ),
    "sillytavern: many words that wake one entry": (
        300_000,
        said("sillytavern", lambda n: book([{"key": [f"k{i}" for i in range(n)]}])),
    ),
    "sillytavern: many greetings": (
        20_000,
        said("sillytavern", lambda n: card(alternate_greetings=[f"Hello {i}" for i in range(n)])),
    ),
    "sillytavern: many pictures": (
        20_000,
        said(
            "sillytavern",
            lambda n: card(assets=[{"type": "icon", "uri": f"https://example.com/{i}"} for i in range(n)]),
        ),
    ),
    "sillytavern: a long name of blanks": (
        5000,
        said("sillytavern", lambda n: card(name="a" + " " * n + "b", scenario="S")),
    ),
    "sillytavern: placeholders begun and never ended": (
        2000,
        said("sillytavern", lambda n: card(description="{{char" * n)),
    ),
    "sillytavern: many things beside the card": (
        60_000,
        said("sillytavern", lambda n: json.dumps({**json.loads(card()), **{f"o{i}": i for i in range(n)}})),
    ),
    "sillytavern: a long card in a picture": (
        3_000_000,
        said("sillytavern", lambda n: png(in_png(card(description="a b " * n)))),
    ),
    "a picture in many pieces": (
        20_000,
        call(lambda n: partial(only_the_picture, piece_by_piece(n), 100_000)),
    ),
    "a picture of many rows": (4_000_000, call(lambda n: partial(only_the_picture, made(width=1, height=n), 100))),
    "many pictures, and as many that are not there": (5000, call(lambda n: partial(name_each, n))),
    "a long path of accents to no picture": (
        40_000,
        call(lambda n: partial(OwnPictures(["media/a"]).file_of, "media/" + "\u0301\u0323" * n)),
    ),
    "sillytavern: many hidden texts": (
        60_000,
        call(lambda n: partial(sillytavern._instruction_texts, {"x_card_system_prompt": [["a"]] * n}, 50, 1000)),
    ),
    "which file: JSON that might be a card, again and again": (
        3000,
        known(lambda n: '{"a":[' + '"spec"    ,"entries"    ,' * n),
    ),
    "which file: a picture in many pieces": (24_000, known(lambda n: png(*[chunk(b"tEXt", b"Title")] * n), times=12)),
    "a file to pass on: one word of many ids": (
        9000,
        call(lambda n: partial(Hidden([AID.format(7)]).world, {"description": f"x{AID.format(7)}" * n})),
    ),
    "cartovox: quotes in quotes": (
        220,
        door("cartovox", lambda n: note("# A\n\n" + ">" * n + "[!secret]\n" + (">" * n + "a\n") * 9)),
    ),
    "cartovox: a title of blanks": (2500, door("cartovox", lambda n: note("# " + " " * n + "\n"))),
    "cartovox: a field of blanks": (
        1800,
        door("cartovox", lambda n: note("# A\n", fields={"Leader": "a" + " " * n + "b"})),
    ),
    "cartovox: many fields over many lines": (
        600,
        door(
            "cartovox",
            lambda n: imported(
                "# P\n\n## Additional fields\n" + "**x:** y\n" * n,
                [{"id": "p", "file": "p.md", "fields": {f"k{i}": "v" for i in range(n)}}],
            ),
        ),
    ),
    "cartovox: ideas of one id": (
        500,
        door(
            "cartovox",
            lambda n: backup(
                {"story_hooks": {"append": [{"id": "s", "title": "t", "canon_status": "author_canon"}] * n}}
            ),
        ),
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_a_cost_grows_with_the_text_and_not_with_its_square(name: str, tmp_path: Path) -> None:
    n, make = CASES[name]
    took: list[tuple[float, float]] = []
    for _ in range(3):
        costs = []
        for size in (n, 4 * n):
            run = make(size, tmp_path)
            began = time.process_time()
            run()
            costs.append(time.process_time() - began)
        small, large = costs
        if large < 0.1 or large < 8 * max(small, 0.032):  # Windows counts in steps of 16 ms
            return
        took.append((small, large))
        if large > 5:
            break  # no busy moment
    pytest.fail(f"four times the text took far more than four times as long: {took}")


def test_no_door_reads_a_list_to_add_to_it_once() -> None:
    """``if x not in y: y.append(x)`` over ids costs the square of a page's mentions, and hides in the time of a
    whole import: no door writes it. ``Once`` knows what it holds."""
    for module in ("kanka", "notion", "worldanvil", "legendkeeper", "campfire", "cartovox", "sillytavern"):
        text = (Path(_bounded.__file__).parent / f"{module}.py").read_text(encoding="utf-8")
        assert re.findall(r"if [^\n]+ not in ([\w.]+):\n\s+\1\.append\(", text) == []


def test_ids_once_each() -> None:
    ids = Once(["b", "a", "b"])
    ids.add("a", "c", "c")
    assert ids == ["b", "a", "c"]
    ids.back_to(1)
    ids.add("c", "b", "a")
    assert ids == ["b", "c", "a"] and type(copy.deepcopy(ids)) is list
    began = time.process_time()
    Once().add(*(str(i) for i in range(200_000)))
    assert time.process_time() - began < 5  # a list read at each would take minutes


# --- what a zip unpacks to -----------------------------------------------------------------------------------------


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    """A bound of 100,000 bytes in the place of 256 MB, so that these take no time."""
    monkeypatch.setattr(_bounded, "MOST_UNPACKED", 100_000)


def notion_zip(**files: Any) -> bytes:
    return zipped(
        {f"Page {ID}.md": "# Page\n\n![a](a.png) ![b](b.png)\n", **{k.replace("_", "."): v for k, v in files.items()}}
    )


TOO_MUCH: dict[str, Callable[[], bytes]] = {
    "kanka, one file": lambda: kanka(a_1=entity(1, entry="a" * 200_000)),
    "kanka, its files together": lambda: kanka(**{f"a_{i}": entity(i, entry="a" * 30_000) for i in range(1, 9)}),
    "notion, one page": lambda: notion_zip(x_md="a" * 200_000),
    "notion, one table": lambda: notion_zip(x_csv="Name\n" + "a" * 200_000),
    "notion, its pictures together": lambda: notion_zip(a_png=b"\0" * 60_000, b_png=b"\0" * 60_000),
    "notion, a zip in it": lambda: zipped({f"ExportBlock-{ID}-Part-1.zip": notion_zip(x_md="a" * 200_000)}),
    "notion, a zip in it that is itself too much": lambda: zipped({f"ExportBlock-{ID}-Part-1.zip": b"\0" * 200_000}),
    "cartovox, its files together": lambda: backup(
        {"notes": {"a": "a" * 60_000}}, {"project/codex/characters/a.md": "b" * 60_000}
    ),
}


@pytest.mark.usefixtures("small")
@pytest.mark.parametrize("name", TOO_MUCH)
def test_a_zip_that_unpacks_to_too_much_is_refused_and_writes_nothing(name: str, tmp_path: Path) -> None:
    data, app = TOO_MUCH[name](), name.split(",")[0]
    with pytest.raises(CannotBring) as e:
        bring(data, "export.zip")
    assert (e.value.reason, e.value.app) == ("too_large", app)
    assert str(e.value) == f"export.zip: the export unpacks to more than {max(100_000, 4 * len(data))} bytes; refused"
    (tmp_path / "a.zip").write_bytes(data)
    with pytest.raises(ValueError, match="unpacks to more than"):
        DOORS[app](tmp_path / "a.zip", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_every_door_says_too_large_for_what_is_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    for door in (legendkeeper, worldanvil, campfire, sillytavern):
        monkeypatch.setattr(door, "MAX_EXPORT_BYTES", 100)
    monkeypatch.setattr(cartovox, "MAX_MEMBER_BYTES", 1000)
    exports: dict[str, bytes] = {
        "legendkeeper": gzip.compress(json.dumps({"exportId": "q", "resources": [], "version": "a" * 200}).encode()),
        "worldanvil": anvil(article(1, left("a" * 200))).encode(),
        "campfire": f'<section class="export-item"><p class="item-description">{"a" * 200}</p></section>'.encode(),
        "cartovox": backup({"notes": {"a": "a" * 2000}}, {}),
        "sillytavern": card(description="a" * 200).encode(),
    }
    for app, data in exports.items():
        with pytest.raises(CannotBring) as e:
            bring(data, "export.zip")
        assert (e.value.reason, e.value.app) == ("too_large", app)


@pytest.mark.usefixtures("small")
def test_a_world_file_of_a_stranger_has_the_bound_too(tmp_path: Path) -> None:
    body = {"id": "01a2bedc-b770-752a-8437-362fe6c84aef", "name": "Ada", "description": "a" * 200_000}
    write_folder(tmp_path / "w", {"id": "01a2bedc-b770-752a-8437-362fe6c84aee", "name": "W"}, {"character": [body]})
    data = world_file_bytes(tmp_path / "w")
    assert read_world_file(data).entries  # its format asks a reader for 2 GB
    with pytest.raises(CannotBring) as e:
        bring(data, "w.owworld")
    assert (e.value.reason, e.value.app) == ("too_large", "onlyworlds")
    for name, reason in (
        ("14-declared", "too_large"),
        ("14-lying", "refused"),
        ("14-stored-lying", "refused"),
        ("22-bad-utf8", "damaged"),
    ):
        with pytest.raises(CannotBring) as e:
            bring(WORLD_FILES.joinpath(f"fail-OW-{name}.owworld").read_bytes(), "w.owworld")
        assert e.value.reason == reason  # one that holds more than it says is broken, not too large
    body["description"] = "a" * 50_000
    write_folder(tmp_path / "v", {"id": "01a2bedc-b770-752a-8437-362fe6c84aee", "name": "W"}, {"character": [body]})
    assert bring(world_file_bytes(tmp_path / "v"), "v.owworld").report["elements"] == 1


@pytest.mark.usefixtures("small")
def test_a_large_export_may_unpack_to_what_it_holds(tmp_path: Path) -> None:
    source = tmp_path / "a.zip"
    for how, fits in ((zipfile.ZIP_STORED, True), (zipfile.ZIP_DEFLATED, False)):  # the same picture, packed or not
        with zipfile.ZipFile(source, "w", how) as zf:
            zf.writestr(f"Page {ID}.md", "# Page\n\n![a](a.png)\n")
            zf.writestr("a.png", bytes(210_000))
        if fits:
            assert import_notion(source, tmp_path / "w").media == ["media/notion/a.png"]
            assert (tmp_path / "w" / "media" / "notion" / "a.png").read_bytes() == bytes(210_000)
        else:
            with pytest.raises(TooLarge):
                import_notion(source, tmp_path / "no")


@pytest.mark.usefixtures("small")
def test_what_is_never_read_does_not_count_and_what_is_read_twice_counts_once(tmp_path: Path) -> None:
    source = tmp_path / "a.zip"
    source.write_bytes(zipped({"campaign.json": {"id": 1}, "info.json": {}, "gallery/x.png": b"\0" * 300_000}))
    assert import_kanka(source, None, plan_only=True).total == 0
    source.write_bytes(
        zipped({f"Things {ID}.csv": "Name,A\nt,1\n", "p.md": "# t\n\nA: 1\n" + "a" * 60_000})
    )  # read to find its row, and for its text
    assert import_notion(source, None, plan_only=True).total == 1


def test_what_an_entry_says_of_its_size_is_not_what_counts(tmp_path: Path) -> None:
    source = tmp_path / "a.zip"
    source.write_bytes(zipped({"a": b"\0" * 5000, "b": b"\0" * 5000}))
    for most, fits in ((10_000, True), (9_999, False)):
        with zipfile.ZipFile(source) as zf:
            unpacked = Unpacked("a.zip", 0)
            unpacked.most = most
            entries = [unpacked.entry(zf, info) for info in zf.infolist()]
            entries[0].info.file_size = 4_000_000_000  # it says so, and holds no more than it did
            if fits:
                unpacked.room_for(entries)
                assert [len(e()) for e in (*entries, *entries)] == [5000] * 4
            else:
                with pytest.raises(TooLarge):
                    unpacked.room_for(entries)


def test_a_few_bytes_that_say_they_are_small_are_not_unpacked_to_what_they_grow_to() -> None:
    data = bytearray(zipped({"word/document.xml": "x", "docProps/core.xml": b" " * 300_000_000}))
    with zipfile.ZipFile(io.BytesIO(bytes(data))) as zf:
        size = zf.getinfo("docProps/core.xml").file_size
    assert data.count(size.to_bytes(4, "little")) == 2
    lying = bytes(data).replace(size.to_bytes(4, "little"), (1000).to_bytes(4, "little"))
    tracemalloc.start()
    with pytest.raises(CannotBring):
        recognise(lying)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 16 * 1024 * 1024


@pytest.mark.parametrize("app", ["kanka", "notion"])
def test_an_entry_that_cannot_be_unpacked_is_damaged_and_never_a_fault_of_ours(app: str) -> None:
    data = kanka(a_1=entity(1)) if app == "kanka" else notion_zip()
    at = data.index(b"PK\x01\x02")
    locked = bytearray(data)
    while at >= 0:
        locked[at + 8] |= 1  # every entry says it asks for a password
        at = bytes(locked).find(b"PK\x01\x02", at + 4)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        last = zf.infolist()[-1]
    start = last.header_offset + 30 + len(last.filename)
    broken = data[:start] + b"\xff" * 4 + data[start + 4 :]
    for bad in (bytes(locked), broken):
        with pytest.raises(CannotBring) as e:
            bring(bad, "export.zip")
        assert (e.value.reason, e.value.app) == ("damaged", app)
        assert str(e.value).startswith("export.zip: cannot read '")


# --- a picture made to cost ----------------------------------------------------------------------------------------

MOST = sillytavern.MAX_CHUNK_BYTES


@pytest.mark.parametrize(
    ("make", "reason", "says"),
    [
        (lambda: png(chunk(b"IDAT", b"x", 2**32 - 1), in_png(card())), "unknown", "no character card in it"),
        (lambda: png(chunk(b"tEXt", b"chara\0e30=", 2**31)), "unknown", "no character card in it"),
        (lambda: png(chunk(b"tEXt", b"chara\0" + b"A" * MOST)), "refused", "a.png: the card in the PNG cannot be read"),
        (
            lambda: png(chunk(b"tEXt", b"chara\0" + base64.b64encode(b"[" * (MOST // 4 * 3)))),
            "refused",
            "a.png: the card in the PNG cannot be read (nested more than 200 deep)",
        ),
        (
            lambda: png(chunk(b"tEXt", b"chara\0" + b"A" * (MOST + 1))),
            "too_large",
            f"a.png: the card in the PNG is more than {MOST} bytes; refused",
        ),
        (lambda: png(*[chunk(b"IDAT", b"")] * 100_000, in_png(card())), "unknown", "no character card in it"),
        (
            lambda: png(in_png(card()), *[chunk(b"IDAT", b"")] * 100_000),
            "too_large",
            "a.png: a PNG of more than 100000 chunks; refused",
        ),
        (
            lambda: png(*[chunk(b"tEXt", b"chara\0")] * 99_999),
            "refused",
            "a.png: the card in the PNG cannot be read",
        ),
    ],
    ids=[
        "a length it has not",
        "a card of a length it has not",
        "64 MB of nothing",
        "64 MB of brackets",
        "more than 64 MB",
        "a card behind a hundred thousand pieces",
        "a card before them",
        "a hundred thousand cards",
    ],
)
def test_a_picture_made_to_cost_is_answered_soon(make: Callable[[], bytes], reason: str, says: str) -> None:
    data = make()
    began = time.process_time()
    with pytest.raises(CannotBring) as e:
        bring(data, "a.png")
    took = time.process_time() - began
    assert (e.value.reason, e.value.app) == (reason, None if reason == "unknown" else "sillytavern")
    assert says in str(e.value) and took < 10, took


# --- what one name writes ------------------------------------------------------------------------------------------


def test_a_long_name_said_again_and_again_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(_bounded, "MOST_SAID", 100_000)
    long = "b" * 3000
    exports: dict[str, bytes] = {
        "kanka": kanka(a_1=entity(1, entry="[entity:2]" * 50), b_2=entity(2, name=long)),
        "notion": zipped({f"{'b' * 200} {ID}.csv": rows(900, lambda i: f"r{i},1", "Name,A")}),
        "worldanvil": anvil(article(1, left(link(2, "") * 50)) + article(2, "").replace("A2", long)).encode(),
        "sillytavern": card(name=long, alternate_greetings=["Hello"] * 50).encode(),
    }
    for app, data in exports.items():
        source = tmp_path / app
        source.write_bytes(data)
        with pytest.raises(TooLarge, match="says its names so often"):
            DOORS[app](source, tmp_path / "out")
        assert not (tmp_path / "out").exists()
        with pytest.raises(CannotBring) as e:
            bring(data, "a.zip")
        assert (e.value.reason, e.value.app) == ("too_large", app)


def test_a_report_of_too_many_words_is_cut_and_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "a.zip"
    source.write_bytes(kanka(a_1=entity(1, name="b" * 3000, entry="[entity:9]" * 50)))
    report = import_kanka(source, None, plan_only=True)
    whole = report.render()
    monkeypatch.setattr(_bounded, "MOST_SAID", 100_000)
    cut = report.render()
    assert len(whole) > 150_000 and len(cut) < 101_000
    lines = cut.splitlines()
    assert lines[-1] == "(The report is cut here: the rest is too long to read.)"
    assert whole.splitlines()[: len(lines) - 1] == lines[:-1]


def test_what_is_said_is_counted_line_by_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_bounded, "MOST_SAID", 10)
    said = Said(["abc"])
    said += ["def"]
    assert said == ["abc", "def"] and said.take("gh") == "gh" and len(said) == 2
    said.append("ij")
    with pytest.raises(TooLarge):
        said.extend(["k"])
    again, same, other = (bytes(200).decode() for _ in range(3))
    assert not_too_often({"character": [{"name": same}, {"name": other}]})  # two texts that are equal stand there twice
    with pytest.raises(TooLarge):
        not_too_often({"character": [{"name": again}, {"subtype": [again]}]})
    with pytest.raises(TooLarge):
        not_too_often({"character": [{again: 1}, {again: 2}]})


def test_a_report_can_be_copied_and_sent_to_another_process(tmp_path: Path) -> None:
    source = tmp_path / "a.zip"
    source.write_bytes(kanka(a_1=entity(1, entry="[entity:9]")))
    report = import_kanka(source, None, plan_only=True)
    report.notes.append("a word more")
    for same in (pickle.loads(pickle.dumps(report)), copy.deepcopy(report), dataclasses.replace(report)):
        assert same.notes == report.notes and same.render() == report.render()
    assert type(copy.copy(Said(["a"]))) is list


def nested(deep: int, lines: int) -> str:
    return "<ul><li>" * deep + "a line<br>" * lines


@pytest.mark.parametrize("app", ["kanka", "worldanvil", "campfire"])
def test_lists_in_lists_that_would_be_written_out_many_times_over_are_refused_soon(app: str) -> None:
    html = nested(200, 40_000)
    exports: dict[str, bytes] = {
        "kanka": kanka(a_1=entity(1, entry=html)),
        "worldanvil": anvil(article(1, left(html))).encode(),
        "campfire": f'<section class="export-item"><p class="item-description">{html}</p></section>'.encode(),
    }
    began = time.process_time()
    with pytest.raises(CannotBring, match="elements in elements so deep") as e:
        bring(exports[app], "a.zip")
    assert (e.value.reason, e.value.app) == ("too_large", app) and time.process_time() - began < 10


def test_lists_in_lists_as_people_write_them_are_no_such_thing() -> None:
    text = html_to_markdown(nested(20, 40_000))
    assert text.count("\n") == 39_999 and text.endswith("\n" + " " * 40 + "a line")


def test_a_bring_is_never_silent_while_it_reads_and_at_its_end() -> None:
    """Whoever waits for it ends a run that says nothing for long, and both stretches grow with the world."""
    said: list[float] = []
    bring(kanka(**{f"a_{i}": entity(i) for i in range(1, 260)}), "a.zip", on_progress=said.append)
    assert said == sorted(set(said)) and said[-1] == 1.0
    assert sum(0.05 < s < 0.2 for s in said) >= 8 and sum(0.95 < s < 1 for s in said) >= 20


def test_cannot_unpack_and_too_large_are_value_errors() -> None:
    assert issubclass(CannotUnpack, ValueError) and issubclass(TooLarge, ValueError)
