# MiniMax H3 × ComfyUI on Google Colab：H3 Toybox

> 這是 [dseditor/minimax-h3-colab](https://github.com/dseditor/minimax-h3-colab) 的 fork：
> - 主模型改用 **TriPRISM TurboFusion int8**（見下方「模型」）。
> - 只留一本筆記本 **H3_Toybox**：原本的「數字人」筆記本變成網頁裡的 🗣 數字人模式，「基礎版」筆記本已移除。
> - **提示詞改寫、生圖、短片規劃全部走 API**（Gemini 或 OpenAI 相容端點），不再下載本地 9B 改寫模型與生圖模型。
> - 合併了 [shaoyun](https://github.com/shaoyun/minimax-h3-colab) 的 Toybox 簡體介面、UI 改版與 L4 1080P 顯存優化，
>   [chengfengguo727-cmd](https://github.com/chengfengguo727-cmd/minimax-h3-colab) 的短片 Agent 續跑、規劃模型與改寫模型分開設定，
>   以及 [geqqlong-bit](https://github.com/geqqlong-bit/minimax-h3-colab) 的豎屏產品廣告導演。

在 Google Colab 上用 L4 GPU 跑 **MiniMax H3**（影音一起生成的影片模型），不用自己的顯卡。
只要有 **Google AI Pro** 訂閱（附 Colab 運算單元）就能上手。

| 筆記本 | 用途 | 開啟 |
|---|---|---|
| **H3_Toybox** 🧸 | 網頁前端：參考生成／頭尾格／純文字／🗣 數字人／延伸影片；🖼 生圖（API）；🤖 短片 Agent；✨ 提示詞改寫（API）。ComfyUI 只在背景當引擎，約 41 GB 模型 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Huboooo/minimax-h3-colab/blob/main/H3_Toybox.ipynb) |

> 一律從上面的按鈕開啟：筆記本改版只要更新這個 repo，按鈕永遠開到最新版，不必再傳新的分享網址。

---

## 需要準備

- **Google AI Pro 訂閱**（Colab Pro 的運算單元）。L4 約每小時 1.5 個運算單元。
- 執行階段選 **L4 GPU**。A100 也能跑但很耗點數；**T4 跑不動**（int8 模型需要 compute capability 8.0 以上）。
- **API 金鑰**：提示詞改寫、生圖、短片規劃都用 API，第一次打開網頁先到 ⚙ 設定填。
  - **Gemini**（一把 Google AI Studio 金鑰就能改寫＋生圖＋規劃；生圖沒單獨填金鑰時沿用改寫的），或
  - **OpenAI 相容端點**（OpenAI、OpenRouter、LM Studio、vLLM…；生圖要支援 `/images/generations` 與 `/images/edits`）。
- （建議）**Hugging Face 唯讀權杖**：左側欄「🔑 密鑰」新增 `HF_TOKEN`，並開啟「筆記本存取權」。沒有也能下載，只是人多時可能被限速。

## 操作步驟

1. 點上方的 **Open in Colab**（也可以在 Colab 首頁按「開啟筆記本 → GitHub」，搜尋 `Huboooo/minimax-h3-colab`），再到「執行階段 → 變更執行階段類型」選 **L4 GPU**。

   ![Colab 首頁](docs/images/01_colab_home.png)
   ![從 GitHub 開啟](docs/images/02_open_from_github.png)

2. 由上往下跑三格：
   - **①** 先檢查 GPU 與驅動，不符合就直接停下、不會安裝任何東西；通過才安裝 ComfyUI、3 個節點組與 H3 Toybox。
   - **②** 下載約 41 GB 的影片模型。`USE_DRIVE_CACHE` 預設不勾（直接從 Hugging Face 最快）；撞到 HF 流量上限時才勾，改從「我的雲端硬碟/H3_models」複製。
   - **③** 背景啟動 ComfyUI 與 H3 Toybox，下方出現的連結顯示成 `localhost` 也沒關係，**直接點它**。作品預設存到「我的雲端硬碟/H3Toybox」。
3. 網頁打開後到 **⚙ 設定** 填 API 金鑰，就可以開始用了。

> ③ 需要瀏覽器登入**跟 Colab 同一個 Google 帳號**。帳號不同時改用 **③-b**（cloudflare 網址）。
> ⚠️ ③-b 的網址沒有密碼，拿到的人都能用你的 GPU，不要貼到公開的地方。

## 網頁裡能做的事

| 功能 | 說明 |
|---|---|
| 🧸 參考生成 | 圖片 9 張／影片 3 支／聲音 3 段當參考，提示詞裡用 `@圖片1` 標記 |
| 🎞 頭尾格 | 只放首格、只放尾格、或兩張都放 |
| ✏️ 純文字 | 只靠一段描述 |
| 🗣 數字人 | 一張人物照＋台詞 → 會說話的影片。用原數字人筆記本的流程：單次 Euler 8 步、不掛 LoRA、照片比例就是影片比例；5～15 秒 |
| 🧵 延伸影片 | 參考影片勾「延伸這支影片」，新片段從它的最後一格接下去，並自動接回原片 |
| 🖼 圖片 | Gemini（Nano Banana）或 OpenAI 相容生圖 API；文生圖或拿最多 9 張圖做編輯；畫好按「🎬 變成影片」當首格 |
| 🤖 短片 Agent | 一句話規劃成多段短片；中斷後可以「繼續短片」 |
| ✨ 提示詞改寫 | 用 API 把中文描述擴寫成 H3 規格的英文提示詞；導演 Skill 可選「產品廣告｜豎屏快節奏」等 |

詳細說明在 [`toybox/README.md`](toybox/README.md)。

## 模型（② 下載，約 41 GB）

| 檔案 | 來源 | 大小 |
|---|---|---|
| `Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot` | [OliviaRossi/Minimax-H3-Sulphur3-10Erosmax-SingularityV2-TriPrism-TurboFusion](https://huggingface.co/OliviaRossi/Minimax-H3-Sulphur3-10Erosmax-SingularityV2-TriPrism-TurboFusion) | 19.6 GB |
| `qwen3vl_32b_minimax_h3_nvfp4_awq` | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3) | 14.6 GB |
| `minimax_h3_video_vae_int8_convrot` | Comfy-Org/MiniMax-H3 | 2.6 GB |
| `minimax_h3_audio_vae_fp32` | Comfy-Org/MiniMax-H3 | 0.6 GB |
| `pika_h3_flex_ref2va_v1_bf16`（LoRA） | Comfy-Org/MiniMax-H3 | 1.8 GB |
| 風格／動作 LoRA、語意橋、潛空間放大器 | [dseditor/minimax-h3-studio-assets](https://huggingface.co/dseditor/minimax-h3-studio-assets)（各檔來源見該頁） | 約 1.2 GB |

主模型是 TriPRISM TurboFusion int8（Sulphur-3、10Eros-Max、Singularity V2 三方合併，LightX2V 8 步加速與寫實 LoRA 已融合），所以不再另掛 turbo_v4 加速 LoRA。照模型頁建議用 Euler 8 步、影像位移 12、聲音位移 3。各模型授權依照其來源（MiniMax H3 社群授權有地區限制）。

## 踩過的坑（筆記本裡已處理）

| 症狀 | 原因 | 處理 |
|---|---|---|
| cloudflare 網址卡在載入畫面 | 通道輸出接 PIPE 沒人讀，塞滿就停 | 輸出改寫進檔案 |
| 驅動版本太舊 | int8 ConvRot 需要 CUDA 13（驅動 580 以上） | ① 先檢查，不符就停下 |
| 生成影片存到雲端硬碟失敗 | ComfyUI 不允許存到 output 外的連結路徑 | 直接把 output 資料夾設在雲端硬碟 |

## 給維護者

筆記本由 `tools/build_notebooks.py` 產生，**不要直接改 ipynb**：

```bash
python tools/build_notebooks.py
```

- `toybox/WF.json`：一般影片（SelfLift 兩段採樣）的工作流範本
- `toybox/DH.json`：🗣 數字人的工作流範本（原數字人筆記本的單次採樣流程）
- `toybox/tests/`：`python -m unittest discover -s toybox/tests`
