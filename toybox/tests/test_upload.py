"""Uploads in pieces: assembly, retried pieces, broken order, and the finished file reaching add_asset once."""
import ast
from pathlib import Path
import re
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
NAMES = {"UPLOAD_ID", "MAX_UPLOAD", "UPLOAD_LOCK", "FINISHED_UPLOADS", "IMAGE_EXT", "VIDEO_EXT", "AUDIO_EXT"}
tree = ast.parse((ROOT / "server.py").read_text(encoding="utf-8"))
nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "upload_piece"
         or isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in NAMES for t in n.targets)]
added = []
scope = {"Path": Path, "re": re, "threading": threading,
         "add_asset": lambda cfg, name, data, folder: added.append((name, data, folder)) or {"id": "a1", "name": name}}
exec(compile(ast.Module(body=nodes, type_ignores=[]), str(ROOT / "server.py"), "exec"), scope)
piece = scope["upload_piece"]


class UploadPieceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        scope["UPLOADS"] = Path(self.tmp.name) / "uploads"
        scope["FINISHED_UPLOADS"].clear()
        added.clear()

    def send(self, uid, data, size=4, folder=None):
        out = None
        for off in range(0, len(data), size):
            out = piece({}, uid, off, len(data), data[off:off + size], "cat.png", folder)
        return out

    def test_pieces_become_one_file(self):
        data = bytes(range(10))
        item = self.send("upload0001", data, folder="f1")
        self.assertEqual(item["id"], "a1")
        self.assertEqual(added, [("cat.png", data, "f1")])
        self.assertFalse((scope["UPLOADS"] / "upload0001").exists())

    def test_progress_until_the_last_piece(self):
        self.assertEqual(piece({}, "upload0002", 0, 10, b"abcd", "x.png"), {"received": 4})
        self.assertEqual(piece({}, "upload0002", 4, 10, b"efgh", "x.png"), {"received": 8})
        self.assertEqual(added, [])

    def test_retried_pieces_are_harmless(self):
        piece({}, "upload0003", 0, 8, b"abcd", "x.png")
        self.assertEqual(piece({}, "upload0003", 0, 8, b"abcd", "x.png"), {"received": 4})  # answer was lost
        last = piece({}, "upload0003", 4, 8, b"efgh", "x.png")
        again = piece({}, "upload0003", 4, 8, b"efgh", "x.png")  # last answer lost too
        self.assertEqual(last, again)
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0][1], b"abcdefgh")

    def test_gaps_and_bad_input_are_refused(self):
        piece({}, "upload0004", 0, 12, b"abcd", "x.png")
        with self.assertRaises(ValueError):
            piece({}, "upload0004", 8, 12, b"ijkl", "x.png")  # piece 4..8 never arrived
        for uid, total in (("../etc", 4), ("upload0005", 0), ("upload0006", 5 << 30)):
            with self.subTest(uid=uid, total=total), self.assertRaises(ValueError):
                piece({}, uid, 0, total, b"abcd", "x.png")
        with self.assertRaises(ValueError):  # wrong type: refused on the first piece, nothing stored
            piece({}, "upload0007", 0, 100, b"abcd", "notes.txt")
        self.assertFalse((scope["UPLOADS"] / "upload0007").exists())

    def test_a_failed_finish_leaves_no_pieces(self):
        def broken(cfg, name, data, folder):
            raise ValueError("图片打不开")
        scope["add_asset"], keep = broken, scope["add_asset"]
        try:
            with self.assertRaises(ValueError):
                piece({}, "upload0008", 0, 4, b"abcd", "x.png")
        finally:
            scope["add_asset"] = keep
        self.assertFalse((scope["UPLOADS"] / "upload0008").exists())


if __name__ == "__main__":
    unittest.main()
