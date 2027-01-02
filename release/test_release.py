"""Tests of the publishing with a GitHub that is a dictionary: python -m unittest in release/."""
import contextlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import release

CZ = {"id": "cz", "name": "Czechia", "version": "2026-12-28", "url": "https://a/cz", "size": 5, "sha256": "a" * 64}
SK = {"id": "sk", "name": "Slovakia", "version": "2027-01-04", "url": "https://a/sk", "size": 3, "sha256": "b" * 64}


class FakeGitHub:
    """The release `manifest` with its files, or no such release (None)."""

    def __init__(self, files, tags=()):
        self.files = files
        self.tags = tags
        self.download_fails = False
        self.failing_uploads = 0

    def __call__(self, *arguments):
        action = arguments[1]
        if action == "list":
            return json.dumps([{"tagName": tag} for tag in [*self.tags, *(["manifest"] if self.files is not None else [])]])
        if action == "create":
            self.files = {}
        elif action == "view":
            return json.dumps({"assets": [{"name": name} for name in self.files]})
        elif action == "download":
            if self.download_fails:
                raise release.ReleaseError("gh release download failed: 502")
            return self.files[arguments[arguments.index("--pattern") + 1]]
        elif action == "upload":
            # Like gh with --clobber: the old file goes first.
            self.files.pop(arguments[3], None)
            if self.failing_uploads:
                self.failing_uploads -= 1
                raise release.ReleaseError("gh release upload failed: 502")
            with open(arguments[3], encoding="utf-8") as file:
                self.files[arguments[3]] = file.read()
        return ""


class ManifestTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)

    def update(self, github, entry, name="manifest.json", kind="", kinds=()):
        tag = f"{kind}{entry['id']}-{entry['version']}"
        with contextlib.redirect_stdout(io.StringIO()) as output:
            release.update_manifest(name, entry, tag, [CZ, SK], "o/r", github, wait=lambda seconds: None, kinds=kinds)
        return output.getvalue()

    def regions(self, github, name="manifest.json"):
        return json.loads(github.files[name])["regions"]

    def test_two_countries_one_after_the_other_are_both_in_the_manifest(self):
        github = FakeGitHub(None)
        self.update(github, SK)
        self.update(github, CZ)
        self.assertEqual([CZ, SK], self.regions(github))

    def test_a_new_version_replaces_only_its_own_region(self):
        github = FakeGitHub({"manifest.json": json.dumps({"format": 1, "regions": [CZ, SK]}), "poi-manifest.json": "{}"})
        newer = {**SK, "version": "2027-01-11"}
        self.update(github, newer)
        self.assertEqual([CZ, newer], self.regions(github))
        self.assertEqual("{}", github.files["poi-manifest.json"])

    def test_the_first_manifest_of_a_kind_starts_empty(self):
        # The releases of the other kinds do not count.
        github = FakeGitHub({"manifest.json": "{}"}, ["cz-2026-12-28", "poi-cz-2026-12-28", "map-sk-2027-01-04"])
        self.update(github, SK, "map-manifest.json", "map-")
        self.assertEqual([SK], self.regions(github, "map-manifest.json"))

    def test_a_failed_download_stops_the_build_and_keeps_the_manifest(self):
        published = json.dumps({"format": 1, "regions": [CZ]})
        github = FakeGitHub({"manifest.json": published})
        github.download_fails = True
        with self.assertRaises(release.ReleaseError):
            self.update(github, SK)
        self.assertEqual(published, github.files["manifest.json"])

    def test_a_failed_upload_is_tried_again(self):
        github = FakeGitHub({"manifest.json": json.dumps({"format": 1, "regions": [CZ]})})
        github.failing_uploads = 2
        self.assertIn("::warning::", self.update(github, SK))
        self.assertEqual([CZ, SK], self.regions(github))

    def test_a_manifest_lost_by_an_upload_is_not_started_again_without_the_other_country(self):
        for files in ({}, None):
            github = FakeGitHub(files, ["map-cz-2026-12-28", "map-sk-2027-01-04"])
            with self.assertRaisesRegex(release.ReleaseError, "map-cz-2026-12-28. Upload it again by hand"):
                self.update(github, SK, "map-manifest.json", "map-")
            self.assertFalse(github.files)

    def test_the_packs_of_two_kinds_in_one_manifest(self):
        name, kinds = "search-manifest.json", ("search-", "search-everyday-")
        shops = {**SK, "id": "sk-everyday", "name": "Slovakia: shops and services"}

        def add(github, entry, tag):
            with contextlib.redirect_stdout(io.StringIO()):
                return release.update_manifest(name, entry, tag, [CZ, SK], "o/r", github, lambda seconds: None, kinds)

        github = FakeGitHub({name: json.dumps({"format": 1, "regions": [CZ]})}, ["search-cz-2026-12-28"])
        add(github, SK, "search-sk-2027-01-04")
        add(github, shops, "search-everyday-sk-2027-01-04")
        self.assertEqual([CZ, SK, shops], self.regions(github, name))

        # The manifest is lost, and the only other release is the addresses of the same country.
        github = FakeGitHub({}, ["search-sk-2027-01-04", "search-everyday-sk-2027-01-04"])
        with self.assertRaisesRegex(release.ReleaseError, "search-sk-2027-01-04. Upload it again by hand"):
            add(github, shops, "search-everyday-sk-2027-01-04")
        self.assertFalse(github.files)

    def test_an_unknown_manifest_is_not_replaced(self):
        with self.assertRaises(release.ReleaseError):
            release.with_regions({"format": 2, "regions": []}, [SK])


