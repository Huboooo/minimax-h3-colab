# MiniMax H3 × ComfyUI on Google Colab：H3 Toybox

> 這是 [dseditor/minimax-h3-colab](https://github.com/dseditor/minimax-h3-colab) 的 fork：
> - **多種生產模式**：極致畫質、高質量（預設）、官方底模、基礎、高速，名稱後面括號是模型組合。在 ① 勾選要安裝的，網頁上每條任務再選（見下方「生產模式」）。
> - 只留一本筆記本 **H3_Toybox**：原本的「數字人」筆記本變成網頁裡的 🗣 數字人模式，「基礎版」筆記本已移除。
> - **提示詞改寫、生圖、短片規劃全部走 API**（Gemini 或 OpenAI 相容端點），不再下載本地 9B 改寫模型與生圖模型。
> - 合併了 [shaoyun](https://github.com/shaoyun/minimax-h3-colab) 的 Toybox 簡體介面、UI 改版與 L4 1080P 顯存優化，
>   [chengfengguo727-cmd](https://github.com/chengfengguo727-cmd/minimax-h3-colab) 的短片 Agent 續跑、規劃模型與改寫模型分開設定，
>   以及 [geqqlong-bit](https://github.com/geqqlong-bit/minimax-h3-colab) 的豎屏產品廣告導演。

在 Google Colab 上用 L4 GPU 跑 **MiniMax H3**（影音一起生成的影片模型），不用自己的顯卡。
只要有 **Google AI Pro** 訂閱（附 Colab 運算單元）就能上手。

| 筆記本 | 用途 | 開啟 |
|---|---|---|
| **H3_Toybox** 🧸 | 網頁前端：參考生成／首尾幀／純文字／🗣 數字人／延伸影片；🖼 生圖（API）；🤖 短片 Agent；✨ 提示詞改寫（API）。ComfyUI 只在背景當引擎，約 38 GB 模型 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Huboooo/minimax-h3-colab/blob/main/H3_Toybox.ipynb) |

> 一律從上面的按鈕開啟：筆記本改版只要更新這個 repo，按鈕永遠開到最新版，不必再傳新的分享網址。

---

## 需要準備

- **Google AI Pro 訂閱**（Colab Pro 的運算單元）。L4 約每小時 1.5 個運算單元。
- 執行階段選 **L4 GPU**。A100 也能跑但很耗點數；**T4 跑不動**（int8 模型需要 compute capability 8.0 以上）。
- **API 金鑰**：提示詞改寫、生圖、短片規劃都用 API，第一次打開網頁先到 ⚙ 设置填。
  - **Gemini**（一把 Google AI Studio 金鑰就能改寫＋生圖＋規劃；生圖沒單獨填金鑰時沿用改寫的），或
  - **OpenAI 相容端點**（OpenAI、OpenRouter、vLLM…；生圖要支援 `/images/generations` 與 `/images/edits`）。
- （建議）**Hugging Face 唯讀權杖**：左側欄「🔑 密鑰」新增 `HF_TOKEN`，並開啟「筆記本存取權」。沒有也能下載，只是人多時可能被限速。

## 操作步驟

1. 點上方的 **Open in Colab**（也可以在 Colab 首頁按「開啟筆記本 → GitHub」，搜尋 `Huboooo/minimax-h3-colab`），再到「執行階段 → 變更執行階段類型」選 **L4 GPU**。

   ![Colab 首頁](docs/images/01_colab_home.png)
   ![從 GitHub 開啟](docs/images/02_open_from_github.png)

2. 只要跑 **① 一鍵部署**：檢查 GPU 與驅動（不符合就停下、什麼都不裝）→ 掛雲端硬碟（第一次跳出授權視窗，按同意）→ 安裝 ComfyUI、節點組與 H3 Toybox → 下載勾選的生產模式（只勾預設的標準約 41 GB）→ 背景啟動 → 出現網頁連結。連結顯示成 `localhost` 也沒關係，**直接點它**。作品預設存到「我的雲端硬碟/H3Toybox」。
   - **重跑 ① 就是更新程式並重啟**：已裝的、已下載的模型會跳過。
   - **②** 連結失效或分頁關掉時，重新打開網頁。
   - **③（可選）** 瀏覽器登入的 Google 帳號和 Colab 不同時，改用 cloudflare 網址。⚠️ 網址沒有密碼，拿到的人都能用你的 GPU，不要貼到公開的地方。
   - **④ 保活**：排了很久的任務（例如 1080P、短片 Agent）想離開時跑它：還有任務就一直跑，Colab Pro+ 關掉瀏覽器也不會斷；做完後可以自動斷開省計算單元（作品在雲端硬碟時才會斷）。
   - **🔍** 出問題時看 GPU、安裝、ComfyUI 與 H3 Toybox 的紀錄。
   - **重啟不會丟任務**：重跑 ① 或換新的執行階段後，還在排隊或生成中的影片會自動重新排隊（打開網頁或 ④ 在跑時觸發）。
3. 網頁打開後到 **⚙ 设置** 填 API 金鑰，就可以開始用了。

## 網頁裡能做的事

| 功能 | 說明 |
|---|---|
| 🧸 參考生成 | 圖片 9 張／影片 3 支／聲音 3 段當參考，提示詞裡用 `@图片1` 標記 |
| 🎞 首尾幀 | 只放首幀、只放尾幀、或兩張都放 |
| ✏️ 純文字 | 只靠一段描述 |
| 🗣 數字人 | 一張人物照＋台詞 → 會說話的影片。用原數字人筆記本的流程：單次 Euler 8 步、不掛 LoRA、照片比例就是影片比例；5～15 秒 |
| 🧵 延伸影片 | 參考影片勾「延伸」，新片段從它的最後一格接下去，並自動接回原片 |
| 🖼 圖片 | Gemini（Nano Banana）或 OpenAI 相容生圖 API；文生圖或拿最多 9 張圖做編輯；畫好按「🎬 變成影片」當首幀 |
| 🤖 短片 Agent | 一句話規劃成多段短片；中斷後可以繼續，做好後可以用一句話修改 |
| ✨ 提示詞改寫 | 用 API 把中文描述擴寫成 H3 規格的英文提示詞；導演 Skill 可選「產品廣告｜豎屏快節奏」等 |

詳細說明在 [`toybox/README.md`](toybox/README.md)。

## 生產模式

在 ① 勾選要安裝哪些模式（只下載勾選的），網頁「生產模式」再為每條任務選用哪一個。沒安裝、或這張顯卡跑不動的模式在網頁上會變灰並寫出原因。

| 模式（按推測的畫質從高到低） | 模型組合 | 顯卡 | 單獨安裝約 |
|---|---|---|---|
| 極致畫質（dmad_pdmd BF16） | TriPRISM dmad_pdmd BF16＋BF16 文字編碼器＋FP16 VAE | 75 GiB 以上（A100 80GB、G4） | 98 GB |
| 高質量（dmad_pdmd INT8，預設） | [TriPRISM dmad_pdmd](https://huggingface.co/OliviaRossi/Minimax-H3-Sulphur3-10Erosmax-SingularityV2-TriPrism) INT8，預設不掛 LoRA（動作強度可掛動作組）；全解析度 8 步 Euler＋simple | L4 起（32 GiB 以上的卡改用 FP16 VAE、關稀疏注意力） | 40 GB（大卡 45 GB） |
| 官方底模（Hybrid DMAD-PDMD INT8） | [Hybrid-DMAD-PDMD](https://huggingface.co/OliviaRossi/Minimax-H3-Hybrid-DMAD-PDMD) INT8：官方 MiniMax H3 首尾幀版（前段）＋參考版（後段）分層混合，不摻社區模型，同樣內建 DMAD＋PDMD；預設不掛 LoRA（動作強度可掛動作組）；全解析度 8 步 Euler＋simple | L4 起（32 GiB 以上的卡改用 FP16 VAE、關稀疏注意力） | 39 GB（大卡 44 GB） |
| 基礎（PRISM INT8＋SelfLift） | [dseditor](https://github.com/dseditor/minimax-h3-colab) 原版的組合：[PRISM](https://huggingface.co/OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM) INT8＋pika flex＋turbo_v4，SelfLift 低清 4 步＋高清 4 步 | L4 起 | 44 GB |
| 高速（FastH3 Omni） | [FastH3 Omni](https://huggingface.co/FastVideo/FastH3-Omni-Comfy)（G4 用 NVFP4，其他卡用 INT8），**只能用於參考生成** | 38 GiB 以上 | 35 GB（G4）／44 GB |

- 畫質排序是依模型精度與採樣設定推測，還沒有實測對比；最值得比的是高質量和官方底模（產品、物件的還原度可能不同）。原本的「標準（TurboFusion INT8）」已停用：和高質量同一個合併底模、同樣速度，只差內建的加速蒸餾（LightX2V 對 DMAD＋PDMD），實際比較時高質量較好；舊任務、短片記錄和舊筆記本副本裡的「標準」會自動改用高質量。
- 高質量、極致畫質、高速三種來自 [fxwl/quality-colab](https://github.com/fxwl/minimax-h3-colab/tree/quality-colab)，有幾處不同：
  - 採樣和 fxwl 一樣用 Euler＋simple、8 步；官方底模也跟著用，和高質量保持只差主模型。（同作者的 PRISM_DMAD_PDMD 建議 Beta57，要換回來只要改 `profiles.py` 裡的 `schedule`。）
  - 高速在非 Blackwell 卡用 INT8 版，不用 FP8：FP8 在 A100 上是模擬運算，在 L4 上又放不下。
  - FastH3 Omni 是參考生成（Ref2VA）模型，至少要一張圖片或一段影片，純文字、首尾幀會被擋下。
  - 高質量在 L4 上保留 INT8 VAE 和稀疏注意力，才放得進 22.5 GiB 顯存。
- 官方底模和高質量除了主模型，其他設定完全一樣（預設不掛 LoRA、不用語意橋、同樣的 VAE 與稀疏注意力規則），兩者可以一對一比較。動作強度對高速以外的模式都有效。
- 高質量、官方底模的加速蒸餾已經內建，不再另掛 turbo、pika flex；基礎保留原本的疊法以便對照。
- 幾種模式共用的文字編碼器（`qwen3vl_32b_minimax_h3_nvfp4_awq`，極致畫質用 bf16）、VAE 只下載一次；檔案清單在 `toybox/profiles.py`，筆記本與網頁用的是同一份。
- 影像位移 12、聲音位移 3。各模型授權依照其來源（MiniMax H3 社群授權有地區限制）。

## 踩過的坑（筆記本裡已處理）

| 症狀 | 原因 | 處理 |
|---|---|---|
| cloudflare 網址卡在載入畫面 | 通道輸出接 PIPE 沒人讀，塞滿就停 | 輸出改寫進檔案 |
| 驅動版本太舊 | int8 ConvRot 需要 CUDA 13（驅動 580 以上） | ① 先檢查，不符就停下 |
| 生成影片存到雲端硬碟失敗 | ComfyUI 不允許存到 output 外的連結路徑 | 直接把 output 資料夾設在雲端硬碟 |
| 網頁打開是空的，以前的作品不見了 | 雲端硬碟沒掛上，① 悄悄改存暫存空間；或授權了另一個 Google 帳號 | ① 掛不上就停下，並印出找到幾個素材與紀錄；網頁右上角提示作品是否在雲端硬碟 |

## 給維護者

筆記本由 `tools/build_notebooks.py` 產生，**不要直接改 ipynb**：

```bash
python tools/build_notebooks.py
```

- `toybox/profiles.py`：五種生產模式的模型、下載清單與改圖規則（伺服器和筆記本共用）
- `toybox/WF.json`：一般影片（全解析度單次採樣，Euler＋simple 8 步）的工作流範本；`toybox/WF_classic.json`：基礎（SelfLift）範本
- `toybox/DH.json`：🗣 數字人的工作流範本（原數字人筆記本的單次採樣流程）
- `toybox/tests/`：`python -m unittest discover -s toybox/tests`
