# H3 Toybox

接在 ComfyUI 後面的 MiniMax H3 網頁前端，只在 Colab 上跑：repo 根目錄的 `H3_Toybox.ipynb` 負責安裝、下載模型與啟動（見下方「Colab」）。

- `server.py`：單檔、只用標準庫＋PIL＋av 的 HTTP 伺服器，驅動 ComfyUI，也呼叫改寫、生圖、規劃的 API
- `static/`：網頁（`index.html`、`app.js`、`style.css`）
- `profiles.py`：五種生產模式（見下方「🎛 生產模式」），筆記本也 import 它來決定下載清單
- `WF.json`：一般影片工作流範本（全解析度單次採樣：SamplerCustom＋BasicScheduler simple 8 步）；`WF_classic.json`：基礎模式範本（SelfLift）；`DH.json`：🗣 數字人工作流範本（KSampler）
- `directional_skills/`：內建導演 Skill（產品廣告）；`tests/`：`python -m unittest discover -s toybox/tests`

## Colab

只要跑 **① 一鍵部署**：檢查 GPU → 掛雲端硬碟 → 安裝／更新 ComfyUI、節點組（勾了基礎才裝 SelfLift）、T8 導演 Skill 與這個 repo → 下載勾選的生產模式（已有就跳過）→ 啟動 ComfyUI（8188，只聽 127.0.0.1）與 H3 Toybox（8190）→ 用 Colab 內建代理開網頁。

