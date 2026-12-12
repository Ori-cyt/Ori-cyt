# -*- coding: utf-8 -*-
"""
乐库 · 歌曲下载工具（千千音乐 / 太合音乐）
=========================================

在原脚本基础上重写：把「歌名 / 歌手 / 专辑 / 封面 / 歌词」一起下下来，
并且把封面和歌词**写进 mp3 文件本身**（ID3 标签），这样换任何播放器
都能直接看到封面和滚动歌词，不用再拖一堆零散文件。

支持两种网址 + 一种批量补齐
------------------------------
A) 千千音乐（太合）的 tracklink 请求网址 —— 音频 + 封面 + 歌词，全套下载。
B) 歌曲宝的歌曲页 https://www.gequbao.com/music/4190 —— 只取封面 + 歌词，
   不碰它的音频（那个要加密 play_id，属于站点的防抓措施）。
   拿到的封面和歌词会单独存成 .jpg / .lrc；如果 out 目录里已经有同名的
   mp3，会顺手把封面和歌词写进它的 ID3 标签，一条命令就补齐了。
C) --fill 批量补齐：直接对一个目录（或 --fill auto 读「乐库」启动器的
   扫描目录）里的所有音频动手，按每首歌自己的标签去歌曲宝搜同名歌，
   挑最像的那条，把封面和歌词写回文件，并在旁边放一份同名 .lrc。
   启动器扫的就是这些文件，所以跑完重开启动器就能看到封面和滚动歌词。

用法
----
1) 把请求网址一行一个粘到同目录的「歌曲列表.txt」里，然后：

       python 音乐.py

2) 也可以直接在命令行给网址：

       python 音乐.py "https://music.taihe.com/v1/song/tracklink?sign=...&TSID=..."
       python 音乐.py "https://www.gequbao.com/music/4190" --mp3 "D:/music/稻香 - 周杰伦.mp3"

3) 批量补齐（最常用）：

       python 音乐.py --fill "D:/music"            补齐整个目录
       python 音乐.py --fill auto                  自动读启动器的音乐目录
       python 音乐.py --fill auto --dry-run        只看匹配到哪首，不写文件

4) 常用参数：

       --out D:/music      指定保存目录（默认是脚本旁边的「下载」文件夹）
       --force             已存在同名文件时覆盖 / 已有封面歌词也重写
       --no-lrc            不额外另存 .lrc（只写进 mp3 标签）
       --no-tag            不写 mp3 标签（只存文件）

关于那个 sign
-------------
网址里的 sign 是和「歌曲 + 时间戳」绑定的，等于一次性的通行证：
换一首歌、或者隔天再用，都得重新从浏览器里复制一次网址。
所以本工具支持一次粘很多行，批量跑完。

依赖：requests、mutagen
      pip install requests mutagen
"""

import os
import re
import io
import sys
import json
import time
import html as html_mod
import argparse
from urllib.parse import urlparse, quote

import requests

try:
    from mutagen.id3 import ID3, TIT2, TPE1, TALB, APIC, USLT, TLEN, TRCK
    from mutagen.mp3 import MP3
    HAVE_MUTAGEN = True
except ImportError:  # 没装 mutagen 时降级：只下载文件，不写标签
    HAVE_MUTAGEN = False


# ---------------------------------------------------------------- 配置
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(BASE_DIR, "下载")
LIST_FILE = os.path.join(BASE_DIR, "歌曲列表.txt")

API_HOST = "https://music.taihe.com"
APPID = "16073360"

# 歌曲宝的歌曲页，形如 https://www.gequbao.com/music/4190
GEQUBAO_HOSTS = ("gequbao.com", "www.gequbao.com")

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"),
    "Referer": "https://music.taihe.com/",
}

TIMEOUT = (10, 60)      # (连接, 读取) 秒
RETRIES = 3
CHUNK = 64 * 1024


# ---------------------------------------------------------------- 小工具
def human_size(n):
    if not n:
        return "?"
    if n < 1024 * 1024:
        return "%.0f KB" % (n / 1024)
    return "%.1f MB" % (n / 1024 / 1024)


def safe_name(name, fallback="未命名"):
    """把歌名/歌手变成 Windows 能用的文件名。

    原脚本直接把歌名拼进文件名，歌名里只要有 / : * ? " < > | 就会直接报错，
    这几类字符在 Windows 上是非法的，另外结尾的点和空格也要去掉。
    """
    name = (name or "").strip()
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)
    name = name.replace("\u3000", " ").strip(" .")
    if not name:
        name = fallback

    # 按字节截断：Windows 单个文件名上限 255 字节，一个汉字占 3 字节，
    # 所以不能按字符数截。留出 " - 歌手"、".mp3" 的余量。
    raw = name.encode("utf-8")
    if len(raw) > 180:
        name = raw[:180].decode("utf-8", "ignore").strip(" .") or fallback

    # CON / PRN / NUL / COM1 这类是 Windows 设备名，不能当文件名
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", name):
        name += "_"
    return name


