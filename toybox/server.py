"""H3 Toybox - a web front end for MiniMax H3 on a Colab GPU, driving a ComfyUI that runs in the background.

Video modes
  ref     Ref2VA: up to 9 images / 3 videos / 3 audios as references (@图片1 ...). One tray video can be
          marked "extend": its tail is pinned into the head of the new clip (H3 Motion Context) and the
          result is joined back onto the source.
  frames  I2VA / FL2VA / L2VA: first frame, last frame, or both (MiniMaxH3ImageToVideo).
  text    T2VA: text only.
  dh      🗣 数字人: one photo + lines, the single-pass graph in DH.json.
Prompt rewriting, 🖼 pictures and the 🤖 short-film planner use remote APIs (Gemini / OpenAI-compatible).

Started by the H3_Toybox notebook (env H3TOYBOX_DATA, H3TOYBOX_SECRETS, H3TOYBOX_PORT); stdlib + PIL + av only.
"""
import base64
import copy
import io
import json
import mimetypes
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import av
from PIL import Image, ImageOps

import profiles

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
BUILTIN_SKILLS = ROOT / "directional_skills"
TEMPLATE_PATH = ROOT / "WF.json"
# Everything the user makes lives under DATA (Colab points it at Google Drive so a dropped runtime loses nothing).
DATA = Path(os.environ.get("H3TOYBOX_DATA") or ROOT)
LIBRARY = DATA / "library"
OUTPUTS = DATA / "outputs"  # Toybox's own files: joined extensions, API pictures
COMFY_OUTPUT = DATA / "output"  # where the notebook tells ComfyUI to save (--output-directory)
ON_DRIVE = str(DATA.resolve()).startswith("/content/drive/")  # the page warns when works would vanish with the runtime
CONFIG_PATH = DATA / "config.json"
JOBS_PATH = DATA / "jobs.json"
FOLDERS_PATH = LIBRARY / "folders.json"
STATS_PATH = DATA / "stats.json"
PENDING = DATA / "pending"  # workflows of jobs still in ComfyUI's hands (see submit / requeue_lost)
STATS_SHARED = ("rewrite", "img_api")  # API round trips: the same whatever the card
# API keys are kept apart from the settings, so settings can sync to Drive while keys stay local.
SECRETS_PATH = Path(os.environ.get("H3TOYBOX_SECRETS") or DATA / "secrets.json")
PORT = int(os.environ.get("H3TOYBOX_PORT", 8190))
FPS = 24

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
AUDIO_EXT = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"}

# MiniMax's official prompt-writing guides (downloaded by the notebook, not shipped in this repo)
GUIDES = {"ref": ROOT / "guides" / "VIDEO_PROMPT_WRITING_GUIDE_ref_en.md",
          "base": ROOT / "guides" / "VIDEO_PROMPT_WRITING_GUIDE_base_en.md"}
PROVIDERS = ("gemini", "openai")  # every remote model (rewriter, planner, pictures) is one of these

DEFAULT_CONFIG = {
    # machine paths: the notebook writes the real ones into config.json at every start
    "comfy_url": "http://127.0.0.1:8188",
    "comfy_input_dir": "/content/ComfyUI/input",
    "skills_dir": "/content/t8-enhancer/directional_skills",
    "gpu": {},  # {"name", "cap", "vram_gib", "ram_gib"} of this machine, also written by the notebook
    "rewriter": {
        "max_length": 8192,  # output token limit sent to the API
        "temperature": 0.7,
        "top_p": 0.8,
        "image_side": 768,
        "video_frames": 8,
        # remote endpoints only: gemini = Google API; openai = any OpenAI-compatible server
        "provider": "gemini",
        "gemini": {"base_url": "", "api_key": "", "model": "gemini-3.8-flash"},
        "openai": {"base_url": "", "api_key": "", "model": ""},
    },
    # LoRA node ids in WF.json that form the 动作 group: hung only while 动作强度 is not 关, with strength =
    # template strength * multiplier. Every other LoRA in the template is bypassed (⚙ 设置 sorts them).
    "loras": {
        "action": ["342", "344", "343"],
    },
    "intensity_multipliers": {"low": 0.6, "mid": 1.0, "high": 1.3},
    # extension (H3 Motion Context): frames of the source tail pinned into the new clip
    # hold / geiru_drop / sound_release are required by H3 Motion Context 0.8.0+. pinned + no Geiru drop is the
    # pre-0.8 behavior: the join after sampling appends the new clip to the whole source, so the source's last
    # frames must stay the ones carried over.
    "extend": {"context_length": "22", "audio_context_length": 24, "tail_seconds": 3.0,
               "hold": "pinned", "geiru_drop": False, "sound_release": 12},
    # 🤖 短片 Agent: the planner that turns refs + one instruction into a segment contract
    "agent": {
        "provider": "gemini",
        "gemini": {"base_url": "", "api_key": "", "model": "gemini-3.5-flash-lite"},
        "openai": {"base_url": "", "api_key": "", "model": ""},
        "temperature": 0.6,
        "max_seconds": 60,
        "max_tokens": 4096,
        "stream": False,
    },
    # 🖼 图片 tab: remote image APIs only. gemini = Gemini Interactions API; openai = OpenAI-compatible /images
    "image": {
        "provider": "gemini",
        "gemini": {"base_url": "", "api_key": "", "model": "gemini-nano-banana-2.1"},
        "openai": {"base_url": "https://api.openai.com/v1", "api_key": "", "model": "gpt-image-2.5-flare"},
    },
}
# config.json holds only what the settings page edits plus the machine paths the notebook writes;
# everything else always follows DEFAULT_CONFIG
EDITABLE = ("rewriter", "agent", "image", "loras")
MACHINE = ("comfy_url", "comfy_input_dir", "skills_dir", "gpu")
# picture size buttons (Gemini image_size; the OpenAI-compatible size follows the aspect ratio)
IMAGE_SIZES = ("1K", "2K", "4K")

# Node ids in WF.json that the server rewires
N_COND, N_SAMPLER, N_SCHED, N_CHUNK = "265", "397", "261", "401"
N_VAE, N_AVAE, N_CLIP, N_SECONDS = "36", "37", "38", "259"
N_DECODE, N_ADECODE = "253", "254"
N_PREVIEW = "329"  # ModelPreviewOverrideKJ: a pass-through only the ComfyUI canvas needs
PREVIEW_ONLY = ("364", "51", "252")  # VHS_VideoCombine + the template's sample inputs

SYSTEM_REF = (
    "You enhance prompts for reference-conditioned video and audio generation (Ref2VA). "
    "Infer reference roles from the user's prompt and supplied media. "
    "Preserve intent and explicit constraints while adding relevant visual and sound details. "
    "Follow the guide below and return only its six sections in order, "
    "with plain-text headers on separate lines and no Markdown fences.\n\n"
)
SYSTEM_BASE = (
    "You enhance prompts for video and audio generation ({task}). "
    "Preserve intent and explicit constraints while adding relevant visual and sound details. "
    "Follow the guide below. Return the alignment instruction line if the task has one, then only the three core "
    "sections integrated_multimodal_description, overall_soundscape and non_diegetic_music, "
    "with plain-text headers and no Markdown fences.\n\n"
)
LABEL = {"image": "Picture", "video": "Video", "audio": "Audio"}
CHINESE_NAME = {"image": "图片", "video": "视频", "audio": "音频"}
# @圖片1 / @影片1 / @音訊1, plus H3Easy-style @Image1 / @Video1 / @Audio1
MENTION_RE = re.compile(r"@(圖片|图片|Image|影片|视频|Video|音訊|音频|Audio)\s?(\d+)", re.IGNORECASE)
MENTION_KIND = {"圖片": "image", "图片": "image", "image": "image", "影片": "video", "视频": "video",
                "video": "video", "音訊": "audio", "音频": "audio", "audio": "audio"}
ASPECTS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:3": (4, 3), "3:4": (3, 4), "21:9": (21, 9)}
# Display names follow the T8 enhancer's docs/directional-skills.md
SKILL_NAMES = {
    "wushu_combat": "Jojocodex-武术打斗", "high_density_combat": "土豆-高密度连续攻防",
    "continuous_combat": "Fisher-连续战斗长镜头", "cinematic_gunfight": "兔子-电影枪战导演",
    "ning_wenwu": "宁版-文武双全", "drama_scene": "戏剧场面｜关系与潜台词",
    "situational_drama": "情境戏剧｜处境与铺垫回收", "zhenzhen_pov": "贞贞-POV剧情导演",
    "product_ad": "产品广告｜竖屏快节奏・密集钩子・反转",
}

lock = threading.Lock()


def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return copy.deepcopy(default)


def save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def deep_merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def update_stats(sample, digits=3, *, gpu=""):
    """Fold measured times into stats.json as a moving average (a key seen for the first time takes the
    measurement as is). API round trips sit at the top level; sampling times go under this card's name."""
    with lock:
        saved = load_json(STATS_PATH, {})
        card = saved.setdefault("gpus", {}).setdefault(gpu, {}) if gpu else saved
        for k, v in sample.items():
            box = saved if k in STATS_SHARED else card
            box[k] = round(v if box.get(k) is None else box[k] * 0.6 + v * 0.4, digits)
        save_json(STATS_PATH, saved)


def pick_seed(value):
    return int(value) if value not in (None, "", -1) else random.randint(0, 2**48)


def open_rgb(path, side=None):
    """A picture file, EXIF-rotated and RGB, shrunk to fit side × side when side is given."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
    if side:
        im.thumbnail((side, side))
    return im


def find_job(job_id):
    return next((j for j in load_json(JOBS_PATH, []) if j["id"] == job_id), None)


def update_job(job_id, **fields):
    with lock:
        jobs = load_json(JOBS_PATH, [])
        for j in jobs:
            if j["id"] == job_id:
                j.update(fields)
        save_json(JOBS_PATH, jobs)


API_KEYS = (
    ("rewriter", "gemini", "gemini"),
    ("rewriter", "openai", "openai"),
    ("agent", "gemini", "agent_gemini"),
    ("agent", "openai", "agent_openai"),
    ("image", "gemini", "image_gemini"),
    ("image", "openai", "image_openai"),
)
CONFIG_LOCK = threading.RLock()


def migrate_config(saved):
    """config.json holds only the settings page's sections and the notebook's machine paths. Anything else was
    written by older versions (H3 Studio, the local 9B rewriter and picture engines, the desktop planner, defaults
    frozen by an old save, keys kept in config.json) and is dropped here."""
    for key in [k for k in saved if k not in EDITABLE and k not in MACHINE]:
        saved.pop(key)
    stale = {"rewriter": ("model", "thinking", "mtp", "top_k"),
             "agent": ("base_url", "model", "gemini_model", "gemini_key_file", "lmstudio_no_thinking"),
             "image": ("engine", "ph3", "unet", "clip", "vae", "steps", "cfg", "spec_t2i", "spec_edit", "installed")}
    if isinstance(saved.get("loras"), dict):  # the 文戏 group went with the former 基础 mode
        saved["loras"] = {"action": [str(x) for x in saved["loras"].get("action", [])]}
    for section, keys in stale.items():
        group = saved.get(section)
        if not isinstance(group, dict):
            continue
        for key in keys:
            group.pop(key, None)
        if group.get("provider") not in (None, *PROVIDERS):
            group["provider"] = "gemini"
        for provider in PROVIDERS:
            if isinstance(group.get(provider), dict):
                group[provider].pop("api_key", None)
                group[provider].pop("has_key", None)
    return saved


def load_config():
    """DEFAULT_CONFIG + config.json + the keys in secrets.json. The planner and the picture API reuse the
    rewriter's key for the same provider until they get their own (an explicitly cleared key stays cleared)."""
    with CONFIG_LOCK:
        saved = migrate_config(load_json(CONFIG_PATH, {}))
        secrets = load_json(SECRETS_PATH, {})
    cfg = deep_merge(copy.deepcopy(DEFAULT_CONFIG), saved)
    for section, provider, name in API_KEYS:
        if name in secrets:
            cfg[section][provider]["api_key"] = secrets[name]
        elif section != "rewriter":
            cfg[section][provider]["api_key"] = cfg["rewriter"][provider]["api_key"]
    return cfg


def public_config(cfg):
    """Config for the browser: API keys are never sent back, only whether one is in use."""
    out = copy.deepcopy(cfg)
    for section, provider, _ in API_KEYS:
        conf = out[section][provider]
        conf["has_key"] = bool(conf.get("api_key"))
        conf["api_key"] = ""
    return out


def save_config(new):
    """Store what the settings page edits. A key left empty keeps the stored one; "__CLEAR__" removes it.
    Planner / picture keys are stored only once set or cleared on their own, so until then they follow
    the rewriter's key; a cleared one is kept as "" so it no longer falls back."""
    with CONFIG_LOCK:
        new = {k: copy.deepcopy(new[k]) for k in EDITABLE if k in new}
        value = new.get("agent", {}).get("max_tokens", 1)
        if type(value) is not int or value <= 0:
            raise ValueError("规划输出上限须为正整数")
        old_secrets = load_json(SECRETS_PATH, {})
        secrets = {}
        for section, provider, name in API_KEYS:
            profile = new.get(section, {}).get(provider) or {}
            entered = (profile.pop("api_key", "") or "").strip()
            profile.pop("has_key", None)
            if entered == "__CLEAR__":
                if section != "rewriter":
                    secrets[name] = ""
            elif entered:
                secrets[name] = entered
            elif name in old_secrets:
                secrets[name] = old_secrets[name]
        stored = deep_merge(migrate_config(load_json(CONFIG_PATH, {})), new)
        if secrets or SECRETS_PATH.exists():
            SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
            save_json(SECRETS_PATH, secrets)
        save_json(CONFIG_PATH, stored)


def restore_inputs(cfg):
    """Library assets also live in ComfyUI's input folder. A fresh runtime (or a new ComfyUI) starts with
    that folder empty while the library on Drive is intact, so put the copies back before the first job."""
    inp = Path(cfg["comfy_input_dir"])
    if not inp.is_dir():
        return 0
    restored = 0
    for item in library_index():
        dest, src = inp / item["comfy_name"], LIBRARY / item["file"]
        if not dest.exists() and src.exists():
            shutil.copyfile(src, dest)
            restored += 1
    return restored


# ---------------------------------------------------------------- ComfyUI client

def comfy(cfg, path, payload=None, timeout=60):
    url = cfg["comfy_url"].rstrip("/") + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def queue_prompt(cfg, wf, prompt_id=None):
    payload = {"prompt": wf, "client_id": MONITOR.client_id}
    if prompt_id:
        payload["prompt_id"] = prompt_id
    try:
        return comfy(cfg, "/prompt", payload)["prompt_id"]
    except urllib.error.HTTPError as e:
        raise RuntimeError("ComfyUI 拒绝了工作流：" + e.read().decode("utf-8", "replace")[:2000])


