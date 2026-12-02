"""The five production modes: graphs for every task, card-size variants, availability and download lists."""
import ast
import copy
import json
from pathlib import Path
import random
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import profiles  # noqa: E402

NAMES = {"DEFAULT_CONFIG", "N_COND", "N_SAMPLER", "N_SCHED", "N_BRIDGE", "N_CHUNK", "N_VAE", "N_AVAE", "N_CLIP",
         "N_SECONDS", "N_DECODE", "N_ADECODE", "N_PREVIEW", "PREVIEW_ONLY", "FPS"}
FUNCTIONS = {"pick_seed", "build_generate", "attention_choice", "attention_fields"}
tree = ast.parse((ROOT / "server.py").read_text(encoding="utf-8"))
nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in FUNCTIONS
         or isinstance(n, ast.Assign) and {t.id for tg in n.targets for t in ast.walk(tg) if isinstance(t, ast.Name)} & NAMES]
scope = {"json": json, "random": random, "time": time, "ROOT": ROOT, "profiles": profiles, "bypass": profiles.bypass,
         "has_chunk_ffn": lambda cfg: False}
exec(compile(ast.Module(body=nodes, type_ignores=[]), str(ROOT / "server.py"), "exec"), scope)

L4 = {"name": "NVIDIA L4", "cap": "8.9", "vram_gib": 22.5, "ram_gib": 53.0}
A100_40 = {"name": "NVIDIA A100-SXM4-40GB", "cap": "8.0", "vram_gib": 39.5, "ram_gib": 83.5}
A100_80 = {"name": "NVIDIA A100-SXM4-80GB", "cap": "8.0", "vram_gib": 79.1, "ram_gib": 167.1}
G4 = {"name": "NVIDIA RTX PRO 6000 Blackwell Server Edition", "cap": "12.0", "vram_gib": 95.6, "ram_gib": 176.9}
CARDS = {"L4": L4, "A100_80": A100_80, "G4": G4}
IMG = {"comfy_name": "ref.png"}


def dangling(wf):
    return [(k, key, v[0]) for k, n in wf.items() for key, v in n["inputs"].items()
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in wf]


def classes(wf):
    return [n["class_type"] for n in wf.values()]


def build(profile, gpu, task="Ref2VA", images=1, src_job=None, intensity="off", attention=None):
    chosen = {"image": [dict(IMG) for _ in range(images)], "video": [], "audio": []}
    req = {"seconds": 10, "seed": 77, "intensity": intensity, "attention": attention}
    return scope["build_generate"](copy.deepcopy(scope["DEFAULT_CONFIG"]), "a cat", chosen, task, req, (1280, 704),
                                   src_job, profile, gpu)


