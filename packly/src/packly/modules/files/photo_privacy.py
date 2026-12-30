"""A photo as another organization may see it: the picture, not its story.

Phones write the place, the time and the device into a photo (EXIF, XMP,
IPTC, comments, extra embedded pictures). A factory's address is never shown
to buyers, so its photos are served without them. Only the metadata is
removed: the pixels are not decoded or compressed again. A JPEG keeps its
colour profile and its orientation, or it would be shown on its side.

A file that cannot be read to its end is refused, never served as it is.
"""

import re
import struct

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# The picture itself, its colours and its animation. Not eXIf, tEXt, iTXt,
# zTXt, tIME or anything unknown.
PNG_KEPT = frozenset(
    b"IHDR PLTE IDAT IEND tRNS gAMA cHRM sRGB iCCP cICP sBIT bKGD pHYs"
    b" acTL fcTL fdAT".split()
)
# In compressed data FF is followed by 00, or it is a marker; D0-D7 (restart)
# belong to the data.
_MARKER_IN_DATA = re.compile(rb"\xff+([^\x00\xd0-\xd7\xff])", re.DOTALL)
_SOS, _EOI, _APP1, _APP2, _COM = 0xDA, 0xD9, 0xE1, 0xE2, 0xFE
_KEPT_APPS = frozenset({0xE0, 0xEE})  # JFIF, Adobe (the colour transform)


class UnreadablePhoto(ValueError):
    pass


def strip(content_type: str, data: bytes) -> bytes:
    """``data`` without its metadata; ``UnreadablePhoto`` if it is broken."""
    if content_type == "image/jpeg":
        return _strip_jpeg(data)
    if content_type == "image/png":
        return _strip_png(data)
    raise UnreadablePhoto(content_type)


def _strip_png(data: bytes) -> bytes:
    if not data.startswith(PNG_SIGNATURE):
        raise UnreadablePhoto("png signature")
    out = [PNG_SIGNATURE]
    at = len(PNG_SIGNATURE)
    while at + 12 <= len(data):
        length = int.from_bytes(data[at : at + 4], "big")
        kind = data[at + 4 : at + 8]
        end = at + 12 + length
        if end > len(data) or not kind.isalpha():
            break
        if kind in PNG_KEPT:
            out.append(data[at:end])
        if kind == b"IEND":
            return b"".join(out)  # whatever follows the picture is left out
        at = end
    raise UnreadablePhoto("png chunks")


def _strip_jpeg(data: bytes) -> bytes:
    if not data.startswith(b"\xff\xd8"):
        raise UnreadablePhoto("jpeg signature")
    out = [b"\xff\xd8"]
    at = 2
    while at + 2 <= len(data):
        if data[at] != 0xFF:
            break
        marker = data[at + 1]
        if marker == 0xFF:  # a fill byte
            at += 1
            continue
        if marker == _EOI:
            # Phones append more pictures, each with its own EXIF.
            return b"".join([*out, b"\xff\xd9"])
        length = int.from_bytes(data[at + 2 : at + 4], "big")
        end = at + 2 + length
        if length < 2 or end > len(data):
            break
        segment = data[at:end]
        if marker == _APP1:
            if orientation := _orientation(segment[4:]):
                out.append(_orientation_segment(orientation))
        elif marker == _APP2:
            if segment[4:].startswith(b"ICC_PROFILE\x00"):
                out.append(segment)
        elif marker != _COM and (not 0xE0 <= marker <= 0xEF or marker in _KEPT_APPS):
            out.append(segment)
        at = end
        if marker == _SOS:
            found = _MARKER_IN_DATA.search(data, at)
            if found is None:
                break
            out.append(data[at : found.start()])
            at = found.start()
    raise UnreadablePhoto("jpeg segments")


def _orientation(exif: bytes) -> int | None:
    """The orientation tag of an EXIF block, when it turns the picture."""
    if not exif.startswith(b"Exif\x00\x00"):
        return None
    tiff = exif[6:]
    order = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    if order is None:
        return None
    try:
        (ifd,) = struct.unpack_from(order + "I", tiff, 4)
        (count,) = struct.unpack_from(order + "H", tiff, ifd)
        for i in range(count):
            tag, kind, _, value = struct.unpack_from(
                order + "HHIH", tiff, ifd + 2 + 12 * i
            )
            if tag == 0x0112:
                return value if kind == 3 and 2 <= value <= 8 else None
    except struct.error:
        pass
    return None


def _orientation_segment(value: int) -> bytes:
    """An EXIF block with the orientation and nothing else."""
    tiff = b"MM\x00\x2a" + struct.pack(">IHHHIHHI", 8, 1, 0x0112, 3, 1, value, 0, 0)
    body = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
