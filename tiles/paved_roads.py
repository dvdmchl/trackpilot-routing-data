"""Keeps Valhalla from taking asphalt roads for unpaved ones (trackpilot-android #265).

Valhalla sets the surface of a way from its mountain bike difficulty (`mtb:scale`, `mtb:scale:uphill`) even when the
way has a `surface`: an asphalt main road with `mtb:scale=0` becomes a dirt road, and a car that avoids unpaved roads is
led around it. This copies an OpenStreetMap extract without these two tags on roads that are mapped as paved. Paths and
tracks keep them, and so do roads without a paved surface. `mtb:scale:imba` does not touch the surface (Valhalla 3.9.3).

    python paved_roads.py region.osm.pbf cleaned.osm.pbf
"""

import argparse

import osmium

MTB_TAGS = ("mtb:scale", "mtb:scale:uphill")

ROADS = frozenset(
    base + link
    for base in ("motorway", "trunk", "primary", "secondary", "tertiary")
    for link in ("", "_link")
) | {"unclassified", "residential", "living_street", "service"}

PAVED = frozenset(
    {
        "asphalt",
        "bricks",
        "chipseal",
        "cobblestone",
        "concrete",
        "concrete:lanes",
        "concrete:plates",
        "paved",
        "paving_stones",
        "sett",
        "unhewn_cobblestone",
    }
)


def without_mtb_scale(tags):
    """The tags Valhalla should see, or None when they stay as they are."""
    if tags.get("highway") not in ROADS or tags.get("surface") not in PAVED:
        return None
    if not any(tag in tags for tag in MTB_TAGS):
        return None
    return {key: value for key, value in tags.items() if key not in MTB_TAGS}


def clean(source, target):
    """Copies the extract source to target and returns how many roads were changed."""
    changed = 0
    with osmium.SimpleWriter(target, overwrite=True) as writer:
        # Everything but the ways with these tags is copied without a detour through Python.
        ways = (
            osmium.FileProcessor(source)
            .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
            .with_filter(osmium.filter.KeyFilter(*MTB_TAGS))
            .handler_for_filtered(writer)
        )
        for way in ways:
            tags = without_mtb_scale(dict(way.tags))
            if tags is None:
                writer.add(way)
            else:
                writer.add(way.replace(tags=tags))
                changed += 1
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source")
    parser.add_argument("target")
    arguments = parser.parse_args()
    print(f"{clean(arguments.source, arguments.target)} paved roads without their mountain bike difficulty")


if __name__ == "__main__":
    main()