- **重跑 ① 就是更新程式並重啟**：`git pull` 這個 repo 與各節點組，已裝的套件、已下載的模型會跳過。
- **②** 只重開網頁連結；**③（可選）** cloudflare 網址（沒有密碼，不要公開分享）；**🔍** 看紀錄。
- **④ 保活**：還有影片排隊／生成、或短片 Agent 在做，就一直跑（Pro+ 關掉瀏覽器也不斷），它每分鐘讀一次 `/api/jobs`，所以瀏覽器關著時做完的影片也會照常收進來；全部做完再空閒幾分鐘後結束，可選擇斷開執行階段。
- **重啟後續跑**：送件時工作流另存一份在 `DATA/pending/<id>.json`。ComfyUI 重啟會清空它的佇列；Toybox 發現某個任務 ComfyUI 既不在排隊、也不在跑、歷史裡也沒有，就把存的工作流用同一個 id 再送一次（`requeue_lost()`，延伸用的尾巴片段不見了會重做；最多 3 次）。這個版本之前排的任務沒有存工作流，就照任務記下的參數（改寫後的提示詞、seed、素材）重建。短片 Agent 的段落照舊從短片記錄「繼續短片」。
- 安裝細節寫在 `/content/h3_setup.log`，ComfyUI 與 Toybox 的輸出在 `/content/comfyui.log`、`/content/toybox.log`。
- ① 只往 `config.json` 寫這台機器的路徑（`comfy_url`、`comfy_input_dir`、`skills_dir`）；設置頁改過的內容都保留。
- 官方提示詞寫作指南由 ① 從 [MiniMaxAI/MiniMax-H3](https://huggingface.co/MiniMaxAI/MiniMax-H3/tree/main/docs) 下載到 `guides/`（沒有轉發授權，不放進 repo）。

## 影片模式

| 模式 | H3 任務 | 條件節點 | 改寫用的指南 |
|---|---|---|---|
| 🧸 參考生成 | Ref2VA | `MiniMaxH3ReferenceToVideo`（圖 9／影片 3／聲音 3） | `guides/..._ref_en.md` |
| 🎞 首尾幀 | I2VA／FL2VA／L2VA（看放了幾張） | `MiniMaxH3ImageToVideo` | `guides/..._base_en.md` |
| ✏️ 純文字 | T2VA | `MiniMaxH3ImageToVideo`（不接圖） | `guides/..._base_en.md` |
| 🗣 數字人 | Ref2VA（一張人物照） | `MiniMaxH3ReferenceToVideo`，工作流 `DH.json` | `guides/..._ref_en.md` |

- base 任務的改寫回覆常是六段式；`normalize_base()` 會把它收回三段式，並重建第一行的對齊句（那一行是固定格式）。

## 🗣 數字人

素材盤放一張人物照（只用第一張圖片），寫台詞和語氣，選秒數（5～15）、清晰度與 seed。

- 工作流是 `DH.json`：主模型照選的生產模式、單一 KSampler（Euler 8 步、cfg 1）、SigmaShift 影像 12／聲音 3、BlockSparseAttention，**不掛 LoRA**；照片先縮到固定像素量（480P 約 0.4、720P 約 0.9、1080P 約 2.0 百萬像素），所以照片比例就是影片比例。
- 採樣器與存檔節點用 Toybox 的 id（`397`、`sv`），進度、完成、加入素材庫都和其他影片一樣；耗時一樣寫進 `stats.json`。
- 提示詞沒寫 `@图片1` 時會自動補在最前面；開啟改寫時照 🧸 參考生成的方式改寫（這張照片＋你的描述），秒數同樣限制在 5～15。

## 🧵 延伸影片（參考模式）

素材盤裡的影片可以勾「延伸」，這時它不是參考影片，而是要被接下去的原片：

1. ffmpeg 把原片最後 3 秒轉成 24fps、生成尺寸（`h3t_tail_*.mp4`）
2. `MiniMaxH3MotionContext`（NikoDemon80/ComfyUI-H3-Motion-Context）把尾巴 22 格釘進新片段開頭（氣鎖），接在語意橋之後、採樣器之前
3. 原片最後一格同時當成一張參考圖，告訴改寫模型「從這一格接下去」
4. 解碼後 `MiniMaxH3MotionContextTrim` 剪掉那 22 格，再用 ffmpeg 把原片接上新片段 → `outputs/<job>_full.mp4`

## 工作流改動（相對 WF.json）

- 拿掉只為預覽存在的 `ModelPreviewOverrideKJ`(329) 等節點；`MiniMaxChunkFeedForward`(401) 僅在 1080P 且單卡 VRAM < 28 GiB（如 L4）時啟用（480P／720P 與 A100 等大顯存卡自動旁路）
- `VHS_VideoCombine` 換成內建 `CreateVideo` ＋ `SaveVideo`（存到 `output/H3Toybox/`）
- 需要的外掛：T8 audio（Semantic Bridge）、H3 Motion Context；分塊 FFN 節點由 ① 從 `tools/h3_chunk_ffn.py` 複製

## 進度與剩餘時間

伺服器用標準庫自己連 ComfyUI 的 websocket，送件時帶同一個 client_id，就收得到那個 prompt 的 executing／progress 事件。

- 階段：排隊 → 準備 → 採樣 → 解碼存檔 →（延伸）接回原片
- 預估：採樣時用「已跑完的步」的中位數秒數外推；還沒開始採樣時用 `stats.json` 裡的每步秒數
- 每次跑完把各階段時間（依像素×幀數正規化）以移動平均寫進 `stats.json`，越用越準；採樣時間**按顯卡分開存**（`gpus.<顯卡名>`），雲端硬碟同一個資料夾在 L4、A100、G4 之間換著用也不會互相拖累。舊版存在最外層的時間不知道是哪張卡量的，只在認不出顯卡時才用
- 原版（SelfLift）的低清步和高清步分開學（`low_<模式>`、`step_<模式>`），切換那一步含潛空間放大，兩邊都不算
- 完成的任務卡顯示 **⏱ 用時**：ComfyUI 實際跑的時間（不含排隊；延伸影片不含接回原片），生圖是 API 呼叫的時間

## ⚙ 设置

改寫、生圖、短片規劃三個區塊都一樣：選 **💎 Gemini** 或 **🔌 OpenAI 相容接口**，各自填接口地址、API 密钥、模型，按「🔍 验证」。

- Gemini 的接口地址留空＝官方 `https://generativelanguage.googleapis.com/v1beta`；用中轉站時填它的地址，只填網域會自動補 `/v1beta`，貼到 `…/v1beta/models/…` 這類完整端點也會截回版本根目錄（`gemini_base()`）。請求仍帶 `x-goog-api-key`，中轉站要接受這個標頭。

- 三個區塊的面板由 `app.js` 的 `buildProviderPanels()` 用同一個模板產生；「验证」都打同一個 `POST /api/test`（帶 `section`、`provider`）。
- 改寫與規劃的驗證會送一句極短的對話並列出可用模型；生圖的驗證只列模型，不會真的生圖（不扣費）。
- 金鑰存在 `secrets.json`（`H3TOYBOX_SECRETS` 指定的位置），不寫進 `config.json`。表單留空＝沿用已存的金鑰；按「清除」再保存會刪掉。生圖、規劃沒單獨填金鑰時沿用改寫的金鑰（清除過的就不沿用）。
- `config.json` 只存設置頁會改的 `rewriter`、`image`、`agent`、`loras`，加上 ① 寫的機器路徑；其他都用 `server.py` 的預設值（例如延伸影片的 `extend`）。舊版留下的其他鍵讀入時由 `migrate_config()` 丟掉。

### ✨ 提示詞改寫

- 兩種來源吃的是同一份訊息（`rewrite_message()`：system＝官方指南，user＝文字與圖片交錯）；base 任務的回覆一律經過 `normalize_base()`。
- Gemini 預設 `gemini-3.8-flash`；🖼 圖片模式不改寫，直接把描述送給生圖 API。

### 🖼 生圖

| 來源 | 呼叫方式 |
|---|---|
| 💎 Gemini（預設） | Interactions API：`POST /v1beta/interactions`（`Api-Revision: 2026-05-20`），參考圖以 inline 圖片送出，`response_format` 指定 `image_size`（1K／2K／4K）與 `aspect_ratio`；模型預設 `gemini-nano-banana-2.1` |
| 🔌 OpenAI 相容 | 沒有參考圖走 `/images/generations`，有參考圖走 `/images/edits`（multipart `image[]`）；尺寸依畫面比例選 1024×1024／1536×1024／1024×1536，伺服器不認得尺寸時改讓它自己決定 |

- 生圖不經過 ComfyUI：背景執行緒呼叫 API，PNG 存到 `outputs/`，任務記 `image_file`；「＋加入素材庫」「🎬 變成影片」都從那裡讀。
- `@图片N` 照順序對應參考圖（最多 9 張），送出前改寫成「第 N 張圖」；沒有標記就照素材盤順序全部送出。
- 進度以過去平均耗時（`stats.json` 的 `img_api`）估算；伺服器重啟時還在跑的生圖會標成失敗，請重新生成。

### 🤖 短片 Agent・整片規劃

規劃模型就是這個區塊選的 Gemini 或 OpenAI 相容接口（預設 Gemini），短片 Agent 頁面不再另外選。OpenAI 相容接口可以開 SSE 流式傳輸看規劃進度；「規劃輸出上限」兩種來源都適用。逐段改寫用的是「提示詞改寫」區塊的設置。

## 🤖 短片 Agent 續跑

規劃保存後，失敗或中斷的短片會顯示「繼續短片」。Toybox 讀取 `agent_runs.json` 和素材庫，沿用規劃、已完成的影片，以及送件前已保存的改寫提示詞和 seed。若失敗發生在改寫時，可先到設置換改寫模型再按繼續。做好的短片可以在下面用一句話修改，會重新規劃。

ComfyUI 仍在執行時會接回排隊或生成中的工作。Colab 重新啟動後，掛載同一個雲端硬碟資料夾就能沿用完整的影片檔；沒存成完整檔案的段落會重新生成。

## 產品廣告導演（豎屏）

在影片模式選擇「產品廣告｜豎屏快節奏・密集鉤子・反轉」，畫幅設為 **9:16**，並開啟「提示詞改寫」。可先按「改寫預覽」檢查內容，再生成。

- 適用抖音、TikTok、小紅書等手機短片：前 1 秒鉤子、約每 1–2 秒推進資訊，按片長安排有鋪墊的反轉，保留產品演示與結尾回收。
- 在描述中提供平台、目標觀眾、產品真實賣點、台詞語言與參考素材。例如：「小紅書，10 秒，9:16，向租房族展示 @图片1 的桌面收納盒；用抽屜卡住開場，兩次有鋪墊的反轉，中文短句，不增加參考產品沒有的功能。」
- 規則只影響提示詞，不會自動改畫幅或採樣步數。未開啟改寫時，普通影片生成不套用導演規則。目前短片 Agent 也不傳送此選項。
- 規則在 `directional_skills/product_ad/SKILL.md`。伺服器合併內建 Skill 與 `skills_dir`（T8 的導演目錄）；同名時優先使用內建版本。改規則後重跑 ① 更新，再按「改寫預覽」。

## 🎛 生產模式

模式定義都在 `profiles.py` 的 `PROFILES`：主模型、文字編碼器、影片 VAE、LoRA、稀疏注意力、語意橋、排程、步數、顯存門檻。`ORDER` 按推測的畫質從高到低排：極致畫質（dmad_pdmd BF16）、高質量（dmad_pdmd INT8）、官方底模（Hybrid DMAD-PDMD INT8）、基礎（PRISM INT8＋SelfLift）、高速（FastH3 Omni）；預設是高質量（`DEFAULT`），沒裝時才選排最前面的可用模式。停用的模式記在 `LEGACY`（`turbofusion` → `balanced`）：`PROFILES[...]`、`spec()` 與送件時的 `resolve()` 都會把舊 id 換成接替的模式，所以舊任務重新排隊、短片 Agent 續跑、還有舊筆記本副本的 ① 都照常運作。

- **可用性**：`profile_list()` 用 ① 寫進 `config.json` 的 `gpu`（名稱、compute capability、顯存、記憶體）判斷跑不跑得動，再看 `ComfyUI/models` 裡檔案在不在、需要的節點（基礎的 `SelfLiftH3Sampler`）有沒有裝。網頁拿到每個模式的 `available` 與 `reason`。
- **改圖**：`build_generate()` 照模式選範本（基礎用 `WF_classic.json`，其他用 `WF.json`），把請求的節點（參考素材、延伸的氣鎖、動作 LoRA）接好後，最後呼叫 `profiles.apply()`。它依**節點類型**改：換 UNETLoader、CLIPLoader、影片 VAELoader 的檔名；不掛 LoRA 的模式旁路文戲組，只留下動作組（`keep_loras`，動作強度「關」時動作組早已被旁路，所以等於不掛）；關稀疏注意力時旁路 BlockSparseAttention 與 ModelAttentionBackend；不用語意橋時旁路 Apply、刪掉 Config；beta57 換成 BetaSamplingScheduler（alpha 0.5、beta 0.7），simple 換成 BasicScheduler；基礎的 SelfLift 設成 8 步、低清 4 步。種子由 `profiles.set_seed()` 寫進 SamplerCustom、SelfLift 或 KSampler。
- **顯存**：低於 32 GiB（L4 是 22.5）時一律用 INT8 影片 VAE 並保留稀疏注意力，所以高質量在 L4 上也能跑；32 GiB 以上的卡才照 fxwl 用 FP16 VAE、關稀疏注意力。官方底模除了主模型，設定和高質量完全一樣（不掛 LoRA、不用語意橋），方便一對一比較；只有基礎掛文戲 LoRA；動作強度對所有模式都有效（低／中／高掛上動作組，強度乘 0.6／1.0／1.3），這些 LoRA 每種模式安裝時都會下載，沒下載就拒絕送件並提示重跑 ①。
- **注意力（網頁上每個任務可選）**：自動＝照上面的規則；「稀疏（快）」在大卡上也保留 BlockSparseAttention，實測 G4 上 1080P 15 秒全解析度模式約 30 分鐘、基礎（稀疏）約 5 分鐘，差距主要來自注意力；「完整（細）」在小卡上不能選（顯存不夠，固定稀疏）。任務記下 `attention`，換過注意力的任務每步時間另外記成 `step_<模式>+sparse`／`+dense`，不和預設混在一起。
- **只能參考生成**：高速（FastH3 Omni）是 Ref2VA 模型，純文字、首尾幀或沒有參考素材時，伺服器直接擋下並說明；網頁也把它在這些模式下變灰。短片 Agent 沒有參考圖時不能用它。
- **🗣 數字人**：`DH.json` 同樣經過 `profiles.apply(kind="dh")`，換模型、按模式關稀疏注意力；基礎用 res_multistep 6 步（原數字人筆記本的設定），其他模式 Euler 8 步。
- **紀錄**：任務記下 `profile`，任務卡顯示模式名稱，「加載參數」會選回它；短片 Agent 的 run 記下模式，每一段都沿用。每種模式各自學每步秒數（`stats.json` 的 `step_<模式>`）。
- 採樣：高質量、官方底模、極致畫質、高速都照 fxwl 與 FastH3 驗證用的 Euler＋simple、8 步。`apply()` 也支援 `schedule: "beta57"`（BetaSamplingScheduler，alpha 0.5、beta 0.7，等於 RES4LYF 的 beta57）：位移 12、8 步時 simple 的最後一步從 sigma 0.63 直接降到 0，beta57 從 0.24，低噪聲段步數較多；同作者的 PRISM_DMAD_PDMD 建議它，想比較時改 `PROFILES` 就好。

## 📁 素材庫資料夾

素材可以拖進資料夾整理；拖到「🧸 全部素材」就移出來。資料夾只有一層，存在 `library/folders.json`，素材的 `folder` 欄位指向它。刪資料夾不會刪素材，素材會回到最外層。在資料夾裡上傳，或從生成結果「加入素材庫」，都會直接放進目前的資料夾。

## 💾 資料放在哪裡

做出來的東西都放在 `H3TOYBOX_DATA`：① 勾 `SAVE_TO_DRIVE`（預設）時是「我的雲端硬碟/H3Toybox」，否則是 `/content/h3toybox_data`。
勾了卻掛不上雲端硬碟時 ① 會停下（以前會悄悄改存暫存空間，網頁看起來像第一次用）；掛上後印出找到幾個素材、幾條生成紀錄。作品不在雲端硬碟時（`ON_DRIVE` 為假），網頁右上角會出現紅色提示。
裡面有 `library/`（含 `folders.json`）、`outputs/`、`output/H3Toybox/`（ComfyUI 直接寫入）、`jobs.json`、`agent_runs.json`、`stats.json`、`config.json`。

API 金鑰：① 勾 `SAVE_API_KEYS` 時存在 `DATA/secrets.json`，預設不勾，只放在執行階段的 `/content/h3toybox_secrets.json`。
啟動時 `restore_inputs()` 會把素材庫裡、但 ComfyUI input 資料夾缺的檔案補回去（新的執行階段 input 是空的）。

## 已知

- 延伸接點後約第 2 格有一格幾乎重複（幀差 1.5，正常約 19），播放時可能有 1/24 秒的頓點，尚未查明是哪一側。