def submit(cfg, wf, prompt_id=None):
    """Queue a workflow and keep a copy under DATA/pending until the job is over, so a job that a ComfyUI
    restart wiped from its queue can be sent again (requeue_lost)."""
    pid = queue_prompt(cfg, wf, prompt_id)
    PENDING.mkdir(parents=True, exist_ok=True)
    save_json(PENDING / f"{pid}.json", wf)
    return pid


MAX_REQUEUE = 3  # a job that keeps vanishing (ComfyUI crashing on it) is given up after this many tries


def requeue_lost(cfg, job):
    """ComfyUI no longer knows this job: neither queued, running nor in its history, which is what a restart
    (rerunning ①, or a new runtime) leaves behind. Send the saved workflow again; older ComfyUI versions that
    ignore the requested prompt id hand back a new one, which becomes the job's id."""
    path = PENDING / f"{job['id']}.json"
    tries = job.get("requeued", 0)
    if tries >= MAX_REQUEUE:
        job.update(status="error", error="ComfyUI 一直丢掉这个任务（可能每次都让它崩溃），已停止重试；看 🔍 记录")
        return
    if not path.is_file():  # queued by a version that kept no copy: build it again from what the job recorded
        try:
            req = {k: job.get(k) for k in ("mode", "prompt", "final_prompt", "tray", "first_id", "last_id", "seconds",
                                           "aspect", "resolution", "intensity", "skill", "seed", "profile", "attention",
                                           "sampling")}
            fresh = generate_dh(cfg, req) if job.get("mode") == "dh" else generate(cfg, req)
        except Exception as e:
            job.update(status="error", error=f"ComfyUI 重启后重新排队失败：{e}（可以按「加载参数」重新生成）"[:600])
            return
        created = job["created"]
        job.clear()
        job.update(fresh, created=created, requeued=tries + 1)
        return
    try:
        restore_inputs(cfg)  # a new runtime starts with an empty input folder
        tail = (job.get("extend") or {}).get("tail")
        if tail and not (Path(cfg["comfy_input_dir"]) / tail).exists():
            src = library_by_id().get(job["extend"]["source_id"])
            if not src:
                raise RuntimeError("要延伸的原片已不在素材库")
            conform(LIBRARY / src["file"], Path(cfg["comfy_input_dir"]) / tail, job["width"], job["height"],
                    src.get("has_audio"), tail=cfg["extend"]["tail_seconds"])
        new_id = queue_prompt(cfg, load_json(path, None), job["id"])
    except Exception as e:
        job.update(status="error", error=f"ComfyUI 重启后重新排队失败：{e}"[:600])
        return
    with MONITOR.mutex:
        MONITOR.state.pop(job["id"], None)
    if new_id != job["id"]:
        path.replace(PENDING / f"{new_id}.json")
    job.update(id=new_id, status="queued", requeued=job.get("requeued", 0) + 1)


def sweep_pending(jobs):
    """Drop saved workflows of jobs that are over (a minute's grace covers a job saved just after queueing)."""
    if not PENDING.is_dir():
        return
    live = {j["id"] for j in jobs if j["status"] in ("queued", "submitting", "running")}
    for f in PENDING.glob("*.json"):
        try:
            if f.stem not in live and time.time() - f.stat().st_mtime > 60:
                f.unlink()
        except OSError:
            pass


def history_entry(cfg, prompt_id):
    return comfy(cfg, f"/history/{prompt_id}").get(prompt_id)


_HAS_CHUNK_FFN = False


def has_chunk_ffn(cfg):
    global _HAS_CHUNK_FFN
    if _HAS_CHUNK_FFN:
        return True
    try:
        info = comfy(cfg, "/object_info/MiniMaxChunkFeedForward", timeout=5)
        if "MiniMaxChunkFeedForward" in (info or {}):
            _HAS_CHUNK_FFN = True
    except Exception:
        pass
    return _HAS_CHUNK_FFN


def gpu_info(cfg):
    """This machine's card as the notebook wrote it; without that, ComfyUI's own report (Blackwell unknown)."""
    if cfg.get("gpu"):
        return cfg["gpu"]
    try:
        stats = comfy(cfg, "/system_stats", timeout=5)
        dev = (stats.get("devices") or [{}])[0]
        return {"name": dev.get("name", ""), "vram_gib": dev.get("vram_total", 0) / 2**30,
                "ram_gib": stats.get("system", {}).get("ram_total", 0) / 2**30}
    except Exception:
        return {}


_NODES = {}


def has_node(cfg, cls):
    """Whether ComfyUI has this node class (remembered once found)."""
    if not _NODES.get(cls):
        try:
            _NODES[cls] = cls in (comfy(cfg, f"/object_info/{cls}", timeout=5) or {})
        except Exception:
            return False
    return _NODES[cls]


def profile_list(cfg, gpu=None):
    """The production modes for the page, each marked available or not (with the reason)."""
    gpu = gpu_info(cfg) if gpu is None else gpu
    models = Path(cfg["comfy_input_dir"]).parent / "models"
    return profiles.available(gpu, lambda f: (models / f[2] / profiles.name(f)).is_file(), lambda c: has_node(cfg, c))


def pick_profile(cfg, req):
    """(mode id, gpu) for a request: the one it names, else the first available; refused when unavailable."""
    gpu = gpu_info(cfg)
    modes = profile_list(cfg, gpu)
    want = profiles.resolve(req.get("profile") or profiles.default_mode(modes))  # a retired id runs its replacement
    found = next((m for m in modes if m["id"] == want), None)
    if not found:
        raise ValueError("未知的生产模式")
    if not found["available"]:
        raise ValueError(f"生产模式「{found['label']}」现在不能用：{found['reason']}")
    return want, gpu


def execution_error(entry):
    for name, msg in entry["status"].get("messages", []):
        if name == "execution_error":
            return f"{msg.get('node_type')}: {msg.get('exception_message', '').strip()}"
    return "ComfyUI 运行失败"


def local_comfy_file(fileinfo):
    """A ComfyUI output file on this disk (the notebook starts ComfyUI with --output-directory DATA/output)."""
    if fileinfo.get("type", "output") != "output":
        return None
    path = (COMFY_OUTPUT / fileinfo.get("subfolder", "") / fileinfo["filename"]).resolve()
    return path if COMFY_OUTPUT.resolve() in path.parents and path.is_file() else None


def comfy_download(cfg, fileinfo, dest):
    """Copy a ComfyUI output file to dest: straight from disk when possible, otherwise through ComfyUI's /view."""
    local = local_comfy_file(fileinfo)
    if local:
        shutil.copyfile(local, dest)
        return
    q = urllib.parse.urlencode({"filename": fileinfo["filename"], "subfolder": fileinfo.get("subfolder", ""),
                                "type": fileinfo.get("type", "output")})
    with urllib.request.urlopen(cfg["comfy_url"].rstrip("/") + "/view?" + q, timeout=600) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


# ---------------------------------------------------------------- progress monitor (stdlib websocket)

