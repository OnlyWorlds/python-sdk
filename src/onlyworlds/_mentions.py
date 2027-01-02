"""A mention in an export's text as a Markdown link to its element: the one writer the import doors share.

``[Rose](ow://character/<id>)`` is the form a text field holds (the address profile's text form inside a world).
A door finds its own mentions and says which element each names; this module writes them. The npm SDK's
``src/convert/mentions.ts`` writes the same text."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from ._schema import FIELD_KINDS
from .address import element_address

__all__ = [
    "Mention",
    "code_spans",
    "element_target",
    "escape_link_label",
    "is_escaped",
    "is_markdown_field",
    "link_label",
    "write_mentions",
]

_ONE_LINE = frozenset({"name", "supertype", "subtype", "image_url"})
_READ_BY_PROGRAMS = frozenset({("map", "background_color"), ("pin", "element_type"), ("zone", "shape")})


def is_markdown_field(etype: str, field: str) -> bool:
    """A reader draws this field's value as Markdown, so a mention in it may be a link: the npm SDK's
    ``isMarkdownField``. A text field of the type, but for the four that keep a one-line meaning and the three a
    program reads; an extension key is none."""
    if field in _ONE_LINE or (etype, field) in _READ_BY_PROGRAMS:
        return False
    return FIELD_KINDS.get(etype, {}).get(field) == "text"


@dataclass(frozen=True)
class Mention:
    """A mention as it stands in a text, ``text[start:end]``: the words it becomes, and the address of the element
    it names, or None where it may be no link (the page itself, or a hidden element named in a visible text)."""

    start: int
    end: int
    words: str
    target: str | None


def element_target(etype: str, eid: str) -> str:
    """The address of an element of this world, as a text holds it."""
    return element_address({"form": "text", "type": etype, "id": eid})


_LABEL = re.compile(r"\]\(|[\\\[\]<]")


def escape_link_label(label: str) -> str:
    """A label as a link holds it, as the npm SDK's ``escapeLinkLabel`` writes it: ``\\``, ``[``, ``]`` and ``<``
    after a backslash, and a ``(`` right after a ``]`` too."""
    return _LABEL.sub(lambda m: "\\]\\(" if m[0] == "](" else f"\\{m[0]}", label)


def link_label(words: str) -> str:
    """Words as the label of a link: on one line, escaped."""
    return escape_link_label(_BREAK.sub(" ", words))


# A list or quote may stand before a fence, a blank line or a table row.
_OPENS = re.compile(r"(?:[ \t>]|(?:[-*+]|[0-9]+[.)])[ \t])*(`{3,}|~{3,})(.*)")
_CLOSES = re.compile(r"[ \t>]*(`{3,}|~{3,})[ \t\r]*")
_BLANK = re.compile(r"[ \t\r>]*")
_ROW = re.compile(r"(?:[ \t>]|(?:[-*+]|[0-9]+[.)])[ \t])*\|")
_BACKTICKS = re.compile(r"`+")
# From the first of the blanks before it on, so that a long run of them with no line end is read once.
_BREAK = re.compile(r"(?<![ \t])[ \t]*[\r\n][ \t\r\n]*")


def _stretches(text: str) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """A text's fenced code blocks, and the runs of lines between them and the blank lines: what an inline code
    span or a link never reaches past."""
    fenced: list[tuple[int, int]] = []
    prose: list[tuple[int, int]] = []
    fence = ""
    at = start = 0  # where this line starts; where the fence, or the run of lines, does
    for line in text.split("\n"):
        end = at + len(line)
        if fence:
            m = _CLOSES.fullmatch(line)
            if m is not None and m[1].startswith(fence):
                fenced.append((start, end))
                fence, start = "", end + 1
        else:
            m = _OPENS.fullmatch(line)
            if m is not None and not (m[1][0] == "`" and "`" in m[2]):
                prose.append((start, at))
                fence, start = m[1], at
            elif _BLANK.fullmatch(line):
                prose.append((start, at))
                start = end + 1
        at = end + 1
    (fenced if fence else prose).append((start, len(text)))
    return fenced, [(s, e) for s, e in prose if s < e]


def is_escaped(text: str, at: int) -> bool:
    """An odd run of backslashes stands right before ``at``."""
    i = at
    while i > 0 and text[i - 1] == "\\":
        i -= 1
    return (at - i) % 2 == 1


def _inline_code(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """The code spans of one run of lines: a run of backticks to the next run of as many. A backslash takes the
    first backtick of a run that would open one."""
    runs = [m.span() for m in _BACKTICKS.finditer(text, start, end)]
    last = {e - s: i for i, (s, e) in enumerate(runs)}
    out: list[tuple[int, int]] = []
    i = 0
    while i < len(runs):
        s, e = runs[i]
        if is_escaped(text, s):
            s += 1
        if s == e or last.get(e - s, -1) <= i:
            i += 1
            continue
        k = i + 1
        while runs[k][1] - runs[k][0] != e - s:
            k += 1
        out.append((s, runs[k][1]))
        i = k + 1
    return out


def code_spans(text: str) -> list[tuple[int, int]]:
    """Where a text is code, fenced or inline, in order: a link written there is not a link."""
    fenced, prose = _stretches(text)
    return sorted(fenced + [span for s, e in prose for span in _inline_code(text, s, e)])


def _links(text: str, start: int, end: int, passed: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """The links and images of one run of lines, ``[label](target)``, the outer one where one holds another.
    ``passed`` (in order) is read over: the code, and the mentions, which are no brackets of the text's own."""
    skip = iter(passed)
    over = next(skip, None)
    opened: list[int] = []
    out: list[tuple[int, int]] = []
    closes = text.rfind(")", start, end)
    i = start
    while i < end:
        while over is not None and over[1] <= i:
            over = next(skip, None)
        if over is not None and over[0] <= i:
            i = over[1]
            continue
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "[":
            opened.append(i)
        elif c == "]" and opened:
            s = opened.pop()
            if text.startswith("(", i + 1) and closes >= i + 2:
                close = text.find(")", i + 2, end)
                while out and out[-1][0] > s:
                    out.pop()
                out.append((s, close + 1))
                i = close
        i += 1
    return out


