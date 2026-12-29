"""The search pack build on small excerpts of the real sources (testdata/README.md)."""
import collections
import contextlib
import csv
import io
import json
import os
import sqlite3
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import build_search
import czechia
import feeds
import search_pack
from search_pack import HouseNumber, Place, house_number

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata")


def ruian_rows():
    with open(os.path.join(DATA, "ruian.csv"), encoding="utf-8", newline="") as rows:
        return list(csv.reader(rows, delimiter=";"))


def geonames_rows():
    with open(os.path.join(DATA, "geonames.tsv"), encoding="utf-8") as rows:
        return [line.rstrip("\n").split("\t") for line in rows][1:]


def write_ruian(path, rows):
    """One CSV for each municipality in windows-1250, as the ČÚZK publishes them."""
    files = collections.defaultdict(list)
    for row in rows[1:]:
        files[row[1]].append(row)
    with zipfile.ZipFile(path, "w") as archive:
        for code, lines in files.items():
            text = io.StringIO(newline="")
            csv.writer(text, delimiter=";", lineterminator="\r\n").writerows([rows[0], *lines])
            archive.writestr(f"CSV/20261130_OB_{code}_ADR.csv", text.getvalue().encode("cp1250"))


def write_geonames(path, rows, srs=5514, without=(), new_table=False):
    file = path + ".gpkg"
    db = sqlite3.connect(file)
    db.execute("create table gpkg_geometry_columns (table_name text, srs_id integer)")
    for table in sorted((czechia.KIND_OF_TABLE.keys() | czechia.LEFT_OUT) - set(without)):
        db.execute("insert into gpkg_geometry_columns values (?, ?)", (table, srs))
        db.execute(f'create table "{table}" (Shape blob, jmeno text, druh text, lokalizace text, velpis integer)')
    for table, kind, name, where, size, x, y in rows:
        point = b"GP\0\1" + struct.pack("<i", srs) + b"\1" + struct.pack("<Idd", 1, float(x), float(y))
        if table not in without:
            db.execute(f'insert into "{table}" values (?, ?, ?, ?, ?)', (point, name, kind, where, int(size)))
    if new_table:
        db.execute("insert into gpkg_geometry_columns values ('Nova', 4326)")
        db.execute("create table Nova (Shape blob)")
    db.commit()
    db.close()
    with zipfile.ZipFile(path, "w") as archive:
        archive.write(file, "GEONAMES_RESULTS.gpkg")
    os.remove(file)


def slovak_places():
    """A second country in the same format: no districts, a village without streets, numbers such as 1729/32."""
    with open(os.path.join(DATA, "slovakia.tsv"), encoding="utf-8") as lines:
        rows = [line.rstrip("\n").split("\t") for line in lines][1:]
    places, index = [], {}
    numbers = collections.defaultdict(list)
    for region, town, part, street, number, _, lat, lon in rows:
        numbers[region, town, part or town, street].append(
            house_number(number, position=(round(float(lat) * 1e5), round(float(lon) * 1e5))))

    def add(key, kind, name, parent, inside, own=()):
        if key not in index:
            index[key] = len(places)
            places.append(Place(kind, name, index.get(parent), czechia.middle(n.position for n in inside),
                                czechia.importance(len(inside)), None, list(own)))

    def under(*start):
        return [n for key, group in numbers.items() if key[:len(start)] == start for n in group]

    for key in sorted(numbers):
        region, town, part, street = key
        add(key[:1], "region", region, None, under(region))
        add(key[:2], "municipality", town, key[:1], under(region, town))
        add(key[:3], "part", part, key[:2], under(region, town, part), numbers.get((region, town, part, ""), ()))
        if street:
            add(key, "street", street, key[:3], numbers[key], numbers[key])
    return places


SLOVAKIA = {
    "region": "sk", "country": "SK", "language": "sk", "licence": "CC0 1.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "attribution": "Ministerstvo vnútra Slovenskej republiky, OpenAddresses, Overture Maps",
    "attribution_url": "https://docs.overturemaps.org/attribution", "changes": "Selected and combined by TrackPilot.",
    "sources": [{"name": "Overture Maps, addresses", "url": "https://docs.overturemaps.org/guides/addresses/",
                 "data_date": "2026-12-16"}],
}


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        self.output = self.path("search.tps")

    def path(self, name):
        return os.path.join(self.dir, name)