class VideoGraphTest(unittest.TestCase):
    def test_every_mode_every_task(self):
        tasks = [("Ref2VA", 1, None), ("Ref2VA+extend", 1, {"tail_name": "t.mp4"}), ("I2VA", 1, None),
                 ("FL2VA", 2, None), ("T2VA", 0, None)]
        for card, gpu in CARDS.items():
            for pid in profiles.ORDER:
                if profiles.hardware_problem(pid, gpu):
                    continue
                spec = profiles.spec(pid, gpu)
                for task, images, src in tasks:
                    name = task.split("+")[0]
                    with self.subTest(card=card, mode=pid, task=task):
                        if spec.get("ref_only") and name != "Ref2VA":
                            with self.assertRaises(ValueError):
                                build(pid, gpu, name, images, src)
                            continue
                        wf, seed = build(pid, gpu, name, images, src, intensity="mid")
                        self.assertEqual(dangling(wf), [])
                        self.assertEqual(seed, 77)
                        ct = classes(wf)
                        unet = next(n for n in wf.values() if n["class_type"] == "UNETLoader")["inputs"]["unet_name"]
                        clip = next(n for n in wf.values() if n["class_type"] == "CLIPLoader")["inputs"]["clip_name"]
                        vaes = [n["inputs"]["vae_name"] for n in wf.values() if n["class_type"] == "VAELoader"]
                        self.assertEqual(unet, profiles.name(spec["files"]["unet"]))
                        self.assertEqual(clip, profiles.name(spec["files"]["te"]))
                        self.assertIn(profiles.name(spec["files"]["vae"]), vaes)
                        self.assertIn("minimax_h3_audio_vae_fp32.safetensors", vaes)
                        loras = {n["inputs"]["lora_name"] for n in wf.values() if n["class_type"] == "LoraLoaderModelOnly"}
                        # 动作强度 mid: every mode hangs the 动作 group; only the modes with their own stack add 文戏
                        action = {"H3_Combat_V2.safetensors", "H3_SPEED_slider.safetensors", "Motion_Repair.safetensors"}
                        self.assertEqual(action <= loras, spec.get("action_loras", True), loras)
                        self.assertEqual("MysticXXX_MMH3-V2.safetensors" in loras, spec["loras"] != "none")
                        self.assertEqual("BlockSparseAttention" in ct, spec["sparse"])
                        self.assertEqual("MiniMaxH3SemanticBridgeApplyT8" in ct, spec["bridge"])
                        sampler = wf[scope["N_SAMPLER"]]
                        sched = wf[scope["N_SCHED"]]
                        self.assertEqual(sched["inputs"]["steps"], 8)
                        if pid == "classic":
                            self.assertEqual(sampler["class_type"], "SelfLiftH3Sampler")
                            self.assertEqual((sampler["inputs"]["transition_step"], sampler["inputs"]["seed"]), (4, 77))
                            self.assertEqual((sched["class_type"], sched["inputs"]["scheduler"]), ("BasicScheduler", "simple"))
                        else:
                            self.assertEqual((sampler["class_type"], sampler["inputs"]["noise_seed"]), ("SamplerCustom", 77))
                            if spec["schedule"] == "beta57":
                                self.assertEqual((sched["class_type"], sched["inputs"]["alpha"], sched["inputs"]["beta"]),
                                                 ("BetaSamplingScheduler", 0.5, 0.7))
                            else:
                                self.assertEqual((sched["class_type"], sched["inputs"]["scheduler"]), ("BasicScheduler", "simple"))
                        if src:
                            mc = wf["mc"]["inputs"]
                            self.assertEqual(wf[scope["N_SAMPLER"]]["inputs"]["positive"], ["mc", 0])
                            self.assertEqual((mc["hold"], mc["geiru_drop"]), ("pinned", False))

    def test_classic_keeps_the_original_stack(self):
        wf, _ = build("classic", L4)
        loras = sorted(n["inputs"]["lora_name"] for n in wf.values() if n["class_type"] == "LoraLoaderModelOnly")
        self.assertTrue(any(name.startswith("pika_h3_flex") for name in loras), loras)
        self.assertTrue(any(name.startswith("minimax_h3_turbo_v4") for name in loras), loras)
        self.assertEqual(wf[scope["N_SAMPLER"]]["inputs"]["upscaler_model"],
                         "minimax_h3_latent_upscaler_3d_fp16_V2.safetensors")

    def test_standard_matches_balanced_except_the_model(self):
        same = ("te", "vae", "loras", "sparse", "bridge", "schedule", "steps", "dh")
        for gpu in (L4, A100_80, G4):
            std, bal = profiles.spec("hybrid", gpu), profiles.spec("balanced", gpu)
            self.assertEqual({k: std[k] for k in same}, {k: bal[k] for k in same})
            self.assertEqual({k: v for k, v in std["files"].items() if k != "unet"},
                             {k: v for k, v in bal["files"].items() if k != "unet"})
            self.assertNotEqual(std["files"]["unet"], bal["files"]["unet"])
            a, b = build("hybrid", gpu)[0], build("balanced", gpu)[0]
            unet = lambda wf: next(n for n in wf.values() if n["class_type"] == "UNETLoader")
            unet(a)["inputs"]["unet_name"] = unet(b)["inputs"]["unet_name"]
            self.assertEqual(a, b)  # same graph once the model file is set aside
        self.assertNotIn("LoraLoaderModelOnly", classes(build("hybrid", L4)[0]))  # 动作强度 关: bare
        self.assertIn("BlockSparseAttention", classes(build("hybrid", L4)[0]))
        high = build("hybrid", G4, intensity="high")[0]
        strengths = {n["inputs"]["lora_name"]: n["inputs"]["strength_model"]
                     for n in high.values() if n["class_type"] == "LoraLoaderModelOnly"}
        self.assertEqual(strengths, {"H3_Combat_V2.safetensors": 0.845, "H3_SPEED_slider.safetensors": 2.6,
                                     "Motion_Repair.safetensors": 0.455})
        self.assertEqual(dangling(high), [])
        self.assertNotIn("BlockSparseAttention", classes(build("hybrid", G4)[0]))

    def test_balanced_on_small_and_big_cards(self):
        small, _ = build("balanced", L4)
        big, _ = build("balanced", A100_80)
        vae = lambda wf: [n["inputs"]["vae_name"] for n in wf.values() if n["class_type"] == "VAELoader"]
        self.assertIn("minimax_h3_video_vae_int8_convrot.safetensors", vae(small))
        self.assertIn("BlockSparseAttention", classes(small))
        self.assertIn("minimax_h3_video_vae_fp16.safetensors", vae(big))
        self.assertNotIn("BlockSparseAttention", classes(big))
        self.assertNotIn("ModelAttentionBackend", classes(big))

    def test_speed_picks_the_card_format_and_needs_references(self):
        g4, _ = build("speed", G4)
        a100, _ = build("speed", A100_80)
        unet = lambda wf: next(n for n in wf.values() if n["class_type"] == "UNETLoader")["inputs"]["unet_name"]
        self.assertEqual(unet(g4), "fasth3_omniref_qad_nvfp4_comfy.safetensors")
        self.assertEqual(unet(a100), "fasth3_omniref_8step_pruned_int8_convrot.safetensors")
        with self.assertRaises(ValueError):
            build("speed", G4, "Ref2VA", images=0)
        with self.assertRaises(ValueError):
            build("speed", G4, "T2VA", images=0)


