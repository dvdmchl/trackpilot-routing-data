"""Writes and reads a search pack, the file with the addresses and local names of a region (trackpilot-android #278,
ADR-0020). The format is described in trackpilot-android, docs/architecture/search-pack-format.md; both follow it.
"""
import dataclasses
import gzip
import json
import math
import os
import re
import struct

MAGIC = b"TPSEARCH"
FORMAT = "trackpilot-search-pack"
FORMAT_VERSION = 1
SOURCE = "https://github.com/dvdmchl/trackpilot-routing-data"
REGION = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")

COLUMNS = ("kind", "name", "parent", "lat", "lon", "rank", "postcode", "numbers", "count")
# Written only when a place has one: everyday places do, addresses do not.
MORE_COLUMNS = ("type", "brand")
KINDS = ("region", "district", "municipality", "part", "street", "locality", "field", "forest", "hill", "valley", "terrain",
         "water", "nature", "area", "transport", "stay", "shop", "fuel", "food", "health", "service", "office", "other")

SECOND, SUFFIX, REGISTRATION, NO_POSITION, RAW = 1, 2, 4, 8, 16
FLAG_BITS = 5


@dataclasses.dataclass(frozen=True, slots=True)  # a country has millions of them
class HouseNumber:
    """`main`, `main/second` or either with a letter; `raw` is the label of a number of any other form."""
    main: int = 0
    second: int = 0
    suffix: str = ""
    registration: bool = False  # Czech "č.ev.", a number of its own series beside the ordinary ones
    position: tuple = None  # (lat, lon) in 1e-5 degree
    raw: str = ""


@dataclasses.dataclass
class Place:
    kind: str
    name: str
    parent: int = None  # index of an earlier place
    position: tuple = None  # (lat, lon) in 1e-5 degree
    rank: int = 0  # importance, 0 to 255
    postcode: str = None
    numbers: list = dataclasses.field(default_factory=list)
    type: str = ""  # what an everyday place is, by the value of its OpenStreetMap tag: "supermarket"
    brand: str = ""  # the chain, when the name does not say it already


def house_number(text, registration=False, position=None):
    """The number written as `12`, `12a`, `123/4` or `123/4a`; any other text is kept as it is."""
    text = text.strip()
    found = re.fullmatch(r"(\d{1,8})(?:/(\d{1,8}))?\s?([A-Za-z]?)", text)
    if not found or int(found[1]) == 0 or found[2] and int(found[2]) == 0:
        return HouseNumber(registration=registration, position=position, raw=text)
    return HouseNumber(int(found[1]), int(found[2] or 0), found[3], registration, position)


def importance(addresses):
    """The rank of a settlement or street with so many addresses."""
    return min(255, round(10 * math.log2(addresses + 1)))


def metres(a, b):
    """The distance of two positions in 1e-5 degree."""
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0] / 1e5))) * 1.112


def _varint(out, value):
    while value > 127:
        out.append(value & 127 | 128)
        value >>= 7
    out.append(value)


def _zigzag(out, value):
    _varint(out, value * 2 if value >= 0 else -value * 2 - 1)


def _pack_numbers(out, numbers, position):
    """Appends one block. The first position is relative to the place, each other one to the number before."""
    last = 0
    lat, lon = position
    for n in sorted(numbers, key=lambda n: (n.main, n.registration, n.second, n.suffix, n.raw, n.position or (0, 0))):
        flags = (SECOND if n.second else 0) | (SUFFIX if n.suffix else 0) | (REGISTRATION if n.registration else 0) \
            | (0 if n.position else NO_POSITION) | (RAW if n.raw else 0)
        _varint(out, (n.main - last) << FLAG_BITS | flags)
        last = n.main
        if n.second:
            _varint(out, n.second)
        if n.suffix:
            out.append(ord(n.suffix))
        if n.raw:
            text = n.raw.encode("utf-8")
            _varint(out, len(text))
            out += text
        if n.position:
            _zigzag(out, n.position[0] - lat)
            _zigzag(out, n.position[1] - lon)
            lat, lon = n.position


def _check(places):
    for i, place in enumerate(places):
        if place.kind not in KINDS:
            raise ValueError(f"Unknown kind {place.kind!r} of {place.name!r}")
        if not place.name or place.name != " ".join(place.name.split()):
            raise ValueError(f"Bad name {place.name!r}")
        if any(text != " ".join(text.split()) for text in (place.type, place.brand)):
            raise ValueError(f"Bad type or brand of {place.name!r}")
        if place.parent is not None and not 0 <= place.parent < i:
            raise ValueError(f"The parent of {place.name!r} is not an earlier place")
        if not 0 <= place.rank <= 255:
            raise ValueError(f"Bad rank {place.rank} of {place.name!r}")
        if place.numbers and not place.position:
            raise ValueError(f"{place.name!r} has numbers but no position")


