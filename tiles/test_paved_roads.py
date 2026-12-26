import tempfile
import unittest
from pathlib import Path

import osmium

from paved_roads import clean, without_mtb_scale

EXTRACT = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="1" version="1" lat="50.8011960" lon="14.4367022"/>
  <node id="2" version="1" lat="50.8011153" lon="14.4367151"><tag k="mtb:scale" v="0"/></node>
  <way id="1" version="1"><nd ref="1"/><nd ref="2"/>
    <tag k="highway" v="primary"/><tag k="surface" v="asphalt"/><tag k="mtb:scale" v="0"/><tag k="ref" v="13"/></way>
  <way id="2" version="1"><nd ref="1"/><nd ref="2"/>
    <tag k="highway" v="track"/><tag k="surface" v="asphalt"/><tag k="mtb:scale" v="0"/></way>
  <way id="3" version="1"><nd ref="1"/><nd ref="2"/><tag k="highway" v="residential"/></way>
  <relation id="1" version="1"><member type="way" ref="1" role=""/><tag k="mtb:scale" v="1"/></relation>
</osm>
"""


class PavedRoadsTest(unittest.TestCase):
    def test_a_paved_road_loses_its_mountain_bike_difficulty(self):
        tags = {"highway": "tertiary", "surface": "asphalt", "mtb:scale": "1", "mtb:scale:uphill": "0", "name": "A"}
        self.assertEqual({"highway": "tertiary", "surface": "asphalt", "name": "A"}, without_mtb_scale(tags))

    def test_other_ways_stay_as_they_are(self):
        for tags in (
            {"highway": "path", "surface": "asphalt", "mtb:scale": "1"},
            {"highway": "track", "surface": "asphalt", "mtb:scale": "1"},
            {"highway": "unclassified", "surface": "gravel", "mtb:scale": "1"},
            {"highway": "unclassified", "mtb:scale": "1"},
            {"highway": "unclassified", "surface": "asphalt"},
        ):
            self.assertIsNone(without_mtb_scale(tags), tags)

    def test_the_extract_is_copied_whole_and_in_order(self):
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory, "in.osm"), Path(directory, "out.osm.pbf")
            source.write_text(EXTRACT, encoding="utf-8")

            self.assertEqual(1, clean(str(source), str(target)))

            before = [self.describe(entity) for entity in osmium.FileProcessor(str(source))]
            after = [self.describe(entity) for entity in osmium.FileProcessor(str(target))]
        expected = [
            (kind, id_, {k: v for k, v in tags.items() if k != "mtb:scale"} if (kind, id_) == ("w", 1) else tags, refs)
            for kind, id_, tags, refs in before
        ]
        self.assertEqual(["n", "n", "w", "w", "w", "r"], [entity[0] for entity in after])
        self.assertEqual(expected, after)

    @staticmethod
    def describe(entity):
        refs = [node.ref for node in entity.nodes] if entity.is_way() else []
        return entity.type_str(), entity.id, dict(entity.tags), refs


if __name__ == "__main__":
    unittest.main()
