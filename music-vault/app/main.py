# -*- coding: utf-8 -*-
"""
乐库音乐播放软件（MusicVault）  V2.1.1
本地音乐库播放器：扫描指定文件夹，读取音频标签与封面，提供检索、播放、
收藏、歌单、歌词、播放队列与统计分析。

模块划分
    CONFIG/DATA   配置与用户数据（JSON 落盘）
    扫描与标签     scan_library / read_tags（mutagen）
    歌词           parse_lrc / find_lrc / load_lyrics
    HTTP 服务      Handler（静态资源、API、Range 音频流）
    窗口           WebView2 无边框窗口与迷你模式

运行：python app/main.py            正常启动（WebView2 窗口）
      python app/main.py --serve    仅启动本地服务，便于调试
"""
import os
import sys
import json
import time
import uuid
import ctypes
import threading
import hashlib
import mimetypes
import subprocess
import traceback
import webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

from mutagen import File as MFile

APP_NAME = "MusicVault"
APP_TITLE = "乐库"
APP_VERSION = "2.1.1"

IS_FROZEN = getattr(sys, "frozen", False)
if IS_FROZEN:
    RES_DIR = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)), "web")
else:
    RES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
COVER_DIR = os.path.join(DATA_DIR, "covers")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LIB_PATH = os.path.join(DATA_DIR, "library.json")
USER_PATH = os.path.join(DATA_DIR, "userdata.json")
LOG_PATH = os.path.join(DATA_DIR, "app.log")

AUDIO_EXTS = {".mp3", ".flac", ".m4a", ".wav", ".ogg", ".oga", ".opus",
              ".aac", ".aif", ".aiff", ".wma", ".ape", ".wv", ".mpc", ".alac"}
PLAYABLE_EXTS = {".mp3", ".flac", ".m4a", ".wav", ".ogg", ".oga", ".opus", ".aac", ".aif", ".aiff"}
LYRIC_EXTS = (".lrc", ".LRC", ".Lrc")

# 各客户端下载的加密/私有格式：能认出来，但标准播放器无法解码。
# 单独收集起来用于提示，否则用户只会觉得「扫不出来」。
ENCRYPTED_EXTS = {
    ".kgg": "酷狗", ".kgm": "酷狗", ".kgma": "酷狗", ".kgl": "酷狗",
    ".mflac": "QQ音乐", ".mgg": "QQ音乐", ".qmc0": "QQ音乐", ".qmc2": "QQ音乐",
    ".qmc3": "QQ音乐", ".qmcogg": "QQ音乐", ".qmcflac": "QQ音乐", ".tkm": "QQ音乐",
    ".ncm": "网易云音乐", ".uc": "网易云音乐",
    ".xm": "虾米音乐", ".tm0": "虾米音乐", ".tm2": "虾米音乐", ".tm3": "虾米音乐",
}

MIME_MAP = {
    ".mp3": "audio/mpeg", ".flac": "audio/flac", ".m4a": "audio/mp4",
    ".wav": "audio/wav", ".ogg": "audio/ogg", ".oga": "audio/ogg",
    ".opus": "audio/ogg", ".aac": "audio/aac", ".aif": "audio/aiff",
    ".aiff": "audio/aiff", ".mp4": "audio/mp4",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
}

DEFAULT_CONFIG = {
    "dirs": [],
    "volume": 0.75,
    "last_id": None,
    "last_pos": 0.0,
    "mode": "list",          # list | single | shuffle
    "sort": "artist",
    "theme": "dark",
    "show_queue": False,
}

DEFAULT_USER = {
    "favorites": [],
    "playlists": [],
    "history": [],
    "counts": {},
}

SCAN = {"running": False, "total": 0, "done": 0, "error": None, "finished_at": 0, "skipped": {}}
SCAN_LOCK = threading.Lock()
DATA_LOCK = threading.RLock()
LIB = {"tracks": [], "scanned_at": 0}
CONFIG = dict(DEFAULT_CONFIG)
USER = json.loads(json.dumps(DEFAULT_USER))
WINDOW = {"ref": None}
LYRIC_CACHE = {}


# ---------------------------------------------------------------- 基础工具
def log(msg):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        log("保存失败 %s\n%s" % (path, traceback.format_exc()))


def img_ext(data):
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:3] == b"GIF":
        return "gif"
    if data[:2] == b"BM":
        return "bmp"
    return "jpg"


