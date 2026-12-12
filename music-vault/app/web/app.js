/* ==========================================================================
   乐库 MusicVault V2.0 — 前端逻辑
   1 状态   2 工具   3 接口   4 主题   5 侧栏   6 视图渲染
   7 播放   8 队列   9 歌词   10 正在播放  11 频谱  12 菜单  13 弹窗  14 启动
   ========================================================================== */

const $ = (s) => document.querySelector(s);
const audio = $("#audio");

/* ---------------- 1. 状态 ---------------- */
const S = {
  tracks: [],
  map: new Map(),
  skipped: {},
  skipDismissed: false,
  user: { favorites: [], playlists: [], history: [], counts: {} },
  cfg: { dirs: [], volume: 0.75, last_id: null, last_pos: 0, mode: "list", sort: "artist", theme: "dark", show_queue: false },
  view: "songs",
  prevView: null,
  collection: null,
  q: "",
  sort: "artist",
  ctx: [],
  ci: -1,
  cur: null,
  queue: [],
  lyrics: { lines: [], source: null, static: false },
  lyricIdx: -1,
  mini: false,
  npOpen: false,
  queueOpen: false,
  dragging: false,
  lastCfgSave: 0,
  spectrum: { ctx: null, an: null, data: null, raf: 0, failed: false },
};

/* ---------------- 2. 工具 ---------------- */
function fmtTime(s) {
  if (!isFinite(s) || s <= 0) return "0:00";
  s = Math.floor(s);
  const m = Math.floor(s / 60);
  return m + ":" + String(s % 60).padStart(2, "0");
}

function fmtTimeLong(s) {
  const h = Math.floor(s / 3600);
  const m = Math.round((s % 3600) / 60);
  return h > 0 ? h + " 小时 " + m + " 分" : m + " 分钟";
}

function fmtSize(bytes) {
  if (!bytes) return "0 MB";
  const mb = bytes / 1024 / 1024;
  return mb > 1024 ? (mb / 1024).toFixed(1) + " GB" : mb.toFixed(0) + " MB";
}

let toastTimer = null;
function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 2100);
}

function coverUrl(t) {
  return t && t.cover ? "/cover/" + t.cover : "";
}

/* SVG 元素不是 HTMLElement，没有 hidden 属性反射：
   直接写 node.hidden = true 只会挂一个无效的自定义属性，
   页面不会有任何变化。统一改用显式增删 hidden 特性 + class 控制。 */
function setShown(node, on) {
  if (!node) return;
  if (on) node.removeAttribute("hidden");
  else node.setAttribute("hidden", "");
}

function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function svgIcon(paths, size) {
  return '<svg viewBox="0 0 24 24" width="' + (size || 15) + '" height="' + (size || 15) +
    '" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + paths + "</svg>";
}

const ICON_PLAY = '<svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor"><path d="M8.4 5.4v13.2L19.2 12z"/></svg>';
const ICON_HEART = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M12 20s-7.2-4.4-7.2-9.1A4.1 4.1 0 0 1 12 8.3a4.1 4.1 0 0 1 7.2 2.6C19.2 15.6 12 20 12 20z"/></svg>';
const ICON_MORE = '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor"><circle cx="6" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="18" cy="12" r="1.6"/></svg>';
const ICON_NOTE = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.3"><path d="M9 17.5V6.2l10-2v11"/><circle cx="6.6" cy="17.6" r="2.1"/><circle cx="16.6" cy="15.4" r="2.1"/></svg>';
const ICON_FOLDER = svgIcon('<path d="M3.5 7.2a2 2 0 0 1 2-2h3.8l1.9 2.4h7.3a2 2 0 0 1 2 2v7.2a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2z"/>', 17);

/* ---------------- 3. 接口 ---------------- */
async function api(path, body) {
  const opt = body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : {};
  const r = await fetch(path, opt);
  return r.json();
}

function saveCfg(patch, now) {
  Object.assign(S.cfg, patch);
  if (now) {
    api("/api/config", S.cfg);
    return;
  }
  clearTimeout(S._cfgTimer);
  S._cfgTimer = setTimeout(() => api("/api/config", S.cfg), 500);
}

/* ---------------- 4. 主题 ---------------- */
function applyTheme(theme) {
  S.theme = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = S.theme;
  saveCfg({ theme: S.theme });
  api("/api/theme", { theme: S.theme });
}

function toggleTheme() {
  applyTheme(S.theme === "dark" ? "light" : "dark");
  toast(S.theme === "dark" ? "已切换到深色主题" : "已切换到浅色主题");
}

/* ---------------- 5. 侧栏 ---------------- */
function isFav(id) {
  return S.user.favorites.includes(id);
}

function renderSidebar() {
  const albums = new Set(),
    artists = new Set(),
    folders = new Set();
  S.tracks.forEach((t) => {
    albums.add(t.album + "|" + t.albumartist);
    artists.add(t.artist);
    folders.add(t.folder);
  });
  $("#cSongs").textContent = S.tracks.length;
  $("#cAlbums").textContent = albums.size;
  $("#cArtists").textContent = artists.size;
  $("#cFolders").textContent = folders.size;
  $("#cFav").textContent = S.user.favorites.length;
  $("#cRecent").textContent = S.user.history.length;

  const at = S.tracks.length ? new Date(S.scannedAt * 1000) : null;
  $("#libHint").textContent = at
    ? "上次扫描 " + at.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })
    : "尚未扫描";

  renderPlaylistNav();
  renderDirList();
  updateNav();
}

function renderPlaylistNav() {
  const box = $("#playlistNav");
  box.innerHTML = "";
  const lists = S.user.playlists || [];
  if (!lists.length) {
    box.appendChild(el("div", "pl-empty", "还没有歌单，点右上角 ＋"));
    return;
  }
  lists.forEach((pl) => {
    const item = el("div", "pl-item");
    item.dataset.pid = pl.id;
    item.innerHTML = svgIcon('<path d="M4 6h10M4 11h10M4 16h6"/><path d="M17 10.5v6"/><circle cx="15.4" cy="16.6" r="1.6"/>', 14);
    const span = el("span", null, pl.name);
    const em = el("em", null, String((pl.trackIds || []).length));
    item.append(span, em);
    item.onclick = () => openPlaylist(pl.id);
    item.oncontextmenu = (e) => {
      e.preventDefault();
      showPlaylistMenu(e.clientX, e.clientY, pl);
    };
    if (S.collection && S.collection.type === "playlist" && S.collection.id === pl.id) {
      item.classList.add("is-active");
    }
    box.appendChild(item);
  });
}

function showPlaylistMenu(x, y, pl) {
  const box = $("#ctx");
  box.innerHTML = "";
  box.appendChild(el("div", "ctx-label", pl.name));

  const rn = el("div", "ctx-item", "重命名歌单");
  rn.onclick = async () => {
    hideCtx();
    const name = await askText("重命名歌单", "输入新的名字", pl.name);
    if (!name) return;
    const r = await api("/api/playlist", { action: "rename", id: pl.id, name });
    if (r && r.ok) {
      S.user.playlists = r.playlists;
      if (S.collection && S.collection.id === pl.id) {
        S.collection.name = name;
        render();
      }
      renderSidebar();
      toast("已重命名");
    }
  };

  const del = el("div", "ctx-item", "删除歌单");
  del.onclick = async () => {
    hideCtx();
    const yes = await confirmBox("删除歌单", "「" + pl.name + "」会被删除，里面的歌曲文件不受影响。");
    if (!yes) return;
    const r = await api("/api/playlist", { action: "delete", id: pl.id });
    if (r && r.ok) {
      S.user.playlists = r.playlists;
      if (S.collection && S.collection.id === pl.id) {
        S.collection = null;
        S.view = "songs";
      }
      renderSidebar();
      render();
      toast("歌单已删除");
    }
  };

  box.append(rn, del);
  placeMenu(box, x, y);
}

