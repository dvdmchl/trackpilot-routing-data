#!/usr/bin/env python3
"""Writes the area of a region's vector map (trackpilot-android #243, ADR-0015): the region's border plus a margin of
about 30 km, as an Osmosis .poly file that osmium and Planetiler read.

The area changes only with a state border, so the result is kept in regions/ and is not rebuilt with every map:

    osmium getid -r -t czech-republic-latest.osm.pbf r51684 -o border.osm.pbf
    osmium export --geometry-types=polygon border.osm.pbf -o border.geojson
    python3 margin.py border.geojson --admin-level 2 --name cz > regions/cz.poly

Needs shapely.
"""

import argparse
import json
import math
import sys

from shapely.affinity import scale
from shapely.geometry import Polygon, shape
from shapely.ops import unary_union

KM_PER_DEGREE = 111.2


def area_with_margin(border, margin_km, tolerance_km=0.5):
    """[border] in degrees grown by [margin_km]; its holes are filled and its outline simplified outwards."""
    # Around one country a degree of longitude is close enough to its length at the middle latitude (Czechia: +-3 %).
    _, south, _, north = border.bounds
    shrink = math.cos(math.radians((south + north) / 2))
    flat = scale(border, KM_PER_DEGREE * shrink, KM_PER_DEGREE, origin=(0, 0))
    grown = flat.buffer(margin_km + tolerance_km).simplify(tolerance_km)
    parts = getattr(grown, "geoms", [grown])
    filled = unary_union([Polygon(part.exterior) for part in parts])
    return scale(filled, 1 / (KM_PER_DEGREE * shrink), 1 / KM_PER_DEGREE, origin=(0, 0))


def poly_text(name, area):
    lines = [name]
    for number, part in enumerate(getattr(area, "geoms", [area]), 1):
        lines.append(str(number))
        lines += [f"   {x:.4f}   {y:.4f}" for x, y in part.exterior.coords]
        lines.append("END")
    return "\n".join(lines + ["END", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("border", help="GeoJSON with the border as polygons (osmium export)")
    parser.add_argument("--admin-level", required=True, help="admin_level of the border's relation")
    parser.add_argument("--name", required=True, help="the region id")
    parser.add_argument("--margin-km", type=float, default=30)
    arguments = parser.parse_args()
    with open(arguments.border, encoding="utf-8") as file:
        features = json.load(file)["features"]
    borders = [shape(f["geometry"]) for f in features
               if f["properties"].get("admin_level") == arguments.admin_level
               and f["properties"].get("boundary") == "administrative"]
    if not borders:
        sys.exit("No border with that admin_level")
    sys.stdout.write(poly_text(arguments.name, area_with_margin(unary_union(borders), arguments.margin_km)))


if __name__ == "__main__":
    main()
