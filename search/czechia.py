"""The places of Czechia: addresses from RÚIAN, districts and local names from the Geonames, both of the ČÚZK."""
import collections
import csv
import io
import math
import os
import re
import sqlite3
import struct
import tempfile
import zipfile

import pyproj

import feeds
from search_pack import HouseNumber, Place, importance

HEADER = {
    "country": "CZ", "language": "cs", "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/", "attribution": "© ČÚZK",
    "attribution_url": "https://geoportal.cuzk.gov.cz",
    "changes": "Selected, combined and converted to WGS 84 by TrackPilot.",
}
SOURCES = {
    "ruian": ("RÚIAN, address points",
              "https://geoportal.gov.cz/php/micka/record/basic/CZ-00025712-CUZK_SERIES-MD_RUIAN-CSV-ADR-ST"),
    "geonames": ("Geonames", "https://geoportal.gov.cz/php/micka/record/basic/CZ-CUZK-GEONAMES-V"),
}
SUFFIX = ".zip"
# What a complete source has at least; the numbers of December 2026 are 3 024 881, 6 256, 86 777 and 400 966.
EXPECTED = {"house numbers": 2_900_000, "municipalities": 6_200, "streets": 80_000, "geonames": 380_000}

# The share of house numbers without a position is 0.03 %; more than this is a broken file.
MOST_WITHOUT_POSITION = 0.01
# How far a municipality in the Geonames may be from the middle of its addresses, in metres; the farthest is 5.5 km away.
FARTHEST_MUNICIPALITY = 10_000

RUIAN_COLUMNS = ["Kód ADM", "Kód obce", "Název obce", "Kód MOMC", "Název MOMC", "Kód obvodu Prahy", "Název obvodu Prahy",
                 "Kód části obce", "Název části obce", "Kód ulice", "Název ulice", "Typ SO", "Číslo domovní",
                 "Číslo orientační", "Znak čísla orientačního", "PSČ", "Souřadnice Y", "Souřadnice X", "Platí Od"]

MUNICIPALITIES = "MestaObce"
KIND_OF_TYPE = {
    "Pozemková trať": "field", "Zemědělský pozemek": "field", "Lesní pozemek": "forest", "Polesí, velké lesní celky": "forest",
    "Kopec, vrchol, hora": "hill", "Údolí": "valley", "Rokle": "valley",
}
KIND_OF_TABLE = {
    "MistniCasti": "locality", "PovrchVegetace": "nature", "OstatniTerenniTvary": "terrain", "RozsahleTerenniTvary": "terrain",
    "OstatniVodniTokyAPlochy": "water", "RekyVelkeVodniPlochy": "water", "OstatniObjektyVodstva": "water",
    "ChranenaUzemiPrirody": "nature", "Regiony": "area", "Letiste": "transport", "PozemniKomunikace": "transport",
    "VodniKomunikace": "transport", "UbytovaciAStravovaciZarizeni": "stay", "SportovniZarizeni": "other",
    "LecebnaALazenskaZarizeni": "other",
}
# RÚIAN has the municipalities and parts, the POI pack the sights; names beyond the border and the rest are of no use.
LEFT_OUT = {MUNICIPALITIES, "CastiMestObci", "HradyZamkyTvrze", "SakralniObjekty", "HrbitovyHrobky", "HranicniJmena",
            "KulturniObjektyAZarizeni", "TelekomunikacniZarizeni", "VyrobniATezebniZarizeni", "Ostatni"}


class IncompleteSource(ValueError):
    pass


def download(folder):
    for name in SOURCES:
        feeds.download(name, folder)


def to_wgs84(points):
    """(lat, lon) in 1e-5 degree of S-JTSK points (x, y), both negative in Czechia; None stays None."""
    known = [p for p in points if p is not None]
    if not known:
        return [None] * len(points)
    lon, lat = pyproj.Transformer.from_crs(5514, 4326, always_xy=True).transform(*zip(*known))
    done = iter(zip(lat, lon))
    result = []
    for point in points:
        if point is None:
            result.append(None)
            continue
        y, x = next(done)
        if not (48.4 < y < 51.2 and 12.0 < x < 19.0):
            raise IncompleteSource(f"{point} is not in Czechia but at {y}, {x}")
        result.append((round(y * 1e5), round(x * 1e5)))
    return result


