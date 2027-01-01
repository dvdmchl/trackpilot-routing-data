"""The everyday places of a region from OpenStreetMap: shops, fuel, food, accommodation, health, services and offices
(trackpilot-android #285), and the local names of a country that has no better source for them (#258, osm_names.py). They are
under the ODbL, so they are a search pack of their own (ADR-0020). What lies beyond the border is left out.

    python osm_places.py --region cz --extract czech-republic.osm.pbf --output search.tps [--groups fuel shop ...]

Needs osmium (pip install osmium==4.4.0), which the pack of the addresses does not.
"""
import argparse
import collections
import json
import os
import sys
import tempfile

import border
import osm_names
import search_pack
from search_pack import Place, metres

# The groups that a build can take or leave, by the kinds of the pack.
GROUPS = ("fuel", "stay", "food", "health", "shop", "service", "office")

# The first key that says something decides: a filling station with a shop is a filling station,
# and a hotel with a restaurant a hotel.
KEYS = ("tourism", "amenity", "shop", "healthcare", "craft", "office")

# The kinds of the values of each key; the value itself becomes the type of the place.
_AMENITY = {
    "fuel": ("fuel", "charging_station"),
    "food": ("restaurant", "pub", "cafe", "fast_food", "bar", "biergarten", "ice_cream", "food_court"),
    "health": ("pharmacy", "doctors", "dentist", "clinic", "hospital", "veterinary"),
    "service": ("car_wash", "car_rental", "vehicle_inspection", "bicycle_rental", "boat_rental", "motorcycle_rental",
                "driving_school"),
    "office": ("post_office", "bank", "atm", "bureau_de_change", "townhall", "police", "courthouse", "library"),
}
_TOURISM = {"stay": ("hotel", "guest_house", "hostel", "motel", "apartment", "chalet", "camp_site", "caravan_site",
                     "alpine_hut", "wilderness_hut")}
# Shops where something is done rather than sold; every other one is a shop.
_SHOP = {"service": ("car_repair", "motorcycle_repair", "tyres", "hairdresser", "beauty", "massage", "tattoo", "laundry",
                     "dry_cleaning", "locksmith", "travel_agency", "copyshop", "storage_rental", "pawnbroker", "bookmaker",
                     "rental", "tool_hire", "repair", "funeral_directors", "ticket", "optician", "pet_grooming",
                     "shoe_repair", "tailor")}


def _by_value(kinds):
    return {value: kind for kind, values in kinds.items() for value in values}


_KIND_OF = {"amenity": _by_value(_AMENITY), "tourism": _by_value(_TOURISM), "shop": _by_value(_SHOP)}
_KIND_OF_REST = {"shop": "shop", "healthcare": "health", "craft": "service", "office": "office"}
# Not there, or not said what it is.
_NOTHING = {"no", "vacant", "yes", "disused", "abandoned", "construction"}
_CLOSED = {"private", "no"}
_IN_A_SHOP = {"atm", "bureau_de_change", "post_office"}
# healthcare=* repeats most amenities under other names.
_SAME_TYPE = {"doctor": "doctors"}
# Their operator is what people call them by; a restaurant's operator is a company nobody knows.
_CALLED_BY_OPERATOR = {"fuel", "charging_station", "bank", "atm", "post_office", "supermarket", "convenience"}
# Useful also when nothing says what they are called: any of them will do.
_USEFUL_WITHOUT_NAME = {
    "cs": {"fuel": "Čerpací stanice", "charging_station": "Nabíjecí stanice", "pharmacy": "Lékárna", "post_office": "Pošta",
           "hospital": "Nemocnice", "atm": "Bankomat"},
    "sk": {"fuel": "Čerpacia stanica", "charging_station": "Nabíjacia stanica", "pharmacy": "Lekáreň", "post_office": "Pošta",
           "hospital": "Nemocnica", "atm": "Bankomat"},
    "de": {"fuel": "Tankstelle", "charging_station": "Ladestation", "pharmacy": "Apotheke", "post_office": "Post",
           "hospital": "Krankenhaus", "atm": "Bankomat"},
    "pl": {"fuel": "Stacja paliw", "charging_station": "Stacja ładowania", "pharmacy": "Apteka", "post_office": "Poczta",
           "hospital": "Szpital", "atm": "Bankomat"},
}
# One place mapped twice, as a point and as its building, or a charging station for each car: about 100 m.
_SAME_PLACE = 100

