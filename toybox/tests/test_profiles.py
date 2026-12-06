"""The models and the per-job choices (sampling, attention, 动作强度): graphs for every task, card-size
variants, availability, download lists and the retired ids."""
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

NAMES = {"DEFAULT_CONFIG", "TEMPLATE_PATH", "N_COND", "N_SAMPLER", "N_SCHED", "N_CHUNK", "N_VAE", "N_AVAE", "N_CLIP",
         "N_SECONDS", "N_DECODE", "N_ADECODE", "N_PREVIEW", "PREVIEW_ONLY", "FPS"}
FUNCTIONS = {"pick_seed", "build_generate", "attention_choice", "job_fields", "sampling_choice"}
tree = ast.parse((ROOT / "server.py").read_text(encoding="utf-8"))
nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in FUNCTIONS
         or isinstance(n, ast.Assign) and {t.id for tg in n.targets for t in ast.walk(tg) if isinstance(t, ast.Name)} & NAMES]
INSTALLED = {"files": lambda f: True, "nodes": lambda c: True}  # what the fake ComfyUI has; tests swap these
scope = {"json": json, "random": random, "time": time, "ROOT": ROOT, "profiles": profiles, "bypass": profiles.bypass,
         "has_chunk_ffn": lambda cfg: False,
         "profile_list": lambda cfg, gpu: profiles.available(gpu, INSTALLED["files"], INSTALLED["nodes"])}
exec(compile(ast.Module(body=nodes, type_ignores=[]), str(ROOT / "server.py"), "exec"), scope)

L4 = {"name": "NVIDIA L4", "cap": "8.9", "vram_gib": 22.5, "ram_gib": 53.0}
A100_40 = {"name": "NVIDIA A100-SXM4-40GB", "cap": "8.0", "vram_gib": 39.5, "ram_gib": 83.5}
A100_80 = {"name": "NVIDIA A100-SXM4-80GB", "cap": "8.0", "vram_gib": 79.1, "ram_gib": 167.1}
G4 = {"name": "NVIDIA RTX PRO 6000 Blackwell Server Edition", "cap": "12.0", "vram_gib": 95.6, "ram_gib": 176.9}
CARDS = {"L4": L4, "A100_80": A100_80, "G4": G4}
IMG = {"comfy_name": "ref.png"}
ACTION = {"H3_Combat_V2.safetensors", "H3_SPEED_slider.safetensors", "Motion_Repair.safetensors"}


def dangling(wf):
    return [(k, key, v[0]) for k, n in wf.items() for key, v in n["inputs"].items()
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in wf]


def classes(wf):
    return [n["class_type"] for n in wf.values()]


def loras(wf):
    return {n["inputs"]["lora_name"] for n in wf.values() if n["class_type"] == "LoraLoaderModelOnly"}


def build(profile, gpu, task="Ref2VA", images=1, src_job=None, intensity="off", attention=None, two_stage=False):
    chosen = {"image": [dict(IMG) for _ in range(images)], "video": [], "audio": []}
    req = {"seconds": 10, "seed": 77, "intensity": intensity, "attention": attention}
    return scope["build_generate"](copy.deepcopy(scope["DEFAULT_CONFIG"]), "a cat", chosen, task, req, (1280, 704),
                                   src_job, profile, gpu, two_stage)