def write_mentions(text: str, mentions: list[Mention]) -> tuple[str, str]:
    """The text twice, its mentions (in order) written: as their words alone, and as links to their elements.

    In the second a mention stays its words where a link would not be one: it has no target, it is in code or in
    another link or an image, or an exclamation mark or a backslash right before it would make it something else.
    A line break in a link's words is written as a space, and in a table's row a ``|`` after a backslash; nothing
    else of the text differs."""
    if not mentions:
        return text, text
    fenced, prose = _stretches(text)
    kept = list(fenced)  # where a mention stays its words
    n = 0
    for s, e in prose:
        inside: list[tuple[int, int]] = []
        while n < len(mentions) and mentions[n].start < e:
            if mentions[n].start >= s:
                inside.append((mentions[n].start, mentions[n].end))
            n += 1
        if inside:
            code = _inline_code(text, s, e)
            kept += code + _links(text, s, e, sorted(code + inside))
    kept.sort()
    bare: list[str] = []
    linked: list[str] = []
    at = passed = reach = 0
    before = ""  # what stands right before the mention in the linked text
    # Where the last line starts that was asked about, how far it is known to go, and whether it is a table's row:
    # many mentions can stand in one line, which is read once for all of them.
    line = looked = 0
    row: bool | None = None
    for m in mentions:
        between = text[at : m.start]
        bare += (between, m.words)
        linked.append(between)
        before = between or before
        at = m.end
        words = m.words.strip()
        while passed < len(kept) and kept[passed][0] <= m.start:
            reach = max(reach, kept[passed][1])
            passed += 1
        if (
            m.target is None
            or not words
            or m.end <= reach
            or (before.endswith("!") and not is_escaped(before, len(before) - 1))
            or is_escaped(before, len(before))
        ):
            linked.append(m.words)
            before = m.words or before
            continue
        label = link_label(words)
        if "|" in label:
            newer = text.rfind("\n", looked, m.start) + 1
            looked = m.start
            if newer:
                line, row = newer, None
            if row is None:
                row = _ROW.match(text, line) is not None
            if row:
                label = label.replace("|", "\\|")
        lead = m.words[: len(m.words) - len(m.words.lstrip())]
        trail = m.words[len(m.words.rstrip()) :]
        linked.append(f"{lead}[{label}]({m.target}){trail}")
        before = trail or ")"
    bare.append(text[at:])
    linked.append(text[at:])
    return "".join(bare), "".join(linked)
