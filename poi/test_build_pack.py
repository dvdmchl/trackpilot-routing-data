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
        "facts": {
            "P571": [{"value": "C13"}],
            "P149": [{"item": "Q840829", "labels": {"cs": "renesanční architektura", "en": "Renaissance architecture"}},
                     {"item": "Q176483", "labels": {"en": "Gothic architecture"}}],
            "P2044": [{"value": "492.5", "unit": "m"}],
        },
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

    def test_the_selected_objects_give_the_same_pois(self):
        small = os.path.join(self.dir.name, "selected.osm.pbf")
        build_pack.select(FIXTURE, small)
        self.assertEqual(build_pack.read_pois(FIXTURE), build_pack.read_pois(small))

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
        self.assertEqual(ENTITIES["Q1061919"]["facts"], self.poi("way/24256133")["wikidata"]["facts"])

    def test_a_cache_from_before_the_facts_is_not_used(self):
        cache = os.path.join(self.dir.name, "wikidata.json")
        with open(cache, "w", encoding="utf-8") as old:
            json.dump({"Q1061919": {"labels": {"cs": "Starý název"}}}, old)
        fetch = FakeWikidata()
        self.build(fetch, cache)
        self.assertEqual([4], [len(asked) for asked in fetch.asked])
        self.assertIn("facts", self.poi("way/24256133")["wikidata"])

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

    def test_the_default_label_stands_for_a_language_without_its_own(self):
        def get(_):
            return json.dumps({"entities": {"Q42": {"id": "Q42", "labels": {
                "en": {"language": "en", "value": "D. Adams"}, "mul": {"language": "mul", "value": "Douglas Adams"},
            }}}}).encode()

        found = wikidata.fetch_entities({"Q42"}, get=get, sleep=lambda _: None)
        self.assertEqual({"Q42": {"labels": {"cs": "Douglas Adams", "en": "D. Adams"}}}, found)

    def test_a_date_is_as_precise_as_it_is(self):
        # The cases of the app's WikidataValuesTest.
        for expected, time, precision in [
            ("1348-05-12", "+1348-05-12T00:00:00Z", 11), ("1348-05", "+1348-05-12T00:00:00Z", 10),
            ("1348", "+1348-00-00T00:00:00Z", 9), ("1340s", "+1348-00-00T00:00:00Z", 8),
            ("C14", "+1301-00-00T00:00:00Z", 7), ("C14", "+1400-00-00T00:00:00Z", 7),
            ("1348", "+1348-00-00T00:00:00Z", 11), ("1348-05", "+1348-05-00T00:00:00Z", 11),
            (None, "+1348-00-00T00:00:00Z", 6), (None, "1348", 9), (None, "-0500-00-00T00:00:00Z", 9),
        ]:
            self.assertEqual(expected, wikidata.date_of(time, precision), (time, precision))

    def test_heights_are_in_metres(self):
        metre, foot = "http://www.wikidata.org/entity/Q11573", "http://www.wikidata.org/entity/Q3710"
        for expected, amount, unit in [("298", "+298", metre), ("300", "+300", metre), ("45.5", "+45.50", metre),
                                       ("30.48", "+100", foot), (None, "+3", "1")]:
            self.assertEqual(expected, wikidata.metres_of(amount, unit), (amount, unit))

    def test_facts_with_the_labels_of_linked_items(self):
        def claim(value, rank="normal"):
            return {"rank": rank, "mainsnak": {"snaktype": "value", "datavalue": {"value": value}}}

        def year(number, rank="normal", precision=9):
            return claim({"time": f"+{number}-00-00T00:00:00Z", "precision": precision}, rank)

        def item(qid):
            return claim({"id": qid})

        castle = {"id": "Q1", "claims": {
            # The style first: the order of the facts is that of the app's live adapter.
            "P149": [item("Q11"), item("Q12"), item("Q11")],
            "P84": [item("Q13"), item("Q14")],
            "P571": [year(1300), year(1310, "preferred"), year(1320, "deprecated")],
            "P576": [year(1000, precision=6)],
            "P2048": [{"rank": "normal", "mainsnak": {"snaktype": "somevalue"}},
                      claim({"amount": "+100", "unit": "http://www.wikidata.org/entity/Q3710"})],
            "P856": [claim("https://example.org/")],
        }}
        labels = {"Q11": {"cs": {"value": "gotika"}, "en": {"value": "Gothic"}}, "Q12": {"en": {"value": "Baroque"}},
                  "Q13": {"cs": {"value": "Jan Bílek"}}, "Q14": {"en": {"value": " "}}}
        urls = []

        def get(url):
            urls.append(url)
            if "claims" in url:
                # Without statements, Wikidata writes an empty list.
                return json.dumps({"entities": {"Q1": castle, "Q2": {"id": "Q2", "claims": []}}}).encode()
            return json.dumps({"entities": {q: {"id": q, "labels": found} for q, found in labels.items()}}).encode()

        found = wikidata.fetch_entities({"Q1", "Q2"}, get=get, sleep=lambda _: None)

        self.assertEqual({"facts": {
            "P571": [{"value": "1310"}],
            "P84": [{"item": "Q13", "labels": {"cs": "Jan Bílek"}}],
            "P149": [{"item": "Q11", "labels": {"cs": "gotika", "en": "Gothic"}},
                     {"item": "Q12", "labels": {"en": "Baroque"}}],
            "P2048": [{"value": "30.48", "unit": "m"}],
        }}, found["Q1"])
        self.assertEqual(["P571", "P84", "P149", "P2048"], list(found["Q1"]["facts"]))
        self.assertEqual({}, found["Q2"])
        self.assertEqual(2, len(urls))
        self.assertIn("ids=Q11%7CQ12%7CQ13%7CQ14", urls[1])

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
