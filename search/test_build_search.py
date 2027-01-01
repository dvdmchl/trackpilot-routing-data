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

import austria
import build_search
import czechia
import feeds
import overture
import search_pack
import slovakia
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


def slovak_rows():
    """(region, municipality, part, street, number, postcode, lat, lon)"""
    with open(os.path.join(DATA, "slovakia.tsv"), encoding="utf-8") as rows:
        return [line.rstrip("\n").split("\t") for line in rows][1:]


def austrian_rows():
    """As those of Slovakia, with the post town as the third of the four names: there is no region."""
    with open(os.path.join(DATA, "austria.tsv"), encoding="utf-8") as rows:
        return [("", *line.rstrip("\n").split("\t")) for line in rows][1:]


def polish_rows():
    """As those of Slovakia, with the voivodeship, the gmina and the town."""
    with open(os.path.join(DATA, "poland.tsv"), encoding="utf-8") as rows:
        return [line.rstrip("\n").split("\t") for line in rows][1:]


def write_overture(folder, rows, read="2026-12-08"):
    """The file that overture.download writes."""
    import duckdb

    db = duckdb.connect()
    db.execute("create table a (number text, street text, postcode text, address_levels struct(value text)[], lat double, lon double, "
               "source_date text)")
    for region, town, part, street, number, postcode, lat, lon in rows:
        levels = [{"value": name} for name in (region, town, part) if name]
        db.execute("insert into a values (?, ?, ?, ?, ?, ?, ?)",
                   [number, street or None, postcode or None, levels, float(lat), float(lon), read])
    db.execute(f"copy a to '{os.path.join(folder, 'overture.parquet')}' (format parquet)")
    db.close()
    with open(os.path.join(folder, "overture.json"), "w", encoding="utf-8") as about:
        json.dump({"url": "s3://bucket/", "size": 1, "updated": "2026-12-16.0"}, about)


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


class SlovakiaTest(Folder):
    def build(self, rows, **options):
        write_overture(self.dir, rows)
        report = build_search.build("sk", self.dir, self.output, **{"check_size": False, **options})
        header, self.places = search_pack.read(self.output)
        return header, report

    def above(self, place):
        names = []
        while place.parent is not None:
            place = self.places[place.parent]
            names.append((place.kind, place.name))
        return names

    def village(self, name, lat, lon=17.5, count=12, part="", street=""):
        return [("Žilinský", name, part, street, str(number), "01001", lat, lon) for number in range(1, count + 1)]

    def test_the_same_format_with_its_own_licence(self):
        rows = slovak_rows()
        header, report = self.build(rows)
        self.assertEqual((1, "sk", "SK", "sk", "CC0 1.0"),
                         tuple(header[k] for k in ("version", "region", "country", "language", "licence")))
        self.assertEqual("2026-12-16", header["sources"][0]["data_date"])
        self.assertEqual(len(rows), sum(len(p.numbers) for p in self.places))
        village = next(p for p in self.places if p.kind == "part" and p.name == "Baka")
        self.assertEqual(8, len(village.numbers))
        street = next(p for p in self.places if p.name == "Kammerhofská")
        self.assertIn((1729, 32), [(n.main, n.second) for n in street.numbers])
        self.assertEqual([("part", "Banská Štiavnica"), ("municipality", "Banská Štiavnica"), ("region", "Banskobystrický kraj")],
                         self.above(street))
        self.assertIn(f"{report['house numbers']} house numbers.", build_search.notes("Slovakia", self.output, report))

    def test_the_parts_of_the_two_big_cities_are_no_municipalities(self):
        self.build(slovak_rows())
        street = next(p for p in self.places if p.name == "Hlavná")
        self.assertEqual([("part", "Staré Mesto"), ("municipality", "Košice"), ("region", "Košický kraj")], self.above(street))

    def test_municipalities_of_one_name_are_told_apart_by_the_distance(self):
        # The second has a village 5 km away, and one address of the first lies on the other side of the country.
        lost = [("Žilinský", "Selce", "", "", "99", "01001", 48.9, 21.0)]
        _, report = self.build(self.village("Selce", 48.8, count=20) + self.village("Selce", 49.2)
                               + self.village("Selce", 49.245) + lost)
        towns = [p for p in self.places if p.kind == "municipality"]
        self.assertEqual([(4920000, 24), (4880000, 21)], [(p.position[0], sum(
            len(part.numbers) for part in self.places if part.parent == self.places.index(p))) for p in towns])
        self.assertEqual(2, report["municipalities told apart"])

    def test_a_town_is_at_its_centre_and_not_between_its_villages(self):
        self.build(self.village("Mesto", 49.0, part="Mesto", street="Hlavná") + self.village("Mesto", 49.05, count=30, part="Ves"))
        town, = [p for p in self.places if p.kind == "municipality"]
        self.assertEqual(4900000, town.position[0])
        self.assertEqual(["Mesto", "Ves"], [p.name for p in self.places if p.kind == "part"])

    def test_an_incomplete_source_leaves_the_last_pack(self):
        with open(self.output, "w", encoding="utf-8") as last:
            last.write("the last pack")
        for rows, options, error in (
                (slovak_rows(), {"check_size": True}, "Only 36 house numbers"),
                ([("Žilinský", "Ves", "", "", "1", "", 50.1, 14.4)], {}, "not in Slovakia"),
                ([("Žilinský", "", "", "Dlhá", "1", "", 49.0, 18.4)], {}, "has no region, municipality")):
            with self.assertRaisesRegex(ValueError, error):
                self.build(rows, **options)
        with open(self.output, encoding="utf-8") as last:
            self.assertEqual("the last pack", last.read())

    def test_the_newest_release(self):
        listing = """<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Prefix>release/</Prefix>{}
            </ListBucketResult>"""
        folders = "".join(f"<CommonPrefixes><Prefix>release/{name}/</Prefix></CommonPrefixes>"
                          for name in ("2026-11-18.0", "2026-12-16.0", "2026-12-16.1", "beta"))
        self.assertEqual("2026-12-16.1", overture.newest_release(listing.format(folders)))
        with self.assertRaisesRegex(ValueError, "no release"):
            overture.newest_release(listing.format(""))


