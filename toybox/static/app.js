"use strict";

const $ = (s, el = document) => el.querySelector(s);
const KIND_LABEL = { image: "图片", video: "视频", audio: "音频" };
const KIND_ICON = { image: "🖼", video: "🎬", audio: "🎵" };
const MENTION_RE = /@(圖片|图片|Image|影片|视频|Video|音訊|音频|Audio)\s?(\d+)/gi;
const MENTION_KIND = { "圖片": "image", "图片": "image", image: "image", "影片": "video", "视频": "video", video: "video", "音訊": "audio", "音频": "audio", audio: "audio" };
const PLACEHOLDER = {
  ref: "描述你想要的视频，输入 @ 选择参考素材。\n例：@图片1 的少女在月夜花田举起大镰刀，转身轻声说：“今晚的月色，很适合收割。”\n要接续一支视频：把它加进参考、切成“延伸”，再写接下来发生什么。",
  frames: "描述从首帧走到尾帧之间发生什么（只放一张也可以）。\n例：她放下手里的书，起身走到窗边拉开窗帘，阳光洒进整个房间。",
  text: "用文字描述整支视频：画面、动作、对白、声音。\n例：深夜的便利店，店员一边打哈欠一边补货，门铃突然响起，一只淋湿的橘猫走了进来。",
  agent: "一句话说你想要的短片，参考图会自动分配到每一段。\n例：@图片1 的少女在月下花田遇见一只迷路的小狐狸，最后抱着它一起回家。\n做好之后，可以在下面用一句话修改（例：第二段改成下雨），只会重做受影响的段落。",
  dh: "写这个人要说的话和语气（照片就是 @图片1，不写也会自动带上）。\n例：@图片1 的女生对着镜头微笑，轻快地说：“欢迎来到我的频道，今天带你逛夜市！”\n照片的比例就是视频的比例；用的是原数字人笔记本的单次 8 步流程。",
  image: "描述你想要的画面；有参考图就用 @ 标记它们。\n例：@图片1 的女孩穿着 @图片2 的外套，站在雨夜的霓虹街口，回头看镜头。\n画好之后按“🎬 变成视频”，这张图就会直接当首帧动起来。",
};
const TASK_NAME = { Ref2VA: "参考", T2VA: "纯文字", I2VA: "首帧", FL2VA: "首尾帧", L2VA: "尾帧", T2I: "文生图", Edit: "参考生图", DH: "数字人" };
const REF_HINT = {
  ref: "在素材库按“＋参考”加入，再用 <b>@</b> 标记；视频可以切成“延伸”",
  dh: "在素材库按“＋参考”加入一张人物照（只用第一张图片）",
  image: "最多 9 张参考图，用 <b>@</b> 标记；不标记就照顺序全部使用",
  agent: "角色、场景的参考图（照顺序叫 图片1、图片2…），规划模型会决定每一段用哪几张",
};
// top tabs other than 🎬 视频 (the video tab remembers its own mode in state.videoMode)
const OTHER_TOPS = new Set(["image", "agent"]);
// modes whose reference tray takes pictures only (🗣 数字人 is a video mode, but its tray holds just the photo)
const PICTURES_ONLY = new Set(["image", "agent", "dh"]);
const usesTray = mode => mode === "ref" || PICTURES_ONLY.has(mode);
const SEGMENTS = [["#aspectSeg", "aspect"], ["#resSeg", "resolution"], ["#intensitySeg", "intensity"], ["#imgSizeSeg", "imageSize"],
                  ["#attnSeg", "attention"], ["#sampleSeg", "sampling"]];

const state = {
  library: [], folders: [], folder: null, tray: [], libKind: "all", mode: "ref", first: null, last: null,
  aspect: "auto", resolution: "720P", intensity: "off", imageSize: "2K", top: "video", videoMode: "ref",
  profile: localStorage.getItem("h3t.profile") || "",
  attention: localStorage.getItem("h3t.attention") || "auto",  // 注意力: auto / sparse / dense
  sampling: localStorage.getItem("h3t.sampling") || "auto",  // 采样: auto / two_stage / full
  config: null, rewriteSig: null, busy: false, jobs: [], seenStatus: {}, videoTab: {}, cheer: new Set(),
};
const timers = {};

// ------------------------------------------------------------ api
async function api(path, body, raw) {
  const opt = body === undefined ? {} : raw ? { method: "POST", body, headers: raw } :
    { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } };
  const r = await fetch(path, opt);
  let data;
  try { data = await r.json(); } catch { throw new Error(`服务器没有返回数据（${r.status} ${r.statusText}）`); }
  if (!r.ok || data.error) throw new Error(data.error || r.statusText);
  return data;
}

// run an async action and show its error as a toast
const safe = fn => (...args) => Promise.resolve().then(() => fn(...args)).catch(e => toast(e.message, true));

// sticky: stays up until the next toast (progress that must not vanish mid-upload)
function toast(msg, isError, sticky) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(timers.toast);
  if (!sticky) timers.toast = setTimeout(() => (t.hidden = true), isError ? 7000 : 2800);
}

const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const assetById = id => state.library.find(a => a.id === id);
const thumbStyle = a => a.thumb ? `style="background-image:url('library/${a.thumb}')"` : "";

function fmtEta(sec) {
  if (sec == null) return "";
  if (sec < 6) return "快好了！";
  const m = Math.floor(sec / 60), s = Math.round(sec % 60);
  return "还要约 " + (m ? `${m} 分 ` : "") + `${s} 秒`;
}

// how long a finished job actually took (ComfyUI or the picture API, queue wait excluded)
function fmtRun(j) {
  if (j.run_seconds == null) return "";
  const m = Math.floor(j.run_seconds / 60), s = j.run_seconds % 60;
  return `<span class="took" title="实际生成用时，不含排队">⏱ 用时 ${m ? `${m} 分 ` : ""}${s} 秒</span>`;
}

// ------------------------------------------------------------ library
async function loadLibrary() {
  [state.library, state.folders] = await Promise.all([api("api/library"), api("api/folders")]);
  if (state.folder && !state.folders.some(f => f.id === state.folder)) state.folder = null;
  state.tray = state.tray.filter(t => assetById(t.id));
  if (state.first && !assetById(state.first)) state.first = null;
  if (state.last && !assetById(state.last)) state.last = null;
  renderLibrary();
  renderTray();
  renderSlots();
}

function cardActions(a) {
  const inTray = state.tray.some(t => t.id === a.id);
  const btns = [];
  if (usesTray(state.mode) && (state.mode === "ref" || a.kind === "image"))
    btns.push(`<button class="pill small yellow" data-act="add">${inTray ? "已加入 ✓" : "＋参考"}</button>`);
  if (state.mode === "frames" && a.kind === "image") {
    btns.push(`<button class="pill small mint" data-act="first">设为首帧</button>`);
    btns.push(`<button class="pill small mint" data-act="last">设为尾帧</button>`);
  }
  btns.push(`<button class="pill small" data-act="del">删除</button>`);
  return btns.join("");
}

// Folders only exist at the top level. Assets without a folder (or whose folder was deleted) live at the top.
const folderOf = a => (a.folder && state.folders.some(f => f.id === a.folder) ? a.folder : null);

function renderCrumbs() {
  const cur = state.folders.find(f => f.id === state.folder);
  $("#crumbs").innerHTML = `<span class="crumb ${cur ? "" : "cur"}" data-crumb="root" title="把素材拖到这里可以移出文件夹">🧸 全部素材</span>` +
    (cur ? ` › <span class="crumb cur">📁 ${esc(cur.name)}</span>` : "");
}

