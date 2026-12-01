# H3 Toybox

一個接在 ComfyUI 後面的 MiniMax H3 網頁前端（H3 Studio 改名重做，2026-10-30）。

啟動：`start_h3toybox.bat`（需要 ComfyUI 已在 8188 執行），開 http://127.0.0.1:8190

## 影片模式

| 模式 | H3 任務 | 條件節點 | 改寫用的指南 |
|---|---|---|---|
| 🧸 參考生成 | Ref2VA | `MiniMaxH3ReferenceToVideo`（圖 9／影片 3／聲音 3） | `guides/..._ref_en.md` |
| 🎞 頭尾格 | I2VA／FL2VA／L2VA（看放了幾張） | `MiniMaxH3ImageToVideo` | `guides/..._base_en.md` |
| ✏️ 純文字 | T2VA | `MiniMaxH3ImageToVideo`（不接圖） | `guides/..._base_en.md` |
| 🗣 數字人 | Ref2VA（一張人物照） | `MiniMaxH3ReferenceToVideo`，工作流 `DH.json` | `guides/..._ref_en.md` |

- base 任務的改寫回覆常是六段式；`normalize_base()` 會把它收回三段式，並重建第一行的對齊句（那一行是固定格式）。
- 指南來源：<https://huggingface.co/MiniMaxAI/MiniMax-H3/tree/main/docs>

## 🗣 數字人

原 `H3_Digital_Human` 筆記本的流程搬進網頁：素材盤放一張人物照（只用第一張圖片），寫台詞和語氣，選秒數（5～15）、清晰度與 seed。

- 工作流是 `DH.json`：TriPRISM TurboFusion、單一 KSampler（Euler 8 步、cfg 1）、SigmaShift 影像 12／聲音 3、BlockSparseAttention，**不掛 LoRA、不經過 SelfLift**；照片先縮到固定像素量（480P 約 0.4、720P 約 0.9、1080P 約 2.0 百萬像素），所以照片比例就是影片比例。
- 採樣器與存檔節點用 Toybox 的 id（`397`、`sv`），進度、完成、加入素材庫都和其他影片一樣；數字人的耗時不寫進 SelfLift 的 `stats.json`。
- 提示詞沒寫 `@圖片1` 時會自動補在最前面；開啟改寫時照 🧸 參考生成的方式改寫（這張照片＋你的描述）。

## 🧵 延伸影片（參考模式）

素材盤裡的影片可以勾「延伸這支影片」，這時它不是參考影片，而是要被接下去的原片：

1. ffmpeg 把原片最後 3 秒轉成 24fps、生成尺寸（`h3t_tail_*.mp4`）
2. `MiniMaxH3MotionContext`（NikoDemon80/ComfyUI-H3-Motion-Context）把尾巴 22 格釘進新片段開頭（氣鎖），接在語意橋之後、採樣器之前
3. 原片最後一格同時當成一張參考圖，告訴改寫模型「從這一格接下去」
4. 解碼後 `MiniMaxH3MotionContextTrim` 剪掉那 22 格，再用 ffmpeg 把原片接上新片段 → `outputs/<job>_full.mp4`

SelfLift 採樣器會把 `minimax_keyframes` 縮到低解析度階段，所以頭尾格與氣鎖都能直接接兩段採樣。

## 工作流改動（相對 WF.json）

- 拿掉只為預覽存在的 `ModelPreviewOverrideKJ`(329)；`MiniMaxChunkFeedForward`(401) 僅在 1080P 且單卡 VRAM < 28 GiB（如 L4）時按需啟用（480P／720P 与 A100 等大顯存卡自動旁路，零開銷）
- `VHS_VideoCombine` 換成內建 `CreateVideo` ＋ `SaveVideo`（存到 `output/H3Toybox/`）
- 需要的外掛：T8 audio（Semantic Bridge）、SelfLift、H3 Motion Context

## 進度與剩餘時間