class AustriaTest(Folder):
    def build(self, rows, read=austria.SOURCE_READ):
        write_overture(self.dir, rows, read)
        report = build_search.build("at", self.dir, self.output, check_size=False)
        header, self.places = search_pack.read(self.output)
        return header, report

    def address(self, town="Graz", post_town="Graz", street="Hauptstraße", number="1", postcode="8010"):
        return "", town, post_town, street, number, postcode, 47.07, 15.44

    def above(self, name):
        """The names of the street or village and of what it belongs to."""
        place, = [p for p in self.places if p.name == name and p.kind == ("street" if "aße" in name else "part")]
        names = [place.name]
        while place.parent is not None:
            place = self.places[place.parent]
            names.append(place.name)
        return names

    def test_the_credit_names_the_register_and_the_day_of_its_data(self):
        header, report = self.build(austrian_rows())
        self.assertEqual(("at", "AT", "de", "CC BY 4.0", "© Österreichisches Adressregister, Stichtagsdaten vom 01.04.2026"),
                         tuple(header[k] for k in ("region", "country", "language", "licence", "attribution")))
        self.assertIn("TrackPilot", header["changes"])
        self.assertEqual(len(austrian_rows()), report["house numbers"] + report["addresses without a house number"])

    def test_data_of_another_day_needs_another_credit(self):
        with self.assertRaisesRegex(ValueError, "RECORD_DATE"):
            self.build(austrian_rows(), read="2027-02-01")
        self.assertFalse(os.path.exists(self.output))

    def test_a_village_without_streets_has_its_numbers(self):
        self.build(austrian_rows())
        self.assertEqual(["Aich", "Spittal an der Drau"], self.above("Aich"))
        village = next(p for p in self.places if p.name == "Abfaltersbach" and p.kind == "part")
        self.assertIn("a", [n.suffix for n in village.numbers])

    def test_the_districts_of_vienna_come_from_the_postcodes(self):
        self.build(austrian_rows())
        self.assertEqual(["Favoritenstraße", "Favoriten", "Wien"], next(
            self.up(p) for p in self.places if p.name == "Favoritenstraße" and self.up(p)[1] == "Favoriten"))
        self.assertIn("Mariahilf", [p.name for p in self.places if p.kind == "part"])

    def up(self, place):
        return [place.name] + (self.up(self.places[place.parent]) if place.parent is not None else [])

    def test_a_plot_is_no_house_number(self):
        _, report = self.build([self.address(), self.address(number="GNR .126"), self.address(number="22 - 24")])
        self.assertEqual(1, report["addresses without a house number"])
        self.assertEqual(["", "22-24"], sorted(n.raw or "" for p in self.places for n in p.numbers))

    def test_the_post_town_is_a_part_unless_it_is_the_municipality(self):
        for town, post_town, part in (("Spittal an der Drau", "Spittal/Drau", "Spittal an der Drau"),
                                      ("Sankt Pölten", "St.Pölten", "Sankt Pölten"), ("Gratwein-Straßengel", "Judendorf", "Judendorf")):
            self.build([self.address(town, post_town)])
            self.assertEqual(["Hauptstraße", part, town], self.above("Hauptstraße"))

    def test_names_of_streets_and_of_villages(self):
        for street in ("Wiener Straße", "Am Anger", "Feldg.", "Lände", "Hauptstraße Nord", "Straße 5", "Unterer Markt",
                       "Straße des 21. April", "Bundesstraße B 17", "A 2 Südautobahn", "Hauptstraße, Mannersdorf",
                       "Bahnhofstraße (Patendorf)"):
            self.assertEqual(("Graz", street), austria._levels("Graz", "Graz", street, "8010"), street)
        for village in ("Steinebrunn", "Oberndorf", "Aich", "St. Veit", "Ringelsdorf"):
            self.assertEqual((village, ""), austria._levels("Graz", "Graz", village, "8010"), village)


