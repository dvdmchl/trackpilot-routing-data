"""Publishing of the data of the regions, shared by the builds of the tiles, the POI packs, the maps and the search packs
(trackpilot-android #288). All but the tiles are published one region at a time; what they do here must not touch
the other regions. The tiles of all regions are packs of one joint graph and are published together (#287, ADR-0022).

    python release/release.py regions <build> all|<id>   the matrix of a build (tiles, pois, maps or search), from regions.json
    python release/release.py extracts <build>           the extracts of its regions, each once, one a line
    python release/release.py outlines <build>           the id of each of its regions and its outlines, one region a line
    python release/release.py check <file>               fails when the file does not fit in a release asset
    python release/release.py manifest <manifest.json>   puts the region into the manifest, keeping the others
    python release/release.py prune <tag prefix>         deletes the oldest dated releases of the region
    python release/release.py joint <manifest.json> <folder> <notes.md>
                                                         publishes <folder>/<id>/$ASSET of every region at once

TAG_KINDS names the kinds of releases that share the manifest, when there are several: `search- search-everyday-`.
`check` writes SIZE and SHA256 to $GITHUB_ENV; `manifest` reads them with REGION, REGION_NAME, VERSION, TAG and ASSET, and
writes PREVIOUS_TAG, the release the manifest pointed at before, which `prune` keeps.
`joint` needs ASSET, KEEP_RELEASES and GITHUB_RUN_NUMBER.
Needs the gh tool with GH_TOKEN and GITHUB_REPOSITORY.
"""
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time

# GitHub: "Each file included in a release must be under 2 GiB". A file that large cannot be published, so the country has
# to be split into parts (`de-by`), or the data has to move to another host.
MAX_BYTES = 2 * 1024 ** 3 - 1
WARN_BYTES = MAX_BYTES * 9 // 10
REGIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "regions.json")


class ReleaseError(Exception):
    """What stops the build, as the text of its error."""


