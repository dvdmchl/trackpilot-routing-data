"""The places of Austria: the addresses of the Austrian register, as Overture Maps publishes them through OpenAddresses
(trackpilot-android #258). The source knows the municipality and the post town of an address. Where a village has no street
names, the name of the village stands for the street. The local names are in the pack of OpenStreetMap (osm_places.py).
"""
import collections
import re
import unicodedata

import overture
import settlements
from search_pack import house_number
from settlements import Address, IncompleteSource

# The register is under CC BY 4.0 on condition that every product names it and the day of its data, in exactly this form
# (https://data.bev.gv.at/geonetwork/srv/api/records/69980a2b-a223-40cf-897f-b9c24ec4a99e). Overture says only when it read
# OpenAddresses, SOURCE_READ. The day of the register was in "attribution name" of sources/at/countrywide.json of
# https://github.com/openaddresses/openaddresses at that time; look it up there again when Overture has read it anew.
RECORD_DATE = "01.04.2026"
SOURCE_READ = "2026-12-08"

HEADER = {
    "country": "AT", "language": "de", "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "attribution": f"© Österreichisches Adressregister, Stichtagsdaten vom {RECORD_DATE}",
    "attribution_url": "https://www.bev.gv.at/Services/Produkte/Adressregister/Oesterreichisches-Adressregister.html",
    "changes": "Taken from Overture Maps and OpenAddresses, selected and combined by TrackPilot.",
}
SOURCES = {"overture": ("Overture Maps, addresses", "https://docs.overturemaps.org/guides/addresses/")}
SUFFIX = ".parquet"
# What a complete source has at least; the numbers of December 2026 are in docs/decisions/0020-offline-search.md.
EXPECTED = {"house numbers": 2_400_000, "municipalities": 2_080, "streets": 80_000}
SOUTH, NORTH, WEST, EAST = 46.3, 49.1, 9.4, 17.3

# The districts of Vienna by the third and second digit of their postcodes, 1010 to 1230.
VIENNA = "Wien"
DISTRICTS = ("Innere Stadt", "Leopoldstadt", "Landstraße", "Wieden", "Margareten", "Mariahilf", "Neubau", "Josefstadt",
             "Alsergrund", "Favoriten", "Simmering", "Meidling", "Hietzing", "Penzing", "Rudolfsheim-Fünfhaus", "Ottakring",
             "Hernals", "Währing", "Döbling", "Brigittenau", "Floridsdorf", "Donaustadt", "Liesing")

# How the names of streets end or begin; any other name in the place of a street is taken for a village. The endings after
# "park" are names of streets in OpenStreetMap at least three times as often as names of villages.
_STREET = re.compile(
    r"(stra(ß|ss)e|str\.?|gasse|g\.|weg|platz|pl\.|allee|ring|steig|promenade|zeile|kai|ufer|gürtel|lände|steg|stiege|siedlung|"
    r"park|brücke|gassl|wegerl|straßl|passage|rampe|gewerbegebiet|zentrum|er markt|feld|blick|wiesen?|garten|gärten|"
    r"acker|äcker|bühel|höhe|grund|anger|hang|rain|heide|waldrand|süd|nord|west|ost)( [\dIVX]+| [A-Z])?$"
    r"|^(stra(ß|ss)e|gasse|weg|platz|allee|ring) |(stra(ß|ss)e|gasse|weg|platz|allee|ring)(,| \(| [A-Z]{0,2} ?\d)|autobahn\b"
    r"|^(am|an|auf|im|in|zum|zur|zu|beim|bei|hinter|vor|unterm|ob) ", re.IGNORECASE)
_SMALL = {"am", "an", "auf", "b", "bei", "beim", "der", "dem", "den", "im", "in", "ob", "unter", "zu", "zum"}


def download(folder):
    overture.download("AT", (SOUTH, NORTH, WEST, EAST), folder)


def _words(name):
    folded = "".join(c for c in unicodedata.normalize("NFD", name.casefold()) if not unicodedata.combining(c))
    return {"sankt" if word == "st" else word for word in re.findall(r"\w+", folded)} - _SMALL


def _part(town, post_town):
    """The post town is mostly the municipality in short, "Spittal/Drau", or has a number: then it is no part of its own."""
    name = re.sub(r"\bSt\.(?=\w)", "St. ", re.sub(r" [IVX]+$", "", post_town.split("/")[0])).strip()
    return town if not name or _words(name) <= _words(town) else name


def _levels(town, post_town, street, postcode):
    """(part, street) of an address in the municipality `town`."""
    if town == VIENNA:
        district = int(postcode[1:3]) if re.fullmatch(r"1\d\d0", postcode or "") else 0
        return (DISTRICTS[district - 1] if 1 <= district <= len(DISTRICTS) else town), street
    if street and not _STREET.search(street):
        return (town if _words(street) == _words(town) else street), ""
    return _part(town, post_town), street


def _number(label, position):
    """None for what is no house number: plots ("GNR 12/3") and "Obj. 4", which nobody types."""
    label = re.sub(r"\s*-\s*", "-", label)
    return house_number(label, position=position) if label[:1].isdigit() else None


def places(path, expected=None):
    """(places in the order of the pack, report). Fails when the source has less than `expected` or is of another day."""
    read = overture.source_date(path)
    if read != SOURCE_READ:
        raise IncompleteSource(f"Overture Maps read the register on {read}, not on {SOURCE_READ}: look up the day of its data, "
                               f"which the credit has to name (RECORD_DATE in austria.py)")
    towns, without = collections.defaultdict(list), 0
    for town, post_town, _, street, label, postcode, lat, lon in overture.read(path):
        if not town:
            raise IncompleteSource(f"An address has no municipality: {street} {label}")
        if not (SOUTH < lat < NORTH and WEST < lon < EAST):
            raise IncompleteSource(f"{town} {label} is not in Austria but at {lat}, {lon}")
        part, street = _levels(town, post_town, street, postcode)
        position = round(lat * 1e5), round(lon * 1e5)
        number = _number(label, position)
        without += number is None
        towns["", town].append(Address(part, street, position, number, postcode))
    out, report = settlements.arrange(towns, expected)
    return out, {**report, "addresses without a house number": without}