Named = collections.namedtuple("Named", "kind type name brand source position")


def _text(tags, key):
    return " ".join(tags.get(key, "").split())


def classify(tags):
    """(kind, type) of the place, or None if it is none or closed to the public."""
    if tags.get("access") in _CLOSED:
        return None
    # A shop with a cash machine or a post counter is a shop.
    is_shop = _text(tags, "shop") not in _NOTHING | {""}
    for key in KEYS:
        value = _text(tags, key).split(";")[0].strip()
        if not value:
            continue
        kind = _KIND_OF.get(key, {}).get(value)
        if kind and not (is_shop and value in _IN_A_SHOP):
            return kind, value
        if key in _KIND_OF_REST and (value not in _NOTHING or key == "shop" and value == "yes"):
            return _KIND_OF_REST[key], _SAME_TYPE.get(value, value)
    return None


def named(tags, language, position):
    """The place with the best name there is and where that comes from, or None if it is no place or has no name."""
    what = classify(tags)
    if not what:
        return None
    kind, value = what
    brand = _text(tags, "brand")
    operator = _text(tags, "operator") if value in _CALLED_BY_OPERATOR else ""
    known = {"name": _text(tags, "name:" + language) or _text(tags, "name"), "brand": brand, "operator": operator,
             "type": _USEFUL_WITHOUT_NAME.get(language, {}).get(value, "")}
    source = next((source for source, name in known.items() if name), None)
    return source and Named(kind, value, known[source], brand or operator, source, position)


def without_doubles(places):
    """Each place once. Of two with the same type and name near each other the first stays."""
    kept = collections.defaultdict(list)
    result = []
    for place in places:
        same = kept[place.type, place.name.casefold()]
        if not any(metres(place.position, other) < _SAME_PLACE for other in same):
            same.append(place.position)
            result.append(place)
    return result


