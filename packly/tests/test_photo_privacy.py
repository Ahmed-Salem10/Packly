"""Photos for another organization carry no place, time or device."""

import struct
import zlib

import pytest

from packly.modules.files.photo_privacy import UnreadablePhoto, strip

SECRET = b"30.0444N 31.2357E Cairo"


def seg(marker: int, body: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(body) + 2) + body


def exif(order: str, orientation: int) -> bytes:
    head = b"II\x2a\x00" if order == "<" else b"MM\x00\x2a"
    tiff = head + struct.pack(
        order + "IHHHIHHHHII",
        *(8, 2, 0x0112, 3, 1, orientation, 0, 0x8825, 4, 1, 38),
    )
    return b"Exif\x00\x00" + tiff + b"\x00" * 4 + SECRET


JFIF = seg(0xE0, b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00")
ICC = seg(0xE2, b"ICC_PROFILE\x00\x01\x01profile")
ADOBE = seg(0xEE, b"Adobe\x00d\x00\x00\x00\x00\x01")
TABLES = seg(0xDB, b"\x00" * 65) + seg(0xC2, b"\x08\x00\x01\x00\x01\x01\x01\x11\x00")
# Two scans (progressive), with an escaped FF, restart markers and a table.
SCANS = (
    seg(0xDA, b"\x01\x01\x00\x00\x00\x00")
    + b"\x12\xff\x00\x34\xff\xd0\x56"
    + seg(0xC4, b"\x01" * 20)
    + seg(0xDA, b"\x01\x01\x00\x01\x3f\x00")
    + b"\x78\xff\xd7\x9a"
)
PICTURE = TABLES + SCANS + b"\xff\xd9"


def jpeg(order: str = "<", orientation: int = 1, tail: bytes = b"") -> bytes:
    return (
        b"\xff\xd8"
        + JFIF
        + seg(0xE1, exif(order, orientation))
        + seg(0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + SECRET)
        + ICC
        + seg(0xE2, b"MPF\x00" + SECRET)
        + seg(0xED, b"Photoshop 3.0\x00" + SECRET)
        + ADOBE
        + seg(0xFE, SECRET)
        + PICTURE
        + tail
    )


def test_a_jpeg_keeps_the_picture_and_its_colours_only():
    # Phones append whole pictures, with their own EXIF, after the first one.
    out = strip("image/jpeg", jpeg(tail=jpeg()))
    assert out == b"\xff\xd8" + JFIF + ICC + ADOBE + PICTURE
    assert strip("image/jpeg", out) == out


@pytest.mark.parametrize("order", ["<", ">"])
def test_a_turned_jpeg_stays_turned(order):
    out = strip("image/jpeg", jpeg(order, 6))
    assert SECRET not in out and b"MPF" not in out
    (at,) = [i for i in range(len(out)) if out.startswith(b"Exif\x00\x00", i)]
    assert out[at + 6 : at + 32] == b"MM\x00\x2a" + struct.pack(
        ">IHHHIHHI", 8, 1, 0x0112, 3, 1, 6, 0, 0
    )
    assert strip("image/jpeg", out) == out


def chunk(kind: bytes, body: bytes) -> bytes:
    crc = struct.pack(">I", zlib.crc32(kind + body))
    return struct.pack(">I", len(body)) + kind + body + crc


def test_a_png_keeps_the_picture_only():
    sign = b"\x89PNG\r\n\x1a\n"
    head = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
    data = chunk(b"IDAT", zlib.compress(b"\x00\x00"))
    end = chunk(b"IEND", b"")
    hidden = b"".join(
        chunk(k, SECRET) for k in (b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"prVt")
    )
    whole = sign + head + hidden + data + end + SECRET
    assert strip("image/png", whole) == sign + head + data + end


@pytest.mark.parametrize(
    ("content_type", "data"),
    [
        ("image/jpeg", b""),
        ("image/jpeg", b"\xff\xd8\xff"),
        ("image/jpeg", jpeg()[:60]),
        ("image/jpeg", jpeg()[:-2]),  # cut before the end of the picture
        ("image/jpeg", b"\xff\xd8" + JFIF + b"loose" + PICTURE),
        ("image/png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64),
        ("image/png", b"\x89PNG\r\n\x1a\n" + chunk(b"tEXt", SECRET)),
        ("image/png", jpeg()),
        ("application/pdf", b"%PDF-1.7"),
    ],
)
def test_a_broken_file_is_refused_not_served(content_type, data):
    with pytest.raises(UnreadablePhoto):
        strip(content_type, data)


@pytest.mark.parametrize("cut", range(0, 60, 3))
def test_a_broken_exif_block_never_fails_the_photo(cut):
    whole = exif("<", 6)[:cut]
    out = strip("image/jpeg", b"\xff\xd8" + seg(0xE1, whole) + PICTURE)
    assert SECRET not in out and out.endswith(PICTURE)