function renderLibrary() {
  renderCrumbs();
  const items = state.library.filter(a => folderOf(a) === state.folder && (state.libKind === "all" || a.kind === state.libKind));
  const folders = state.folder ? [] : state.folders.map(f => {
    const inside = state.library.filter(a => folderOf(a) === f.id);
    const thumbs = inside.filter(a => a.thumb).slice(0, 4);
    return `<div class="folder" data-folder="${f.id}" title="打开文件夹；把素材拖到这里就会放进去">
      <span class="fcount">${inside.length}</span>
      <div class="ficon ${thumbs.length ? "" : "empty"}">${thumbs.length ? thumbs.map(a => `<i style="background-image:url('library/${a.thumb}')"></i>`).join("") : "📁"}</div>
      <div class="fname">📁 ${esc(f.name)}</div>
      <div class="card-actions"><button class="pill small yellow" data-fact="open">打开</button>
        <button class="pill small" data-fact="rename">改名</button><button class="pill small" data-fact="delete">删除</button></div></div>`;
  });
  const cards = items.map(a => {
    const inTray = usesTray(state.mode) && state.tray.some(t => t.id === a.id);
    const slot = state.mode === "frames" ? (a.id === state.first ? "首帧" : a.id === state.last ? "尾帧" : "") : "";
    const extra = a.kind === "video" ? ` · ${a.duration}s${a.has_audio ? " · 有声" : ""}` : "";
    return `<div class="card ${inTray || slot ? "in-tray" : ""}" data-id="${a.id}" draggable="true">
      <span class="kind ${a.kind}">${KIND_LABEL[a.kind]}</span>${slot ? `<span class="badge-on">${slot}</span>` : ""}
      <div class="thumb" ${thumbStyle(a)}>${a.thumb ? "" : KIND_ICON[a.kind]}</div>
      <div class="meta" title="${esc(a.name)}">${esc(a.name)}${extra}</div>
      <div class="card-actions">${cardActions(a)}</div></div>`;
  });
  $("#libGrid").innerHTML = folders.concat(cards).join("") ||
    `<div class="hint">${state.folder ? "文件夹是空的：把素材拖到上面的“🧸 全部素材”以外的文件夹，或在这里直接上传" : "素材库是空的，先上传一些素材吧"}</div>`;
}

async function moveAssets(ids, folder) {
  state.library = await api("api/library/move", { ids, folder });
  renderLibrary();
  const f = state.folders.find(x => x.id === folder);
  toast(f ? `放进“${f.name}”了 📁` : "移到全部素材了");
}

async function folderAction(body) {
  state.folders = await api("api/folders", body);
  if (body.action === "delete") state.library = await api("api/library");
  renderLibrary();
}

// Files go up in 1 MB pieces (like Colab's own uploader): one big request through Colab's port proxy can
// stall with no answer; a piece that takes too long is retried. XHR (not fetch) so the percentage moves while
// a piece is still on its way, and the message stays up for the whole upload.
const UPLOAD_PIECE = 1 << 20, PIECE_TIMEOUT = 60000, PIECE_TRIES = 3;

function sendPiece(headers, body, onBytes) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "api/upload");
    for (const [k, v] of Object.entries(headers)) xhr.setRequestHeader(k, v);
    xhr.timeout = PIECE_TIMEOUT;
    xhr.upload.onprogress = e => onBytes(e.loaded);
    xhr.onload = () => {
      let data;
      try { data = JSON.parse(xhr.responseText); } catch { data = { error: `服务器没有返回数据（${xhr.status} ${xhr.statusText}）` }; }
      if (xhr.status >= 200 && xhr.status < 300 && !data.error) return resolve(data);
      // 4xx is the server saying no (wrong type, broken order): retrying would not help
      reject(Object.assign(new Error(data.error || xhr.statusText), { fatal: xhr.status >= 400 && xhr.status < 500 }));
    };
    xhr.onerror = () => reject(new Error("网络连接中断"));
    xhr.ontimeout = () => reject(new Error("连接超时，网络太慢或 Colab 连线断了"));
    xhr.send(body);
  });
}

async function uploadPiece(headers, body, onBytes) {
  for (let attempt = 1; ; attempt++) {
    try {
      return await sendPiece(headers, body, onBytes);
    } catch (e) {
      if (e.fatal || attempt >= PIECE_TRIES) throw e;
      onBytes(0);
      await new Promise(res => setTimeout(res, 1000 * attempt));
    }
  }
}

async function uploadFile(f, label) {
  if (!f.size) throw new Error("文件是空的");
  const id = Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  const base = { "X-Filename": encodeURIComponent(f.name), "X-Folder": state.folder || "", "X-Upload-Id": id,
                 "X-Total": String(f.size), "Content-Type": "application/octet-stream" };
  const show = sent => toast(`上传中：${label} ${Math.min(99, Math.floor(sent / f.size * 100))}%`, false, true);
  show(0);
  for (let offset = 0; ; offset += UPLOAD_PIECE) {
    const piece = f.slice(offset, offset + UPLOAD_PIECE);
    const reply = await uploadPiece({ ...base, "X-Offset": String(offset) }, piece, bytes => show(offset + bytes));
    if (reply.id) return reply;  // the last piece comes back as the library item
  }
}

async function uploadFiles(files) {
  let done = 0, failed = 0;
  for (const [i, f] of files.entries()) {
    const label = files.length > 1 ? `${f.name}（${i + 1}/${files.length}）` : f.name;
    try {
      state.library.unshift(await uploadFile(f, label));
      done++;
      renderLibrary();
    } catch (e) { failed++; toast(`${f.name} 上传失败：${e.message}`, true); }
  }
  if (done && !failed) toast(done > 1 ? `上传完成 ✨（${done} 个）` : "上传完成 ✨");
  else if (done) toast(`上传完成 ${done} 个，失败 ${failed} 个`, true);
}

// ------------------------------------------------------------ tray + labels
const mentionKind = word => MENTION_KIND[word.toLowerCase()] || MENTION_KIND[word];
const validLabels = () => new Set(trayLabels().filter(t => t.label).map(t => t.label));

function trayLabels() {
  const counters = { image: 0, video: 0, audio: 0 };
  return state.tray.map(t => {
    const a = assetById(t.id);
    if (t.extend) return { ...t, asset: a, label: null };
    counters[a.kind] += 1;
    return { ...t, asset: a, label: KIND_LABEL[a.kind] + counters[a.kind] };
  });
}

function renderTray() {
  const items = trayLabels();
  $("#tray").innerHTML = items.length ? items.map((t, i) => {
    const a = t.asset;
    const opts = [];
    if (a.kind === "video") {
      if (!t.extend && a.has_audio) opts.push(`<label><input type="checkbox" data-act="vaudio" ${t.use_audio !== false ? "checked" : ""}>用视频声音</label>`);
      opts.push(`<label><input type="checkbox" data-act="extend" ${t.extend ? "checked" : ""}>🧵 延伸这支视频</label>`);
    }
    return `<div class="chip ${a.kind} ${t.extend ? "extend" : ""}" data-i="${i}">
      <div class="cthumb" ${thumbStyle(a)}>${a.thumb ? "" : KIND_ICON[a.kind]}</div>
      <div><div class="clabel">${t.extend ? "🧵 延伸来源" : "@" + t.label}</div>
        <div class="cname" title="${esc(a.name)}">${esc(a.name)}</div>
        ${opts.length ? `<div class="opts">${opts.join("")}</div>` : ""}</div>
      ${t.extend ? "" : `<button class="x" data-act="insert" title="插入标记">@</button>`}
      <button class="x" data-act="remove" title="移除">✕</button>
    </div>`;
  }).join("") : `<div class="tray-empty">还没有参考素材～从左边的素材库按“＋参考”</div>`;
  $("#extendNote").hidden = !state.tray.some(t => t.extend);
  renderHighlight();
  markStale();
}

function addToTray(id) {
  if (state.tray.some(t => t.id === id)) return;
  const kind = assetById(id).kind;
  if (PICTURES_ONLY.has(state.mode) && kind !== "image") return toast("这里只能用图片当参考", true);
  const limits = { image: 9, video: 3, audio: 3 };
  if (state.tray.filter(t => assetById(t.id).kind === kind && !t.extend).length >= limits[kind])
    return toast(`${KIND_LABEL[kind]}最多 ${limits[kind]} 个`, true);
  state.tray.push({ id, use_audio: true, extend: false });
  renderTray();
  renderLibrary();
}

