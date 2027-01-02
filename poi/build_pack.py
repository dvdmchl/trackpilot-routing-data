"""Builds the POI pack `pois.jsonl.gz` of a region from a Geofabrik extract (trackpilot-android #194, ADR-0014).

    python build_pack.py --region cz --extract region.osm.pbf --output pois.jsonl.gz [--wikidata-cache wikidata.json]

Reads the objects that taxonomy v1 makes POIs (nodes, ways and multipolygons), adds the labels, descriptions,
Wikipedia article titles (cs, en) and facts of their Wikidata items and writes the pack in the format of
trackpilot-android's docs/architecture/poi-pack-format.md: a header line, then one JSON object per POI, gzipped.

The output depends only on the extract and on Wikidata's answers: the POIs are ordered by OSM reference and the gzip
has no time stamp.
"""
import argparse
import gzip
import json
import os
import re
import sys
import tempfile

import osmium

import taxonomy
import wikidata

FORMAT = "trackpilot-poi-pack"
FORMAT_VERSION = 1
LICENCE = "ODbL 1.0"
LICENCE_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
ATTRIBUTION = "© OpenStreetMap contributors"
ATTRIBUTION_URL = "https://www.openstreetmap.org/copyright"
SOURCE = "https://github.com/dvdmchl/trackpilot-routing-data"

NAME_KEYS = ("name", "name:cs", "name:en")
# Tags a POI keeps: what the detail, the filters and the descriptions read (#143, #149, #154).
KEPT_TAGS = ("wikipedia", "website", "opening_hours", "fee", "ele", "start_date", "inscription", "access",
             "wheelchair", "height")
REGION = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
QID = re.compile(r"Q[1-9][0-9]{0,18}")
# The form of the cache of Wikidata's answers: 2 has the facts (#261). A cache of another one is not used.
CACHE_VERSION = 2
_KIND_ORDER = {"node": 0, "way": 1, "relation": 2}


def qid_of(tags):
    """The first Wikidata id of the wikidata tag, or None."""
    value = (tags.get("wikidata") or "").split(";")[0].strip()
    return value if QID.fullmatch(value) else None


def _bounds(locations):
    locations = [loc for loc in locations if loc.valid()]
    if not locations:
        return None
    lats, lons = [loc.lat for loc in locations], [loc.lon for loc in locations]
    return [round(min(lats), 6), round(min(lons), 6), round(max(lats), 6), round(max(lons), 6)]


def select(extract, output):
    """
    Writes an extract with only the POIs and the nodes and ways of them. To know where the ways are, osmium holds the position
    of every node of a file in memory; for all those of Poland that is more than 10 GB.
    """
    with osmium.BackReferenceWriter(output, extract, overwrite=True) as writer:
        for obj in osmium.FileProcessor(extract).with_filter(osmium.filter.KeyFilter(*taxonomy.KEYS)):
            if taxonomy.classify(dict(obj.tags)):
                writer.add(obj)


def read_pois(extract):
    """{OSM reference: {"osm", "lat", "lon", "bounds"?, "kinds", "tags"}} of every POI of the extract."""
    pois = {}
    keys = osmium.filter.KeyFilter(*taxonomy.KEYS)
    source = osmium.FileProcessor(extract).with_locations().with_areas(keys).with_filter(keys)
    for obj in source:
        tags = dict(obj.tags)
        kinds = taxonomy.classify(tags)
        if not kinds:
            continue
        if obj.is_node():
            if not obj.location.valid():
                continue
            ref, lat, lon, bounds = f"node/{obj.id}", obj.location.lat, obj.location.lon, None
        elif obj.is_way():
            bounds = _bounds(node.location for node in obj.nodes)
            ref = f"way/{obj.id}"
        elif obj.is_area() and not obj.from_way():
            bounds = _bounds(node.location for ring in obj.outer_rings() for node in ring)
            ref = f"relation/{obj.orig_id()}"
        else:
            # Areas made from ways come as the way too; other relations (sites, routes) have no single place.
            continue
        if bounds is not None:
            lat, lon = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
            if bounds[0] == bounds[2] and bounds[1] == bounds[3]:
                bounds = None
        elif not obj.is_node():
            continue
        poi = {"osm": ref, "lat": round(lat, 6), "lon": round(lon, 6), "kinds": kinds, "tags": tags}
        if bounds:
            poi["bounds"] = bounds
        pois[ref] = poi
    return pois