def _middle(locations):
    valid = [at for at in locations if at.valid()]
    if not valid:
        return None
    lats, lons = [at.lat for at in valid], [at.lon for at in valid]
    return (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2


def read(extract, only=KEYS):
    """
    (tags, position in 1e-5 degree, end points) of every object of the extract with one of the keys `only`, points first. The
    end points are the numbers of the first and the last node of an open line, such as a stream, else none.
    """
    import osmium  # Here, so that the mapping of the tags can be used without it.

    keys = osmium.filter.KeyFilter(*only)
    for item in osmium.FileProcessor(extract).with_locations().with_areas(keys).with_filter(keys):
        ends = ()
        if item.is_node():
            at = _middle([item.location])
        elif item.is_way():
            if item.is_closed():
                at = _middle(node.location for node in item.nodes)
            else:
                # On the line: the middle of the box around a bent valley may be on the hill beside it.
                known = [node.location for node in item.nodes if node.location.valid()]
                at = _middle(known[len(known) // 2:][:1])
                if at:
                    ends = item.nodes[0].ref, item.nodes[-1].ref
        elif item.is_area() and not item.from_way():
            at = _middle(node.location for ring in item.outer_rings() for node in ring)
        else:
            continue  # An area made from a way came as the way.
        if at:
            yield dict(item.tags), (round(at[0] * 1e5), round(at[1] * 1e5)), ends


def select(extract, output, language):
    """
    Writes an extract with only what `border.read` and `read` need: the places, the named objects of osm_names.py, the
    borders and the nodes and ways of them all. To know where the lines are, osmium holds the position of every node of a file in
    memory; for all those of Poland that was more than 10 GB.
    """
    import osmium

    wanted = osmium.filter.KeyFilter(*KEYS, *osm_names.KEYS, "ISO3166-1")
    with osmium.BackReferenceWriter(output, extract, overwrite=True) as writer:
        for item in osmium.FileProcessor(extract).with_filter(wanted):
            tags = item.tags
            if "name" in tags or "name:" + language in tags or "ISO3166-1" in tags or any(key in tags for key in KEYS):
                writer.add(item)


def places(items, language, groups=GROUPS):
    """(places, report) of the items that `read` gives; the kinds of `groups` only."""
    found = [place for tags, position, _ in items if (place := named(tags, language, position)) and place.kind in groups]
    kept = without_doubles(found)
    kept.sort(key=lambda p: (GROUPS.index(p.kind), p.type, p.name, p.position))
    report = {"places": len(kept), "mapped twice": len(found) - len(kept),
              **{f"named by {source}": sum(p.source == source for p in kept) for source in ("name", "brand", "operator", "type")},
              **{kind: sum(p.kind == kind for p in kept) for kind in GROUPS}}
    return [Place(p.kind, p.name, position=p.position, type=p.type, brand=p.brand if p.brand.casefold() not in p.name.casefold() else "")
            for p in kept], report


REGIONS = {"cz": {"country": "CZ", "language": "cs"}, "sk": {"country": "SK", "language": "sk"},
           "at": {"country": "AT", "language": "de"}, "pl": {"country": "PL", "language": "pl"}}
# The regions whose local names come from here; Czechia has them from the Geonames.
WITH_LOCAL_NAMES = {"sk", "at", "pl"}
HEADER = {
    "licence": "ODbL 1.0", "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/",
    "attribution": "© OpenStreetMap contributors", "attribution_url": "https://www.openstreetmap.org/copyright",
    "changes": "Selected and simplified by TrackPilot.",
}
# What a complete extract has at least; those of December 2026 have 109 941, 64 370, 164 420 and 356 548 everyday places,
# and those of Slovakia, Austria and Poland 129 978, 105 911 and 132 179 local names.
EXPECTED = {
    "cz": {"fuel": 5_000, "stay": 7_000, "food": 20_000, "health": 4_500, "shop": 26_000, "service": 7_500, "office": 16_000},
    "sk": {"fuel": 1_700, "stay": 3_800, "food": 10_500, "health": 3_300, "shop": 17_000, "service": 6_300, "office": 9_500,
           "local names": 110_000},
    "at": {"fuel": 7_300, "stay": 18_000, "food": 27_000, "health": 12_500, "shop": 36_500, "service": 18_000, "office": 20_000,
           "local names": 90_000},
    "pl": {"fuel": 9_800, "stay": 16_000, "food": 39_000, "health": 27_500, "shop": 120_000, "service": 42_500, "office": 58_500,
           "local names": 115_000},
}


def data_date(extract):
    """The day of the data in the extract."""
    import osmium

    reader = osmium.io.Reader(extract, osmium.osm.osm_entity_bits.NOTHING)
    try:
        value = reader.header().get("osmosis_replication_timestamp")
    finally:
        reader.close()
    if not value:
        raise ValueError("The extract does not say how old its data is")
    return value[:10]


def build(region, extract, output, groups=GROUPS, check_size=True):
    """Writes the pack and returns the report; writes nothing when the extract has too little."""
    about = REGIONS[region]
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(output))) as folder:
        small = os.path.join(folder, "selected.osm.pbf")
        select(extract, small, about["language"])
        inside = border.read(small, about["country"])

        def items(keys):
            return (item for item in read(small, keys) if item[1] in inside)

        found, report = places(items(KEYS), about["language"], groups)
        if region in WITH_LOCAL_NAMES:
            names, more = osm_names.places(items(osm_names.KEYS), about["language"])
            found += names
            report.update(more)
    few = {kind: report[kind] for kind, least in EXPECTED[region].items()
           if check_size and kind in {*groups, "local names"} and report[kind] < least}
    if few or not found:
        raise ValueError(f"The extract has too few places: {few}")
    header = {"region": region, **about, **HEADER, "sources": [
        {"name": "OpenStreetMap", "url": "https://www.openstreetmap.org", "data_date": data_date(extract)}]}
    draft = output + ".draft"
    try:
        search_pack.write(draft, header, found)
        if search_pack.read(draft)[1] != found:
            raise ValueError("The pack does not hold the places it was made of")
        report["data date"] = header["sources"][0]["data_date"]
        os.replace(draft, output)
    finally:
        if os.path.exists(draft):
            os.remove(draft)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", required=True, choices=sorted(REGIONS))
    parser.add_argument("--extract", required=True, help="the region's OpenStreetMap extract (.osm.pbf)")
    parser.add_argument("--output", required=True, help="the pack to write (search.tps)")
    parser.add_argument("--groups", nargs="+", choices=GROUPS, default=GROUPS, help="only these kinds of places")
    parser.add_argument("--report", help="JSON file for the counts")
    args = parser.parse_args(argv)
    report = build(args.region, args.extract, args.output, args.groups)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as out:
            json.dump(report, out, ensure_ascii=False, indent=1)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"Wrote {args.output} ({os.path.getsize(args.output)} bytes)")


if __name__ == "__main__":
    sys.exit(main())
