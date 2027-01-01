"""The build of the everyday places on a small extract written by hand (testdata/everyday.osm)."""
import os
import tempfile
import unittest
from unittest import mock

import border
import osm_names
import osm_places
import search_pack

EXTRACT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata", "everyday.osm")


class TagsTest(unittest.TestCase):
    def kind(self, **tags):
        return osm_places.classify(tags)

    def test_groups(self):
        self.assertEqual(("shop", "supermarket"), self.kind(shop="supermarket"))
        self.assertEqual(("shop", "yes"), self.kind(shop="yes"))
        self.assertEqual(("service", "car_repair"), self.kind(shop="car_repair"))
        self.assertEqual(("service", "sawmill"), self.kind(craft="sawmill"))
        self.assertEqual(("office", "post_office"), self.kind(amenity="post_office"))
        self.assertEqual(("stay", "camp_site"), self.kind(tourism="camp_site"))
        self.assertEqual(("health", "doctors"), self.kind(healthcare="doctor"))
        self.assertEqual(("food", "pub"), self.kind(amenity="pub;restaurant"))

    def test_the_main_purpose_decides(self):
        self.assertEqual("fuel", self.kind(shop="convenience", amenity="fuel")[0])
        self.assertEqual(("shop", "bakery"), self.kind(amenity="bench", shop="bakery"))
        self.assertEqual("stay", self.kind(amenity="restaurant", tourism="hotel")[0])

    def test_a_shop_with_a_counter_is_a_shop(self):
        self.assertEqual(("shop", "supermarket"), self.kind(shop="supermarket", amenity="atm"))
        self.assertEqual(("shop", "convenience"), self.kind(shop="convenience", amenity="post_office"))
        self.assertEqual("office", self.kind(shop="no", amenity="atm")[0])

    def test_closed_to_the_public(self):
        self.assertIsNone(self.kind(amenity="fuel", access="private"))
        self.assertEqual("fuel", self.kind(amenity="fuel", access="customers")[0])

    def test_a_line_break_in_a_tag(self):
        self.assertEqual(("shop", "bakery x"), self.kind(shop="bakery\nx"))

    def test_no_everyday_place(self):
        for tags in ({"shop": "vacant"}, {"shop": "no"}, {"office": "yes"}, {"amenity": "bench"}, {"tourism": "museum"}, {}):
            self.assertIsNone(osm_places.classify(tags), tags)


class LocalNamesTest(unittest.TestCase):
    def names(self, *items):
        return osm_names.places(items, "sk")

    def test_kinds(self):
        for kind, tags in (("field", {"place": "locality"}), ("locality", {"place": "hamlet"}), ("hill", {"natural": "peak"}),
                           ("valley", {"natural": "valley"}), ("terrain", {"natural": "saddle"}),
                           ("water", {"waterway": "stream"}), ("nature", {"boundary": "national_park"}),
                           ("transport", {"aeroway": "aerodrome"})):
            self.assertEqual(kind, osm_names.classify(tags)[0], tags)
        for tags in ({"place": "village"}, {"natural": "tree"}, {"waterway": "ditch"}, {"boundary": "administrative"}):
            self.assertIsNone(osm_names.classify(tags), tags)

    def test_two_valleys_of_one_name_are_two_places(self):
        valley = {"natural": "valley", "name": "Suchá dolina"}
        found, _ = self.names((valley, (4890000, 1720000), (1, 2)), (valley, (4892400, 1720000), (8, 9)),
                              (valley, (4893000, 1720000), (9, 10)))
        self.assertEqual(2, len(found))

    def test_a_stream_in_pieces_is_one_place_on_it(self):
        stream = {"waterway": "stream", "name": "Biela voda"}
        found, report = self.names((stream, (4890000, 1720000), (1, 2)), (stream, (4895000, 1720000), (2, 3)),
                                   (stream, (4900000, 1720000), (3, 4)), (stream, (4950000, 1720000), (8, 9)))
        self.assertEqual([(4895000, 1720000), (4950000, 1720000)], [p.position for p in found])
        self.assertEqual(2, report["local names mapped twice or in pieces"])

    def test_fields_of_one_name_apart_are_two(self):
        field = {"place": "locality", "name": "Dolné lúky"}
        found, _ = self.names((field, (4890000, 1720000), ()), (field, (4890100, 1720000), ()), (field, (4892000, 1720000), ()))
        self.assertEqual(2, len(found))

    def test_a_high_peak_counts_more(self):
        peaks = [({"natural": "peak", "name": name, **more}, (4890000, 1720000), ())
                 for name, more in (("A", {"ele": "2655"}), ("B", {"ele": "cca 700"}), ("C", {}), ("D", {"ele": "1346"}))]
        self.assertEqual([60, 16, 16, 37], [p.rank for p in self.names(*peaks)[0]])