function renderDirList() {
  const box = $("#dirList");
  box.innerHTML = "";
  (S.cfg.dirs || []).forEach((d) => {
    const row = el("div", "dir");
    row.title = d;
    row.appendChild(el("span", "dot"));
    const parts = d.split(/[\\/]/).filter(Boolean);
    row.appendChild(el("span", "p", parts[parts.length - 1] || d));
    const rm = el("button", "rm");
    rm.title = "从音乐库移除（不会删除文件）";
    rm.innerHTML = svgIcon('<path d="M6 6l12 12M18 6L6 18"/>', 10);
    rm.onclick = (e) => {
      e.stopPropagation();
      removeDir(d);
    };
    row.appendChild(rm);
    box.appendChild(row);
  });
  if (!(S.cfg.dirs || []).length) {
    box.appendChild(el("div", "pl-empty", "还没有添加文件夹"));
  }
}

function updateNav() {
  const map = { album: "albums", artist: "artists", folder: "folders", playlist: "playlists" };
  const v = S.collection ? map[S.collection.type] || S.collection.type : S.view;
  document.querySelectorAll(".nav").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.view === v);
  });
  document.querySelectorAll(".pl-item").forEach((b) => {
    const on = S.collection && S.collection.type === "playlist" && b.dataset.pid === S.collection.id;
    b.classList.toggle("is-active", !!on);
  });
}

/* ---------------- 6. 视图数据 ---------------- */
function albumKey(t) {
  if (!t.album || t.album === "未分类专辑") return "未分类专辑";
  return t.album + "|" + t.albumartist;
}

function baseTracks() {
  if (S.collection) {
    if (S.collection.type === "playlist") {
      return (S.collection.trackIds || []).map((id) => S.map.get(id)).filter(Boolean);
    }
    return S.collection.tracks || [];
  }
  if (S.view === "favorites") return S.user.favorites.map((id) => S.map.get(id)).filter(Boolean);
  if (S.view === "recent") return S.user.history.map((h) => S.map.get(h.id)).filter(Boolean);
  return S.tracks;
}

function searchMatch(t, q) {
  if (!q) return true;
  const hay = (t.title + " " + t.artist + " " + t.album + " " + t.folder + " " + t.name).toLowerCase();
  return q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
}

function sortList(arr) {
  if (S.view === "recent" && !S.collection) return arr; // 最近播放按时间
  const s = S.sort;
  const cmp = (k) => (a, b) => String(a[k] || "").localeCompare(String(b[k] || ""), "zh");
  if (s === "title") arr.sort(cmp("title"));
  else if (s === "album") arr.sort((a, b) => cmp("album")(a, b) || (a.track || 999) - (b.track || 999));
  else if (s === "duration") arr.sort((a, b) => b.duration - a.duration);
  else if (s === "recent") arr.sort((a, b) => b.mtime - a.mtime);
  else arr.sort((a, b) => cmp("artist")(a, b) || cmp("album")(a, b) || (a.track || 999) - (b.track || 999));
  return arr;
}

function visibleTracks() {
  return sortList(baseTracks().filter((t) => searchMatch(t, S.q.trim())));
}

function groupBy(list, keyFn) {
  const m = new Map();
  list.forEach((t) => {
    const k = keyFn(t);
    if (!m.has(k)) m.set(k, []);
    m.get(k).push(t);
  });
  return [...m.entries()].map(([key, tracks]) => ({ key, tracks }));
}

/* ---------------- 6.1 渲染入口 ---------------- */
function render() {
  const list = visibleTracks();
  const listBox = $("#list");
  const emptyBox = $("#empty");
  const titles = {
    songs: "全部歌曲",
    albums: "专辑",
    artists: "歌手",
    folders: "文件夹",
    favorites: "我喜欢的音乐",
    recent: "最近播放",
  };

  if (S.collection) {
    $("#vTitle").textContent = S.collection.name || "未命名";
    $("#vSub").textContent =
      list.length + " 首" + (S.collection.type === "playlist" ? " · 歌单" : "");
  } else {
    $("#vTitle").textContent = titles[S.view] || "全部歌曲";
    $("#vSub").textContent = list.length + " 首" + (S.q ? " · 搜索「" + S.q + "」" : "");
  }
  $("#btnBack").hidden = !S.collection;
  updateNav();

  if (!(S.cfg.dirs || []).length) return renderOnboard();

  if (!list.length) return renderEmptyState();

  listBox.hidden = false;
  emptyBox.hidden = true;

  if (S.view === "albums" && !S.collection) renderAlbums(list);
  else if ((S.view === "artists" || S.view === "folders") && !S.collection) renderGroups(list, S.view);
  else renderTable(list);
}

function renderOnboard() {
  $("#list").hidden = true;
  const box = $("#empty");
  box.hidden = false;
  box.innerHTML = "";
  const card = el("div", "empty-card");
  card.innerHTML =
    '<div class="big">' + svgIcon('<path d="M3.5 7.2a2 2 0 0 1 2-2h3.8l1.9 2.4h7.3a2 2 0 0 1 2 2v7.2a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2z"/>', 28) + "</div>" +
    "<h2>先告诉乐库：音乐放在哪</h2>" +
    "<p>选一个存放音乐的文件夹，乐库会自动把里面（含子文件夹）的 mp3、flac、m4a、wav 找出来，<br>并读取歌名、歌手、专辑和封面。</p>";
  const btn = el("button", "primary-btn", "选择音乐文件夹");
  btn.onclick = addDir;
  card.appendChild(btn);
  box.appendChild(card);
}

function renderEmptyState() {
  $("#list").hidden = true;
  const box = $("#empty");
  box.hidden = false;
  box.innerHTML = "";

  const scanning = !$("#scanBar").hidden;
  let title = "这里还没有歌曲";
  let desc = "换一个文件夹试试，或者点左侧「重新扫描」。";
  let action = null;
  // 图标跟着状态走：搜不到用放大镜、喜欢用心、最近用时钟、歌单用列表，其余用音符
  let icon = '<path d="M9 17.5V6.2l10-2v11"/><circle cx="6.6" cy="17.6" r="2.4"/><circle cx="16.6" cy="15.4" r="2.4"/>';

  if (S.q) {
    title = "没有找到匹配的歌曲";
    desc = "换个关键词试试，或者清空搜索框。";
    action = { text: "清空搜索", fn: clearSearch };
    icon = '<circle cx="11" cy="11" r="6.4"/><path d="M15.8 15.8L20 20"/>';
  } else if (S.view === "favorites") {
    title = "还没有喜欢的歌";
    desc = "在播放条右侧点小心心，或者右键歌曲选择「喜欢」，就会收进这里。";
    icon = '<path d="M12 20s-7.2-4.4-7.2-9.1A4.1 4.1 0 0 1 12 8.3a4.1 4.1 0 0 1 7.2 2.6C19.2 15.6 12 20 12 20z"/>';
  } else if (S.view === "recent") {
    title = "还没有播放记录";
    desc = "随便播几首歌，这里会自动记住最近听过的内容。";
    icon = '<circle cx="12" cy="12" r="8.2"/><path d="M12 7.6V12l3 1.8"/>';
  } else if (S.collection && S.collection.type === "playlist") {
    title = "这个歌单还是空的";
    desc = "右键歌曲 →「添加到歌单」，就能把歌放进来。";
    icon = '<path d="M4 7h11M4 12h11M4 17h7"/><path d="M18 10v7"/><circle cx="16.2" cy="17.4" r="1.8"/>';
  } else if (scanning) {
    title = "正在检索音乐库…";
    desc = "文件较多时需要一点时间，请稍候。";
  } else if (skipTotal() > 0) {
    // 目录里有文件、但全是加密格式：这才是「扫不出歌」的常见原因
    title = "没有可播放的音频";
    desc = "扫描到 " + skipTotal() + " 个客户端加密格式文件，标准播放器无法解码。" +
           "请在酷狗 / QQ 音乐等客户端里导出或转成 mp3、flac，再点左侧「重新扫描」。";
    icon = '<path d="M12 8.4v4.6"/><circle cx="12" cy="16.4" r="0.9" fill="currentColor" stroke="none"/>' +
           '<path d="M10.3 3.9L2.6 17.2A2 2 0 004.3 20.2h15.4a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z"/>';
  }

  const card = el("div", "empty-card");
  card.innerHTML =
    '<div class="big">' + svgIcon(icon, 26) + "</div>" +
    "<h2>" + title + "</h2><p>" + desc + "</p>";
  if (action) {
    const b = el("button", "primary-btn", action.text);
    b.onclick = action.fn;
    card.appendChild(b);
  }
  box.appendChild(card);
}

