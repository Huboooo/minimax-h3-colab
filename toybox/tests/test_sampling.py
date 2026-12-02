"""Build the real Toybox video graph and timing estimates without importing GPU/media dependencies."""
import ast
import copy
import json
from pathlib import Path
import random
import sys
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
NAMES = {"DEFAULT_CONFIG", "N_COND", "N_SAMPLER", "N_SCHED", "N_BRIDGE", "N_CHUNK", "N_VAE", "N_AVAE",
         "N_CLIP", "N_SECONDS", "N_DECODE", "N_ADECODE", "N_PREVIEW", "PREVIEW_ONLY", "FPS",
         "DEFAULT_STATS", "REF_WORK"}
FUNCTIONS = {"pick_seed", "build_generate", "load_stats", "work_of", "scales", "median", "estimate"}


def wanted(node):
    if isinstance(node, ast.FunctionDef):
        return node.name in FUNCTIONS
    if isinstance(node, ast.Assign):
        names = set()
        for target in node.targets:
            names |= {t.id for t in ast.walk(target) if isinstance(t, ast.Name)}
        return bool(names & NAMES)
    return False


tree = ast.parse((ROOT / "server.py").read_text(encoding="utf-8"))
nodes = [node for node in tree.body if wanted(node)]
sys.path.insert(0, str(ROOT))
import profiles  # noqa: E402  (pure data + graph helpers, safe to import without GPU deps)

saved_stats = {}
scope = {"json": json, "random": random, "time": time, "ROOT": ROOT, "profiles": profiles, "bypass": profiles.bypass,
         "STATS_PATH": None,
         "has_chunk_ffn": lambda cfg: False, "load_json": lambda path, default: copy.deepcopy(saved_stats)}
exec(compile(ast.Module(body=nodes, type_ignores=[]), str(ROOT / "server.py"), "exec"), scope)


def dangling(wf):
    """Links that point at a node the graph no longer has."""
    return [(nid, key, v[0]) for nid, node in wf.items() for key, v in node["inputs"].items()
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in wf]


class GraphTest(unittest.TestCase):
    def build(self, task="T2VA", src_job=None, seed=1234, **extra):
        cfg = copy.deepcopy(scope["DEFAULT_CONFIG"])
        chosen = {"image": [], "video": [], "audio": []}
        req = {"seconds": 10, "seed": seed, "intensity": "off", **extra}
        return scope["build_generate"](cfg, "a cat walks in", chosen, task, req, (1280, 704), src_job)

    def test_full_resolution_8_steps_euler_simple(self):
        wf, seed = self.build()
        sampler = wf[scope["N_SAMPLER"]]
        self.assertEqual(sampler["class_type"], "SamplerCustom")
        inputs = sampler["inputs"]
        self.assertEqual((inputs["noise_seed"], seed, inputs["add_noise"], inputs["cfg"]), (1234, 1234, True, 1))
        self.assertEqual(inputs["sigmas"], [scope["N_SCHED"], 0])
        sched = wf[scope["N_SCHED"]]
        self.assertEqual((sched["class_type"], sched["inputs"]["scheduler"], sched["inputs"]["steps"]),
                         ("BasicScheduler", "simple", 8))
        self.assertEqual(wf[inputs["sampler"][0]]["inputs"]["sampler_name"], "euler")
        self.assertEqual(sched["inputs"]["model"], inputs["model"])  # sigmas come from the shifted model
        self.assertEqual((wf["333"]["inputs"]["shift_video"], wf["333"]["inputs"]["shift_audio"]), (12, 3.0000000000000004))
        self.assertEqual(dangling(wf), [])

    def test_no_low_resolution_pass_left(self):
        text = json.dumps(self.build()[0])
        for gone in ("SelfLift", "upscaler", "transition_step", "lowres_scale"):
            self.assertNotIn(gone, text)
        # an old page that still sends "fast" builds the same graph
        self.assertEqual(self.build()[0], self.build(fast=True)[0])

    def test_standard_mode_hangs_no_loras(self):
        # 标准 (the default) runs TurboFusion bare, like 高质量: its fused LightX2V already holds pika flex and turbo v4
        for intensity in ("off", "high"):
            wf, _ = self.build(intensity=intensity)
            self.assertNotIn("LoraLoaderModelOnly", [n["class_type"] for n in wf.values()])
            self.assertEqual(wf["331"]["inputs"]["model"], ["192", 0])  # small card: UNet → attention → sparse → shift
        self.assertEqual(scope["DEFAULT_CONFIG"]["loras"]["drama"], ["400"])  # still used by 原版
        self.assertNotIn("steps", scope["DEFAULT_CONFIG"])

    def test_extension_rewires_positive(self):
        wf, _ = self.build(task="I2VA", src_job={"tail_name": "tail.mp4"})
        self.assertEqual(wf[scope["N_SAMPLER"]]["inputs"]["positive"], ["mc", 0])
        # H3 Motion Context 0.8.0 made these required; the pre-0.8 behavior is pinned without Geiru drop
        mc = wf["mc"]["inputs"]
        self.assertEqual((mc["hold"], mc["geiru_drop"], mc["sound_release"]), ("pinned", False, 12))
        self.assertEqual(dangling(wf), [])


class TimingTest(unittest.TestCase):
    JOB = {"width": 1664, "height": 928, "seconds": 123 / 24, "steps": 8}  # exactly REF_WORK

    def setUp(self):
        saved_stats.clear()

    def test_old_selflift_stats_carry_over(self):
        saved_stats.update({"pre": 20.0, "low_step": 3.0, "high_step": 11.0, "transition": 2.0, "post": 30.0,
                            "rewrite": 40.0, "runs": 5})
        stats = scope["load_stats"]()
        self.assertEqual((stats["step"], stats["pre"], stats["post"], stats["runs"]), (11.0, 20.0, 30.0, 5))
        for gone in ("low_step", "high_step", "transition"):
            self.assertNotIn(gone, stats)
        saved_stats.clear()
        self.assertEqual(scope["load_stats"](), scope["DEFAULT_STATS"])

    def test_queued_estimate_is_pre_steps_post(self):
        stats = scope["DEFAULT_STATS"]
        stage, _, eta = scope["estimate"](self.JOB, None, stats)
        self.assertEqual(stage, "queued")
        self.assertAlmostEqual(eta, stats["pre"] + 8 * stats["step"] + stats["post"], places=3)

    def test_sampling_uses_measured_step_time(self):
        now = time.time()
        st = {"started": now - 40, "node": scope["N_SAMPLER"], "node_since": now - 25, "nodes_seen": {},
              "steps": [(now - 20, 1), (now - 15, 2), (now - 10, 3)]}
        stage, percent, eta = scope["estimate"](self.JOB, st, scope["DEFAULT_STATS"])
        self.assertEqual(stage, "sample")
        self.assertAlmostEqual(eta, 5 * 5.0 - 10 + scope["DEFAULT_STATS"]["post"], delta=0.5)
        self.assertTrue(0 < percent < 100)

    def test_after_sampling_is_decode(self):
        now = time.time()
        st = {"started": now - 90, "node": scope["N_DECODE"], "node_since": now - 3,
              "nodes_seen": {scope["N_SAMPLER"]: 70}, "steps": [(now - 20 + i, i) for i in range(1, 9)]}
        self.assertEqual(scope["estimate"](self.JOB, st, scope["DEFAULT_STATS"])[0], "decode")


if __name__ == "__main__":
    unittest.main()