class BorderTest(unittest.TestCase):
    def test_inside_outside_and_in_a_hole(self):
        country = border.Border([[(0, 0), (0, 9000), (9000, 9000), (9000, 0), (0, 0)],
                                 [(3000, 3000), (3000, 5000), (5000, 5000), (5000, 3000), (3000, 3000)]])
        for inside in ((1, 1), (4000, 1000), (8999, 8999), (3000, 2999)):
            self.assertIn(inside, country)
        for outside in ((-1, 1), (4000, 4000), (4000, 9001), (9001, 1), (4000, -1)):
            self.assertNotIn(outside, country)

    def test_an_extract_without_the_country(self):
        with self.assertRaisesRegex(ValueError, "border of DE"):
            border.read(EXTRACT, "DE")


class BuildTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = os.path.join(folder.name, "search.tps")
        date = mock.patch("osm_places.data_date", lambda extract: "2026-12-28")
        date.start()
        self.addCleanup(date.stop)

    def build(self, region="cz", **options):
        report = osm_places.build(region, EXTRACT, self.output, check_size=False, **options)
        return report, *search_pack.read(self.output)

    def test_every_place_once_with_the_best_name(self):
        report, header, places = self.build()
        self.assertEqual([
            ("fuel", "charging_station", "ČEZ", ""), ("fuel", "fuel", "Benzina č. 5", "Orlen"),
            ("fuel", "fuel", "Čerpací stanice", ""), ("stay", "camp_site", "Kemp", ""),
            ("health", "doctors", "MUDr. Nová", ""), ("shop", "supermarket", "Kaufland", ""),
        ], [(p.kind, p.type, p.name, p.brand) for p in places])
        self.assertEqual((5077471, 1421632), places[-1].position)
        self.assertEqual(2, report["mapped twice"])
        self.assertEqual({"name": 4, "brand": 0, "operator": 1, "type": 1},
                         {source: report["named by " + source] for source in ("name", "brand", "operator", "type")})
        self.assertEqual(("cz", "ODbL 1.0", "2026-12-28"),
                         (header["region"], header["licence"], header["sources"][0]["data_date"]))

    def test_slovakia_has_its_own_names_and_the_local_ones_but_nothing_beyond_the_border(self):
        report, header, places = self.build("sk")
        self.assertEqual([
            ("fuel", "Čerpacia stanica"), ("shop", "Potraviny Ľubka"), ("field", "Pod Tŕňom"), ("hill", "Veľký Tŕň"),
            ("locality", "Kopanice"), ("water", "Ľubotínka"), ("water", "Štrkovisko"),
        ], [(p.kind, p.name) for p in places])
        self.assertEqual((2, 5), (report["places"], report["local names"]))
        self.assertEqual(("sk", "SK", "sk", "ODbL 1.0"),
                         tuple(header[key] for key in ("region", "country", "language", "licence")))

    def test_austria_has_german_names_and_its_local_ones(self):
        _, header, places = self.build("at")
        self.assertEqual([("fuel", "Tankstelle"), ("shop", "Bäckerei Groß"), ("hill", "Hoher Bühel")],
                         [(p.kind, p.name) for p in places])
        self.assertEqual(("at", "AT", "de", "ODbL 1.0"),
                         tuple(header[key] for key in ("region", "country", "language", "licence")))

    def test_poland_has_polish_names_and_its_local_ones(self):
        _, header, places = self.build("pl")
        self.assertEqual([("fuel", "Stacja paliw"), ("shop", "Żabka"), ("hill", "Łysa Góra")], [(p.kind, p.name) for p in places])
        self.assertEqual(("pl", "PL", "pl", "ODbL 1.0"),
                         tuple(header[key] for key in ("region", "country", "language", "licence")))

    def test_the_small_extract_has_only_what_the_build_needs(self):
        small = self.output + ".osm.pbf"
        osm_places.select(EXTRACT, small, "sk")
        keys = (*osm_places.KEYS, *osm_names.KEYS)
        for country in ("CZ", "SK", "AT", "PL"):
            self.assertEqual(vars(border.read(EXTRACT, country)), vars(border.read(small, country)))
        everything, selected = list(osm_places.read(EXTRACT, keys)), list(osm_places.read(small, keys))
        self.assertEqual([item for item in everything if "name" in item[0] or osm_places.classify(item[0])], selected)
        self.assertLess(len(selected), len(everything))

    def test_only_the_wanted_groups(self):
        _, _, places = self.build(groups=("shop", "stay"))
        self.assertEqual({"shop", "stay"}, {p.kind for p in places})

    def test_an_extract_with_too_little_leaves_the_last_pack(self):
        with open(self.output, "w", encoding="utf-8") as last:
            last.write("the last pack")
        with self.assertRaisesRegex(ValueError, "too few places"):
            osm_places.build("cz", EXTRACT, self.output)
        with self.assertRaisesRegex(ValueError, "too few places.*local names"):
            osm_places.build("sk", EXTRACT, self.output)
        with open(self.output, encoding="utf-8") as last:
            self.assertEqual("the last pack", last.read())


if __name__ == "__main__":
    unittest.main()