/* ---------------- 6.2 表格 ---------------- */
let renderToken = 0;

function renderTable(list) {
  const box = $("#list");
  const token = ++renderToken;
  box.hidden = false;
  $("#empty").hidden = true;
  box.innerHTML = "";

  const head = el("div", "thead");
  head.innerHTML =
    '<div style="text-align:right">#</div><div></div><div>歌曲</div>' +
    '<div class="col-album">专辑</div><div style="text-align:right">时长</div><div></div>';
  box.appendChild(head);

  let i = 0;
  const CHUNK = 120;
  const sentinel = el("div");
  let io = null;

  function more() {
    if (token !== renderToken) return;
    const frag = document.createDocumentFragment();
    const end = Math.min(i + CHUNK, list.length);
    for (; i < end; i++) frag.appendChild(rowNode(list[i], i, list));
    box.insertBefore(frag, sentinel);
    if (i >= list.length) {
      sentinel.remove();
      if (io) io.disconnect();
    }
  }

  box.appendChild(sentinel);
  if ("IntersectionObserver" in window) {
    io = new IntersectionObserver(
      (es) => { if (es.some((e) => e.isIntersecting)) more(); },
      { root: box, rootMargin: "500px" }
    );
    io.observe(sentinel);
  }
  more();
  markRows();
}

function rowNode(t, index, list) {
  const row = el("div", "trow");
  row.dataset.id = t.id;

  const idx = el("div", "idx");
  idx.appendChild(el("span", "num", String(index + 1)));
  const eq = el("div", "eqbar");
  eq.innerHTML = "<i></i><i></i><i></i>";
  idx.appendChild(eq);

  const th = el("div", "thumb");
  if (t.cover) th.style.backgroundImage = "url(" + coverUrl(t) + ")";
  else th.classList.add("no-cover");   // 没封面时显示音符占位，别留一块死灰

  const cell = el("div", "cell");
  const tt = el("div", "tt", t.title);
  tt.title = t.name;
  const ta = el("div", "ta", t.artist + (t.playable ? "" : " · 格式不支持"));
  cell.append(tt, ta);

  const al = el("div", "al", t.album);
  al.title = t.album;

  const du = el("div", "du", fmtTime(t.duration));

  const acts = el("div", "acts");
  const fav = el("button", "act-btn" + (isFav(t.id) ? " liked" : ""));
  fav.innerHTML = ICON_HEART;
  fav.title = isFav(t.id) ? "取消喜欢" : "喜欢";
  fav.onclick = (e) => { e.stopPropagation(); toggleFav(t.id); };
  const more = el("button", "act-btn");
  more.innerHTML = ICON_MORE;
  more.title = "更多";
  more.onclick = (e) => {
    e.stopPropagation();
    const r = more.getBoundingClientRect();
    showTrackMenu(r.left - 150, r.bottom + 4, t);
  };
  acts.append(fav, more);

  row.append(idx, th, cell, al, du, acts);

  row.addEventListener("click", () => {
    if (S.cur && S.cur.id === t.id) return togglePlay();
    S.ctx = list;
    playAt(list.indexOf(t));
  });
  row.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    showTrackMenu(e.clientX, e.clientY, t);
  });
  return row;
}

function markRows() {
  const curId = S.cur ? S.cur.id : null;
  document.querySelectorAll(".trow").forEach((r) => {
    const on = r.dataset.id === curId;
    r.classList.toggle("is-cur", on);
    r.classList.toggle("paused", audio.paused);
  });
}

/* ---------------- 6.3 专辑网格 ---------------- */
function renderAlbums(list) {
  const box = $("#list");
  box.hidden = false;
  $("#empty").hidden = true;
  box.innerHTML = "";
  const grid = el("div", "album-grid");

  groupBy(list, albumKey).forEach((g) => {
    const first = g.tracks[0];
    const unknown = !first.album || first.album === "未分类专辑";
    const withCover = g.tracks.find((t) => t.cover);

    const card = el("div", "album-card");
    const cv = el("div", "cv");
    if (withCover) {
      const img = el("img");
      img.loading = "lazy";
      img.src = coverUrl(withCover);
      cv.appendChild(img);
    } else {
      // 没有封面时：底色上用专辑名首字做水印，比单纯一块灰好看得多
      const ini = el("div", "ph-ini", (first.album || "?").trim().slice(0, 1) || "?");
      cv.appendChild(ini);
      const ph = el("div", "ph");
      ph.innerHTML = ICON_NOTE;
      cv.appendChild(ph);
    }

    const fab = el("button", "play-fab");
    fab.innerHTML = ICON_PLAY;
    fab.title = "播放整张专辑";
    fab.onclick = (e) => {
      e.stopPropagation();
      const songs = sortList(g.tracks.slice());
      S.ctx = songs;
      playAt(0);
    };
    cv.appendChild(fab);

    const nm = el("div", "nm", first.album || "未分类专辑");
    const mt = el("div", "mt", (unknown ? "未识别专辑" : first.albumartist) + " · " + g.tracks.length + " 首");

    card.append(cv, nm, mt);
    card.onclick = () => openCollection("album", first.album || "未分类专辑", g.tracks);
    grid.appendChild(card);
  });

  box.appendChild(grid);
}

/* ---------------- 6.4 歌手 / 文件夹 ---------------- */
function renderGroups(list, kind) {
  const box = $("#list");
  box.hidden = false;
  $("#empty").hidden = true;
  box.innerHTML = "";

  const keyFn = kind === "artists" ? (t) => t.artist : (t) => t.folder;
  const groups = groupBy(list, keyFn).sort((a, b) => a.key.localeCompare(b.key, "zh"));

  groups.forEach((g) => {
    const row = el("div", "srow");
    const ava = el("div", "ava" + (kind === "folders" ? " square" : ""));
    const withCover = g.tracks.find((t) => t.cover);
    if (kind === "artists" && withCover) {
      const img = el("img");
      img.loading = "lazy";
      img.src = coverUrl(withCover);
      ava.appendChild(img);
    } else if (kind === "artists") {
      ava.textContent = (g.key || "?")[0];
    } else {
      ava.innerHTML = ICON_FOLDER;
    }

    const grow = el("div", "grow");
    grow.appendChild(el("div", "nm", g.key || "未知"));
    const albumCount = new Set(g.tracks.map((t) => t.album)).size;
    grow.appendChild(
      el("div", "mt", kind === "artists"
        ? g.tracks.length + " 首 · " + albumCount + " 张专辑"
        : g.tracks.length + " 首")
    );

    row.append(ava, grow);
    row.onclick = () => openCollection(kind === "artists" ? "artist" : "folder", g.key, g.tracks);
    box.appendChild(row);
  });
}

/* ---------------- 6.5 集合视图 ---------------- */
function openCollection(type, name, tracks) {
  if (!S.collection) S.prevView = S.view;
  S.collection = { type, name, tracks: sortList(tracks.slice()) };
  render();
}

function openPlaylist(pid) {
  const pl = (S.user.playlists || []).find((x) => x.id === pid);
  if (!pl) return;
  S.collection = { type: "playlist", name: pl.name, id: pl.id, trackIds: pl.trackIds || [], tracks: [] };
  render();
}

