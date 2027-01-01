"""Downloads and reads the addresses of a country from Overture Maps (trackpilot-android #258).

Only the rows of the country are read from the GeoParquet files in the public bucket, not all 475 million addresses. The bucket
keeps a release for about two months, so the newest one is looked up. Needs duckdb (pip install duckdb==2.0.1).
"""
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ElementTree

BUCKET = "overturemaps-us-west-2"
AWS_REGION = "us-west-2"
RELEASES = f"https://{BUCKET}.s3.{AWS_REGION}.amazonaws.com/?list-type=2&prefix=release/&delimiter=/"
USER_AGENT = "TrackPilotSearchBuild/1.0 (https://github.com/dvdmchl/trackpilot-routing-data)"
NAME = "overture"


def newest_release(listing):
    """The newest release, such as `2026-12-16.0`, in the bucket's list of the folder release/."""
    keys = [element.text or "" for element in ElementTree.fromstring(listing).iter() if element.tag.endswith("}Prefix")]
    found = [match for key in keys if (match := re.fullmatch(r"release/(\d{4}-\d{2}-\d{2})\.(\d+)/", key))]
    if not found:
        raise ValueError("The bucket of Overture Maps lists no release")
    newest = max(found, key=lambda match: (match[1], int(match[2])))
    return f"{newest[1]}.{newest[2]}"


def _connect():
    import duckdb  # Here, so that Czechia can be built without it.

    db = duckdb.connect()
    db.execute("SET threads = 4")
    return db


def download(country, bounds, folder):
    """Writes overture.parquet with the addresses of the country (ISO 3166-1) within the bounds, and overture.json."""
    request = urllib.request.Request(RELEASES, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as answer:
        release = newest_release(answer.read())
    source = f"s3://{BUCKET}/release/{release}/theme=addresses/type=address/*"
    south, north, west, east = bounds
    target = os.path.join(folder, NAME + ".parquet")
    db = _connect()
    try:
        db.execute(f"INSTALL httpfs; LOAD httpfs; INSTALL spatial; LOAD spatial; SET s3_region = '{AWS_REGION}'")
        # The bounds let DuckDB skip nearly all of the files.
        db.execute(f"""
            COPY (SELECT number, street, postcode, address_levels, ST_Y(geometry) AS lat, ST_X(geometry) AS lon,
                         sources[1].update_time AS source_date
                  FROM read_parquet('{source}')
                  WHERE country = ? AND bbox.xmin > ? AND bbox.xmax < ? AND bbox.ymin > ? AND bbox.ymax < ?
                  ORDER BY address_levels, street, number, lat, lon)
            TO '{target.replace("'", "''")}' (FORMAT parquet)""", [country, west, east, south, north])
    finally:
        db.close()
    about = {"url": source, "size": os.path.getsize(target), "updated": release}
    with open(os.path.join(folder, NAME + ".json"), "w", encoding="utf-8") as out:
        json.dump(about, out)
    return about


def source_date(path):
    """The day on which Overture Maps read the newest address from its source, such as `2026-12-08`."""
    db = _connect()
    try:
        return (db.execute("SELECT max(source_date) FROM read_parquet(?)", [path]).fetchone()[0] or "")[:10]
    finally:
        db.close()


def _text(name):
    """The name without double spaces. The addresses of a place share one string, or those of Poland would not fit in memory."""
    return sys.intern(" ".join((name or "").split()))


def read(path):
    """(region, municipality, part, street, number, postcode, lat, lon) of every address; without a part or street it is ""."""
    db = _connect()
    try:
        rows = db.execute("SELECT address_levels, street, number, postcode, lat, lon FROM read_parquet(?)", [path])
        while chunk := rows.fetchmany(100_000):
            for levels, street, number, postcode, lat, lon in chunk:
                names = [_text(level["value"]) for level in levels] + [""] * 3
                yield (*names[:3], _text(street), (number or "").strip(), postcode and sys.intern(postcode), lat, lon)
    finally:
        db.close()
