# 乐库 MusicVault · 本地音乐播放器

> 一个跑在自己电脑上的 Windows 本地音乐库播放器。给它一个装着歌的文件夹，它把歌名、歌手、专辑、封面、歌词整理成库，然后安安静静地放歌。
>
> **完全离线**，不联网、不上传任何数据，不需要注册，不需要登录。

软件版本 **V2.1.1** ｜ 源码 4,872 行 ｜ Python 3.11+ / Windows 10、11

---

## 界面

主界面：左边曲库导航，中间歌曲列表，底部播放条。

![乐库主界面](docs/screenshots/main-dark.png)

点播放条右侧的歌词按钮，滑出「正在播放」页 —— 封面当背景，歌词逐句高亮滚动。

![正在播放与滚动歌词](docs/screenshots/now-playing.png)

> 截图里的曲目、封面、歌词都是演示数据，不是真实作品。另有浅色主题、迷你模式、播放队列面板，可自己切换看。

---

## 直接就能用（推荐）

不想折腾环境的话，下载打好包的单个 exe 就行，不用装 Python：

1. 到 [`music-vault/release/MusicVault.exe`](music-vault/release/MusicVault.exe) 下载（13.5 MB）
2. 双击运行 —— 首次启动要 3～8 秒，是正常的
3. 点左下「音乐文件夹」→ 选择你放歌的目录 → 自动扫描出曲库

完整的图文步骤、快捷键、常见问题都在 **[docs/使用教程.md](docs/使用教程.md)**；软件内附的简版说明是 [docs/使用说明.txt](docs/使用说明.txt)。

> Windows 10/11 自带 WebView2 运行时，一般无需额外安装。若提示缺少，装一次 [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) 即可。

---

## 它做了什么

**扫描与整理**

- 支持 mp3 / flac / m4a / wav / ogg / ape / wma
- 读 ID3 标签：标题、歌手、专辑、音轨、年份、流派、时长、内嵌封面（APIC，含 ID3v2.2 的 PIC）
- 封面缓存到 `%APPDATA%\MusicVault\covers\`，按内容哈希命名，不重复存
- 歌词三级兜底：mp3 内嵌 USLT → 同目录 `.lrc` / `.txt` → `lyrics`、`歌词` 子目录

**浏览**

- 全部歌曲 / 专辑 / 歌手 / 文件夹 四种视图
- 我喜欢的音乐、最近播放、自建歌单
- 搜索支持歌名、歌手、专辑，空格分隔多关键词
- 排序：歌手 / 歌名 / 专辑 / 时长 / 文件时间

**播放**

- 顺序、单曲循环、随机；播放队列面板
- 正在播放页：模糊封面背景 + 逐句高亮滚动歌词
- 深浅两套主题、迷你模式、音量与进度拖动

**一些细节**

- 遇到加密格式（`.kgg/.kgm` 酷狗、`.mflac/.mgg/.qmc*` QQ、`.ncm` 网易云）会提示数量，而不是静默跳过
- 数据全在 `%APPDATA%\MusicVault\`：`config.json` 配置、`library.json` 曲库缓存、`userdata.json` 收藏历史。删掉缓存只会触发一次重扫，不会丢配置

---

## 从源码跑

```bash
pip install mutagen pywebview
python music-vault/app/main.py
```

常用参数：

```bash
python music-vault/app/main.py --serve              # 只起本地服务，不开窗口，日志里给出 127.0.0.1:端口
python music-vault/app/main.py --selftest "D:\music"  # 只扫描并输出 JSON，排查"为什么扫不出来"最快
```

## 自己打包 exe

```bash
pip install pyinstaller mutagen pywebview
cd music-vault
python -m PyInstaller MusicVault.spec --noconfirm
```

产物在 `dist/MusicVault.exe`。图标 `app.ico` 可用 `python gen_icon.py` 重新生成。

---

## 目录结构

```
.
├─ music-vault/                    播放器（主体）
│  ├─ app/
│  │  ├─ main.py          1,175 行  扫描、标签读取、封面提取、歌词、HTTP 路由、WebView 窗口
│  │  └─ web/
│  │     ├─ index.html      306 行  界面骨架
│  │     ├─ style.css     1,611 行  深蓝配色全套样式
│  │     └─ app.js        1,780 行  播放控制、歌词滚动、队列、主题切换
│  ├─ MusicVault.spec               PyInstaller 打包配置
│  ├─ app.ico / gen_icon.py         图标与它的生成脚本
│  └─ release/MusicVault.exe        发布版
├─ music-getter/                  提取器（独立程序，不被打包进播放器）
│  ├─ music_getter.py       958 行  补封面歌词 / 下载
│  └─ 一键补封面歌词.bat             不敲命令行，双击就补
├─ docs/
│  ├─ 使用教程.md                   完整教程：下载、装 Python、界面、快捷键、FAQ
│  ├─ 使用说明.txt                  软件内附的简版说明
│  └─ screenshots/                  界面截图（演示数据）
├─ README.md
├─ .gitattributes
└─ LICENSE
```

技术骨架其实很朴素：Python 标准库 `http.server` 在本机起一个 HTTP 服务，WebView2 加载前端页面，前后端之间走本地 HTTP + JSON。没有框架、没有数据库、没有外部依赖，PyInstaller 打成单文件。

---

## music-getter（音乐提取器，仓库里的另一个独立程序）

`music-getter/music_getter.py` 是一个**独立**的命令行脚本，和播放器没有调用关系：给已有的 mp3 **补封面和歌词**（写进 ID3 标签），或从千千音乐下载整首。

> **重要**：播放器不会调用它，也不会因为它而联网。播放器里搜歌只搜你本地已有的文件；提取器是另外单独运行的。两者只在"磁盘上的 mp3 文件"这一点上衔接 —— 提取器先跑，把封面歌词写进文件；播放器后开，扫同一批文件就读到了。

```bash
pip install mutagen requests
python music-getter/music_getter.py --fill "D:\music"            # 给整个曲库补封面歌词
python music-getter/music_getter.py --fill "D:\music" --dry-run  # 先看匹配结果，不动文件
```

嫌命令行麻烦的话，把 `music-getter/` 整个文件夹下载下来，**双击 `一键补封面歌词.bat`** —— 它会自己装依赖、自动补你在播放器里设的那个目录，跑完窗口会停住等你按键，不会一闪就没。把某个文件夹拖到 .bat 图标上，就是补那个目录。

仓库只提供源码，**没有打包 exe**：这个脚本的功能只是给已有文件写标签，打包成单文件 exe 反而体积翻十倍、还容易被杀毒误报，装一次 Python 更省事。安装步骤（含最常见的 PATH 坑）见 [docs/使用教程.md](docs/使用教程.md#三提取器给歌补封面和歌词)。

**使用前请务必了解**：这个脚本会访问第三方音乐站点抓取元数据，部分功能涉及下载音频。请仅用于**自己已合法拥有的音乐文件**补充信息，下载行为请遵守目标站点的服务条款和当地著作权法。作者不对使用者的使用方式承担责任。详见脚本文件头部的说明。

---

## 关于

本软件全称「乐库音乐播放软件」，版本 V2.1.1，为作者独立开发并申请中国计算机软件著作权登记的作品。源码与发布版均为作者自有。

以 MIT 协议开源，欢迎 issue 和 PR。详见 [LICENSE](LICENSE)。