function goBack() {
  S.collection = null;
  if (S.prevView) S.view = S.prevView;
  S.prevView = null;
  render();
}

/* ---------------- 7. 播放 ---------------- */
let playToken = 0;

/* 用「当前歌 = 谁」反查它在 S.ctx 里的真实位置。
   搜索、换视图、点专辑播放、切随机模式都会重建 S.ctx，
   这时 S.ci 可能是旧的，直接拿来 +1 就会切到错误的歌（甚至从 -1 跳到最后）。
   返回 -1 表示当前这首歌不在当前列表里（例如是从队列里插播的）。 */
function syncCi() {
  if (!S.cur) return S.ci;
  const i = S.ctx.findIndex((x) => x.id === S.cur.id);
  if (i >= 0) S.ci = i;
  return i;
}

function playAt(i) {
  if (i < 0 || i >= S.ctx.length) return;
  S.ci = i;
  startTrack(S.ctx[i]);
}

function startTrack(t) {
  S.cur = t;
  S.lyricIdx = -1;
  audio.src = "/audio?p=" + encodeURIComponent(t.path);
  audio.load();
  const p = audio.play();
  if (p && p.catch) {
    const token = ++playToken;
    p.catch((e) => {
      // 切歌时上一次 play() 会被新的 load() 打断，浏览器抛 AbortError，
      // 这是正常现象，不该提示“无法播放”（之前每次切歌都会误报一次，
      // 而且报的还是上一首的歌名，看起来就像切歌失败）。
      if (e && (e.name === "AbortError" || e.name === "NotAllowedError")) return;
      if (token !== playToken) return;   // 已经切到别的歌了，这条报错没意义
      toast("无法播放：" + t.title);
    });
  }
  updateNowPlaying();
  markRows();
  loadLyrics(t);

  // 本地先记一笔，服务端也会记录
  S.user.history = [{ id: t.id, at: Math.floor(Date.now() / 1000) }]
    .concat((S.user.history || []).filter((h) => h.id !== t.id))
    .slice(0, 300);
  S.user.counts[t.id] = (S.user.counts[t.id] || 0) + 1;
  api("/api/play", { id: t.id });
  if (S.view === "recent" && !S.collection) render();
  else $("#cRecent").textContent = S.user.history.length;

  saveCfg({ last_id: t.id, last_pos: 0 });
}

function togglePlay() {
  if (!S.cur) {
    const list = visibleTracks();
    if (!list.length) return;
    S.ctx = list;
    return playAt(0);
  }
  if (audio.paused) audio.play().catch(() => {});
  else audio.pause();
  syncPlayIcon();
}

function nextTrack(auto) {
  if (!S.ctx.length) {
    const list = visibleTracks();
    if (!list.length) return;
    S.ctx = list;
    S.ci = -1;
  }
  if (S.queue.length) {
    const id = S.queue.shift();
    renderQueue();
    const t = S.map.get(id);
    const idx = S.ctx.findIndex((x) => x.id === id);
    if (t) {
      if (idx >= 0) return playAt(idx);
      S.cur = null;
      return startTrack(t);
    }
  }
  if (auto && S.cfg.mode === "single") {
    audio.currentTime = 0;
    audio.play().catch(() => {});
    return;
  }
  const cur = syncCi();
  if (cur < 0) {
    // 当前这首是从队列插播进来的、不在列表里：接着插播前的位置继续
    const anchor = S.ci >= 0 ? S.ci : -1;
    return playAt(anchor >= 0 ? (anchor + 1) % S.ctx.length : 0);
  }
  if (S.cfg.mode === "shuffle" && S.ctx.length > 1) {
    let n = cur;
    while (n === cur) n = Math.floor(Math.random() * S.ctx.length);
    return playAt(n);
  }
  playAt((cur + 1) % S.ctx.length);
}

function prevTrack() {
  if (!S.ctx.length) return;
  if (audio.currentTime > 3) {
    audio.currentTime = 0;
    return;
  }
  const cur = syncCi();
  const n = S.ctx.length;
  if (cur < 0) return playAt(S.ci >= 0 ? Math.min(S.ci, n - 1) : n - 1);
  playAt((cur - 1 + n) % n);
}

function updateNowPlaying() {
  const t = S.cur;
  if (!t) return;
  $("#pTitle").textContent = t.title;
  $("#pTitle").title = t.name;
  $("#pArtist").textContent = t.artist + (t.album ? " · " + t.album : "");
  $("#tDur").textContent = fmtTime(t.duration);
  document.title = t.title + " · 乐库";

  const art = $("#pArt");
  const img = $("#pArtImg");
  if (t.cover) {
    img.src = coverUrl(t);
    art.classList.add("has");
  } else {
    art.classList.remove("has");
    img.removeAttribute("src");
  }

  $("#btnFav").classList.toggle("liked", isFav(t.id));

  // 正在播放页
  const npImg = $("#npCoverImg");
  if (t.cover) {
    npImg.src = coverUrl(t);
    $("#npCover").classList.add("has");
    $("#npBg").style.backgroundImage = "url(" + coverUrl(t) + ")";
  } else {
    $("#npCover").classList.remove("has");
    npImg.removeAttribute("src");
    $("#npBg").style.backgroundImage = "none";
  }
  $("#npTitle").textContent = t.title;
  $("#npArtist").textContent = t.artist;
  $("#npAlbum").textContent = t.album + (t.year ? " · " + t.year : "");
  renderQueue();
}

/* ---------------- 8. 队列 ---------------- */
function addToQueue(trackId) {
  if (S.queue.includes(trackId)) return toast("已经在队列里了");
  S.queue.push(trackId);
  renderQueue();
  toast("已加入播放队列");
}

function renderQueue() {
  const box = $("#queueBody");
  if (!box) return;
  box.innerHTML = "";

  const cur = S.cur;
  if (cur) {
    box.appendChild(el("div", "ctx-label", "正在播放"));
    box.appendChild(queueRow(cur, 0, true));
  }

  if (S.queue.length) {
    box.appendChild(el("div", "ctx-label", "接下来 · " + S.queue.length + " 首"));
    S.queue.forEach((id, i) => {
      const t = S.map.get(id);
      if (t) box.appendChild(queueRow(t, i + 1, false));
    });
  } else if (S.ctx.length > 1) {
    box.appendChild(el("div", "ctx-label", "当前列表 · " + S.ctx.length + " 首"));
    const start = Math.max(0, S.ci + 1);
    const rest = S.ctx.slice(start).concat(S.ctx.slice(0, start)).slice(0, 20);
    rest.forEach((t, i) => box.appendChild(queueRow(t, i + 2, false)));
  } else if (!cur) {
    box.appendChild(el("div", "q-empty", "队列是空的。\n右键歌曲可以「下一首播放」。"));
  }
}

function queueRow(t, n, isCur) {
  const row = el("div", "qrow" + (isCur ? " is-cur" : ""));
  row.appendChild(el("div", "q-idx", n ? String(n) : "▶"));
  const th = el("div", "q-thumb");
  if (t.cover) th.style.backgroundImage = "url(" + coverUrl(t) + ")";
  const cell = el("div", "q-cell");
  cell.appendChild(el("div", "q-t", t.title));
  cell.appendChild(el("div", "q-a", t.artist));
  row.append(th, cell);
  if (!isCur) {
    const del = el("button", "act-btn");
    del.innerHTML = svgIcon('<path d="M6 6l12 12M18 6L6 18"/>', 12);
    del.title = "从队列移除";
    del.onclick = (e) => {
      e.stopPropagation();
      S.queue = S.queue.filter((id) => id !== t.id);
      renderQueue();
    };
    row.appendChild(del);
  }
  row.onclick = () => {
    if (isCur) return togglePlay();
    const idx = S.ctx.findIndex((x) => x.id === t.id);
    if (idx >= 0) playAt(idx);
    else { S.cur = null; S.ctx = [t]; startTrack(t); }
  };
  return row;
}