// Changing which tray items are numbered (remove / mark as extension) renumbers @mentions
// so the remaining references keep pointing at the same assets.
function relabel(mutate, removedName) {
  const before = trayLabels();
  mutate();
  const after = Object.fromEntries(trayLabels().filter(t => t.label).map(t => [t.id, t.label]));
  const map = Object.fromEntries(before.filter(t => t.label).map(t => [t.label, after[t.id] || null]));
  const ta = $("#prompt");
  ta.value = ta.value.replace(MENTION_RE, (m, k, n) => {
    const key = KIND_LABEL[mentionKind(k)] + n;
    if (!(key in map)) return m;
    return map[key] ? "@" + map[key] : `“${removedName(key)}”`;
  });
  renderTray();
  renderLibrary();
}

function removeFromTray(index) {
  const removed = trayLabels()[index];
  relabel(() => state.tray.splice(index, 1), () => removed.asset.name);
}

function setExtend(index, on) {
  const target = state.tray[index];
  const name = assetById(target.id).name;
  relabel(() => {
    for (const t of state.tray) t.extend = false;
    target.extend = on;
  }, () => name + "（延伸来源）");
}

// ------------------------------------------------------------ frame slots
function renderSlots() {
  for (const slot of ["first", "last"]) {
    const el = $(`.slot[data-slot=${slot}]`);
    const a = state[slot] && assetById(state[slot]);
    el.classList.toggle("filled", !!a);
    $(".slot-body", el).innerHTML = a
      ? `<img src="library/${a.thumb}" alt=""><button class="pill small x" data-clear="${slot}">✕</button>`
      : `在素材库的图片上按“设为${slot === "first" ? "首帧" : "尾帧"}”`;
  }
  renderLibrary();
  markStale();
}

// ------------------------------------------------------------ modes
function setTop(top) {
  state.top = top;
  for (const b of $("#topTabs").children) b.classList.toggle("active", b.dataset.top === top);
  setMode(top === "video" ? state.videoMode : top);
  if (top === "agent") loadRuns();
}

const generateLabel = () => state.mode === "image" ? "🖼 生成图片" : "🎬 生成视频";

function setMode(mode) {
  state.mode = mode;
  if (!OTHER_TOPS.has(mode)) state.videoMode = mode;
  const isImage = mode === "image", isAgent = mode === "agent";
  const group = isImage ? "image" : isAgent ? "agent" : "video";
  for (const b of $("#modeTabs").children) b.classList.toggle("active", b.dataset.mode === mode);
  $("#modeTabs").hidden = group !== "video";
  for (const el of document.querySelectorAll(".opt[data-only]")) el.hidden = !el.dataset.only.split(" ").includes(group);
  for (const el of document.querySelectorAll(".opt[data-hide]")) if (el.dataset.hide.split(" ").includes(mode)) el.hidden = true;
  $("#refArea").hidden = !usesTray(mode);
  $("#refHint").innerHTML = REF_HINT[mode in REF_HINT ? mode : "ref"];
  const secs = $("#seconds");  // 🗣 数字人 clips are 5–15 s
  secs.min = mode === "dh" ? 5 : 3;
  if (+secs.value < +secs.min) { secs.value = secs.min; $("#secondsVal").textContent = secs.value; }
  $("#rewriteRow").hidden = isAgent;
  // pictures go straight to the image API: no rewrite switch, no preview, no rewritten prompt
  $("#rewriteSwitch").hidden = $("#btnRewrite").hidden = isImage;
  $("#agentRow").hidden = !isAgent;
  $("#agentPanel").hidden = !isAgent;
  $("#rewriteBox").hidden = isAgent || isImage || !$("#rewriteText").value;
  $("#framesArea").hidden = mode !== "frames";
  if (!state.busy) $("#btnGenerate").textContent = generateLabel();
  if (state.config) { checkRewriter(); syncProfile(); }
  $("#prompt").placeholder = PLACEHOLDER[mode];
  $("#extendNote").hidden = !(mode === "ref" && state.tray.some(t => t.extend));
  renderLibrary();
  renderHighlight();
  markStale();
}

// ------------------------------------------------------------ editor: highlight + @ menu
function renderHighlight() {
  const ta = $("#prompt");
  const valid = validLabels();
  let html = "";
  let last = 0;
  if (usesTray(state.mode)) {
    for (const m of ta.value.matchAll(MENTION_RE)) {
      const kind = mentionKind(m[1]);
      const ok = valid.has(KIND_LABEL[kind] + m[2]);
      html += esc(ta.value.slice(last, m.index)) + `<mark class="${ok ? "m-" + kind : "m-bad"}">${esc(m[0])}</mark>`;
      last = m.index + m[0].length;
    }
  }
  $("#editorBackdrop").innerHTML = html + esc(ta.value.slice(last)) + "\n";
  $("#editorBackdrop").scrollTop = ta.scrollTop;
}

function caretCoords(ta) {
  const mirror = document.createElement("div");
  const cs = getComputedStyle(ta);
  for (const p of ["fontFamily", "fontSize", "lineHeight", "padding", "border", "width", "whiteSpace", "wordWrap", "letterSpacing", "boxSizing"])
    mirror.style[p] = cs[p];
  Object.assign(mirror.style, { position: "absolute", visibility: "hidden", top: 0, left: 0 });
  mirror.textContent = ta.value.slice(0, ta.selectionStart);
  const marker = document.createElement("span");
  marker.textContent = "​";
  mirror.appendChild(marker);
  ta.parentElement.appendChild(mirror);
  const pos = { top: marker.offsetTop - ta.scrollTop + parseFloat(cs.lineHeight), left: marker.offsetLeft };
  mirror.remove();
  return pos;
}

const menu = { open: false, items: [], index: 0, start: 0 };

function updateMentionMenu() {
  if (!usesTray(state.mode)) return closeMenu();
  const ta = $("#prompt");
  const upto = ta.value.slice(0, ta.selectionStart);
  const m = upto.match(/@([^\s@]{0,12})$/);
  if (!m) return closeMenu();
  const q = m[1].toLowerCase();
  menu.items = trayLabels().filter(t => t.label && (!q || t.label.toLowerCase().includes(q) || t.asset.name.toLowerCase().includes(q)));
  menu.start = ta.selectionStart - m[0].length;
  menu.index = Math.min(menu.index, Math.max(0, menu.items.length - 1));
  const el = $("#mentionMenu");
  el.innerHTML = menu.items.length ? menu.items.map((t, i) => `
    <div class="mi ${i === menu.index ? "active" : ""}" data-i="${i}">
      <div class="cthumb" ${thumbStyle(t.asset)}>${t.asset.thumb ? "" : KIND_ICON[t.asset.kind]}</div>
      <div><b>@${t.label}</b><div class="hint">${esc(t.asset.name)}</div></div></div>`).join("")
    : `<div class="empty">${state.tray.length ? "没有符合的素材" : "请先从素材库“＋参考”加入素材"}</div>`;
  const pos = caretCoords(ta);
  Object.assign(el.style, { top: pos.top + "px", left: Math.min(pos.left, ta.clientWidth - 240) + "px" });
  el.hidden = false;
  menu.open = true;
}

function closeMenu() { $("#mentionMenu").hidden = true; menu.open = false; menu.index = 0; }

function insertMention(label, replaceFrom) {
  const ta = $("#prompt");
  const from = replaceFrom ?? ta.selectionStart;
  const text = `@${label} `;
  ta.value = ta.value.slice(0, from) + text + ta.value.slice(ta.selectionStart);
  ta.selectionStart = ta.selectionEnd = from + text.length;
  ta.focus();
  closeMenu();
  renderHighlight();
  markStale();
}