class Monitor(threading.Thread):
    """Listens to ComfyUI's websocket so jobs can show their stage, step and a time estimate.

    Prompts are queued with this client id, so ComfyUI sends their progress events here.
    """

    def __init__(self):
        super().__init__(daemon=True)
        self.client_id = "h3toybox-" + uuid.uuid4().hex[:8]
        self.state = {}          # prompt_id -> live state
        self.connected = False
        self.mutex = threading.Lock()

    def run(self):
        while True:
            try:
                self.listen(load_config()["comfy_url"])
            except Exception:
                pass
            self.connected = False
            time.sleep(3)

    def listen(self, comfy_url):
        u = urllib.parse.urlparse(comfy_url)
        host, port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
        sock = socket.create_connection((host, port), timeout=30)
        if u.scheme == "https":
            import ssl
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((f"GET {u.path.rstrip('/')}/ws?clientId={self.client_id} HTTP/1.1\r\nHost: {host}:{port}\r\n"
                      f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                      "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(1024)
            if not chunk:
                raise ConnectionError("websocket handshake failed")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("websocket refused")
        buf = head.split(b"\r\n\r\n", 1)[1]
        sock.settimeout(None)
        self.connected = True

        def read(n):
            nonlocal buf
            while len(buf) < n:
                chunk = sock.recv(65536)
                if not chunk:
                    raise ConnectionError("websocket closed")
                buf += chunk
            out, buf = buf[:n], buf[n:]
            return out

        while True:
            b1, b2 = read(2)
            opcode, length = b1 & 0x0F, b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", read(8))[0]
            mask = read(4) if b2 & 0x80 else None
            payload = read(length)
            if mask:
                payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
            if opcode == 8:
                raise ConnectionError("websocket closed")
            if opcode == 9:  # ping -> masked pong
                m = os.urandom(4)
                sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + m + bytes(c ^ m[i % 4] for i, c in enumerate(payload)))
            elif opcode == 1:
                try:
                    self.handle(json.loads(payload))
                except Exception:
                    pass

    def handle(self, msg):
        kind, data = msg.get("type"), msg.get("data") or {}
        pid = data.get("prompt_id")
        if not pid:
            return
        now = time.time()
        with self.mutex:
            st = self.state.setdefault(pid, {"started": None, "node": None, "node_since": None, "steps": [],
                                             "max": 0, "nodes_seen": {}, "done": False})
            if kind == "execution_start":
                st["started"] = now
            elif kind == "executing":
                node = data.get("node")
                if st["node"] is not None and st["node_since"]:
                    st["nodes_seen"][st["node"]] = now - st["node_since"]
                st["node"], st["node_since"] = node, now
                if node is None:
                    st["done"] = True
            elif kind == "progress":
                if data.get("node") == N_SAMPLER:
                    st["max"] = data.get("max", 0)
                    if not st["steps"] or st["steps"][-1][1] != data.get("value"):
                        st["steps"].append((now, data.get("value")))
            elif kind in ("execution_success", "execution_error", "execution_interrupted"):
                st["done"] = True
                st["finished"] = now

    def snapshot(self, pid):
        with self.mutex:
            st = self.state.get(pid)
            return copy.deepcopy(st) if st else None


MONITOR = Monitor()

# Defaults measured on an RTX 5090 at 1664x928, 124 frames. "step" is one full-resolution sampling step,
# step_<mode> the same measured for one production mode, low_<mode> one SelfLift low-resolution step.
REF_WORK = 1664 * 928 * 124
DEFAULT_STATS = {"pre": 12.0, "step": 8.9, "post": 16.0, "rewrite": 25.0}
LOW_RATIO = 3.4 / 8.9  # SelfLift low-resolution step / full-resolution step, until this card has measured both


def gpu_name(cfg):
    return str(gpu_info(cfg).get("name") or "").strip()


def load_stats(gpu=""):
    """The defaults, then the API timings, then the sampling timings measured on this card. Sampling times
    are kept per GPU name because one Drive folder serves L4, A100 and G4 sessions; the top-level timings an
    older version wrote were measured on some unknown card, so they are only used when the card is unknown."""
    saved = load_json(STATS_PATH, {})
    shared = {k: saved[k] for k in STATS_SHARED if k in saved}
    if gpu:
        card = (saved.get("gpus") or {}).get(gpu, {})
    else:
        card = {k: v for k, v in saved.items() if k in DEFAULT_STATS or k.startswith(("step_", "low_"))}
    return {**DEFAULT_STATS, **shared, **card}


def work_of(job):
    return max(1.0, job.get("width", 1280) * job.get("height", 720) * (float(job.get("seconds", 5)) * FPS + 1))


def scales(job):
    r = work_of(job) / REF_WORK
    return r ** 1.0, r ** 1.25  # linear parts (load/decode), attention-ish parts (sampling)


def median(values):
    return sorted(values)[len(values) // 2]


def low_steps(job):
    """How many of the job's steps SelfLift samples at low resolution (0 for single-pass sampling). Jobs record
    it; jobs from before that ran in the former 基础 mode, which always sampled 4 of its 8 steps low."""
    if job.get("mode") == "dh":
        return 0
    if "low_steps" in job:
        return int(job["low_steps"])
    return profiles.LOW_STEPS if job.get("profile") == "classic" else 0


def split_durations(steps, n_low):
    """Seconds per sampling step, split into low- and full-resolution steps. ComfyUI reports SelfLift's
    steps as one count; the step right after the switch also holds the latent upscale, so it counts as neither."""
    low, high = [], []
    for (t0, _), (t1, v) in zip(steps, steps[1:]):
        if v <= n_low:
            low.append(t1 - t0)
        elif v > n_low + 1:
            high.append(t1 - t0)
    return low, high


def estimate(job, st, stats):
    """Returns (stage, percent 0-100, eta seconds or None)."""
    lin, att = scales(job)
    n, n_low = int(job.get("steps", 8)), low_steps(job)
    profile = job.get("timing") or job.get("profile")  # the attention a job overrides is timed apart
    pre, post = stats["pre"] * lin, stats["post"] * lin + (12 if job.get("extend") else 0)
    high = stats.get(f"step_{profile}", stats["step"])
    low = stats.get(f"low_{profile}", high * LOW_RATIO)
    ratio, high, low = high / low, high * att, low * att
    now = time.time()
    if not st or not st.get("started"):
        return "queued", 0, pre + n_low * low + (n - n_low) * high + post
    elapsed = now - st["started"]
    steps = st["steps"]
    node = st.get("node")
    if node == N_SAMPLER and steps and steps[-1][1] < n:
        measured_low, measured_high = split_durations(steps, n_low)
        if measured_low:
            low = median(measured_low)
            high = low * ratio
        if measured_high:
            high = median(measured_high)
        v, since = steps[-1][1], now - steps[-1][0]
        stage = "sample"
        if v < n_low:
            remain = max(0.0, (n_low - v) * low - since) + (n - n_low) * high + post
        else:
            remain = max(0.0, (n - v) * high - since) + post
    elif steps or node in (N_DECODE, N_ADECODE) or (node and st["nodes_seen"].get(N_SAMPLER)):
        stage = "decode"
        remain = max(2.0, post - (now - (st["node_since"] or now)))
    else:
        stage = "prepare"
        remain = max(3.0, pre - elapsed) + n_low * low + (n - n_low) * high + post
    percent = max(1, min(99, int(100 * elapsed / (elapsed + remain))))
    return stage, percent, remain


def learn(job, st, gpu):
    """Fold a finished job's measured stage times into this card's stats (exponential moving average)."""
    steps = st.get("steps") or []
    if not st.get("started") or len(steps) < 3:
        return
    lin, att = scales(job)
    end = st.get("finished") or time.time()
    profile = job.get("timing") or job.get("profile")
    low, high = split_durations(steps, low_steps(job))
    sample = {"pre": max(0.0, steps[0][0] - st["started"]) / lin,
              "post": max(0.0, end - steps[-1][0]) / lin}
    if job.get("extend"):
        sample["post"] = max(0.0, sample["post"] - 12 / lin)
    if high:
        sample[f"step_{profile}" if profile else "step"] = median(high) / att
    if low and profile:
        sample[f"low_{profile}"] = median(low) / att
    update_stats(sample, gpu=gpu)


def run_seconds(st):
    """How long ComfyUI spent on the job, queue wait excluded; None when the start was not seen. The history
    entry can show up before the websocket's finish event, so an unfinished state counts up to now."""
    if st and st.get("started"):
        return round((st.get("finished") or time.time()) - st["started"])
    return None


# ---------------------------------------------------------------- asset library

def library_index():
    return load_json(LIBRARY / "library.json", [])


def library_by_id():
    return {i["id"]: i for i in library_index()}


def probe_video(path):
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        duration = float(stream.duration * stream.time_base) if stream.duration else float(c.duration or 0) / av.time_base
        fps = float(stream.average_rate or 0)
        return duration, fps, len(c.streams.audio) > 0, stream.codec_context.width, stream.codec_context.height


def video_frames(path, count):
    """Sample frames uniformly like post_vllm.sample_video; returns [(timestamp, PIL.Image)]."""
    duration, fps, *_ = probe_video(path)
    last = max(0.0, duration - max(0.1, 1 / fps if fps > 0 else 0.1))
    if fps > 0:
        count = max(1, min(count, round(duration * fps)))
    stamps = [round(last * i / (count - 1), 6) for i in range(count)] if count > 1 else [0.0]
    out = []
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        for ts in stamps:
            c.seek(int(ts / stream.time_base), stream=stream, backward=True)
            frame = None
            for f in c.decode(stream):
                frame = f
                if f.time is not None and f.time >= ts:
                    break
            if frame is not None:
                out.append((ts, frame.to_image()))
    return duration, out


def last_frame(path, *, min_duration=None):
    """The final decodable frame of a video."""
    frame = None
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        duration = probe_video(path)[0]
        if min_duration is not None and duration < min_duration:
            raise ValueError("视频长度不足")
        c.seek(int(max(0.0, duration - 1.5) / stream.time_base), stream=stream, backward=True)
        for f in c.decode(stream):
            frame = f
    if frame is None:
        raise ValueError("读不到延伸视频的最后一帧")
    if min_duration is not None and (frame.time is None or frame.time < duration - 0.25 or frame.is_corrupt):
        raise ValueError("视频末尾不完整")
    return frame.to_image()


def add_asset(cfg, filename, body, folder=None, *, from_job=None):
    ext = Path(filename).suffix.lower()
    kind = "image" if ext in IMAGE_EXT else "video" if ext in VIDEO_EXT else "audio" if ext in AUDIO_EXT else None
    if kind is None:
        raise ValueError(f"不支持的文件格式：{ext}")
    asset_id = uuid.uuid4().hex[:10]
    LIBRARY.mkdir(exist_ok=True)
    stored = LIBRARY / f"{asset_id}{ext}"
    stored.write_bytes(body)
    item = {"id": asset_id, "name": Path(filename).name, "kind": kind, "file": stored.name,
            "comfy_name": f"h3fe_{asset_id}{ext}", "created": time.time(), "folder": folder or None}
    if from_job:
        item["from_job"] = from_job
    thumb = LIBRARY / f"{asset_id}_thumb.jpg"
    if kind == "image":
        im = open_rgb(stored)
        item["width"], item["height"] = im.size
        im.thumbnail((360, 360))
        im.save(thumb, quality=85)
        item["thumb"] = thumb.name
    elif kind == "video":
        duration, fps, has_audio, w, h = probe_video(stored)
        item.update(duration=round(duration, 2), fps=round(fps, 2), has_audio=has_audio, width=w, height=h)
        frames = video_frames(stored, 1)[1]
        if frames:
            im = frames[0][1].convert("RGB")
            im.thumbnail((360, 360))
            im.save(thumb, quality=85)
            item["thumb"] = thumb.name
    shutil.copyfile(stored, Path(cfg["comfy_input_dir"]) / item["comfy_name"])
    with lock:
        index = library_index()
        index.insert(0, item)
        save_json(LIBRARY / "library.json", index)
    return item


# Uploads arrive in pieces (1 MB each from the page, like Colab's own uploader): one big request through Colab's
# port proxy can stall with nothing to show for it, a piece that stalls is retried. Pieces collect on local disk;
# only the finished file goes to the library (on Drive).
UPLOADS = Path(tempfile.gettempdir()) / "h3toybox_uploads"
UPLOAD_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
MAX_UPLOAD = 4 << 30
UPLOAD_LOCK = threading.Lock()
FINISHED_UPLOADS = {}  # upload id -> library item, so a retried last piece gets the same answer


def upload_piece(cfg, upload_id, offset, total, body, name, folder=None):
    """Store one piece at its offset; the last one turns the file into a library item.
    Returns {"received": bytes so far} until then. A repeated piece (a retry after a lost answer) is accepted."""
    if not UPLOAD_ID.fullmatch(upload_id or ""):
        raise ValueError("上传编号不对，请重新上传")
    if total <= 0:
        raise ValueError("文件是空的")
    if total > MAX_UPLOAD:
        raise ValueError("文件太大（最多 4 GB）")
    ext = Path(name).suffix.lower()
    if ext not in IMAGE_EXT | VIDEO_EXT | AUDIO_EXT:  # say so on the first piece, not after the whole file
        raise ValueError(f"不支持的文件格式：{ext}")
    part = UPLOADS / upload_id
    with UPLOAD_LOCK:
        if upload_id in FINISHED_UPLOADS:
            return FINISHED_UPLOADS[upload_id]
        UPLOADS.mkdir(parents=True, exist_ok=True)
        size = part.stat().st_size if part.exists() else 0
        if offset + len(body) <= size:  # already have this piece
            return {"received": size}
        if offset != size:
            raise ValueError(f"上传中断了（第 {offset} 字节接不上已收到的 {size} 字节），请重新上传")
        with open(part, "ab") as f:
            f.write(body)
        size += len(body)
        if size < total:
            return {"received": size}
        data = part.read_bytes()
    try:
        item = add_asset(cfg, name, data, folder)
    finally:  # pieces never outlive the upload, finished or failed
        part.unlink(missing_ok=True)
    with UPLOAD_LOCK:
        FINISHED_UPLOADS[upload_id] = item
    return item


def add_output_to_library(cfg, job_id, folder=None, *, reuse=False):
    job = find_job(job_id)
    if not job or job.get("status") != "done":
        raise ValueError("这个工作还没有完成")
    if reuse or job.get("image_file"):
        # 🎬 变成视频 and ＋加入素材库 on the same picture must not stack up copies in the library
        known = asset_from_job(job_id)
        if known:
            return known
    if job.get("image_file"):  # a picture from the image API, saved under OUTPUTS
        return add_asset(cfg, job["image_file"], (OUTPUTS / job["image_file"]).read_bytes(), folder, from_job=job_id)
    if job.get("full_video"):
        body, name = (OUTPUTS / job["full_video"]).read_bytes(), job["full_video"]
    else:
        name, tmp = job["video"]["filename"], OUTPUTS / f"_lib_{job_id}.mp4"
        try:
            comfy_download(cfg, job["video"], tmp)
            body = tmp.read_bytes()
        finally:
            tmp.unlink(missing_ok=True)
    return add_asset(cfg, name, body, folder, from_job=job_id if reuse else None)


def asset_from_job(job_id):
    """The library item made from this job, if its file is still there."""
    return next((i for i in library_index() if i.get("from_job") == job_id and (LIBRARY / i["file"]).is_file()), None)


def delete_asset(cfg, asset_id):
    with lock:
        index = library_index()
        item = next((i for i in index if i["id"] == asset_id), None)
        if item is None:
            return
        index.remove(item)
        save_json(LIBRARY / "library.json", index)
    for name in (item["file"], item.get("thumb")):
        if name:
            (LIBRARY / name).unlink(missing_ok=True)
    (Path(cfg["comfy_input_dir"]) / item["comfy_name"]).unlink(missing_ok=True)


def folder_action(b):
    """Create / rename / delete a library folder. Deleting a folder moves its assets back to the top level."""
    with lock:
        folders = load_json(FOLDERS_PATH, [])
        act = b.get("action")
        if act == "create":
            name = (b.get("name") or "").strip() or "新文件夹"
            folders.append({"id": uuid.uuid4().hex[:8], "name": name[:40], "created": time.time()})
        elif act == "rename":
            for f in folders:
                if f["id"] == b.get("id"):
                    f["name"] = ((b.get("name") or "").strip() or f["name"])[:40]
        elif act == "delete":
            folders = [f for f in folders if f["id"] != b.get("id")]
            index = library_index()
            for item in index:
                if item.get("folder") == b.get("id"):
                    item["folder"] = None
            save_json(LIBRARY / "library.json", index)
        else:
            raise ValueError("未知的文件夹动作")
        save_json(FOLDERS_PATH, folders)
        return folders


def move_assets(ids, folder):
    with lock:
        if folder and folder not in {f["id"] for f in load_json(FOLDERS_PATH, [])}:
            raise ValueError("文件夹不存在")
        index = library_index()
        for item in index:
            if item["id"] in ids:
                item["folder"] = folder or None
        save_json(LIBRARY / "library.json", index)
        return index


# ---------------------------------------------------------------- references

def asset(asset_id):
    item = next((i for i in library_index() if i["id"] == asset_id), None)
    if item is None:
        raise ValueError("素材已经不在素材库里了")
    return item


def resolve_mentions(text, tray):
    """Map @图片N mentions (N = position among tray items of that kind) to compact H3 tags.

    The extension source video is not a reference, so it is skipped when numbering.
    Only mentioned assets are used, numbered by first mention, like H3Easy's per-segment binding.
    Returns (text_with_tags, {"image": [...], "video": [...], "audio": [...]}).
    """
    index = library_by_id()
    by_kind = {"image": [], "video": [], "audio": []}
    for entry in tray:
        item = index.get(entry["id"])
        if item and not entry.get("extend"):
            by_kind[item["kind"]].append(dict(item, use_audio=entry.get("use_audio", True)))
    chosen = {"image": [], "video": [], "audio": []}
    assigned = {}

    def repl(m):
        kind = MENTION_KIND[m.group(1).lower() if m.group(1).isascii() else m.group(1)]
        n = int(m.group(2))
        pool = by_kind[kind]
        if not 1 <= n <= len(pool):
            raise ValueError(f"找不到参考素材 {m.group(0)}")
        key = (kind, n)
        if key not in assigned:
            chosen[kind].append(pool[n - 1])
            assigned[key] = len(chosen[kind])
        return f"<{LABEL[kind]} {assigned[key]}>"

    return MENTION_RE.sub(repl, text), chosen


def extend_source(req):
    """The tray video marked for extension (ref mode only), or None."""
    if req.get("mode", "ref") != "ref":
        return None
    marked = [t for t in req.get("tray", []) if t.get("extend")]
    if len(marked) > 1:
        raise ValueError("一次只能标记一支视频作为延伸")
    if not marked:
        return None
    item = asset(marked[0]["id"])
    if item["kind"] != "video":
        raise ValueError("只有视频可以标记为延伸")
    return item


def extend_last_frame(cfg, src):
    """Save the source's last frame into ComfyUI's input folder; the new clip continues from it."""
    name = f"h3t_last_{src['id']}.jpg"
    path = Path(cfg["comfy_input_dir"]) / name
    if not path.exists():
        last_frame(LIBRARY / src["file"]).convert("RGB").save(path, quality=95)
    return {"id": f"last_{src['id']}", "name": "延伸来源最后一帧", "kind": "image", "comfy_name": name,
            "path": str(path), "extend_frame": True}


def collect(cfg, req, text):
    """Resolve the request into (tagged_text, chosen media, task, extend source)."""
    mode = req.get("mode", "ref")
    if mode == "ref":
        tagged, chosen = resolve_mentions(text, req.get("tray", []))
        src = extend_source(req)
        if src:
            chosen["image"].append(extend_last_frame(cfg, src))
        return tagged, chosen, "Ref2VA", src
    chosen = {"image": [], "video": [], "audio": []}
    if mode == "frames":
        first, last = req.get("first_id"), req.get("last_id")
        if not first and not last:
            raise ValueError("首尾帧模式至少要放一张首帧或尾帧")
        for asset_id in (first, last):
            if asset_id:
                item = asset(asset_id)
                if item["kind"] != "image":
                    raise ValueError("首帧与尾帧必须是图片")
                chosen["image"].append(item)
        task = "FL2VA" if first and last else "I2VA" if first else "L2VA"
        return text, chosen, task, None
    return text, chosen, "T2VA", None


def media_path(item):
    return Path(item["path"]) if item.get("path") else LIBRARY / item["file"]


# ---------------------------------------------------------------- prompt rewriting

def load_skills(cfg):
    skills = {}
    for base in (Path(cfg["skills_dir"]), BUILTIN_SKILLS):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if (d / "SKILL.md").is_file():
                    skills[d.name] = {"id": d.name, "title": SKILL_NAMES.get(d.name, d.name)}
    return [skills[key] for key in sorted(skills)]


def skill_text(cfg, skill_id):
    if not skill_id:
        return ""
    for base in (BUILTIN_SKILLS, Path(cfg["skills_dir"])):
        path = base / skill_id / "SKILL.md"
        if path.parent.parent == base and path.is_file():
            return re.sub(r"^---\n.*?\n---\n", "", path.read_text(encoding="utf-8"), flags=re.S).strip()
    raise ValueError(f"找不到导演 Skill：{skill_id}")


def pad_square(im, side):
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((side, side))
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return canvas


def alignment_line(task, duration, last_shot=1):
    """The fixed first line the base guide requires for keyframe tasks (section 2.1)."""
    end = f"{duration:.2f}"
    if task == "I2VA":
        return "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."
    if task == "FL2VA":
        return ("How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the "
                f"0.00-second mark of the target video; Picture 2 (from Shot {last_shot}) aligns with the "
                f"{end}-second mark of the target video.")
    if task == "L2VA":
        return ("How the reference pictures align with the target video — <Picture 1> (from "
                f"[Shot {last_shot}]) aligns with the {end}-second mark of the target video.")
    return ""


BASE_SECTIONS = ("integrated_multimodal_description", "overall_soundscape", "non_diegetic_music")
REF_SECTIONS = ("subject_definitions", "summary", "retention_analysis", "detailed_description") + BASE_SECTIONS[1:]


def normalize_base(text, task, duration):
    """Bring the rewriter's answer into the base guide's format.

    For T2VA/I2VA/FL2VA/L2VA the model sometimes still answers in the six Ref2VA sections. Keep its
    description, map <Subject N> back to plain words, and rebuild the alignment line, which is formulaic anyway.
    """
    text = strip_fence(text)
    keys = "|".join(REF_SECTIONS + BASE_SECTIONS[:1])
    parts = {}
    for m in re.finditer(rf"^\s*({keys})\s*:\s*(.*?)(?=^\s*(?:{keys})\s*:|\Z)", text, flags=re.S | re.M):
        parts[m.group(1)] = m.group(2).strip()
    body = parts.get("integrated_multimodal_description") or parts.get("detailed_description")
    if not body:
        body = text
        for line in text.splitlines():  # drop a stray alignment line; it is rebuilt below
            if line.startswith(("How the reference pictures", "For the target video")):
                body = text.replace(line, "", 1).strip()
    subjects = {}
    for m in re.finditer(r"<Subject (\d+)>\s+is\s+(.+)", parts.get("subject_definitions", "")):
        subjects[m.group(1)] = m.group(2).split(",")[0].strip().rstrip(".")
    body = re.sub(r"<Subject (\d+)>", lambda m: subjects.get(m.group(1), "the character"), body)
    shots = [int(n) for n in re.findall(r"\[Shot (\d+)\]", body)]
    out = []
    head = alignment_line(task, duration, max(shots) if shots else 1)
    if head:
        out += [head, ""]
    out.append("integrated_multimodal_description: " + body)
    out.append("\noverall_soundscape: " + (parts.get("overall_soundscape") or "N/A"))
    out.append("\nnon_diegetic_music: " + (parts.get("non_diegetic_music") or "N/A"))
    return "\n".join(out)


def raw_prompt(text, task, duration, chosen, src):
    """Final prompt when the rewriter is off."""
    if task == "Ref2VA":
        if src:
            k = len(chosen["image"])
            text += (f"\n<Picture {k}> is the last frame of the previous clip; the video continues directly from it.")
        return text
    head = alignment_line(task, duration)
    return (head + "\n\n" if head else "") + text


def rewrite_message(cfg, tagged_text, chosen, task, duration, skill_id, src):
    """The rewriter's input as (system text, user parts), parts = [("text", str) | ("image", PIL.Image)].

    Order and wording follow post_vllm.build_messages, so every backend sees the same message.
    """
    rw = cfg["rewriter"]
    side = int(rw["image_side"])
    names = ({"Subject": "主体", "Picture": "图片", "Video": "视频", "Audio": "音频"}
             if re.search(r"[㐀-鿿]", tagged_text) else
             {"Subject": "subject ", "Picture": "image ", "Video": "video ", "Audio": "audio "})
    original = re.sub(r"<(Subject|Picture|Video|Audio)\s+(\d+)>", lambda m: names[m[1]] + m[2], tagged_text.strip())

    text = f"Target video duration: {duration:.6f} seconds.\n"
    if task == "Ref2VA":
        if chosen["image"]:
            text += "Inspect the reference images labeled <Picture N> and use them according to the user's instructions.\n"
        if src:
            k = len(chosen["image"])
            text += (f"<Picture {k}> is the last frame of the previous clip. The target video is its direct continuation: "
                     f"it starts exactly from <Picture {k}> and carries the same scene, characters and motion forward.\n")
        if chosen["video"]:
            text += "Video frames are sparse samples of their labeled <Video N>; timestamps refer to source time, not target cuts.\n"
        if chosen["audio"]:
            text += ("The user has also provided reference audio, but you do not know its actual content and should not guess. "
                     "Enhance the prompt according to the user's instructions.\n")
    else:
        text += f"Task: {task}.\n"
        if task == "I2VA":
            text += "<Picture 1> is the actual first frame of the video at 0.00 seconds.\n"
        elif task == "FL2VA":
            text += f"<Picture 1> is the first frame at 0.00 seconds and <Picture 2> is the last frame at {duration:.2f} seconds.\n"
        elif task == "L2VA":
            text += f"<Picture 1> is the final frame of the video at {duration:.2f} seconds.\n"
    text += ("Choose shots that best express the original intent. "
             "Allocate shot durations and cut timing within the target duration according to content and pacing. "
             "Respect explicit shot requests, reference constraints and the guide's transition rules.\n")
    skill = skill_text(cfg, skill_id)
    if skill:
        text += ("Directing method for choreography and shot planning only; it never changes the guide's "
                 f"output format, reference labels, dialogue or duration:\n{skill}\n")
    text += f"Original prompt:\n{original}\n"

    parts = []
    for kind in ("image", "video", "audio"):
        for i, item in enumerate(chosen[kind], start=1):
            label = f"<{LABEL[kind]} {i}>"
            text += f"{CHINESE_NAME[kind]}{i} / reference {kind} {i}: {label}."
            if kind == "image":
                with Image.open(media_path(item)) as im:
                    parts += [("text", text), ("image", pad_square(im, side))]
                text = ""
            elif kind == "video":
                src_duration, frames = video_frames(media_path(item), int(rw["video_frames"]))
                text += f"{label} duration: {src_duration:.6f}s. Frames follow in source order."
                for ts, im in frames:
                    text += f"{label} frame near source time {ts:.6f}s."
                    parts += [("text", text), ("image", pad_square(im, side))]
                    text = ""
    if text:
        parts.append(("text", text))

    if task == "Ref2VA":
        system = SYSTEM_REF + Path(GUIDES["ref"]).read_text(encoding="utf-8")
    else:
        system = SYSTEM_BASE.format(task=task) + Path(GUIDES["base"]).read_text(encoding="utf-8")
    return system.strip(), parts


def jpeg_b64(im):
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def bearer(conf):
    return {"Authorization": "Bearer " + conf["api_key"]} if conf.get("api_key") else {}


def http_json(url, payload=None, headers=None, timeout=600, retries=2, *, reader=json.load, body=None,
              content_type="application/json"):
    """POST payload as JSON (or a ready-made body such as multipart), GET when there is neither; read the reply.
    Transient server errors (500/502/503, common on free Gemini tiers) are retried."""
    data = body if body is not None else None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": content_type, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return reader(r)
    except urllib.error.HTTPError as e:
        if e.code in (500, 502, 503) and retries > 0:
            time.sleep(3)
            return http_json(url, payload, headers, timeout, retries - 1, reader=reader, body=body,
                             content_type=content_type)
        detail = e.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(detail)
            if isinstance(parsed, list) and parsed:  # Google's OpenAI-compatible endpoint wraps errors in a list
                parsed = parsed[0]
            err = parsed.get("error", detail)
            detail = err.get("message", err) if isinstance(err, dict) else err
        except (ValueError, AttributeError):
            pass
        raise RuntimeError(f"HTTP {e.code}：{str(detail)[:600]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"连不上端点：{e.reason}")


GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def gemini_base(conf):
    """The Gemini API root to call: the official one when no address is set, else a relay's. A relay may be
    pasted as its host (…/v1beta is added), its version root, or one of its endpoints (cut back to the root)."""
    base = (conf.get("base_url") or "").strip().rstrip("/")
    if not base:
        return GEMINI_BASE
    m = re.match(r"(.*?/v\d+(?:alpha|beta)?\d*)(?:/.*)?$", base)
    return m.group(1) if m else base + "/v1beta"


def gemini_chat(gm, knobs, system, parts, max_tokens=None):
    """One Gemini generateContent turn: system text + interleaved text / image parts -> reply text."""
    if not gm.get("api_key"):
        raise ValueError("还没有填 Gemini API 密钥")
    model = (gm.get("model") or "gemini-3.8-flash").strip()
    contents = [{"text": p} if kind == "text" else {"inline_data": {"mime_type": "image/jpeg", "data": jpeg_b64(p)}}
                for kind, p in parts]
    payload = {"contents": [{"role": "user", "parts": contents}],
               "generationConfig": {"temperature": float(knobs["temperature"]), "topP": float(knobs["top_p"]),
                                    "maxOutputTokens": int(max_tokens or knobs["max_length"])}}
    if system:
        payload["system_instruction"] = {"parts": [{"text": system}]}
    out = http_json(f"{gemini_base(gm)}/models/{urllib.parse.quote(model)}:generateContent", payload,
                    {"x-goog-api-key": gm["api_key"]})
    try:
        return "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()
    except (KeyError, IndexError):
        raise RuntimeError("Gemini 没有返回内容：" + json.dumps(out, ensure_ascii=False)[:400])


def openai_base(url):
    """An OpenAI-compatible base URL (…/v1) from whatever was pasted: the base itself or one of its endpoints."""
    base = (url or "").strip().rstrip("/")
    if not base:
        raise ValueError("还没有填 OpenAI 兼容接口地址")
    for suffix in ("/chat/completions", "/images/generations", "/images/edits", "/models"):
        if base.endswith(suffix):
            return base[: -len(suffix)]
    return base


def sse_data(response, on_event):
    if response.headers.get_content_type() != "text/event-stream":
        raise RuntimeError("端点未返回 SSE。请确认端点支持流式传输，或在 ⚙ 设置关闭规划的流式传输。")
    data_lines = []
    for raw_line in response:
        line = raw_line.decode("utf-8").rstrip("\r\n")
        if line.startswith("data:"):
            data_lines.append(line[5:].removeprefix(" "))
        if line or not data_lines:
            continue
        data = "\n".join(data_lines)
        data_lines.clear()
        if on_event:
            on_event()
        yield data


def read_chat_stream(response, on_event):
    chunks = []
    finish_reason = None
    reasoning = False
    for data in sse_data(response, on_event):
        if data.strip() == "[DONE]":
            return {"choices": [{"message": {"content": "".join(chunks)}, "finish_reason": finish_reason}],
                    "has_reasoning": reasoning}

        event = json.loads(data)
        if event.get("error"):
            error = event["error"]
            detail = error.get("message", str(error)) if isinstance(error, dict) else str(error)
            raise RuntimeError("端点流式传输错误：" + str(detail)[:300])
        for choice in event.get("choices") or []:
            if choice.get("index", 0) == 0:
                finish_reason = choice.get("finish_reason") or finish_reason
                delta = choice.get("delta") or {}
                reasoning = reasoning or bool(delta.get("reasoning_content") or delta.get("reasoning"))
                content = delta.get("content")
                if isinstance(content, str):
                    chunks.append(content)
    raise RuntimeError("端点流式传输在收到 [DONE] 前中断。")


def openai_chat(oa, knobs, system, parts, max_tokens=None, *, stream=False, on_event=None, diagnostics=None):
    """One chat-completions turn on an OpenAI-compatible endpoint (optionally streamed) -> reply text."""
    content = [{"type": "text", "text": p} if kind == "text" else
               {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + jpeg_b64(p)}} for kind, p in parts]
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    payload = {"model": (oa.get("model") or "").strip() or "default", "messages": messages,
               "temperature": float(knobs["temperature"]), "top_p": float(knobs["top_p"]),
               "max_tokens": int(max_tokens or knobs["max_length"])}
    headers = bearer(oa)
    reader = json.load
    if stream:
        payload["stream"] = True
        headers["Accept"] = "text/event-stream"
        reader = lambda response: read_chat_stream(response, on_event)
    out = http_json(openai_base(oa.get("base_url")) + "/chat/completions", payload, headers, reader=reader)
    try:
        choice = out["choices"][0]
        message = choice["message"]
        text = message.get("content") if diagnostics is not None else message["content"]
    except (AttributeError, KeyError, IndexError, TypeError):
        raise RuntimeError("端点没有返回内容：" + json.dumps(out, ensure_ascii=False)[:400])
    if isinstance(text, list):
        text = "".join(c.get("text", "") for c in text)
    if diagnostics is not None:
        diagnostics.update(finish_reason=choice.get("finish_reason"), max_tokens=payload["max_tokens"],
                           reasoning=bool(out.get("has_reasoning") or message.get("reasoning_content")
                                          or message.get("reasoning") or "<think>" in (text or "")))
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    return "" if diagnostics is not None and text.startswith("<think>") else text


def strip_fence(text):
    return re.sub(r"^```\w*\n|\n```$", "", (text or "").strip())


def rewrite(cfg, req):
    if req.get("mode") == "image":
        raise ValueError("生图会把描述直接交给生图 API，不需要改写")
    duration = float(req["seconds"])
    if req.get("mode") == "dh":  # 🗣 数字人 rewrites like 🧸 参考 with the photo as @图片1, at its clamped length
        req = dh_as_ref(req, dh_photo(req))
        duration = dh_seconds(req)
    tagged, chosen, task, src = collect(cfg, req, req["prompt"])
    system, parts = rewrite_message(cfg, tagged, chosen, task, duration, req.get("skill"), src)
    rw = cfg["rewriter"]
    provider = rw.get("provider", "gemini")
    if provider not in PROVIDERS:
        raise ValueError("提示词改写只支持 Gemini 或 OpenAI 兼容端点，请到 ⚙ 设置选择")
    t0 = time.time()
    text = strip_fence((gemini_chat if provider == "gemini" else openai_chat)(rw[provider], rw, system, parts))
    if task != "Ref2VA":
        text = normalize_base(text, task, duration)
    used = round(time.time() - t0, 1)
    update_stats({"rewrite": used}, digits=1)
    return {"prompt": text, "seconds_used": used, "task": task}


def list_models(conf, provider, *, pictures=False):
    """Model ids the endpoint offers: chat models, or image models when pictures=True."""
    if provider == "gemini":
        if not conf.get("api_key"):
            raise ValueError("还没有填 Gemini API 密钥")
        listed = http_json(f"{gemini_base(conf)}/models?pageSize=200", headers={"x-goog-api-key": conf["api_key"]},
                           timeout=30).get("models", [])
        if pictures:
            return [m["name"].split("/", 1)[-1] for m in listed if "image" in m["name"] or "banana" in m["name"]]
        return [m["name"].split("/", 1)[-1] for m in listed
                if "generateContent" in m.get("supportedGenerationMethods", []) and "gemini" in m["name"]]
    ids = [m["id"] for m in http_json(openai_base(conf.get("base_url")) + "/models", headers=bearer(conf),
                                      timeout=20).get("data", [])]
    return [i for i in ids if "image" in i or "dall" in i] if pictures else ids


def test_model_endpoint(cfg, body):
    """Settings' 🔍 验证 for one section (rewriter / agent / image): a tiny request to the chosen endpoint plus
    its model list. Pictures only list the models: a test picture would cost money.
    An empty api_key in the form means "keep the stored key" (the browser never receives stored keys)."""
    section, provider = body.get("section"), body.get("provider")
    if section not in ("rewriter", "agent", "image") or provider not in PROVIDERS:
        raise ValueError("请选择要验证的端点")
    conf = dict(cfg[section][provider])
    draft = body.get("conf") or {}
    for field in ("model", "base_url"):
        if field in draft:
            conf[field] = draft[field]
    key = draft.get("api_key", "")
    if key:
        conf["api_key"] = "" if key == "__CLEAR__" else key
    t0 = time.time()
    reply = "OK"
    if section != "image":
        knobs = dict(cfg["rewriter"], temperature=0.2, top_p=0.9)
        ping = [("text", "Reply with the single word OK.")]
        if provider == "gemini":
            reply = gemini_chat(conf, knobs, "", ping, max_tokens=512)
        else:
            stream = section == "agent" and body.get("stream", cfg["agent"]["stream"])
            reply = openai_chat(conf, knobs, "", ping, max_tokens=512, stream=stream)
        if not reply:
            raise RuntimeError("模型没有返回正文。请检查模型的思考设置。")
    try:
        models = list_models(conf, provider, pictures=section == "image")
    except Exception:
        if section == "image":  # for pictures the list is the whole test
            raise
        models = []
    return {"ok": True, "reply": reply[:80], "ms": int((time.time() - t0) * 1000), "models": models}


# ---------------------------------------------------------------- video generation

def round32(x):
    return max(32, int(round(x / 32)) * 32)


def dims(aspect, resolution, auto_size=None):
    """aspect "auto" follows auto_size (first frame / extension source) and falls back to 16:9."""
    short = int(resolution.rstrip("pP"))
    if aspect == "auto" and auto_size:
        a, b = auto_size
    else:
        a, b = ASPECTS.get(aspect, (16, 9))
    w, h = (short * a / b, short) if a >= b else (short, short * b / a)
    return round32(w), round32(h)


def ffmpeg_exe():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        raise RuntimeError("找不到 ffmpeg：延伸视频需要 ffmpeg")


def conform(src_path, dest, width, height, has_audio, tail=None):
    """Re-encode (the tail of) a video at 24 fps and the generation size, always with a stereo track."""
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error"]
    if tail:
        cmd += ["-sseof", f"-{tail}"]
    cmd += ["-i", str(src_path)]
    if not has_audio:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    cmd += ["-vf", f"fps={FPS},scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1",
            "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0", "-shortest",
            "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True)


def join_clips(first, second, dest):
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(first), "-i", str(second), "-filter_complex",
           "[0:a]aresample=48000,aformat=channel_layouts=stereo[a0];[1:a]aresample=48000,aformat=channel_layouts=stereo[a1];"
           "[0:v][a0][1:v][a1]concat=n=2:v=1:a=1[v][a]",
           "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "17", "-preset", "veryfast",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True)


bypass = profiles.bypass


def attention_choice(req):
    """The page's 注意力 choice: None follows the mode, True / False force block-sparse / full attention."""
    return {"sparse": True, "dense": False}.get(req.get("attention"))


def check_loras(cfg, wf):
    """Refuse a job whose LoRAs are not on disk (a bare mode with 动作强度 on, installed before ① fetched the
    Toybox LoRAs for every mode) instead of letting ComfyUI fail on it."""
    folder = Path(cfg["comfy_input_dir"]).parent / "models" / "loras"
    if not folder.is_dir():
        return
    missing = [n["inputs"]["lora_name"] for n in wf.values() if n["class_type"] == "LoraLoaderModelOnly"
               and not (folder / n["inputs"]["lora_name"]).is_file()]
    if missing:
        raise ValueError("动作强度要用的 LoRA 还没下载（" + "、".join(missing) + "）：重跑笔记本 ① 会补上，或先把动作强度设成「关」")


def sampling_choice(cfg, req, profile, gpu):
    """The page's 采样 choice → two-stage or not. 自动 runs two stages at 1080P, where full-resolution sampling
    costs several times more (the usual community way: about 0.9 MP natively, upscale the latent beyond that),
    and one full-resolution pass below. 两段式 is refused, with the reason, where it cannot run."""
    choice = req.get("sampling") or "auto"
    if choice == "full":
        return False
    mode = next((m for m in profile_list(cfg, gpu) if m["id"] == profile), None)
    ready = bool(mode and mode["two_stage"])
    if choice == "two_stage":
        if not ready:
            raise ValueError("这次不能用两段式采样：" + (mode["two_stage_reason"] if mode else "未知的生产模式"))
        return True
    return ready and req.get("resolution") == "1080P"


def job_fields(profile, gpu, sparse, two_stage=False, task=None):
    """What a job records about how it samples: attention and sampling that ran, the low-resolution step count
    (for the progress estimate) and the stats name its step times go under."""
    p = profiles.spec(profile, gpu, sparse, two_stage, task)
    return {"attention": "sparse" if p["sparse"] else "dense", "sampling": "two_stage" if two_stage else "full",
            "low_steps": p["low_steps"], "timing": profiles.timing_key(profile, gpu, sparse, two_stage, task)}


def build_generate(cfg, final_text, chosen, task, req, size, src_job=None, profile=profiles.DEFAULT, gpu=None,
                   two_stage=False):
    spec = profiles.spec(profile, gpu)
    if spec.get("ref_only") and (task != "Ref2VA" or not (chosen["image"] or chosen["video"])):
        raise ValueError(f"「{spec['label']}」模式只能用于参考生成：至少放一张图片或一段视频当参考")
    wf = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    # nodes only the ComfyUI canvas needs: the preview pass-through is rewired around, the rest dropped
    if N_PREVIEW in wf:
        bypass(wf, N_PREVIEW)
    for node_id in PREVIEW_ONLY:
        wf.pop(node_id, None)
    width, height = size
    if N_CHUNK in wf:
        if min(width, height) >= 1000 and has_chunk_ffn(cfg):
            wf[N_CHUNK]["inputs"]["chunks"] = 4
            wf[N_CHUNK]["inputs"]["seq_threshold"] = 24576
        else:
            bypass(wf, N_CHUNK)

    if task == "Ref2VA":
        ref = wf[N_COND]["inputs"]
        for k in [k for k in ref if k.startswith("ref_") and "." in k]:  # autogrow slots only
            del ref[k]
        for i, item in enumerate(chosen["image"]):
            wf[f"ri{i}"] = {"class_type": "LoadImage", "inputs": {"image": item["comfy_name"]}}
            ref[f"ref_images.ref_image_{i}"] = [f"ri{i}", 0]
        for i, item in enumerate(chosen["video"]):
            wf[f"rv{i}"] = {"class_type": "LoadVideo", "inputs": {"file": item["comfy_name"]}}
            wf[f"rc{i}"] = {"class_type": "GetVideoComponents", "inputs": {"video": [f"rv{i}", 0]}}
            ref[f"ref_videos.ref_video_{i}"] = [f"rc{i}", 0]
            if item.get("has_audio") and item.get("use_audio", True):
                ref[f"ref_video_audios.ref_video_audio_{i}"] = [f"rc{i}", 1]
        for i, item in enumerate(chosen["audio"]):
            wf[f"ra{i}"] = {"class_type": "LoadAudio", "inputs": {"audio": item["comfy_name"]}}
            ref[f"ref_audios.ref_audio_{i}"] = [f"ra{i}", 0]
        ref["prompt"] = final_text
        ref["width"], ref["height"] = width, height
    else:  # T2VA / I2VA / FL2VA / L2VA share the stock image-to-video conditioning
        old = wf[N_COND]["inputs"]
        node = {"clip": [N_CLIP, 0], "vae": [N_VAE, 0], "prompt": final_text, "width": width, "height": height,
                "length": old["length"]}
        frames = chosen["image"]
        slots = {"I2VA": ["first_frame"], "FL2VA": ["first_frame", "last_frame"], "L2VA": ["last_frame"]}.get(task, [])
        for i, (slot, item) in enumerate(zip(slots, frames)):
            wf[f"kf{i}"] = {"class_type": "LoadImage", "inputs": {"image": item["comfy_name"]}}
            wf[f"ks{i}"] = {"class_type": "ImageScale", "inputs": {"image": [f"kf{i}", 0], "upscale_method": "lanczos",
                                                                    "width": width, "height": height, "crop": "center"}}
            node[slot] = [f"ks{i}", 0]
        wf[N_COND] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": node}

    wf[N_SECONDS]["inputs"]["value"] = float(req["seconds"])
    seed = pick_seed(req.get("seed"))

    images, audio = [N_DECODE, 0], [N_ADECODE, 0]
    if src_job:  # pin the source tail into the head of the clip, then cut the pinned frames off again
        ext = cfg["extend"]
        wf["ev"] = {"class_type": "LoadVideo", "inputs": {"file": src_job["tail_name"]}}
        wf["ec"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["ev", 0]}}
        wf["mc"] = {"class_type": "MiniMaxH3MotionContext", "inputs": {
            "conditioning": [N_COND, 0], "vae": [N_VAE, 0], "latent": [N_COND, 1],
            "context_length": str(ext["context_length"]), "audio_context_length": int(ext["audio_context_length"]),
            "hold": ext["hold"], "geiru_drop": bool(ext["geiru_drop"]), "sound_release": int(ext["sound_release"]),
            "context_frames": ["ec", 0], "audio_vae": [N_AVAE, 0], "context_audio": ["ec", 1]}}
        wf[N_SAMPLER]["inputs"]["positive"] = ["mc", 0]
        wf["mt"] = {"class_type": "MiniMaxH3MotionContextTrim", "inputs": {
            "images": images, "trim_frames": ["mc", 1], "audio": audio, "fps": float(FPS), "match_tail": True}}
        images, audio = ["mt", 0], ["mt", 1]

    wf["cv"] = {"class_type": "CreateVideo", "inputs": {"images": images, "audio": audio, "fps": float(FPS)}}
    wf["sv"] = {"class_type": "SaveVideo", "inputs": {"video": ["cv", 0], "filename_prefix": "H3Toybox/h3t",
                                                      "format": "mp4", "format.codec": "h264"}}

    intensity = req.get("intensity", "off")
    mult = cfg["intensity_multipliers"].get(intensity)
    for node_id in cfg["loras"]["action"]:
        node = wf.get(node_id)
        if node is None:
            continue
        if mult is None:  # intensity off: bypass by rewiring consumers to this LoRA's input model
            bypass(wf, node_id)
        else:
            node["inputs"]["strength_model"] = round(node["inputs"]["strength_model"] * mult, 4)
    # the 动作 group left after the intensity step above stays; every other LoRA is bypassed
    profiles.apply(wf, profile, gpu, sparse=attention_choice(req), keep_loras=cfg["loras"]["action"],
                   two_stage=two_stage, task=task)
    profiles.set_seed(wf, seed)
    return wf, seed


def save_job(job, previous_id=None):
    with lock:
        jobs = load_json(JOBS_PATH, [])
        jobs = [j for j in jobs if j["id"] not in (job["id"], previous_id)]
        jobs.append(job)
        save_json(JOBS_PATH, sorted(jobs, key=lambda j: -j["created"]))


def generate(cfg, req, *, attempt=None):
    mode = req.get("mode", "ref")
    if mode not in ("ref", "frames", "text"):
        raise ValueError("未知的模式")
    profile, gpu = pick_profile(cfg, req)
    duration = float(req["seconds"])
    tagged, chosen, task, src = collect(cfg, req, req["prompt"])
    final_text = req.get("final_prompt") or raw_prompt(tagged, task, duration, chosen, src)

    auto_size = None
    if src:
        auto_size = (src["width"], src["height"])
    elif task in ("I2VA", "FL2VA", "L2VA"):
        first = chosen["image"][0]
        auto_size = (first.get("width"), first.get("height")) if first.get("width") else None
    size = dims(req["aspect"], req["resolution"], auto_size)

    job_id = attempt or uuid.uuid4().hex[:12]
    src_job = None
    if src:
        tail = f"h3t_tail_{job_id}.mp4"
        conform(LIBRARY / src["file"], Path(cfg["comfy_input_dir"]) / tail, *size, src.get("has_audio"),
                tail=cfg["extend"]["tail_seconds"])
        src_job = {"tail_name": tail}
    two_stage = sampling_choice(cfg, req, profile, gpu)
    wf, seed = build_generate(cfg, final_text, chosen, task, req, size, src_job, profile, gpu, two_stage)
    check_loras(cfg, wf)
    job = {"id": job_id, "created": time.time(), "status": "queued", "mode": mode, "task": task,
           "prompt": req["prompt"], "final_prompt": final_text, "seed": seed, "aspect": req["aspect"],
           "resolution": req["resolution"], "width": size[0], "height": size[1], "seconds": req["seconds"],
           "intensity": req.get("intensity", "off"), "skill": req.get("skill") or "", "tray": req.get("tray", []),
           "first_id": req.get("first_id"), "last_id": req.get("last_id"),
           "steps": int(wf[N_SCHED]["inputs"]["steps"]), "profile": profile,
           **job_fields(profile, gpu, attention_choice(req), two_stage, task)}
    if src:
        job["extend"] = {"source_id": src["id"], "source_name": src["name"], "tail": src_job["tail_name"],
                         "has_audio": src.get("has_audio", False)}
    if attempt:
        # Save the job before sending it. The output name also identifies the attempt on older ComfyUI versions
        # that assign their own prompt ID, and on a fresh VM that has no queue history.
        wf["sv"]["inputs"]["filename_prefix"] = agent_output_prefix(attempt)
        job.update(agent_attempt=attempt, status="submitting")
        save_job(job)
    prompt_id = submit(cfg, wf, attempt)
    job.update(id=prompt_id, status="queued")
    save_job(job, attempt)
    return job


# ---------------------------------------------------------------- 🗣 数字人 (one photo + lines → talking clip)
# The former Digital Human notebook's graph (the model comes from the chosen mode), one Euler 8-step KSampler, SigmaShift 12/3, no LoRAs,
# the photo's own aspect ratio. Its sampler and save node carry Toybox's ids (N_SAMPLER, "sv"), so progress,
# finishing, the library and 🎬 reuse work exactly as for the other video jobs.
DH_TEMPLATE = ROOT / "DH.json"
DH_PROMPT, DH_IMAGE, DH_SECONDS, DH_SCALE = "7", "5", "56", "61"
DH_MEGAPIXELS = {"480P": 0.4, "720P": 0.9, "1080P": 2.0}


def dh_photo(req):
    index = library_by_id()
    photos = [index[t["id"]] for t in req.get("tray", []) if index.get(t["id"], {}).get("kind") == "image"]
    if not photos:
        raise ValueError("数字人模式需要一张人物照：在素材库按“＋参考”加入")
    return photos[0]


def dh_as_ref(req, photo):
    """The 🧸 参考 request equivalent of a 🗣 数字人 one: the photo is @图片1 (added if the text never names it)."""
    text = req.get("prompt", "")
    if not MENTION_RE.search(text):
        text = "@图片1 " + text
    return dict(req, mode="ref", prompt=text, tray=[{"id": photo["id"]}])


def dh_seconds(req):
    return max(5, min(15, int(float(req.get("seconds", 10)))))


def generate_dh(cfg, req):
    if not req.get("prompt", "").strip():
        raise ValueError("请先写台词或描述")
    photo = dh_photo(req)
    seconds = dh_seconds(req)
    ref = dh_as_ref(req, photo)
    tagged, chosen, task, _ = collect(cfg, ref, ref["prompt"])
    final_text = req.get("final_prompt") or raw_prompt(tagged, task, seconds, chosen, None)
    resolution = req.get("resolution") if req.get("resolution") in DH_MEGAPIXELS else "720P"
    megapixels = DH_MEGAPIXELS[resolution]
    pw, ph = photo.get("width") or 1, photo.get("height") or 1
    scale = (megapixels * 1_000_000 / (pw * ph)) ** 0.5
    profile, gpu = pick_profile(cfg, req)
    seed = pick_seed(req.get("seed"))
    wf = json.loads(DH_TEMPLATE.read_text(encoding="utf-8"))
    wf[DH_PROMPT]["inputs"]["prompt"] = final_text
    wf[DH_IMAGE]["inputs"]["image"] = photo["comfy_name"]
    wf[DH_SECONDS]["inputs"]["value"] = seconds
    wf[DH_SCALE]["inputs"]["megapixels"] = megapixels
    sparse = attention_choice(req)
    profiles.apply(wf, profile, gpu, kind="dh", sparse=sparse)
    profiles.set_seed(wf, seed)
    job = {"id": submit(cfg, wf), "created": time.time(), "status": "queued", "mode": "dh", "task": "DH",
           "prompt": req["prompt"], "final_prompt": final_text, "seed": seed, "aspect": "auto",
           "resolution": resolution, "width": round32(pw * scale), "height": round32(ph * scale), "seconds": seconds,
           "intensity": "off", "skill": req.get("skill") or "", "tray": [{"id": photo["id"]}],
           "steps": int(wf[N_SAMPLER]["inputs"]["steps"]), "profile": profile,
           **job_fields(profile, gpu, sparse, task="DH")}
    save_job(job)
    return job


# ---------------------------------------------------------------- 🖼 picture generation (remote image APIs)
# Pictures never touch ComfyUI: the 🖼 图片 tab calls Gemini (Interactions API) or any OpenAI-compatible
# /images endpoint in a background thread, saves the picture under OUTPUTS and serves it from there.

IMAGE_ACTIVE = set()  # picture jobs whose API call is still running in this process
GEMINI_IMAGE_REVISION = "2026-05-20"  # Api-Revision header of the Gemini Interactions API
GEMINI_IMAGE_ASPECTS = ("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")
OPENAI_IMAGE_SIZES = {"square": "1024x1024", "landscape": "1536x1024", "portrait": "1024x1536"}
IMAGE_REF_SIDE = 2048  # long side a reference picture is shrunk to before upload


def image_refs(req, text):
    """Reference pictures for the image API, in order, and the prompt with @图片N turned into plain words
    ("第 N 张图" / "image N"). Without any @ mention every tray picture is sent, in order."""
    index = library_by_id()
    tray = [t for t in req.get("tray", []) if index.get(t["id"], {}).get("kind") == "image"]
    if MENTION_RE.search(text):
        tagged, chosen = resolve_mentions(text, tray)
        refs = chosen["image"]
    else:
        tagged, refs = text, [index[t["id"]] for t in tray]
    if len(refs) > 9:
        raise ValueError("参考图最多 9 张")
    zh = bool(re.search(r"[㐀-鿿]", tagged))
    tagged = re.sub(r"<Picture\s+(\d+)>", lambda m: f"第 {m.group(1)} 张图" if zh else f"image {m.group(1)}", tagged)
    return tagged, refs


def image_aspect(aspect, refs):
    """Aspect ratio to ask for: the chosen button, else the first reference's shape, else None (model decides)."""
    if aspect in ASPECTS:
        a, b = ASPECTS[aspect]
    elif refs and refs[0].get("width") and refs[0].get("height"):
        a, b = refs[0]["width"], refs[0]["height"]
    else:
        return None
    ratio = a / b

    def distance(s):
        x, y = map(int, s.split(":"))
        return max(ratio * y / x, x / (ratio * y))
    return min(GEMINI_IMAGE_ASPECTS, key=distance)


def ref_image(item, fmt):
    """A library picture as upload bytes: EXIF-rotated, RGB, long side at most IMAGE_REF_SIDE."""
    buf = io.BytesIO()
    open_rgb(media_path(item), IMAGE_REF_SIDE).save(buf, format=fmt, **({"quality": 92} if fmt == "JPEG" else {}))
    return buf.getvalue()


def find_b64_images(node, out):
    """Base64 pictures anywhere in a reply: {"type": "image", "data": ...} blocks and inlineData parts."""
    if isinstance(node, dict):
        if node.get("type") == "image" and isinstance(node.get("data"), str):
            out.append(node["data"])
        inline = node.get("inlineData") or node.get("inline_data")
        if isinstance(inline, dict) and isinstance(inline.get("data"), str):
            out.append(inline["data"])
        for value in node.values():
            if isinstance(value, (dict, list)):
                find_b64_images(value, out)
    elif isinstance(node, list):
        for value in node:
            find_b64_images(value, out)
    return out


def gemini_image(conf, prompt, refs, aspect, size):
    if not conf.get("api_key"):
        raise ValueError("还没有填 Gemini 生图 API 密钥（⚙ 设置）")
    model = (conf.get("model") or "").strip()
    if not model:
        raise ValueError("还没有填 Gemini 生图模型（⚙ 设置）")
    blocks = [{"type": "text", "text": prompt}]
    blocks += [{"type": "image", "mime_type": "image/jpeg", "data": base64.b64encode(ref_image(r, "JPEG")).decode()}
               for r in refs]
    fmt = {"type": "image", "mime_type": "image/png", "image_size": size}
    if aspect:
        fmt["aspect_ratio"] = aspect
    reply = http_json(f"{gemini_base(conf)}/interactions", {"model": model, "input": blocks, "response_format": fmt},
                      {"x-goog-api-key": conf["api_key"], "Api-Revision": GEMINI_IMAGE_REVISION}, timeout=300)
    found = []
    for step in reply.get("steps") or []:  # the final picture is in the model_output steps (thought steps hold drafts)
        if step.get("type") == "model_output":
            found += [b["data"] for b in step.get("content") or [] if b.get("type") == "image" and b.get("data")]
    found = found or find_b64_images(reply, [])
    if not found:
        said = " ".join(b.get("text", "") for s in reply.get("steps") or [] for b in s.get("content") or []
                        if isinstance(b, dict) and b.get("type") == "text")
        raise RuntimeError("Gemini 没有返回图片" + (f"：{said.strip()[:300]}" if said.strip() else ""))
    return base64.b64decode(found[-1])


def openai_size(aspect):
    if not aspect:
        return "auto"
    x, y = map(int, aspect.split(":"))
    return OPENAI_IMAGE_SIZES["square" if x == y else "landscape" if x > y else "portrait"]


def multipart(fields, files):
    """multipart/form-data body. fields: [(name, value)]; files: [(name, filename, bytes, mime)]."""
    boundary = "----h3toybox" + uuid.uuid4().hex
    out = io.BytesIO()
    for name, value in fields:
        out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
    for name, filename, body, mime in files:
        out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                  f"Content-Type: {mime}\r\n\r\n".encode("utf-8"))
        out.write(body)
        out.write(b"\r\n")
    out.write(f"--{boundary}--\r\n".encode("utf-8"))
    return out.getvalue(), "multipart/form-data; boundary=" + boundary


def openai_image(conf, prompt, refs, aspect, size):
    """OpenAI-compatible Images API: /images/generations without references, /images/edits (image[]) with them."""
    model = (conf.get("model") or "").strip()
    if not model:
        raise ValueError("还没有填 OpenAI 兼容生图模型（⚙ 设置）")
    base = openai_base(conf.get("base_url"))

    def call(with_size):
        fields = {"model": model, "prompt": prompt, "n": 1}
        if with_size:
            fields["size"] = openai_size(aspect)
        if not refs:
            return http_json(base + "/images/generations", fields, bearer(conf), timeout=300, retries=0)
        files = [("image[]", f"ref{i}.png", ref_image(r, "PNG"), "image/png") for i, r in enumerate(refs, 1)]
        body, ctype = multipart([(k, str(v)) for k, v in fields.items()], files)
        return http_json(base + "/images/edits", headers=bearer(conf), timeout=300, retries=0, body=body,
                         content_type=ctype)
    try:
        reply = call(True)
    except RuntimeError as e:
        if "size" not in str(e).lower():
            raise
        reply = call(False)  # a compatible server that does not know these size strings: let it choose
    item = (reply.get("data") or [{}])[0]
    if item.get("b64_json"):
        return base64.b64decode(item["b64_json"])
    if item.get("url"):
        with urllib.request.urlopen(item["url"], timeout=120) as r:
            return r.read()
    raise RuntimeError("生图接口没有返回图片")


def generate_image(cfg, req):
    if not req.get("prompt", "").strip():
        raise ValueError("请先写一段描述")
    provider = cfg["image"].get("provider", "gemini")
    if provider not in PROVIDERS:
        raise ValueError("生图只支持 Gemini 或 OpenAI 兼容接口，请到 ⚙ 设置选择")
    conf = dict(cfg["image"][provider])
    tagged, refs = image_refs(req, req["prompt"])
    final_text = req.get("final_prompt") or tagged
    aspect = image_aspect(req.get("aspect", "auto"), refs)
    size = req.get("image_size") if req.get("image_size") in IMAGE_SIZES else "2K"
    now = time.time()
    job = {"id": "img_" + uuid.uuid4().hex[:12], "created": now, "started": now, "status": "running", "mode": "image",
           "task": "Edit" if refs else "T2I", "prompt": req["prompt"], "final_prompt": final_text,
           "aspect": req.get("aspect", "auto"), "image_size": size, "tray": req.get("tray", []),
           "refs": [r["comfy_name"] for r in refs], "provider": provider, "model": conf.get("model", "")}
    IMAGE_ACTIVE.add(job["id"])  # before the job is visible, so a refresh never takes it for an orphan
    save_job(job)
    threading.Thread(target=image_worker, args=(job["id"], provider, conf, final_text, refs, aspect, size),
                     daemon=True).start()
    return job


def image_worker(job_id, provider, conf, prompt, refs, aspect, size):
    t0 = time.time()
    try:
        data = (gemini_image if provider == "gemini" else openai_image)(conf, prompt, refs, aspect, size)
        OUTPUTS.mkdir(parents=True, exist_ok=True)
        name = f"{job_id}.png"
        with Image.open(io.BytesIO(data)) as im:
            im.save(OUTPUTS / name, format="PNG")
            width, height = im.size
        update_job(job_id, status="done", image_file=name, width=width, height=height, finished=time.time(),
                   run_seconds=round(time.time() - t0))
        update_stats({"img_api": time.time() - t0}, digits=1)
    except Exception as e:
        update_job(job_id, status="error", error=str(e)[:600], finished=time.time())
    finally:
        IMAGE_ACTIVE.discard(job_id)


def image_estimate(job, stats):
    """(stage, percent, eta) of a picture job, from the measured average API time."""
    avg = max(1.0, float(stats.get("img_api", 30.0)))
    elapsed = time.time() - job.get("started", job["created"])
    return "draw", max(1, min(95, int(100 * elapsed / avg))), max(2.0, avg - elapsed)


def saved_video(entry):
    """The video our SaveVideo node ("sv") wrote. LoadVideo also reports its input file as a UI output
    (type "input"), so only files of type "output" count."""
    outputs = entry.get("outputs", {})
    ordered = ([outputs["sv"]] if "sv" in outputs else []) + list(outputs.values())
    for node_out in ordered:
        for key in ("images", "videos", "video"):
            for f in node_out.get(key, []) or []:
                if (isinstance(f, dict) and f.get("type", "output") == "output"
                        and str(f.get("filename", "")).lower().endswith((".mp4", ".webm", ".mkv", ".mov"))):
                    return f
    return None


def finish_extend(cfg, job):
    """Join the conformed source and the new clip into one longer video."""
    src = asset(job["extend"]["source_id"])
    OUTPUTS.mkdir(exist_ok=True)
    name = f"{job['id']}_full.mp4"
    part = OUTPUTS / f"{job['id']}_part.mp4"
    full_src = OUTPUTS / f"{job['id']}_src.mp4"
    temporary = OUTPUTS / f"{job['id']}_joining.mp4"
    local = local_comfy_file(job["video"])
    try:
        if not local:
            comfy_download(cfg, job["video"], part)
        conform(LIBRARY / src["file"], full_src, job["width"], job["height"], src.get("has_audio"))
        join_clips(full_src, local or part, temporary)
        temporary.replace(OUTPUTS / name)
    finally:
        for path in (part, full_src, temporary):
            path.unlink(missing_ok=True)
    (Path(cfg["comfy_input_dir"]) / job["extend"]["tail"]).unlink(missing_ok=True)
    return name


def refresh_jobs(cfg):
    # the browser poll and the 🤖 Agent worker both refresh; serialized so a finished extension
    # is never handed to two join workers
    with REFRESH_LOCK:
        return _refresh_jobs(cfg)


def _refresh_jobs(cfg):
    with lock:
        jobs = load_json(JOBS_PATH, [])
        # a picture job whose API thread is gone (the server restarted mid-call) will never finish
        lost = [j for j in jobs if j.get("mode") == "image" and j["status"] in ("queued", "running")
                and j["id"] not in IMAGE_ACTIVE]
        for job in lost:
            job.update(status="error", error="生图中断（服务重启过），请重新生成", finished=time.time())
        if lost:
            save_json(JOBS_PATH, jobs)
    # picture jobs are updated by their own API thread; only ComfyUI jobs are polled here
    pending = [j for j in jobs if j["status"] in ("queued", "running", "joining") and j.get("mode") != "image"]
    gpu = gpu_name(cfg) if pending else ""
    if pending:
        try:
            q = comfy(cfg, "/queue")
        except OSError:
            return jobs
        running = {item[1] for item in q.get("queue_running", [])}
        queued = {item[1] for item in q.get("queue_pending", [])}
        joins, renamed = [], set()
        for job in pending:
            if job["status"] == "joining":
                if job.get("video") and job["id"] not in JOINING_JOBS:
                    joins.append(job)
                continue
            entry = history_entry(cfg, job["id"])
            if entry:
                st = MONITOR.snapshot(job["id"])
                if st:
                    learn(job, st, gpu)
                if entry["status"].get("status_str") == "error":
                    job.update(status="error", error=execution_error(entry))
                    continue
                job.update(video=saved_video(entry), finished=time.time(), run_seconds=run_seconds(st))
                if job.get("extend") and job["video"]:
                    job["status"] = "joining"
                    joins.append(job)
                else:
                    job["status"] = "done"
            elif job["id"] in running:
                job["status"] = "running"
            elif job.get("agent_attempt") and job["id"] not in queued:
                job.update(status="error", error="ComfyUI 找不到这个工作。可从短片记录继续。")
            elif job["id"] not in queued:  # ComfyUI restarted and lost it: queue it again
                old = job["id"]
                requeue_lost(cfg, job)
                if job["id"] != old:
                    renamed.add(old)
        with lock:
            stored = {j["id"]: j for j in load_json(JOBS_PATH, []) if j["id"] not in renamed}
            stored.update({j["id"]: j for j in pending})
            jobs = sorted(stored.values(), key=lambda j: -j["created"])
            save_json(JOBS_PATH, jobs)
        sweep_pending(jobs)
        for job in joins:
            JOINING_JOBS.add(job["id"])
            threading.Thread(target=join_worker, args=(cfg, dict(job)), daemon=True).start()
    stats = load_stats(gpu)
    for job in jobs:
        if job["status"] in ("queued", "running"):
            if job.get("mode") == "image":
                stage, percent, eta = image_estimate(job, stats)
            else:
                stage, percent, eta = estimate(job, MONITOR.snapshot(job["id"]), stats)
            job["progress"] = {"stage": stage, "percent": percent, "eta": round(eta) if eta is not None else None,
                               "live": job.get("mode") == "image" or MONITOR.connected}
        elif job["status"] == "joining":
            job["progress"] = {"stage": "join", "percent": 99, "eta": 5, "live": True}
    return jobs


def join_worker(cfg, job):
    try:
        update = {"status": "done", "full_video": finish_extend(cfg, job)}
    except Exception as e:
        update = {"status": "done", "join_error": f"接回原片失败：{e}"}
    with REFRESH_LOCK:
        JOINING_JOBS.discard(job["id"])
        update_job(job["id"], **update)


# ---------------------------------------------------------------- 🤖 短片 Agent
# The T8 pattern for small models: ONE compact structured call writes the whole short as a contract,
# everything mechanical (durations, reference labels, line budget, chaining) is checked and derived locally,
# and only a failed check goes back to the model, once, with the exact problems listed.
# Each segment then runs through the ordinary 🧸 参考 path (API rewriter → Ref2VA) and is chained onto the
# previous one with H3 Motion Context, so the last segment's full video is the whole short.

AGENT_PATH = DATA / "agent_runs.json"
AGENT_CPS = 4.0  # spoken characters per second a segment can carry
AGENT_SYSTEM = """你是短片导演。用户给你几张参考图（标签：{labels}）和一句指示，你要规划一支 {total} 秒的短片，
分成 {n} 段；每段是一次视频生成（4 到 15 秒），段与段会直接接在一起播放。

只输出一个 JSON 对象，不要任何说明：
{{"title": "片名",
  "logline": "一句话说完整个故事",
  "bible": {{"characters": [{{"ref": "图片1", "name": "名字", "look": "外观与服装，一句"}}],
            "location": "主要场景、时间与光线，一句",
            "style": "影像风格，一句"}},
  "segments": [{{"seconds": 10,
                "refs": ["图片1"],
                "action": "这一段画面里实际发生的事：谁在画面哪一侧、做了什么具体动作、镜头怎么带",
                "dialogue": [{{"who": "名字", "line": "台词"}}],
                "sound": "环境声与音效",
                "end_state": "这一段最后一刻的画面：每个人在哪、什么姿势、手上拿着什么"}}]}}

规则：
- 一段只做一件事；第 k 段从第 k-1 段的 end_state 开始，因果要接得上，最后一段要有收尾。
- 每段的台词总字数不超过“秒数×4”；可以没有台词（dialogue 给空数组）。
- refs 只能用上面列出的标签；角色出现在哪一段，那一段的 refs 就要有他的图。
- 所有段的 seconds 加起来必须等于 {total}。
- 写看得见、拍得出来的东西，不写心理活动。"""
AGENT_REVISE = """下面是目前这支短片的规划 JSON。用户想修改：{message}

只改用户要求的部分，其他段落一字不动；输出修改后的完整 JSON（同样格式、同样的总秒数 {total}）。

目前的规划：
{plan}"""
AGENT_LOCK = threading.RLock()
REFRESH_LOCK = threading.Lock()
JOINING_JOBS = set()
AGENT_ACTIVE = set()
AGENT_WORKING = {"queued", "planning", "generating"}
AGENT_CANCEL = set()
AGENT_PLAN_PROGRESS = {}


def agent_runs():
    return load_json(AGENT_PATH, [])


def agent_runs_status():
    with AGENT_LOCK:
        runs = agent_runs()
        for run in runs:
            active = run["id"] in AGENT_ACTIVE
            if run["status"] in AGENT_WORKING and not active:
                run.update(status="interrupted", error="Toybox 上次执行已中断。")
            run["can_resume"] = not active and run["status"] != "done" and bool(run.get("plan"))
            progress = AGENT_PLAN_PROGRESS.get(run["id"])
            if run["status"] == "planning" and progress:
                run["plan_progress"] = dict(progress, observed_at=time.time())
    return runs


def agent_update(run_id, **fields):
    with AGENT_LOCK:
        runs = agent_runs()
        run = next((r for r in runs if r["id"] == run_id), None)
        if run is None:
            raise ValueError("找不到这支短片")
        run.update(fields)
        save_json(AGENT_PATH, runs)
    return dict(run)


def agent_log(run_id, text):
    with AGENT_LOCK:
        runs = agent_runs()
        for r in runs:
            if r["id"] == run_id:
                r.setdefault("log", []).append([round(time.time()), text])
        save_json(AGENT_PATH, runs)


def agent_chat(cfg, system, parts, *, on_event=None, diagnostics=None):
    ag = cfg["agent"]
    max_tokens = int(ag.get("max_tokens", DEFAULT_CONFIG["agent"]["max_tokens"]))
    knobs = {"temperature": float(ag["temperature"]), "top_p": 0.9, "max_length": max_tokens}
    if ag.get("provider") == "gemini":
        return gemini_chat(ag["gemini"], knobs, system, parts, max_tokens=max_tokens)
    return openai_chat(ag["openai"], knobs, system, parts, max_tokens=max_tokens,
                       stream=ag.get("stream", False), on_event=on_event, diagnostics=diagnostics)


def parse_contract(text):
    if not text:
        return None, "模型没有返回规划正文"
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None, "正文缺少完整的 JSON 对象"
    try:
        return json.loads(m.group(0)), None
    except json.JSONDecodeError as first:
        try:  # the most common small-model slip: a trailing comma before } or ]
            return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0))), None
        except json.JSONDecodeError:
            return None, f"JSON 第 {first.lineno} 行第 {first.colno} 列无法解析（{first.msg}）"