function toggleQueue(force) {
  S.queueOpen = typeof force === "boolean" ? force : !S.queueOpen;
  $("#queuePanel").classList.toggle("open", S.queueOpen);
  $("#btnQueue").classList.toggle("on", S.queueOpen);
}

/* ---------------- 9. 歌词 ---------------- */
function lyricEmptyBox(t, reason) {
  const box = $("#lyricBox");
  box.innerHTML = "";
  box.classList.remove("has-lyric", "is-static");
  const wrap = el("div", "lyric-empty");
  wrap.innerHTML = reason;

  if (t && t.path) {
    const folder = t.path.replace(/[\\/][^\\/]*$/, "");
    const p = el("div", "lyric-path");
    p.textContent = folder;
    p.title = "把与歌曲同名的 .lrc 放到这个文件夹里即可";
    wrap.appendChild(p);
  }

  const row = el("div", "lyric-actions");
  const b1 = el("button", "ghost-btn mini", "重新读取歌词");
  b1.onclick = () => { if (S.cur) loadLyrics(S.cur); };
  row.appendChild(b1);
  if (t && t.path) {
    const b2 = el("button", "ghost-btn mini", "打开歌曲文件夹");
    b2.onclick = () => revealTrack(t);
    row.appendChild(b2);
  }
  wrap.appendChild(row);
  box.appendChild(wrap);
}

async function loadLyrics(t) {
  S.lyrics = { lines: [], source: null, static: false };
  S.lyricIdx = -1;
  const box = $("#lyricBox");
  box.classList.remove("has-lyric");
  box.innerHTML = '<div class="lyric-empty">正在读取歌词…</div>';
  $("#lyricTag").textContent = "";

  try {
    const r = await api("/api/lyrics?id=" + encodeURIComponent(t.id) + "&t=" + Date.now());
    if (S.cur !== t) return;
    S.lyrics = r || { lines: [], source: null, static: false };
  } catch (e) {
    S.lyrics = { lines: [], source: null, static: false };
  }

  const lines = S.lyrics.lines || [];
  if (!lines.length) {
    $("#lyricTag").textContent = "";
    lyricEmptyBox(
      t,
      (S.lyrics.error ? "读取歌词失败。<br>" : "这首歌还没有歌词。<br>") +
        "把与歌曲同名的 .lrc（或 .txt）放进歌曲所在文件夹，再点下面「重新读取歌词」。"
    );
    return;
  }

  box.classList.add("has-lyric");
  if (S.lyrics.static) box.classList.add("is-static");
  else box.classList.remove("is-static");

  $("#lyricTag").textContent =
    S.lyrics.source === "tag" ? "内嵌" :
    S.lyrics.source === "text" ? "文本（无时间轴）" :
    S.lyrics.source === "txt" ? "TXT" : "LRC";

  box.innerHTML = "";
  lines.forEach((ln, i) => {
    const d = el("div", "lyric-line", ln.text);
    d.dataset.i = i;
    if (!S.lyrics.static) d.onclick = () => { audio.currentTime = ln.t; };
    box.appendChild(d);
  });

  if (S.lyrics.static) {
    S.lyricIdx = -2;
    box.scrollTop = 0;
  } else {
    S.lyricIdx = -2;
    syncLyric();
  }
}

function syncLyric() {
  if (!S.npOpen) return;
  const lines = S.lyrics.lines;
  if (!lines.length || S.lyrics.static) return;
  const t = audio.currentTime + 0.15;
  let lo = 0, hi = lines.length - 1, idx = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lines[mid].t <= t) { idx = mid; lo = mid + 1; }
    else hi = mid - 1;
  }
  if (idx === S.lyricIdx) return;
  S.lyricIdx = idx;

  const box = $("#lyricBox");
  const old = box.querySelector(".lyric-line.active");
  if (old) old.classList.remove("active");
  if (idx < 0) return;
  const cur = box.querySelector('[data-i="' + idx + '"]');
  if (!cur) return;
  cur.classList.add("active");
  const top = cur.offsetTop - box.clientHeight / 2 + cur.clientHeight / 2;
  box.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
}

/* ---------------- 10. 正在播放 ---------------- */
function openNp() {
  S.npOpen = true;
  $("#np").classList.add("open");
  $("#btnLyric").classList.add("on");
  ensureAudioGraph();
  setTimeout(startSpectrum, 80);
  syncLyric();
}

function closeNp() {
  S.npOpen = false;
  $("#np").classList.remove("open");
  $("#btnLyric").classList.remove("on");
  stopSpectrum();
}

/* ---------------- 11. 频谱 ---------------- */
function ensureAudioGraph() {
  if (S.spectrum.ctx || S.spectrum.failed) return S.spectrum.ctx;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) throw new Error("no audio context");
    const ctx = new AC();
    const src = ctx.createMediaElementSource(audio);
    const an = ctx.createAnalyser();
    an.fftSize = 128;
    an.smoothingTimeConstant = 0.82;
    src.connect(an);
    an.connect(ctx.destination);
    S.spectrum.ctx = ctx;
    S.spectrum.an = an;
    S.spectrum.data = new Uint8Array(an.frequencyBinCount);
    if (ctx.state === "suspended") ctx.resume();
    return ctx;
  } catch (e) {
    S.spectrum.failed = true;
    return null;
  }
}

function startSpectrum() {
  if (!S.spectrum.an) return;
  const cv = $("#npWave");
  const g = cv.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const W = cv.clientWidth || 360;
  const H = cv.clientHeight || 56;
  cv.width = W * dpr;
  cv.height = H * dpr;
  g.scale(dpr, dpr);

  const bars = 44;
  const step = 2;

  const draw = () => {
    S.spectrum.raf = requestAnimationFrame(draw);
    const an = S.spectrum.an;
    if (!an) return;
    const paused = audio.paused || !audio.currentTime;
    an.getByteFrequencyData(S.spectrum.data);
    g.clearRect(0, 0, W, H);
    const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#7a6cf0";
    g.fillStyle = accent;
    const bw = W / bars - 2;
    const now = performance.now() / 1000;
    for (let i = 0; i < bars; i++) {
      let sum = 0;
      for (let j = 0; j < step; j++) sum += S.spectrum.data[i * step + j] || 0;
      let v = sum / step / 255;
      if (paused) v = 0.07 + 0.045 * (0.5 + 0.5 * Math.sin(now * 1.5 + i * 0.42));
      const h = Math.max(2, v * H * 0.92);
      const x = i * (bw + 2);
      g.globalAlpha = paused ? 0.28 : 0.35 + v * 0.65;
      g.beginPath();
      const r = Math.min(2, bw / 2);
      if (g.roundRect) g.roundRect(x, H - h, bw, h, r);
      else g.rect(x, H - h, bw, h);
      g.fill();
    }
    g.globalAlpha = 1;
  };
  stopSpectrum();
  draw();
}

function stopSpectrum() {
  if (S.spectrum.raf) {
    cancelAnimationFrame(S.spectrum.raf);
    S.spectrum.raf = 0;
  }
}

/* ---------------- 12. 菜单 ---------------- */
let ctxTarget = null;

function showTrackMenu(x, y, track) {
  ctxTarget = track;
  const box = $("#ctx");
  box.innerHTML = "";

  const item = (label, fn, cls) => {
    const b = el("div", "ctx-item" + (cls ? " " + cls : ""), label);
    b.onclick = () => { hideCtx(); fn(); };
    box.appendChild(b);
  };

  item("立即播放", () => {
    const idx = S.ctx.findIndex((t) => t.id === track.id);
    if (idx >= 0) playAt(idx);
    else { S.ctx = [track]; playAt(0); }
  });
  item("下一首播放", () => addToQueue(track.id));
  item(isFav(track.id) ? "取消喜欢" : "喜欢这首歌", () => toggleFav(track.id));

  box.appendChild(el("div", "ctx-sep"));
  item("添加到歌单…", () => showPlaylistPicker(x, y, track));
  if (S.collection && S.collection.type === "playlist") {
    item("从这个歌单移除", () => removeFromPlaylist(S.collection.id, track.id));
  }
  box.appendChild(el("div", "ctx-sep"));
  item("在文件夹中显示", () => revealTrack(track));

  placeMenu(box, x, y);
}