class ScheduleTest(unittest.TestCase):
    def test_native_modes_use_simple_like_fxwl(self):
        for pid in ("quality", "balanced", "hybrid", "speed"):
            self.assertEqual(profiles.PROFILES[pid]["schedule"], "simple", pid)

    def test_beta57_option_still_builds(self):
        wf = json.loads((ROOT / "WF.json").read_text(encoding="utf-8"))
        original = profiles.PROFILES["balanced"]["schedule"]
        try:
            profiles.PROFILES["balanced"]["schedule"] = "beta57"
            profiles.apply(wf, "balanced", L4)
        finally:
            profiles.PROFILES["balanced"]["schedule"] = original
        sched = next(n for n in wf.values() if n["class_type"] == "BetaSamplingScheduler")["inputs"]
        self.assertEqual((sched["steps"], sched["alpha"], sched["beta"]), (8, 0.5, 0.7))


class ActionLoraTest(unittest.TestCase):
    def test_speed_takes_no_lora(self):
        wf, _ = build("speed", G4, intensity="high")
        self.assertNotIn("LoraLoaderModelOnly", classes(wf))
        self.assertEqual(dangling(wf), [])
        self.assertFalse(any("loras/" in f[1] for f in profiles.files("speed", G4)))
        modes = {m["id"]: m for m in profiles.available(G4, lambda f: True, lambda c: True)}
        self.assertEqual({k: m["intensity"] for k, m in modes.items()},
                         {"quality": True, "balanced": True, "hybrid": True, "classic": True, "speed": False})

    def test_bare_mode_counts_as_installed_without_loras(self):
        no_loras = lambda f: "loras/" not in f[1]
        modes = {m["id"]: m for m in profiles.available(G4, no_loras, lambda c: True)}
        self.assertTrue(modes["hybrid"]["available"])
        self.assertFalse(modes["classic"]["available"])  # its own stack needs them


