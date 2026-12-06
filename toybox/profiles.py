"""The models a video job can run on, and how its ComfyUI graph is rewired for them.

Pure data plus small graph helpers, with no GPU or ComfyUI imports: server.py builds every video and 🗣 job
through apply(), and the Colab notebook imports this file to download only the models the user ticked.

Each job picks four things independently:
- the model (PROFILES; the page calls it 生产模式),
- the sampling: one full-resolution pass, or SelfLift's two stages (low-resolution steps → learned latent
  upscale → full-resolution steps), the usual community way to reach 1080P in a fraction of the time,
- the attention: block-sparse or full (spec's sparse),
- 动作强度: the 动作 LoRA group, scaled in server.build_generate and kept here through keep_loras.
The graph helpers work by node class, not node id, so the same rules fit WF.json and DH.json.

gpu is a dict written by the notebook: {"name", "cap" ("8.9"), "vram_gib", "ram_gib"}; missing keys mean
unknown (treated as a small, non-Blackwell card).
"""
from pathlib import PurePosixPath

OFFICIAL = "Comfy-Org/MiniMax-H3"
ASSETS = "dseditor/minimax-h3-studio-assets"
TRIPRISM = "OliviaRossi/Minimax-H3-Sulphur3-10Erosmax-SingularityV2-TriPrism"
HYBRID = "OliviaRossi/Minimax-H3-Hybrid-DMAD-PDMD"