class VideoGraphTest(unittest.TestCase):
    def test_every_model_task_and_sampling(self):
        tasks = [("Ref2VA", 1, None), ("Ref2VA+extend", 1, {"tail_name": "t.mp4"}), ("I2VA", 1, None),
                 ("FL2VA", 2, None), ("T2VA", 0, None)]
        for card, gpu in CARDS.items():
            for pid in profiles.ORDER:
                if profiles.hardware_problem(pid, gpu):
                    continue
                for two_stage in (False, True):
                    if two_stage and not profiles.PROFILES[pid].get("two_stage_ok", True):
                        with self.assertRaises(ValueError):
                            build(pid, gpu, two_stage=True)
                        continue
                    for task, images, src in tasks:
                        name = task.split("+")[0]
                        spec = profiles.spec(pid, gpu, two_stage=two_stage, task=name)
                        with self.subTest(card=card, model=pid, two_stage=two_stage, task=task):
                            if spec.get("ref_only") and name != "Ref2VA":
                                with self.assertRaises(ValueError):
                                    build(pid, gpu, name, images, src)
                                continue
                            wf, seed = build(pid, gpu, name, images, src, intensity="mid", two_stage=two_stage)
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
                            # 动作强度 mid: the 动作 group, nothing else (Mystic is 不用 by default), plus the model's turbo LoRA
                            own = {profiles.name(spec["files"]["lora"])} if spec["files"].get("lora") else set()
                            self.assertEqual(loras(wf), (ACTION if spec.get("action_loras", True) else set()) | own)
                            sel = next(n for n in wf.values() if n["class_type"] == "KSamplerSelect")["inputs"]
                            self.assertEqual(sel["sampler_name"], spec["sampler"])
                            self.assertEqual("MiniMaxH3SigmaShift" in ct, spec["shift"] is not None)
                            self.assertEqual("BlockSparseAttention" in ct, spec["sparse"])
                            self.assertNotIn("MiniMaxH3SemanticBridgeApplyT8", ct)
                            sampler, sched = wf[scope["N_SAMPLER"]], wf[scope["N_SCHED"]]
                            self.assertEqual((sched["class_type"], sched["inputs"]["scheduler"], sched["inputs"]["steps"]),
                                             ("BasicScheduler", "simple", spec["steps"]))
                            if two_stage:
                                i = sampler["inputs"]
                                self.assertEqual(sampler["class_type"], "SelfLiftH3Sampler")
                                self.assertEqual((i["transition_step"], i["seed"], i["lowres_scale"], i["cfg"]), (4, 77, 0.6, 1))
                                self.assertEqual(i["upscaler_model"], "minimax_h3_latent_upscaler_3d_fp16_V2.safetensors")
                                self.assertEqual(i["vae"], [scope["N_VAE"], 0])
                                self.assertEqual(i["sigmas"], [scope["N_SCHED"], 0])
                            else:
                                self.assertEqual((sampler["class_type"], sampler["inputs"]["noise_seed"]), ("SamplerCustom", 77))
                            # the conditioning goes straight in (the semantic bridge is gone), or through the motion pin
                            self.assertEqual(sampler["inputs"]["positive"], ["mc", 0] if src else [scope["N_COND"], 0])
                            if src:
                                mc = wf["mc"]["inputs"]
                                self.assertEqual((mc["hold"], mc["geiru_drop"], mc["conditioning"]),
                                                 ("pinned", False, [scope["N_COND"], 0]))

    def test_hybrid_matches_balanced_except_the_model(self):
        same = ("te", "vae", "sparse", "schedule", "steps", "dh")
        for gpu in (L4, A100_80, G4):
            hyb, bal = profiles.spec("hybrid", gpu), profiles.spec("balanced", gpu)
            self.assertEqual({k: hyb[k] for k in same}, {k: bal[k] for k in same})
            self.assertNotEqual(hyb["files"]["unet"], bal["files"]["unet"])
            for two_stage in (False, True):
                a, b = build("hybrid", gpu, two_stage=two_stage)[0], build("balanced", gpu, two_stage=two_stage)[0]
                unet = lambda wf: next(n for n in wf.values() if n["class_type"] == "UNETLoader")
                unet(a)["inputs"]["unet_name"] = unet(b)["inputs"]["unet_name"]
                self.assertEqual(a, b)  # same graph once the model file is set aside

    def test_intensity_scales_the_action_group_only(self):
        self.assertEqual(loras(build("balanced", L4)[0]), set())  # 动作强度 关: no LoRA at all
        high = build("balanced", G4, intensity="high")[0]
        strengths = {n["inputs"]["lora_name"]: n["inputs"]["strength_model"]
                     for n in high.values() if n["class_type"] == "LoraLoaderModelOnly"}
        self.assertEqual(strengths, {"H3_Combat_V2.safetensors": 0.845, "H3_SPEED_slider.safetensors": 2.6,
                                     "Motion_Repair.safetensors": 0.455})
        self.assertEqual(dangling(high), [])
        self.assertEqual(scope["DEFAULT_CONFIG"]["loras"], {"action": ["342", "344", "343"]})
        self.assertEqual(loras(build("speed", G4, intensity="high")[0]), set())

    def test_small_and_big_cards(self):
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

    def test_one_template(self):
        self.assertFalse((ROOT / "WF_classic.json").exists())
        wf = json.loads((ROOT / "WF.json").read_text(encoding="utf-8"))
        self.assertNotIn("MiniMaxH3SemanticBridgeApplyT8", classes(wf))
        self.assertEqual(dangling(wf), [])


