"""Finds and downloads the newest file of an ATOM feed of the ČÚZK.

    python feeds.py ruian <folder>      # writes ruian.zip and ruian.json
    python feeds.py geonames <folder>
"""
import json
import os
import shutil
import sys
import urllib.request
import xml.etree.ElementTree as ElementTree
import zipfile

USER_AGENT = "TrackPilotSearchBuild/1.0 (https://github.com/dvdmchl/trackpilot-routing-data)"
ATOM = "{http://www.w3.org/2005/Atom}"
# Service feed and the part of the link that picks the file. Geonames only in S-JTSK (EPSG 5514): in the ETRS89 edition of
# December 2026 every point lies about 117 m to the north-east.
FEEDS = {
    "ruian": ("https://atom.cuzk.gov.cz/RUIAN-CSV-ADR-ST/RUIAN-CSV-ADR-ST.xml", "_OB_ADR_csv.zip"),
    "geonames": ("https://atom.cuzk.gov.cz/GEONAMES-GPKG/GEONAMES-GPKG.xml", "GEONAMES-5514-gpkg"),
}


def dataset_feed(service):
    """The link of the dataset feed in the service feed."""
    entry = ElementTree.fromstring(service).find(ATOM + "entry")
    links = [] if entry is None else [link.get("href") for link in entry.findall(ATOM + "link")
                                      if link.get("rel") == "alternate"]
    if not links:
        raise ValueError("The service feed names no dataset")
    return links[0]


def newest_file(dataset, wanted):
    """{"url", "size", "updated"} of the newest file of the dataset feed whose link contains `wanted`."""
    found = []
    for entry in ElementTree.fromstring(dataset).findall(ATOM + "entry"):
        for link in entry.findall(ATOM + "link"):
            if link.get("rel") == "alternate" and wanted in link.get("href", ""):
                found.append((entry.findtext(ATOM + "updated") or "", link.get("href"), int(link.get("length") or 0)))
    if not found:
        raise ValueError(f"The dataset feed has no file with {wanted!r}")
    updated, url, size = max(found)
    return {"url": url, "size": size, "updated": updated}


def _open(url):
    if not url.startswith("https://"):
        raise ValueError(f"Not an https link: {url}")
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=120)


def download(name, folder):
    service, wanted = FEEDS[name]
    with _open(service) as answer:
        dataset = dataset_feed(answer.read())
    with _open(dataset) as answer:
        file = newest_file(answer.read(), wanted)
    target = os.path.join(folder, name + ".zip")
    with _open(file["url"]) as answer, open(target, "wb") as out:
        shutil.copyfileobj(answer, out)
    if file["size"] and os.path.getsize(target) != file["size"]:
        raise ValueError(f"{file['url']}: {os.path.getsize(target)} bytes instead of {file['size']}")
    with zipfile.ZipFile(target) as archive:
        if archive.testzip():
            raise ValueError(f"{file['url']} is damaged")
    with open(os.path.join(folder, name + ".json"), "w", encoding="utf-8") as out:
        json.dump(file, out)
    return file


if __name__ == "__main__":
    print(download(sys.argv[1], sys.argv[2]))