// ------------------------------------------------------------ rewrite + generate
function requestBody() {
  return {
    mode: state.mode, prompt: $("#prompt").value, tray: usesTray(state.mode) ? state.tray : [],
    image_size: state.imageSize,
    first_id: state.mode === "frames" ? state.first : null, last_id: state.mode === "frames" ? state.last : null,
    seconds: +$("#seconds").value, aspect: state.aspect, resolution: state.resolution, intensity: state.intensity,
    skill: $("#skill").value, seed: $("#seed").value === "" ? null : +$("#seed").value, profile: state.profile,
    attention: state.attention, sampling: state.sampling,
  };
}
// what the rewritten prompt depends on: when it changes, generating rewrites again
const signature = () => { const b = requestBody(); return JSON.stringify([b.mode, b.prompt, b.tray, b.first_id, b.last_id, b.seconds, b.skill]); };

function markStale() {
  if ($("#rewriteBox").hidden) return;
  $("#rewriteStale").hidden = state.rewriteSig === signature();
}

function setBusy(busy, label) {
  state.busy = busy;
  $("#btnGenerate").disabled = busy;
  $("#btnRewrite").disabled = busy || $("#useRewrite").disabled;
  $("#btnGenerate").textContent = busy ? label : generateLabel();
}

function validate() {
  const body = requestBody();
  if (!body.prompt.trim()) throw new Error("请先写一段描述");
  if (body.mode === "frames" && !body.first_id && !body.last_id) throw new Error("首尾帧模式至少要放一张首帧或尾帧");
  if (body.mode === "dh" && !body.tray.some(t => assetById(t.id)?.kind === "image"))
    throw new Error("数字人模式需要一张人物照：在素材库按“＋参考”加入");
  if (usesTray(body.mode)) {
    const valid = validLabels();
    for (const m of body.prompt.matchAll(MENTION_RE))
      if (!valid.has(KIND_LABEL[mentionKind(m[1])] + m[2])) throw new Error(`${m[0]} 没有对应的参考素材`);
  }
  return body;
}

function rewriteTimer(on) {
  const box = $("#rewriteProgress");
  clearInterval(timers.rewrite);
  if (!on) { box.hidden = true; return; }
  const expect = Math.max(8, state.config?.rewrite_seconds || 25);
  const t0 = Date.now();
  box.hidden = false;
  const tick = () => {
    const el = (Date.now() - t0) / 1000;
    const pct = Math.min(95, 100 * (1 - Math.exp(-el / expect * 1.6)));
    $(".bar i", box).style.width = pct + "%";
    $("span", box).textContent = `✨ 改写中… ${fmtEta(Math.max(0, expect - el))}`;
  };
  tick();
  timers.rewrite = setInterval(tick, 500);
}

async function doRewrite() {
  const body = validate();
  const sig = signature();
  setBusy(true, "改写中…");
  $("#btnRewrite").textContent = "改写中…";
  rewriteTimer(true);
  try {
    const r = await api("api/rewrite", body);
    $("#rewriteText").value = r.prompt;
    $("#rewriteMeta").textContent = `· ${TASK_NAME[r.task] || r.task} · ${r.seconds_used} 秒`;
    $("#rewriteBox").hidden = false;
    state.rewriteSig = sig;
    if (state.config) state.config.rewrite_seconds = r.seconds_used;
    markStale();
    return r.prompt;
  } finally {
    rewriteTimer(false);
    setBusy(false);
    $("#btnRewrite").textContent = "改写预览";
  }
}

async function doGenerate() {
  try {
    const body = validate();
    if ($("#useRewrite").checked) {
      body.final_prompt = state.rewriteSig === signature() && $("#rewriteText").value.trim()
        ? $("#rewriteText").value : await doRewrite();
    }
    setBusy(true, "提交中…");
    await api("api/generate", body);
    toast("丢进玩具箱了！🎁");
    await loadJobs();
  } catch (e) {
    toast(e.message, true);
  } finally {
    setBusy(false);
  }
}

// ------------------------------------------------------------ jobs
const STATUS = { queued: "排队中", running: "生成中", joining: "接回原片", done: "完成", error: "失败" };
const STAGE = {
  queued: "排队等 ComfyUI 有空…", prepare: "准备素材、加载模型", draw: "一笔一笔画出来", sample: "一步一步画出画面与声音",
  decode: "解码画面与声音、存档", join: "把新片段接回原片",
};
const INTENSITY = { off: "文戏", low: "动作·低", mid: "动作·中", high: "动作·高" };

function viewUrl(v) { return `api/view?filename=${encodeURIComponent(v.filename)}&subfolder=${encodeURIComponent(v.subfolder || "")}&type=${v.type || "output"}`; }

const cheerImg = j => state.cheer.has(j.id) ? `<img class="cheer" src="static/img/cheer.png" alt="">` : "";

function jobMedia(j) {
  if (j.mode === "image" && j.status === "done" && j.image_file) {  // pictures from the image API live in outputs/
    const src = `outputs/${encodeURIComponent(j.image_file)}`;
    return `<div class="media">${cheerImg(j)}<a href="${src}" target="_blank"><img class="result" src="${src}" alt=""></a></div>`;
  }
  if (j.status === "done" && (j.video || j.full_video)) {
    const tabs = [];
    if (j.full_video) tabs.push(["full", "完整版", `outputs/${j.full_video}`]);
    if (j.video) tabs.push(["part", j.full_video ? "只看新片段" : "视频", viewUrl(j.video)]);
    const pick = state.videoTab[j.id] || tabs[0][0];
    const cur = tabs.find(t => t[0] === pick) || tabs[0];
    return `<div class="media">${cheerImg(j)}<video controls preload="metadata" src="${cur[2]}"></video></div>` +
      (tabs.length > 1 ? `<div class="vtabs">${tabs.map(t => `<button data-tab="${t[0]}" class="${t[0] === cur[0] ? "active" : ""}">${t[1]}</button>`).join("")}</div>` : "");
  }
  if (j.status === "error") {
    return `<div class="stage err"><img src="static/img/oops.png" alt=""><div class="slabel">哎呀，这次没做出来</div></div>`;
  }
  const p = j.progress || { stage: "queued", percent: 0 };
  const color = p.stage === "sample" ? "blue" : p.stage === "decode" || p.stage === "join" ? "green" : "";
  return `<div class="stage run"><img src="static/img/mascot.png" alt="">
    <div class="slabel">${STAGE[p.stage] || "生成中"}</div>
    <div class="bar ${color}"><i style="width:${p.percent}%"></i></div>
    <div class="eta">${p.percent}% · ${fmtEta(p.eta)}${p.live === false ? "（进度监控未连接，时间是估的）" : ""}</div></div>`;
}

async function loadJobs() {
  let jobs = [];
  try { jobs = await api("api/jobs"); } catch { return schedulePoll(true); }
  for (const j of jobs) {
    const prev = state.seenStatus[j.id];
    if (prev && prev !== "done" && j.status === "done") {
      state.cheer.add(j.id);
      setTimeout(() => { state.cheer.delete(j.id); renderJobs(); }, 4000);
    }
    state.seenStatus[j.id] = j.status;
  }
  state.jobs = jobs;
  renderJobs();
  schedulePoll(jobs.some(j => ["queued", "running", "joining"].includes(j.status)));
}

