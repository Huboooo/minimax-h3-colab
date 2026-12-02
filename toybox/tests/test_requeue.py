"""After ComfyUI restarts, queued jobs are sent again: from the saved workflow, or rebuilt for older jobs."""
import ast
import json
from pathlib import Path
import shutil
import os
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
FUNCTIONS = {"submit", "requeue_lost", "sweep_pending"}
NAMES = {"MAX_REQUEUE"}
tree = ast.parse((ROOT / "server.py").read_text(encoding="utf-8"))
nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in FUNCTIONS
         or isinstance(n, ast.Assign) and {t.id for tg in n.targets for t in ast.walk(tg) if isinstance(t, ast.Name)} & NAMES]


class FakeMonitor:
    def __init__(self):
        self.mutex, self.state = threading.Lock(), {}


class RequeueTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.queued, self.rebuilt, self.conformed = [], [], []
        self.answer_id = None  # what a fake ComfyUI hands back (None: the id asked for)

        def queue_prompt(cfg, wf, prompt_id=None):
            self.queued.append((wf, prompt_id))
            return self.answer_id or prompt_id or "new-id"

        def generate(cfg, req):
            self.rebuilt.append(req)
            return {"id": "rebuilt", "created": time.time(), "status": "queued", "prompt": req["prompt"]}

        self.monitor = FakeMonitor()
        self.scope = {"json": json, "time": time, "Path": Path, "PENDING": self.dir / "pending",
                      "LIBRARY": self.dir / "library", "MONITOR": self.monitor,
                      "queue_prompt": queue_prompt, "generate": generate, "generate_dh": generate,
                      "restore_inputs": lambda cfg: 0,
                      "library_by_id": lambda: {"src1": {"file": "src.mp4", "has_audio": True}},
                      "conform": lambda *a, **k: self.conformed.append(a),
                      "load_json": lambda p, d: json.loads(Path(p).read_text()) if Path(p).exists() else d,
                      "save_json": lambda p, d: Path(p).write_text(json.dumps(d))}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(ROOT / "server.py"), "exec"), self.scope)
        self.cfg = {"comfy_input_dir": str(self.dir / "input"), "extend": {"tail_seconds": 3}}

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_saved_workflow_goes_back_under_the_same_id(self):
        self.assertEqual(self.scope["submit"](self.cfg, {"1": {}}, "p1"), "p1")
        self.monitor.state["p1"] = {"started": 1}
        job = {"id": "p1", "status": "running", "created": 5}
        self.scope["requeue_lost"](self.cfg, job)
        self.assertEqual(self.queued[-1], ({"1": {}}, "p1"))
        self.assertEqual((job["id"], job["status"], job["requeued"]), ("p1", "queued", 1))
        self.assertNotIn("p1", self.monitor.state)

    def test_older_comfyui_hands_back_a_new_id(self):
        self.scope["submit"](self.cfg, {"1": {}}, "p1")
        self.answer_id = "p2"
        job = {"id": "p1", "status": "queued", "created": 5}
        self.scope["requeue_lost"](self.cfg, job)
        self.assertEqual(job["id"], "p2")
        self.assertTrue((self.dir / "pending" / "p2.json").exists())
        self.assertFalse((self.dir / "pending" / "p1.json").exists())

    def test_missing_extension_tail_is_made_again(self):
        self.scope["submit"](self.cfg, {"1": {}}, "p1")
        job = {"id": "p1", "status": "queued", "created": 5, "width": 704, "height": 1280,
               "extend": {"source_id": "src1", "tail": "h3t_tail_p1.mp4"}}
        self.scope["requeue_lost"](self.cfg, job)
        self.assertEqual(len(self.conformed), 1)
        self.assertEqual(self.conformed[0][2:], (704, 1280, True))
        self.assertEqual(job["status"], "queued")

    def test_job_without_a_saved_workflow_is_rebuilt(self):
        job = {"id": "old", "status": "queued", "created": 5, "mode": "ref", "prompt": "门", "final_prompt": "door",
               "seed": 7, "profile": "classic", "seconds": 15, "aspect": "9:16", "resolution": "1080P"}
        self.scope["requeue_lost"](self.cfg, job)
        self.assertEqual((self.rebuilt[0]["final_prompt"], self.rebuilt[0]["seed"]), ("door", 7))
        self.assertEqual((job["id"], job["created"], job["requeued"]), ("rebuilt", 5, 1))

    def test_gives_up_after_three_tries(self):
        self.scope["submit"](self.cfg, {"1": {}}, "p1")
        job = {"id": "p1", "status": "queued", "created": 5, "requeued": 3}
        self.scope["requeue_lost"](self.cfg, job)
        self.assertEqual(job["status"], "error")
        self.assertEqual(len(self.queued), 1)  # only the original submit

    def test_sweep_keeps_live_and_fresh_workflows(self):
        for pid in ("live", "done", "fresh"):
            self.scope["submit"](self.cfg, {}, pid)
        old = time.time() - 600
        for pid in ("live", "done"):
            os.utime(self.dir / "pending" / f"{pid}.json", (old, old))
        self.scope["sweep_pending"]([{"id": "live", "status": "running"}, {"id": "done", "status": "done"}])
        self.assertEqual(sorted(p.stem for p in (self.dir / "pending").glob("*.json")), ["fresh", "live"])


if __name__ == "__main__":
    unittest.main()
