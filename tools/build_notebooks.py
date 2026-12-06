# -*- coding: utf-8 -*-
"""生成 Colab 笔记本 H3_Toybox.ipynb（在 repo 根目录运行：python tools/build_notebooks.py）
笔记本是产物，要改请改这个脚本再重新生成。"""
import json, io, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)


def md(s):
    return {'cell_type': 'markdown', 'metadata': {}, 'source': s}


def code(s):
    return {'cell_type': 'code', 'metadata': {'cellView': 'form'}, 'execution_count': None, 'outputs': [], 'source': s}


# ComfyUI 只当背景引擎、不开它的界面；浏览器只开 toybox/ 这个前端（Colab 内置代理）。
TOYBOX = [
    md("""# H3 Toybox｜Colab 版 MiniMax H3 视频生成 🧸

在 Colab 的 L4 上跑 MiniMax H3：所有操作都在 H3 Toybox 网页里，ComfyUI 只在背景当引擎。

## 开始
1. **选 GPU**：代码执行程序 → 更改运行时类型 → **L4**（A100 也行但很耗计算单元；T4 跑不动）
2. **HF 令牌（建议）**：左侧栏「🔑 密钥」添加 `HF_TOKEN`（**只读**令牌），并打开「笔记本访问权限」，下载不容易被限速
3. **在 ① 勾选要安装的生产模式（默认只勾高质量），然后跑 ①**：检查 GPU → 挂云端硬盘 → 安装 → 下载勾选的模型（只有第一次需要）→ 启动 → 出现网页链接
4. **在网页 ⚙ 设置填 API 密钥**：改写、生图、短片 Agent 用 Gemini 或 OpenAI 兼容接口；Gemini 可以填中转站地址，生图和规划没填密钥时沿用改写的

| 单元格 | 什么时候跑 |
|---|---|
| ① 一键部署 | 每次开机；**重跑就是更新程序并重启**，已装、已下载的会跳过 |
| ② 重新打开网页 | 链接失效或标签页关掉时 |
| ③ cloudflare 网址（可选） | 浏览器登录的 Google 账号和 Colab 不同时 |
| ④ 保活 | 排了很久的任务（例如 1080P、短片 Agent）想离开时：还有任务就一直跑，Pro+ 关掉浏览器也不断；做完可自动断开省计算单元 |
| 🔍 看记录 | 出问题时 |

## 网页功能
| 功能 | 说明 |
|---|---|
| 🧸 参考生成 | 最多 9 张图、3 段视频、3 段声音当参考，提示词用 `@图片1` 指名 |
| 🎞 首尾帧 | 只给首帧、只给尾帧，或两张都给 |
| ✏️ 纯文字 | 只靠一段描述 |
| 🗣 数字人 | 一张人物照＋台词 → 会说话的视频，照片比例就是视频比例 |
| 🧵 延伸视频 | 参考视频勾「延伸」，从它的最后一帧接下去，并自动接回原片 |
| 🖼 图片 | 文生图，或拿最多 9 张图编辑；按「🎬 变成视频」当首帧 |
| 🤖 短片 Agent | 一句话规划成多段短片；可以中断后继续，做好后用一句话修改 |
| ✨ 提示词改写 | 把中文描述扩写成 H3 规格的英文提示词，可选导演 Skill |
| 📁 素材库 | 图片、视频、声音拖进文件夹整理 |

## 生产模式（在 ① 勾选安装要用的模型）
网页上每条任务分别选四样，互不影响：

| 选项 | 内容 |
|---|---|
| **生产模式**（模型） | 下表五种，默认高质量 |
| **采样** | 自动（1080P 用两段式，480P／720P 用全分辨率）／两段式（快：前 4 步低分辨率，潜空间放大后再跑 4 步全分辨率）／全分辨率（细：8 步都在目标分辨率） |
| **注意力** | 自动／稀疏（快）／完整（细）；L4 这类小卡固定稀疏 |
| **动作强度** | 关＝不挂 LoRA；低／中／高＝挂上动作组 LoRA（⚙ 设置里分组） |

| 模型（按推测的画质从高到低） | 说明 | 显卡 | 单独安装约 |
|---|---|---|---|
| 极致画质（dmad_pdmd BF16） | BF16 主模型＋BF16 文本编码器＋FP16 VAE | 75 GiB 以上（A100 80GB、G4） | 98 GB |
| 高质量（dmad_pdmd INT8，默认） | TriPRISM dmad_pdmd：社区三模型合并，内置 DMAD＋PDMD 8 步加速 | L4 起 | 41 GB（大卡 46 GB） |
| 官方底模（Hybrid DMAD-PDMD INT8） | 官方 MiniMax H3 首尾帧版＋参考版分层混合（不掺社区模型），同样内置 DMAD＋PDMD；其他设置和高质量完全一样 | L4 起 | 40 GB（大卡 45 GB） |
| 官方（Turbo LoRA） | MiniMax 官方 INT8＋官方 turbo LoRA，照 Comfy-Org 官方模板：参考生成用 ref2va 4 步，首尾帧／纯文字用 fl2va 8 步，res_multistep；新项目最常见的做法；不能两段式 | L4 起 | 约 62 GB（两个模型） |
| 高速（FastH3 Omni） | G4 用 NVFP4，其他卡用 INT8；**只能用于参考生成**，不能两段式、不挂 LoRA | 38 GiB 以上 | 35 GB（G4）／44 GB |

- 画质排序是根据模型精度推测的，还没有实测对比；最值得比的是高质量、官方底模和官方（产品、物件还原度可能不同），以及两段式和全分辨率。
- 文本编码器、VAE、4 个 Toybox LoRA 和两段式用的潜空间放大器只下载一次；32 GiB 以上的卡用 FP16 VAE、注意力默认完整；显卡不够的模型勾了也会自动跳过。
- 停用：「标准（TurboFusion）」和「基础（PRISM＋SelfLift）」；旧任务、短片记录、旧笔记本副本里的它们都会自动改用高质量（基础的两段式现在任何模型都能选）。
- 视频位移 12、音频位移 3，Euler＋simple 8 步；LoRA 与放大器镜像在 [dseditor/minimax-h3-studio-assets](https://huggingface.co/dseditor/minimax-h3-studio-assets)（各文件来源见该页）；授权依照各来源模型

最新版：<https://github.com/Huboooo/minimax-h3-colab>"""),
    code("""#@title ① 一键部署（可以重跑：已装、已下载的会跳过，程序会更新，ComfyUI 与 H3 Toybox 会重启）
#@markdown **作品存到云端硬盘**「我的云端硬盘/H3Toybox」：素材库、文件夹、视频、生成记录，断线重开后再跑 ① 都还在。
SAVE_TO_DRIVE = True  #@param {type:"boolean"}
#@markdown **API 密钥也存到云端硬盘**（下次不用重贴；但云端硬盘里会有一份密钥文件）
SAVE_API_KEYS = False  #@param {type:"boolean"}
#@markdown ---
#@markdown #### 要安装的生产模式（只下载勾选的，网页上每条任务再选；按推测的画质从高到低排；显卡不够的会自动跳过）
#@markdown 极致画质（dmad_pdmd BF16）：BF16 主模型＋BF16 文本编码器＋FP16 VAE，要 75 GiB 以上的卡（A100 80GB、G4），约 98 GB
极致画质 = False  #@param {type:"boolean"}
#@markdown 高质量（dmad_pdmd INT8）：默认，L4 起，约 41 GB（含 LoRA 与两段式的放大器）
高质量 = True  #@param {type:"boolean"}
#@markdown 官方底模（Hybrid DMAD-PDMD INT8）：官方权重分层混合，除了主模型设置和高质量一样，L4 起，约 40 GB（和高质量一起装只多 19 GB）
官方底模 = False  #@param {type:"boolean"}
#@markdown 官方（Turbo LoRA）：MiniMax 官方 ref2va／fl2va INT8＋官方 turbo LoRA（照 Comfy-Org 官方模板），L4 起，约 62 GB
官方 = False  #@param {type:"boolean"}
#@markdown 高速（FastH3 Omni）：只能用于参考生成，要 38 GiB 以上的卡，约 35～44 GB
高速 = False  #@param {type:"boolean"}
import importlib, json, os, shutil, subprocess, sys, time, urllib.request
from pathlib import Path

LOG = Path('/content/h3_setup.log')  # 安装细节都写这里，画面只打印阶段
T0 = time.time()


def step(msg):
    print(f'[{(time.time() - T0) / 60:4.1f} 分] {msg}', flush=True)


def run(*cmd, check=True, **kw):
    with open(LOG, 'a', encoding='utf-8') as log:
        log.write('\\n$ ' + ' '.join(map(str, cmd)) + '\\n'); log.flush()
        r = subprocess.run([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT, **kw)
    if check and r.returncode:
        print(LOG.read_text(encoding='utf-8', errors='ignore')[-3000:])
        raise RuntimeError(f'失败：{" ".join(map(str, cmd))}（完整记录：{LOG}）')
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
    raise RuntimeError(f'{name} 没有启动成功，看上面的记录（完整记录：{log}）')


COMFY = Path('/content/ComfyUI')
REPO = Path('/content/minimax-h3-colab-fork')  # fork 专用目录，不沿用旧运行时的上游 checkout
APP = REPO / 'toybox'

# ---- 1/5 检查（不符就停下，什么都不装）
q = subprocess.run(['nvidia-smi', '--query-gpu=name,compute_cap,driver_version,memory.total', '--format=csv,noheader'],
                   capture_output=True, text=True)
if q.returncode or not q.stdout.strip():
    raise RuntimeError('没有 GPU：请到「代码执行程序 → 更改运行时类型」选 L4 GPU，再重跑 ①')
gpu, cap, drv, vram = [s.strip() for s in q.stdout.splitlines()[0].split(',')]
free = shutil.disk_usage('/content').free / 2**30
step(f'1/5 检查：{gpu}｜capability {cap}｜驱动 {drv}｜{vram}｜磁盘剩 {free:.0f} GiB')
if tuple(int(x) for x in cap.split('.')) < (8, 0):
    raise RuntimeError(f'这张卡（capability {cap}）跑不动 int8 模型。请换 L4（或 A100）再重跑 ①。')
if int(drv.split('.')[0]) < 580:
    raise RuntimeError(f'驱动 {drv} 不支持 CUDA 13（需要 580 以上）。请换一台运行时再试。')
# 这台机器的显卡与内存：决定哪些生产模式跑得动，也写进 config.json 给网页用
with open('/proc/meminfo') as f:
    ram_gib = next(int(l.split()[1]) for l in f if l.startswith('MemTotal')) / 2**20
GPU = {'name': gpu, 'cap': cap, 'vram_gib': round(float(vram.split()[0]) / 1024, 1), 'ram_gib': round(ram_gib, 1)}

# ---- 2/5 云端硬盘（授权窗口在长时间下载之前跳出）与 HF 令牌
DATA = Path('/content/h3toybox_data')
if SAVE_TO_DRIVE:
    # 勾了就一定要挂上：挂不上时停下，不再悄悄改存暂存空间（那样网页会是空的，作品也会跟着运行时消失）
    try:
        from google.colab import drive
        drive.mount('/content/drive')
    except Exception as e:
        raise RuntimeError(f'云端硬盘没挂上（{e}）。重跑 ①，在弹出的窗口里选你存作品的 Google 账号并允许访问；'
                           '不想存云端硬盘就取消勾选 SAVE_TO_DRIVE。') from None
    DATA = Path('/content/drive/MyDrive/H3Toybox')
DATA.mkdir(parents=True, exist_ok=True)


def count_items(path):
    try:
        return len(json.loads(path.read_text(encoding='utf-8')))
    except Exception:
        return 0


try:
    from google.colab import userdata
    os.environ['HF_TOKEN'] = userdata.get('HF_TOKEN'); hf = '已读到 HF_TOKEN'
except Exception:
    hf = '没有 HF_TOKEN，匿名下载（人多时可能被限速）'
found = f'已有 {count_items(DATA / "library" / "library.json")} 个素材、{count_items(DATA / "jobs.json")} 条生成记录'
step(f'2/5 作品存放：{"云端硬盘「我的云端硬盘/H3Toybox」" if SAVE_TO_DRIVE else "暂存空间（关掉运行时就会消失）"}｜{found}｜{hf}')
if SAVE_TO_DRIVE and found.startswith('已有 0 个素材、0 条'):
    print('    云端硬盘里还没有作品。以前存过的话，确认刚才授权的是同一个 Google 账号（看「我的云端硬盘」里有没有 H3Toybox 文件夹）')

# ---- 3/5 安装／更新：ComfyUI、节点组、导演 Skill、H3 Toybox
step('3/5 安装／更新程序…')
clone('https://github.com/Comfy-Org/ComfyUI.git', COMFY)
NODES = {
    'ComfyUI-H3-Motion-Context': 'https://github.com/NikoDemon80/ComfyUI-H3-Motion-Context',  # 延伸视频（气锁）
    'comfyui-SelfLift': 'https://github.com/facok/comfyui-SelfLift',                          # 两段式采样（低清→潜空间放大→高清）
}

for name, url in NODES.items():
    clone(url, COMFY / 'custom_nodes' / name)
clone('https://github.com/T8mars/comfyui-minimax-h3-prompt-enhancer-T8', '/content/t8-enhancer')  # 只用它的 Skill 文本文件
clone('https://github.com/Huboooo/minimax-h3-colab.git', REPO)
chunk = COMFY / 'custom_nodes' / 'h3_chunk_ffn'  # 分块 FFN，省显存
chunk.mkdir(parents=True, exist_ok=True)
shutil.copy(REPO / 'tools' / 'h3_chunk_ffn.py', chunk / '__init__.py')
cuda = subprocess.run([sys.executable, '-c', 'import torch; print(torch.version.cuda or "")'], capture_output=True, text=True)
if not cuda.stdout.strip().startswith('13'):
    step('    安装 CUDA 13 版 PyTorch（int8 权重需要）…')
    run(sys.executable, '-m', 'pip', 'install', '-q', 'torch', 'torchvision', 'torchaudio',
        '--index-url', 'https://download.pytorch.org/whl/cu130')
run(sys.executable, '-m', 'pip', 'install', '-q', '-r', COMFY / 'requirements.txt', 'huggingface_hub', 'hf_xet')
if not shutil.which('ffmpeg'):
    print('⚠️ 没有 ffmpeg：延伸视频会失败')

# ---- 4/5 模型：勾选的生产模式（已有就跳过；清单在 toybox/profiles.py，和网页用的是同一份）
importlib.invalidate_caches()
from huggingface_hub import HfApi, hf_hub_download
sys.path.insert(0, str(APP))
import profiles
importlib.reload(profiles)
WANT = {'quality': 极致画质, 'balanced': 高质量, 'hybrid': 官方底模, 'official': 官方, 'speed': 高速}
MODES = []
for pid, on in WANT.items():
    why = on and profiles.hardware_problem(pid, GPU)
    if why:
        print(f'⚠️ 跳过「{profiles.PROFILES[pid]["label"]}」：{why}')
    elif on:
        MODES.append(pid)
if not MODES:
    raise RuntimeError('没有可安装的生产模式：至少勾一个这张卡跑得动的模式，再重跑 ①')
FILES = profiles.files_for(MODES, GPU)
missing = [f for f in FILES if not (COMFY / 'models' / f[2] / Path(f[1]).name).is_file()]
need = sum(i.size or 0 for repo in {f[0] for f in missing}
           for i in HfApi().get_paths_info(repo, [f[1] for f in missing if f[0] == repo]))
free = shutil.disk_usage('/content').free
if need > free - 8 * 2**30:
    raise RuntimeError(f'磁盘不够：还要下载 {need / 1e9:.0f} GB，只剩 {free / 1e9:.0f} GB。少勾几个模式再重跑 ①。')
labels = '、'.join(profiles.PROFILES[m]['label'] for m in MODES)
step(f'4/5 模型（{labels}）：{len(FILES) - len(missing)}/{len(FILES)} 已就绪'
     + (f'，下载其余 {len(missing)} 个，约 {need / 1e9:.0f} GB…' if missing else ''))
for repo, name, folder in missing:
    target = COMFY / 'models' / folder / Path(name).name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(hf_hub_download(repo_id=repo, filename=name, local_dir='/content/hf'), target)
    step(f'    {target.name}  {target.stat().st_size / 2**30:.1f} GiB')
for g in ('VIDEO_PROMPT_WRITING_GUIDE_ref_en.md', 'VIDEO_PROMPT_WRITING_GUIDE_base_en.md'):  # 官方提示词写作指南（改写照它写）
    if not (APP / 'guides' / g).is_file():
        (APP / 'guides').mkdir(exist_ok=True)
        shutil.copy(hf_hub_download(repo_id='MiniMaxAI/MiniMax-H3', filename='docs/' + g, local_dir='/content/hf'), APP / 'guides' / g)

# ---- 5/5 启动（已在跑就重启）
step('5/5 启动 ComfyUI 与 H3 Toybox…')
for proc in ('comfy_proc', 'toybox_proc'):
    if proc in globals() and globals()[proc].poll() is None:
        globals()[proc].terminate(); globals()[proc].wait()
# ComfyUI 的输出文件夹直接设在 DATA/output（不能用链接接过去：ComfyUI 会拒绝存到 output 外面）
os.environ.setdefault('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments:True')
comfy_proc = subprocess.Popen([sys.executable, 'main.py', '--listen', '127.0.0.1', '--port', '8188',
                               '--output-directory', str(DATA / 'output')],
                              cwd=str(COMFY), stdout=open('/content/comfyui.log', 'w'), stderr=subprocess.STDOUT)
wait_http('http://127.0.0.1:8188/system_stats', 'ComfyUI', '/content/comfyui.log', tries=180)
# 只写这台机器的路径；设置页改过的内容与 API 密钥都保留
cfg_path = DATA / 'config.json'
cfg = json.loads(cfg_path.read_text(encoding='utf-8')) if cfg_path.exists() else {}
cfg.update(comfy_url='http://127.0.0.1:8188', comfy_input_dir=str(COMFY / 'input'),
           skills_dir='/content/t8-enhancer/directional_skills', gpu=GPU)
cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding='utf-8')
secrets = DATA / 'secrets.json' if SAVE_API_KEYS else Path('/content/h3toybox_secrets.json')
toybox_proc = subprocess.Popen([sys.executable, 'server.py'], cwd=str(APP),
                               env=dict(os.environ, H3TOYBOX_PORT='8190', H3TOYBOX_DATA=str(DATA), H3TOYBOX_SECRETS=str(secrets)),
                               stdout=open('/content/toybox.log', 'w'), stderr=subprocess.STDOUT)
wait_http('http://127.0.0.1:8190/api/config', 'H3 Toybox', '/content/toybox.log', tries=30)
step('✅ 完成。点下面的链接打开网页（显示成 localhost 也没关系）；浏览器要登录和 Colab 同一个 Google 账号，不同就跑 ③')
from google.colab import output
output.serve_kernel_port_as_window(8190, anchor_text='🧸 打开 H3 Toybox')
"""),
    code("""#@title ② 重新打开网页（链接失效或标签页关掉时跑这格）
from google.colab import output
output.serve_kernel_port_as_window(8190, anchor_text='🧸 打开 H3 Toybox')
"""),
    code("""#@title ③（可选）用 cloudflare 网址开 H3 Toybox：浏览器登录的 Google 账号和 Colab 不同时用
# ⚠️ 网址没有密码，拿到的人都能用你的 GPU —— 不要贴到公开的地方。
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
# 输出写进文件，不要接 PIPE：PIPE 没人读会塞满，通道就卡住
tun = subprocess.Popen([str(CF), 'tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:8190'],
                       stdout=open('/content/cloudflared.log', 'w'), stderr=subprocess.STDOUT)
url = None
for _ in range(60):
    time.sleep(1)
    m = re.search(r'https://[a-z0-9-]+\\.trycloudflare\\.com', open('/content/cloudflared.log').read())
    if m:
        url = m.group(0); break
print('👉 H3 Toybox：', url or '（没拿到网址，看 /content/cloudflared.log）')
"""),
    code("""#@title ④ 保活：还有任务就一直跑，关掉浏览器也不会断（Colab Pro+ 后台执行）
#@markdown 排好任务后跑这格：只要还有视频在排队／生成／接回原片，或短片 Agent 还在做，这格就一直跑，
#@markdown Colab 不会因为空闲断开；Pro+ 在这格运行时关掉浏览器也会继续。全部做完、再空闲下面的分钟数后，这格自己结束。
#@markdown 想提前停：按这格左边的 ⏹。这格在跑时 ①②③ 要等它停下才能跑。
IDLE_MINUTES = 10  #@param {type:"integer"}
#@markdown **做完后断开运行时**（停止消耗计算单元）。只在作品存到云端硬盘时才会断开，否则只结束这格。
DISCONNECT_WHEN_DONE = False  #@param {type:"boolean"}
import json, time, urllib.request


def get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read())


BUSY_JOB = {'queued', 'submitting', 'running', 'joining'}
BUSY_RUN = {'queued', 'planning', 'generating'}
idle_since = fail_since = None
last = ''
while True:
    now = time.time()
    try:
        # 读 /api/jobs 也会让 Toybox 收下做完的视频：浏览器关着时就靠这里更新任务状态
        jobs = get('http://127.0.0.1:8190/api/jobs')
        runs = get('http://127.0.0.1:8190/api/agent/runs')
        q = get('http://127.0.0.1:8188/queue')
        fail_since = None
    except Exception as e:
        fail_since = fail_since or now
        if now - fail_since > 600:
            print(time.strftime('%H:%M'), '连续 10 分钟连不上 ComfyUI／H3 Toybox，保活结束。重跑 ① 重启，或跑 🔍 看记录。', e)
            break
        time.sleep(30)
        continue
    n_job = sum(j.get('status') in BUSY_JOB for j in jobs)
    n_run = sum(r.get('status') in BUSY_RUN for r in runs)
    n_q = len(q.get('queue_running', [])) + len(q.get('queue_pending', []))
    line = f'视频任务 {n_job}｜短片 Agent {n_run}｜ComfyUI 队列 {n_q}'
    if line != last:
        print(time.strftime('%H:%M'), line, flush=True)
        last = line
    if n_job or n_run or n_q:
        idle_since = None
    else:
        idle_since = idle_since or now
        if now - idle_since >= IDLE_MINUTES * 60:
            print(time.strftime('%H:%M'), f'✅ 全部做完，已空闲 {IDLE_MINUTES} 分钟，保活结束')
            break
    time.sleep(60)
if DISCONNECT_WHEN_DONE:
    data = str(globals().get('DATA', ''))
    if data.startswith('/content/drive/'):
        print('作品在云端硬盘（', data, '），断开运行时…')
        from google.colab import runtime
        runtime.unassign()
    else:
        print('⚠️ 作品不在云端硬盘（', data or '没跑过 ①', '），为了不丢东西，不自动断开')
"""),
    code("""#@title 🔍 出问题时跑这格：看 GPU、环境、注意力、安装、ComfyUI 与 H3 Toybox 的记录
import subprocess, sys


def tail(path, n=2000):
    try:
        return open(path, encoding='utf-8', errors='ignore').read()[-n:]
    except FileNotFoundError:
        return '（还没有这个文件）'


print(subprocess.run(['nvidia-smi'], capture_output=True, text=True).stdout)
print(subprocess.run(['free', '-g'], capture_output=True, text=True).stdout)

# ComfyUI 用的就是这个 Python：版本以这里为准（不是 CUDA Toolkit 的版本）
PROBE = '''
import torch, importlib.metadata as md
def v(p):
    try:
        return md.version(p)
    except Exception:
        return "没装"
cap = torch.cuda.get_device_capability(0) if torch.cuda.is_available() else (0, 0)
print(torch.__version__, torch.version.cuda, f"{cap[0]}{cap[1]}", torch.cuda.get_device_name(0) if cap[0] else "无 GPU")
print(" | ".join(f"{p} {v(p)}" for p in ("comfy-kitchen", "comfy-aimdo", "triton", "sageattention")))
'''
probe = subprocess.run([sys.executable, '-c', PROBE], capture_output=True, text=True)
print('---- 环境 ----')
if probe.returncode:
    print(probe.stderr[-1500:])
else:
    first, pkgs = probe.stdout.splitlines()[:2]
    torch_v, cuda_v, sm, gpu = first.split(' ', 3)
    print(f'PyTorch {torch_v}｜CUDA {cuda_v}｜{gpu}（sm_{sm}）')
    print(pkgs)
    major, minor = (int(x) for x in torch_v.split('+')[0].split('.')[:2])
    if (major, minor) >= (2, 14):
        print('⚠️ 社区回报 PyTorch 2.14 起配上 ComfyUI 的 Comfy Compiler，H3 可能每步慢好几倍（ComfyUI issue #16134）。'
              '看上面 nvidia-smi：功耗顶到上限、GPU-Util 100% 就是正常在算；功耗很低却很慢才可能是这个问题。')
    if sm in ('80', '86'):
        print('⚠️ 这是 Ampere 卡（A100 等）：稀疏注意力的快内核不支持它，可能走较慢的 Triton 路径，或退回完整注意力。看下面「注意力」记录。')

log = tail('/content/comfyui.log', 10**7).splitlines()
print('---- 注意力（comfyui.log 里和注意力、稀疏、编译有关的行）----')
attn_keys = ('pytorch version', 'device:', 'attention', 'kitchen', 'compiler', 'aimdo', 'sparse', 'sol-attn', 'sol_attn', 'fallback')
seen, picked = set(), []
for line in reversed(log):
    low = line.lower()
    if any(k in low for k in attn_keys) and line not in seen:
        seen.add(line)
        picked.append(line)
    if len(picked) >= 30:
        break
print('\\n'.join(reversed(picked)) or '（没有相关记录）')
sparse_lines = sum(any(k in l.lower() for k in ('sparse', 'sol-attn', 'sol_attn')) for l in log)
print(f'→ 记录里提到稀疏注意力 {sparse_lines} 次。用「稀疏（快）」跑完一条后还是 0 次，表示稀疏注意力没有真的生效。')

print('---- 安装（/content/h3_setup.log）----')
print(tail('/content/h3_setup.log', 1500))
print('---- ComfyUI（/content/comfyui.log，只列重点）----')
keys = ('error', 'Error', 'Traceback', 'out of memory', 'Prompt executed', 'IMPORT FAILED')
print('\\n'.join(l for l in log if any(k in l for k in keys))[-4000:])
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
    # 自检：每个 code cell 都要能编译
    for i, c in enumerate(cs):
        if c['cell_type'] == 'code':
            compile(c['source'], f'{fname}:cell{i}', 'exec')
    print('ok', fname, 'cells =', len(cs))
