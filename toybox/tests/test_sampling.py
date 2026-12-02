"""Build the real Toybox video graph and timing estimates without importing GPU/media dependencies."""
import ast
import copy
import json
from pathlib import Path
import random
import threading
import sys
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
NAMES = {"DEFAULT_CONFIG", "TEMPLATE_PATH", "N_COND", "N_SAMPLER", "N_SCHED", "N_CHUNK", "N_VAE", "N_AVAE",
         "N_CLIP", "N_SECONDS", "N_DECODE", "N_ADECODE", "N_PREVIEW", "PREVIEW_ONLY", "FPS",
         "DEFAULT_STATS", "REF_WORK", "STATS_SHARED", "LOW_RATIO"}
FUNCTIONS = {"pick_seed", "build_generate", "load_stats", "update_stats", "work_of", "scales", "median", "estimate",
             "low_steps", "split_durations", "learn", "run_seconds", "attention_choice"}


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
def save_stats(path, data):
    saved_stats.clear()
    saved_stats.update(copy.deepcopy(data))


scope = {"json": json, "random": random, "time": time, "ROOT": ROOT, "profiles": profiles, "bypass": profiles.bypass,
         "STATS_PATH": None, "lock": threading.Lock(), "save_json": save_stats,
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

    def test_standard_mode_hangs_only_action_loras(self):
        # 高质量 (the default) hangs no LoRA of its own: its DMAD+PDMD distillation is baked in, so it needs
        # neither turbo nor pika flex. 动作强度 关 leaves it bare; 低/中/高 hang the 动作 group only.
        wf, _ = self.build(intensity="off")
        self.assertNotIn("LoraLoaderModelOnly", [n["class_type"] for n in wf.values()])
        self.assertEqual(wf["331"]["inputs"]["model"], ["192", 0])  # small card: UNet → attention → sparse → shift
        wf, _ = self.build(intensity="high")
        self.assertEqual(sorted(k for k, n in wf.items() if n["class_type"] == "LoraLoaderModelOnly"), ["342", "343", "344"])
        self.assertEqual(wf["342"]["inputs"]["model"], ["192", 0])  # Mystic (400, 不用) bypassed: UNet → Combat → …
        self.assertEqual(dangling(wf), [])
        self.assertNotIn("drama", scope["DEFAULT_CONFIG"]["loras"])  # the 文戏 group went with 基础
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

    def test_sampling_times_are_kept_per_card(self):
        # an older version's top-level timings came from an unknown card (often an L4): a known card ignores them
        saved_stats.update({"pre": 20.0, "step": 30.0, "step_quality": 25.0, "high_step": 11.0, "rewrite": 40.0,
                            "img_api": 9.0, "gpus": {"G4": {"step": 4.0, "step_quality": 3.0}}})
        g4 = scope["load_stats"]("G4")
        self.assertEqual((g4["step"], g4["step_quality"], g4["pre"], g4["rewrite"], g4["img_api"]),
                         (4.0, 3.0, scope["DEFAULT_STATS"]["pre"], 40.0, 9.0))
        self.assertEqual(scope["load_stats"]("L4")["step"], scope["DEFAULT_STATS"]["step"])
        legacy = scope["load_stats"]()
        self.assertEqual((legacy["step"], legacy["step_quality"], legacy["pre"]), (30.0, 25.0, 20.0))
        self.assertNotIn("high_step", legacy)
        saved_stats.clear()
        self.assertEqual(scope["load_stats"](), scope["DEFAULT_STATS"])

    def test_update_stats_puts_sampling_under_the_card(self):
        scope["update_stats"]({"step_classic": 10.0, "img_api": 20.0}, gpu="G4")
        scope["update_stats"]({"step_classic": 20.0}, gpu="G4")
        self.assertEqual(saved_stats, {"img_api": 20.0, "gpus": {"G4": {"step_classic": 14.0}}})

    def test_selflift_queued_estimate_counts_low_steps_cheaper(self):
        job = dict(self.JOB, profile="classic")
        stats = dict(scope["DEFAULT_STATS"], step_classic=10.0, low_classic=2.0)
        eta = scope["estimate"](job, None, stats)[2]
        self.assertAlmostEqual(eta, stats["pre"] + 4 * 2.0 + 4 * 10.0 + stats["post"], places=3)
        # not measured yet: low steps at the default ratio of the full-resolution step
        eta = scope["estimate"](job, None, scope["DEFAULT_STATS"])[2]
        step = scope["DEFAULT_STATS"]["step"]
        self.assertAlmostEqual(eta, stats["pre"] + 4 * step * scope["LOW_RATIO"] + 4 * step + stats["post"], places=3)
        # 🗣 数字人 samples one pass even in classic mode
        self.assertEqual(scope["low_steps"](dict(job, mode="dh")), 0)
        # jobs record their low steps; a 基础 job from before that has none still counts 4, any other 0
        self.assertEqual(scope["low_steps"](dict(self.JOB, profile="balanced", low_steps=4)), 4)
        self.assertEqual(scope["low_steps"](dict(self.JOB, profile="balanced")), 0)
        self.assertEqual(scope["low_steps"](dict(self.JOB, profile="classic")), 4)

    def test_overridden_attention_is_timed_apart(self):
        stats = dict(scope["DEFAULT_STATS"], step_hybrid=40.0, **{"step_hybrid+sparse": 6.0})
        eta = lambda job: scope["estimate"](job, None, stats)[2]
        base = dict(self.JOB, profile="hybrid")
        self.assertAlmostEqual(eta(base) - eta(dict(base, timing="hybrid+sparse")), 8 * (40.0 - 6.0), places=3)
        now = time.time()
        st = {"started": now - 100, "finished": now - 30, "steps": [(now - 90 + 5 * i, i + 1) for i in range(8)]}
        scope["learn"](dict(base, timing="hybrid+sparse"), st, "G4")
        self.assertEqual(saved_stats["gpus"]["G4"], {"pre": 10.0, "post": 25.0, "step_hybrid+sparse": 5.0})

    def test_learn_splits_selflift_steps(self):
        now = time.time()
        # low steps 2 s apart, the switch step holds the upscale, full-resolution steps 10 s apart
        times = [0, 2, 4, 6, 20, 30, 40, 50]
        st = {"started": now - 100, "finished": now - 100 + 60,
              "steps": [(now - 100 + 5 + t, i + 1) for i, t in enumerate(times)]}
        scope["learn"](dict(self.JOB, profile="classic"), st, "G4")
        card = saved_stats["gpus"]["G4"]
        self.assertEqual((card["low_classic"], card["step_classic"]), (2.0, 10.0))
        self.assertEqual(scope["run_seconds"](st), 60)
        self.assertIsNone(scope["run_seconds"]({"started": None}))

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
