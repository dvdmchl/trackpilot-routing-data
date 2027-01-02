import contextlib
import io
import tarfile
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import split_packs as packs

# Two neighbours: the border runs along 17.3 E, inside the tiles from 17.25 to 17.5 E.
WEST = "west\n1\n  16.6 48.55\n  17.3 48.55\n  17.3 48.95\n  16.6 48.95\n  16.6 48.55\nEND\nEND\n"
EAST = "east\n1\n  17.3 48.55\n  17.9 48.55\n  17.9 48.95\n  17.3 48.95\n  17.3 48.55\nEND\nEND\n"


def name_of(level, x, y):
    size = packs.TILE_DEGREES[level]
    number = int((y + 90) / size) * int(360 / size) + int((x + 180) / size)
    digits = str(number).zfill(6 if level < 2 else 9)
    return f"{level}/" + "/".join(digits[at:at + 3] for at in range(0, len(digits), 3)) + ".gph"


class SplitTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.tiles = {name_of(0, 17, 48.7): b"0" * 700, name_of(1, 16.7, 48.7): b"1" * 10, name_of(1, 17.7, 48.7): b"2" * 512}
        for column in range(6):  # 16.5 to 18 E in one row, from 48.5 to 48.75 N
            self.tiles[name_of(2, 16.6 + column / 4, 48.6)] = bytes([65 + column]) * (100 + 600 * column)
        with tarfile.open(self.folder / "joint.tar", "w", format=tarfile.USTAR_FORMAT) as tar:
            for name, data in {"index.bin": b"old", **self.tiles}.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))

    def pack(self, outline):
        target = self.folder / "pack.tar"
        packs.split(self.folder / "joint.tar", packs.read_outline(outline), target)
        with tarfile.open(target) as tar:
            return target.read_bytes(), {member.name: tar.extractfile(member).read() for member in tar}

    def test_the_tile_names_are_those_of_valhalla(self):
        self.assertEqual("2/000/808/617.gph", name_of(2, 14.474, 50.35))
        self.assertEqual((14.25, 50.25, 14.5, 50.5), packs.box_of(*packs.tile_of("2/000/808/617.gph")))
        self.assertIsNone(packs.tile_of("index.bin"))

    def test_two_neighbours_have_all_tiles_and_share_the_border_unchanged(self):
        _, west = self.pack(WEST)
        _, east = self.pack(EAST)
        shared = {name_of(0, 17, 48.7), name_of(1, 17.7, 48.7), name_of(2, 17.3, 48.6)}
        self.assertEqual(shared | {"index.bin"}, west.keys() & east.keys())
        del west["index.bin"], east["index.bin"]
        self.assertEqual(self.tiles, west | east)
        self.assertEqual({name: west[name] for name in shared}, {name: east[name] for name in shared})

    def test_several_outlines_make_one_pack_with_each_tile_once(self):
        for name, outline in {"west": WEST, "east": EAST}.items():
            (self.folder / f"{name}.poly").write_text(outline, encoding="utf-8")
        target = self.folder / "pack.tar"
        arguments = [self.folder / "joint.tar", self.folder / "west.poly", self.folder / "east.poly", target]
        with mock.patch("sys.argv", ["split_packs.py", *map(str, arguments)]), contextlib.redirect_stdout(io.StringIO()):
            packs.main()
        with tarfile.open(target) as tar:
            self.assertEqual(sorted(["index.bin", *self.tiles]), sorted(tar.getnames()))

    def test_the_index_points_at_the_tiles(self):
        raw, pack = self.pack(WEST)
        entries = list(packs.INDEX_ENTRY.iter_unpack(pack.pop("index.bin")))
        self.assertEqual(len(pack), len(entries))
        self.assertEqual(sorted(pack.values()), sorted(raw[offset:offset + size] for offset, _, size in entries))
        ids = {level | number << 3 for level, number in map(packs.tile_of, pack)}
        self.assertEqual(ids, {tile_id for _, tile_id, _ in entries})

    def test_a_tile_belongs_to_an_outline_inside_it_around_it_and_only_across_it(self):
        box = (17.0, 48.5, 17.25, 48.75)
        for touching in ([(17.1, 48.6), (17.2, 48.6), (17.1, 48.7)], [(10, 40), (20, 40), (20, 60), (10, 60)],
                         [(16, 48.6), (18, 48.6), (18, 48.61), (16, 48.61)]):
            self.assertTrue(packs.touches([touching], box), touching)
        self.assertFalse(packs.touches([[(17.3, 48.6), (18, 48.6), (18, 48.7)]], box))

    def test_an_outline_without_area_or_roads_is_an_error(self):
        with self.assertRaises(ValueError):
            packs.read_outline("<html>\nnot found\n")
        with self.assertRaises(ValueError):
            self.pack("far\n1\n 0 0\n 1 0\n 1 1\nEND\nEND\n")

    def test_holes_and_several_parts_are_read(self):
        text = "x\n1\n 0 0\n 9 0\n 9 9\nEND\n!2\n 1 1\n 2 1\n 2 2\nEND\n3\n 20 0\n 21 0\n 21 1\nEND\nEND\n"
        self.assertEqual([[(0, 0), (9, 0), (9, 9)], [(20, 0), (21, 0), (21, 1)]], packs.read_outline(text))


if __name__ == "__main__":
    unittest.main()