def plan_response_error(error, diagnostics, text):
    if diagnostics.get("finish_reason") == "length":
        limit = diagnostics["max_tokens"]
        if not text and diagnostics.get("reasoning"):
            return f"模型思考用完 {limit:,} 个 token，未返回规划正文。请关闭思考或提高规划输出上限。"
        return f"规划达到 {limit:,} 个 token 的输出上限。{error}。请提高规划输出上限。"
    if not text and diagnostics.get("reasoning"):
        return "模型只返回思考内容。请关闭思考后重新规划。"
    return error


def spoken(seg):
    return "".join(str(d.get("line", "")) for d in seg.get("dialogue") or [] if isinstance(d, dict))


def check_contract(plan, labels, total):
    """Local contract checks. Mechanical slips (durations) are fixed here; content problems are returned
    as a list for one correction round, the way T8's quality layer sends a prompt back."""
    errors, fixes = [], []
    segs = plan.get("segments") if isinstance(plan, dict) else None
    if not isinstance(segs, list) or not segs:
        return plan, ["没有 segments 数组"], fixes
    for k, seg in enumerate(segs, 1):
        if not isinstance(seg, dict):
            errors.append(f"第 {k} 段不是对象")
            continue
        try:
            sec = float(seg.get("seconds", 0))
        except (TypeError, ValueError):
            sec = 0
        if not 4 <= sec <= 15:
            fixes.append(f"第 {k} 段 {sec:g} 秒 → 夹到 4–15")
            sec = min(15.0, max(4.0, sec or 8.0))
        seg["seconds"] = sec
        bad = [r for r in seg.get("refs") or [] if r not in labels]
        if bad:
            errors.append(f"第 {k} 段的 refs 用了不存在的标签 {bad}（只能用 {labels}）")
        seg["refs"] = [r for r in seg.get("refs") or [] if r in labels]
        if len(str(seg.get("action", ""))) < 15:
            errors.append(f"第 {k} 段的 action 太短，要写出看得见的具体动作与镜头")
        if not str(seg.get("end_state", "")).strip():
            errors.append(f"第 {k} 段缺 end_state（下一段要从这里接）")
        n_chars = len(re.sub(r"[\s，。！？、,.!?…“”\"']", "", spoken(seg)))
        if n_chars > sec * AGENT_CPS * 1.25:
            errors.append(f"第 {k} 段台词 {n_chars} 字，{sec:g} 秒最多约 {int(sec * AGENT_CPS)} 字：删短或拆段")
    secs = [s["seconds"] for s in segs if isinstance(s, dict)]
    if secs and abs(sum(secs) - total) > 0.5:  # rescale, then let the last segment absorb rounding
        scale = total / sum(secs)
        for s in segs[:-1]:
            s["seconds"] = float(min(15, max(4, round(s["seconds"] * scale))))
        segs[-1]["seconds"] = float(min(15, max(4, total - sum(s["seconds"] for s in segs[:-1]))))
        fixes.append(f"总秒数 {sum(secs):g} → 依比例调成 {sum(s['seconds'] for s in segs):g}")
    return plan, errors, fixes


