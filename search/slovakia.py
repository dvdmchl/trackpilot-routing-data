"""The places of Slovakia: the addresses of the Ministry of the Interior, as Overture Maps publishes them (trackpilot-android
#258). They have no codes: a municipality is known by its name and region. The local names are not here but in the pack of
OpenStreetMap (osm_places.py), which is under another licence.
"""
import collections

import overture
import settlements
from search_pack import house_number
from settlements import Address, IncompleteSource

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


def download(folder):
    overture.download("SK", (SOUTH, NORTH, WEST, EAST), folder)


def _levels(town, part):
    """(municipality, part), from the municipality and part of the source."""
    for city in CITIES:
        if town.startswith(city + "-"):
            return city, town[len(city) + 1:]
    return town, part or town


def places(path, expected=None):
    """(places in the order of the pack, report). Fails when the source has less than `expected`."""
    towns = collections.defaultdict(list)
    for region, town, part, street, number, postcode, lat, lon in overture.read(path):
        if not region or not town or not number:
            raise IncompleteSource(f"An address has no region, municipality or number: {region}, {town}, {street} {number}")
        if not (SOUTH < lat < NORTH and WEST < lon < EAST):
            raise IncompleteSource(f"{town} {number} is not in Slovakia but at {lat}, {lon}")
        town, part = _levels(town, part)
        position = round(lat * 1e5), round(lon * 1e5)
        towns[region + " kraj", town].append(Address(part, street, position, house_number(number, position=position), postcode))
    return settlements.arrange(towns, expected)