def gh(*arguments):
    """The output of the gh command; its error is a ReleaseError."""
    done = subprocess.run(["gh", *arguments], capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise ReleaseError(f"gh {' '.join(arguments[:2])} failed: {done.stderr.strip()}")
    return done.stdout


BUILDS = ("tiles", "pois", "maps", "search")


def of_build(regions, build):
    """The regions that `build` makes data of: a region that names builds in `only` is left out of all others."""
    if build not in BUILDS:
        raise ReleaseError(f"There is no build {build!r}, only {', '.join(BUILDS)}")
    return [region for region in regions if build in region.get("only", BUILDS)]


def selected(regions, build, wanted):
    """The regions of a run of `build`: all it has, or the one with the id wanted."""
    chosen = [region for region in of_build(regions, build) if wanted in ("all", region["id"])]
    if not chosen:
        raise ReleaseError(f"There is no region {wanted!r} for the build of the {build} in regions.json")
    return chosen


def check(path, limit=MAX_BYTES, warn=WARN_BYTES):
    """(size, SHA-256) of the file; fails when it is empty or does not fit in a release asset."""
    size = os.path.getsize(path)
    name = os.path.basename(path)
    if size == 0:
        raise ReleaseError(f"{name} is empty")
    if size > limit:
        raise ReleaseError(f"{name} has {size} bytes, more than the {limit} a release asset may have. Nothing is "
                           "published: split the country into parts (trackpilot-android #288)")
    if size > warn:
        print(f"::warning::{name} has {size} bytes, close to the limit of a release asset ({limit})")
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return size, digest.hexdigest()


def with_regions(manifest, entries):
    """The manifest with the entries of regions added or replaced; the other regions stay as they are."""
    if manifest.get("format") != 1 or not isinstance(manifest.get("regions"), list):
        raise ReleaseError("The published manifest is not one of format 1")
    built = {entry["id"] for entry in entries}
    others = [region for region in manifest["regions"] if region["id"] not in built]
    return {**manifest, "regions": sorted([*others, *entries], key=lambda region: region["id"])}


def others_published(tags, kinds, built, regions):
    """
    The tags of the dated releases that should be in the same manifest: of one of the kinds (`map-` in `map-sk-2026-12-29`) and
    of a region, without those whose tags begin with one of `built`, such as `map-sk-`.
    """
    prefixes = "|".join(re.escape(prefix) for kind in kinds for region in regions
                        if (prefix := f"{kind}{region['id']}-") not in built)
    dated = re.compile(rf"({prefixes})\d{{4}}-\d{{2}}-\d{{2}}(\.\d+)?")
    return [other for other in tags if prefixes and dated.fullmatch(other)]


def current_manifest(name, kinds, built, regions, repository, run=gh):
    """
    The published manifest, or an empty one when there is none yet. A failed download is an error, and so is a missing
    manifest while other regions have releases (an upload that failed after deleting the old file): starting an empty one
    would drop them.
    """
    releases = json.loads(run("release", "list", "--repo", repository, "--limit", "1000", "--json", "tagName"))
    tags = [release["tagName"] for release in releases]
    others = others_published(tags, kinds, built, regions)
    missing = ReleaseError(f"{name} is missing in the release manifest, but there are {', '.join(others[:3])}. Upload it "
                           "again by hand: the log of the last build that wrote it has its text")
    if "manifest" not in tags:
        if others:
            raise missing
        run("release", "create", "manifest", "--repo", repository, "--title", "Manifest", "--latest=false",
            "--notes", "The newest data of each region, one file per kind. Each is replaced by its build.")
        return {"format": 1, "regions": []}
    assets = json.loads(run("release", "view", "manifest", "--repo", repository, "--json", "assets"))["assets"]
    if not any(asset["name"] == name for asset in assets):
        if others:
            raise missing
        return {"format": 1, "regions": []}
    return json.loads(run("release", "download", "manifest", "--repo", repository, "--pattern", name, "--output", "-"))


def update_manifest(name, entry, tag, regions, repository, run=gh, wait=time.sleep, kinds=()):
    """
    Publishes the manifest with the entry of the release tag; returns the tag it pointed at before, "" for none. The kinds
    are those of all releases in this manifest, by default only that of the tag.
    """
    prefix = tag.removesuffix(entry["version"])
    kinds = kinds or [prefix.removesuffix(entry["id"] + "-")]
    return update_regions(name, [entry], kinds, {prefix}, regions, repository, run, wait).get(entry["id"], "")


def update_regions(name, entries, kinds, built, regions, repository, run=gh, wait=time.sleep):
    """
    Publishes the manifest with all the entries in one step; returns the tags it pointed at before, by region. The tags of
    the releases of the entries begin with one of `built`.
    """
    current = current_manifest(name, kinds, built, regions, repository, run)
    manifest = with_regions(current, entries)
    before = {region["id"]: region["url"].split("/")[-2] for region in current["regions"]}
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    # Before the upload, which deletes the old file first: the log keeps what to restore.
    print(text, flush=True)
    with open(name, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)
    for seconds in (5, 30, 120, None):
        try:
            run("release", "upload", "manifest", name, "--repo", repository, "--clobber")
            return before
        except ReleaseError as error:
            if seconds is None:
                raise
            print(f"::warning::{error}; trying again in {seconds} s", flush=True)
            wait(seconds)


def all_regions():
    with open(REGIONS, encoding="utf-8") as file:
        return json.load(file)


def old_tags(releases, prefix, tag, keep, previous=""):
    """
    The tags of the dated releases with the prefix beyond the newest keep, of which tag, just published, is one whatever
    its date. The date has to follow the prefix: `de-` does not take the releases of `de-by`. By publication, since
    createdAt is the date of the tagged commit, the same for all builds of an unchanged main. Before the others comes
    previous, which the manifest pointed at until now: phones may be downloading it, unlike a newer release whose build
    failed before the manifest.
    """
    dated = re.compile(re.escape(prefix) + r"\d{4}-\d{2}-\d{2}(\.\d+)?")
    others = [release for release in releases if dated.fullmatch(release["tagName"]) and release["tagName"] != tag]
    others.sort(key=lambda release: (release["tagName"] == previous, release["publishedAt"]), reverse=True)
    return [release["tagName"] for release in others[max(keep - 1, 0):]]


def prune(prefix, tag, keep, repository, previous="", run=gh):
    releases = json.loads(run("release", "list", "--repo", repository, "--limit", "1000", "--json",
                              "tagName,publishedAt"))
    for old in old_tags(releases, prefix, tag, keep, previous):
        print(f"Deleting {old}")
        run("release", "delete", old, "--repo", repository, "--cleanup-tag", "--yes")


def publish_joint(name, folder, asset, notes, regions, repository, keep, today, run_number, run=gh, wait=time.sleep):
    """
    Publishes the packs of one joint graph, <folder>/<id>/<asset> for every region, and returns their version. It is also
    the `graph` of the manifest, by which the app knows the packs that fit together. The manifest is replaced once, after all
    files are there, so it never offers packs of different builds; when anything fails before, it stays as it was.
    """
    paths = {region["id"]: os.path.join(folder, region["id"], asset) for region in regions}
    checked = {region: check(path) for region, path in paths.items()}
    releases = json.loads(run("release", "list", "--repo", repository, "--limit", "1000", "--json", "tagName"))
    tags = {release["tagName"] for release in releases}
    # A second build on the same day gets the run number, which still sorts after the first.
    version = today if not any(f"{region}-{today}" in tags for region in paths) else f"{today}.{run_number}"
    entries = []
    for region in regions:
        tag = f"{region['id']}-{version}"
        size, sha256 = checked[region["id"]]
        run("release", "create", tag, paths[region["id"]], "--repo", repository, "--title", f"{region['name']} {version}",
            "--notes", f"Valhalla routing tiles of {region['name']}, version {version}. {notes}", "--latest=false")
        entries.append({"id": region["id"], "name": region["name"], "version": version,
                        "url": f"https://github.com/{repository}/releases/download/{tag}/{asset}",
                        "size": size, "sha256": sha256, "graph": version})
    before = update_regions(name, entries, [""], {f"{region}-" for region in paths}, regions, repository, run, wait)
    for region in paths:
        prune(f"{region}-", f"{region}-{version}", keep, repository, before.get(region, ""), run)
    return version


def main(arguments, env=os.environ):
    match arguments:
        case ["regions", build, wanted]:
            print("regions=" + json.dumps(selected(all_regions(), build, wanted), ensure_ascii=False))
        case ["extracts", build]:
            # The parts of a country have the same one.
            for extract in dict.fromkeys(region["extract"] for region in of_build(all_regions(), build)):
                print(extract)
        case ["outlines", build]:
            for region in of_build(all_regions(), build):
                print(region["id"], region.get("outline", region["extract"]))
        case ["check", path]:
            size, sha256 = check(path)
            print(f"{path} has {size} bytes")
            with open(env["GITHUB_ENV"], "a", encoding="utf-8") as file:
                file.write(f"SIZE={size}\nSHA256={sha256}\n")
        case ["manifest", name]:
            url = f"https://github.com/{env['GITHUB_REPOSITORY']}/releases/download/{env['TAG']}/{env['ASSET']}"
            entry = {"id": env["REGION"], "name": env["REGION_NAME"], "version": env["VERSION"], "url": url,
                     "size": int(env["SIZE"]), "sha256": env["SHA256"]}
            previous = update_manifest(name, entry, env["TAG"], all_regions(), env["GITHUB_REPOSITORY"],
                                       kinds=env.get("TAG_KINDS", "").split())
            with open(env["GITHUB_ENV"], "a", encoding="utf-8") as file:
                file.write(f"PREVIOUS_TAG={previous}\n")
        case ["prune", prefix]:
            prune(prefix, env["TAG"], int(env["KEEP_RELEASES"]), env["GITHUB_REPOSITORY"], env.get("PREVIOUS_TAG", ""))
        case ["joint", name, folder, notes]:
            with open(notes, encoding="utf-8") as file:
                text = file.read()
            today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            publish_joint(name, folder, env["ASSET"], text, of_build(all_regions(), "tiles"), env["GITHUB_REPOSITORY"],
                          int(env["KEEP_RELEASES"]), today, env["GITHUB_RUN_NUMBER"])
        case _:
            raise ReleaseError(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except ReleaseError as error:
        sys.exit(f"::error::{error}")