class PolandTest(Folder):
    def build(self, rows, **options):
        write_overture(self.dir, rows)
        report = build_search.build("pl", self.dir, self.output, **{"check_size": False, **options})
        header, self.places = search_pack.read(self.output)
        return header, report

    def address(self, region="opolskie", town="Opole", part="Opole", street="Długa", number="1"):
        return region, town, part, street, number, "45-001", 50.67, 17.92

    def above(self, place):
        return [place.name] + (self.above(self.places[place.parent]) if place.parent is not None else [])

    def numbers(self, street):
        return [n.raw or f"{n.main}{n.suffix}" for p in self.places if p.name == street for n in p.numbers]

    def test_the_source_and_its_conditions(self):
        header, report = self.build(polish_rows())
        self.assertEqual(("pl", "PL", "pl", "No conditions to access and use"),
                         tuple(header[k] for k in ("region", "country", "language", "licence")))
        self.assertIn("Główny Urząd Geodezji i Kartografii", header["attribution"])
        self.assertEqual((len(polish_rows()) - 1, 1), (report["house numbers"], report["addresses without a house number"]))
        self.assertIn("No conditions to access and use: https://", build_search.notes("Poland", self.output, report))

    def test_a_village_without_streets_has_its_numbers_and_its_municipality(self):
        self.build(polish_rows())
        village, = [p for p in self.places if p.name == "Nowa Wieś"]
        self.assertEqual(["Nowa Wieś", "Bolesławiec", "województwo dolnośląskie"], self.above(village))
        self.assertEqual(["1", "2", "12", "15"], self.numbers("Nowa Wieś"))

    def test_towns_of_one_name_in_two_voivodeships_are_two(self):
        self.build(polish_rows())
        self.assertEqual([["Olsztyn", "województwo warmińsko-mazurskie"], ["Olsztyn", "województwo śląskie"]],
                         sorted(self.above(p) for p in self.places if p.name == "Olsztyn" and p.kind == "municipality"))

    def test_a_building_with_two_numbers_keeps_them_as_written(self):
        self.build(polish_rows())
        self.assertCountEqual(["1", "10/16", "104/122"], self.numbers("Marszałkowska"))
        self.assertEqual(["64Ł"], self.numbers("Akacjowa"))
        self.assertEqual([], self.numbers("Partyzantów"))  # "test"

    def test_the_word_for_a_street_is_left_out(self):
        names = ("ul. Długa", "ulica Długa", "UL.Długa", "Długa", "Ulicka", "ulica", "Aleja Długa")
        self.build([self.address(street=name, number=str(i + 1)) for i, name in enumerate(names)])
        self.assertEqual({"Długa": 4, "Ulicka": 1, "ulica": 1, "Aleja Długa": 1},
                         {p.name: len(p.numbers) for p in self.places if p.kind == "street"})

    def test_an_incomplete_source_writes_nothing(self):
        for rows, options, error in (
                (polish_rows(), {"check_size": True}, "house numbers, at least"),
                ([self.address(part="")], {}, "has no voivodeship, gmina or town"),
                ([(*self.address()[:6], 48.2, 16.4)], {}, "not in Poland")):
            with self.assertRaisesRegex(ValueError, error):
                self.build(rows, **options)
        self.assertFalse(os.path.exists(self.output))


class FormatTest(Folder):
    # Any header and places will do here.
    HEADER = {"region": "sk", **slovakia.HEADER, "sources": []}

    def test_every_form_of_a_number_comes_back(self):
        numbers = [HouseNumber(12, 0, "", False, (5000000, 1500000)), HouseNumber(12, 0, "", True, (4999000, 1500500)),
                   HouseNumber(300, 25, "a", False, None), HouseNumber(300, 26, "", False, (5000001, 1499999)),
                   HouseNumber(raw="12-14 blok Č", position=(5000002, 1500003))]
        search_pack.write(self.output, self.HEADER, [Place("part", "X", position=(5000000, 1500000), numbers=numbers)])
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
        write_overture(self.dir, slovak_rows())
        for output in (self.output, self.path("again.tps")):
            build_search.build("sk", self.dir, output, check_size=False)
        with open(self.output, "rb") as one, open(self.path("again.tps"), "rb") as two:
            self.assertEqual(one.read(), two.read())

    def test_bad_places_are_refused(self):
        for bad in (Place("street", "a\tb"), Place("road", "x"), Place("part", "x", parent=0), Place("part", "x", rank=300),
                    Place("part", "x", numbers=[HouseNumber(1)])):
            with self.assertRaises(ValueError):
                search_pack.write(self.output, self.HEADER, [bad])

    def test_the_packs_for_the_app_are_up_to_date(self):
        write_small(self.dir)
        for name in ("cz-small.tps", "sk-small.tps", "at-small.tps", "pl-small.tps"):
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
    for region, rows in (("sk", slovak_rows()), ("at", austrian_rows()), ("pl", polish_rows())):
        with tempfile.TemporaryDirectory() as sources:
            write_overture(sources, rows)
            build_search.build(region, sources, os.path.join(folder, region + "-small.tps"), check_size=False)


if __name__ == "__main__":
    if "--write" in sys.argv:
        write_small(DATA)
    else:
        unittest.main()