# ---------------------------------------------------------------- 标签读取
def read_tags_and_info(path):
    """读取标签与时长，返回 (dict, 秒)"""
    tags = {}
    duration = 0.0
    try:
        audio = MFile(path, easy=True)
        if audio is None:
            return tags, duration
        info = getattr(audio, "info", None)
        if info is not None:
            duration = float(getattr(info, "length", 0) or 0)
        t = getattr(audio, "tags", None) or {}

        def first(key):
            try:
                v = t.get(key)
                if not v:
                    return ""
                if isinstance(v, (list, tuple)):
                    return str(v[0]).strip()
                return str(v).strip()
            except Exception:
                return ""

        tags["title"] = first("title")
        tags["artist"] = first("artist")
        tags["album"] = first("album")
        tags["albumartist"] = first("albumartist")
        tags["track"] = first("tracknumber").split("/")[0]
        year = first("date") or first("year")
        tags["year"] = year[:4] if year else ""
        tags["genre"] = first("genre")
    except Exception:
        pass
    return tags, duration


def read_cover_bytes(path):
    """按 ID3 / FLAC / MP4 三种容器分别取封面"""
    try:
        audio = MFile(path)
        if audio is None:
            return None
        tags = getattr(audio, "tags", None)
        if tags is not None:
            try:
                for key in list(tags.keys()):
                    # APIC 是 ID3v2.3/2.4，PIC 是老 ID3v2.2 的写法，两种都认
                    if str(key).upper().startswith(("APIC", "PIC")):
                        data = getattr(tags[key], "data", None)
                        if data:
                            return bytes(data)
            except Exception:
                pass
            try:
                if "covr" in tags:
                    return bytes(tags["covr"][0])
            except Exception:
                pass
        pics = getattr(audio, "pictures", None)
        if pics:
            try:
                return bytes(pics[0].data)
            except Exception:
                pass
    except Exception:
        pass
    return None


def guess_from_name(filename):
    """从文件名猜 (歌名, 歌手)：歌手 - 歌名 / 01 - 歌名 - 歌手 / 01.歌名 / 纯歌名"""
    import re

    base = os.path.splitext(filename)[0].strip()
    base = re.sub(r"[\(（\[【].*?[\)）\]】]", " ", base).strip()
    parts = [p.strip() for p in re.split(r"\s*[-–—_]\s*", base) if p.strip()]

    if len(parts) >= 3 and parts[0].isdigit():
        return " - ".join(parts[1:-1]), parts[-1]
    if len(parts) >= 2 and parts[0].isdigit():
        return " - ".join(parts[1:]), ""
    if len(parts) >= 2:
        return " - ".join(parts[1:]), parts[0]

    title = re.sub(r"^[\s\-_\.]*\d{1,3}[\s\.\-_、]*", "", base).strip()
    return title or base, ""


def save_cover(data, key):
    try:
        os.makedirs(COVER_DIR, exist_ok=True)
        name = "%s.%s" % (key, img_ext(data[:16]))
        full = os.path.join(COVER_DIR, name)
        if not os.path.exists(full):
            with open(full, "wb") as f:
                f.write(data)
        return name
    except Exception:
        return None


# ---------------------------------------------------------------- 歌曲对象
def build_track(path, st):
    ext = os.path.splitext(path)[1].lower()
    name = os.path.basename(path)
    tid = hashlib.md5(path.encode("utf-8", "ignore")).hexdigest()[:14]
    tags, duration = read_tags_and_info(path)
    g_title, g_artist = guess_from_name(name)

    parent = os.path.dirname(path)
    roots = {os.path.normcase(os.path.realpath(d)) for d in (CONFIG.get("dirs") or [])}
    is_root = os.path.normcase(os.path.realpath(parent)) in roots
    folder_name = "音乐库根目录" if is_root else (os.path.basename(parent) or "根目录")

    title = tags.get("title") or g_title or name
    artist = tags.get("artist") or g_artist or "未知歌手"
    album = tags.get("album") or ("" if is_root else folder_name) or "未分类专辑"

    cover_key = None
    if st.st_size > 0:
        cdata = read_cover_bytes(path)
        if cdata:
            # 用图片内容哈希命名：同一张专辑封面只存一份，换封面也会自动更新
            cover_key = save_cover(cdata, hashlib.md5(cdata).hexdigest()[:16])

    try:
        track_no = int(str(tags.get("track") or "0").strip() or 0)
    except Exception:
        track_no = 0

    return {
        "id": tid,
        "path": path,
        "name": name,
        "title": title,
        "artist": artist,
        "album": album,
        "albumartist": tags.get("albumartist") or artist,
        "track": track_no,
        "year": tags.get("year") or "",
        "genre": tags.get("genre") or "",
        "duration": round(duration, 2),
        "size": st.st_size,
        "mtime": int(st.st_mtime),
        "cover": cover_key,
        "folder": folder_name,
        "ext": ext.lstrip("."),
        "playable": ext in PLAYABLE_EXTS,
        "tagged": bool(tags.get("title") or tags.get("artist")),
    }