def osm_timestamp(extract):
    """The time of the extract's data (its replication time stamp), as ISO-8601 UTC, or None."""
    reader = osmium.io.Reader(extract, osmium.osm.osm_entity_bits.NOTHING)
    try:
        value = reader.header().get("osmosis_replication_timestamp")
    finally:
        reader.close()
    return value or None


def pack_line(poi, entities):
    """The pack's JSON object of one POI."""
    (category, kind), *_ = poi["kinds"]
    tags = poi["tags"]
    line = {"osm": poi["osm"], "lat": poi["lat"], "lon": poi["lon"]}
    if "bounds" in poi:
        line["bounds"] = poi["bounds"]
    line |= {"category": category, "categories": [c for c, _ in poi["kinds"]], "type": kind}
    names = {k: tags[k].strip() for k in NAME_KEYS if tags.get(k, "").strip()}
    if names:
        line["names"] = names
    kept = {k: tags[k].strip() for k in KEPT_TAGS if tags.get(k, "").strip()}
    if kept:
        line["tags"] = kept
    qid = qid_of(tags)
    if qid:
        line["wikidata"] = {"id": qid} | entities.get(qid, {})
    return line


def _order(ref):
    kind, number = ref.split("/")
    return _KIND_ORDER[kind], int(number)


def write_pack(output, region, timestamp, pois, entities):
    """Writes the pack; returns the number of POIs."""
    header = {
        "format": FORMAT, "version": FORMAT_VERSION, "region": region, "osm_timestamp": timestamp,
        "licence": LICENCE, "licence_url": LICENCE_URL, "attribution": ATTRIBUTION,
        "attribution_url": ATTRIBUTION_URL, "source": SOURCE, "count": len(pois),
    }
    temp = output + ".tmp"
    with open(temp, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as out:
        for row in [header] + [pack_line(pois[ref], entities) for ref in sorted(pois, key=_order)]:
            out.write((json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
    os.replace(temp, output)
    return len(pois)


def load_entities(qids, cache, fetch=wikidata.fetch_entities):
    """The Wikidata fields of qids; with a cache file, only the items missing there are asked for, and it is updated."""
    entities = {}
    if cache and os.path.exists(cache):
        with open(cache, encoding="utf-8") as source:
            stored = json.load(source)
        if stored.get("version") == CACHE_VERSION:
            entities = stored["entities"]
    missing = set(qids) - entities.keys()
    if missing:
        entities |= fetch(missing)
        # Asked for but not on Wikidata (deleted): remembered as empty, so the cache does not ask again.
        entities |= {qid: {} for qid in missing if qid not in entities}
        if cache:
            with open(cache, "w", encoding="utf-8") as out:
                json.dump({"version": CACHE_VERSION, "entities": entities}, out, ensure_ascii=False)
    return {qid: entities[qid] for qid in qids if qid in entities}


def build(region, extract, output, cache=None, timestamp=None, fetch=wikidata.fetch_entities):
    """Builds the pack of region from extract into output; returns the number of POIs."""
    if not REGION.fullmatch(region):
        raise ValueError(f"Invalid region id {region!r}")
    timestamp = timestamp or osm_timestamp(extract)
    if not timestamp:
        raise ValueError("The extract has no replication time stamp; pass --osm-timestamp")
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(output))) as folder:
        small = os.path.join(folder, "selected.osm.pbf")
        select(extract, small)
        pois = read_pois(small)
    print(f"{len(pois)} POIs in {extract}", flush=True)
    qids = {qid for qid in (qid_of(p["tags"]) for p in pois.values()) if qid}
    print(f"{len(qids)} Wikidata items", flush=True)
    entities = load_entities(qids, cache, fetch)
    return write_pack(output, region, timestamp, pois, entities)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", required=True, help="region id, e.g. cz")
    parser.add_argument("--extract", required=True, help="the region's OSM extract (.osm.pbf)")
    parser.add_argument("--output", required=True, help="the pack to write (pois.jsonl.gz)")
    parser.add_argument("--wikidata-cache", help="JSON file of Wikidata answers kept between runs")
    parser.add_argument("--osm-timestamp", help="the data's time when the extract has none (ISO-8601 UTC)")
    args = parser.parse_args(argv)
    count = build(args.region, args.extract, args.output, args.wikidata_cache, args.osm_timestamp)
    print(f"Wrote {count} POIs to {args.output} ({os.path.getsize(args.output)} bytes)")


if __name__ == "__main__":
    sys.exit(main())