class CheckTest(unittest.TestCase):
    def check(self, content, **limits):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "map.pmtiles")
            with open(path, "wb") as file:
                file.write(content)
            return release.check(path, **limits)

    def test_size_and_hash_of_a_file_that_fits(self):
        self.assertEqual((3, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"), self.check(b"abc", limit=3))

    def test_a_file_over_the_limit_fails_and_says_what_to_do(self):
        with self.assertRaisesRegex(release.ReleaseError, "map.pmtiles has 4 bytes, more than the 3 .* split the country"):
            self.check(b"abcd", limit=3)

    def test_an_empty_file_fails(self):
        with self.assertRaisesRegex(release.ReleaseError, "empty"):
            self.check(b"")

    def test_a_file_near_the_limit_warns(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.check(b"abc", limit=4, warn=2)
        self.assertIn("::warning::", output.getvalue())

    def test_the_limit_is_under_two_gibibytes(self):
        self.assertLess(release.MAX_BYTES, 2 * 1024 ** 3)


class PruneTest(unittest.TestCase):
    def test_only_the_oldest_of_the_own_region_and_kind_go(self):
        tags = ["cz-2026-12-28", "cz-2026-12-26", "cz-2026-12-21", "cz-2026-12-21.7", "cz-2026-12-07", "sk-2026-12-01",
                "map-cz-2026-12-01", "poi-cz-2026-12-01", "cz-north-2026-12-01", "manifest"]
        releases = [{"tagName": tag, "publishedAt": f"2026-12-{29 - index}"} for index, tag in enumerate(tags)]
        self.assertEqual(["cz-2026-12-21.7", "cz-2026-12-07"], release.old_tags(releases, "cz-", "cz-2026-12-28", 3))
        self.assertEqual([], release.old_tags(releases, "sk-", "sk-2027-01-04", 2))
        # The release just published, to which the manifest points, stays also when others are newer by their date.
        self.assertEqual(["cz-2026-12-26", "cz-2026-12-21", "cz-2026-12-21.7"],
                         release.old_tags(releases, "cz-", "cz-2026-12-07", 2))
        self.assertEqual(["sk-2026-12-01"], release.old_tags(releases, "sk-", "sk-2027-01-04", 1))

    def test_the_release_of_the_previous_manifest_stays_rather_than_a_newer_one_that_was_never_in_it(self):
        releases = [{"tagName": f"cz-2027-01-{day}", "publishedAt": f"2027-01-{day}"} for day in ("04", "11", "18")]
        self.assertEqual(["cz-2027-01-11"], release.old_tags(releases, "cz-", "cz-2027-01-18", 2, "cz-2027-01-04"))

    def test_the_manifest_says_what_it_pointed_at_and_the_deletion_keeps_that(self):
        before = {**CZ, "url": "https://github.com/o/r/releases/download/cz-2026-12-28/valhalla_tiles.tar"}
        github = FakeGitHub({"manifest.json": json.dumps({"format": 1, "regions": [before]})})
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            path = os.getcwd()
            os.chdir(folder)
            try:
                newer = {**CZ, "version": "2027-01-04"}
                self.assertEqual("cz-2026-12-28",
                                 release.update_manifest("manifest.json", newer, "cz-2027-01-04", [CZ, SK], "o/r", github))
                self.assertEqual("", release.update_manifest("manifest.json", SK, "sk-2027-01-04", [CZ, SK], "o/r", github))
            finally:
                os.chdir(path)


class JointTest(unittest.TestCase):
    """The packs of one joint graph are published together or not at all (trackpilot-android #287)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        self.regions = [{"id": "cz", "name": "Czechia"}, {"id": "sk", "name": "Slovakia"}]
        for region, content in (("cz", b"abc"), ("sk", b"defg")):
            os.makedirs(os.path.join("packs", region))
            with open(os.path.join("packs", region, "tiles.tar"), "wb") as file:
                file.write(content)
        self.published = json.dumps({"format": 1, "regions": [
            {**region, "url": f"https://github.com/o/r/releases/download/{region['id']}-2026-12-28/tiles.tar"}
            for region in (CZ, SK)]})
        self.manifests = []
        self.deleted = []
        self.created = []

    def publish(self, tags=("cz-2026-12-28", "sk-2026-12-28"), fails=None):
        github = FakeGitHub({"manifest.json": self.published}, tags)

        def run(*arguments):
            if arguments[1] == "create" and arguments[2] != "manifest":
                if arguments[2].startswith(f"{fails}-"):
                    raise release.ReleaseError("gh release create failed: 502")
                self.created.append(arguments[2])
                return ""
            if arguments[1] == "delete":
                self.deleted.append(arguments[2])
                return ""
            if arguments[1] == "list" and "tagName,publishedAt" in arguments:
                return json.dumps([{"tagName": tag, "publishedAt": tag[3:]} for tag in [*tags, *self.created]])
            answer = github(*arguments)
            if arguments[1] == "upload":
                self.manifests.append(json.loads(github.files["manifest.json"])["regions"])
            return answer

        with contextlib.redirect_stdout(io.StringIO()):
            return release.publish_joint("manifest.json", "packs", "tiles.tar", "Notes", self.regions, "o/r", 2,
                                         "2027-01-04", "17", run, wait=lambda seconds: None)

    def test_the_manifest_changes_once_and_all_regions_have_the_same_graph(self):
        self.assertEqual("2027-01-04", self.publish())
        self.assertEqual(["cz-2027-01-04", "sk-2027-01-04"], self.created)
        [regions] = self.manifests
        self.assertEqual(["cz", "sk"], [region["id"] for region in regions])
        self.assertEqual({"2027-01-04"}, {region["graph"] for region in regions})
        self.assertEqual([3, 4], [region["size"] for region in regions])
        self.assertEqual("https://github.com/o/r/releases/download/sk-2027-01-04/tiles.tar", regions[1]["url"])

    def test_the_release_before_stays_and_older_ones_go(self):
        self.publish(("cz-2026-12-21", "cz-2026-12-28", "sk-2026-12-28", "map-cz-2026-12-01"))
        self.assertEqual(["cz-2026-12-21"], self.deleted)

    def test_a_second_build_of_a_day_gives_every_region_the_same_new_version(self):
        # Only one country was published before the first build of the day failed.
        self.assertEqual("2027-01-04.17", self.publish(("cz-2026-12-28", "sk-2026-12-28", "cz-2027-01-04")))
        self.assertEqual(["cz-2027-01-04.17", "sk-2027-01-04.17"], self.created)

    def test_when_one_country_fails_the_manifest_stays_and_nothing_is_deleted(self):
        with self.assertRaises(release.ReleaseError):
            self.publish(fails="sk")
        self.assertEqual(([], []), (self.manifests, self.deleted))

    def test_an_unusable_pack_stops_before_anything_is_published(self):
        with open(os.path.join("packs", "sk", "tiles.tar"), "wb"):
            pass
        with self.assertRaisesRegex(release.ReleaseError, "empty"):
            self.publish()
        self.assertEqual([], self.created)


class RegionsTest(unittest.TestCase):
    def setUp(self):
        with open(release.REGIONS, encoding="utf-8") as file:
            self.regions = json.load(file)

    def test_one_country_or_all(self):
        self.assertEqual(["sk"], [region["id"] for region in release.selected(self.regions, "maps", "sk")])
        self.assertEqual(["cz", "sk", "at", "pl"],
                         [region["id"] for region in release.selected(self.regions, "search", "all")])
        with self.assertRaises(release.ReleaseError):
            release.selected(self.regions, "search", "xx")
        with self.assertRaisesRegex(release.ReleaseError, "no build"):
            release.selected(self.regions, "map", "sk")

    def with_search_only(self):
        """The regions and one more that has search data only, as a country that is being added."""
        return [*self.regions, {"id": "xx", "name": "New", "extract": "new=new", "only": ["search"]}]

    def test_a_country_with_search_data_only_is_in_no_other_build(self):
        regions = self.with_search_only()
        self.assertEqual(["xx"], [region["id"] for region in release.selected(regions, "search", "xx")])
        for build in ("tiles", "pois", "maps"):
            self.assertEqual(release.of_build(self.regions, build), release.selected(regions, build, "all"))
            with self.assertRaisesRegex(release.ReleaseError, "no region 'xx'"):
                release.selected(regions, build, "xx")
        self.assertNotIn("new=new", self.printed(regions, "extracts", "tiles"))

    def printed(self, regions, *arguments):
        with mock.patch.object(release, "all_regions", return_value=regions), \
                contextlib.redirect_stdout(io.StringIO()) as printed:
            release.main(list(arguments))
        return printed.getvalue().splitlines()

    def test_a_country_in_parts_has_its_extract_once_and_an_outline_for_each_part(self):
        regions = [{"id": "cz", "name": "Czechia", "extract": "cz=cz"},
                   {"id": "pl", "name": "Poland", "extract": "pl=pl", "only": ["pois", "search"]},
                   {"id": "pl-a", "name": "A", "extract": "pl=pl", "only": ["tiles", "maps"], "outline": "pl/a=pl/a pl/b=pl/b"},
                   {"id": "pl-c", "name": "C", "extract": "pl=pl", "only": ["tiles", "maps"], "outline": "pl/c=pl/c"}]
        self.assertEqual(["cz=cz", "pl=pl"], self.printed(regions, "extracts", "tiles"))
        self.assertEqual(["cz cz=cz", "pl-a pl/a=pl/a pl/b=pl/b", "pl-c pl/c=pl/c"],
                         self.printed(regions, "outlines", "tiles"))
        self.assertEqual(["cz", "pl"], [region["id"] for region in release.of_build(regions, "pois")])

    def test_the_parts_of_poland_have_every_voivodeship_once(self):
        parts = [region for region in self.regions if region["id"].startswith("pl-")]
        outlines = [outline for part in parts for outline in part["outline"].split()]
        self.assertEqual((16, 16), (len(outlines), len(set(outlines))))

    def test_the_joint_graph_is_published_without_it(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(release, "publish_joint") as publish, \
                mock.patch.object(release, "all_regions", return_value=self.with_search_only()):
            notes = os.path.join(folder, "notes.md")
            with open(notes, "w", encoding="utf-8") as file:
                file.write("x")
            release.main(["joint", "manifest.json", folder, notes], {
                "ASSET": "a", "GITHUB_REPOSITORY": "o/r", "KEEP_RELEASES": "2", "GITHUB_RUN_NUMBER": "1"})
        self.assertEqual(release.of_build(self.regions, "tiles"), publish.call_args.args[4])

    def test_every_region_has_what_the_builds_need(self):
        folder = os.path.dirname(release.REGIONS)
        self.assertEqual(len(self.regions), len({region["id"] for region in self.regions}))
        for region in self.regions:
            self.assertRegex(region["id"], r"^[a-z0-9][a-z0-9-]{0,31}$")
            builds = region.get("only", release.BUILDS)
            self.assertIsInstance(builds, (list, tuple))
            self.assertLessEqual(set(builds), set(release.BUILDS))
            self.assertLessEqual({"id", "name", "extract"}, region.keys())
            self.assertLessEqual(region.keys(), {"id", "name", "extract", "only", "neighbours", "outline", "sea"})
            if "maps" in builds:
                self.assertTrue(os.path.exists(os.path.join(folder, "map", "regions", region["id"] + ".poly")), region["id"])
                self.assertTrue(region["neighbours"])
                self.assertIs(region.get("sea", True), True)

    def test_the_extracts_are_downloaded_from_where_they_are(self):
        script = os.path.join(os.path.dirname(release.REGIONS), "release", "fetch-extract.sh")
        with open(script, encoding="utf-8") as file:
            # Only the part that makes the addresses, without the download.
            addresses = file.read().split("fetch() {")[0]
        for extract, output, expected in (
            ("poland=poland", "x.osm.pbf", "https://download.geofabrik.de/europe/poland-latest.osm.pbf "
             "https://download.openstreetmap.fr/extracts/europe/poland-latest.osm.pbf"),
            ("/russia/kaliningrad=/russia/a/b", "x.osm.pbf", "https://download.geofabrik.de/russia/kaliningrad-latest.osm.pbf "
             "https://download.openstreetmap.fr/extracts/russia/a/b-latest.osm.pbf"),
            ("austria=austria", "x.poly", "https://download.geofabrik.de/europe/austria.poly "
             "https://download.openstreetmap.fr/polygons/europe/austria.poly"),
        ):
            text = f"set -- '{extract}' '{output}'\n{addresses}echo \"$geofabrik $mirror\"\n"
            done = subprocess.run(["bash"], input=text.encode(), capture_output=True)
            self.assertEqual(expected, done.stdout.decode().strip(), done.stderr)

    def test_the_workflows_offer_every_region(self):
        workflows = os.path.join(os.path.dirname(release.REGIONS), ".github", "workflows")
        with open(os.path.join(workflows, "build-tiles.yml"), encoding="utf-8") as file:
            # A country by itself would not fit the others (trackpilot-android #287).
            text = file.read()
            self.assertNotIn("inputs:", text)
            self.assertIn("release.py extracts tiles >", text)
            self.assertIn("release.py outlines tiles >", text)
            self.assertNotIn("regions.json", text)
        for build in ("pois", "maps", "search"):
            with open(os.path.join(workflows, f"build-{build}.yml"), encoding="utf-8") as file:
                text = file.read()
            options = re.search(r"options: \[(all, .*)\]", text).group(1).split(", ")
            self.assertEqual(["all"] + [region["id"] for region in release.of_build(self.regions, build)], options, build)
            self.assertIn(f'release.py regions {build} "$WANTED"', text)


if __name__ == "__main__":
    unittest.main()
