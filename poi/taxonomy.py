"""Taxonomy v1 of TrackPilot's POIs (ADR-0014 of trackpilot-android): which OpenStreetMap tags make an object a POI
of which categories and types.

The category and type ids are those of `PoiCategory` in the app (`:core:poi`); they are stable and never reused. An
object has one primary category, the first that matches in CATEGORIES order, and may have more (a castle with a
museum is a castle and a museum). Its type is the one of the primary category.
"""

# The order is the taxonomy's: the first matching category is the primary one.
CATEGORIES = (
    "castle", "viewpoint", "cave", "waterfall", "technical", "military", "museum",
    "abandoned", "sacral", "memorial", "historic_site", "peak_rock", "pass_scenic",
)

# Keys of the tags that can make an object a POI; the build reads only objects with one of them.
KEYS = (
    "historic", "tourism", "tower:type", "natural", "waterway", "military", "building", "man_made", "amenity",
    "abandoned:place", "mountain_pass",
)

_CASTLE_RUINS = ("castle", "fort")
_ABANDONED_RUINS = ("village", "settlement")
_CHATEAU_TYPES = ("stately", "palace", "manor")


def _castle(t):
    historic = t.get("historic")
    if historic == "fort":
        return "fort"
    if historic in ("castle", "manor"):
        if t.get("ruins") not in (None, "no") or t.get("castle_type") == "ruins":
            return "ruins"
        if historic == "manor" or t.get("castle_type") in _CHATEAU_TYPES:
            return "chateau"
        return "castle"
    if _castle_ruins(t):
        return "ruins"
    return None


def _castle_ruins(t):
    return t.get("historic") == "ruins" and (t.get("ruins") in _CASTLE_RUINS or "castle_type" in t)


def _abandoned_ruins(t):
    return t.get("historic") == "ruins" and t.get("ruins") in _ABANDONED_RUINS


def _viewpoint(t):
    if t.get("tower:type") == "observation":
        return "observation_tower"
    if t.get("tourism") == "viewpoint":
        return "viewpoint"
    return None


def _cave(t):
    return "cave" if t.get("natural") == "cave_entrance" else None


def _waterfall(t):
    return "waterfall" if t.get("waterway") == "waterfall" or t.get("natural") == "waterfall" else None


def _technical(t):
    historic, man_made = t.get("historic"), t.get("man_made")
    if historic in ("mine", "mine_shaft", "adit") or man_made in ("mineshaft", "adit"):
        return "mine"
    if historic in ("watermill", "windmill", "mill") or man_made in ("watermill", "windmill"):
        return "mill"
    if historic in ("bridge", "aqueduct"):
        return "bridge"
    if historic in ("railway", "locomotive", "industrial"):
        return "industrial"
    return None


def _military(t):
    historic = t.get("historic")
    if t.get("military") == "bunker" or historic == "bunker" or t.get("building") == "bunker":
        return "bunker"
    if historic in ("tank", "cannon", "aircraft"):
        return "exhibit"
    return None


def _museum(t):
    return "museum" if t.get("tourism") == "museum" else None


def _abandoned(t):
    return "village" if "abandoned:place" in t or _abandoned_ruins(t) else None


def _sacral(t):
    historic = t.get("historic")
    if historic in ("wayside_shrine", "wayside_cross", "church", "chapel", "monastery"):
        return historic
    if t.get("amenity") == "place_of_worship":
        return "chapel" if t.get("building") == "chapel" else "church"
    return None


def _memorial(t):
    historic = t.get("historic")
    return historic if historic in ("memorial", "monument") else None


def _historic_site(t):
    historic = t.get("historic")
    if historic == "ruins":
        # Ruins of a castle or of a village belong to those categories only.
        return None if _castle_ruins(t) or _abandoned_ruins(t) else "ruins"
    return historic if historic in ("archaeological_site", "city_gate") else None


def _peak_rock(t):
    natural = t.get("natural")
    return natural if natural in ("peak", "rock", "stone", "arch") else None


def _pass_scenic(t):
    return "pass" if t.get("mountain_pass") == "yes" or t.get("natural") == "saddle" else None


_MATCHERS = (
    ("castle", _castle), ("viewpoint", _viewpoint), ("cave", _cave), ("waterfall", _waterfall),
    ("technical", _technical), ("military", _military), ("museum", _museum), ("abandoned", _abandoned),
    ("sacral", _sacral), ("memorial", _memorial), ("historic_site", _historic_site), ("peak_rock", _peak_rock),
    ("pass_scenic", _pass_scenic),
)
assert tuple(category for category, _ in _MATCHERS) == CATEGORIES


def classify(tags):
    """Every (category, type) the tags give, primary first; empty when the object is no POI of the taxonomy."""
    found = []
    for category, matcher in _MATCHERS:
        kind = matcher(tags)
        if kind:
            found.append((category, kind))
    return found
