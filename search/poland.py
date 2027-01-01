"""The places of Poland: the address points of the state register of borders (PRG), as Overture Maps publishes them through
OpenAddresses (trackpilot-android #258). An address has its voivodeship, its gmina (the municipality) and its town or village,
which tells the many villages of one name apart. The local names are in the pack of OpenStreetMap (osm_places.py).
"""
import collections
import re

import overture
import settlements
from search_pack import HouseNumber, house_number
from settlements import Address, IncompleteSource

# Overture: "No conditions to access and use". The GUGiK on the page of the register: "Dane PRG są dostępne bezpłatnie i do
# dowolnego wykorzystania". Nobody prescribes a credit; the sources are named all the same.
HEADER = {
    "country": "PL", "language": "pl", "licence": "No conditions to access and use",
    "licence_url": "https://inspire.ec.europa.eu/metadata-codelist/ConditionsApplyingToAccessAndUse/noConditionsApply",
    "attribution": "Główny Urząd Geodezji i Kartografii (PRG), OpenAddresses, Overture Maps",
    "attribution_url": "https://www.geoportal.gov.pl/pl/dane/panstwowy-rejestr-granic-prg/",
    "changes": "Selected and combined by TrackPilot.",
}
SOURCES = {"overture": ("Overture Maps, addresses", "https://docs.overturemaps.org/guides/addresses/")}
SUFFIX = ".parquet"
# What a complete source has at least; the numbers of December 2026 are in docs/decisions/0020-offline-search.md.
EXPECTED = {"house numbers": 8_300_000, "municipalities": 2_300, "parts": 50_000, "streets": 260_000}
SOUTH, NORTH, WEST, EAST = 48.9, 55.0, 14.0, 24.3

# Some gminas write the word for a street before each name, most do not.
_STREET_WORD = re.compile(r"(ul\.\s*|ulica\s+)(?=\S)", re.IGNORECASE)


def download(folder):
    overture.download("PL", (SOUTH, NORTH, WEST, EAST), folder)


def _number(label, position):
    """
    "12/14" is one building with two numbers and not, as in Czechia, the numbers of a building and in its street: it is kept
    as it is written. None for what has no digit, such as "A" and "test".
    """
    if not re.search(r"\d", label):
        return None
    return HouseNumber(position=position, raw=label) if "/" in label else house_number(label, position=position)


def places(path, expected=None):
    """(places in the order of the pack, report). Fails when the source has less than `expected`."""
    towns, without = collections.defaultdict(list), 0
    for region, town, part, street, label, postcode, lat, lon in overture.read(path):
        if not region or not town or not part:
            raise IncompleteSource(f"An address has no voivodeship, gmina or town: {region}, {town}, {part}, {street} {label}")
        if not (SOUTH < lat < NORTH and WEST < lon < EAST):
            raise IncompleteSource(f"{part} {label} is not in Poland but at {lat}, {lon}")
        position = round(lat * 1e5), round(lon * 1e5)
        number = _number(label, position)
        without += number is None
        name = _STREET_WORD.match(street)
        street = street[name.end():] if name else street
        towns["województwo " + region, town].append(Address(part, street, position, number, postcode))
    out, report = settlements.arrange(towns, expected)
    return out, {**report, "addresses without a house number": without}