class SamplingTest(unittest.TestCase):
    """采样 on the page: 自动 = two stages at 1080P only; 两段式 is refused where it cannot run."""

    def tearDown(self):
        INSTALLED.update(files=lambda f: True, nodes=lambda c: True)

    def choose(self, sampling, resolution="1080P", profile="balanced", gpu=G4):
        return scope["sampling_choice"]({}, {"sampling": sampling, "resolution": resolution}, profile, gpu)

    def test_auto_follows_the_resolution(self):
        self.assertTrue(self.choose("auto", "1080P"))
        self.assertFalse(self.choose("auto", "720P"))
        self.assertFalse(self.choose(None, "480P"))
        self.assertTrue(self.choose("two_stage", "720P"))
        self.assertFalse(self.choose("full", "1080P"))

    def test_where_two_stage_cannot_run(self):
        self.assertFalse(self.choose("auto", "1080P", "speed"))
        with self.assertRaises(ValueError):
            self.choose("two_stage", "1080P", "speed")
        INSTALLED["nodes"] = lambda c: c != "SelfLiftH3Sampler"
        self.assertFalse(self.choose("auto", "1080P"))  # quietly one pass when SelfLift is not installed
        with self.assertRaisesRegex(ValueError, "SelfLift"):
            self.choose("two_stage")
        modes = {m["id"]: m for m in profiles.available(G4, INSTALLED["files"], INSTALLED["nodes"])}
        self.assertTrue(modes["balanced"]["available"])  # the model itself still runs
        self.assertEqual((modes["balanced"]["two_stage"], modes["speed"]["two_stage_reason"]),
                         (False, "这个模型不能用两段式"))

    def test_job_records_and_timing_names(self):
        self.assertEqual(scope["job_fields"]("balanced", G4, None, True),
                         {"attention": "dense", "sampling": "two_stage", "low_steps": 4, "timing": "balanced+2pass"})
        self.assertEqual(scope["job_fields"]("balanced", G4, True, False),
                         {"attention": "sparse", "sampling": "full", "low_steps": 0, "timing": "balanced+sparse"})
        self.assertEqual(profiles.timing_key("hybrid", G4, True, True), "hybrid+2pass+sparse")
        self.assertEqual(profiles.timing_key("balanced", L4, False), "balanced")  # small card: sparse anyway
        self.assertEqual(profiles.timing_key("balanced", G4), "balanced")


class ScheduleTest(unittest.TestCase):
    def test_models_use_simple_like_fxwl(self):
        for pid in profiles.ORDER:
            self.assertEqual((profiles.PROFILES[pid]["schedule"], profiles.PROFILES[pid]["steps"]), ("simple", 8), pid)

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