function showPlaylistPicker(x, y, track) {
  const box = $("#ctx");
  box.innerHTML = "";
  box.appendChild(el("div", "ctx-label", "添加到歌单"));

  (S.user.playlists || []).forEach((pl) => {
    const b = el("div", "ctx-item", pl.name);
    b.onclick = () => {
      hideCtx();
      addToPlaylist(pl.id, track.id);
    };
    box.appendChild(b);
  });
  if (!(S.user.playlists || []).length) {
    box.appendChild(el("div", "ctx-item disabled", "还没有歌单"));
  }
  box.appendChild(el("div", "ctx-sep"));
  const nb = el("div", "ctx-item", "＋ 新建歌单并添加");
  nb.onclick = async () => {
    hideCtx();
    const name = await askText("新建歌单", "给这个歌单起个名字", "我的歌单");
    if (!name) return;
    const r = await api("/api/playlist", { action: "create", name });
    if (r && r.ok) {
      S.user.playlists = r.playlists;
      renderSidebar();
      addToPlaylist(r.result.id, track.id);
    }
  };
  box.appendChild(nb);

  placeMenu(box, x, y);
}

function placeMenu(box, x, y) {
  box.hidden = false;
  const r = box.getBoundingClientRect();
  const nx = Math.min(x, window.innerWidth - r.width - 8);
  const ny = Math.min(y, window.innerHeight - r.height - 8);
  box.style.left = Math.max(6, nx) + "px";
  box.style.top = Math.max(6, ny) + "px";
}

function hideCtx() {
  $("#ctx").hidden = true;
  ctxTarget = null;
}

/* ---------------- 收藏 / 歌单 操作 ---------------- */
async function toggleFav(id) {
  const on = !isFav(id);
  const r = await api("/api/fav", { id, on });
  if (r && r.favorites) {
    S.user.favorites = r.favorites;
    renderSidebar();
    // 同步列表里出现过的这颗心
    document.querySelectorAll('.trow[data-id="' + id + '"] .act-btn').forEach((b, i) => {
      if (i !== 0) return;
      b.classList.toggle("liked", on);
      b.title = on ? "取消喜欢" : "喜欢";
    });
    if (S.cur && S.cur.id === id) $("#btnFav").classList.toggle("liked", on);
    if (S.view === "favorites" && !S.collection) render();
    else markRows();
    toast(on ? "已加入我喜欢的音乐" : "已取消喜欢");
  }
}

async function addToPlaylist(pid, tid) {
  const r = await api("/api/playlist", { action: "add", id: pid, trackId: tid });
  if (r && r.ok) {
    S.user.playlists = r.playlists;
    renderSidebar();
    if (S.collection && S.collection.type === "playlist" && S.collection.id === pid) openPlaylist(pid);
    const pl = (r.playlists || []).find((x) => x.id === pid);
    toast("已添加到「" + (pl ? pl.name : "歌单") + "」");
  }
}

async function removeFromPlaylist(pid, tid) {
  const r = await api("/api/playlist", { action: "remove", id: pid, trackId: tid });
  if (r && r.ok) {
    S.user.playlists = r.playlists;
    renderSidebar();
    if (S.collection && S.collection.id === pid) openPlaylist(pid);
  }
}

async function createPlaylist() {
  const name = await askText("新建歌单", "起一个名字，之后可以随时改", "我的歌单");
  if (!name) return;
  const r = await api("/api/playlist", { action: "create", name });
  if (r && r.ok) {
    S.user.playlists = r.playlists;
    renderSidebar();
    toast("歌单已创建");
  }
}

async function revealTrack(t) {
  try {
    await api("/api/reveal", { path: t.path });
  } catch (e) {
    toast("无法打开文件夹");
  }
}

/* ---------------- 13. 弹窗 ---------------- */
function askText(title, desc, def) {
  return new Promise((resolve) => {
    const modal = $("#modal");
    $("#modalTitle").textContent = title;
    $("#modalDesc").textContent = desc || "";
    const input = $("#modalInput");
    input.hidden = false;
    input.value = def || "";
    modal.hidden = false;
    setTimeout(() => { input.focus(); input.select(); }, 40);

    const done = (val) => {
      modal.hidden = true;
      $("#modalOk").onclick = null;
      $("#modalCancel").onclick = null;
      input.onkeydown = null;
      resolve(val);
    };
    $("#modalOk").onclick = () => done(input.value.trim());
    $("#modalCancel").onclick = () => done(null);
    input.onkeydown = (e) => {
      if (e.key === "Enter") done(input.value.trim());
      if (e.key === "Escape") done(null);
    };
  });
}

function confirmBox(title, desc) {
  return new Promise((resolve) => {
    const modal = $("#modal");
    $("#modalTitle").textContent = title;
    $("#modalDesc").textContent = desc || "";
    $("#modalInput").hidden = true;
    modal.hidden = false;
    const done = (v) => {
      modal.hidden = true;
      $("#modalInput").hidden = false;
      $("#modalOk").onclick = null;
      $("#modalCancel").onclick = null;
      resolve(v);
    };
    $("#modalOk").onclick = () => done(true);
    $("#modalCancel").onclick = () => done(false);
  });
}

function showAbout() {
  const modal = $("#aboutModal");
  modal.hidden = false;
  $("#aboutVer").textContent = "v" + (S.version || "2.0.0");
  const grid = $("#aboutGrid");
  grid.innerHTML = "";
  api("/api/stats").then((st) => {
    const cells = [
      [st.tracks, "首曲目"],
      [st.artists + " / " + st.albums, "歌手 / 专辑"],
      [fmtTimeLong(st.duration), "总时长"],
      [fmtSize(st.size), "占用空间"],
      [st.favorites, "我喜欢的"],
      [st.playlists, "个歌单"],
    ];
    grid.innerHTML = cells
      .map((c) => '<div class="cell"><div class="v">' + c[0] + '</div><div class="k">' + c[1] + "</div></div>")
      .join("");
  });
}

/* ---------------- 进度与音量 ---------------- */
function ratio(elx, e) {
  const r = elx.getBoundingClientRect();
  return Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
}

function bindBar(node, onSet, onMove) {
  const down = (e) => {
    e.preventDefault();
    node.setPointerCapture(e.pointerId);
    onSet(ratio(node, e));
    const move = (ev) => onMove && onMove(ratio(node, ev));
    const up = () => {
      node.removeEventListener("pointermove", move);
      node.removeEventListener("pointerup", up);
      node.removeEventListener("pointercancel", up);
    };
    node.addEventListener("pointermove", move);
    node.addEventListener("pointerup", up);
    node.addEventListener("pointercancel", up);
  };
  node.addEventListener("pointerdown", down);
}

function paintSeek(r) {
  const pct = (r * 100).toFixed(2) + "%";
  $("#seekFill").style.width = pct;
  $("#seekKnob").style.left = pct;
}

function setVol(v) {
  v = Math.min(1, Math.max(0, v));
  audio.volume = v;
  audio.muted = false;
  $("#volFill").style.width = v * 100 + "%";
  $("#volKnob").style.left = v * 100 + "%";
  $("#btnMute").classList.remove("on");
  saveCfg({ volume: v });
}

/* ---------------- 播放按钮图标 ---------------- */
function syncPlayIcon() {
  const playing = !audio.paused && !audio.ended;
  setShown($("#icoPlay"), !playing);
  setShown($("#icoPause"), playing);
  const btn = $("#btnPlay");
  if (btn) {
    btn.classList.toggle("is-playing", playing);
    btn.title = playing ? "暂停 (空格)" : "播放 (空格)";
    btn.setAttribute("aria-label", playing ? "暂停" : "播放");
  }
}

