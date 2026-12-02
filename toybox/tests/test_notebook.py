"""The generated Colab notebook: cell ① must not quietly fall back to temporary storage."""
import json
from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parents[2]


def cell_sources(kind="code"):
    nb = json.loads((REPO / "H3_Toybox.ipynb").read_text(encoding="utf-8"))
    return ["".join(c["source"]) if isinstance(c["source"], list) else c["source"]
            for c in nb["cells"] if c["cell_type"] == kind]


class NotebookTest(unittest.TestCase):
    def setUp(self):
        self.deploy = next(s for s in cell_sources() if s.startswith("#@title ①"))

    def test_failed_drive_mount_stops(self):
        mount = self.deploy[self.deploy.index("if SAVE_TO_DRIVE:"):self.deploy.index("DATA.mkdir")]
        handler = mount[mount.index("except Exception as e:"):mount.index("DATA = Path('/content/drive")]
        self.assertIn("raise RuntimeError", handler)
        self.assertNotIn("print(", handler)  # no warn-and-carry-on into temporary storage

    def test_reports_what_it_found_and_writes_gpu(self):
        self.assertIn("个素材", self.deploy)
        self.assertIn("条生成记录", self.deploy)
        self.assertIn("gpu=GPU", self.deploy)

    def test_every_code_cell_compiles(self):
        for src in cell_sources():
            compile(src, "<cell>", "exec")


if __name__ == "__main__":
    unittest.main()