def sniff_image_ext(data):
    """按文件头判断图片真实格式。原脚本一律存 .png，但接口给的通常是 jpg。"""
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png", "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return ".jpg", "image/jpeg"


def looks_like_audio(path):
    """粗略校验下下来的是不是音频，防止把 403 页面的 HTML 存成 .mp3。"""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return False
    if head[:3] == b"ID3":
        return True
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        return True
    if head[:4] == b"fLaC":
        return True
    return False


def shrink_cover(data, mime, max_side=900, quality=88):
    """压缩封面。

    接口给的封面常常是一两千像素、好几 MB 的大图，塞进 mp3 会让文件翻倍。
    缩到 900 像素、JPEG 质量 88 后通常只有一百多 KB，肉眼看不出差别。
    没装 Pillow 就原样返回，不影响功能。
    """
    try:
        from PIL import Image
    except ImportError:
        return data, mime
    try:
        im = Image.open(io.BytesIO(data))
        im = im.convert("RGB")
        if max(im.size) > max_side:
            im.thumbnail((max_side, max_side), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=quality, optimize=True)
        out = buf.getvalue()
        if 0 < len(out) < len(data):
            return out, "image/jpeg"
    except Exception:                               # noqa: BLE001
        pass
    return data, mime


def decode_text(raw):
    """歌词解码：先按 UTF-8，再退到 GB18030。

    原脚本用 response.text，requests 对没有 charset 的 text/* 会按
    ISO-8859-1 解码，中文歌词直接变乱码。
    """
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------- 网络
def get_json(url):
    """带重试的 GET，并把接口的错误码翻译成人话。"""
    last = None
    for i in range(RETRIES):
        try:
            r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            r.raise_for_status()
            break
        except requests.RequestException as e:
            last = e
            if i == RETRIES - 1:
                raise RuntimeError("请求接口失败：%s" % e)
            time.sleep(1 + i)

    try:
        js = r.json()
    except ValueError:
        raise RuntimeError("接口返回的不是 JSON（可能被拦截了）：%s" % r.text[:120])

    if not js.get("state"):
        errno = js.get("errno")
        msg = js.get("errmsg") or ""
        if errno == 22001:
            raise RuntimeError(
                "签名失效（errno 22001）。sign 和歌曲、时间戳是绑定的，"
                "请在浏览器里重新复制一次这个歌曲的请求网址。")
        raise RuntimeError("接口报错 errno=%s %s" % (errno, msg))

    data = js.get("data")
    if not isinstance(data, dict) or not data:
        raise RuntimeError("接口没有返回歌曲信息（可能已下架或地区限制）")
    return data


def download(url, dest, label="文件", expect_size=0):
    """流式下载到 .part 再改名。

    原脚本 requests.get() 不带 stream，整个文件先塞进内存；中途失败还会留下
    一个半截文件，看起来像下载成功了。
    """
    tmp = dest + ".part"
    last = None
    for attempt in range(RETRIES):
        try:
            with requests.get(url, headers=HEADERS, timeout=TIMEOUT, stream=True) as r:
                r.raise_for_status()
                total = int(r.headers.get("Content-Length") or 0)
                got = 0
                t0 = time.time()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(CHUNK):
                        if not chunk:
                            continue
                        f.write(chunk)
                        got += len(chunk)
                        if total:
                            pct = got * 100.0 / total
                            speed = got / max(time.time() - t0, 0.001) / 1048576
                            sys.stdout.write("\r  %s  %5.1f%%  %s / %s  %.1f MB/s" % (
                                label, pct, human_size(got), human_size(total), speed))
                            sys.stdout.flush()
                sys.stdout.write("\r  %s 100.0%%  %s                       \n" % (
                    label, human_size(got)))
                sys.stdout.flush()

            if expect_size and abs(got - expect_size) > max(4096, expect_size * 0.02):
                # 大小差太多，可能下到了错误页，重试一次
                raise RuntimeError("大小不符：期望 %s，实际 %s"
                                   % (human_size(expect_size), human_size(got)))
            os.replace(tmp, dest)
            return dest
        except Exception as e:                      # noqa: BLE001
            last = e
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            if attempt == RETRIES - 1:
                break
            print("\n  下载重试 %d/%d：%s" % (attempt + 1, RETRIES - 1, e))
            time.sleep(1 + attempt)
    raise RuntimeError("下载失败：%s" % last)