def write_sources(folder, ruian=None, geonames=None, **changes):
    write_ruian(os.path.join(folder, "ruian.zip"), ruian or ruian_rows())
    write_geonames(os.path.join(folder, "geonames.zip"), geonames or geonames_rows(), **changes)
    for name, date in (("ruian", "2026-12-01T04:42:19+02:00"), ("geonames", "2026-12-17T11:24:10+02:00")):
        with open(os.path.join(folder, name + ".json"), "w", encoding="utf-8") as about:
            json.dump({"url": "https://example.org/", "size": 1, "updated": date}, about)


class CzechiaTest(Folder):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            write_sources(folder)
            output = os.path.join(folder, "search.tps")
            cls.report = build_search.build("cz", folder, output, check_size=False)
            cls.header, cls.places = search_pack.read(output)

    def find(self, kind, name, town=None):
        def inside(place):
            while place.kind != "municipality" and place.parent is not None:
                place = self.places[place.parent]
            return place.name

        return [p for p in self.places if p.kind == kind and p.name == name and town in (None, inside(p))]

    def test_header_names_licence_and_sources(self):
        self.assertEqual(("cz", "CZ", "cs", "CC BY 4.0", "© ČÚZK"), tuple(
            self.header[k] for k in ("region", "country", "language", "licence", "attribution")))
        self.assertEqual(["2026-12-01", "2026-12-17"], [s["data_date"] for s in self.header["sources"]])
        self.assertIn("TrackPilot", self.header["changes"])

    def test_every_address_is_in_the_pack(self):
        rows = ruian_rows()[1:]
        packed = collections.Counter((n.main, n.second, n.suffix, n.registration) for p in self.places for n in p.numbers)
        self.assertEqual(collections.Counter((int(r[12]), int(r[13] or 0), r[14], r[11] == "č.ev.") for r in rows), packed)
        self.assertEqual(len({r[1] for r in rows}), self.report["municipalities"])
        self.assertEqual(len({r[7] for r in rows}), self.report["parts"])
        self.assertEqual(1, self.report["house numbers without a position"])

    def test_a_village_without_streets_has_its_numbers(self):
        village, = self.find("part", "Kokořín")
        self.assertEqual("27723", village.postcode)
        self.assertIn(12, [n.main for n in village.numbers])
        self.assertTrue(any(n.registration for n in village.numbers))

    def test_a_street_knows_part_municipality_district_and_region(self):
        street = next(p for p in self.find("street", "Hlavní třída", "Ostrava"))
        above = []
        while street.parent is not None:
            street = self.places[street.parent]
            above.append((street.kind, street.name))
        self.assertEqual([("part", "Poruba"), ("municipality", "Ostrava"), ("district", "okres Ostrava-město"),
                          ("region", "Moravskoslezský kraj")], above)

    def test_prague_is_no_district(self):
        prague, = self.find("municipality", "Praha")
        self.assertEqual("region", self.places[prague.parent].kind)

    def test_a_number_with_a_letter(self):
        letters = [n for p in self.find("street", "Korunní") for n in p.numbers if n.main == 2569]
        self.assertIn((108, "a"), [(n.second, n.suffix) for n in letters])

    def test_positions_are_right(self):
        # OSM's nodes of the hill and of the village green, which do not come from the ČÚZK.
        hill, = [p for p in self.places if p.kind == "hill" and p.name == "Dymník"]
        self.assertLess(abs(hill.position[0] - 5094103) + abs(hill.position[1] - 1452512), 40)  # about 30 m
        village, = self.find("municipality", "Kokořín")
        self.assertLess(abs(village.position[0] - 5042978) + abs(village.position[1] - 1456679), 100)

    def test_local_names_have_general_kinds_and_no_parent(self):
        local = [p for p in self.places if p.kind in search_pack.KINDS[5:]]
        self.assertEqual(self.report["local names"], len(local))
        self.assertTrue(all(p.parent is None and p.position for p in local))
        # The castle and the municipality come from elsewhere.
        self.assertEqual({"municipality", "part", "hill", "transport"}, {p.kind for p in self.places if p.name == "Bezděz"})