function renderJobs() {
  const list = $("#jobList");
  // keep playing videos untouched: only re-render cards whose content changed
  const html = state.jobs.map(j => {
    const skill = j.skill ? (state.config?.skills.find(s => s.id === j.skill)?.title || j.skill) : "";
    return `<div class="job" data-id="${j.id}">${jobMedia(j)}<div class="jbody">
      <div class="jmeta"><span class="st ${j.status}">${STATUS[j.status]}</span>${fmtRun(j)}
        <span class="task">${TASK_NAME[j.task] || "参考"}${j.extend ? "＋延伸" : ""}</span>
        <span>${j.width ? `${j.width}×${j.height}` : `${j.aspect} ${j.resolution}`}</span>
        ${j.profile ? `<span>${esc(profileLabel(j.profile))}</span>` : ""}
        ${j.attention ? `<span>${j.attention === "sparse" ? "稀疏注意力" : "完整注意力"}</span>` : ""}
        ${j.sampling ? `<span>${j.sampling === "two_stage" ? "两段式" : "全分辨率"}</span>` : ""}
        ${j.requeued ? `<span class="took" title="ComfyUI 重启后自动重新排队">↻ 重新排队${j.requeued > 1 ? ` ×${j.requeued}` : ""}</span>` : ""}
        ${j.mode === "image" ? `<span>${(j.refs || []).length} 张参考</span>${j.model ? `<span>${esc(j.model)}</span>` : ""}` :
          `<span>${j.seconds}s</span><span>${INTENSITY[j.intensity] || j.intensity}</span>${skill ? `<span>${esc(skill)}</span>` : ""}`}
        ${j.seed != null ? `<span>seed ${j.seed}</span>` : ""}<span>${new Date(j.created * 1000).toLocaleString()}</span></div>
      <div class="jprompt" title="${esc(j.prompt)}">${esc(j.prompt)}</div>
      ${j.error ? `<div class="error">${esc(j.error)}</div>` : ""}${j.join_error ? `<div class="error">${esc(j.join_error)}</div>` : ""}
      <div class="jactions">
        <button class="pill small" data-act="reuse">加载参数</button>
        <button class="pill small" data-act="copy">复制提示词</button>
        ${j.status === "done" && j.mode === "image" ? `<button class="pill small blue" data-act="tovideo" title="把这张图当首帧，直接生成视频">🎬 变成视频</button>` : ""}
        ${j.status === "done" ? `<button class="pill small mint" data-act="tolib">＋加入素材库</button>` : ""}
        <button class="pill small" data-act="del">移除</button>
      </div></div></div>`;
  });
  const cards = [...list.children].filter(c => c.classList.contains("job"));
  const same = cards.length === html.length && cards.every((c, i) => c.dataset.id === state.jobs[i].id);
  if (!same) {
    list.innerHTML = html.join("") || `<div class="hint">还没有作品，写一段描述按下“生成视频”吧！</div>`;
    [...list.children].forEach((c, i) => { if (html[i]) c.dataset.html = html[i]; });
    return;
  }
  html.forEach((h, i) => {
    if (cards[i].dataset.html !== h) {
      const tmp = document.createElement("div");
      tmp.innerHTML = h;
      tmp.firstElementChild.dataset.html = h;
      cards[i].replaceWith(tmp.firstElementChild);
    }
  });
}

function schedulePoll(active) {
  clearTimeout(timers.jobs);
  timers.jobs = setTimeout(loadJobs, active ? 2000 : 20000);
}

function reuseJob(job) {
  if (job.mode === "image") {
    if ((state.config.image_sizes || []).includes(job.image_size)) state.imageSize = job.image_size;
    setTop("image");
  }
  else { state.videoMode = job.mode || "ref"; setTop("video"); }
  $("#prompt").value = job.prompt;
  state.tray = (job.tray || []).filter(t => assetById(t.id));
  state.first = job.first_id && assetById(job.first_id) ? job.first_id : null;
  state.last = job.last_id && assetById(job.last_id) ? job.last_id : null;
  state.aspect = job.aspect; state.resolution = job.resolution; state.intensity = job.intensity;
  $("#seconds").value = job.seconds; $("#secondsVal").textContent = job.seconds;
  $("#skill").value = job.skill || "";
  $("#seed").value = job.seed ?? "";
  if (job.profile) state.profile = job.profile;  // syncProfile falls back when it is no longer installed
  // the attention that ran: 自动 when it was the mode's own default, else the forced choice
  if (job.attention) {
    const mode = profileById(job.profile);
    state.attention = mode && (job.attention === "sparse") === mode.sparse ? "auto" : job.attention;
  }
  // the sampling that ran: 自动 when it is what 自动 picks at that resolution, else the forced choice
  if (job.sampling) state.sampling = (job.sampling === "two_stage") === (job.resolution === "1080P") ? "auto" : job.sampling;
  syncSegs();
  syncProfile();
  renderTray(); renderSlots(); renderLibrary();
  if (job.mode !== "image") {  // pictures have no rewritten prompt
    $("#rewriteText").value = job.final_prompt;
    $("#rewriteBox").hidden = false;
    state.rewriteSig = signature();
  }
  markStale();
  toast("已加载这次的参数");
}

async function addJobToLibrary(job) {
  const item = await api("api/library/from_job", { id: job.id, folder: state.folder });
  if (!assetById(item.id)) state.library.unshift(item);
  renderLibrary();
  return item;
}

// 🖼 → 🎬: the picture becomes the first frame of an I2VA clip. The rewriter sees the picture, so the
// picture's own description is enough to start from; the current video settings (seconds, intensity) apply.
// setTop("video") turns the rewrite switch back on, so the clip never goes out as raw Chinese text.
async function imageToVideo(job) {
  toast("把这张图放进素材库，当首帧…");
  const item = await addJobToLibrary(job);
  state.videoMode = "frames";
  setTop("video");
  state.first = item.id; state.last = null; state.aspect = "auto";
  syncSegs(); renderSlots();
  $("#prompt").value = "让这张图自然地动起来，延续画面里的情境：" + job.prompt.replace(MENTION_RE, "").trim();
  renderHighlight();
  await doGenerate();
}

// ------------------------------------------------------------ 🤖 短片 Agent
const RUN_STATUS = { queued: "排队中", planning: "规划中", generating: "生成中", done: "完成", error: "失败", interrupted: "已中断" };
const SEG_STATUS = { waiting: "等待", rewriting: "改写提示词", generating: "生成中", done: "完成" };

async function startAgent() {
  const prompt = $("#prompt").value.trim();
  if (!prompt) throw new Error("请写一句你想要的短片");
  const images = state.tray.filter(t => assetById(t.id)?.kind === "image").map(t => t.id);
  // the planner sees 图片1..N in tray order, so "@图片2" in the instruction already means the right picture
  await api("api/agent/start", {
    instruction: prompt, images, total: +$("#agentSeconds").value, aspect: state.aspect,
    resolution: state.resolution, intensity: state.intensity, planner: state.config.config.agent.provider,
    profile: state.profile, attention: state.attention, sampling: state.sampling,
  });
  toast("开始规划短片 🤖");
  loadRuns();
}

function runCard(r) {
  const plan = r.plan || {};
  const meta = r.plan_meta;
  const progress = r.plan_progress;
  let planning = "";
  if (r.status === "planning" && progress) {
    const now = progress.observed_at;
    planning = `<span>已等待 ${Math.max(0, Math.floor(now - progress.started_at))} 秒</span>`;
    if (progress.stream) {
      planning += progress.first_event_at
        ? `<span>首条数据 ${Math.max(0, progress.first_event_at - progress.started_at).toFixed(1)} 秒</span><span>上次收数据 ${Math.max(0, Math.floor(now - progress.last_event_at))} 秒前</span>`
        : "<span>等待首条 SSE 数据</span>";
    }
  }
  const segs = (plan.segments || []).map((s, i) => {
    const st = (r.segments || [])[i]?.status || "waiting";
    const lines = (s.dialogue || []).filter(d => d.line).map(d => `<div class="line">${esc(d.who)}：“${esc(d.line)}”</div>`).join("");
    return `<div class="aseg"><div><div class="sno">第 ${i + 1} 段</div><div>${s.seconds}s</div><span class="sst ${st}">${SEG_STATUS[st] || st}</span></div>
      <div>${esc(s.action)}${lines}<div class="hint">结尾：${esc(s.end_state)}</div></div></div>`;
  }).join("");
  const fin = r.final?.asset_file ? `library/${encodeURIComponent(r.final.asset_file)}`
    : r.final?.full_video ? `outputs/${r.final.full_video}` : r.final?.video ? viewUrl(r.final.video) : "";
  const active = ["queued", "planning", "generating"].includes(r.status);
  return `<div class="run" data-id="${r.id}">
    <h3>${esc(plan.title || r.instruction.slice(0, 30))}</h3>
    ${plan.logline ? `<div class="logline">${esc(plan.logline)}</div>` : ""}
    <div class="rmeta"><span>${RUN_STATUS[r.status] || r.status}</span><span>${r.total} 秒</span><span>${r.aspect} ${r.resolution}</span>
      <span>${r.planner === "gemini" ? "💎 Gemini" : "🔌 OpenAI 兼容接口"}</span>
      ${planning}
      ${meta && r.status !== "planning" ? `<span>规划 ${meta.seconds} 秒・${meta.rounds} 轮</span>` : ""}</div>
    ${r.error ? `<div class="error">${esc(r.error)}</div>` : ""}
    ${fin ? `<video controls preload="metadata" src="${fin}"></video>` : ""}
    ${segs}
    ${r.can_resume ? '<div class="revise"><button class="pill small blue" data-ract="resume">继续短片</button></div>' : ""}
    ${active ? `<div class="revise"><button class="pill small" data-ract="stop">停止</button></div>` :
      r.plan ? `<div class="revise"><input placeholder="想改什么？例：第二段改成下雨，她撑着伞" maxlength="200"><button class="pill small blue" data-ract="revise">✏️ 修改</button></div>` : ""}
    <div class="rlog">${(r.log || []).slice(-4).map(l => esc(l[1])).join("<br>")}</div></div>`;
}