# ---------------------------------------------------------------- 标签
def embed_tags(mp3_path, meta, cover, cover_mime, lrc_text):
    """把封面和歌词写进 mp3 的 ID3 标签。

    · APIC：封面图，播放器/资源管理器里显示的那张专辑图
    · USLT：同步歌词（LRC 原文），支持滚动高亮的播放器能直接用
    统一存成 ID3v2.3 + UTF-16，兼容性最好（Windows 资源管理器也认）。
    """
    if not HAVE_MUTAGEN:
        return False
    try:
        audio = MP3(mp3_path, ID3=ID3)
        if audio.tags is None:
            audio.add_tags()
        tags = audio.tags

        if meta.get("title"):
            tags.add(TIT2(encoding=3, text=meta["title"]))
        if meta.get("artist"):
            tags.add(TPE1(encoding=3, text=meta["artist"]))
        if meta.get("album"):
            tags.add(TALB(encoding=3, text=meta["album"]))
        if meta.get("duration"):
            tags.add(TLEN(encoding=3, text=str(int(meta["duration"]) * 1000)))
        if meta.get("track"):
            tags.add(TRCK(encoding=3, text=str(meta["track"])))

        if cover:
            tags.delall("APIC")
            tags.add(APIC(encoding=3, mime=cover_mime, type=3,
                          desc="Cover", data=cover))
        if lrc_text:
            tags.delall("USLT")
            tags.add(USLT(encoding=3, lang="chi", desc="", text=lrc_text))

        audio.save(v1=0, v2_version=3)
        return True
    except Exception as e:                          # noqa: BLE001
        print("  标签写入失败（不影响文件本身）：%s" % e)
        return False


# ---------------------------------------------------------------- 歌曲宝
# 歌曲宝的歌曲页是服务端渲染的，封面和歌词都直接写在 HTML 里：
#   <img src="http://img3.kuwo.cn/star/albumcover/500/..jpg" class="player-cover-img">
#   <div id="content-lrc">[00:00.00]稻香 - 周杰伦<br />[00:07.73]词：周杰伦<br />…</div>
# 页面上另一个同名样式的 span 只有两行预览，别拿错。
# 音频则只给一个加密的 play_id（要 POST 到它自己的接口换地址），这里不碰。

RE_LRC = re.compile(r"\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]")


def is_gequbao(url):
    try:
        host = (urlparse(url).netloc or "").lower().split(":")[0]
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in GEQUBAO_HOSTS)


def fetch_html(url):
    """取页面源码并按中文编码解码（页面不带 charset，requests 会猜成 latin-1）。"""
    hdrs = dict(HEADERS)
    hdrs["Accept-Language"] = "zh-CN,zh;q=0.9"
    hdrs["Referer"] = "https://www.gequbao.com/"
    last = None
    for i in range(RETRIES):
        try:
            r = requests.get(url, headers=hdrs, timeout=TIMEOUT)
            r.raise_for_status()
            return decode_text(r.content)
        except requests.RequestException as e:
            last = e
            if i == RETRIES - 1:
                break
            time.sleep(1 + i)
    raise RuntimeError("打开页面失败：%s" % last)