def agent_plan(cfg, run, revise=None, *, on_event=None):
    """One planning call (+ at most one correction call). Returns the checked plan."""
    labels = [f"图片{i}" for i in range(1, len(run["images"]) + 1)]
    total = int(run["total"])
    n = max(1, -(-total // 15))  # ceil(total / 15): fewest segments that fit, each ≤ 15 s
    system = AGENT_SYSTEM.format(labels="、".join(labels) or "（没有参考图）", total=total, n=n)
    parts = []
    for label, aid in zip(labels, run["images"]):
        parts += [("text", f"{label}："), ("image", open_rgb(media_path(asset(aid)), 512))]
    if revise:
        parts.append(("text", AGENT_REVISE.format(message=revise, total=total,
                                                  plan=json.dumps(run["plan"], ensure_ascii=False, indent=1))))
    else:
        parts.append(("text", f"指示：{run['instruction']}"))
    t0 = time.time()
    diagnostics = {}
    raw = agent_chat(cfg, system, parts, on_event=on_event, diagnostics=diagnostics)
    plan, parse_error = parse_contract(raw)
    if plan is None:
        detail = plan_response_error(parse_error, diagnostics, raw)
        if diagnostics.get("finish_reason") == "length" or not raw:
            raise RuntimeError(detail)
        errors = [detail]
    else:
        errors = check_contract(plan, labels, total)[1]
    rounds = 1
    if errors:  # one correction round with the exact problems, like T8's correction_messages
        agent_log(run["id"], "契约检查没过，打回修正：" + "；".join(errors))
        fix = parts + [("text", "你上一版的输出：\n" + raw[:6000] + "\n\n有这些问题，只修正它们，输出完整 JSON：\n- "
                        + "\n- ".join(errors))]
        diagnostics = {}
        raw2 = agent_chat(cfg, system, fix, on_event=on_event, diagnostics=diagnostics)
        plan2, parse_error = parse_contract(raw2)
        rounds = 2
        if plan2 is not None:
            plan = plan2
        elif plan is None:
            raise RuntimeError(f"规划模型两轮都未返回合法 JSON。第二轮：{plan_response_error(parse_error, diagnostics, raw2)}")
        else:
            agent_log(run["id"], f"修正回复无法使用，沿用初稿。{plan_response_error(parse_error, diagnostics, raw2)}")
    plan, errors, fixes = check_contract(plan, labels, total)
    return plan, {"seconds": round(time.time() - t0, 1), "rounds": rounds, "errors": errors, "fixes": fixes}


def segment_prompt(plan, k):
    """A 🧸 参考 prompt for segment k: bible facts the segment needs, then what happens, all in plain Chinese
    with @图片N tags. The API rewriter turns it into the official Ref2VA prompt."""
    seg, bible = plan["segments"][k], plan.get("bible") or {}
    refs = seg.get("refs") or []
    lines = [x for x in (bible.get("style"), bible.get("location")) if x]
    used = set()
    for c in bible.get("characters") or []:
        if isinstance(c, dict) and c.get("ref") in refs:
            lines.append(f"{c.get('name', '')}（@{c['ref']}）：{c.get('look', '')}")
            used.add(c["ref"])
    for r in refs:
        if r not in used:
            lines.append(f"参考 @{r}")
    if k > 0:
        lines.append("紧接上一段的最后一刻：" + str(plan["segments"][k - 1].get("end_state", "")))
    lines.append(str(seg.get("action", "")))
    for d in seg.get("dialogue") or []:
        if isinstance(d, dict) and d.get("line"):
            lines.append(f"{d.get('who', '')}说：“{d['line']}”")
    if seg.get("sound"):
        lines.append("声音：" + str(seg["sound"]))
    lines.append("这一段结束在：" + str(seg.get("end_state", "")))
    return "\n".join(lines)


def agent_output_prefix(attempt):
    return f"H3Toybox/agent_{uuid.UUID(attempt).hex}"


def agent_saved_video(job):
    """Recover a finalized MP4 from Colab's persistent ComfyUI output directory."""
    candidates = [job["video"]] if job.get("video") else []
    if attempt := job.get("agent_attempt"):
        prefix = agent_output_prefix(attempt)
        for path in sorted((DATA / "output").glob(f"{prefix}_?????_.mp4"), reverse=True):
            candidates.append({"filename": path.name, "subfolder": "H3Toybox", "type": "output"})
    for video in candidates:
        path = local_comfy_file(video)
        if path and agent_video_complete(path, job["seconds"]):
            return video
    return None


def agent_video_complete(path, seconds):
    if not path.is_file():
        return False
    try:
        last_frame(path, min_duration=seconds - 1)
    except (ValueError, IndexError, OSError, av.error.FFmpegError):
        return False
    return True


def agent_segment_job(segment):
    job_id, attempt = segment.get("job"), segment.get("attempt")
    return next((j for j in load_json(JOBS_PATH, []) if j["id"] == job_id
                 or (attempt and j.get("agent_attempt") == attempt)), None)


def recover_agent_job(cfg, job):
    """Attach to a live prompt or recover its output. A failed lookup leaves the job retryable."""
    with REFRESH_LOCK:
        job_id = job["id"]
        if job_id in JOINING_JOBS:
            return job

        full = f"{job_id}_full.mp4"
        if job.get("extend") and agent_video_complete(OUTPUTS / full, job["seconds"]):
            job.update(status="done", full_video=full, join_error=None)
            save_job(job)
            return job

        attempt = job.get("agent_attempt")
        prefix = agent_output_prefix(attempt) if attempt else None

        def matches(item):
            return item[1] == job_id or (prefix and
                item[2].get("sv", {}).get("inputs", {}).get("filename_prefix") == prefix)

        queue = comfy(cfg, "/queue")
        active = next((item for key in ("queue_running", "queue_pending")
                       for item in queue.get(key, []) if matches(item)), None)
        if active:
            job.update(id=active[1], status="queued")
        else:
            entry = history_entry(cfg, job_id)
            video = saved_video(entry) if entry and entry["status"].get("status_str") != "error" else None
            video = video or agent_saved_video(job)
            if not video and job["status"] == "submitting" and attempt:
                # Older ComfyUI may allocate an ID even when the submitter supplies one.
                history = comfy(cfg, "/history?max_items=50")
                for other_id, other in reversed(list(history.items())):
                    if matches(other["prompt"]) and other["status"].get("status_str") != "error":
                        video = saved_video(other)
                        if video:
                            job["id"] = other_id
                            break
            if not video:
                if (job["status"] == "done" and job.get("video") and not job.get("extend")
                        and not local_comfy_file(job["video"])):
                    return job  # A desktop ComfyUI can still serve a completed file after clearing history.
                job.update(status="error", error="这个 ComfyUI 工作已无法接回。")
                save_job(job)
                return None
            job.update(video=video, status="joining" if job.get("extend") else "done", join_error=None)
        job.pop("error", None)
        save_job(job, job_id)
        return job


def agent_segment_asset(segment):
    asset_id = segment.get("asset")
    if not asset_id:
        return None
    item = next((i for i in library_index() if i["id"] == asset_id), None)
    if item and (LIBRARY / item["file"]).is_file():
        return item
    return None


def wait_job(cfg, job_id, run_id):
    while True:
        if run_id in AGENT_CANCEL:
            raise RuntimeError("已停止")
        job = next((j for j in refresh_jobs(cfg) if j["id"] == job_id), None)
        if job is None:
            raise RuntimeError("工作不见了（被移除了？）")
        if job["status"] == "error":
            raise RuntimeError(job.get("error") or "生成失败")
        if job["status"] == "done":
            if job.get("join_error"):
                raise RuntimeError(job["join_error"])
            return job
        time.sleep(4)


def agent_worker(cfg, run_id, revise=None, *, resume=False):
    try:
        run = agent_runs_get(run_id)
        cfg = copy.deepcopy(cfg)
        cfg["agent"]["provider"] = run.get("planner") or cfg["agent"]["provider"]
        start = 0
        if revise is not None or not run.get("plan"):
            progress = {
                "started_at": time.time(),
                "stream": cfg["agent"]["provider"] == "openai" and cfg["agent"].get("stream", False),
            }
            with AGENT_LOCK:
                AGENT_PLAN_PROGRESS[run_id] = progress

            def record_event():
                with AGENT_LOCK:
                    now = time.time()
                    progress.setdefault("first_event_at", now)
                    progress["last_event_at"] = now

            agent_update(run_id, status="planning")
            plan, meta = agent_plan(cfg, run, revise, on_event=record_event)
            if revise is not None:  # first segment whose contract changed; everything after it re-chains
                old = run.get("plan") or {}
                same_bible = old.get("bible") == plan.get("bible")
                if same_bible:
                    olds = old.get("segments") or []
                    while start < min(len(olds), len(plan["segments"])) and olds[start] == plan["segments"][start]:
                        if run["segments"][start]["status"] != "done" or not agent_segment_asset(run["segments"][start]):
                            break
                        start += 1
                agent_log(run_id, f"修改：{revise} → 从第 {start + 1} 段开始重做")
            segs = (run.get("segments") or [])[:start] + [{"status": "waiting"} for _ in plan["segments"][start:]]
            run = agent_update(run_id, plan=plan, plan_meta=meta, segments=segs, status="generating", final=None)
            agent_log(run_id, f"规划完成（{meta['seconds']} 秒，{meta['rounds']} 轮）" +
                      (f"；仍有提醒：{'；'.join(meta['errors'])}" if meta["errors"] else ""))
        plan = run["plan"]
        segs = run["segments"]
        if resume:
            while start < len(segs) and segs[start]["status"] == "done" and agent_segment_asset(segs[start]):
                start += 1
            agent_log(run_id, f"沿用已存规划，从第 {start + 1} 段继续" if start < len(segs) else "沿用已完成段落")
        prev_asset = segs[start - 1].get("asset") if start else None
        for k in range(start, len(plan["segments"])):
            if run_id in AGENT_CANCEL:
                raise RuntimeError("已停止")
            seg = plan["segments"][k]
            tray = [{"id": aid, "use_audio": True, "extend": False} for aid in run["images"]]
            if prev_asset and run.get("chain", True):
                tray.append({"id": prev_asset, "use_audio": True, "extend": True})
            req = {"mode": "ref", "prompt": segment_prompt(plan, k), "tray": tray, "seconds": seg["seconds"],
                   "aspect": run["aspect"], "resolution": run["resolution"], "intensity": run.get("intensity", "off"),
                   "skill": run.get("skill", ""), "seed": None, "profile": run.get("profile"),
                   "attention": run.get("attention"), "sampling": run.get("sampling")}
            checkpoint = segs[k]
            old_job = agent_segment_job(checkpoint) if resume else None
            saved_req = checkpoint.get("request")
            # If an earlier clip was regenerated, rebuild dependent prompts against the new extension source.
            if saved_req and saved_req["tray"] == tray:
                req = dict(saved_req)
            elif old_job and old_job.get("tray") == tray and old_job.get("final_prompt") is not None:
                req.update(final_prompt=old_job["final_prompt"], seed=old_job["seed"])
            elif old_job:
                old_job = None
            job = None
            item = None
            if old_job:
                item = asset_from_job(old_job["id"])
                job = old_job if item else recover_agent_job(cfg, old_job)
            if job and not item:
                checkpoint.update(status="generating", job=job["id"])
                agent_update(run_id, segments=segs)
                job = wait_job(cfg, job["id"], run_id)
                try:
                    item = add_output_to_library(cfg, job["id"], run.get("folder"), reuse=True)
                except urllib.error.HTTPError as e:
                    if e.code != 404:
                        raise
                except FileNotFoundError:
                    pass
            if not item:
                if "final_prompt" not in req:
                    segs[k] = {"status": "rewriting", "prompt": req["prompt"]}
                    agent_update(run_id, segments=segs)
                    req["final_prompt"] = rewrite(cfg, req)["prompt"]
                if req["seed"] is None:
                    req["seed"] = random.randint(0, 2**48)
                attempt = str(uuid.uuid4())
                segs[k] = {"status": "generating", "prompt": req["prompt"], "request": req, "attempt": attempt}
                agent_update(run_id, segments=segs)
                if run_id in AGENT_CANCEL:
                    raise RuntimeError("已停止")
                job = generate(cfg, req, attempt=attempt)
                segs[k]["job"] = job["id"]
                agent_update(run_id, segments=segs)
                job = wait_job(cfg, job["id"], run_id)
                item = add_output_to_library(cfg, job["id"], run.get("folder"), reuse=True)
            prev_asset = item["id"]
            segs[k].update(status="done", job=job["id"], asset=prev_asset, video=job.get("full_video"))
            agent_update(run_id, segments=segs)
        last = segs[-1]
        final_job = agent_segment_job(last) or {}
        item = agent_segment_asset(last)
        agent_update(run_id, status="done", final={"full_video": final_job.get("full_video"),
                     "video": final_job.get("video"), "asset_file": item["file"] if item else None})
        agent_log(run_id, "完成 🎬")
    except Exception as e:
        agent_update(run_id, status="error", error=f"{type(e).__name__}: {e}")
    finally:
        with AGENT_LOCK:
            AGENT_PLAN_PROGRESS.pop(run_id, None)
            AGENT_CANCEL.discard(run_id)
            AGENT_ACTIVE.discard(run_id)


def agent_runs_get(run_id):
    run = next((r for r in agent_runs() if r["id"] == run_id), None)
    if run is None:
        raise ValueError("找不到这支短片")
    return run


def launch_agent(cfg, run_id, status, **kwargs):
    with AGENT_LOCK:
        if run_id in AGENT_ACTIVE:
            raise ValueError("这支短片还在做，请等它结束")
        run = agent_update(run_id, status=status, error=None)
        AGENT_ACTIVE.add(run_id)
        try:
            threading.Thread(target=agent_worker, args=(cfg, run_id), kwargs=kwargs, daemon=True).start()
        except RuntimeError as e:
            AGENT_ACTIVE.discard(run_id)
            agent_update(run_id, status="error", error=str(e))
            raise
        return run


def agent_start(cfg, b):
    images = [i for i in b.get("images", []) if asset(i)["kind"] == "image"]
    if not b.get("instruction", "").strip():
        raise ValueError("请写一句你想要的短片")
    total = int(b.get("total", 30))
    if not 8 <= total <= int(cfg["agent"]["max_seconds"]):
        raise ValueError(f"短片长度要在 8 到 {cfg['agent']['max_seconds']} 秒之间")
    profile, _ = pick_profile(cfg, b)
    if profiles.PROFILES[profile].get("ref_only") and not images:
        raise ValueError(f"「{profiles.PROFILES[profile]['label']}」模式只能用于参考生成：请先放至少一张参考图")
    run_id = uuid.uuid4().hex[:10]
    folder = folder_action({"action": "create", "name": "🤖 " + b["instruction"][:12]})[-1]["id"]
    run = {"id": run_id, "created": time.time(), "status": "queued", "instruction": b["instruction"], "images": images,
           "total": total, "aspect": b.get("aspect", "9:16") if b.get("aspect") != "auto" else "9:16",
           "resolution": b.get("resolution", "720P"), "intensity": b.get("intensity", "off"), "skill": b.get("skill", ""),
           "chain": bool(b.get("chain", True)), "folder": folder, "profile": profile, "attention": b.get("attention"),
           "sampling": b.get("sampling"),
           "planner": b.get("planner") if b.get("planner") in ("openai", "gemini") else cfg["agent"]["provider"], "log": []}
    with AGENT_LOCK:
        runs = agent_runs()
        runs.insert(0, run)
        save_json(AGENT_PATH, runs)
        return launch_agent(cfg, run_id, "queued")


def agent_revise(cfg, b):
    with AGENT_LOCK:
        run = agent_runs_get(b["id"])
        if not run.get("plan"):
            raise ValueError("还没有规划可以改")
        return launch_agent(cfg, run["id"], "planning", revise=b["message"])


def agent_resume(cfg, b):
    with AGENT_LOCK:
        run = agent_runs_get(b["id"])
        if not run.get("plan") or run["status"] == "done":
            raise ValueError("这支短片没有可继续的段落")
        return launch_agent(cfg, run["id"], "generating", resume=True)


def generate_any(cfg, req):
    mode = req.get("mode")
    if mode == "image":
        return generate_image(cfg, req)
    if mode == "dh":
        return generate_dh(cfg, req)
    return generate(cfg, req)


def agent_stop(run_id):
    with AGENT_LOCK:
        if run_id in AGENT_ACTIVE:
            AGENT_CANCEL.add(run_id)


def delete_job(job_id):
    with lock:
        save_json(JOBS_PATH, [j for j in load_json(JOBS_PATH, []) if j["id"] != job_id])


def config_payload(cfg):
    """Everything the page needs at start: settings (without keys), directors, size options, LoRA nodes."""
    wf = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    loras = [{"id": k, "name": v["inputs"]["lora_name"], "strength": v["inputs"]["strength_model"]}
             for k, v in wf.items() if v["class_type"] == "LoraLoaderModelOnly"]
    modes = profile_list(cfg)
    return {"config": public_config(cfg), "skills": load_skills(cfg), "aspects": list(ASPECTS),
            "image_sizes": list(IMAGE_SIZES), "lora_nodes": loras,
            "profiles": modes, "default_profile": profiles.default_mode(modes), "storage": {"drive": ON_DRIVE},
            "rewrite_seconds": load_stats()["rewrite"]}


def comfy_status(cfg):
    comfy(cfg, "/system_stats", timeout=5)
    return {"ok": True}


def ok(_=None):
    return {"ok": True}


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    FILES = {"/static/": STATIC, "/library/": LIBRARY, "/outputs/": OUTPUTS}

    def log_message(self, fmt, *args):
        pass

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        if not path or not path.is_file():
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

    def send_comfy_file(self, cfg, query):
        """A ComfyUI output (/api/view): from disk when it is there, otherwise proxied from ComfyUI's /view."""
        params = dict(urllib.parse.parse_qsl(query))
        local = local_comfy_file(params) if params.get("filename") else None
        if local:
            return self.send_file(local)
        url = cfg["comfy_url"].rstrip("/") + "/view?" + urllib.parse.urlencode(params)
        with urllib.request.urlopen(url, timeout=120) as r:
            self.send_response(200)
            self.send_header("Content-Type", r.headers.get("Content-Type", "video/mp4"))
            if r.headers.get("Content-Length"):
                self.send_header("Content-Length", r.headers["Content-Length"])
            self.end_headers()
            shutil.copyfileobj(r, self.wfile)

    def body_json(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        cfg = load_config()
        routes = {
            "/api/folders": lambda: load_json(FOLDERS_PATH, []),
            "/api/library": library_index,
            "/api/jobs": lambda: refresh_jobs(cfg),
            "/api/agent/runs": agent_runs_status,
            "/api/config": lambda: config_payload(cfg),
            "/api/comfy_status": lambda: comfy_status(cfg),
        }
        try:
            if url.path == "/":
                return self.send_file(STATIC / "index.html")
            for prefix, base in self.FILES.items():
                if url.path.startswith(prefix):
                    return self.send_file(safe_child(base, url.path[len(prefix):]))
            if url.path == "/api/view":
                return self.send_comfy_file(cfg, url.query)
            if url.path in routes:
                return self.send_json(routes[url.path]())
            self.send_error(404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        cfg = load_config()
        try:
            if url.path == "/api/upload":  # raw file body, name and folder in headers
                name = urllib.parse.unquote(self.headers.get("X-Filename", "upload"))
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                folder = urllib.parse.unquote(self.headers.get("X-Folder", "")) or None
                if self.headers.get("X-Upload-Id"):  # one piece of a larger upload
                    return self.send_json(upload_piece(cfg, self.headers["X-Upload-Id"], int(self.headers.get("X-Offset", 0)),
                                                       int(self.headers.get("X-Total", 0)), body, name, folder))
                return self.send_json(add_asset(cfg, name, body, folder))
            b = self.body_json()
            routes = {
                "/api/library/delete": lambda: ok(delete_asset(cfg, b["id"])),
                "/api/library/from_job": lambda: add_output_to_library(cfg, b["id"], b.get("folder")),
                "/api/library/move": lambda: move_assets(b["ids"], b.get("folder")),
                "/api/folders": lambda: folder_action(b),
                "/api/test": lambda: test_model_endpoint(cfg, b),
                "/api/rewrite": lambda: rewrite(cfg, b),
                "/api/generate": lambda: generate_any(cfg, b),
                "/api/jobs/delete": lambda: ok(delete_job(b["id"])),
                "/api/agent/start": lambda: agent_start(cfg, b),
                "/api/agent/revise": lambda: agent_revise(cfg, b),
                "/api/agent/resume": lambda: agent_resume(cfg, b),
                "/api/agent/stop": lambda: ok(agent_stop(b["id"])),
                "/api/config": lambda: ok(save_config(b)),
            }
            if url.path not in routes:
                return self.send_error(404)
            self.send_json(routes[url.path]())
        except subprocess.CalledProcessError as e:
            self.send_json({"error": "ffmpeg 失败：" + (e.stderr or b"").decode("utf-8", "replace")[-800:]}, 400)
        except (ValueError, RuntimeError, KeyError) as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:
            self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)


def safe_child(base, rel):
    path = (base / urllib.parse.unquote(rel)).resolve()
    if base.resolve() not in path.parents:
        raise ValueError("invalid path")
    return path


if __name__ == "__main__":
    LIBRARY.mkdir(parents=True, exist_ok=True)
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    n = restore_inputs(load_config())
    if n:
        print(f"Restored {n} library files into ComfyUI's input folder")
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    MONITOR.start()
    print(f"H3 Toybox running at http://127.0.0.1:{PORT}  (data: {DATA})")
    httpd.serve_forever()