# ---------------------------------------------------------------- 扫描
def scan_files(dirs):
    """遍历目录，返回 (可解析的音频文件列表, {被跳过的加密格式: 数量})

    以前这里只 yield 认识的音频扩展名，其它文件全部静默丢弃，用户只知道
    「歌没进来」却看不到原因。现在把客户端加密格式单独统计出来，交给界面提示。
    """
    skip = {"$recycle.bin", "system volume information", "node_modules", "__pycache__"}
    audio, encrypted, other = [], {}, {}
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        for root, subdirs, files in os.walk(d):
            subdirs[:] = [s for s in subdirs if not s.startswith(".") and s.lower() not in skip]
            for fn in files:
                ext = os.path.splitext(fn)[1].lower()
                if ext in AUDIO_EXTS:
                    audio.append(os.path.join(root, fn))
                elif ext in ENCRYPTED_EXTS:
                    encrypted[ext] = encrypted.get(ext, 0) + 1
    return audio, encrypted


def cleanup_covers(tracks):
    """删掉没有任何歌曲引用的封面缓存，避免越积越多"""
    try:
        used = {t.get("cover") for t in tracks if t.get("cover")}
        if not os.path.isdir(COVER_DIR):
            return 0
        removed = 0
        for fn in os.listdir(COVER_DIR):
            if fn not in used:
                try:
                    os.remove(os.path.join(COVER_DIR, fn))
                    removed += 1
                except OSError:
                    pass
        return removed
    except Exception:
        return 0


def cover_alive(track):
    """缓存里记录的封面文件是否还在（被清理过就要重新提取）"""
    key = track.get("cover")
    if not key:
        return True
    return os.path.isfile(os.path.join(COVER_DIR, key))


def scan_library(dirs):
    """扫描目录，未变化的文件复用缓存结果"""
    old = {}
    for t in LIB.get("tracks", []):
        if t.get("path"):
            old[os.path.normcase(t["path"])] = t
    if os.path.isfile(LIB_PATH):
        for t in (load_json(LIB_PATH, {}) or {}).get("tracks", []):
            if t.get("path"):
                old.setdefault(os.path.normcase(t["path"]), t)

    files, encrypted = scan_files(dirs)
    with SCAN_LOCK:
        SCAN.update(running=True, total=len(files), done=0, error=None,
                    finished_at=0, skipped=encrypted)

    tracks = []
    try:
        for i, path in enumerate(files):
            try:
                st = os.stat(path)
                prev = old.get(os.path.normcase(path))
                if (prev and prev.get("size") == st.st_size
                        and prev.get("mtime") == int(st.st_mtime)
                        and cover_alive(prev)):
                    tracks.append(prev)
                else:
                    tracks.append(build_track(path, st))
            except Exception:
                log("跳过 %s\n%s" % (path, traceback.format_exc()))
            with SCAN_LOCK:
                SCAN["done"] = i + 1
    finally:
        tracks.sort(key=lambda t: (t["artist"].lower(), t["album"].lower(),
                                   t["track"] or 999, t["title"].lower()))
        with DATA_LOCK:
            LIB["tracks"] = tracks
            LIB["scanned_at"] = int(time.time())
            LIB["dirs"] = list(dirs)
            # 记住被跳过的加密格式，界面上要提示，不能静默丢弃
            LIB["skipped"] = encrypted
        save_json(LIB_PATH, LIB)
        cleanup_covers(tracks)
        with SCAN_LOCK:
            SCAN.update(running=False, finished_at=int(time.time()))
        if encrypted:
            log("扫描完成，共 %d 首；跳过加密格式 %s" % (
                len(tracks), ", ".join("%s×%d" % (k, v) for k, v in sorted(encrypted.items()))))
        else:
            log("扫描完成，共 %d 首" % len(tracks))
    return tracks


def start_scan():
    with SCAN_LOCK:
        if SCAN["running"]:
            return False
        SCAN.update(running=True, total=0, done=0, error=None, finished_at=0)
    dirs = list(CONFIG.get("dirs") or [])
    if not dirs:
        with SCAN_LOCK:
            SCAN.update(running=False, total=0, done=0, finished_at=int(time.time()))
        return False
    threading.Thread(target=lambda: scan_library(dirs), daemon=True).start()
    return True


