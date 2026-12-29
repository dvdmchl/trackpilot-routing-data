"""Builds the search pack `search.tps` of a region (trackpilot-android #278, ADR-0020).

    python build_search.py --region cz --sources work --output search.tps [--report report.json]

`work` holds what feeds.py downloads: ruian.zip and geonames.zip with their .json. The build fails, and writes nothing,
when a source is incomplete or has changed its form. The finished pack is unpacked again and compared with the source.
"""
import argparse
import json
import os
import sys

import czechia
import search_pack

REGIONS = {"cz": czechia}


def build(region, sources, output, check_size=True):
    module = REGIONS[region]
    files = {}
    for key in module.SOURCES:
        with open(os.path.join(sources, key + ".json"), encoding="utf-8") as about:
            files[key] = json.load(about)
    places, report = module.places(*(os.path.join(sources, key + ".zip") for key in module.SOURCES),
                                   module.EXPECTED if check_size else None)
    header = {"region": region, **module.HEADER, "sources": [
        {"name": name, "url": url, "data_date": files[key]["updated"][:10]} for key, (name, url) in module.SOURCES.items()]}
    draft = output + ".draft"
    try:
        search_pack.write(draft, header, places)
        _, again = search_pack.read(draft)
        counted = {
            "house numbers": sum(len(p.numbers) for p in again),
            "house numbers without a position": sum(n.position is None for p in again for n in p.numbers),
            "municipalities": sum(p.kind == "municipality" for p in again), "parts": sum(p.kind == "part" for p in again),
            "streets": sum(p.kind == "street" for p in again), "places": len(again),
        }
        wrong = {what: (count, report[what]) for what, count in counted.items() if count != report[what]}
        if wrong:
            raise ValueError(f"The pack does not hold what the sources have (pack, source): {wrong}")
        os.replace(draft, output)
    finally:
        if os.path.exists(draft):
            os.remove(draft)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", required=True, choices=sorted(REGIONS))
    parser.add_argument("--sources", required=True, help="folder with the downloaded sources")
    parser.add_argument("--output", required=True, help="the pack to write (search.tps)")
    parser.add_argument("--report", help="JSON file for the counts")
    args = parser.parse_args(argv)
    report = build(args.region, args.sources, args.output)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as out:
            json.dump(report, out, ensure_ascii=False, indent=1)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"Wrote {args.output} ({os.path.getsize(args.output)} bytes)")


if __name__ == "__main__":
    sys.exit(main())