伺服器用標準庫自己連 ComfyUI 的 websocket（不需要 websocket-client），送件時帶同一個 client_id，就收得到那個 prompt 的 executing／progress 事件。

- 階段：排隊 → 準備 → 低解析度採樣 → 高解析度採樣 → 解碼存檔 →（延伸）接回原片
- 預估：採樣時用「已跑完的步」的中位數秒數外推；高解析度步還沒開始時，用歷史的高／低步數比換算
- 每次跑完把各階段時間（依像素×幀數正規化）以移動平均寫進 `stats.json`，越用越準

## 提示詞改寫（設定頁，只走 API）

| 來源 | 說明 |
|---|---|
| 💎 Gemini（預設） | 填 API 金鑰；模型預設 `gemini-3.8-flash`，清單另有 `gemini-3.5-flash-lite`，也可以自己輸入；按「驗證」會列出這把金鑰可用的模型 |
| 🔌 OpenAI 相容端點 | 端點網址、金鑰（本機伺服器可留空）、模型；「驗證」送一個極短的 POST 確認端點活著，順便讀 `/models` |

- 兩種來源吃的是同一份訊息（`rewrite_message()`：system＝官方指南，user＝文字與圖片交錯）；base 任務的回覆一律經過 `normalize_base()`。
- 本地 9B 改寫模型已移除；舊 `config.json` 裡的 `provider: local` 讀入時自動改成 Gemini。
- 金鑰保存在伺服器的 `secrets.json`（或 `H3TOYBOX_SECRETS` 指定的位置）。表單留空會沿用原金鑰，按「清除」再儲存會刪除該欄位的金鑰。

## 🖼 生圖（設定頁「生圖 API」）

| 來源 | 呼叫方式 |
|---|---|
| 💎 Gemini（預設） | Interactions API：`POST /v1beta/interactions`（`Api-Revision: 2026-05-20`），參考圖以 inline 圖片送出，`response_format` 指定 `image_size`（1K／2K／4K）與 `aspect_ratio`；模型預設 `gemini-nano-banana-2.1` |
| 🔌 OpenAI 相容 | 沒有參考圖走 `/images/generations`，有參考圖走 `/images/edits`（multipart `image[]`）；尺寸依畫面比例選 1024×1024／1536×1024／1024×1536，伺服器不認得尺寸時改讓它自己決定 |

- 生圖不經過 ComfyUI：背景執行緒呼叫 API，PNG 存到 `outputs/`，任務記 `image_file`；「＋加入素材庫」「🎬 變成影片」都從那裡讀。
- `@圖片N` 照順序對應參考圖（最多 9 張），送出前改寫成「第 N 張圖」；沒有標記就照素材盤順序全部送出。
- 生圖的提示詞不改寫、沒有 seed；生圖沒單獨填金鑰時沿用改寫的金鑰。「驗證」只列模型，不會真的生圖（不扣費）。
- 進度以過去平均耗時（`stats.json` 的 `img_api`）估算；伺服器重啟時還在跑的生圖會標成失敗，請重新生成。

## 🤖 整片規劃模型

在設定的「短片 Agent・整片規劃」展開本地 MoE 或 Gemini，填各自的規劃模型和連線資訊。設定後，在短片 Agent 頁面用「規劃模型」下拉選單選擇本次使用的來源。逐段改寫會使用「提示詞改寫」區塊的設定。

舊版的整片規劃設定會帶入這個區塊。儲存後可獨立更改兩邊的模型、端點和金鑰。按「繼續短片」會沿用已儲存的規劃。

如果 LM Studio 模型在思考時用完輸出上限，可以開啟「LM Studio 原生 API（關閉思考）」。Toybox 會使用同一個伺服器的 `/api/v1/chat`，保留參考圖與 SSE，並要求模型關閉思考。此選項需要 LM Studio 和模型支援。OpenAI 相容端點的規劃輸出上限也可在同一區調整。

## 產品廣告導演（豎屏）