# ---------------------------------------------------------------- 歌词
def parse_lrc(text, allow_plain=False):
    """把 lrc 文本解析为 [{t: 秒, text: 歌词}]

    allow_plain=True 时，没有时间轴的纯文本也按逐行歌词返回（t=0，前端静态展示）
    """
    import re

    lines = []
    plain = []
    for raw in (text or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        tags = re.findall(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]", raw)
        content = re.sub(r"\[[^\]]*\]", "", raw).strip()
        if not tags:
            # [ti:] [ar:] [by:] 之类的元信息行不算歌词
            if not (s.startswith("[") and s.endswith("]")):
                plain.append(s)
            continue
        if not content:
            continue
        for m, sec, ms in tags:
            frac = 0.0
            if ms:
                frac = int(ms) / (1000.0 if len(ms) == 3 else 100.0)
            t = int(m) * 60 + int(sec) + frac
            lines.append({"t": round(t, 2), "text": content})

    if lines:
        lines.sort(key=lambda x: x["t"])
        return lines
    if allow_plain and plain:
        return [{"t": 0.0, "text": x} for x in plain]
    return []


def read_embedded_lyrics(path):
    try:
        audio = MFile(path)
        if audio is None:
            return ""
        tags = getattr(audio, "tags", None)
        if not tags:
            return ""
        for key in ("USLT::eng", "USLT::chi", "USLT::zho"):
            try:
                if key in tags:
                    return str(tags[key].text)
            except Exception:
                pass
        for key in list(tags.keys()):
            if str(key).upper().startswith("USLT"):
                try:
                    return str(tags[key].text)
                except Exception:
                    pass
        for key in ("lyrics", "\xa9lyr"):
            try:
                v = tags.get(key)
                if v:
                    return str(v[0]) if isinstance(v, (list, tuple)) else str(v)
            except Exception:
                pass
    except Exception:
        pass
    return ""


def _norm_name(s):
    """文件名归一化：去序号前缀、括号内容、空格与常见分隔符，统一小写。

    这样「01. 晴天 (Live)」「晴天－周杰伦」都能落到可比较的形态上。
    """
    import re

    s = re.sub(r"[\(（\[【].*?[\)）\]】]", "", s or "")
    s = re.sub(r"^[\s\-_.]*\d{1,3}[\s.\-_、]*", "", s)
    s = re.sub(r"[\s\u3000._\-–—－~、·'\"“”]+", "", s)
    return s.lower()


def _name_tokens(s):
    """按分隔符切成片段集合：「晴天 - 周杰伦」→ {'晴天', '周杰伦'}"""
    import re

    out = set()
    for part in re.split(r"\s*[-–—－]\s*", s or ""):
        n = _norm_name(part)
        if n:
            out.add(n)
    return out


def _lrc_index(folder):
    """目录下的歌词文件索引：{完整路径: 文件名主干}，.lrc 优先于 .txt"""
    idx = {}
    try:
        files = sorted(os.listdir(folder))
    except OSError:
        return idx
    for want in (".lrc", ".txt"):
        for fn in files:
            stem, ext = os.path.splitext(fn)
            if ext.lower() == want:
                full = os.path.join(folder, fn)
                if full not in idx:
                    idx[full] = stem.strip()
    return idx


def find_lrc(path, title=""):
    """找歌词：同目录优先，其次 lyrics / 歌词 子目录。

    匹配顺序（越靠前越可信）：
      1. 归一化后完全相同   「晴天 - 周杰伦」=「01. 晴天－周杰伦」
      2. 片段集合完全相同   「周杰伦 - 晴天」↔「晴天 - 周杰伦」
      3. 片段有交集且重合度高「晴天」↔「晴天 - 周杰伦」
    以前只判断「互为前缀」，会把「晴天」配到「晴天娃娃」、把「一直很安静」
    配到「一直很安静（伴奏）」，现在按片段算重合度，不再乱配。
    """
    import re

    base = os.path.dirname(path)
    if not os.path.isdir(base):
        return None

    folders = [base]
    for sub in ("lyrics", "Lyrics", "歌词", "lrc", "LRC"):
        p = os.path.join(base, sub)
        if os.path.isdir(p):
            folders.append(p)

    stem = os.path.splitext(os.path.basename(path))[0].strip()
    stem_names = [stem]
    no_idx = re.sub(r"^[\s\-_\.]*\d{1,3}[\s\.\-_、]*", "", stem).strip()
    if no_idx and no_idx not in stem_names:
        stem_names.append(no_idx)

    names = list(stem_names)
    if title and title.strip() and title.strip() not in names:
        names.append(title.strip())

    # 精确比对只用「文件名本身」的形态；单个歌名只参与片段打分，
    # 否则「晴天.mp3」会把「晴天（伴奏）.lrc」当成精确命中
    stem_norm = {n for n in (_norm_name(x) for x in stem_names) if n}
    want_tokens = set()
    for n in names:
        want_tokens |= _name_tokens(n)

    best, best_score = None, 0.0
    for folder in folders:
        entries = _lrc_index(folder)
        if not entries:
            continue
        # 1) 归一化后完全一致：片段也对得上的优先，其次取名字最短的
        exact = [(full, s) for full, s in entries.items()
                 if _norm_name(s) and _norm_name(s) in stem_norm]
        if exact:
            return min(exact, key=lambda x: (0 if _name_tokens(x[1]) == want_tokens else 1,
                                             len(_name_tokens(x[1]) ^ want_tokens),
                                             len(x[1])))[0]
        # 2) / 3) 按片段重合度挑最像的
        for full, lrc_stem in entries.items():
            toks = _name_tokens(lrc_stem)
            if not toks:
                continue
            common = toks & want_tokens
            if not common:
                continue
            score = len(common) / float(len(toks | want_tokens))
            if toks == want_tokens:
                score += 0.5
            if score > best_score:
                best, best_score = full, score
    return best if best_score >= 0.5 else None


def load_lyrics(track):
    path = track.get("path") or ""
    cand = find_lrc(path, track.get("title") or "")
    try:
        lrc_mtime = int(os.path.getmtime(cand)) if cand else 0
    except OSError:
        lrc_mtime = 0

    # 缓存键带上歌词文件本身，补了 / 改了 .lrc 立刻生效
    key = (path, track.get("mtime"), cand, lrc_mtime)
    if key in LYRIC_CACHE:
        return LYRIC_CACHE[key]

    result = {"lines": [], "source": None, "static": False, "title": track.get("title")}
    if cand:
        try:
            raw = ""
            for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030", "utf-16"):
                try:
                    with open(cand, "r", encoding=enc) as f:
                        raw = f.read()
                    break
                except UnicodeDecodeError:
                    continue
            lines = parse_lrc(raw, allow_plain=True)
            if lines:
                static = all(ln["t"] <= 0 for ln in lines)
                src = "text" if static else ("txt" if cand.lower().endswith(".txt") else "lrc")
                result = {"lines": lines, "source": src, "static": static,
                          "title": track.get("title"), "file": os.path.basename(cand)}
        except Exception:
            log("读取歌词失败 %s\n%s" % (cand, traceback.format_exc()))

    if not result["lines"]:
        embedded = read_embedded_lyrics(path)
        lines = parse_lrc(embedded)
        if lines:
            result = {"lines": lines, "source": "tag", "static": False,
                      "title": track.get("title")}

    # 只有真正读到歌词才缓存，否则后来补上 .lrc 得重启才生效
    if result["lines"]:
        if len(LYRIC_CACHE) > 200:
            LYRIC_CACHE.clear()
        LYRIC_CACHE[key] = result
    return result


# ---------------------------------------------------------------- 用户数据
def save_user():
    with DATA_LOCK:
        save_json(USER_PATH, USER)


def touch_play(tid):
    now = int(time.time())
    with DATA_LOCK:
        hist = USER.setdefault("history", [])
        hist.insert(0, {"id": tid, "at": now})
        # 同一首歌短时间内不重复记
        seen, clean = set(), []
        for h in hist:
            if h["id"] in seen:
                continue
            seen.add(h["id"])
            clean.append(h)
        USER["history"] = clean[:300]
        counts = USER.setdefault("counts", {})
        counts[tid] = int(counts.get(tid, 0)) + 1
    save_user()


def stats():
    with DATA_LOCK:
        tracks = list(LIB.get("tracks", []))
        folders = {t["folder"] for t in tracks}
        artists = {t["artist"] for t in tracks}
        albums = {(t["album"], t["albumartist"]) for t in tracks}
        total = sum(t.get("duration") or 0 for t in tracks)
        return {
            "tracks": len(tracks),
            "artists": len(artists),
            "albums": len(albums),
            "folders": len(folders),
            "duration": int(total),
            "favorites": len(USER.get("favorites", [])),
            "playlists": len(USER.get("playlists", [])),
            "scanned_at": LIB.get("scanned_at", 0),
            "size": sum(t.get("size") or 0 for t in tracks),
            "version": APP_VERSION,
        }


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "MusicVault/2.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # ---------- 响应工具 ----------
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def send_file(self, path, ctype=None, cache=True):
        try:
            size = os.path.getsize(path)
        except OSError:
            self.send_json({"error": "not found"}, 404)
            return
        ctype = (ctype or MIME_MAP.get(os.path.splitext(path)[1].lower())
                 or mimetypes.guess_type(path)[0] or "application/octet-stream")
        ctype = ctype.replace("text/javascript", "application/javascript")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Accept-Ranges", "bytes")
        if cache:
            self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except Exception:
            pass

    def read_json_body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return {}

    # ---------- GET ----------
    def do_GET(self):
        u = urlparse(self.path)
        p = unquote(u.path)
        qs = parse_qs(u.query)

        if p in ("/", "/index.html"):
            self.send_file(os.path.join(RES_DIR, "index.html"), "text/html; charset=utf-8", cache=False)
        elif p.startswith("/static/"):
            name = os.path.basename(p[len("/static/"):])
            full = os.path.join(RES_DIR, name)
            if os.path.isfile(full):
                self.send_file(full, cache=False)
            else:
                self.send_json({"error": "not found"}, 404)
        elif p == "/api/library":
            self.send_json({"tracks": LIB.get("tracks", []), "scanned_at": LIB.get("scanned_at", 0),
                            "skipped": LIB.get("skipped", {})})
        elif p == "/api/userdata":
            with DATA_LOCK:
                self.send_json(USER)
        elif p == "/api/state":
            with DATA_LOCK:
                self.send_json({
                    "config": CONFIG, "scan": dict(SCAN),
                    "count": len(LIB.get("tracks", [])),
                    "scanned_at": LIB.get("scanned_at", 0),
                    "skipped": LIB.get("skipped", {}),
                    "version": APP_VERSION,
                })
        elif p == "/api/status":
            with SCAN_LOCK:
                self.send_json(dict(SCAN))
        elif p == "/api/stats":
            self.send_json(stats())
        elif p == "/api/lyrics":
            tid = qs.get("id", [""])[0]
            track = next((t for t in LIB.get("tracks", []) if t["id"] == tid), None)
            if not track:
                self.send_json({"lines": [], "source": None, "error": "no track"}, 404)
            else:
                self.send_json(load_lyrics(track))
        elif p.startswith("/cover/"):
            name = os.path.basename(p[len("/cover/"):])
            full = os.path.join(COVER_DIR, name)
            if os.path.isfile(full):
                self.send_file(full)
            else:
                self.send_json({"error": "no cover"}, 404)
        elif p == "/audio":
            self.stream_audio(qs.get("p", [""])[0])
        else:
            self.send_json({"error": "not found"}, 404)

    def stream_audio(self, path):
        if not path or not allowed_path(path):
            self.send_json({"error": "forbidden"}, 403)
            return
        try:
            size = os.path.getsize(path)
        except OSError:
            self.send_json({"error": "not found"}, 404)
            return
        ctype = (MIME_MAP.get(os.path.splitext(path)[1].lower())
                 or mimetypes.guess_type(path)[0] or "application/octet-stream")
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        partial = False
        if rng and rng.startswith("bytes="):
            try:
                spec = rng[6:].split(",")[0].strip()
                a, _, b = spec.partition("-")
                if a:
                    start = int(a)
                    if b:
                        end = min(int(b), size - 1)
                elif b:
                    start = max(0, size - int(b))
                start = max(0, min(start, size - 1))
                partial = True
            except Exception:
                start, end = 0, size - 1
                partial = False
        length = end - start + 1
        try:
            f = open(path, "rb")
        except OSError:
            self.send_json({"error": "not found"}, 404)
            return
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if partial:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        try:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
        except Exception:
            pass
        finally:
            try:
                f.close()
            except Exception:
                pass

    # ---------- POST ----------
    def do_POST(self):
        p = urlparse(self.path).path
        body = self.read_json_body()

        if p == "/api/config":
            for k in ("volume", "last_id", "last_pos", "mode", "sort", "theme", "show_queue"):
                if k in body:
                    CONFIG[k] = body[k]
            save_json(CONFIG_PATH, CONFIG)
            self.send_json({"ok": True})

        elif p == "/api/dirs":
            dirs = [d for d in (body.get("dirs") or []) if isinstance(d, str)]
            seen, clean = set(), []
            for d in dirs:
                key = os.path.normcase(os.path.abspath(d))
                if key in seen:
                    continue
                seen.add(key)
                clean.append(d)
            CONFIG["dirs"] = clean
            save_json(CONFIG_PATH, CONFIG)
            start_scan()
            self.send_json({"ok": True, "dirs": clean})

        elif p == "/api/rescan":
            self.send_json({"ok": True, "started": start_scan()})

        elif p == "/api/pick_folder":
            self.send_json({"dir": choose_folder()})

        elif p == "/api/fav":
            tid = body.get("id")
            on = bool(body.get("on"))
            with DATA_LOCK:
                favs = USER.setdefault("favorites", [])
                if on and tid not in favs:
                    favs.insert(0, tid)
                elif not on and tid in favs:
                    favs.remove(tid)
                total = len(favs)
            save_user()
            self.send_json({"ok": True, "favorites": USER["favorites"]})

        elif p == "/api/play":
            tid = body.get("id")
            if tid:
                touch_play(tid)
            self.send_json({"ok": True})

        elif p == "/api/playlist":
            self.handle_playlist(body)

        elif p == "/api/window":
            ok = set_window_mode(body.get("action"))
            self.send_json({"ok": ok})

        elif p == "/api/win":
            self.send_json({"ok": win_action(body.get("action"))})

        elif p == "/api/reveal":
            target = body.get("path") or ""
            ok = False
            try:
                if target and allowed_path(target):
                    subprocess.Popen(["explorer", "/select,", os.path.normpath(target)])
                    ok = True
            except Exception:
                log("打开文件夹失败\n%s" % traceback.format_exc())
            self.send_json({"ok": ok})

        else:
            self.send_json({"error": "not found"}, 404)

    def handle_playlist(self, body):
        action = body.get("action")
        pid = body.get("id")
        with DATA_LOCK:
            lists = USER.setdefault("playlists", [])
            target = next((x for x in lists if x["id"] == pid), None)

            if action == "create":
                name = (body.get("name") or "").strip() or "新建歌单"
                new = {"id": uuid.uuid4().hex[:10], "name": name[:40],
                       "trackIds": [], "created": int(time.time())}
                lists.append(new)
                result = new
            elif action == "rename" and target:
                name = (body.get("name") or "").strip()
                if name:
                    target["name"] = name[:40]
                result = target
            elif action == "delete" and target:
                lists.remove(target)
                result = {"id": pid}
            elif action == "add" and target:
                tid = body.get("trackId")
                if tid and tid not in target["trackIds"]:
                    target["trackIds"].append(tid)
                result = target
            elif action == "remove" and target:
                tid = body.get("trackId")
                if tid in target["trackIds"]:
                    target["trackIds"].remove(tid)
                result = target
            else:
                result = None

            playlists = [dict(x) for x in lists]
        save_user()
        self.send_json({"ok": result is not None, "result": result, "playlists": playlists})


def allowed_path(path):
    """只允许读取配置过的音乐目录内的文件"""
    try:
        real = os.path.normcase(os.path.realpath(path))
        for d in CONFIG.get("dirs") or []:
            base = os.path.normcase(os.path.realpath(d))
            if real == base or real.startswith(base + os.sep):
                return os.path.isfile(real)
    except Exception:
        return False
    return False


def get_form():
    w = WINDOW.get("ref")
    if w is None:
        return None
    try:
        from webview.platforms import winforms
        return winforms.BrowserView.instances.get(w.uid)
    except Exception:
        return None


def prepare_frameless():
    """去掉系统标题栏后，把可缩放边框加回来，保证还能拉伸窗口"""
    try:
        form = get_form()
        if form is None:
            return False
        hwnd = int(form.Handle.ToInt64())
        WINDOW["hwnd"] = hwnd
        GWL_STYLE = -16
        WS_THICKFRAME = 0x00040000
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_STYLE, style | WS_THICKFRAME)
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020)
        # 让窗口有系统阴影，去掉标题栏后不至于显得漂浮
        class MARGINS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int),
                        ("t", ctypes.c_int), ("b", ctypes.c_int)]
        m = MARGINS(1, 1, 1, 1)
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
        return True
    except Exception:
        log("无边框处理失败\n%s" % traceback.format_exc())
    return False