/* ---------------- 音频事件 ---------------- */
audio.addEventListener("timeupdate", () => {
  if (!S.dragging && isFinite(audio.duration) && audio.duration > 0) {
    paintSeek(audio.currentTime / audio.duration);
  }
  $("#tCur").textContent = fmtTime(audio.currentTime);
  syncLyric();

  const now = Date.now();
  if (S.cur && now - S.lastCfgSave > 5000) {
    S.lastCfgSave = now;
    saveCfg({ last_id: S.cur.id, last_pos: audio.currentTime });
  }
});

audio.addEventListener("loadedmetadata", () => {
  $("#tDur").textContent = fmtTime(audio.duration);
});

audio.addEventListener("progress", () => {
  try {
    if (audio.buffered.length && audio.duration) {
      const end = audio.buffered.end(audio.buffered.length - 1);
      $("#seekBuf").style.width = (end / audio.duration) * 100 + "%";
    }
  } catch (e) {}
});

audio.addEventListener("play", () => {
  syncPlayIcon();
  markRows();
  if (S.spectrum.ctx && S.spectrum.ctx.state === "suspended") S.spectrum.ctx.resume();
});

audio.addEventListener("playing", syncPlayIcon);

audio.addEventListener("pause", () => {
  syncPlayIcon();
  markRows();
  if (S.cur) saveCfg({ last_id: S.cur.id, last_pos: audio.currentTime }, true);
});

audio.addEventListener("ended", () => { syncPlayIcon(); nextTrack(true); });

audio.addEventListener("emptied", syncPlayIcon);

audio.addEventListener("error", () => {
  syncPlayIcon();
  if (!S.cur) return;
  toast("这首歌播放失败：" + S.cur.title);
});

/* ---------------- 侧栏交互 ---------------- */
async function addDir() {
  const r = await api("/api/pick_folder", {});
  if (!r || !r.dir) return;
  if ((S.cfg.dirs || []).includes(r.dir)) return toast("这个文件夹已经在库里了");
  S.cfg.dirs = [...(S.cfg.dirs || []), r.dir];
  renderDirList();
  await api("/api/dirs", { dirs: S.cfg.dirs });
  toast("已加入音乐库，正在检索…");
  watchScan();
}

async function removeDir(dir) {
  const dirs = (S.cfg.dirs || []).filter((d) => d !== dir);
  S.cfg.dirs = dirs;
  renderDirList();
  await api("/api/dirs", { dirs });
  toast("已移除该文件夹");
  watchScan();
}

/* ---------------- 扫描状态 ---------------- */
let scanTimer = null;

function watchScan() {
  clearInterval(scanTimer);
  let wasRunning = false;
  const tick = async () => {
    let st;
    try {
      st = await api("/api/status");
    } catch (e) {
      return;
    }
    const bar = $("#scanBar");
    if (st.running) {
      wasRunning = true;
      bar.hidden = false;
      const pct = st.total ? Math.round((st.done / st.total) * 100) : 0;
      $("#scanFill").style.width = pct + "%";
      $("#scanText").textContent = "正在检索 " + st.done + " / " + st.total;
      return;
    }
    clearInterval(scanTimer);
    scanTimer = null;
    bar.hidden = true;
    if (wasRunning) {
      await loadLibrary();
      renderSidebar();
      render();
      S.skipped = st.skipped || S.skipped;
      renderSkipNotice();
      const sk = skipTotal();
      if (st.total > 0) {
        toast("检索完成，共 " + st.total + " 首" + (sk ? "；另有 " + sk + " 个文件格式不支持" : ""));
      } else if (sk) {
        toast("没有找到可播放的音频；有 " + sk + " 个加密格式文件被跳过");
      }
    }
  };
  tick();
  scanTimer = setInterval(tick, 800);
}

async function loadLibrary() {
  const lib = await api("/api/library");
  S.tracks = lib.tracks || [];
  S.map = new Map(S.tracks.map((t) => [t.id, t]));
  S.scannedAt = lib.scanned_at || 0;
  S.skipped = lib.skipped || {};
  renderSkipNotice();
  // 库为空时不要清理引用，否则扫描完成前会把收藏清空
  if (!S.tracks.length) return;
  S.user.favorites = (S.user.favorites || []).filter((id) => S.map.has(id));
  S.user.history = (S.user.history || []).filter((h) => S.map.has(h.id));
}

/* ---------------- 加密格式提示 ----------------
   酷狗 .kgg、QQ 音乐 .mflac、网易云 .ncm 这类文件是客户端加密过的，
   标准播放器解不开。以前扫描时直接静默丢弃，用户只看到「歌没进来」，
   现在把数量统计出来并说明原因，避免被当成程序故障。 */
const SKIP_CLIENT = {
  kgg: "酷狗", kgm: "酷狗", kgma: "酷狗", kgl: "酷狗",
  mflac: "QQ音乐", mgg: "QQ音乐", qmc0: "QQ音乐", qmc2: "QQ音乐",
  qmc3: "QQ音乐", qmcogg: "QQ音乐", qmcflac: "QQ音乐", tkm: "QQ音乐",
  ncm: "网易云音乐", uc: "网易云音乐",
  xm: "虾米音乐", tm0: "虾米音乐", tm2: "虾米音乐", tm3: "虾米音乐",
};

function skipTotal() {
  return Object.keys(S.skipped || {}).reduce((n, k) => n + (S.skipped[k] || 0), 0);
}

function renderSkipNotice() {
  const box = $("#skipNotice");
  if (!box) return;
  const items = Object.keys(S.skipped || {}).filter((k) => S.skipped[k] > 0);
  const total = skipTotal();
  if (!total || S.skipDismissed) {
    box.hidden = true;
    return;
  }
  const parts = items.map((k) => {
    const ext = k.replace(/^\./, "");
    const who = SKIP_CLIENT[ext.toLowerCase()] || "客户端";
    return who + " ." + ext + " ×" + S.skipped[k];
  });
  $("#skipText").innerHTML =
    "<b>" + total + " 个文件没能加入音乐库：</b>" + parts.join("、") +
    " <em>—— 客户端加密格式，标准播放器解不开；请在客户端里导出或转成 mp3 / flac 后重新扫描。</em>";
  box.hidden = false;
}

/* ---------------- 自绘标题栏 ---------------- */
function bindDrag(el) {
  if (!el) return;
  el.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    // 交给系统的窗口拖动循环处理，不等返回
    fetch("/api/win", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "drag" }),
    }).catch(() => {});
  });
  el.addEventListener("dblclick", () => api("/api/win", { action: "max" }));
}

bindDrag($("#tbDrag"));
bindDrag($(".tb-brand"));

document.querySelectorAll(".tb-btn").forEach((b) => {
  b.onclick = () => api("/api/win", { action: b.dataset.win });
});

/* ---------------- 事件绑定 ---------------- */
$("#btnAddDir").onclick = addDir;
$("#btnRescan").onclick = async () => {
  if (!(S.cfg.dirs || []).length) return addDir();
  await api("/api/rescan", {});
  toast("正在重新检索…");
  watchScan();
};
$("#btnNewPlaylist").onclick = createPlaylist;
$("#btnTheme").onclick = toggleTheme;
$("#btnAbout").onclick = showAbout;
$("#aboutClose").onclick = () => ($("#aboutModal").hidden = true);

$("#btnMini").onclick = async () => {
  await enterMini();
  toast("已切换到迷你模式");
};

$("#btnMiniBack").onclick = () => exitMini();

document.querySelectorAll(".nav").forEach((b) => {
  b.onclick = () => {
    S.collection = null;
    S.prevView = null;
    S.view = b.dataset.view;
    render();
  };
});

