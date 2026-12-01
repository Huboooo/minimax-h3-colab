# -*- coding: utf-8 -*-
"""產生 Colab 筆記本 H3_Toybox.ipynb（在 repo 根目錄執行：python tools/build_notebooks.py）
筆記本是產物，要改請改這支再重新產生。"""
import json, io, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)


def md(s):
    return {'cell_type': 'markdown', 'metadata': {}, 'source': s}


def code(s):
    return {'cell_type': 'code', 'metadata': {'cellView': 'form'}, 'execution_count': None, 'outputs': [], 'source': s}


# ComfyUI 只當背景引擎、不開它的介面；瀏覽器只開 toybox/ 這個前端（Colab 內建代理）。
TOYBOX = [
    md("""# H3 Toybox｜Colab 版（可愛的 MiniMax H3 網頁前端）

把想像丟進玩具箱，搖一搖就變成影片 🧸 ComfyUI 只在背景當引擎，所有操作都在 H3 Toybox 網頁裡。

**執行階段選 L4 GPU**（A100 也可以但很耗點數；T4 跑不動），然後**只要跑 ①**：

| 格 | 什麼時候跑 |
|---|---|
| ① 一鍵部署 | 每次開機跑一次：檢查 GPU → 掛雲端硬碟 → 安裝 → 下載模型（約 41 GB）→ 啟動 → 出現網頁連結。**重跑 ① 就是更新程式並重啟**，已裝、已下載的會跳過 |
| ② 重新打開網頁 | 連結失效或分頁關掉時 |
| ③（可選）cloudflare 網址 | 瀏覽器登入的 Google 帳號和 Colab 不同時 |
| 🔍 看紀錄 | 出問題時 |

**第一次打開網頁先到 ⚙ 设置填 API 金鑰**：提示詞改寫、🖼 生圖、🤖 短片 Agent 都用 **Gemini** 或 **OpenAI 相容端點**（生圖、規劃沒單獨填金鑰時沿用改寫的）。

**網頁裡能做的事**
- 🧸 **參考生成**：圖片 9 張／影片 3 支／聲音 3 段當參考，提示詞裡用 `@图片1` 標記
- 🎞 **首尾幀**：只放首幀、只放尾幀、或兩張都放
- ✏️ **純文字**：只靠一段描述
- 🗣 **數字人**：一張人物照＋台詞 → 會說話的影片（照片比例就是影片比例）
- 🧵 **延伸影片**：參考影片勾「延伸」，新片段從它的最後一格接下去，並自動接回原片
- 🖼 **圖片**：Gemini（Nano Banana）或 OpenAI 相容的生圖 API，文生圖或拿最多 9 張圖做編輯；畫好按「🎬 變成影片」當首幀
- 🤖 **短片 Agent**：一句話規劃成多段短片，中斷後可以繼續、做好後可以用一句話修改
- ✨ **提示詞改寫**：把中文描述擴寫成 H3 規格的英文提示詞；導演 Skill 可選「產品廣告｜豎屏快節奏」等
- ⚡ **快速模式**（預設開）：8 步出片；關掉是 12 步
- 📁 **素材庫資料夾**：把圖片、影片、聲音拖進資料夾整理

**Hugging Face 權杖（建議）**：左側欄「🔑 密鑰」新增 `HF_TOKEN`（請用**唯讀**權杖），並開啟「筆記本存取權」。

模型：`Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion`（int8，LightX2V 8 步加速已融合）＋官方 Qwen3-VL 文字編碼器與 VAE；其他 LoRA、語意橋與潛空間放大器鏡像在 [dseditor/minimax-h3-studio-assets](https://huggingface.co/dseditor/minimax-h3-studio-assets)（各檔來源見該頁）。授權依照各來源模型。

最新版：<https://github.com/Huboooo/minimax-h3-colab>"""),
    code("""#@title ① 一鍵部署（可以重跑：已裝、已下載的會跳過，程式會更新，ComfyUI 與 H3 Toybox 會重啟）
#@markdown **作品存到雲端硬碟**「我的雲端硬碟/H3Toybox」：素材庫、資料夾、影片、生成紀錄，斷線重開後再跑 ① 都還在。
SAVE_TO_DRIVE = True  #@param {type:"boolean"}
#@markdown **API 金鑰也存到雲端硬碟**（下次不用重貼；但雲端硬碟裡會有一份金鑰檔）
SAVE_API_KEYS = False  #@param {type:"boolean"}
import importlib, json, os, shutil, subprocess, sys, time, urllib.request
from pathlib import Path

LOG = Path('/content/h3_setup.log')  # 安裝細節都寫這裡，畫面只印階段
T0 = time.time()


def step(msg):
    print(f'[{(time.time() - T0) / 60:4.1f} 分] {msg}', flush=True)


def run(*cmd, check=True, **kw):
    with open(LOG, 'a', encoding='utf-8') as log:
        log.write('\\n$ ' + ' '.join(map(str, cmd)) + '\\n'); log.flush()
        r = subprocess.run([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT, **kw)
    if check and r.returncode:
        print(LOG.read_text(encoding='utf-8', errors='ignore')[-3000:])
        raise RuntimeError(f'失敗：{" ".join(map(str, cmd))}（完整紀錄：{LOG}）')
    return r


def clone(url, dest):
    if Path(dest).exists():
        run('git', '-C', dest, 'pull', '--ff-only', check=False)
    else:
        run('git', 'clone', '--depth', '1', url, dest)


def wait_http(url, name, log, tries):
    for _ in range(tries):
        try:
            urllib.request.urlopen(url, timeout=2); return
        except Exception:
            time.sleep(2)
    print(open(log, encoding='utf-8', errors='ignore').read()[-3000:])
    raise RuntimeError(f'{name} 沒有啟動成功，看上面的紀錄（完整紀錄：{log}）')


COMFY = Path('/content/ComfyUI')
REPO = Path('/content/minimax-h3-colab-fork')  # fork 專用目錄，不沿用舊執行階段的上游 checkout
APP = REPO / 'toybox'
UNET = 'Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors'

# ---- 1/5 檢查（不符就停下，什麼都不裝）
q = subprocess.run(['nvidia-smi', '--query-gpu=name,compute_cap,driver_version,memory.total', '--format=csv,noheader'],
                   capture_output=True, text=True)
if q.returncode or not q.stdout.strip():
    raise RuntimeError('沒有 GPU：請到「執行階段 → 變更執行階段類型」選 L4 GPU，再重跑 ①')
gpu, cap, drv, vram = [s.strip() for s in q.stdout.splitlines()[0].split(',')]
free = shutil.disk_usage('/content').free / 2**30
step(f'1/5 檢查：{gpu}｜capability {cap}｜驅動 {drv}｜{vram}｜磁碟剩 {free:.0f} GiB')
if tuple(int(x) for x in cap.split('.')) < (8, 0):
    raise RuntimeError(f'這張卡（capability {cap}）跑不動 int8 模型。請換 L4（或 A100）再重跑 ①。')
if int(drv.split('.')[0]) < 580:
    raise RuntimeError(f'驅動 {drv} 不支援 CUDA 13（需要 580 以上）。請換一台執行階段再試。')
if free < 56 and not (COMFY / 'models' / 'diffusion_models' / UNET).is_file():
    raise RuntimeError('磁碟剩不到 56 GiB，放不下約 41 GB 的模型。請換一台執行階段。')

# ---- 2/5 雲端硬碟（授權視窗在長時間下載之前跳出）與 HF 權杖
DATA = Path('/content/h3toybox_data')
if SAVE_TO_DRIVE:
    try:
        from google.colab import drive
        drive.mount('/content/drive')
        DATA = Path('/content/drive/MyDrive/H3Toybox')
    except Exception as e:
        print('⚠️ 沒有掛上雲端硬碟（', e, '）：這次的作品只存在暫存空間，關掉執行階段就會消失')
DATA.mkdir(parents=True, exist_ok=True)
try:
    from google.colab import userdata
    os.environ['HF_TOKEN'] = userdata.get('HF_TOKEN'); hf = '已讀到 HF_TOKEN'
except Exception:
    hf = '沒有 HF_TOKEN，匿名下載（人多時可能被限速）'
step(f'2/5 作品存放：{DATA}｜{hf}')

# ---- 3/5 安裝／更新：ComfyUI、3 個節點組、導演 Skill、H3 Toybox
step('3/5 安裝／更新程式…')
clone('https://github.com/Comfy-Org/ComfyUI.git', COMFY)
NODES = {
    'minimax-h3-audio-t8': 'https://github.com/T8mars/comfyui-minimax-h3-audio-T8',           # 語意橋 Semantic Bridge
    'comfyui-SelfLift': 'https://github.com/facok/comfyui-SelfLift',                         # 低解析度→潛空間放大→高解析度
    'ComfyUI-H3-Motion-Context': 'https://github.com/NikoDemon80/ComfyUI-H3-Motion-Context',  # 延伸影片（氣鎖）
}
for name, url in NODES.items():
    clone(url, COMFY / 'custom_nodes' / name)
clone('https://github.com/T8mars/comfyui-minimax-h3-prompt-enhancer-T8', '/content/t8-enhancer')  # 只用它的 Skill 文字檔
clone('https://github.com/Huboooo/minimax-h3-colab.git', REPO)
chunk = COMFY / 'custom_nodes' / 'h3_chunk_ffn'  # 分塊 FFN，省顯存
chunk.mkdir(parents=True, exist_ok=True)
shutil.copy(REPO / 'tools' / 'h3_chunk_ffn.py', chunk / '__init__.py')
cuda = subprocess.run([sys.executable, '-c', 'import torch; print(torch.version.cuda or "")'], capture_output=True, text=True)
if not cuda.stdout.strip().startswith('13'):
    step('    安裝 CUDA 13 版 PyTorch（int8 權重需要）…')
    run(sys.executable, '-m', 'pip', 'install', '-q', 'torch', 'torchvision', 'torchaudio',
        '--index-url', 'https://download.pytorch.org/whl/cu130')
run(sys.executable, '-m', 'pip', 'install', '-q', '-r', COMFY / 'requirements.txt', 'huggingface_hub', 'hf_xet')
if not shutil.which('ffmpeg'):
    print('⚠️ 沒有 ffmpeg：延伸影片會失敗')

# ---- 4/5 模型（已有就跳過）
importlib.invalidate_caches()
from huggingface_hub import hf_hub_download
ASSETS = 'dseditor/minimax-h3-studio-assets'
FILES = [  # (repo, 檔案, 放到 models/ 底下的哪裡)
    ('OliviaRossi/Minimax-H3-Sulphur3-10Erosmax-SingularityV2-TriPrism-TurboFusion', UNET, 'diffusion_models'),
    ('Comfy-Org/MiniMax-H3', 'text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors', 'text_encoders'),
    ('Comfy-Org/MiniMax-H3', 'vae/minimax_h3_video_vae_int8_convrot.safetensors', 'vae'),
    ('Comfy-Org/MiniMax-H3', 'vae/minimax_h3_audio_vae_fp32.safetensors', 'vae'),
    ('Comfy-Org/MiniMax-H3', 'loras/pika_h3_flex_ref2va_v1_bf16.safetensors', 'loras'),  # 影片與 32×32 TTS 共用
] + [(ASSETS, f, str(Path(f).parent)) for f in [
    # 不下載 turbo 加速 LoRA：TurboFusion 已融合 LightX2V 8 步加速
    'loras/MysticXXX_MMH3-V2.safetensors',
    'loras/H3_Combat_V2.safetensors',
    'loras/Motion_Repair.safetensors',
    'loras/H3_SPEED_slider.safetensors',
    'semantic_bridge/t8_compat/BUNNY_H3_ActionLogic_Bridge_V1_T8_Compat.safetensors',
    'latent_upscale_models/minimax_h3_latent_upscaler_3d_fp16_V2.safetensors',
]]
missing = [f for f in FILES if not (COMFY / 'models' / f[2] / Path(f[1]).name).is_file()]
step(f'4/5 模型：{len(FILES) - len(missing)}/{len(FILES)} 已就緒' + (f'，下載其餘 {len(missing)} 個…' if missing else ''))
for repo, name, folder in missing:
    target = COMFY / 'models' / folder / Path(name).name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(hf_hub_download(repo_id=repo, filename=name, local_dir='/content/hf'), target)
    step(f'    {target.name}  {target.stat().st_size / 2**30:.1f} GiB')
for g in ('VIDEO_PROMPT_WRITING_GUIDE_ref_en.md', 'VIDEO_PROMPT_WRITING_GUIDE_base_en.md'):  # 官方提示詞寫作指南（改寫照它寫）
    if not (APP / 'guides' / g).is_file():
        (APP / 'guides').mkdir(exist_ok=True)
        shutil.copy(hf_hub_download(repo_id='MiniMaxAI/MiniMax-H3', filename='docs/' + g, local_dir='/content/hf'), APP / 'guides' / g)

# ---- 5/5 啟動（已在跑就重啟）
step('5/5 啟動 ComfyUI 與 H3 Toybox…')
for proc in ('comfy_proc', 'toybox_proc'):
    if proc in globals() and globals()[proc].poll() is None:
        globals()[proc].terminate(); globals()[proc].wait()
# ComfyUI 的輸出資料夾直接設在 DATA/output（不能用連結接過去：ComfyUI 會拒絕存到 output 外面）
os.environ.setdefault('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments:True')
comfy_proc = subprocess.Popen([sys.executable, 'main.py', '--listen', '127.0.0.1', '--port', '8188',
                               '--output-directory', str(DATA / 'output')],
                              cwd=str(COMFY), stdout=open('/content/comfyui.log', 'w'), stderr=subprocess.STDOUT)
wait_http('http://127.0.0.1:8188/system_stats', 'ComfyUI', '/content/comfyui.log', tries=180)
# 只寫這台機器的路徑；設置頁改過的內容與 API 金鑰都保留
cfg_path = DATA / 'config.json'
cfg = json.loads(cfg_path.read_text(encoding='utf-8')) if cfg_path.exists() else {}
cfg.update(comfy_url='http://127.0.0.1:8188', comfy_input_dir=str(COMFY / 'input'),
           skills_dir='/content/t8-enhancer/directional_skills')
cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding='utf-8')
secrets = DATA / 'secrets.json' if SAVE_API_KEYS else Path('/content/h3toybox_secrets.json')
toybox_proc = subprocess.Popen([sys.executable, 'server.py'], cwd=str(APP),
                               env=dict(os.environ, H3TOYBOX_PORT='8190', H3TOYBOX_DATA=str(DATA), H3TOYBOX_SECRETS=str(secrets)),
                               stdout=open('/content/toybox.log', 'w'), stderr=subprocess.STDOUT)
wait_http('http://127.0.0.1:8190/api/config', 'H3 Toybox', '/content/toybox.log', tries=30)
step('✅ 完成。點下面的連結打開網頁（顯示成 localhost 也沒關係）；瀏覽器要登入和 Colab 同一個 Google 帳號，不同就跑 ③')
from google.colab import output
output.serve_kernel_port_as_window(8190, anchor_text='🧸 打開 H3 Toybox')
"""),
    code("""#@title ② 重新打開網頁（連結失效或分頁關掉時跑這格）
from google.colab import output
output.serve_kernel_port_as_window(8190, anchor_text='🧸 打開 H3 Toybox')
"""),
    code("""#@title ③（可選）用 cloudflare 網址開 H3 Toybox：瀏覽器登入的 Google 帳號和 Colab 不同時用
# ⚠️ 網址沒有密碼，拿到的人都能用你的 GPU —— 不要貼到公開的地方。
import re, subprocess, time
from pathlib import Path
CF = Path('/content/cloudflared')
if not CF.exists():
    subprocess.run(['wget', '-q', '-O', str(CF),
                    'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64'], check=True)
    CF.chmod(0o755)
old = globals().get('tun')
if old and old.poll() is None:
    old.terminate(); old.wait()
# 輸出寫進檔案，不要接 PIPE：PIPE 沒人讀會塞滿，通道就卡住
tun = subprocess.Popen([str(CF), 'tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:8190'],
                       stdout=open('/content/cloudflared.log', 'w'), stderr=subprocess.STDOUT)
url = None
for _ in range(60):
    time.sleep(1)
    m = re.search(r'https://[a-z0-9-]+\\.trycloudflare\\.com', open('/content/cloudflared.log').read())
    if m:
        url = m.group(0); break
print('👉 H3 Toybox：', url or '（沒拿到網址，看 /content/cloudflared.log）')
"""),
    code("""#@title 🔍 出問題時跑這格：看 GPU、安裝、ComfyUI 與 H3 Toybox 的紀錄
import subprocess


def tail(path, n=2000):
    try:
        return open(path, encoding='utf-8', errors='ignore').read()[-n:]
    except FileNotFoundError:
        return '（還沒有這個檔案）'


print(subprocess.run(['nvidia-smi'], capture_output=True, text=True).stdout)
print(subprocess.run(['free', '-g'], capture_output=True, text=True).stdout)
print('---- 安裝（/content/h3_setup.log）----')
print(tail('/content/h3_setup.log', 1500))
print('---- ComfyUI（/content/comfyui.log，只列重點）----')
keys = ('error', 'Error', 'Traceback', 'out of memory', 'SelfLift timing] high_resolution total', 'Prompt executed', 'IMPORT FAILED')
print('\\n'.join(l for l in tail('/content/comfyui.log', 10**7).splitlines() if any(k in l for k in keys))[-4000:])
print('---- H3 Toybox（/content/toybox.log）----')
print(tail('/content/toybox.log'))
"""),
]

NOTEBOOKS = {
    'H3_Toybox.ipynb': TOYBOX,
}
for fname, cs in NOTEBOOKS.items():
    nb = {'cells': cs,
          'metadata': {'accelerator': 'GPU', 'colab': {'provenance': [], 'gpuType': 'L4'},
                       'kernelspec': {'name': 'python3', 'display_name': 'Python 3'}},
          'nbformat': 4, 'nbformat_minor': 0}
    io.open(fname, 'w', encoding='utf-8', newline='\n').write(json.dumps(nb, ensure_ascii=False, indent=1) + '\n')
    # 自檢：每個 code cell 都要能編譯
    for i, c in enumerate(cs):
        if c['cell_type'] == 'code':
            compile(c['source'], f'{fname}:cell{i}', 'exec')
    print('ok', fname, 'cells =', len(cs))