def win_action(action):
    """自定义标题栏用：拖动 / 最小化 / 最大化 / 关闭。
    只用 Win32 消息，不碰 .NET 对象 —— 跨线程访问窗体属性会死锁。"""
    try:
        hwnd = WINDOW.get("hwnd")
        if not hwnd:
            return False
        u = ctypes.windll.user32
        if action == "drag":
            u.ReleaseCapture()
            u.SendMessageW(hwnd, 0x00A1, 2, 0)          # WM_NCLBUTTONDOWN / HTCAPTION
        elif action == "min":
            u.ShowWindow(hwnd, 6)                        # SW_MINIMIZE
        elif action == "max":
            u.ShowWindow(hwnd, 9 if u.IsZoomed(hwnd) else 3)  # SW_RESTORE / SW_MAXIMIZE
        elif action == "close":
            u.PostMessageW(hwnd, 0x0010, 0, 0)            # WM_CLOSE
        return True
    except Exception:
        log("窗口操作失败 %s\n%s" % (action, traceback.format_exc()))
    return False


def set_window_mode(action):
    """迷你 / 普通模式切换。窗体的 MinimumSize 会卡住缩小，需要先放开"""
    w = WINDOW.get("ref")
    if w is None:
        return False
    try:
        from webview.platforms import winforms
        form = winforms.BrowserView.instances.get(w.uid)
        import clr  # noqa: F401
        from System.Drawing import Size

        if action == "mini":
            if form is not None:
                form.MinimumSize = Size(400, 120)
            w.resize(432, 154)
        elif action == "normal":
            w.resize(1240, 800)
            if form is not None:
                form.MinimumSize = Size(880, 600)
        return True
    except Exception:
        log("调整窗口失败\n%s" % traceback.format_exc())
    return False


