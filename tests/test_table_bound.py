"""The table writers fill short rows within a bound (``_markdown.pad_rows``, 65,536 empty cells a table), so an export
with one wide row over many short ones writes Markdown that grows with its input, not as rows times columns. The npm
SDK's ``htmlToMarkdown`` is the Kanka writer's twin and answers the same bytes."""

from __future__ import annotations

import time

from onlyworlds._markdown import MAX_PADDED_CELLS, pad_rows
from onlyworlds.kanka import html_to_markdown


def table(*widths: int) -> str:
    return "<table>" + "".join("<tr>" + "<td>x</td>" * w + "</tr>" for w in widths) + "</table>"


def test_pad_rows_fills_to_the_bound_exactly_and_no_further() -> None:
    assert MAX_PADDED_CELLS == 65_536
    rows = [["a"] * 257] + [["x"] for _ in range(257)]
    out = pad_rows(rows, 257)
    assert [len(r) for r in out] == [257] * 257 + [1]
    assert sum(len(r) for r in out) == sum(len(r) for r in rows) + 65_536


def test_pad_rows_keeps_every_cell_and_fills_a_later_row_that_still_fits() -> None:
    rows = [["a", "b", "c"], ["x"], ["y", "z"]]
    assert pad_rows(rows, 3) == [["a", "b", "c"], ["x", "", ""], ["y", "z", ""]]
    big = [["w"] * 70_000, ["x"], ["y"] * 69_999]
    assert [len(r) for r in pad_rows(big, 70_000)] == [70_000, 1, 70_000]


def test_a_wide_row_over_many_empty_rows_writes_bounded_markdown() -> None:
    html = "<table><tr>" + "<td>a</td>" * 1000 + "</tr>" + "<tr></tr>" * 2000 + "</table>"
    start = time.perf_counter()
    md = html_to_markdown(html)
    assert time.perf_counter() - start < 5
    assert len(md) < 300_000
    assert md.count("\n") == 1 + 2000


def test_a_short_header_is_filled_like_any_row() -> None:
    md = html_to_markdown(table(1, 3, 2))
    assert md == "| x |  |  |\n| --- | --- | --- |\n| x | x | x |\n| x | x |  |"
