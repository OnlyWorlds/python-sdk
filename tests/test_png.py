"""A PNG's picture and nothing else of it (``onlyworlds._png``): what stays, what goes, what is no whole picture. The
files are made here; each is small, and every kind of picture PNG has is among them."""

from __future__ import annotations

import struct
import time
import zlib
from collections.abc import Callable
from itertools import pairwise
from typing import Any

import pytest

from onlyworlds import _png
from onlyworlds._png import SIGNATURE, NoPicture, only_the_picture, walk

MOST = 1000
WORDS = b"never in the picture"


def chunk(what: bytes, held: bytes, *, crc: int | None = None, size: int | None = None) -> bytes:
    said = len(held) if size is None else size
    return said.to_bytes(4, "big") + what + held + (zlib.crc32(what + held) if crc is None else crc).to_bytes(4, "big")


def head(width: int, height: int, kind: int = 2, bits: int = 8, lace: int = 0) -> bytes:
    return chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, bits, kind, 0, 0, lace))


PASSES = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def rows(width: int, height: int, kind: int = 2, bits: int = 8, lace: int = 0) -> bytes:
    """Pixels that are all alike: for each row its filter, then as many bytes as it needs."""
    a_pixel = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[kind] * bits
    out = b""
    for x, y, across, down in PASSES if lace else ((0, 0, 1, 1),):
        columns, lines = len(range(x, width, across)), len(range(y, height, down))
        if columns:
            out += (b"\1" + bytes((columns * a_pixel + 7) // 8)) * lines
    return out


def pixels(data: bytes, pieces: int = 1) -> bytes:
    packed = zlib.compress(data)
    cut = [len(packed) * n // pieces for n in range(pieces + 1)]
    return b"".join(chunk(b"IDAT", packed[a:b]) for a, b in pairwise(cut))


END = chunk(b"IEND", b"")


def piece_by_piece(pieces: int) -> bytes:
    """A picture whose pixels lie in so many chunks."""
    size = {"width": 1, "height": pieces, "kind": 0}
    packed = zlib.compress(rows(**size), 0)
    step = -(-len(packed) // pieces)
    parts = (chunk(b"IDAT", packed[at : at + step]) for at in range(0, len(packed), step))
    return SIGNATURE + head(**size) + b"".join(parts) + END


def made(*before: bytes, width: int = 5, height: int = 3, **how: Any) -> bytes:
    return SIGNATURE + head(width, height, **how) + b"".join(before) + pixels(rows(width, height, **how)) + END


def chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    return [(what, data[a:b]) for what, a, b in walk(data, MOST)]


def clean(data: bytes) -> bytes:
    return only_the_picture(data, MOST)[0]


def profile(size: int = 200, name: bytes = b"ICC profile", words: bytes = b"acsp") -> bytes:
    body = size.to_bytes(4, "big") + bytes(32) + words + bytes(160)
    return chunk(b"iCCP", name + b"\0\0" + zlib.compress(body))


@pytest.mark.parametrize("lace", [0, 1])
@pytest.mark.parametrize(
    ("kind", "bits"),
    [
        (k, b)
        for k, many in {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}.items()
        for b in many
    ],
)
def test_every_kind_of_picture_stays_as_it_is(kind: int, bits: int, lace: int) -> None:
    palette = [chunk(b"PLTE", bytes(3 * 2))] if kind == 3 else []
    for width, height in ((1, 1), (5, 3), (9, 17)):
        data = made(*palette, width=width, height=height, kind=kind, bits=bits, lace=lace)
        assert only_the_picture(data, MOST) == (data, {})


def test_what_says_its_colour_and_its_size_stays() -> None:
    says = [
        chunk(b"cHRM", bytes(32)),
        chunk(b"gAMA", bytes(4)),
        chunk(b"sRGB", b"\0"),
        chunk(b"cICP", bytes(4)),
        chunk(b"mDCV", bytes(24)),
        chunk(b"cLLI", bytes(8)),
        profile(),
        chunk(b"pHYs", bytes(9)),
        chunk(b"tRNS", bytes(6)),
    ]
    data = made(*says)
    assert only_the_picture(data, MOST) == (data, {})


@pytest.mark.parametrize(
    "what", [b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME", b"sPLT", b"hIST", b"bKGD", b"sBIT", b"caBX", b"vpAg", b"abcd"]
)
def test_everything_else_goes_wherever_it_stands(what: bytes) -> None:
    other, plain = chunk(what, WORDS), made()
    at = plain.index(b"IDAT") - 4
    data = plain[:at] + other + plain[at:-12] + other + other + plain[-12:]
    assert only_the_picture(data, MOST) == (plain, {what.decode(): 3})


def test_what_lies_behind_the_end_goes() -> None:
    assert only_the_picture(made() + chunk(b"tEXt", WORDS), MOST) == (made(), {"behind its end": 1})


@pytest.mark.parametrize(
    "extra",
    [
        chunk(b"sRGB", WORDS),
        chunk(b"gAMA", WORDS),
        chunk(b"cHRM", WORDS * 2),
        chunk(b"pHYs", WORDS[:10]),
        chunk(b"tRNS", WORDS),
        chunk(b"PLTE", WORDS + b"."),  # of a picture that has no use for one
        chunk(b"acTL", WORDS),
        chunk(b"acTL", bytes(4) + WORDS[:4]),
        chunk(b"fcTL", WORDS + b"......"),
        chunk(b"fdAT", WORDS),
        profile(words=b"none"),
        profile(size=100),
        chunk(b"iCCP", WORDS),
        chunk(b"iCCP", b"a\0\0" + WORDS),
        chunk(b"iCCP", profile()[8:-4] + WORDS),
    ],
    ids=lambda c: f"{c[4:8].decode()} {len(c)}",
)
def test_words_in_a_chunk_with_a_good_name_go_too(extra: bytes) -> None:
    assert only_the_picture(made(extra), MOST) == (made(), {extra[4:8].decode(): 1})


def test_a_chunk_said_twice_stays_once_and_one_behind_the_pixels_not_at_all() -> None:
    gamma = [chunk(b"gAMA", bytes([0, 0, 0, n])) for n in range(3)]
    data = made(gamma[0], gamma[1])
    assert only_the_picture(data[:-12] + gamma[2] + END, MOST) == (made(gamma[0]), {"gAMA": 2})


def test_a_colour_profile_loses_the_name_somebody_gave_it() -> None:
    out = clean(made(profile(name=WORDS)))
    assert out == made(profile()) and WORDS not in out


# --- frames ---------------------------------------------------------------------------------------------------------


def frame(n: int, width: int = 5, height: int = 3, x: int = 0, y: int = 0, last: bytes = b"\0\0") -> bytes:
    return chunk(b"fcTL", struct.pack(">IIIIIHH", n, width, height, x, y, 1, 10) + last)


def piece(n: int, width: int = 5, height: int = 3, more: bytes = b"") -> bytes:
    return chunk(b"fdAT", n.to_bytes(4, "big") + zlib.compress(rows(width, height)) + more)


def animated(frames: int, before: bytes, *after: bytes) -> bytes:
    play = chunk(b"acTL", struct.pack(">II", frames, 0))
    return made(play, before)[:-12] + b"".join(after) + END


def test_an_animated_picture_keeps_its_frames() -> None:
    packed = zlib.compress(rows(2, 2))
    halves = [chunk(b"fdAT", n.to_bytes(4, "big") + part) for n, part in ((4, packed[:5]), (5, packed[5:]))]
    for data in (
        animated(3, frame(0), frame(1), piece(2), frame(3, 2, 2, 3, 1), *halves),
        animated(1, b"", frame(0), piece(1)),  # the picture is none of its frames
    ):
        assert only_the_picture(data, MOST) == (data, {})


BROKEN_FRAMES: dict[str, bytes] = {
    "a frame less than it says": animated(2, frame(0)),
    "a frame more": animated(1, frame(0), frame(1), piece(2)),
    "out of order": animated(2, frame(0), frame(2), piece(1)),
    "a number twice": animated(2, frame(0), frame(1), piece(1)),
    "a frame with no pixels": animated(2, frame(0), frame(1)),
    "pixels of no frame": animated(1, frame(0), piece(1)),
    "a frame wider than the picture": animated(2, frame(0), frame(1, 5, 3, 1, 0), piece(2)),
    "a first frame that is not the picture": animated(1, frame(0, 2, 2)),
    "words behind a frame's pixels": animated(2, frame(0), frame(1), piece(2, more=WORDS)),
    "words in a frame's head": animated(1, frame(0, last=WORDS)),
    "a way to draw there is none": animated(1, frame(0, last=b"\3\0")),
}


@pytest.mark.parametrize("name", BROKEN_FRAMES)
def test_frames_that_are_not_right_are_no_picture(name: str) -> None:
    with pytest.raises(NoPicture):
        clean(BROKEN_FRAMES[name])


# --- what is no whole picture ---------------------------------------------------------------------------------------


def with_pixels(*after_head: bytes, **how: Any) -> bytes:
    return SIGNATURE + head(5, 3, **how) + b"".join(after_head) + END


WHOLE = rows(5, 3)
BROKEN: dict[str, tuple[Callable[[], bytes], str]] = {
    "nothing": (lambda: SIGNATURE, "cut short"),
    "no head": (lambda: SIGNATURE + pixels(WHOLE) + END, "first chunk"),
    "words before the head": (lambda: SIGNATURE + chunk(b"tEXt", WORDS) + made()[8:], "first chunk"),
    "two heads": (lambda: with_pixels(head(5, 3), pixels(WHOLE)), "head is broken"),
    "a head too long": (lambda: SIGNATURE + chunk(b"IHDR", bytes(13) + WORDS) + END, "head is broken"),
    "no width": (lambda: made(width=0), "head is broken"),
    "a kind there is none": (lambda: SIGNATURE + chunk(b"IHDR", bytes([0, 0, 0, 1] * 2 + [8, 5, 0, 0, 0])), "head"),
    "bits a kind has not": (lambda: made(kind=2, bits=4), "head is broken"),
    "no end": (lambda: made()[:-12], "cut short"),
    "cut in its pixels": (lambda: made()[:-20], "cut short"),
    "no pixels": (lambda: with_pixels(), "cut short"),
    "a row less": (lambda: with_pixels(pixels(rows(5, 2))), "cut short"),
    "pixels packed half": (lambda: with_pixels(chunk(b"IDAT", zlib.compress(WHOLE)[:-5])), "cut short"),
    "a row more": (lambda: with_pixels(pixels(rows(5, 4))), "behind its pixels"),
    "words unpacked with them": (lambda: with_pixels(pixels(WHOLE + WORDS)), "behind its pixels"),
    "words behind them": (lambda: with_pixels(chunk(b"IDAT", zlib.compress(WHOLE) + WORDS)), "behind its pixels"),
    "words in a chunk of theirs": (lambda: with_pixels(pixels(WHOLE), chunk(b"IDAT", WORDS)), "behind its pixels"),
    "no packed pixels": (lambda: with_pixels(chunk(b"IDAT", WORDS)), "pixels are damaged"),
    "a row begun as none is": (lambda: with_pixels(pixels(WHOLE[:16] + b"\5" + WHOLE[17:])), "pixels are damaged"),
    "another sum": (lambda: with_pixels(chunk(b"IDAT", zlib.compress(WHOLE), crc=1)), "IDAT chunk is damaged"),
    "no palette": (lambda: made(kind=3), "no palette"),
    "a palette of four values": (lambda: made(chunk(b"PLTE", bytes(4)), kind=3), "palette is broken"),
    "a palette too long": (lambda: made(chunk(b"PLTE", bytes(9)), kind=3, bits=1), "palette is broken"),
    "a size nobody reads": (lambda: SIGNATURE + head(2**31 - 1, 2**31 - 1) + pixels(WHOLE) + END, "more than"),
}


@pytest.mark.parametrize("name", BROKEN)
def test_what_is_no_whole_picture_is_refused_and_says_why(name: str) -> None:
    make, why = BROKEN[name]
    with pytest.raises(NoPicture, match=why):
        clean(make())


def test_pixels_that_unpack_to_far_more_than_the_picture_are_refused_soon() -> None:
    packer = zlib.compressobj(9)
    bomb = b"".join(packer.compress(bytes(1 << 20)) for _ in range(2000)) + packer.flush()
    began = time.process_time()
    with pytest.raises(NoPicture, match="behind its pixels"):
        clean(with_pixels(chunk(b"IDAT", bomb)))
    assert time.process_time() - began < 1


def test_pixels_past_the_bound_are_refused_before_they_are_unpacked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_png, "MOST_PIXELS", len(WHOLE))
    assert clean(made()) == made()
    with pytest.raises(NoPicture, match="more than 48 bytes"):
        clean(made(height=4))
    with pytest.raises(NoPicture, match="more than 48 bytes"):  # its frames count with it
        clean(animated(2, frame(0), frame(1), piece(2)))


def test_a_picture_in_many_pieces() -> None:
    width, height = 300, 400
    data = SIGNATURE + head(width, height) + pixels(rows(width, height), 200) + END
    assert clean(data) == data
    assert b"".join(held for what, held in chunks(data) if what == b"IDAT") == zlib.compress(rows(width, height))
