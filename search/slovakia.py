"""The places of Slovakia: the addresses of the Ministry of the Interior, as Overture Maps publishes them (trackpilot-android
#258). They have no codes: a municipality is known by its name and region. The local names are not here but in the pack of
OpenStreetMap (osm_places.py), which is under another licence.
"""
import collections
import statistics

import overture
from search_pack import Place, house_number, importance

HEADER = {
    "country": "SK", "language": "sk", "licence": "CC0 1.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "attribution": "Ministerstvo vnútra Slovenskej republiky, OpenAddresses, Overture Maps",
    "attribution_url": "https://docs.overturemaps.org/attribution/",
    "changes": "Selected and combined by TrackPilot.",
}
SOURCES = {"overture": ("Overture Maps, addresses", "https://docs.overturemaps.org/guides/addresses/")}
SUFFIX = ".parquet"
# What a complete source has at least; the numbers of December 2026 are 1 704 346, 2 892 and 27 909.
EXPECTED = {"house numbers": 1_600_000, "municipalities": 2_880, "streets": 26_000}
SOUTH, NORTH, WEST, EAST = 47.7, 49.7, 16.8, 22.6

# The source has the parts of these two as municipalities of their own: "Košice-Staré Mesto".
CITIES = ("Bratislava", "Košice")

# Municipalities of one name in one region are told apart by the empty land between them, in km. The parts of one lie at most
# 5.5 km from the next; of the namesakes only the two Jamník near Liptovský Mikuláš are nearer than that and stay one.
APART = 8
# A few addresses in the wrong place are no municipality.
FEWEST = 10
# 1/100 000 degree in km, north and east in the middle of Slovakia, and the side of the squares that are compared.
KM_NORTH, KM_EAST = 0.001112, 0.000735
SQUARE = 1_000


class IncompleteSource(ValueError):
    pass


def download(folder):
    overture.download("SK", (SOUTH, NORTH, WEST, EAST), folder)


def _middle(positions):
    """The median: unlike the mean it stays in the village when a single address is on the other side of the country."""
    lats, lons = zip(*positions)
    return statistics.median_low(lats), statistics.median_low(lons)


def _split(positions):
    """The number of the settlement of each position, from 0 on, where those of one name lie APART."""
    squares = collections.Counter((lat // SQUARE, lon // SQUARE) for lat, lon in positions)

    def far(a, b):
        return ((a[0] - b[0]) * KM_NORTH * SQUARE) ** 2 + ((a[1] - b[1]) * KM_EAST * SQUARE) ** 2

    groups, left = [], set(squares)
    while left:
        group, todo = [], [min(left)]
        left.remove(todo[0])
        while todo:
            square = todo.pop()
            group.append(square)
            near = [other for other in left if far(square, other) < APART ** 2]
            left.difference_update(near)
            todo += near
        groups.append(group)
    groups.sort(key=lambda group: (-sum(squares[s] for s in group), min(group)))
    towns = [group for group in groups if sum(squares[s] for s in group) >= FEWEST] or groups[:1]
    number = {square: min(range(len(towns)), key=lambda t: min(far(square, other) for other in towns[t])) for square in squares}
    return [number[lat // SQUARE, lon // SQUARE] for lat, lon in positions]


def _levels(town, part):
    """(municipality, part), from the municipality and part of the source."""
    for city in CITIES:
        if town.startswith(city + "-"):
            return city, town[len(city) + 1:]
    return town, part or town


def places(path, expected=None):
    """(places in the order of the pack, report). Fails when the source has less than `expected`."""
    towns = collections.defaultdict(list)
    count = 0
    for region, town, part, street, number, postcode, lat, lon in overture.read(path):
        if not region or not town or not number:
            raise IncompleteSource(f"An address has no region, municipality or number: {region}, {town}, {street} {number}")
        if not (SOUTH < lat < NORTH and WEST < lon < EAST):
            raise IncompleteSource(f"{town} {number} is not in Slovakia but at {lat}, {lon}")
        town, part = _levels(town, part)
        position = round(lat * 1e5), round(lon * 1e5)
        towns[region, town].append((part, street, house_number(number, position=position), postcode))
        count += 1

    out = []
    report = {"house numbers": count, "house numbers without a position": 0, "municipalities": 0, "parts": 0, "streets": 0,
              "municipalities told apart": 0}

    def add(kind, name, parent, addresses, own=()):
        """`own` are the addresses directly at the place, of all those in it."""
        postcodes = {address[3] for address in own}
        out.append(Place(kind, name, parent, _middle([a[2].position for a in addresses]), importance(len(addresses)),
                         postcodes.pop() if len(postcodes) == 1 else None, [a[2] for a in own]))
        return len(out) - 1

    regions = collections.defaultdict(list)
    for (region, _), addresses in towns.items():
        regions[region] += addresses
    above = {}
    for region in sorted(regions):
        above[region] = add("region", region + " kraj", None, regions[region])
        out[above[region]].rank = 0
    for (region, name), all_addresses in sorted(towns.items()):
        settlements = collections.defaultdict(list)
        for address, settlement in zip(all_addresses, _split([a[2].position for a in all_addresses])):
            settlements[settlement].append(address)
        report["municipalities"] += len(settlements)
        report["municipalities told apart"] += len(settlements) if len(settlements) > 1 else 0
        for _, addresses in sorted(settlements.items()):
            town = add("municipality", name, above[region], addresses)
            parts = collections.defaultdict(lambda: collections.defaultdict(list))
            for address in addresses:
                parts[address[0]][address[1]].append(address)
            for part, streets in sorted(parts.items()):
                inside = [address for group in streets.values() for address in group]
                index = add("part", part, town, inside, streets.pop("", ()))
                report["parts"] += 1
                if part == name:
                    # A town is where its centre is, not in the middle of all its villages.
                    out[town].position = out[index].position
                for street, group in sorted(streets.items()):
                    add("street", street, index, group, group)
                    report["streets"] += 1
    for what, least in (expected or {}).items():
        if report[what] < least:
            raise IncompleteSource(f"Only {report[what]} {what}, at least {least} expected")
    report["places"] = len(out)
    return out, report
