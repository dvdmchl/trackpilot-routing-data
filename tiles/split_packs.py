"""Cuts the pack of a region out of the joint Valhalla tile extract of all regions (trackpilot-android #287, ADR-0022).

A pack is a tile extract of its own with every tile that the outline of the region touches. A tile at a border is in the
packs of both countries, byte for byte the same, so packs of one joint graph can be used together. Never mix packs of
different builds: a road that leaves a tile names its continuation by a number that is another road in another build.

    python split_packs.py joint.tar region.poly... pack.tar

With several outlines, those of the provinces of a part of a country, the pack has the tiles of all.
"""

import argparse
import io
import os
import re
import struct
import sys
import tarfile

# Valhalla's hierarchy: the size of the tiles of each level in degrees, numbered row by row from the south-west.
TILE_DEGREES = {0: 4.0, 1: 1.0, 2: 0.25}
LOCAL_LEVEL = 2
TILE_NAME = re.compile(r"([012])/((?:\d{3}/)*\d{3})\.gph")
# An entry of index.bin, by which Valhalla finds the tiles without reading the whole archive: offset, tile id, size.
INDEX_ENTRY = struct.Struct("<QLL")
BLOCK = 512


def read_outline(text):
    """The rings of an Osmosis .poly file as lists of (longitude, latitude). Holes are left out: they only add tiles."""
    rings, ring, hole = [], None, False
    for line in text.splitlines()[1:]:
        fields = line.split()
        if not fields:
            continue
        if fields[0] == "END":
            if ring is None:
                break
            if not hole:
                rings.append(ring)
            ring = None
        elif ring is None:
            ring, hole = [], fields[0].startswith("!")
        else:
            ring.append((float(fields[0]), float(fields[1])))
    if not rings or any(len(points) < 3 for points in rings):
        raise ValueError("The outline has no area")
    return rings


def tile_of(name):
    """(level, number) of a tile by its name in the extract, None for another file."""
    match = TILE_NAME.fullmatch(name)
    return (int(match[1]), int(match[2].replace("/", ""))) if match else None


def box_of(level, number):
    """(west, south, east, north) of a tile."""
    size = TILE_DEGREES[level]
    row, column = divmod(number, int(360 / size))
    west, south = column * size - 180, row * size - 90
    return west, south, west + size, south + size


def contains(ring, x, y):
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def crosses(start, end, box):
    """Whether the line from start to end has a point in the box (Liang and Barsky)."""
    west, south, east, north = box
    dx, dy = end[0] - start[0], end[1] - start[1]
    first, last = 0.0, 1.0
    for step, room in ((-dx, start[0] - west), (dx, east - start[0]), (-dy, start[1] - south), (dy, north - start[1])):
        if step == 0:
            if room < 0:
                return False
        elif step < 0:
            first = max(first, room / step)
        else:
            last = min(last, room / step)
    return first <= last


def touches(rings, box):
    """Whether the area of the rings and the box have a point in common."""
    return any(contains(ring, box[0], box[1]) or any(crosses(a, b, box) for a, b in zip(ring, ring[1:] + ring[:1]))
               for ring in rings)


def split(joint, rings, target):
    """Writes the pack of the outline; returns its number of tiles."""
    with tarfile.open(joint) as archive:
        tiles = [(tile_of(member.name), member) for member in archive if tile_of(member.name)]
    picked = [(tile, member) for tile, member in tiles if touches(rings, box_of(*tile))]
    if not any(level == LOCAL_LEVEL for (level, _), _ in picked):
        raise ValueError("The joint graph has no roads inside the outline")
    # As valhalla_build_extract does: by the id, the level in its lowest 3 bits.
    picked = sorted((level | number << 3, member) for (level, number), member in picked)
    blocks = lambda size: (size + BLOCK - 1) // BLOCK * BLOCK
    index, offset = b"", BLOCK + blocks(INDEX_ENTRY.size * len(picked))
    for tile_id, member in picked:
        index += INDEX_ENTRY.pack(offset + BLOCK, tile_id, member.size)
        offset += BLOCK + blocks(member.size)
    with open(joint, "rb") as source, tarfile.open(target, "w", format=tarfile.USTAR_FORMAT) as pack:
        info = tarfile.TarInfo("index.bin")
        info.size = len(index)
        pack.addfile(info, io.BytesIO(index))
        for _, member in picked:
            source.seek(member.offset_data)
            info = tarfile.TarInfo(member.name)
            info.size = member.size
            pack.addfile(info, source)
    return len(picked)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("joint")
    parser.add_argument("outlines", nargs="+")
    parser.add_argument("target")
    arguments = parser.parse_args()
    rings = []
    for outline in arguments.outlines:
        with open(outline, encoding="utf-8") as file:
            rings += read_outline(file.read())
    try:
        count = split(arguments.joint, rings, arguments.target)
    except ValueError as error:
        sys.exit(f"::error::{arguments.target}: {error}")
    print(f"{arguments.target}: {count} tiles, {os.path.getsize(arguments.target)} bytes")


if __name__ == "__main__":
    main()
