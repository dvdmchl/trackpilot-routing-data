"""The pack build on a tiny extract (fixture.osm), with Wikidata's answers faked."""
import gzip
import json
import os
import tempfile
import unittest

import build_pack
import wikidata

FIXTURE = os.path.join(os.path.dirname(__file__), "testdata", "fixture.osm")
TIMESTAMP = "2026-12-14T20:21:22Z"

ENTITIES = {
    "Q1061919": {
        "labels": {"cs": "Státní hrad a zámek Český Krumlov", "en": "Český Krumlov Castle"},
        "descriptions": {"cs": "hrad a zámek v Českém Krumlově", "en": "castle in Český Krumlov"},
        "articles": {"cs": "Český Krumlov (hrad a zámek)", "en": "Český Krumlov Castle"},
    },
    "Q2665347": {"labels": {"cs": "Žebrák"}, "articles": {"cs": "Žebrák (hrad)"}},
    "Q12345678": {"labels": {"cs": "Kožová hora"}},
}


class FakeWikidata:
    def __init__(self):
        self.asked = []

    def __call__(self, qids):
        self.asked.append(set(qids))
        return {qid: ENTITIES[qid] for qid in qids if qid in ENTITIES}


class BuildPackTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.output = os.path.join(self.dir.name, "pois.jsonl.gz")

    def tearDown(self):
        self.dir.cleanup()

    def build(self, fetch=None, cache=None):
        return build_pack.build("cz", FIXTURE, self.output, cache=cache, timestamp=TIMESTAMP,
                                fetch=fetch or FakeWikidata())

    def lines(self):
        with gzip.open(self.output, "rt", encoding="utf-8", newline="") as pack:
            text = pack.read()
        self.assertTrue(text.endswith("\n"))
        self.assertNotIn("\r", text)
        return [json.loads(line) for line in text.splitlines()]

    def test_header(self):
        self.build()
        header = self.lines()[0]
        self.assertEqual({
            "format": "trackpilot-poi-pack", "version": 1, "region": "cz", "osm_timestamp": TIMESTAMP,
            "licence": "ODbL 1.0", "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/",
            "attribution": "© OpenStreetMap contributors", "attribution_url": "https://www.openstreetmap.org/copyright",
            "source": "https://github.com/dvdmchl/trackpilot-routing-data", "count": 8,
        }, header)

    def test_pois_of_every_kind_of_object_in_reference_order(self):
        self.assertEqual(8, self.build())
        pois = self.lines()[1:]
        self.assertEqual(
            ["node/1001", "node/1002", "node/1003", "node/1004", "node/1005", "way/502", "way/24256133",
             "relation/9001"],
            [p["osm"] for p in pois],
        )
        self.assertNotIn("node/1006", [p["osm"] for p in pois])
        self.assertNotIn("relation/9002", [p["osm"] for p in pois])

    def poi(self, ref):
        return next(p for p in self.lines()[1:] if p["osm"] == ref)

    def test_castle_area_with_museum_and_wikidata(self):
        self.build()
        self.assertEqual({
            "osm": "way/24256133", "lat": 48.8125, "lon": 14.3155, "bounds": [48.8105, 14.3115, 48.8145, 14.3195],
            "category": "castle", "categories": ["castle", "museum"], "type": "chateau",
            "names": {"name": "Státní hrad a zámek Český Krumlov", "name:en": "Český Krumlov Castle"},
            "tags": {"wikipedia": "cs:Český Krumlov (hrad a zámek)", "website": "https://www.zamek-ceskykrumlov.cz/",
                     "fee": "yes"},
            "wikidata": {"id": "Q1061919"} | ENTITIES["Q1061919"],
        }, self.poi("way/24256133"))

    def test_ruins_with_other_tags(self):
        self.build()
        castle = self.poi("node/1001")
        self.assertEqual(("castle", ["castle"], "ruins"), (castle["category"], castle["categories"], castle["type"]))
        self.assertEqual({"id": "Q2665347", "labels": {"cs": "Žebrák"}, "articles": {"cs": "Žebrák (hrad)"}},
                         castle["wikidata"])
        chapel = self.poi("node/1002")
        self.assertEqual(("viewpoint", ["viewpoint", "historic_site"], "viewpoint"),
                         (chapel["category"], chapel["categories"], chapel["type"]))
        village = self.poi("node/1003")
        self.assertEqual(("abandoned", ["abandoned"], "village"),
                         (village["category"], village["categories"], village["type"]))

    def test_unnamed_poi_without_wikidata_has_only_the_required_fields(self):
        self.build()
        self.assertEqual({"osm": "node/1004", "lat": 49.6001, "lon": 15.2001, "category": "sacral",
                          "categories": ["sacral"], "type": "wayside_cross"}, self.poi("node/1004"))

    def test_multipolygon_and_open_way(self):
        self.build()
        church = self.poi("relation/9001")
        self.assertEqual(("sacral", "church", [50.0001, 15.0001, 50.0011, 15.0011], 50.0006, 15.0006),
                         (church["category"], church["type"], church["bounds"], church["lat"], church["lon"]))
        # The first id of a list; an item Wikidata does not know keeps only its id.
        self.assertEqual({"id": "Q99999999"}, church["wikidata"])
        bridge = self.poi("way/502")
        self.assertEqual(("technical", "bridge"), (bridge["category"], bridge["type"]))
        # A blank name is left out.
        self.assertEqual({"name": "Karlův most"}, bridge["names"])

    def test_wikidata_cache_asks_only_for_missing_items(self):
        cache = os.path.join(self.dir.name, "wikidata.json")
        first = FakeWikidata()
        self.build(first, cache)
        self.assertEqual([{"Q1061919", "Q2665347", "Q12345678", "Q99999999"}], first.asked)
        again = FakeWikidata()
        self.build(again, cache)
        self.assertEqual([], again.asked)
        self.assertEqual({"id": "Q99999999"}, self.poi("relation/9001")["wikidata"])

    def test_same_input_gives_the_same_bytes(self):
        self.build()
        with open(self.output, "rb") as first:
            before = first.read()
        self.build()
        with open(self.output, "rb") as second:
            self.assertEqual(before, second.read())

    def test_refuses_an_invalid_region(self):
        with self.assertRaises(ValueError):
            build_pack.build("CZ!", FIXTURE, self.output, timestamp=TIMESTAMP, fetch=FakeWikidata())