def _clean_text(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    return html_mod.unescape(s).replace("\xa0", " ").strip()


def parse_gequbao(page):
    """从歌曲页里抠出 歌名 / 歌手 / 封面地址 / LRC 歌词。"""
    info = {"title": "", "artist": "", "cover": "", "lyrics": ""}

    # 歌名：<h1 class="song-title-styled"><span class="text-truncate" title="稻香-周杰伦">稻香</span>
    m = re.search(r"<h1[^>]*song-title-styled[^>]*>(.*?)</h1>", page, re.S)
    if m:
        block = m.group(1)
        s = re.search(r"<span[^>]*>(.*?)</span>", block, re.S)
        info["title"] = _clean_text(s.group(1) if s else block)

    # 歌手：<div class="song-author-styled mb-1 text-truncate">周杰伦</div>
    m = re.search(r'<div[^>]*song-author-styled[^>]*>(.*?)</div>', page, re.S)
    if m:
        info["artist"] = _clean_text(m.group(1))

    # 歌名里如果还带着「- 歌手」，去掉，避免拼出「稻香-周杰伦 - 周杰伦」
    if info["artist"] and info["title"].endswith("-" + info["artist"]):
        info["title"] = info["title"][:-len(info["artist"]) - 1].strip()
    if info["artist"] and info["title"].endswith(" - " + info["artist"]):
        info["title"] = info["title"][:-len(info["artist"]) - 3].strip()

    # 封面：整个 img 标签里取 src（src 可能在 class 前面，所以分开匹配）
    m = re.search(r"<img[^>]*player-cover-img[^>]*>", page)
    if m:
        s = re.search(r'src="([^"]+)"', m.group(0))
        if s:
            info["cover"] = html_mod.unescape(s.group(1))

    # 歌词：完整版在 <div class="content-lrc" id="content-lrc">[00:00.00]…<br />[00:07.73]…</div>
    # 注意上面那个 span 里只有两行预览（末尾还是「词：...」），不能拿它当歌词
    lyr = ""
    m = re.search(r'<div[^>]*id="content-lrc"[^>]*>(.*?)</div>', page, re.S)
    if m:
        block = re.sub(r"\s*<br\s*/?>\s*", "\n", m.group(1), flags=re.I)
        text = html_mod.unescape(re.sub(r"<[^>]+>", "", block))
        text = "\n".join(x.strip() for x in text.replace("\r\n", "\n").split("\n"))
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if RE_LRC.search(text):
            lyr = text

    if not lyr:
        # 兜底：页面里其它同名样式的 span，挑真正带时间轴的那段
        spans = re.findall(r'<span class="[^"]*form-control[^"]*nowrap-hidden[^"]*">(.*?)</span>',
                           page, re.S)
        for s in spans:
            t = html_mod.unescape(s).replace("\r\n", "\n").strip()
            if RE_LRC.search(t) and len(t) > len(lyr):
                lyr = t
    info["lyrics"] = lyr
    return info


def fetch_cover(url):
    """下载封面并压到 900px。封面在酷我 CDN 上，先试原协议再试 https。"""
    tries = [url]
    if url.startswith("http://"):
        tries.append("https://" + url[len("http://"):])
    for u in tries:
        try:
            r = requests.get(u, headers=HEADERS, timeout=TIMEOUT)
            if r.ok and r.content:
                data = r.content
                _ext, mime = sniff_image_ext(data)
                return shrink_cover(data, mime)
        except requests.RequestException:
            continue
    return b"", "image/jpeg"


def find_local_mp3(out_dir, title, artist):
    """在 out 目录里找这首歌对应的 mp3。

    本地文件的命名习惯不统一：有「歌名 - 歌手」，也有「歌手 - 歌名」，
    还有只写歌名的，这几种都试一遍。
    """
    cands = []
    if title and artist:
        cands += ["%s - %s" % (title, artist), "%s - %s" % (artist, title)]
    if title:
        cands.append(title)
    wanted = [(c.strip() + ".mp3").lower() for c in cands]
    if not wanted:
        return ""
    try:
        names = os.listdir(out_dir)
    except OSError:
        return ""
    for name in names:
        if name.lower() in wanted:
            return os.path.join(out_dir, name)
    # 退一步：忽略大小写、空格、全角差异再比一次
    norm = lambda s: re.sub(r"[\s\u3000]+", "", s).lower()
    targets = [norm(w) for w in wanted]
    for name in names:
        if name.lower().endswith(".mp3") and norm(name) in targets:
            return os.path.join(out_dir, name)
    return ""


def process_gequbao(url, out_dir, force=False, save_lrc=True, write_tag=True, mp3_path=None):
    """歌曲宝模式：只取封面 + 歌词，顺手写进本地 mp3 的 ID3。"""
    print("\n[歌曲宝] %s" % url)
    if not re.search(r"/music/\d+", url):
        raise RuntimeError("这不是歌曲详情页。请先打开具体那首歌，地址形如 "
                           "https://www.gequbao.com/music/4190")
    page = fetch_html(url)
    info = parse_gequbao(page)
    title, artist = info["title"], info["artist"]
    if not title:
        raise RuntimeError("页面里没认出歌名，可能页面改版了，把网址发我看看")

    stem = safe_name("%s - %s" % (artist, title) if artist else title)
    os.makedirs(out_dir, exist_ok=True)
    print("  歌曲：%s   歌手：%s" % (title, artist or "—"))

    # 先找本地 mp3：找到了就用它的文件名做基准，封面/歌词跟它同名前缀，
    # 这样「稻香 - 周杰伦.mp3」旁边就是「稻香 - 周杰伦.jpg / .lrc」，不打架
    target = mp3_path or find_local_mp3(out_dir, title, artist)
    if target and os.path.isfile(target):
        stem = os.path.splitext(os.path.basename(target))[0]

    cover, cover_mime = b"", "image/jpeg"
    if info["cover"]:
        cover, cover_mime = fetch_cover(info["cover"])
        if cover:
            print("  封面：%s（%s）" % (human_size(len(cover)), cover_mime))
    if not cover:
        print("  封面：没拿到")

    lrc_text = info["lyrics"]
    if lrc_text:
        print("  歌词：%d 行" % len(lrc_text.splitlines()))
    else:
        print("  歌词：页面上没有（这首歌可能还没收录歌词）")

    if not cover and not lrc_text:
        raise RuntimeError("封面和歌词都没取到，这首跳过")

    # 1) 封面另存
    if cover:
        ext = ".png" if "png" in cover_mime else (".webp" if "webp" in cover_mime else ".jpg")
        cover_path = os.path.join(out_dir, stem + ext)
        if os.path.exists(cover_path) and not force:
            print("  封面已存在，跳过：%s" % os.path.basename(cover_path))
        else:
            with open(cover_path, "wb") as f:
                f.write(cover)
            print("  封面保存：%s" % os.path.basename(cover_path))

    # 2) 歌词另存
    if save_lrc and lrc_text:
        lrc_path = os.path.join(out_dir, stem + ".lrc")
        if os.path.exists(lrc_path) and not force:
            print("  歌词已存在，跳过：%s" % os.path.basename(lrc_path))
        else:
            with open(lrc_path, "w", encoding="utf-8-sig") as f:
                f.write(lrc_text)
            print("  歌词保存：%s" % os.path.basename(lrc_path))

    # 3) 有本地 mp3 就把封面歌词写进标签
    if write_tag and target:
        if not os.path.isfile(target):
            print("  指定的 mp3 不存在：%s" % target)
        elif not HAVE_MUTAGEN:
            print("  未安装 mutagen，跳过写入标签（pip install mutagen）")
        else:
            ok = embed_tags(target, {"title": title, "artist": artist},
                            cover, cover_mime, lrc_text if save_lrc else "")
            print("  标签：%s → %s" % ("封面 + 歌词已写入" if ok else "未写入",
                                      os.path.basename(target)))
    elif write_tag:
        print("  提示：%s 里没有同名 mp3，只存了封面和歌词。\n"
              "        把 mp3 放进这个目录再跑一次（或加 --mp3 路径）就能写进标签。" % out_dir)
    return "ok"


# ---------------------------------------------------------------- 本地补齐
# 给「音乐启动器」用：它扫的是你的音乐目录，所以封面歌词必须落在这些 mp3 上，
# 光把文件下到脚本旁边的「下载」目录没用。这一段负责：
#   读 mp3 自己的标签 → 去歌曲宝搜同名歌 → 挑最像的那条 → 写回封面和歌词。

AUDIO_EXTS_FILL = (".mp3", ".flac", ".m4a", ".wav", ".ogg", ".ape")
BRACKET_RE = re.compile(r"[\(（\[【].*?[\)）\]】]")


def _norm_text(s):
    """比对用的归一化：去括号内容、去标点空格、统一大小写。"""
    s = BRACKET_RE.sub("", s or "")
    s = re.sub(r"[\s\u3000._\-–—－~、,，。·'\"“”‘’/]+", "", s)
    return s.lower()


def _split_title_artist(text):
    """「歌名 - 歌手 - 上传者」拆成 (歌名, 歌手)，split 不出来就当整串是歌名。"""
    parts = [p.strip() for p in re.split(r"\s*[-–—－]\s*", text or "") if p.strip()]
    if len(parts) >= 2:
        return parts[0], parts[1]
    return (parts[0] if parts else ""), ""


def gequbao_search(keyword):
    """歌曲宝搜索页，返回 [{id, text, url}]。链接自带 title="歌名 - 歌手"。"""
    url = "https://www.gequbao.com/s/" + quote(keyword)
    page = fetch_html(url)
    out, seen = [], set()
    for mid, attr in re.findall(r'href="/music/(\d+)"[^>]*?title="([^"]*)"', page):
        if mid in seen:
            continue
        seen.add(mid)
        out.append({"id": mid, "text": html_mod.unescape(attr).strip(),
                    "url": "https://www.gequbao.com/music/" + mid})
    return out


def pick_best_match(results, title, artist):
    """从搜索结果里挑最匹配的一条。

    评分要点：
      · 歌名完全相同 +100，只是包含 +60；歌手对上 +80 / +40
      · 多出来的段数（通常是上传者）每段扣 15
      · 整串比「歌名 - 歌手」长出太多再扣 10
    低于 60 分（连歌名都对不上）就当没找到，宁可不写也不要写错歌。
    """
    nt, na = _norm_text(title), _norm_text(artist)
    best, best_score = None, 0
    for r in results:
        txt = r["text"]
        r_title, r_artist = _split_title_artist(txt)
        nrt, nra = _norm_text(r_title), _norm_text(r_artist)
        score = 0
        if nt and nrt == nt:
            score += 100
        elif nt and nt in _norm_text(txt):
            score += 60
        if na and nra == na:
            score += 80
        elif na and na in _norm_text(txt):
            score += 40
        score -= max(0, len([p for p in re.split(r"\s*[-–—－]\s*", txt) if p.strip()]) - 2) * 15
        if len(txt) > len("%s - %s" % (title, artist)) + 12:
            score -= 10
        if score > best_score:
            best, best_score = r, score
    return best if best_score >= 60 else None


def read_local_meta(path):
    """优先读 mp3 自己的标签，没有再按文件名猜。"""
    title = artist = album = ""
    try:
        from mutagen import File as MF
        a = MF(path, easy=True)
        t = (getattr(a, "tags", None) or {}) if a else {}

        def g(key):
            v = t.get(key)
            if isinstance(v, (list, tuple)):
                v = v[0] if v else ""
            return str(v).strip() if v else ""

        title, artist, album = g("title"), g("artist"), g("album")
    except Exception:
        pass

    if not title or not artist:
        base = os.path.splitext(os.path.basename(path))[0]
        base = BRACKET_RE.sub(" ", base).strip()
        base = re.sub(r"^[\s\-_.]*\d{1,3}[\s.\-_、]*", "", base).strip()
        g_title, g_artist = _split_title_artist(base)
        title = title or g_title
        artist = artist or g_artist
    return title.strip(), artist.strip(), album.strip()


def local_tag_state(path):
    """返回 (有没有封面, 有没有歌词)"""
    try:
        from mutagen import File as MF
        a = MF(path)
        if a is None:
            return False, False
        tags = getattr(a, "tags", None) or {}
        keys = [str(k).upper() for k in tags.keys()]
        has_cover = any(k.startswith("APIC") or k.startswith("PIC") for k in keys) \
            or "COVR" in keys or bool(getattr(a, "pictures", None))
        has_lyric = any(k.startswith("USLT") or k in ("LYRICS", "\xa9LYR") for k in keys)
        return has_cover, has_lyric
    except Exception:
        return False, False


def fill_one(path, force=False, dry_run=False):
    """给单个本地音频补封面歌词。返回值：ok / skip / fail"""
    name = os.path.basename(path)
    title, artist, album = read_local_meta(path)
    has_cover, has_lyric = local_tag_state(path)
    if has_cover and has_lyric and not force:
        print("  [跳过] %s（已有封面和歌词）" % name)
        return "skip"

    if not title:
        print("  [失败] %s（读不出歌名）" % name)
        return "fail"

    kw = ("%s %s" % (title, artist)).strip()
    try:
        results = gequbao_search(kw)
    except Exception as e:                                  # noqa: BLE001
        print("  [失败] %s（搜索出错：%s）" % (name, e))
        return "fail"

    best = pick_best_match(results, title, artist)
    if not best and artist:
        # 带歌手搜不到（常见的翻唱、标注不一致），退一步只用歌名再搜一次
        time.sleep(0.8)
        try:
            results = gequbao_search(title)
        except Exception:                                   # noqa: BLE001
            results = []
        best = pick_best_match(results, title, "")
        if best:
            print("  （带歌手没搜到，按歌名「%s」匹配到近似结果）" % title)
    if not best:
        print("  [没匹配] %s → 搜「%s」%d 条结果都对不上，跳过"
              % (name, kw, len(results)))
        return "fail"

    shown = best["text"]
    print("  [匹配] %s → %s（%s）" % (name, shown, best["url"]))
    if dry_run:
        return "ok"

    try:
        page = fetch_html(best["url"])
        info = parse_gequbao(page)
    except Exception as e:                                  # noqa: BLE001
        print("  [失败] 打开详情页出错：%s" % e)
        return "fail"

    cover, cover_mime = (b"", "image/jpeg")
    if info["cover"]:
        cover, cover_mime = fetch_cover(info["cover"])
    lrc_text = info["lyrics"]

    if not cover and not lrc_text:
        print("  [失败] 详情页里封面和歌词都是空的")
        return "fail"

    meta = {"title": info["title"] or title,
            "artist": info["artist"] or artist,
            "album": album}
    ok = embed_tags(path, meta, cover, cover_mime, lrc_text)
    print("  [写入] 封面 %s + 歌词 %d 行 → %s"
          % (human_size(len(cover)) if cover else "无",
             len(lrc_text.splitlines()) if lrc_text else 0,
             "成功" if ok else "失败"))

    # 同时放一份同名 .lrc，有些播放器只认文件
    if lrc_text:
        lrc_path = os.path.splitext(path)[0] + ".lrc"
        if force or not os.path.exists(lrc_path):
            try:
                with open(lrc_path, "w", encoding="utf-8-sig") as f:
                    f.write(lrc_text)
            except OSError:
                pass
    return "ok" if ok else "fail"


def launcher_dirs():
    """读「乐库」启动器配置里的扫描目录，这样 --fill auto 就能直接补它管的那些歌。"""
    cfg = os.path.join(os.environ.get("APPDATA") or "", "MusicVault", "config.json")
    try:
        with open(cfg, "r", encoding="utf-8") as f:
            return [d for d in (json.load(f).get("dirs") or []) if d]
    except Exception:
        return []


def fill_dirs(dirs, force=False, dry_run=False):
    """遍历目录，给每个音频补封面歌词"""
    if any(str(d).lower() == "auto" for d in dirs):
        auto = launcher_dirs()
        if not auto:
            print("没能从启动器配置里读到音乐目录（%APPDATA%\\MusicVault\\config.json）")
            return 1
        print("从启动器配置读到目录：%s" % "、".join(auto))
        dirs = auto

    files = []
    for d in dirs:
        if os.path.isfile(d) and d.lower().endswith(AUDIO_EXTS_FILL):
            files.append(d)
            continue
        if not os.path.isdir(d):
            print("目录不存在，跳过：%s" % d)
            continue
        for root, subdirs, names in os.walk(d):
            subdirs[:] = [s for s in subdirs if not s.startswith(".")]
            for fn in sorted(names):
                if fn.lower().endswith(AUDIO_EXTS_FILL):
                    files.append(os.path.join(root, fn))

    files = list(dict.fromkeys(files))
    print("共 %d 个音频待处理%s" % (len(files), "（预览模式，不写文件）" if dry_run else ""))
    ok = skip = fail = 0
    for i, path in enumerate(files, 1):
        print("\n---- %d/%d  %s" % (i, len(files), os.path.basename(path)))
        try:
            r = fill_one(path, force=force, dry_run=dry_run)
        except Exception as e:                              # noqa: BLE001
            print("  [异常] %s" % e)
            r = "fail"
        ok += r == "ok"
        skip += r == "skip"
        fail += r == "fail"
        if i < len(files):
            time.sleep(1.2)         # 别把人家站点打急了
    print("\n==== 补齐汇总：成功 %d，跳过 %d，未匹配/失败 %d ====" % (ok, skip, fail))
    return 0 if fail == 0 else 2


# ---------------------------------------------------------------- 主流程
def pick_urls(argv_urls):
    """优先用命令行给的网址，否则读同目录的 歌曲列表.txt（# 开头是注释）。"""
    if argv_urls:
        return [u.strip() for u in argv_urls if u.strip()]
    if not os.path.isfile(LIST_FILE):
        return []
    urls = []
    with open(LIST_FILE, "r", encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                urls.append(line)
    return urls


def process(url, out_dir, force=False, save_lrc=True, write_tag=True, mp3_path=None):
    """处理一首歌：取信息 → 下音频/封面/歌词 → 写标签 → 另存 .lrc"""
    # 歌曲宝的链接走另一条路：只取封面和歌词，不碰它的音频
    if is_gequbao(url):
        return process_gequbao(url, out_dir, force=force, save_lrc=save_lrc,
                               write_tag=write_tag, mp3_path=mp3_path)

    # 允许直接粘歌曲页地址，从里面抠出 TSID 也能走接口，但签名只有网页里有
    if "tracklink" not in url:
        m = re.search(r"(T\d{6,})", url)
        raise RuntimeError(
            "这条不是 tracklink 请求网址%s。\n"
            "   正确做法：打开歌曲页 → F12 → Network → 找到 tracklink 请求 → 右键 Copy URL。"
            % ("（只找到了 TSID %s）" % m.group(1) if m else ""))

    data = get_json(url)
    title = (data.get("title") or "").strip() or "未命名"
    artists = data.get("artist") or []
    artist = "、".join([a.get("name", "") for a in artists if a.get("name")])
    album = (data.get("albumTitle") or "").strip()
    duration = data.get("duration") or 0
    size = data.get("size") or 0
    audio_url = data.get("path")
    lyric_url = data.get("lyric")
    pic_url = data.get("pic")
    track_no = data.get("sort")

    print("\n[%s] %s" % (artist or "未知歌手", title))
    print("  专辑：%s   时长：%d:%02d   大小：%s   码率：%skbps"
          % (album or "—", duration // 60, duration % 60,
             human_size(size), data.get("rate") or "?"))

    if not audio_url:
        raise RuntimeError("接口没给音频地址（这首歌需要付费或没有版权），只能拿到歌词和封面")

    stem = safe_name("%s - %s" % (artist, title) if artist else title)
    mp3_path = os.path.join(out_dir, stem + ".mp3")
    os.makedirs(out_dir, exist_ok=True)

    if os.path.exists(mp3_path) and not force:
        print("  已存在，跳过：%s（要覆盖加 --force）" % os.path.basename(mp3_path))
        return "skipped"

    # 封面 / 歌词先拿到内存里，待会儿一起写标签
    cover, cover_mime = b"", "image/jpeg"
    if pic_url:
        try:
            r = requests.get(pic_url, headers=HEADERS, timeout=TIMEOUT)
            if r.ok and r.content:
                cover = r.content
                _ext, cover_mime = sniff_image_ext(cover)
                print("  封面：%s（%s）" % (human_size(len(cover)), cover_mime))
                before = len(cover)
                cover, cover_mime = shrink_cover(cover, cover_mime)
                if len(cover) < before:
                    print("        压缩到 %s（省下 %s）"
                          % (human_size(len(cover)), human_size(before - len(cover))))
        except requests.RequestException as e:
            print("  封面下载失败，继续：%s" % e)

    lrc_text = ""
    if lyric_url:
        try:
            r = requests.get(lyric_url, headers=HEADERS, timeout=TIMEOUT)
            if r.ok and r.content:
                lrc_text = decode_text(r.content).strip()
                print("  歌词：%d 行" % len(lrc_text.splitlines()))
        except requests.RequestException as e:
            print("  歌词下载失败，继续：%s" % e)

    download(audio_url, mp3_path, label="音频", expect_size=size)

    if not looks_like_audio(mp3_path):
        os.remove(mp3_path)
        raise RuntimeError("下回来的不是音频（可能是防盗链的错误页），已删除半成品")

    if write_tag and HAVE_MUTAGEN:
        ok = embed_tags(mp3_path, {"title": title, "artist": artist, "album": album,
                                   "duration": duration, "track": track_no},
                        cover, cover_mime, lrc_text)
        print("  标签：%s" % ("封面 + 歌词已写入 mp3" if ok else "未写入"))
    elif write_tag:
        print("  未安装 mutagen，跳过写入标签（pip install mutagen）")

    if save_lrc and lrc_text:
        lrc_path = os.path.join(out_dir, stem + ".lrc")
        # utf-8-sig：带 BOM，Windows 记事本打开不乱码
        with open(lrc_path, "w", encoding="utf-8-sig") as f:
            f.write(lrc_text)
        print("  另存歌词：%s" % os.path.basename(lrc_path))

    print("  完成 → %s" % mp3_path)
    return "ok"


def main():
    ap = argparse.ArgumentParser(
        description="下载千千音乐的歌曲 / 取歌曲宝的封面歌词，并把封面、歌词写进 mp3")
    ap.add_argument("urls", nargs="*",
                    help="千千 tracklink 请求网址，或歌曲宝歌曲页 https://www.gequbao.com/music/ID")
    ap.add_argument("--out", default=DEFAULT_OUT, help="保存目录，默认 ./下载")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的文件")
    ap.add_argument("--no-lrc", action="store_true", help="不另存 .lrc 文件")
    ap.add_argument("--no-tag", action="store_true", help="不写 mp3 标签")
    ap.add_argument("--mp3", default="", metavar="路径",
                    help="歌曲宝模式：把封面歌词写进这个 mp3（目录里没有同名文件时用）")
    ap.add_argument("--fill", nargs="+", metavar="目录",
                    help="批量补齐：扫描目录里的音频，按标签去歌曲宝找封面歌词写回去")
    ap.add_argument("--dry-run", action="store_true",
                    help="配合 --fill：只显示匹配到哪一首，不写文件")
    args = ap.parse_args()

    if args.fill:
        return fill_dirs(args.fill, force=args.force, dry_run=args.dry_run)

    urls = pick_urls(args.urls)
    if not urls:
        print("没有可处理的网址。\n"
              "  · 把网址一行一个粘到：%s\n"
              "  · 或者直接：python 音乐.py \"https://www.gequbao.com/music/4190\"\n"
              "  · 千千音乐：python 音乐.py \"https://music.taihe.com/v1/song/tracklink?...\"" % LIST_FILE)
        return 1

    out_dir = os.path.abspath(args.out)
    mp3_path = os.path.abspath(args.mp3) if args.mp3 else None
    if mp3_path and len(urls) > 1:
        print("注意：--mp3 只对第一首生效，其余歌按目录里的同名文件处理")
    print("保存到：%s" % out_dir)
    print("待处理 %d 首" % len(urls))

    ok = fail = skip = 0
    for i, url in enumerate(urls, 1):
        print("\n---- %d/%d ----" % (i, len(urls)))
        try:
            r = process(url, out_dir, force=args.force,
                        save_lrc=not args.no_lrc, write_tag=not args.no_tag,
                        mp3_path=mp3_path if i == 1 else None)
            if r == "ok":
                ok += 1
            else:
                skip += 1
        except Exception as e:                      # noqa: BLE001
            # 一首失败不影响后面的，最后统一汇报
            fail += 1
            print("  跳过这首：%s" % e)

    print("\n==== 汇总：成功 %d，跳过 %d，失败 %d ====" % (ok, skip, fail))
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
