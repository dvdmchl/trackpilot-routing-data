"""Builds the search pack `search.tps` of a region (trackpilot-android #278, ADR-0020).

    python build_search.py --region cz --sources work --download
    python build_search.py --region cz --sources work --output search.tps [--report report.json] [--notes notes.txt]

The first downloads the sources of the region into `work`, each with a .json that says how old it is. The second builds the
pack. It fails, and writes nothing, when a source is incomplete or has changed its form. The finished pack is unpacked again
and compared with the source.
"""
import argparse
import json
import os
import sys

import austria
import czechia
import poland
import search_pack
import slovakia

REGIONS = {"cz": czechia, "sk": slovakia, "at": austria, "pl": poland}


def build(region, sources, output, check_size=True):
    module = REGIONS[region]
    files = {}
    for key in module.SOURCES:
        with open(os.path.join(sources, key + ".json"), encoding="utf-8") as about:
            files[key] = json.load(about)
    places, report = module.places(*(os.path.join(sources, key + module.SUFFIX) for key in module.SOURCES),
                                   module.EXPECTED if check_size else None)
    header = {"region": region, **module.HEADER, "sources": [
        {"name": name, "url": url, "data_date": files[key]["updated"][:10]} for key, (name, url) in module.SOURCES.items()]}
    draft = output + ".draft"
    try:
        search_pack.write(draft, header, places)
        del places  # Both copies of a big country would take gigabytes.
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


def notes(name, pack, report):
    """The text of the release with the pack of the region called `name`."""
    header = search_pack.read_header(pack)[0]
    local = f" and {report['local names']} local names" if "local names" in report else ""
    sources = ", ".join(f"{source['name']} ({source['data_date']}, {source['url']})" for source in header["sources"])
    return f"""Addresses of {name} for the offline search of TrackPilot: {report["municipalities"]} municipalities, \
{report["streets"]} streets, {report["house numbers"]} house numbers{local}.

Source: {header["attribution"]}, {header["attribution_url"]} . Made from: {sources}. {header["changes"]}
This pack is available under the licence of its sources, {header["licence"]}: {header["licence_url"]} . Built by
{search_pack.SOURCE}/blob/main/search/build_search.py .
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--region", required=True, choices=sorted(REGIONS))
    parser.add_argument("--sources", required=True, help="folder with the downloaded sources")
    parser.add_argument("--download", action="store_true", help="only download the sources")
    parser.add_argument("--output", help="the pack to write (search.tps)")
    parser.add_argument("--report", help="JSON file for the counts")
    parser.add_argument("--notes", help="text file for the description of the release")
    parser.add_argument("--name", help="the name of the region in the description; its id without it")
    args = parser.parse_args(argv)
    if args.download:
        REGIONS[args.region].download(args.sources)
        return
    if not args.output:
        parser.error("--output is missing")
    report = build(args.region, args.sources, args.output)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as out:
            json.dump(report, out, ensure_ascii=False, indent=1)
    if args.notes:
        with open(args.notes, "w", encoding="utf-8") as out:
            out.write(notes(args.name or args.region, args.output, report))
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print(f"Wrote {args.output} ({os.path.getsize(args.output)} bytes)")


if __name__ == "__main__":
    sys.exit(main())
