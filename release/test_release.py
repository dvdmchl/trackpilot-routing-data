"""Tests of the publishing with a GitHub that is a dictionary: python -m unittest in release/."""
import contextlib
import io
import json
import os
import re
import tempfile
import unittest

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

    def update(self, github, entry, name="manifest.json", kind=""):
        tag = f"{kind}{entry['id']}-{entry['version']}"
        with contextlib.redirect_stdout(io.StringIO()) as output:
            release.update_manifest(name, entry, tag, [CZ, SK], "o/r", github, wait=lambda seconds: None)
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

    def test_an_unknown_manifest_is_not_replaced(self):
        with self.assertRaises(release.ReleaseError):
            release.with_region({"format": 2, "regions": []}, SK)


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


class RegionsTest(unittest.TestCase):
    def setUp(self):
        with open(release.REGIONS, encoding="utf-8") as file:
            self.regions = json.load(file)

    def test_one_country_or_all(self):
        self.assertEqual(["sk"], [region["id"] for region in release.selected(self.regions, "sk")])
        self.assertEqual(self.regions, release.selected(self.regions, "all"))
        with self.assertRaises(release.ReleaseError):
            release.selected(self.regions, "xx")

    def test_every_region_has_what_the_builds_need(self):
        folder = os.path.dirname(release.REGIONS)
        self.assertEqual(len(self.regions), len({region["id"] for region in self.regions}))
        for region in self.regions:
            self.assertRegex(region["id"], r"^[a-z0-9][a-z0-9-]{0,31}$")
            self.assertTrue(os.path.exists(os.path.join(folder, "map", "regions", region["id"] + ".poly")), region["id"])
            self.assertEqual({"id", "name", "extract", "neighbours"}, region.keys())

    def test_the_workflows_offer_every_region(self):
        workflows = os.path.join(os.path.dirname(release.REGIONS), ".github", "workflows")
        for name in ("build-tiles.yml", "build-pois.yml", "build-maps.yml"):
            with open(os.path.join(workflows, name), encoding="utf-8") as file:
                options = re.search(r"options: \[(.*)\]", file.read()).group(1).split(", ")
            self.assertEqual(["all"] + [region["id"] for region in self.regions], options, name)


if __name__ == "__main__":
    unittest.main()