def middle(positions):
    known = [p for p in positions if p]
    return (round(sum(p[0] for p in known) / len(known)), round(sum(p[1] for p in known) / len(known))) if known else None


def clean(name):
    return " ".join(name.split())


def read_ruian(path):
    """The address points: (municipality code, name, part code, name, street code, name, HouseNumber, postcode)."""
    rows, points = [], []
    with zipfile.ZipFile(path) as archive:
        for entry in sorted(archive.namelist()):
            if not entry.lower().endswith(".csv"):
                continue
            with archive.open(entry) as raw:
                reader = csv.reader(io.TextIOWrapper(raw, "cp1250", newline=""), delimiter=";")
                if next(reader, None) != RUIAN_COLUMNS:
                    raise IncompleteSource(f"{entry} has other columns than RÚIAN had")
                for row in reader:
                    rows.append(row)
                    points.append((-float(row[16]), -float(row[17])) if row[16] and row[17] else None)
    addresses = []
    for row, position in zip(rows, to_wgs84(points)):
        if row[11] not in ("č.p.", "č.ev."):
            raise IncompleteSource(f"Unknown kind of number {row[11]!r}")
        number = HouseNumber(int(row[12]), int(row[13] or 0), row[14], row[11] == "č.ev.", position)
        addresses.append((row[1], clean(row[2]), row[7], clean(row[8]), row[9], clean(row[10]), number, row[15]))
    return addresses


def read_geonames(path):
    """(The names of the used tables: (table, type, name, where it is, size of the name on the map, position), count of all)."""
    names, points = [], []
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(path) as archive:
        inside, = [n for n in archive.namelist() if n.lower().endswith(".gpkg")]
        file = os.path.join(folder, "geonames.gpkg")
        with archive.open(inside) as source, open(file, "wb") as out:
            while chunk := source.read(1 << 20):
                out.write(chunk)
        db = sqlite3.connect(file)
        try:
            tables = {}
            for table, srs in db.execute("select table_name, srs_id from gpkg_geometry_columns"):
                tables[table] = srs
            missing = (KIND_OF_TABLE.keys() | {MUNICIPALITIES}) - tables.keys()
            if missing:
                raise IncompleteSource(f"The Geonames lack {sorted(missing)}")
            count = 0
            for table in sorted(tables):
                count += db.execute(f'select count(*) from "{table}"').fetchone()[0]
                if table not in KIND_OF_TABLE and table != MUNICIPALITIES:
                    if table not in LEFT_OUT:
                        print(f"::warning::The Geonames have a new table {table}, left out")
                    continue
                if tables[table] != 5514:
                    raise IncompleteSource(f"{table} of the Geonames is not in S-JTSK but in {tables[table]}")
                for blob, name, kind, where, size in db.execute(
                        f'select Shape, jmeno, druh, lokalizace, velpis from "{table}"'):
                    if not blob or not name or not name.strip():
                        continue
                    # GeoPackage header without an envelope (8 bytes), then a WKB point: byte order, type, x, y.
                    if blob[:2] != b"GP" or blob[3] & 0b1110 or len(blob) < 29 or blob[8] != 1:
                        raise IncompleteSource(f"{name} in {table} is not a plain point")
                    names.append((table, kind or "", clean(name), where or "", size or 0))
                    points.append(struct.unpack_from("<dd", blob, 13))
        finally:
            db.close()
    return [(*name, position) for name, position in zip(names, to_wgs84(points))], count


def _metres(a, b):
    return math.hypot((a[0] - b[0]) * 1.112, (a[1] - b[1]) * 0.714)