在影片模式選擇「產品廣告｜豎屏快節奏・密集鉤子・反轉」，畫幅設為 **9:16**，並開啟「提示詞改寫」。可先按「改寫預覽」檢查內容，再生成。

- 適用抖音、TikTok、小紅書等手機短片：前 1 秒鉤子、約每 1–2 秒推進資訊，按片長安排有鋪墊的反轉，保留產品演示與結尾回收。
- 在描述中提供平台、目標觀眾、產品真實賣點、台詞語言與參考素材。例如：「小紅書，10 秒，9:16，向租房族展示 @圖片1 的桌面收納盒；用抽屜卡住開場，兩次有鋪墊的反轉，中文短句，不增加參考產品沒有的功能。」
- 規則只影響提示詞，不會自動改畫幅或採樣步數；「快速模式」是另一項生成設定。未開啟改寫時，普通影片生成不套用導演規則。目前短片 Agent 按鈕也不傳送此選項。
- 自訂內容在 `directional_skills/product_ad/SKILL.md`。伺服器合併內建規則與 `config.json` 的 `skills_dir`，保留外部導演；同名時優先使用內建版本。改規則後重新按「改寫預覽」以更新已快取的提示詞；增刪選項後重新整理頁面。
- 在 Colab 更新程式後重跑 ③ 啟動伺服器即可；無須搬動 T8 的導演目錄。

## ⚡ 快速模式（預設開）

SelfLift 兩段採樣從 12 步（低 6＋高 6）降到 8 步（低 4＋高 4）。步數設定在 `config.json` 的 `steps`。

## 📁 素材庫資料夾

素材可以拖進資料夾整理；拖到「🧸 全部素材」就移出來。資料夾只有一層，存在 `library/folders.json`，素材的 `folder` 欄位指向它。刪資料夾不會刪素材，素材會回到最外層。在資料夾裡上傳，或從生成結果「加入素材庫」，都會直接放進目前的資料夾。

## 💾 資料放在哪裡

使用者做出來的東西都放在 `H3TOYBOX_DATA`（沒設就是程式資料夾本身）：`library/`（含 `folders.json`）、`outputs/`、`jobs.json`、`stats.json`、`config.json`。
API 金鑰另外存在 `H3TOYBOX_SECRETS`（預設 `DATA/secrets.json`），不寫進 `config.json`。
啟動時 `restore_inputs()` 會把素材庫裡、但 ComfyUI input 資料夾缺的檔案補回去（新的執行階段 input 是空的）。

Colab 版 ③ 預設 `SAVE_TO_DRIVE`：DATA＝「我的雲端硬碟/H3Toybox」，ComfyUI 直接寫入底下的 `output/H3Toybox/`；
`SAVE_API_KEYS` 預設不勾，金鑰只放在執行階段的暫存空間。

## 🤖 短片 Agent 續跑

規劃儲存後，失敗或中斷的短片會顯示「繼續短片」。Toybox 會讀取 `agent_runs.json` 和素材庫，沿用規劃、已完成的影片，以及送件前已儲存的改寫提示詞和 seed。若失敗發生在改寫時，可先到設定換改寫模型再按繼續。

原 ComfyUI 仍在執行時會接回排隊或生成中的工作。Colab 重新啟動後，掛載同一個資料夾就能沿用完整的影片檔。若未存成完整檔案，會重新生成該段。

## 已知

- 延伸接點後約第 2 格有一格幾乎重複（幀差 1.5，正常約 19），播放時可能有 1/24 秒的頓點，尚未查明是哪一側。

## Colab

repo 根目錄的 `H3_Toybox.ipynb`：① 安裝 → ② 下載約 41 GB（只有影片模型）→ ③ 啟動並用 Colab 內建代理開網頁。
Colab 版的 `config.json` 由 ③ 寫入（ComfyUI 網址、input 資料夾、導演 Skill 目錄；短片 Agent 預設 Gemini）。改寫、生圖、規劃的 API 金鑰在網頁 ⚙ 設定填。
