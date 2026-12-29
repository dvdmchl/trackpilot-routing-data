"""The build of the everyday places on a small extract written by hand (testdata/everyday.osm)."""
import os
import tempfile
import unittest
from unittest import mock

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


class BuildTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = os.path.join(folder.name, "search.tps")
        date = mock.patch("osm_places.data_date", lambda extract: "2026-12-28")
        date.start()
        self.addCleanup(date.stop)

    def build(self, **options):
        report = osm_places.build("cz", EXTRACT, self.output, check_size=False, **options)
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

    def test_only_the_wanted_groups(self):
        _, _, places = self.build(groups=("shop", "stay"))
        self.assertEqual({"shop", "stay"}, {p.kind for p in places})

    def test_an_extract_with_too_little_leaves_the_last_pack(self):
        with open(self.output, "w", encoding="utf-8") as last:
            last.write("the last pack")
        with self.assertRaisesRegex(ValueError, "too few places"):
            osm_places.build("cz", EXTRACT, self.output)
        with open(self.output, encoding="utf-8") as last:
            self.assertEqual("the last pack", last.read())


if __name__ == "__main__":
    unittest.main()