class WikidataTest(unittest.TestCase):
    def test_fields_batches_and_redirects(self):
        urls = []

        def get(url):
            urls.append(url)
            return json.dumps({"entities": {
                "Q1": {"id": "Q1", "labels": {"cs": {"language": "cs", "value": "Hrad"},
                                               "de": {"language": "de", "value": "Burg"}},
                       "descriptions": {"en": {"language": "en", "value": " "}},
                       "sitelinks": {"cswiki": {"site": "cswiki", "title": "Hrad"}}},
                "Q2": {"id": "Q2", "missing": ""},
                "Q3": {"id": "Q4", "redirects": {"from": "Q3", "to": "Q4"},
                       "labels": {"en": {"language": "en", "value": "Castle"}}},
            }}).encode()

        sleeps = []
        found = wikidata.fetch_entities({"Q1", "Q2", "Q3"}, get=get, sleep=sleeps.append)
        self.assertEqual({"Q1": {"labels": {"cs": "Hrad"}, "articles": {"cs": "Hrad"}},
                          "Q3": {"labels": {"en": "Castle"}}}, found)
        self.assertEqual(1, len(urls))
        self.assertIn("ids=Q1%7CQ2%7CQ3", urls[0])
        self.assertEqual([1.0], sleeps)

    def test_fifty_items_per_request(self):
        urls = []

        def get(url):
            urls.append(url)
            return b'{"entities": {}}'

        wikidata.fetch_entities({f"Q{i}" for i in range(1, 121)}, get=get, sleep=lambda _: None)
        self.assertEqual(3, len(urls))

    def test_a_long_replica_lag_is_waited_out_and_other_errors_end_the_build(self):
        answers = [b'{"error": {"code": "maxlag"}}'] * 12 + [b'{"entities": {}}']
        sleeps = []
        wikidata.fetch_entities({"Q1"}, get=lambda url: answers.pop(0), sleep=sleeps.append)
        self.assertEqual([5, 10, 20, 40, 80, 160] + [300] * 6 + [1.0], sleeps)

        def failing(url):
            return b'{"error": {"code": "badvalue"}}'

        with self.assertRaises(RuntimeError):
            wikidata.fetch_entities({"Q1"}, get=failing, sleep=lambda _: None)


if __name__ == "__main__":
    unittest.main()