class AttentionTest(unittest.TestCase):
    """注意力 on the page: 自动 follows the mode, sparse / dense override it, a small card stays sparse."""

    def test_override_on_a_big_card(self):
        for pid in ("hybrid", "balanced", "quality"):
            with self.subTest(mode=pid):
                self.assertNotIn("BlockSparseAttention", classes(build(pid, G4)[0]))
                sparse, _ = build(pid, G4, attention="sparse")
                self.assertIn("BlockSparseAttention", classes(sparse))
                self.assertIn("ModelAttentionBackend", classes(sparse))
                self.assertEqual(dangling(sparse), [])
                self.assertEqual(build(pid, G4, attention="dense")[0], build(pid, G4)[0])
        dense, _ = build("classic", G4, attention="dense")
        self.assertNotIn("BlockSparseAttention", classes(dense))
        self.assertEqual(dangling(dense), [])

    def test_small_card_stays_sparse(self):
        self.assertIn("BlockSparseAttention", classes(build("balanced", L4, attention="dense")[0]))
        self.assertTrue(profiles.spec("balanced", L4, sparse=False)["sparse"])

    def test_page_fields_and_timing_names(self):
        g4 = {m["id"]: m for m in profiles.available(G4, lambda f: True, lambda c: True)}
        self.assertEqual((g4["hybrid"]["sparse"], g4["classic"]["sparse"], g4["hybrid"]["sparse_locked"]),
                         (False, True, False))
        self.assertTrue(profiles.available(L4, lambda f: True, lambda c: True)[0]["sparse_locked"])
        self.assertEqual(profiles.timing_key("hybrid", G4), "hybrid")
        self.assertEqual(profiles.timing_key("hybrid", G4, False), "hybrid")
        self.assertEqual(profiles.timing_key("hybrid", G4, True), "hybrid+sparse")
        self.assertEqual(profiles.timing_key("classic", G4, False), "classic+dense")
        self.assertEqual(profiles.timing_key("balanced", L4, False), "balanced")
        self.assertEqual(scope["attention_fields"]("hybrid", G4, scope["attention_choice"]({"attention": "sparse"})),
                         {"attention": "sparse", "timing": "hybrid+sparse"})
        self.assertIsNone(scope["attention_choice"]({"attention": "auto"}))

    def test_dh_override(self):
        wf = json.loads((ROOT / "DH.json").read_text(encoding="utf-8"))
        profiles.apply(wf, "hybrid", G4, kind="dh", sparse=True)
        self.assertIn("BlockSparseAttention", classes(wf))
        self.assertEqual(dangling(wf), [])


class DigitalHumanTest(unittest.TestCase):
    def test_dh_graph_per_mode(self):
        for pid in profiles.ORDER:
            gpu = G4 if profiles.hardware_problem(pid, L4) else L4
            with self.subTest(mode=pid):
                wf = json.loads((ROOT / "DH.json").read_text(encoding="utf-8"))
                spec = profiles.apply(wf, pid, gpu, kind="dh")
                profiles.set_seed(wf, 5)
                ks = next(n for n in wf.values() if n["class_type"] == "KSampler")["inputs"]
                self.assertEqual((ks["sampler_name"], ks["steps"], ks["seed"]), (*spec["dh"], 5))
                unet = next(n for n in wf.values() if n["class_type"] == "UNETLoader")["inputs"]["unet_name"]
                self.assertEqual(unet, profiles.name(spec["files"]["unet"]))
                self.assertEqual("BlockSparseAttention" in classes(wf), spec["sparse"])
                self.assertEqual(dangling(wf), [])
        self.assertEqual(profiles.PROFILES["classic"]["dh"], ("res_multistep", 6))


class AvailabilityTest(unittest.TestCase):
    def modes(self, gpu, has_file=lambda f: True, has_node=lambda c: True):
        return {m["id"]: m for m in profiles.available(gpu, has_file, has_node)}

    def test_card_thresholds(self):
        cases = {"L4": (L4, {"hybrid", "classic", "balanced"}),
                 "A100_40": (A100_40, {"hybrid", "classic", "balanced", "speed"}),
                 "G4": (G4, set(profiles.ORDER))}
        for card, (gpu, want) in cases.items():
            with self.subTest(card=card):
                modes = self.modes(gpu)
                self.assertEqual({k for k, m in modes.items() if m["available"]}, want)
                for k in set(profiles.ORDER) - want:
                    self.assertIn("不足", modes[k]["reason"])

    def test_missing_files_or_nodes(self):
        modes = self.modes(L4, has_file=lambda f: "Hybrid" not in f[1], has_node=lambda c: c != "SelfLiftH3Sampler")
        self.assertTrue(modes["balanced"]["available"])
        self.assertIn("未安装", modes["hybrid"]["reason"])
        self.assertIn("未安装", modes["classic"]["reason"])
        self.assertEqual(profiles.default_mode(list(modes.values())), "balanced")
        no_default = self.modes(L4, has_file=lambda f: "dmad_pdmd" not in f[1])
        self.assertEqual(profiles.default_mode(list(no_default.values())), "hybrid")  # best available
        nothing = self.modes(L4, has_file=lambda f: False)
        self.assertEqual(profiles.default_mode(list(nothing.values())), "balanced")
        self.assertTrue(self.modes(G4)["speed"]["ref_only"])
        self.assertFalse(self.modes(G4)["quality"]["loras"])

    def test_unknown_card_is_small(self):
        self.assertEqual({k for k, m in self.modes({}).items() if m["available"]}, {"hybrid", "classic", "balanced"})