async function loadRuns() {
  clearTimeout(timers.runs);
  if (state.top !== "agent") return;
  let runs;
  try { runs = await api("api/agent/runs"); }
  catch {
    timers.runs = setTimeout(loadRuns, 3000);
    return;
  }
  const panel = $("#agentPanel");
  const html = runs.slice(0, 5).map(runCard).join("") || `<div class="hint">还没有短片。放几张参考图、写一句话，按“🤖 开始做短片”。</div>`;
  // keep a typed revision and a playing video intact: only redraw when something changed
  const el = document.activeElement;
  const typing = panel.contains(el) && el.tagName === "INPUT" && el.value;
  const playing = [...panel.querySelectorAll("video")].some(v => !v.paused);
  if (panel.dataset.html !== html && !typing && !playing) { panel.innerHTML = html; panel.dataset.html = html; }
  const active = runs.some(r => ["queued", "planning", "generating"].includes(r.status));
  timers.runs = setTimeout(loadRuns, active ? 3000 : 15000);
}

// ------------------------------------------------------------ settings
async function loadConfig() {
  state.config = await api("api/config");
  $("#skill").innerHTML = `<option value="">不使用</option>` +
    state.config.skills.map(s => `<option value="${s.id}">${esc(s.title)}</option>`).join("");
  $("#aspectSeg").innerHTML = `<button data-v="auto" title="首尾帧跟着首帧、延伸跟着原片；生图跟着第一张参考图">自动</button>` +
    state.config.aspects.map(a => `<button data-v="${a}">${a}</button>`).join("");
  $("#imgSizeSeg").innerHTML = state.config.image_sizes.map(v => `<button data-v="${v}">${v}</button>`).join("");
  syncSegs();
  checkRewriter();
  syncProfile();
  $("#storageStatus").hidden = state.config.storage?.drive !== false;  // only warn when works are not on Drive
}

// 生产模式: what the server says is installed and fits this card; FastH3 needs a reference (no 纯文字 / 首尾帧)
const profileById = id => (state.config?.profiles || []).find(p => p.id === id);
// retired modes still named on old job cards (their jobs now run in the mode that replaced them)
const RETIRED_MODES = { turbofusion: "标准（TurboFusion INT8，已停用）", classic: "基础（PRISM＋SelfLift，已停用）" };
const profileLabel = id => profileById(id)?.label || RETIRED_MODES[id] || id;

function syncProfile() {
  const modes = state.config?.profiles || [];
  const blocked = p => !p.available ? p.reason : p.ref_only && ["frames", "text"].includes(state.mode) ? "只能用于参考生成" : "";
  $("#profileSel").innerHTML = modes.map(p => {
    const why = blocked(p);
    return `<option value="${p.id}"${why ? " disabled" : ""}>${esc(p.label)}${why ? ` · ${esc(why)}` : ""}</option>`;
  }).join("");
  const usable = id => { const p = profileById(id); return p && !blocked(p); };
  if (!usable(state.profile))
    state.profile = usable(state.config.default_profile) ? state.config.default_profile : modes.find(p => !blocked(p))?.id || "";
  $("#profileSel").value = state.profile;
  const cur = profileById(state.profile);
  $("#profileHint").textContent = cur ? cur.desc : "还没有能用的生产模式：在笔记本 ① 勾选并安装";
  // 动作强度 hangs the 动作 LoRA group (关 = no LoRA); 高速 (pruned FastH3) takes none
  const noIntensity = !!cur && cur.intensity === false;
  $("#intensitySeg").classList.toggle("disabled", noIntensity);
  $("#intensityNote").hidden = !noIntensity;
  syncAttention(cur);
  syncSampling(cur);
}

// 采样: 自动 = two stages at 1080P, one full-resolution pass below; 两段式 needs SelfLift and its upscaler
function syncSampling(cur) {
  const ok = !!cur?.two_stage;
  const two = $('#sampleSeg [data-v="two_stage"]');
  two.disabled = !ok;
  two.title = ok ? "" : cur?.two_stage_reason || "";
  if (!ok && state.sampling === "two_stage") state.sampling = "auto";
  const now = ok && (state.sampling === "two_stage" || (state.sampling === "auto" && state.resolution === "1080P"));
  $("#sampleNote").textContent = !cur ? "" : !ok ? `（${cur.two_stage_reason}）` : `（这次＝${now ? "两段式" : "全分辨率"}）`;
  syncSegs();
}

// 注意力: 自动 follows the mode's default on this card; a small card (L4) always samples block-sparse
function syncAttention(cur) {
  const locked = !!cur?.sparse_locked;
  const dense = $('#attnSeg [data-v="dense"]');
  dense.disabled = locked;
  dense.title = locked ? "这张显卡显存不够，720P／1080P 只能用稀疏注意力" : "";
  if (locked && state.attention === "dense") state.attention = "auto";
  $("#attnNote").textContent = !cur ? "" : locked ? "（这张卡固定稀疏）" : `（自动＝${cur.sparse ? "稀疏" : "完整"}）`;
  syncSegs();
}

// Rewriting runs on the API chosen in ⚙ settings. Pictures go straight to the image API, without rewriting.
function checkRewriter() {
  const rw = state.config.config.rewriter;
  const ok = state.mode !== "image" && ["gemini", "openai"].includes(rw.provider);
  const sw = $("#useRewrite");
  if (!ok) sw.checked = false;
  else if (sw.disabled) sw.checked = true;
  sw.disabled = !ok;
  $("#btnRewrite").disabled = !ok;
  sw.closest("label").title = ok ? "" : "请先到 ⚙ 设置选择 Gemini 或 OpenAI 兼容端点";
  const name = { gemini: "Gemini", openai: "OpenAI 端点" }[rw.provider] || "未设置";
  sw.closest("label").lastChild.textContent = ` ✨ 提示词改写（${name}）`;
}

function syncSegs() {
  for (const [id, key] of SEGMENTS)
    for (const b of $(id).children) b.classList.toggle("active", b.dataset.v === state[key]);
}

