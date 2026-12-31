"""The border of a country in an OpenStreetMap extract (trackpilot-android #258). The extracts reach some kilometres into the
neighbours: without this a shop at the border would be in the packs of both countries."""
import collections

# The edges are looked up by strips of 1/100 degree, so that a point is compared with a few of them only.
STRIP = 1_000


class Border:
    def __init__(self, rings):
        """`rings` are closed lists of positions (lat, lon) in 1e-5 degree; a hole or an exclave is just another ring."""
        self._edges = collections.defaultdict(list)
        for ring in rings:
            for a, b in zip(ring, ring[1:]):
                if a[0] != b[0]:
                    low, high = min(a, b), max(a, b)
                    for strip in range(low[0] // STRIP, high[0] // STRIP + 1):
                        self._edges[strip].append((low, high))

    def __contains__(self, position):
        lat, lon = position
        crossed = 0
        for low, high in self._edges.get(lat // STRIP, ()):
            if low[0] <= lat < high[0]:
                crossed += lon < low[1] + (lat - low[0]) * (high[1] - low[1]) / (high[0] - low[0])
        return crossed % 2 == 1


def read(extract, country):
    """The border of the country (ISO 3166-1) in the extract, which has to have all of it."""
    import osmium  # Here, as in osm_places.py.

    of_country = osmium.filter.TagFilter(("ISO3166-1", country))
    rings = []
    for item in osmium.FileProcessor(extract).with_locations().with_areas(of_country).with_filter(of_country):
        if item.is_area() and item.tags.get("admin_level") == "2":
            for outer in item.outer_rings():
                for ring in (outer, *item.inner_rings(outer)):
                    rings.append([(round(node.lat * 1e5), round(node.lon * 1e5)) for node in ring])
    if not rings:
        raise ValueError(f"The extract does not have the whole border of {country}")
    return Border(rings)