class NamingTest(unittest.TestCase):
    def test_names_carry_the_combination_and_quality_order(self):
        self.assertEqual(profiles.ORDER, ("quality", "balanced", "hybrid", "classic", "speed"))
        labels = [profiles.PROFILES[p]["label"] for p in profiles.ORDER]
        self.assertEqual(labels, ["极致画质（dmad_pdmd BF16）", "高质量（dmad_pdmd INT8）", "官方底模（Hybrid DMAD-PDMD INT8）",
                                  "基础（PRISM INT8＋SelfLift）", "高速（FastH3 Omni）"])
        self.assertEqual(profiles.DEFAULT, "balanced")
        self.assertEqual(profiles.name(profiles.spec("hybrid", L4)["files"]["unet"]),
                         "Minimax-H3-Hybrid-DMAD-PDMD_int8.safetensors")


class RetiredModeTest(unittest.TestCase):
    """标准 (turbofusion) was retired for 高质量: old ids keep working everywhere they can come from."""

    def test_old_id_runs_its_replacement(self):
        self.assertEqual(profiles.resolve("turbofusion"), "balanced")
        self.assertEqual(profiles.resolve("hybrid"), "hybrid")
        self.assertNotIn("turbofusion", profiles.ORDER)
        old, new = profiles.spec("turbofusion", G4), profiles.spec("balanced", G4)
        self.assertEqual((old["id"], old["files"]), ("balanced", new["files"]))
        self.assertEqual(build("turbofusion", G4)[0], build("balanced", G4)[0])
        self.assertEqual(profiles.timing_key("turbofusion", G4, True), "balanced+sparse")

    def test_notebook_copies_made_before_the_change(self):
        # an old ① still asks for 'turbofusion' by name: it installs and labels 高质量 instead of failing
        self.assertIsNone(profiles.hardware_problem("turbofusion", L4))
        self.assertEqual(profiles.PROFILES["turbofusion"]["label"], "高质量（dmad_pdmd INT8）")
        self.assertEqual(profiles.files_for(["turbofusion"], L4), profiles.files_for(["balanced"], L4))
        with self.assertRaises(KeyError):
            profiles.PROFILES["nope"]


class DownloadListTest(unittest.TestCase):
    def test_shared_files_once(self):
        files = profiles.files_for(["hybrid", "balanced"], L4)
        self.assertEqual(len(files), len(set(files)))
        names = [profiles.name(f) for f in files]
        self.assertEqual(names.count("qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"), 1)
        self.assertIn("Sulphur3_10ErosMax_SingularityV2_TriPRISM_dmad_pdmd_realism_int8_convrot.safetensors", names)
        self.assertNotIn("minimax_h3_video_vae_fp16.safetensors", names)  # L4 keeps the int8 VAE

    def test_mode_specific_files(self):
        classic = [profiles.name(f) for f in profiles.files("classic", L4)]
        for want in ("Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8.safetensors", "pika_h3_flex_ref2va_v1_bf16.safetensors",
                     "minimax_h3_latent_upscaler_3d_fp16_V2.safetensors"):
            self.assertIn(want, classic)
        quality = [profiles.name(f) for f in profiles.files("quality", G4)]
        self.assertIn("qwen3vl_32b_minimax_h3_bf16.safetensors", quality)
        self.assertIn("minimax_h3_video_vae_fp16.safetensors", quality)
        self.assertFalse(any("loras/" in f[1] for f in profiles.required_files("quality", G4)))
        # downloaded anyway, for 动作强度 on a bare mode
        self.assertEqual([f for f in profiles.files("quality", G4) if "loras/" in f[1]], profiles.TOYBOX_LORAS)
        self.assertEqual(len(profiles.files("classic", L4)), len(set(profiles.files("classic", L4))))
        speed_a100 = profiles.files("speed", A100_80)
        self.assertIn(("FastVideo/FastH3-Omni-Comfy", "diffusion_models/fasth3_omniref_8step_pruned_int8_convrot.safetensors",
                       "diffusion_models"), speed_a100)


if __name__ == "__main__":
    unittest.main()