def places(ruian, geonames, expected=None):
    """(places in the order of the pack, report). Fails when a source has less than `expected`."""
    addresses, (names, geonames_count) = read_ruian(ruian), read_geonames(geonames)
    municipalities, parts = {}, {}
    # One street belongs to a municipality but its addresses to parts: a place for each street and part.
    streets, postcodes = collections.defaultdict(list), collections.defaultdict(set)
    for town, town_name, part, part_name, street, street_name, number, postcode in addresses:
        municipalities[town] = town_name
        parts[part] = (town, part_name)
        streets[town, part, street, street_name].append(number)
        postcodes[town, part, street, street_name].add(postcode)
    by_town, by_part = collections.defaultdict(list), collections.defaultdict(list)
    for (town, part, _, _), numbers in streets.items():
        by_town[town] += [n.position for n in numbers]
        by_part[part] += [n.position for n in numbers]

    report = {
        "house numbers": len(addresses), "house numbers without a position": sum(a[6].position is None for a in addresses),
        "municipalities": len(municipalities), "parts": len(parts), "streets": sum(1 for k in streets if k[3]),
        "geonames": geonames_count,
    }
    for what, least in (expected or {}).items():
        if report[what] < least:
            raise IncompleteSource(f"Only {report[what]} {what}, at least {least} expected")
    if report["house numbers without a position"] > len(addresses) * MOST_WITHOUT_POSITION:
        raise IncompleteSource(f"{report['house numbers without a position']} house numbers have no position")

    located = collections.defaultdict(list)
    for table, _, name, where, _, position in names:
        if table == MUNICIPALITIES:
            located[name].append((position, where))
    towns, unplaced = {}, []
    for code, name in municipalities.items():
        centre = middle(by_town[code])
        # The same name is common; the one nearest to the addresses is meant, not a namesake elsewhere.
        candidates = located.get(name, [])
        if centre:
            near = [c for c in candidates if _metres(c[0], centre) <= FARTHEST_MUNICIPALITY]
            candidates = sorted(near, key=lambda c: _metres(c[0], centre))[:1]
        if len(candidates) != 1:
            unplaced.append(name)
            towns[code] = (None, None, centre)
            continue
        (position, where), = candidates
        district = re.search(r"okr\. ([^;]+)", where)
        region = where.split(";")[-1].strip() if ";" in where else None
        towns[code] = (region, district[1].strip() if district else None, position)
    if len(unplaced) > max(10, len(municipalities) // 100):
        raise IncompleteSource(f"{len(unplaced)} municipalities are not in the Geonames, such as {unplaced[:5]}")
    report["municipalities without a district"] = len(unplaced)

    out, index = [], {}

    def add(key, place):
        index[key] = len(out)
        out.append(place)

    def one(codes):
        return next(iter(codes)) if len(codes) == 1 else None

    inside = collections.defaultdict(list)
    for region, district, position in towns.values():
        inside[region].append(position)
        inside[region, district].append(position)
    for region in sorted(r for r in {t[0] for t in towns.values()} if r):
        add(("region", region), Place("region", region, None, middle(inside[region])))
    for region, district in sorted({t[:2] for t in towns.values() if t[0] and t[1]}):
        # Prague is a region, a district and a municipality of one name: only the first and the last are places.
        if district != region:
            add(("district", region, district), Place("district", "okres " + district, index["region", region],
                                                      middle(inside[region, district])))
    for code in sorted(municipalities, key=int):
        region, district, position = towns[code]
        parent = index.get(("district", region, district), index.get(("region", region)))
        add(("town", code), Place("municipality", municipalities[code], parent, position, importance(len(by_town[code]))))
    for code in sorted(parts, key=int):
        town, name = parts[code]
        key = town, code, "", ""
        add(("part", code), Place("part", name, index["town", town], middle(by_part[code]) or towns[town][2],
                                  importance(len(by_part[code])), one(postcodes.get(key, ())), streets.get(key, [])))
    for key in sorted((k for k in streets if k[3]), key=lambda k: (int(k[1]), k[3], k[2])):
        town, part, _, name = key
        numbers = streets[key]
        position = middle(n.position for n in numbers) or out[index["part", part]].position
        out.append(Place("street", name, index["part", part], position, importance(len(numbers)), one(postcodes[key]), numbers))

    local = {}
    for table, kind, name, _, size, position in names:
        general = KIND_OF_TYPE.get(kind) if table in KIND_OF_TABLE else None
        general = general or KIND_OF_TABLE.get(table)
        if general:
            local[general, name, position] = max(min(100, 10 + size), local.get((general, name, position), 0))
    for (kind, name, position), rank in sorted(local.items()):
        out.append(Place(kind, name, None, position, rank))
    report["local names"] = len(local)
    report["places"] = len(out)
    return out, report
