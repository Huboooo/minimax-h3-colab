"""Production modes: which models a video job loads and how its ComfyUI graph is rewired.

Pure data plus small graph helpers, with no GPU or ComfyUI imports: server.py builds every video and 🗣 job
through apply(), and the Colab notebook imports this file to download only the modes the user ticked.
The graph helpers work by node class, not node id, so the same rules fit WF.json, WF_classic.json and DH.json.

gpu is a dict written by the notebook: {"name", "cap" ("8.9"), "vram_gib", "ram_gib"}; missing keys mean
unknown (treated as a small, non-Blackwell card).
"""
from pathlib import PurePosixPath

OFFICIAL = "Comfy-Org/MiniMax-H3"
ASSETS = "dseditor/minimax-h3-studio-assets"
TRIPRISM = "OliviaRossi/Minimax-H3-Sulphur3-10Erosmax-SingularityV2-TriPrism"
HYBRID = "OliviaRossi/Minimax-H3-Hybrid-DMAD-PDMD"
PRISM = "OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM"

# (repo, path in the repo, folder under ComfyUI/models)
TE = {"nvfp4": (OFFICIAL, "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "text_encoders"),
      "bf16": (OFFICIAL, "text_encoders/qwen3vl_32b_minimax_h3_bf16.safetensors", "text_encoders")}
VIDEO_VAE = {"int8": (OFFICIAL, "vae/minimax_h3_video_vae_int8_convrot.safetensors", "vae"),
             "fp16": (OFFICIAL, "vae/minimax_h3_video_vae_fp16.safetensors", "vae")}
AUDIO_VAE = (OFFICIAL, "vae/minimax_h3_audio_vae_fp32.safetensors", "vae")
TOYBOX_LORAS = [(ASSETS, f"loras/{name}", "loras") for name in (
    "MysticXXX_MMH3-V2.safetensors", "H3_Combat_V2.safetensors", "Motion_Repair.safetensors", "H3_SPEED_slider.safetensors")]
BRIDGE = (ASSETS, "semantic_bridge/t8_compat/BUNNY_H3_ActionLogic_Bridge_V1_T8_Compat.safetensors", "semantic_bridge/t8_compat")
CLASSIC_EXTRA = [  # the original project's stack on top of TOYBOX_LORAS
    (OFFICIAL, "loras/pika_h3_flex_ref2va_v1_bf16.safetensors", "loras"),
    (ASSETS, "loras/minimax_h3_turbo_v4_step600_ema_DasiwaREF2VAHybridV1_0_curveproj1025_compat_v001.safetensors", "loras"),
    (ASSETS, "latent_upscale_models/minimax_h3_latent_upscaler_3d_fp16_V2.safetensors", "latent_upscale_models"),
]

# Below this much VRAM (L4: 22.5 GiB) a mode keeps the int8 video VAE and the sparse attention, which the
# big-card setups drop for quality; otherwise the 21 GB models don't leave room for 720P/1080P sampling.
SMALL_GPU_GIB = 32

# Listed by expected picture quality, best first (an estimate, not a benchmark); the default is balanced.
# Native modes sample Euler + simple, as fxwl/quality-colab and FastH3's validation do; apply() also knows
# "beta57" (core BetaSamplingScheduler at alpha 0.5, beta 0.7) should a mode want it back.
ORDER = ("quality", "balanced", "hybrid", "classic", "speed")


class _Modes(dict):
    """PROFILES, where a retired mode id still finds the mode that replaced it (LEGACY): jobs, short-film runs
    and notebook copies made before the change keep working."""

    def __missing__(self, key):
        if key in LEGACY:
            return self[LEGACY[key]]
        raise KeyError(key)


PROFILES = _Modes({
    "hybrid": {
        # the same setup as balanced, only the main model differs, so the two compare one-to-one
        "label": "官方底模（Hybrid DMAD-PDMD INT8）",
        "desc": "官方 MiniMax H3 首尾帧版＋参考版分层混合（不掺社区模型），内置 DMAD＋PDMD 加速，默认不挂 LoRA（动作强度可挂动作组），Euler＋simple 8 步；大显存卡用 FP16 VAE、关稀疏注意力",
        "unet": (HYBRID, "Minimax-H3-Hybrid-DMAD-PDMD_int8.safetensors"),
        "te": "nvfp4", "vae": "fp16", "loras": "none", "sparse": False, "bridge": False,
        "schedule": "simple", "steps": 8, "dh": ("euler", 8)},
    "classic": {
        "label": "基础（PRISM INT8＋SelfLift）", "desc": "dseditor 原版的组合：PRISM INT8 + pika flex、turbo_v4，SelfLift 低清 4 步 + 高清 4 步",
        "template": "WF_classic.json", "nodes": ("SelfLiftH3Sampler",),
        "unet": (PRISM, "Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8.safetensors"),
        "te": "nvfp4", "vae": "int8", "loras": "classic", "sparse": True, "bridge": True,
        "schedule": "selflift", "steps": 8, "low_steps": 4, "dh": ("res_multistep", 6)},
    "balanced": {
        "label": "高质量（dmad_pdmd INT8）", "desc": "TriPRISM dmad_pdmd INT8，默认不挂 LoRA（动作强度可挂动作组），Euler＋simple 8 步；大显存卡用 FP16 VAE、关稀疏注意力",
        "unet": (TRIPRISM, "Sulphur3_10ErosMax_SingularityV2_TriPRISM_dmad_pdmd_realism_int8_convrot.safetensors"),
        "te": "nvfp4", "vae": "fp16", "loras": "none", "sparse": False, "bridge": False,
        "schedule": "simple", "steps": 8, "dh": ("euler", 8)},
    "quality": {
        "label": "极致画质（dmad_pdmd BF16）", "desc": "TriPRISM dmad_pdmd BF16 + BF16 文本编码器 + FP16 VAE，默认不挂 LoRA（动作强度可挂动作组）",
        "unet": (TRIPRISM, "Sulphur3_10ErosMax_SingularityV2_TriPRISM_dmad_pdmd_realism_bf16.safetensors"),
        "te": "bf16", "vae": "fp16", "loras": "none", "sparse": False, "bridge": False,
        "schedule": "simple", "steps": 8, "dh": ("euler", 8), "min_vram": 75, "min_ram": 48},
    "speed": {
        "label": "高速（FastH3 Omni）", "desc": "FastH3 Omni，不挂 LoRA（剪枝＋量化模型，动作强度不适用）；只能用于参考生成（至少一张图片或一段视频）",
        # Blackwell runs NVFP4 natively; elsewhere FP8 is emulated (A100) or too big (L4), INT8 is native everywhere
        "unet": ("FastVideo/FastH3-Omni-Comfy", "diffusion_models/fasth3_omniref_8step_pruned_int8_convrot.safetensors"),
        "unet_blackwell": ("FastVideo/FastH3-Omni-NVFP4-QAD-Comfy", "fasth3_omniref_qad_nvfp4_comfy.safetensors"),
        "te": "nvfp4", "vae": "fp16", "loras": "none", "action_loras": False, "sparse": False, "bridge": False,
        "schedule": "simple", "steps": 8, "dh": ("euler", 8), "min_vram": 38, "min_ram": 48, "ref_only": True},
})
DEFAULT = "balanced"
# Retired modes and what now runs in their place. 标准 (TriPRISM TurboFusion, LightX2V fused) was dropped
# for 高质量: same merge and speed, and its DMAD+PDMD distillation looked better in side-by-side tests.
LEGACY = {"turbofusion": "balanced"}


def resolve(pid):
    """The mode id to run for a requested one (a retired id maps to its replacement)."""
    return LEGACY.get(pid, pid)


def name(file):
    """The file name ComfyUI lists (and the graph uses) for a (repo, path, folder) entry."""
    return PurePosixPath(file[1]).name


def blackwell(gpu):
    try:
        return int(str((gpu or {}).get("cap", "0")).split(".")[0]) >= 10
    except ValueError:
        return False


def small_card(gpu):
    return float((gpu or {}).get("vram_gib") or 0) < SMALL_GPU_GIB


def spec(pid, gpu=None, sparse=None):
    """A mode resolved for this card: the files it loads and the graph switches it needs. sparse (True/False)
    overrides the mode's block-sparse attention, except that a small card always keeps it on: dense attention
    at 720P/1080P does not fit there. p["sparse_default"] is what the mode would use on this card by itself."""
    pid = resolve(pid)
    if pid not in PROFILES:
        raise ValueError(f"未知的生产模式：{pid}")
    p = dict(PROFILES[pid], id=pid)
    small = small_card(gpu)
    if small:
        p.update(vae="int8", sparse=True)
    p["sparse_default"] = p["sparse"]
    if sparse is not None and not small:
        p["sparse"] = bool(sparse)
    repo, path = p["unet_blackwell"] if blackwell(gpu) and "unet_blackwell" in p else p["unet"]
    p["files"] = {"unet": (repo, path, "diffusion_models"), "te": TE[p["te"]], "vae": VIDEO_VAE[p["vae"]]}
    return p


def required_files(pid, gpu=None):
    """What a mode cannot run without, in download order."""
    p = spec(pid, gpu)
    out = [p["files"]["unet"], p["files"]["te"], p["files"]["vae"], AUDIO_VAE]
    if p["loras"] in ("toybox", "classic"):
        out += TOYBOX_LORAS
    if p["loras"] == "classic":
        out += CLASSIC_EXTRA
    if p["bridge"]:
        out.append(BRIDGE)
    return out


def files(pid, gpu=None):
    """Everything the notebook downloads for a mode: its required files, plus the Toybox LoRAs (about 1 GB)
    for the bare modes, which hang the 动作 group when 动作强度 is not 关. The mode counts as installed without
    them; a job that wants them while they are missing is refused with a hint to rerun ①."""
    out = required_files(pid, gpu)
    if not spec(pid, gpu).get("action_loras", True):
        return out
    return out + [f for f in TOYBOX_LORAS if f not in out]


def files_for(pids, gpu=None):
    """The union of several modes' files, each once."""
    seen, out = set(), []
    for pid in pids:
        for f in files(pid, gpu):
            if f not in seen:
                seen.add(f)
                out.append(f)
    return out


def hardware_problem(pid, gpu=None):
    """Why this card cannot run the mode, or None."""
    p, gpu = PROFILES[pid], gpu or {}
    if p.get("min_vram") and float(gpu.get("vram_gib") or 0) < p["min_vram"]:
        return f"显存不足：要 {p['min_vram']} GiB 以上"
    if p.get("min_ram") and float(gpu.get("ram_gib") or 0) < p["min_ram"]:
        return f"内存不足：要 {p['min_ram']} GiB 以上"
    return None


def available(gpu, has_file, has_node):
    """Every mode for the page: {id, label, desc, available, reason, ref_only, loras (the mode's own LoRA stack,
    文戏 included), sparse, sparse_locked}. has_file((repo, path, folder)) and has_node(class_name) say what
    this ComfyUI has installed."""
    out = []
    for pid in ORDER:
        p = spec(pid, gpu)
        reason = hardware_problem(pid, gpu)
        if not reason and (not all(has_file(f) for f in required_files(pid, gpu))
                           or not all(has_node(n) for n in p.get("nodes", ()))):
            reason = "未安装：在笔记本 ① 勾选后重跑"
        out.append({"id": pid, "label": p["label"], "desc": p["desc"], "available": reason is None, "reason": reason or "",
                    "ref_only": bool(p.get("ref_only")), "loras": p["loras"] != "none",
                    "intensity": p["loras"] != "none" or p.get("action_loras", True),
                    "sparse": p["sparse_default"], "sparse_locked": small_card(gpu)})
    return out


def timing_key(pid, gpu=None, sparse=None):
    """The stats.json name for this mode's step times. Attention changes the step time several-fold at 1080P,
    so a job that overrides the mode's default attention is timed apart (the default keeps the bare mode id)."""
    p = spec(pid, gpu, sparse)
    if p["sparse"] == p["sparse_default"]:
        return p["id"]
    return f"{p['id']}+{'sparse' if p['sparse'] else 'dense'}"


def default_mode(modes):
    """高质量 when it is installed, else the best available mode."""
    usable = [m["id"] for m in modes if m["available"]]
    return DEFAULT if DEFAULT in usable or not usable else usable[0]


# ---------------------------------------------------------------- graph rewiring

def bypass(wf, node_id, port="model"):
    """Remove a pass-through node and wire its consumers to its input."""
    upstream = wf[node_id]["inputs"][port]
    for other in wf.values():
        for k, v in other["inputs"].items():
            if v == [node_id, 0]:
                other["inputs"][k] = upstream
    del wf[node_id]


def nodes_of(wf, *classes):
    return [k for k, v in wf.items() if v["class_type"] in classes]


def set_seed(wf, seed):
    for k in nodes_of(wf, "SamplerCustom"):
        wf[k]["inputs"]["noise_seed"] = seed
    for k in nodes_of(wf, "SelfLiftH3Sampler", "KSampler"):
        wf[k]["inputs"]["seed"] = seed


def apply(wf, pid, gpu=None, kind="video", sparse=None, keep_loras=()):
    """Rewire a built graph (WF.json, WF_classic.json or DH.json) for a mode. Run it last, after the
    request-specific nodes are in, so the bypasses rewire those too. sparse overrides the mode's attention.
    keep_loras: LoRA node ids a bare mode still hangs (the 动作 group while 动作强度 is not 关)."""
    p = spec(pid, gpu, sparse)
    for node in wf.values():
        ct, i = node["class_type"], node["inputs"]
        if ct == "UNETLoader":
            i["unet_name"], i["weight_dtype"] = name(p["files"]["unet"]), "default"
        elif ct == "CLIPLoader":
            i["clip_name"] = name(p["files"]["te"])
        elif ct == "VAELoader" and "video_vae" in str(i.get("vae_name", "")):
            i["vae_name"] = name(p["files"]["vae"])
    if p["loras"] == "none":
        for k in nodes_of(wf, "LoraLoaderModelOnly"):
            if k not in keep_loras or not p.get("action_loras", True):
                bypass(wf, k)
    if not p["sparse"]:
        for k in nodes_of(wf, "BlockSparseAttention", "ModelAttentionBackend"):
            bypass(wf, k)
    if not p["bridge"]:
        for k in nodes_of(wf, "MiniMaxH3SemanticBridgeApplyT8"):
            bypass(wf, k, "conditioning")
        for k in nodes_of(wf, "MiniMaxH3SemanticBridgeConfigT8"):
            del wf[k]
    if kind == "dh":
        for k in nodes_of(wf, "KSampler"):
            wf[k]["inputs"]["sampler_name"], wf[k]["inputs"]["steps"] = p["dh"]
        return p
    for k in nodes_of(wf, "BetaSamplingScheduler", "BasicScheduler"):
        model, steps = wf[k]["inputs"]["model"], p["steps"]
        if p["schedule"] == "beta57":  # RES4LYF's beta57 = core beta schedule at alpha 0.5, beta 0.7
            wf[k] = {"class_type": "BetaSamplingScheduler",
                     "inputs": {"model": model, "steps": steps, "alpha": 0.5, "beta": 0.7}}
        else:  # simple, also what SelfLift samples on
            wf[k] = {"class_type": "BasicScheduler",
                     "inputs": {"model": model, "steps": steps, "scheduler": "simple", "denoise": 1}}
    for k in nodes_of(wf, "SelfLiftH3Sampler"):
        wf[k]["inputs"]["transition_step"] = p["low_steps"]
    return p