# (repo, path in the repo, folder under ComfyUI/models)
TE = {"nvfp4": (OFFICIAL, "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "text_encoders"),
      "bf16": (OFFICIAL, "text_encoders/qwen3vl_32b_minimax_h3_bf16.safetensors", "text_encoders")}
VIDEO_VAE = {"int8": (OFFICIAL, "vae/minimax_h3_video_vae_int8_convrot.safetensors", "vae"),
             "fp16": (OFFICIAL, "vae/minimax_h3_video_vae_fp16.safetensors", "vae")}
AUDIO_VAE = (OFFICIAL, "vae/minimax_h3_audio_vae_fp32.safetensors", "vae")
# the LoRAs ⚙ 设置 sorts into 动作 / 不用; 动作强度 hangs the 动作 group
TOYBOX_LORAS = [(ASSETS, f"loras/{name}", "loras") for name in (
    "MysticXXX_MMH3-V2.safetensors", "H3_Combat_V2.safetensors", "Motion_Repair.safetensors", "H3_SPEED_slider.safetensors")]
# SelfLift's learned latent upscaler (the file the former 基础 mode ran on)
UPSCALER = (ASSETS, "latent_upscale_models/minimax_h3_latent_upscaler_3d_fp16_V2.safetensors", "latent_upscale_models")

# Below this much VRAM (L4: 22.5 GiB) a model keeps the int8 video VAE and the sparse attention, which the
# big-card setups drop for quality; otherwise the 21 GB models don't leave room for 720P/1080P sampling.
SMALL_GPU_GIB = 32

# Two-stage sampling: of the 8 steps, the first LOW_STEPS run at lowres_scale, then SelfLift upscales the
# latent and finishes at full resolution. The settings are those the former 基础 mode ran with.
TWO_STAGE_NODE = "SelfLiftH3Sampler"
LOW_STEPS = 4
SELFLIFT = {"cfg": 1, "lowres_scale": 0.6, "rho": 0, "w_min": 0.5, "w_max": 1,
            "highres_tiling": False, "upscaler_unload": True}

# Listed by expected picture quality, best first (an estimate, not a benchmark). All sample Euler + simple
# 8 steps, as fxwl/quality-colab and FastH3's validation do; apply() also knows "beta57" (core
# BetaSamplingScheduler at alpha 0.5, beta 0.7) should a model want it back.
ORDER = ("quality", "balanced", "hybrid", "official", "speed")
# Models with per-task weights pick a variant: the Ref2VA checkpoint for reference generation and 🗣 数字人,
# the FL2VA one for first/last frames and text only (MiniMax ships the two apart, like Comfy-Org's templates).
REF_TASKS = ("Ref2VA", "DH")
VARIANT_TASK = {"ref": "Ref2VA", "fl": "T2VA"}


class _Modes(dict):
    """PROFILES, where a retired id still finds the model that replaced it (LEGACY): jobs, short-film runs
    and notebook copies made before the change keep working."""

    def __missing__(self, key):
        if key in LEGACY:
            return self[LEGACY[key]]
        raise KeyError(key)


PROFILES = _Modes({
    "quality": {
        "label": "极致画质（dmad_pdmd BF16）",
        "desc": "TriPRISM dmad_pdmd BF16 主模型＋BF16 文本编码器＋FP16 VAE；要 75 GiB 以上的卡",
        "unet": (TRIPRISM, "Sulphur3_10ErosMax_SingularityV2_TriPRISM_dmad_pdmd_realism_bf16.safetensors"),
        "te": "bf16", "vae": "fp16", "sparse": False, "min_vram": 75, "min_ram": 48},
    "balanced": {
        "label": "高质量（dmad_pdmd INT8）",
        "desc": "TriPRISM dmad_pdmd INT8：Sulphur-3、10Eros-Max、Singularity V2 合并，内置 DMAD＋PDMD 8 步加速与写实滑杆",
        "unet": (TRIPRISM, "Sulphur3_10ErosMax_SingularityV2_TriPRISM_dmad_pdmd_realism_int8_convrot.safetensors"),
        "te": "nvfp4", "vae": "fp16", "sparse": False},
    "hybrid": {
        # the same setup as balanced, only the main model differs, so the two compare one-to-one
        "label": "官方底模（Hybrid DMAD-PDMD INT8）",
        "desc": "官方 MiniMax H3 首尾帧版＋参考版分层混合（不掺社区模型），同样内置 DMAD＋PDMD 8 步加速",
        "unet": (HYBRID, "Minimax-H3-Hybrid-DMAD-PDMD_int8.safetensors"),
        "te": "nvfp4", "vae": "fp16", "sparse": False},
    "official": {
        # Comfy-Org's own templates (video_minimax_h3_r2v / _i2v / _t2v): official pruned INT8 weights with the
        # official LightX2V turbo LoRA at 1.0, res_multistep + simple, no sigma shift node. SelfLift only samples
        # Euler, so no two stages here.
        "label": "官方（Turbo LoRA）",
        "desc": "MiniMax 官方 INT8＋官方 turbo LoRA，照 Comfy-Org 官方模板：参考生成用 ref2va＋4 步，首尾帧／纯文字用 fl2va＋8 步；res_multistep；不能两段式",
        "te": "nvfp4", "vae": "fp16", "sparse": False, "two_stage_ok": False,
        "sampler": "res_multistep", "shift": None, "dh": ("res_multistep", 4),
        "variants": {
            "ref": {"unet": (OFFICIAL, "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors"),
                    "lora": (OFFICIAL, "loras/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors", "loras"),
                    "steps": 4},
            "fl": {"unet": (OFFICIAL, "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors"),
                   "lora": (OFFICIAL, "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", "loras"),
                   "steps": 8}}},
    "speed": {
        "label": "高速（FastH3 Omni）",
        "desc": "FastH3 Omni（剪枝＋量化）：只能用于参考生成，不挂 LoRA、不能两段式",
        # Blackwell runs NVFP4 natively; elsewhere FP8 is emulated (A100) or too big (L4), INT8 is native everywhere
        "unet": ("FastVideo/FastH3-Omni-Comfy", "diffusion_models/fasth3_omniref_8step_pruned_int8_convrot.safetensors"),
        "unet_blackwell": ("FastVideo/FastH3-Omni-NVFP4-QAD-Comfy", "fasth3_omniref_qad_nvfp4_comfy.safetensors"),
        "te": "nvfp4", "vae": "fp16", "sparse": False, "min_vram": 38, "min_ram": 48,
        "ref_only": True, "action_loras": False, "two_stage_ok": False},
})
for _p in PROFILES.values():  # what every model shares unless it says otherwise ("shift": "template" keeps 12 / 3)
    for _k, _v in {"schedule": "simple", "steps": 8, "dh": ("euler", 8), "sampler": "euler", "shift": "template"}.items():
        _p.setdefault(_k, _v)
DEFAULT = "balanced"
# Retired ids and what now runs in their place:
# - 标准 (TriPRISM TurboFusion, LightX2V fused): same merge and speed as 高质量, and its DMAD+PDMD
#   distillation looked better side by side;
# - 基础 (PRISM + pika flex + turbo_v4 + semantic bridge + SelfLift): its two-stage sampling is now an option
#   for every model, its old LoRA stack is gone.
LEGACY = {"turbofusion": "balanced", "classic": "balanced"}


def resolve(pid):
    """The model id to run for a requested one (a retired id maps to its replacement)."""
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


def spec(pid, gpu=None, sparse=None, two_stage=False, task=None):
    """A model resolved for this card and these choices: the files it loads and the graph switches it needs.
    sparse (True/False) overrides the block-sparse attention, except that a small card always keeps it on:
    dense attention at 720P/1080P does not fit there. p["sparse_default"] is what the model would use on this
    card by itself. two_stage asks for SelfLift sampling (refused for a model that cannot take it). task picks the
    variant of a model that ships per-task weights (Ref2VA / DH → "ref", anything else → "fl")."""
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
    if two_stage and not p.get("two_stage_ok", True):
        raise ValueError(f"「{p['label']}」不能用两段式采样，请改成全分辨率")
    p["two_stage"] = bool(two_stage)
    p["low_steps"] = LOW_STEPS if two_stage else 0
    if p.get("variants"):
        p["variant"] = "ref" if (task or "Ref2VA") in REF_TASKS else "fl"
        p.update(p["variants"][p["variant"]])
    repo, path = p["unet_blackwell"] if blackwell(gpu) and "unet_blackwell" in p else p["unet"]
    p["files"] = {"unet": (repo, path, "diffusion_models"), "te": TE[p["te"]], "vae": VIDEO_VAE[p["vae"]]}
    if p.get("lora"):
        p["files"]["lora"] = p["lora"]
    return p


def required_files(pid, gpu=None):
    """What a model cannot run without, in download order (every variant's weights and turbo LoRA)."""
    p = spec(pid, gpu)
    out = []
    for task in [VARIANT_TASK[v] for v in p.get("variants", ())] or [None]:
        q = spec(pid, gpu, task=task)
        out += [f for f in (q["files"]["unet"], q["files"].get("lora")) if f and f not in out]
    return out + [p["files"]["te"], p["files"]["vae"], AUDIO_VAE]


def files(pid, gpu=None):
    """Everything the notebook downloads for a model: its required files, plus the Toybox LoRAs (about 1 GB,
    for 动作强度) and SelfLift's upscaler (for two-stage sampling) where the model takes them. The model counts
    as installed without these; a job that needs a missing one is refused with a hint to rerun ①."""
    p = spec(pid, gpu)
    out = required_files(pid, gpu)
    if p.get("action_loras", True):
        out += TOYBOX_LORAS
    if p.get("two_stage_ok", True):
        out.append(UPSCALER)
    return out


def files_for(pids, gpu=None):
    """The union of several models' files, each once."""
    seen, out = set(), []
    for pid in pids:
        for f in files(pid, gpu):
            if f not in seen:
                seen.add(f)
                out.append(f)
    return out


def hardware_problem(pid, gpu=None):
    """Why this card cannot run the model, or None."""
    p, gpu = PROFILES[pid], gpu or {}
    if p.get("min_vram") and float(gpu.get("vram_gib") or 0) < p["min_vram"]:
        return f"显存不足：要 {p['min_vram']} GiB 以上"
    if p.get("min_ram") and float(gpu.get("ram_gib") or 0) < p["min_ram"]:
        return f"内存不足：要 {p['min_ram']} GiB 以上"
    return None


def two_stage_problem(pid, has_file, has_node):
    """Why this model cannot sample in two stages on this install, or ""."""
    if not PROFILES[pid].get("two_stage_ok", True):
        return "这个模型不能用两段式"
    if not has_node(TWO_STAGE_NODE) or not has_file(UPSCALER):
        return "还没装 SelfLift 节点或放大器：重跑笔记本 ①"
    return ""


def available(gpu, has_file, has_node):
    """Every model for the page: {id, label, desc, available, reason, ref_only, intensity (takes 动作强度),
    two_stage (can sample in two stages here), two_stage_reason, sparse (the attention 自动 means),
    sparse_locked}. has_file((repo, path, folder)) and has_node(class_name) say what ComfyUI has installed."""
    out = []
    for pid in ORDER:
        p = spec(pid, gpu)
        reason = hardware_problem(pid, gpu)
        if not reason and not all(has_file(f) for f in required_files(pid, gpu)):
            reason = "未安装：在笔记本 ① 勾选后重跑"
        why_not_two = two_stage_problem(pid, has_file, has_node)
        out.append({"id": pid, "label": p["label"], "desc": p["desc"], "available": reason is None, "reason": reason or "",
                    "ref_only": bool(p.get("ref_only")), "intensity": p.get("action_loras", True),
                    "two_stage": not why_not_two, "two_stage_reason": why_not_two,
                    "sparse": p["sparse_default"], "sparse_locked": small_card(gpu)})
    return out


def timing_key(pid, gpu=None, sparse=None, two_stage=False, task=None):
    """The stats.json name for this model's step times. Two-stage sampling, a non-default attention and a
    per-task variant change the step times, so each combination is timed apart (the defaults keep the bare id)."""
    p = spec(pid, gpu, sparse, two_stage, task)
    key = p["id"] + (f"+{p['variant']}" if p.get("variant") else "") + ("+2pass" if p["two_stage"] else "")
    if p["sparse"] != p["sparse_default"]:
        key += "+sparse" if p["sparse"] else "+dense"
    return key


def default_mode(modes):
    """高质量 when it is installed, else the best available model."""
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
    for k in nodes_of(wf, TWO_STAGE_NODE, "KSampler"):
        wf[k]["inputs"]["seed"] = seed


def insert_lora(wf, lora_name, strength=1.0, node_id="tl"):
    """Hang a LoRA right after the UNET loader, ahead of everything that used the bare model."""
    unet = next(k for k, n in wf.items() if n["class_type"] == "UNETLoader")
    for node in wf.values():
        for k, v in node["inputs"].items():
            if v == [unet, 0]:
                node["inputs"][k] = [node_id, 0]
    wf[node_id] = {"class_type": "LoraLoaderModelOnly",
                   "inputs": {"model": [unet, 0], "lora_name": lora_name, "strength_model": strength}}


def two_stage_sampler(wf, node_id):
    """Turn a SamplerCustom into SelfLift's two-stage sampler on the same links. Its LATENT output 0 is the
    same, so the decoders need no rewiring; it also takes the video VAE for the latent upscale."""
    i = wf[node_id]["inputs"]
    vae = next(k for k, n in wf.items() if n["class_type"] == "VAELoader" and "video_vae" in str(n["inputs"].get("vae_name")))
    wf[node_id] = {"class_type": TWO_STAGE_NODE, "inputs": {
        "model": i["model"], "positive": i["positive"], "negative": i["negative"], "sampler": i["sampler"],
        "sigmas": i["sigmas"], "latent_image": i["latent_image"], "vae": [vae, 0], "seed": i.get("noise_seed", 0),
        "transition_step": LOW_STEPS, "upscaler_model": name(UPSCALER), **SELFLIFT}}


def apply(wf, pid, gpu=None, kind="video", sparse=None, keep_loras=(), two_stage=False, task=None):
    """Rewire a built graph (WF.json or DH.json) for a model and the job's choices. Run it last, after the
    request-specific nodes are in, so the bypasses rewire those too. sparse overrides the attention;
    keep_loras are the LoRA node ids the job hangs (the 动作 group while 动作强度 is not 关), every other LoRA
    is bypassed; two_stage swaps the sampler for SelfLift's; task picks a per-task variant (DH counts as Ref2VA)."""
    p = spec(pid, gpu, sparse, two_stage, "DH" if kind == "dh" else task)
    for node in wf.values():
        ct, i = node["class_type"], node["inputs"]
        if ct == "UNETLoader":
            i["unet_name"], i["weight_dtype"] = name(p["files"]["unet"]), "default"
        elif ct == "CLIPLoader":
            i["clip_name"] = name(p["files"]["te"])
        elif ct == "VAELoader" and "video_vae" in str(i.get("vae_name", "")):
            i["vae_name"] = name(p["files"]["vae"])
    for k in nodes_of(wf, "LoraLoaderModelOnly"):
        if k not in keep_loras or not p.get("action_loras", True):
            bypass(wf, k)
    if not p["sparse"]:
        for k in nodes_of(wf, "BlockSparseAttention", "ModelAttentionBackend"):
            bypass(wf, k)
    if p["files"].get("lora"):  # a model's own turbo LoRA, always at full strength
        insert_lora(wf, name(p["files"]["lora"]))
    if p["shift"] is None:  # sample on the model's own sigma shift, as the official templates do
        for k in nodes_of(wf, "MiniMaxH3SigmaShift"):
            bypass(wf, k)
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
    for k in nodes_of(wf, "KSamplerSelect"):
        wf[k]["inputs"]["sampler_name"] = p["sampler"]
    if p["two_stage"]:
        for k in nodes_of(wf, "SamplerCustom"):
            two_stage_sampler(wf, k)
    return p