$("#btnBack").onclick = goBack;

let searchTimer = null;
$("#search").addEventListener("input", (e) => {
  const v = e.target.value;
  $("#btnClear").hidden = !v;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    S.q = v;
    render();
  }, 130);
});

function clearSearch() {
  $("#search").value = "";
  $("#btnClear").hidden = true;
  S.q = "";
  render();
}
$("#btnClear").onclick = clearSearch;

$("#sort").onchange = (e) => {
  S.sort = e.target.value;
  saveCfg({ sort: S.sort });
  render();
};

$("#btnPlay").onclick = togglePlay;
$("#btnNext").onclick = () => nextTrack(false);
$("#btnPrev").onclick = prevTrack;
$("#btnFav").onclick = () => S.cur && toggleFav(S.cur.id);

$("#btnShuffle").onclick = () => {
  const on = S.cfg.mode !== "shuffle";
  S.cfg.mode = on ? "shuffle" : "list";
  $("#btnShuffle").classList.toggle("on", on);
  $("#btnRepeat").classList.remove("on", "mode-single");
  if (on) {
    S.ctx = visibleTracks();
    if (S.cur) S.ci = S.ctx.findIndex((t) => t.id === S.cur.id);
    toast("随机播放");
  } else {
    toast("列表循环");
  }
  saveCfg({ mode: S.cfg.mode });
};

$("#btnRepeat").onclick = () => {
  const nx = S.cfg.mode === "single" ? "list" : "single";
  S.cfg.mode = nx;
  $("#btnRepeat").classList.toggle("on", nx === "single");
  $("#btnRepeat").classList.toggle("mode-single", nx === "single");
  $("#btnShuffle").classList.remove("on");
  toast(nx === "single" ? "单曲循环" : "列表循环");
  saveCfg({ mode: nx });
};

$("#btnQueue").onclick = () => toggleQueue();
$("#btnQueueClose").onclick = () => toggleQueue(false);
$("#btnClearQueue").onclick = () => {
  S.queue = [];
  renderQueue();
  toast("队列已清空");
};

$("#btnLyric").onclick = () => (S.npOpen ? closeNp() : openNp());
$("#btnNpClose").onclick = closeNp;
$("#pTitle").onclick = () => (S.npOpen ? closeNp() : openNp());

$("#btnMute").onclick = () => {
  audio.muted = !audio.muted;
  $("#btnMute").classList.toggle("on", audio.muted);
};

bindBar($("#seek"),
  (r) => {
    if (!S.cur || !isFinite(audio.duration)) return;
    S.dragging = true;
    audio.currentTime = r * audio.duration;
    paintSeek(r);
    setTimeout(() => (S.dragging = false), 60);
  },
  (r) => {
    paintSeek(r);
    if (isFinite(audio.duration)) audio.currentTime = r * audio.duration;
  }
);

bindBar($("#vol"), (r) => setVol(r), (r) => setVol(r));

document.addEventListener("click", (e) => {
  if (!e.target.closest(".ctx")) hideCtx();
});

document.addEventListener("keydown", (e) => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (tag === "input" || tag === "select" || tag === "textarea") {
    if (e.key === "Escape") e.target.blur();
    return;
  }
  if (e.key === "Escape") {
    if (!$("#modal").hidden) return;
    if (S.npOpen) return closeNp();
    if (S.queueOpen) return toggleQueue(false);
    hideCtx();
    if (S.q) return clearSearch();
    return;
  }
  if (e.code === "Space") {
    e.preventDefault();
    togglePlay();
  } else if (e.ctrlKey && e.code === "ArrowRight") {
    e.preventDefault();
    nextTrack(false);
  } else if (e.ctrlKey && e.code === "ArrowLeft") {
    e.preventDefault();
    prevTrack();
  } else if (e.code === "ArrowRight") {
    audio.currentTime = Math.min(audio.duration || 0, audio.currentTime + 5);
  } else if (e.code === "ArrowLeft") {
    audio.currentTime = Math.max(0, audio.currentTime - 5);
  } else if (e.code === "ArrowUp") {
    e.preventDefault();
    setVol(audio.volume + 0.05);
  } else if (e.code === "ArrowDown") {
    e.preventDefault();
    setVol(audio.volume - 0.05);
  } else if (e.key === "m" || e.key === "M") {
    audio.muted = !audio.muted;
    $("#btnMute").classList.toggle("on", audio.muted);
  } else if (e.key === "/") {
    e.preventDefault();
    $("#search").focus();
  }
});

window.addEventListener("beforeunload", () => {
  if (!S.cur) return;
  try {
    navigator.sendBeacon("/api/config",
      new Blob([JSON.stringify(Object.assign({}, S.cfg, { last_pos: audio.currentTime }))],
        { type: "application/json" }));
  } catch (e) {}
});

/* ---------------- 14. 启动 ---------------- */
async function boot() {
  const st = await api("/api/state");
  S.cfg = Object.assign(S.cfg, st.config || {});
  S.version = st.version;
  S.sort = S.cfg.sort || "artist";
  $("#sort").value = S.sort;
  S.scannedAt = st.scanned_at || 0;
  applyTheme(S.cfg.theme || "dark");

  // 支持用 #视图名 直接打开某个页面（例如 #albums / #favorites）
  const hashView = (location.hash || "").replace("#", "");
  if (["songs", "albums", "artists", "folders", "favorites", "recent"].includes(hashView)) {
    S.view = hashView;
  }

  const ud = await api("/api/userdata");
  S.user = Object.assign(S.user, ud || {});

  await loadLibrary();

  audio.volume = typeof S.cfg.volume === "number" ? S.cfg.volume : 0.75;
  $("#volFill").style.width = audio.volume * 100 + "%";
  $("#volKnob").style.left = audio.volume * 100 + "%";

  const mode = S.cfg.mode || "list";
  $("#btnShuffle").classList.toggle("on", mode === "shuffle");
  $("#btnRepeat").classList.toggle("on", mode === "single");
  $("#btnRepeat").classList.toggle("mode-single", mode === "single");

  renderSidebar();
  render();
  watchScan();
  syncPlayIcon();

  const skipClose = $("#btnSkipClose");
  if (skipClose) {
    skipClose.onclick = () => {
      S.skipDismissed = true;
      $("#skipNotice").hidden = true;
    };
  }

  // 恢复上次播放（不自动播放）
  if (S.cfg.last_id && S.map.has(S.cfg.last_id)) {
    const t = S.map.get(S.cfg.last_id);
    S.cur = t;
    S.ctx = visibleTracks();
    S.ci = S.ctx.findIndex((x) => x.id === t.id);
    audio.src = "/audio?p=" + encodeURIComponent(t.path);
    updateNowPlaying();
    markRows();
    loadLyrics(t);
    audio.addEventListener("loadedmetadata", function once() {
      audio.removeEventListener("loadedmetadata", once);
      if (S.cfg.last_pos > 1 && S.cfg.last_pos < (audio.duration || 0) - 2) {
        audio.currentTime = S.cfg.last_pos;
        paintSeek(S.cfg.last_pos / audio.duration);
      }
    });
  }

  if ((location.hash || "").replace("#", "") === "np" && S.cur) openNp();
  if ((location.hash || "").replace("#", "") === "mini") enterMini();
  if ((location.hash || "").replace("#", "") === "about") showAbout();
}

async function enterMini() {
  S.mini = true;
  document.body.classList.add("mini");
  await api("/api/window", { action: "mini" });
}

async function exitMini() {
  S.mini = false;
  document.body.classList.remove("mini");
  await api("/api/window", { action: "normal" });
}

boot().catch((e) => {
  console.error(e);
  document.body.insertAdjacentHTML(
    "beforeend",
    '<div style="position:fixed;left:50%;top:42%;transform:translateX(-50%);color:#e06c75;font-size:13px">界面加载失败：' +
      (e && e.message) + "</div>"
  );
});
