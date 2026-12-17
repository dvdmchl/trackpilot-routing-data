"""The tag mapping of taxonomy v1 on real tag samples of OSM objects in Czechia (ADR-0014)."""
import unittest

from taxonomy import CATEGORIES, classify

# (tags of a real object, expected [(category, type)]), at least one per category and type.
SAMPLES = [
    # castle
    ({"historic": "castle", "castle_type": "defensive", "name": "Karlštejn", "tourism": "attraction"},
     [("castle", "castle")]),
    ({"historic": "castle", "castle_type": "stately", "name": "Zámek Lednice"}, [("castle", "chateau")]),
    ({"historic": "manor", "name": "Tvrz Žumberk"}, [("castle", "chateau")]),
    ({"historic": "castle", "ruins": "yes", "name": "Lichnice"}, [("castle", "ruins")]),
    ({"historic": "castle", "castle_type": "ruins", "name": "Templštejn"}, [("castle", "ruins")]),
    ({"historic": "fort", "name": "Pevnost Dobrošov"}, [("castle", "fort")]),
    ({"historic": "ruins", "ruins": "castle", "name": "Hrad Okoř"}, [("castle", "ruins")]),
    ({"historic": "ruins", "ruins": "fort", "name": "Šance"}, [("castle", "ruins")]),
    ({"historic": "ruins", "castle_type": "defensive", "name": "Zřícenina hradu Lopata"}, [("castle", "ruins")]),
    # viewpoint
    ({"tourism": "viewpoint", "name": "Vyhlídka Máminka"}, [("viewpoint", "viewpoint")]),
    ({"man_made": "tower", "tower:type": "observation", "tourism": "viewpoint", "name": "Rozhledna Bára"},
     [("viewpoint", "observation_tower")]),
    # cave
    ({"natural": "cave_entrance", "name": "Koněpruské jeskyně", "fee": "yes"}, [("cave", "cave")]),
    # waterfall
    ({"waterway": "waterfall", "name": "Pančavský vodopád"}, [("waterfall", "waterfall")]),
    ({"natural": "waterfall", "name": "Mumlavský vodopád"}, [("waterfall", "waterfall")]),
    # technical
    ({"historic": "mine", "name": "Důl Jeroným"}, [("technical", "mine")]),
    ({"historic": "adit", "name": "Štola Starý Martin"}, [("technical", "mine")]),
    ({"man_made": "mineshaft", "name": "Jáma Anselm"}, [("technical", "mine")]),
    ({"historic": "watermill", "name": "Mlýn Hoffmanka"}, [("technical", "mill")]),
    ({"man_made": "windmill", "name": "Větrný mlýn Ruprechtov"}, [("technical", "mill")]),
    ({"historic": "bridge", "name": "Karlův most"}, [("technical", "bridge")]),
    ({"historic": "aqueduct", "name": "Akvadukt"}, [("technical", "bridge")]),
    ({"historic": "locomotive", "name": "Parní lokomotiva 434.2186"}, [("technical", "industrial")]),
    ({"historic": "industrial", "name": "Vysoká pec Josefovské údolí"}, [("technical", "industrial")]),
    # military
    ({"military": "bunker", "bunker_type": "pillbox", "name": "K-S 14 U cihelny"}, [("military", "bunker")]),
    ({"historic": "bunker"}, [("military", "bunker")]),
    ({"building": "bunker", "name": "Řopík"}, [("military", "bunker")]),
    ({"historic": "tank", "name": "Tank T-34"}, [("military", "exhibit")]),
    ({"historic": "aircraft", "name": "MiG-21"}, [("military", "exhibit")]),
    # museum
    ({"tourism": "museum", "name": "Technické muzeum v Brně"}, [("museum", "museum")]),
    # abandoned
    ({"abandoned:place": "village", "name": "Pustý Žibřid"}, [("abandoned", "village")]),
    ({"historic": "ruins", "ruins": "village", "name": "Zaniklá obec Zhůří"}, [("abandoned", "village")]),
    ({"historic": "ruins", "ruins": "settlement", "name": "Zaniklá osada"}, [("abandoned", "village")]),
    # sacral
    ({"historic": "wayside_cross", "material": "stone"}, [("sacral", "wayside_cross")]),
    ({"historic": "wayside_shrine", "name": "Boží muka"}, [("sacral", "wayside_shrine")]),
    ({"historic": "chapel", "name": "Kaple sv. Anny"}, [("sacral", "chapel")]),
    ({"historic": "monastery", "name": "Klášter Zlatá Koruna"}, [("sacral", "monastery")]),
    ({"amenity": "place_of_worship", "religion": "christian", "building": "church", "name": "Kostel sv. Jakuba"},
     [("sacral", "church")]),
    ({"amenity": "place_of_worship", "religion": "christian", "building": "chapel", "name": "Kaple"},
     [("sacral", "chapel")]),
    ({"historic": "church", "amenity": "place_of_worship", "name": "Kostel sv. Mikuláše"}, [("sacral", "church")]),
    # memorial
    ({"historic": "memorial", "memorial": "war_memorial", "name": "Pomník padlým"}, [("memorial", "memorial")]),
    ({"historic": "monument", "name": "Mohyla míru"}, [("memorial", "monument")]),
    # historic_site
    ({"historic": "ruins", "name": "Zřícenina kostela sv. Jana"}, [("historic_site", "ruins")]),
    ({"historic": "archaeological_site", "site_type": "fortification", "name": "Hradiště Závist"},
     [("historic_site", "archaeological_site")]),
    ({"historic": "city_gate", "name": "Prašná brána"}, [("historic_site", "city_gate")]),
    # peak_rock
    ({"natural": "peak", "ele": "1603", "name": "Sněžka"}, [("peak_rock", "peak")]),
    ({"natural": "rock", "name": "Pravčická brána"}, [("peak_rock", "rock")]),
    ({"natural": "stone", "name": "Čertův kámen"}, [("peak_rock", "stone")]),
    ({"natural": "arch", "name": "Pravčická brána"}, [("peak_rock", "arch")]),
    # pass_scenic
    ({"mountain_pass": "yes", "highway": "primary", "name": "Pustevny"}, [("pass_scenic", "pass")]),
    ({"natural": "saddle", "name": "Sedlo pod Smrkem"}, [("pass_scenic", "pass")]),
]