class BrokenSourceTest(Folder):
    def fails(self, error, check_size=False, **sources):
        with open(self.output, "w", encoding="utf-8") as before:
            before.write("the last pack")
        write_sources(self.dir, **sources)
        with self.assertRaisesRegex(ValueError, error):
            build_search.build("cz", self.dir, self.output, check_size)
        with open(self.output, encoding="utf-8") as after:
            self.assertEqual("the last pack", after.read())
        self.assertFalse(os.path.exists(self.output + ".draft"))

    def test_changed_column(self):
        rows = ruian_rows()
        self.fails("other columns", ruian=[["Kód"] + rows[0][1:]] + rows[1:])

    def test_too_few_addresses(self):
        self.fails("Only 492 house numbers", check_size=True)

    def test_unknown_kind_of_number(self):
        rows = ruian_rows()
        rows[1][11] = "č.x."
        self.fails("Unknown kind of number", ruian=rows)

    def test_missing_table(self):
        self.fails("lack", without=["PovrchVegetace"])

    def test_other_coordinates(self):
        self.fails("S-JTSK", srs=3045)

    def test_position_outside_czechia(self):
        rows = ruian_rows()
        rows[1][16], rows[1][17] = "1.0", "1.0"
        self.fails("not in Czechia", ruian=rows)

    def test_municipalities_without_a_match(self):
        self.fails("are not in the Geonames", geonames=[r for r in geonames_rows() if r[0] != "MestaObce"])

    def test_most_addresses_without_a_position(self):
        rows = ruian_rows()
        self.fails("have no position", ruian=[rows[0]] + [row[:16] + ["", ""] + row[18:] for row in rows[1:]])

    def test_a_new_table_does_not_stop_the_build(self):
        write_sources(self.dir, new_table=True)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            build_search.build("cz", self.dir, self.output, check_size=False)
        self.assertIn("new table Nova", out.getvalue())

    def test_a_namesake_elsewhere_is_not_the_municipality(self):
        names = [r[:5] + [str(float(r[5]) - 40_000), r[6]] if r[0] == "MestaObce" and r[2] == "Kokořín" else r
                 for r in geonames_rows()]
        write_sources(self.dir, geonames=names)
        report = build_search.build("cz", self.dir, self.output, check_size=False)
        self.assertEqual(1, report["municipalities without a district"])
        _, places = search_pack.read(self.output)
        village, = [p for p in places if p.kind == "municipality" and p.name == "Kokořín"]
        self.assertIsNone(village.parent)
        self.assertLess(abs(village.position[0] - 5042978) + abs(village.position[1] - 1456679), 1000)

    def test_pack_that_lost_numbers(self):
        real = search_pack.write
        with mock.patch("search_pack.write", lambda output, header, places: real(output, header, places[:-1])):
            self.fails("does not hold what the sources have")


