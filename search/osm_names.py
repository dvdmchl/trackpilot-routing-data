"""The local names of a country from OpenStreetMap: hills, valleys, fields, woods and waters, and the settlements without an
address of their own (trackpilot-android #258, ADR-0020). For countries that have no better source, unlike Czechia with its
Geonames. They are written by osm_places.py into the same pack as the everyday places, which has the same source and licence.
"""
import collections

from search_pack import Place, metres

# The first key that says something decides.
_KINDS = {
    # Cities, towns and villages are municipalities or parts of the pack with the addresses.
    "place": {"locality": "field", "hamlet": "locality", "isolated_dwelling": "locality", "farm": "locality",
              "suburb": "locality", "quarter": "locality", "neighbourhood": "locality", "borough": "locality",
              "allotments": "locality", "island": "terrain", "islet": "terrain", "region": "area"},
    "natural": {"peak": "hill", "hill": "hill", "volcano": "hill", "valley": "valley", "gorge": "valley", "gully": "valley",
                "mountain_range": "area", "wood": "forest", "water": "water", "spring": "water", "hot_spring": "water",
                "bay": "water", "beach": "water", "wetland": "nature", "grassland": "nature", "heath": "nature",
                "scrub": "nature", "fell": "nature",
                **dict.fromkeys(("ridge", "arete", "saddle", "cliff", "rock", "stone", "bare_rock", "arch", "sinkhole",
                                 "cave_entrance", "scree"), "terrain")},
    # Neither ditches nor drains: nobody rides to them.
    "waterway": {"river": "water", "stream": "water", "canal": "water", "waterfall": "water"},
    "landuse": {"forest": "forest", "meadow": "field", "farmland": "field", "orchard": "field", "vineyard": "field",
                "reservoir": "water", "basin": "water"},
    "boundary": {"national_park": "nature", "protected_area": "nature"},
    "leisure": {"nature_reserve": "nature"},
    "aeroway": {"aerodrome": "transport"},
    "mountain_pass": {"yes": "terrain"},
}
KEYS = tuple(_KINDS)

# As the names of the Geonames, whose size on the map gives 10 to 100.
_RANK = 16
_RANKS = {"river": 50, "mountain_range": 60, "region": 60, "national_park": 50, "aerodrome": 30}
_HIGHEST = 60
# Mapped twice, as a point and as an area.
_SAME_PLACE = 500
# Ways of one stream that do not touch, such as before and after a pond.
_SAME_WATER = 3_000

Named = collections.namedtuple("Named", "kind name rank position ends")


def classify(tags):
    """(kind, value of the tag), or None if it is no local name."""
    for key, kinds in _KINDS.items():
        value = tags.get(key, "")
        if value in kinds:
            return kinds[value], value
    return None


def _rank(value, tags):
    if value != "peak":
        return _RANKS.get(value, _RANK)
    try:
        return max(_RANK, min(_HIGHEST, 10 + round(float(tags.get("ele", "")) / 50)))
    except ValueError:
        return _RANK


def named(tags, language, position, ends=()):
    """The place, or None if it is none or has no name. `ends` are the end points of a line, to join it with the next."""
    what = classify(tags)
    name = " ".join((tags.get("name:" + language) or tags.get("name", "")).split())
    return Named(what[0], name, _rank(what[1], tags), position, ends) if what and name else None


def _joined(group):
    """The places of one kind and name, each as the list of the objects that it is mapped as."""
    whole = []
    for place in group:
        limit = _SAME_WATER if place.kind == "water" else _SAME_PLACE
        near = [other for other in whole if any(
            not set(place.ends).isdisjoint(part.ends)
            or metres(place.position, part.position) < (limit if place.ends and part.ends else _SAME_PLACE)
            for part in other)]
        for other in near:
            whole.remove(other)
        whole.append([place, *(part for other in near for part in other)])
    return whole


def _one(parts):
    """What several objects of one place are shown as: at the one nearest to their middle, which lies on the stream."""
    lat = sum(part.position[0] for part in parts) / len(parts)
    lon = sum(part.position[1] for part in parts) / len(parts)
    centre = min(parts, key=lambda part: (metres(part.position, (lat, lon)), part.position))
    return Place(centre.kind, centre.name, position=centre.position, rank=max(part.rank for part in parts))


def places(items, language):
    """(places, report) of the items of `osm_places.read`."""
    groups, found = collections.defaultdict(list), 0
    for tags, position, ends in items:
        if place := named(tags, language, position, ends):
            groups[place.kind, place.name.casefold()].append(place)
            found += 1
    result = sorted((_one(parts) for group in groups.values() for parts in _joined(group)),
                    key=lambda p: (p.kind, p.name, p.position))
    return result, {"local names": len(result), "local names mapped twice or in pieces": found - len(result)}