def write(output, header, places):
    """Writes the pack. `header`: region, country, language, licence, licence_url, attribution, attribution_url, changes and
    sources, a list of {name, url, data_date}. The same input always gives the same file."""
    if not REGION.fullmatch(header["region"]):
        raise ValueError(f"Invalid region id {header['region']!r}")
    _check(places)
    numbers = bytearray()
    more = MORE_COLUMNS if any(place.type or place.brand for place in places) else ()
    lines = ["\t".join(COLUMNS + more)]
    for place in places:
        offset = len(numbers) if place.numbers else ""
        if place.numbers:
            _pack_numbers(numbers, place.numbers, place.position)
        cells = (place.kind, place.name, place.parent, *(place.position or (None, None)), place.rank, place.postcode, offset,
                 len(place.numbers) or "", *(getattr(place, column) for column in more))
        lines.append("\t".join("" if cell is None else str(cell) for cell in cells))
    text = gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), 9, mtime=0)
    head = json.dumps({
        "format": FORMAT, "version": FORMAT_VERSION, **header, "source": SOURCE, "places": len(places),
        "house_numbers": sum(len(place.numbers) for place in places),
        "sections": [{"name": "places", "offset": 0, "length": len(text)},
                     {"name": "numbers", "offset": len(text), "length": len(numbers)}],
    }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    temp = output + ".tmp"
    with open(temp, "wb") as out:
        out.write(MAGIC + struct.pack("<I", len(head)) + head + text + numbers)
    os.replace(temp, output)


def read_header(path):
    """(header, position of the first section)"""
    with open(path, "rb") as pack:
        if pack.read(8) != MAGIC:
            raise ValueError("not a search pack")
        length, = struct.unpack("<I", pack.read(4))
        header = json.loads(pack.read(length))
    if header["format"] != FORMAT or header["version"] != FORMAT_VERSION:
        raise ValueError(f"unknown format {header['format']} {header['version']}")
    return header, 12 + length


def read(path):
    """(header, places), everything unpacked: what the build checks itself with."""
    header, start = read_header(path)
    with open(path, "rb") as pack:
        data = pack.read()
    sections = {s["name"]: data[start + s["offset"]:start + s["offset"] + s["length"]] for s in header["sections"]}
    lines = gzip.decompress(sections["places"]).decode("utf-8").split("\n")
    if lines.pop():
        raise ValueError("the last line does not end")
    columns, block = lines[0].split("\t"), sections["numbers"]
    places, at = [], 0

    def varint():
        nonlocal at
        value = shift = 0
        while True:
            byte = block[at]
            at += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7

    def zigzag():
        value = varint()
        return value >> 1 if value % 2 == 0 else -(value >> 1) - 1

    for line in lines[1:]:
        row = dict(zip(columns, line.split("\t"), strict=True))
        position = (int(row["lat"]), int(row["lon"])) if row["lat"] else None
        place = Place(row["kind"], row["name"], int(row["parent"]) if row["parent"] else None, position, int(row["rank"]),
                      row["postcode"] or None, type=row.get("type", ""), brand=row.get("brand", ""))
        if row["numbers"]:
            if at != int(row["numbers"]):
                raise ValueError(f"the numbers of {place.name!r} do not follow the ones before")
            main, last = 0, position
            for _ in range(int(row["count"])):
                first = varint()
                flags = first & (1 << FLAG_BITS) - 1
                main += first >> FLAG_BITS
                second = varint() if flags & SECOND else 0
                suffix = raw = ""
                if flags & SUFFIX:
                    suffix = chr(block[at])
                    at += 1
                if flags & RAW:
                    length = varint()
                    raw = block[at:at + length].decode("utf-8")
                    at += length
                where = None
                if not flags & NO_POSITION:
                    where = last = (last[0] + zigzag(), last[1] + zigzag())
                place.numbers.append(HouseNumber(main, second, suffix, bool(flags & REGISTRATION), where, raw))
        places.append(place)
    if at != len(block):
        raise ValueError("house numbers left over")
    if len(places) != header["places"] or sum(len(p.numbers) for p in places) != header["house_numbers"]:
        raise ValueError("the counts of the header are wrong")
    return header, places