class AttentionTest(unittest.TestCase):
    """注意力 on the page: 自动 follows the model, sparse / dense override it, a small card stays sparse."""

    def test_override_on_a_big_card(self):
        for pid in ("hybrid", "balanced", "quality"):
            with self.subTest(model=pid):
                self.assertNotIn("BlockSparseAttention", classes(build(pid, G4)[0]))
                sparse, _ = build(pid, G4, attention="sparse", two_stage=True)
                self.assertIn("BlockSparseAttention", classes(sparse))
                self.assertIn("ModelAttentionBackend", classes(sparse))
                self.assertEqual(dangling(sparse), [])
                self.assertEqual(build(pid, G4, attention="dense")[0], build(pid, G4)[0])

    def test_small_card_stays_sparse(self):
        self.assertIn("BlockSparseAttention", classes(build("balanced", L4, attention="dense")[0]))
        self.assertTrue(profiles.spec("balanced", L4, sparse=False)["sparse"])
        self.assertIsNone(scope["attention_choice"]({"attention": "auto"}))
        self.assertTrue(profiles.available(L4, lambda f: True, lambda c: True)[0]["sparse_locked"])

    def test_dh_override(self):
        wf = json.loads((ROOT / "DH.json").read_text(encoding="utf-8"))
        profiles.apply(wf, "hybrid", G4, kind="dh", sparse=True)
        self.assertIn("BlockSparseAttention", classes(wf))
        self.assertEqual(dangling(wf), [])


class DigitalHumanTest(unittest.TestCase):
    def test_dh_graph_per_model(self):
        for pid in profiles.ORDER:
            gpu = G4 if profiles.hardware_problem(pid, L4) else L4
            with self.subTest(model=pid):
                wf = json.loads((ROOT / "DH.json").read_text(encoding="utf-8"))
                spec = profiles.apply(wf, pid, gpu, kind="dh")
                profiles.set_seed(wf, 5)
                ks = next(n for n in wf.values() if n["class_type"] == "KSampler")["inputs"]
                self.assertEqual((ks["sampler_name"], ks["steps"], ks["seed"]), (*spec["dh"], 5))
                self.assertEqual("LoraLoaderModelOnly" in classes(wf), bool(spec["files"].get("lora")))
                unet = next(n for n in wf.values() if n["class_type"] == "UNETLoader")["inputs"]["unet_name"]
                self.assertEqual(unet, profiles.name(spec["files"]["unet"]))
                self.assertEqual("BlockSparseAttention" in classes(wf), spec["sparse"])
                self.assertEqual(dangling(wf), [])


class AvailabilityTest(unittest.TestCase):
    def modes(self, gpu, has_file=lambda f: True, has_node=lambda c: True):
        return {m["id"]: m for m in profiles.available(gpu, has_file, has_node)}

    def test_card_thresholds(self):
        cases = {"L4": (L4, {"hybrid", "balanced", "official"}),
                 "A100_40": (A100_40, {"hybrid", "balanced", "official", "speed"}),
                 "G4": (G4, set(profiles.ORDER))}
        for card, (gpu, want) in cases.items():
            with self.subTest(card=card):
                modes = self.modes(gpu)
                self.assertEqual({k for k, m in modes.items() if m["available"]}, want)
                for k in set(profiles.ORDER) - want:
                    self.assertIn("不足", modes[k]["reason"])

    def test_missing_files(self):
        modes = self.modes(L4, has_file=lambda f: "Hybrid" not in f[1])
        self.assertTrue(modes["balanced"]["available"])
        self.assertIn("未安装", modes["hybrid"]["reason"])
        self.assertEqual(profiles.default_mode(list(modes.values())), "balanced")
        no_default = self.modes(L4, has_file=lambda f: "dmad_pdmd" not in f[1])
        self.assertEqual(profiles.default_mode(list(no_default.values())), "hybrid")  # best available
        nothing = self.modes(L4, has_file=lambda f: False)
        self.assertEqual(profiles.default_mode(list(nothing.values())), "balanced")
        # LoRAs and the upscaler are optional: without them the model runs, only 动作强度 / 两段式 can't
        bare = self.modes(G4, has_file=lambda f: f[2] not in ("loras", "latent_upscale_models"))
        self.assertTrue(bare["balanced"]["available"])
        self.assertFalse(bare["balanced"]["two_stage"])

    def test_page_fields(self):
        g4 = self.modes(G4)
        self.assertEqual({k: (m["intensity"], m["two_stage"]) for k, m in g4.items()},
                         {"quality": (True, True), "balanced": (True, True), "hybrid": (True, True),
                          "official": (True, False), "speed": (False, False)})
        self.assertTrue(g4["speed"]["ref_only"])
        self.assertEqual((g4["balanced"]["sparse"], g4["balanced"]["sparse_locked"]), (False, False))

    def test_unknown_card_is_small(self):
        self.assertEqual({k for k, m in self.modes({}).items() if m["available"]}, {"hybrid", "balanced", "official"})