# Objects with tags of more than one category: the first in taxonomy order is the primary one.
SEVERAL = [
    ({"historic": "castle", "castle_type": "stately", "tourism": "museum", "name": "Zámek Český Krumlov"},
     [("castle", "chateau"), ("museum", "museum")]),
    ({"historic": "ruins", "ruins": "castle", "tourism": "viewpoint", "name": "Zřícenina hradu Hus"},
     [("castle", "ruins"), ("viewpoint", "viewpoint")]),
    ({"historic": "ruins", "ruins": "chapel", "tourism": "viewpoint", "name": "Kaple"},
     [("viewpoint", "viewpoint"), ("historic_site", "ruins")]),
    ({"historic": "ruins", "ruins": "church", "amenity": "place_of_worship", "name": "Kostel"},
     [("sacral", "church"), ("historic_site", "ruins")]),
    ({"historic": "ruins", "abandoned:place": "village", "name": "Zaniklá obec"},
     [("abandoned", "village"), ("historic_site", "ruins")]),
    ({"historic": "ruins", "ruins": "village", "abandoned:place": "village", "name": "Zaniklá obec Jedlová"},
     [("abandoned", "village")]),
    ({"historic": "mine", "tourism": "museum", "name": "Hornické muzeum Příbram"},
     [("technical", "mine"), ("museum", "museum")]),
    ({"military": "bunker", "tourism": "museum", "name": "Pěchotní srub Hanička"},
     [("military", "bunker"), ("museum", "museum")]),
    ({"natural": "peak", "tower:type": "observation", "tourism": "viewpoint", "name": "Ještěd"},
     [("viewpoint", "observation_tower"), ("peak_rock", "peak")]),
    ({"natural": "rock", "tourism": "viewpoint", "name": "Mariina vyhlídka"},
     [("viewpoint", "viewpoint"), ("peak_rock", "rock")]),
    ({"natural": "peak", "historic": "memorial", "name": "Kříž na vrcholu"},
     [("memorial", "memorial"), ("peak_rock", "peak")]),
]

NOT_POIS = [
    {"place": "locality", "name": "U Lesa"},
    {"amenity": "bench"},
    {"historic": "boundary_stone"},
    {"tourism": "attraction", "name": "Atrakce"},
    {"man_made": "tower", "tower:type": "communication"},
    {"natural": "wood", "name": "Les"},
    {"mountain_pass": "no", "highway": "track"},
    {"highway": "secondary", "scenic": "yes"},
]


class TaxonomyTest(unittest.TestCase):
    def test_samples(self):
        for tags, expected in SAMPLES + SEVERAL:
            with self.subTest(tags=tags):
                self.assertEqual(expected, classify(tags))

    def test_every_category_and_type_has_a_sample(self):
        found = {kind for _, kinds in SAMPLES for kind in kinds}
        types = {
            "castle": {"castle", "chateau", "ruins", "fort"}, "viewpoint": {"viewpoint", "observation_tower"},
            "cave": {"cave"}, "waterfall": {"waterfall"}, "technical": {"mine", "mill", "bridge", "industrial"},
            "military": {"bunker", "exhibit"}, "museum": {"museum"}, "abandoned": {"village"},
            "sacral": {"church", "chapel", "monastery", "wayside_shrine", "wayside_cross"},
            "memorial": {"memorial", "monument"}, "historic_site": {"ruins", "archaeological_site", "city_gate"},
            "peak_rock": {"peak", "rock", "stone", "arch"}, "pass_scenic": {"pass"},
        }
        self.assertEqual(set(CATEGORIES), set(types))
        self.assertEqual({(c, t) for c, kinds in types.items() for t in kinds}, found)

    def test_other_objects_are_no_pois(self):
        for tags in NOT_POIS:
            with self.subTest(tags=tags):
                self.assertEqual([], classify(tags))


if __name__ == "__main__":
    unittest.main()