def choose_folder():
    """调用系统文件夹选择框（不依赖 tkinter）"""
    try:
        import tempfile
        out = os.path.join(tempfile.gettempdir(), "musicvault_pick.txt")
        if os.path.exists(out):
            try:
                os.remove(out)
            except OSError:
                pass
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms | Out-Null\n"
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog\n"
            "$d.Description = '选择你的音乐文件夹'\n"
            "$d.ShowNewFolderButton = $false\n"
            "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {\n"
            "  [System.IO.File]::WriteAllText('%s', $d.SelectedPath, [System.Text.Encoding]::UTF8)\n"
            "}\n" % out.replace("'", "''")
        )
        subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps],
                       capture_output=True, timeout=300,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if os.path.exists(out):
            with open(out, "r", encoding="utf-8-sig") as f:
                picked = f.read().strip()
            try:
                os.remove(out)
            except OSError:
                pass
            return picked or None
    except Exception:
        log("选择文件夹失败\n%s" % traceback.format_exc())
    return None


def main():
    global CONFIG, LIB, USER
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(COVER_DIR, exist_ok=True)

    CONFIG = dict(DEFAULT_CONFIG)
    CONFIG.update(load_json(CONFIG_PATH, {}) or {})
    cached = load_json(LIB_PATH, {}) or {}
    LIB = {"tracks": cached.get("tracks", []), "scanned_at": cached.get("scanned_at", 0)}
    USER = json.loads(json.dumps(DEFAULT_USER))
    USER.update(load_json(USER_PATH, {}) or {})

    if "--selftest" in sys.argv:
        idx = sys.argv.index("--selftest")
        dirs = sys.argv[idx + 1:] or CONFIG.get("dirs") or []
        CONFIG["dirs"] = dirs
        t0 = time.time()
        tracks = scan_library(dirs)
        print(json.dumps({"count": len(tracks), "seconds": round(time.time() - t0, 2),
                          "sample": tracks[:3]}, ensure_ascii=False, indent=2))
        return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/" % port
    log("服务启动 %s，库内 %d 首" % (url, len(LIB["tracks"])))

    if CONFIG.get("dirs"):
        start_scan()

    if "--serve" in sys.argv:
        print(url, flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return

    try:
        import webview
        window = webview.create_window(
            "%s v%s" % (APP_TITLE, APP_VERSION), url,
            width=1240, height=800, min_size=(880, 600),
            background_color="#0a0f16",
            text_select=False,
            frameless=True,
        )
        WINDOW["ref"] = window

        def on_loaded():
            prepare_frameless()

        try:
            window.events.loaded += on_loaded
        except Exception:
            threading.Timer(1.5, on_loaded).start()

        webview.start(debug=False, private_mode=False)
    except Exception:
        log("窗口启动失败，改用系统浏览器\n%s" % traceback.format_exc())
        webbrowser.open(url)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