class NamingTest(unittest.TestCase):
    def test_names_and_quality_order(self):
        self.assertEqual(profiles.ORDER, ("quality", "balanced", "hybrid", "official", "speed"))
        labels = [profiles.PROFILES[p]["label"] for p in profiles.ORDER]
        self.assertEqual(labels, ["极致画质（dmad_pdmd BF16）", "高质量（dmad_pdmd INT8）", "官方底模（Hybrid DMAD-PDMD INT8）",
                                  "官方（Turbo LoRA）", "高速（FastH3 Omni）"])
        self.assertEqual(profiles.DEFAULT, "balanced")
        self.assertEqual(profiles.name(profiles.spec("hybrid", L4)["files"]["unet"]),
                         "Minimax-H3-Hybrid-DMAD-PDMD_int8.safetensors")


class OfficialModelTest(unittest.TestCase):
    """官方（Turbo LoRA）follows Comfy-Org's templates: Ref2VA weights + 4-step turbo for references and 🗣,
    FL2VA weights + 8-step turbo for frames and text, res_multistep, no sigma shift, no two stages."""

    def unet(self, wf):
        return next(n for n in wf.values() if n["class_type"] == "UNETLoader")["inputs"]["unet_name"]

    def test_variant_per_task(self):
        for task, images, unet, lora, steps in (
                ("Ref2VA", 1, "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
                 "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors", 4),
                ("I2VA", 1, "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                 "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", 8),
                ("T2VA", 0, "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                 "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", 8)):
            with self.subTest(task=task):
                wf, _ = build("official", G4, task, images)
                self.assertEqual(self.unet(wf), unet)
                self.assertEqual(wf["tl"]["inputs"], {"model": ["192", 0], "lora_name": lora, "strength_model": 1.0})
                self.assertEqual(wf[scope["N_SCHED"]]["inputs"]["steps"], steps)
                self.assertEqual(wf["255"]["inputs"]["sampler_name"], "res_multistep")
                self.assertNotIn("MiniMaxH3SigmaShift", classes(wf))
                self.assertEqual(dangling(wf), [])
                # the turbo LoRA sits right after the model; nothing else reads the bare UNET any more
                readers = [k for k, n in wf.items() for v in n["inputs"].values() if v == ["192", 0]]
                self.assertEqual(readers, ["tl"])

    def test_turbo_lora_stays_with_intensity(self):
        off, high = build("official", G4)[0], build("official", G4, intensity="high")[0]
        self.assertEqual(loras(off), {"minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors"})
        self.assertEqual(loras(high), ACTION | loras(off))
        self.assertEqual(dangling(high), [])

    def test_no_two_stages_and_files(self):
        with self.assertRaises(ValueError):
            build("official", G4, two_stage=True)
        names = [profiles.name(f) for f in profiles.required_files("official", G4)]
        for want in ("minimax_h3_ref2va_pruned_int8_convrot.safetensors", "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                     "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors",
                     "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"):
            self.assertIn(want, names)
        self.assertNotIn(profiles.UPSCALER, profiles.files("official", G4))
        self.assertEqual(profiles.timing_key("official", G4, task="Ref2VA"), "official+ref")
        self.assertEqual(profiles.timing_key("official", G4, True, task="T2VA"), "official+fl+sparse")
        self.assertEqual(scope["job_fields"]("official", G4, None, False, "FL2VA")["timing"], "official+fl")


class RetiredModeTest(unittest.TestCase):
    """标准 (turbofusion) and 基础 (classic) were retired for 高质量: old ids keep working wherever they come from."""

    def test_old_ids_run_their_replacement(self):
        for old in ("turbofusion", "classic"):
            with self.subTest(old=old):
                self.assertEqual(profiles.resolve(old), "balanced")
                self.assertNotIn(old, profiles.ORDER)
                spec, new = profiles.spec(old, G4), profiles.spec("balanced", G4)
                self.assertEqual((spec["id"], spec["files"]), ("balanced", new["files"]))
                self.assertEqual(build(old, G4)[0], build("balanced", G4)[0])
        self.assertEqual(profiles.timing_key("classic", G4, True, True), "balanced+2pass+sparse")

    def test_notebook_copies_made_before_the_change(self):
        # an old ① still asks for 'turbofusion' / 'classic' by name: it installs and labels 高质量 instead of failing
        for old in ("turbofusion", "classic"):
            self.assertIsNone(profiles.hardware_problem(old, L4))
            self.assertEqual(profiles.PROFILES[old]["label"], "高质量（dmad_pdmd INT8）")
            self.assertEqual(profiles.files_for([old], L4), profiles.files_for(["balanced"], L4))
        with self.assertRaises(KeyError):
            profiles.PROFILES["nope"]


class DownloadListTest(unittest.TestCase):
    def test_shared_files_once(self):
        files = profiles.files_for(["hybrid", "balanced"], L4)
        self.assertEqual(len(files), len(set(files)))
        names = [profiles.name(f) for f in files]
        for once in ("qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "minimax_h3_latent_upscaler_3d_fp16_V2.safetensors",
                     "H3_Combat_V2.safetensors"):
            self.assertEqual(names.count(once), 1)
        self.assertIn("Sulphur3_10ErosMax_SingularityV2_TriPRISM_dmad_pdmd_realism_int8_convrot.safetensors", names)
        self.assertNotIn("minimax_h3_video_vae_fp16.safetensors", names)  # L4 keeps the int8 VAE

    def test_model_specific_files(self):
        quality = [profiles.name(f) for f in profiles.files("quality", G4)]
        self.assertIn("qwen3vl_32b_minimax_h3_bf16.safetensors", quality)
        self.assertIn("minimax_h3_video_vae_fp16.safetensors", quality)
        self.assertEqual(profiles.required_files("quality", G4)[-1], profiles.AUDIO_VAE)  # LoRAs, upscaler optional
        self.assertEqual([f for f in profiles.files("quality", G4) if "loras/" in f[1]], profiles.TOYBOX_LORAS)
        self.assertIn(profiles.UPSCALER, profiles.files("quality", G4))
        speed = profiles.files("speed", A100_80)
        self.assertIn(("FastVideo/FastH3-Omni-Comfy", "diffusion_models/fasth3_omniref_8step_pruned_int8_convrot.safetensors",
                       "diffusion_models"), speed)
        self.assertFalse(any(f[2] in ("loras", "latent_upscale_models") for f in speed))
        everything = " ".join(f[1] for pid in profiles.ORDER for f in profiles.files(pid, G4))
        for gone in ("PRISM_int8", "pika_h3_flex", "turbo_v4", "semantic_bridge"):
            self.assertNotIn(gone, everything)


if __name__ == "__main__":
    unittest.main()