// model suggestions per settings section (🔍 验证 adds whatever the account really lists)
const CHAT_MODELS = { gemini: ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemma-4-26b-a4b-it"], openai: [] };
const MODEL_SUGGESTIONS = {
  rewriter: CHAT_MODELS,
  agent: CHAT_MODELS,
  image: { gemini: ["gemini-nano-banana-2.1", "gemini-3.1-flash-lite-image", "gemini-3-pro-image"],
           openai: ["gpt-image-2.5-flare", "gpt-image-2.5-sunburst"] },
};
const settingsSection = name => $(`#settings fieldset[data-section=${name}]`);

// One template for every Gemini / OpenAI panel: (address,) key, model with suggestions, then 🔍 验证 last,
// after any section-specific fields the HTML already holds.
function buildProviderPanels() {
  const row = (label, control) => `<label class="row"><span class="row-label">${label}</span><span class="row-ctl">${control}</span></label>`;
  for (const panel of document.querySelectorAll("#settings .prov-panel")) {
    const fieldset = panel.closest("fieldset"), provider = panel.dataset.panel;
    const list = `models-${fieldset.dataset.section}-${provider}`;
    const url = provider === "openai" ? "例：https://api.openai.com/v1" : "留空＝官方地址；用中转站时填它的地址";
    panel.insertAdjacentHTML("afterbegin",
      (panel.dataset.hint ? `<p class="hint">${panel.dataset.hint}</p>` : "") +
      row("接口地址", `<input data-base-url type="text" placeholder="${url}">`) +
      row("API 密钥", `<input data-api-key type="password" autocomplete="off"><button type="button" class="pill small" data-clear-key>清除</button>`) +
      row("模型", `<input data-model type="text" list="${list}" placeholder="可从列表选，也可以自己输入"><button type="button" class="pill small blue" data-verify>🔍 验证</button>`) +
      `<span class="vres" aria-live="polite"></span><datalist id="${list}"></datalist>`);
  }
}

function setDatalist(list, names) {
  list.innerHTML = [...new Set(names)].map(n => `<option value="${esc(n)}">`).join("");
}

function showProvider(fieldset, provider) {
  for (const r of fieldset.querySelectorAll(".providers input")) r.checked = r.value === provider;
  for (const el of fieldset.querySelectorAll(".prov-panel")) el.classList.toggle("on", el.dataset.panel === provider);
}

const chosenProvider = fieldset => fieldset.querySelector(".providers input:checked")?.value || "gemini";

function fillProviderPanels(fieldset, conf) {
  for (const provider of ["gemini", "openai"]) {
    const panel = $(`[data-panel="${provider}"]`, fieldset);
    const key = $("[data-api-key]", panel);
    key.value = ""; key.dataset.clear = "";
    key.placeholder = conf[provider].has_key ? "已保存（留空＝继续使用）" : "粘贴 API 密钥";
    $("[data-model]", panel).value = conf[provider].model || "";
    const url = $("[data-base-url]", panel);
    if (url) url.value = conf[provider].base_url || "";
    setDatalist($("datalist", panel), MODEL_SUGGESTIONS[fieldset.dataset.section][provider]);
    $(".vres", panel).textContent = "";
    $(".vres", panel).className = "vres";
  }
  showProvider(fieldset, conf.provider || "gemini");
}

function openSettings() {
  const { config: c, lora_nodes } = state.config;
  for (const name of ["rewriter", "image", "agent"]) fillProviderPanels(settingsSection(name), c[name]);
  $("#cfgMaxLen").value = c.rewriter.max_length;
  $("#cfgTemp").value = c.rewriter.temperature;
  $("#cfgTopP").value = c.rewriter.top_p;
  $("#cfgSide").value = c.rewriter.image_side;
  $("#cfgAgentStream").checked = c.agent.stream;
  $("#cfgAgentMaxTokens").value = c.agent.max_tokens;
  $("#cfgLoras").innerHTML = lora_nodes.map(l => `
    <div class="lora-row"><span class="lname" title="${esc(l.name)}">${esc(l.name)} <span class="hint">×${(+l.strength).toFixed(2)}</span></span>
      <select data-lora="${l.id}"><option value="off">不用</option><option value="action" ${c.loras.action.includes(l.id) ? "selected" : ""}>动作</option></select></div>`).join("");
  $("#settings").showModal();
}

function providerForm(panel) {
  const key = $("[data-api-key]", panel);
  const conf = { api_key: key.dataset.clear ? "__CLEAR__" : key.value.trim(), model: $("[data-model]", panel).value.trim() };
  const url = $("[data-base-url]", panel);
  if (url) conf.base_url = url.value.trim();
  return conf;
}

// the provider choice and both profiles of one settings section
function sectionForm(name) {
  const fieldset = settingsSection(name);
  return {
    provider: chosenProvider(fieldset),
    gemini: providerForm($('[data-panel="gemini"]', fieldset)),
    openai: providerForm($('[data-panel="openai"]', fieldset)),
  };
}

async function verifyProvider(panel) {
  const section = panel.closest("fieldset").dataset.section, provider = panel.dataset.panel;
  const out = $(".vres", panel);
  out.className = "vres"; out.textContent = "连接中…";
  try {
    const r = await api("api/test", {
      section, provider, conf: providerForm(panel), stream: section === "agent" && $("#cfgAgentStream").checked,
    });
    out.className = "vres ok";
    out.textContent = `✅ 端点可用（${(r.ms / 1000).toFixed(1)} 秒，回复“${r.reply}”）` + (r.models.length ? `，列出 ${r.models.length} 个模型` : "");
    if (r.models.length) setDatalist($("datalist", panel), MODEL_SUGGESTIONS[section][provider].concat(r.models));
  } catch (e) {
    out.className = "vres bad"; out.textContent = "❌ " + e.message;
  }
}

async function saveSettings() {
  const sel = [...document.querySelectorAll("[data-lora]")];
  await api("api/config", {
    rewriter: { ...sectionForm("rewriter"), max_length: +$("#cfgMaxLen").value, temperature: +$("#cfgTemp").value,
                top_p: +$("#cfgTopP").value, image_side: +$("#cfgSide").value },
    image: sectionForm("image"),
    agent: { ...sectionForm("agent"), stream: $("#cfgAgentStream").checked, max_tokens: $("#cfgAgentMaxTokens").valueAsNumber },
    loras: { action: sel.filter(s => s.value === "action").map(s => s.dataset.lora) },
  });
  await loadConfig();
  toast("设置已保存");
}

async function checkComfy() {
  const el = $("#comfyStatus");
  try {
    await api("api/comfy_status");
    el.textContent = "ComfyUI 已连接"; el.className = "pill status ok";
  } catch {
    el.textContent = "ComfyUI 未连接"; el.className = "pill status bad";
  }
}

// ------------------------------------------------------------ wiring
function bindLibrary() {
  $("#fileInput").addEventListener("change", e => { uploadFiles([...e.target.files]); e.target.value = ""; });
  const dz = $("#dropZone");
  const isFiles = e => [...(e.dataTransfer?.types || [])].includes("Files");
  for (const ev of ["dragenter", "dragover"]) document.addEventListener(ev, e => { e.preventDefault(); if (isFiles(e)) dz.classList.add("over"); });
  for (const ev of ["dragleave", "drop"]) document.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove("over"); });
  document.addEventListener("drop", e => isFiles(e) && e.dataTransfer.files.length && uploadFiles([...e.dataTransfer.files]));

  // folders: drag a card onto a folder (or onto 🧸 全部素材 to take it out)
  const lib = $(".library");
  lib.addEventListener("dragstart", e => {
    const card = e.target.closest?.(".card");
    if (!card) return;
    e.dataTransfer.setData("application/x-h3t-asset", card.dataset.id);
    e.dataTransfer.effectAllowed = "move";
    card.classList.add("dragging");
  });
  lib.addEventListener("dragend", e => e.target.closest?.(".card")?.classList.remove("dragging"));
  const dropTarget = e => e.target.closest?.(".folder, [data-crumb=root]");
  lib.addEventListener("dragover", e => {
    const t = dropTarget(e);
    if (t && [...e.dataTransfer.types].includes("application/x-h3t-asset")) { e.preventDefault(); t.classList.add("drop"); }
  });
  lib.addEventListener("dragleave", e => dropTarget(e)?.classList.remove("drop"));
  lib.addEventListener("drop", e => {
    const t = dropTarget(e);
    const id = e.dataTransfer.getData("application/x-h3t-asset");
    if (!t || !id) return;
    e.preventDefault();
    t.classList.remove("drop");
    safe(moveAssets)([id], t.dataset.folder || null);
  });
  $("#crumbs").addEventListener("click", e => { if (e.target.dataset.crumb === "root") { state.folder = null; renderLibrary(); } });
  $("#btnNewFolder").addEventListener("click", () => {
    const name = prompt("文件夹名称（例：第三晚短剧、角色定装）", "新文件夹");
    if (name !== null) safe(folderAction)({ action: "create", name });
  });
  $("#libTabs").addEventListener("click", e => {
    if (!e.target.dataset.kind) return;
    state.libKind = e.target.dataset.kind;
    for (const b of $("#libTabs").children) b.classList.toggle("active", b === e.target);
    renderLibrary();
  });
  $("#libGrid").addEventListener("click", safe(async e => {
    const folderEl = e.target.closest(".folder");
    if (folderEl) {
      const fid = folderEl.dataset.folder;
      const fact = e.target.dataset.fact || "open";
      const f = state.folders.find(x => x.id === fid);
      if (fact === "open") { state.folder = fid; renderLibrary(); }
      if (fact === "rename") {
        const name = prompt("新的文件夹名称", f.name);
        if (name) await folderAction({ action: "rename", id: fid, name });
      }
      if (fact === "delete" && confirm(`删除文件夹“${f.name}”？里面的素材不会被删，会移回全部素材。`))
        await folderAction({ action: "delete", id: fid });
      return;
    }
    const act = e.target.dataset.act;
    const id = e.target.closest(".card")?.dataset.id;
    if (act === "add") addToTray(id);
    if (act === "first" || act === "last") {
      const other = act === "first" ? "last" : "first";
      if (state[other] === id) state[other] = null;
      state[act] = id;
      renderSlots();
    }
    if (act === "del" && confirm("确定要从素材库删除这个素材？")) {
      await api("api/library/delete", { id });
      const i = state.tray.findIndex(t => t.id === id);
      if (i >= 0) removeFromTray(i);
      await loadLibrary();
    }
  }));
}