class FormatTest(Folder):
    def test_a_second_country_needs_no_new_version(self):
        places = slovak_places()
        search_pack.write(self.output, SLOVAKIA, places)
        header, again = search_pack.read(self.output)
        self.assertEqual((1, "sk", "SK", "CC0 1.0"), tuple(header[k] for k in ("version", "region", "country", "licence")))
        self.assertEqual([(p.kind, p.name, p.parent) for p in places], [(p.kind, p.name, p.parent) for p in again])
        village = next(p for p in again if p.kind == "part" and p.name == "Baka")
        self.assertEqual(8, len(village.numbers))
        self.assertIsNone(village.postcode)
        street = next(p for p in again if p.name == "Kammerhofská")
        self.assertIn((1729, 32), [(n.main, n.second) for n in street.numbers])

    def test_every_form_of_a_number_comes_back(self):
        numbers = [HouseNumber(12, 0, "", False, (5000000, 1500000)), HouseNumber(12, 0, "", True, (4999000, 1500500)),
                   HouseNumber(300, 25, "a", False, None), HouseNumber(300, 26, "", False, (5000001, 1499999)),
                   HouseNumber(raw="12-14 blok Č", position=(5000002, 1500003))]
        search_pack.write(self.output, SLOVAKIA, [Place("part", "X", position=(5000000, 1500000), numbers=numbers)])
        _, (place,) = search_pack.read(self.output)
        self.assertCountEqual(numbers, place.numbers)

    def test_labels(self):
        self.assertEqual((12, 0, ""), self.parts("12"))
        self.assertEqual((123, 4, "B"), self.parts("123/4B"))
        self.assertEqual((7, 0, "c"), self.parts("7 c"))
        for other in ("12-14", "0", "A12", "12/0", "12č"):
            self.assertEqual(other, house_number(other).raw)

    @staticmethod
    def parts(text):
        number = house_number(text)
        return number.main, number.second, number.suffix

    def test_the_same_input_gives_the_same_file(self):
        search_pack.write(self.output, SLOVAKIA, slovak_places())
        search_pack.write(self.path("again.tps"), SLOVAKIA, slovak_places())
        with open(self.output, "rb") as one, open(self.path("again.tps"), "rb") as two:
            self.assertEqual(one.read(), two.read())

    def test_bad_places_are_refused(self):
        for bad in (Place("street", "a\tb"), Place("road", "x"), Place("part", "x", parent=0), Place("part", "x", rank=300),
                    Place("part", "x", numbers=[HouseNumber(1)])):
            with self.assertRaises(ValueError):
                search_pack.write(self.output, SLOVAKIA, [bad])

    def test_the_packs_for_the_app_are_up_to_date(self):
        for name in ("cz-small.tps", "sk-small.tps"):
            write_small(self.dir)
            self.assertEqual(search_pack.read(os.path.join(DATA, name)), search_pack.read(self.path(name)),
                             "run python test_build_search.py --write")


class FeedsTest(Folder):
    SERVICE = b"""<feed xmlns="http://www.w3.org/2005/Atom"><link href="https://x/self" rel="alternate"/><entry>
        <link href="https://x/meta" rel="describedby"/><link href="https://x/dataset.xml" rel="alternate"/></entry></feed>"""
    DATASET = b"""<feed xmlns="http://www.w3.org/2005/Atom">
        <entry><updated>2026-11-01T04:00:00+02:00</updated><link href="https://x/1_OB_ADR_csv.zip" length="5" rel="alternate"/></entry>
        <entry><updated>2026-12-01T04:00:00+02:00</updated><link href="https://x/2_OB_ADR_csv.zip" length="7" rel="alternate"/></entry>
        <entry><updated>2026-12-09T04:00:00+02:00</updated><link href="https://x/other.zip" length="9" rel="alternate"/></entry>
        </feed>"""

    def test_newest_file(self):
        self.assertEqual("https://x/dataset.xml", feeds.dataset_feed(self.SERVICE))
        self.assertEqual({"url": "https://x/2_OB_ADR_csv.zip", "size": 7, "updated": "2026-12-01T04:00:00+02:00"},
                         feeds.newest_file(self.DATASET, "_OB_ADR_csv.zip"))

    def test_feed_without_the_file(self):
        with self.assertRaises(ValueError):
            feeds.newest_file(self.DATASET, "GEONAMES-5514-gpkg")
        with self.assertRaises(ValueError):
            feeds.dataset_feed(b'<feed xmlns="http://www.w3.org/2005/Atom"/>')

    def test_a_shortened_download_fails(self):
        answers = iter([self.SERVICE, self.DATASET, b"short"])
        with mock.patch("feeds._open", lambda url: contextlib.closing(io.BytesIO(next(answers)))):
            with self.assertRaisesRegex(ValueError, "5 bytes instead of 7"):
                feeds.download("ruian", self.dir)


def write_small(folder):
    with tempfile.TemporaryDirectory() as sources:
        write_sources(sources)
        build_search.build("cz", sources, os.path.join(folder, "cz-small.tps"), check_size=False)
    search_pack.write(os.path.join(folder, "sk-small.tps"), SLOVAKIA, slovak_places())


if __name__ == "__main__":
    if "--write" in sys.argv:
        write_small(DATA)
    else:
        unittest.main()