function bindEditor() {
  $("#topTabs").addEventListener("click", e => { const b = e.target.closest("[data-top]"); if (b) setTop(b.dataset.top); });
  $("#modeTabs").addEventListener("click", e => { const b = e.target.closest("[data-mode]"); if (b) setMode(b.dataset.mode); });
  $("#framesArea").addEventListener("click", e => {
    const slot = e.target.dataset.clear;
    if (slot) { state[slot] = null; renderSlots(); }
  });
  $("#tray").addEventListener("click", e => {
    const chip = e.target.closest(".chip");
    if (!chip || e.target.tagName === "INPUT") return;
    const i = +chip.dataset.i;
    if (e.target.dataset.act === "remove") removeFromTray(i);
    if (e.target.dataset.act === "insert") insertMention(trayLabels()[i].label);
  });
  $("#tray").addEventListener("change", e => {
    const i = +e.target.closest(".chip").dataset.i;
    if (e.target.dataset.act === "vaudio") state.tray[i].use_audio = e.target.checked;
    if (e.target.dataset.act === "extend") setExtend(i, e.target.checked);
  });

  const ta = $("#prompt");
  ta.addEventListener("input", () => { renderHighlight(); updateMentionMenu(); markStale(); });
  ta.addEventListener("scroll", () => ($("#editorBackdrop").scrollTop = ta.scrollTop));
  ta.addEventListener("click", updateMentionMenu);
  ta.addEventListener("blur", () => setTimeout(closeMenu, 150));
  ta.addEventListener("keydown", e => {
    if (!menu.open || !menu.items.length) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      menu.index = (menu.index + (e.key === "ArrowDown" ? 1 : -1) + menu.items.length) % menu.items.length;
      updateMentionMenu();
    } else if (e.key === "Enter" || e.key === "Tab") {
      e.preventDefault();
      insertMention(menu.items[menu.index].label, menu.start);
    } else if (e.key === "Escape") closeMenu();
  });
  new ResizeObserver(() => ($("#editorBackdrop").style.height = ta.offsetHeight + "px")).observe(ta);
  $("#mentionMenu").addEventListener("mousedown", e => {
    const mi = e.target.closest(".mi");
    if (mi) { e.preventDefault(); insertMention(menu.items[+mi.dataset.i].label, menu.start); }
  });

  for (const [id, key] of SEGMENTS)
    $(id).addEventListener("click", e => {
      if (!e.target.dataset.v || e.target.disabled) return;
      state[key] = e.target.dataset.v;
      if (key === "attention" || key === "sampling") localStorage.setItem(`h3t.${key}`, state[key]);
      syncSegs();
      if (key === "resolution" || key === "sampling") syncSampling(profileById(state.profile));
    });
  $("#seconds").addEventListener("input", e => { $("#secondsVal").textContent = e.target.value; markStale(); });
  $("#skill").addEventListener("change", markStale);
  $("#profileSel").addEventListener("change", e => {
    state.profile = e.target.value;
    localStorage.setItem("h3t.profile", state.profile);
    syncProfile();
  });
  $("#btnRewrite").addEventListener("click", safe(doRewrite));
  $("#btnGenerate").addEventListener("click", doGenerate);
}

function bindAgent() {
  $("#btnAgent").addEventListener("click", safe(startAgent));
  $("#agentSeconds").addEventListener("input", e => ($("#agentSecondsVal").textContent = e.target.value));
  $("#agentPanel").addEventListener("click", safe(async e => {
    const run = e.target.closest(".run")?.dataset.id;
    const act = e.target.dataset.ract;
    if (!run || !act) return;
    if (act === "resume") {
      e.target.disabled = true;
      try { await api("api/agent/resume", { id: run }); } catch (err) { e.target.disabled = false; throw err; }
      toast("正在从已存进度继续");
      loadRuns();
    }
    if (act === "revise") {
      const input = e.target.closest(".run").querySelector(".revise input");
      if (!input.value.trim()) return toast("写一句想怎么改", true);
      await api("api/agent/revise", { id: run, message: input.value.trim() });
      input.value = "";
      toast("收到，重新规划中…");
      loadRuns();
    }
    if (act === "stop") { await api("api/agent/stop", { id: run }); toast("会在这一段做完后停下"); }
  }));
}

function bindJobs() {
  $("#jobList").addEventListener("click", safe(async e => {
    const card = e.target.closest(".job");
    const job = state.jobs.find(j => j.id === card?.dataset.id);
    if (!job) return;
    if (e.target.dataset.tab) { state.videoTab[job.id] = e.target.dataset.tab; renderJobs(); return; }
    const act = e.target.dataset.act;
    if (act === "reuse") reuseJob(job);
    if (act === "copy") { await navigator.clipboard.writeText(job.final_prompt); toast("已复制"); }
    if (act === "tolib") {
      toast("加入素材库中…");
      await addJobToLibrary(job);
      toast("已加入素材库，可以拿来延伸或当参考 🧵");
    }
    if (act === "tovideo") await imageToVideo(job);
    if (act === "del") { await api("api/jobs/delete", { id: job.id }); loadJobs(); }
  }));
}

function bindSettings() {
  buildProviderPanels();
  const dialog = $("#settings");
  dialog.addEventListener("change", e => {
    if (e.target.matches(".providers input")) showProvider(e.target.closest("fieldset"), e.target.value);
  });
  dialog.addEventListener("click", e => {
    if (e.target.matches("[data-verify]")) verifyProvider(e.target.closest(".prov-panel"));
    if (e.target.matches("[data-clear-key]")) {
      const el = $("[data-api-key]", e.target.closest(".prov-panel"));
      el.value = ""; el.dataset.clear = "1"; el.placeholder = "保存后会删除已保存的密钥";
    }
  });
  for (const key of dialog.querySelectorAll("[data-api-key]")) key.addEventListener("input", () => (key.dataset.clear = ""));
  $("#openSettings").addEventListener("click", openSettings);
  $("#saveSettings").addEventListener("click", e => { e.preventDefault(); safe(async () => { await saveSettings(); dialog.close(); })(); });
}

(async function init() {
  bindLibrary();
  bindEditor();
  bindAgent();
  bindJobs();
  bindSettings();
  setMode("ref");
  try {
    await loadConfig();
    await loadLibrary();
  } catch (e) { toast(e.message, true); }
  loadJobs();
  checkComfy();
  setInterval(checkComfy, 30000);
})();
