<p align="right">
  <a href="README.md">简体中文</a> ·
  <strong>English</strong>
</p>

<p align="center">
  <img src="assets/logo.gif" alt="Baidu Tieba" width="200">
</p>

<h1 align="center">Tieba Time Machine</h1>
<p align="center"><code>Tieba-Time-Machine</code></p>

<p align="center">
  <strong>Posts sink. Memories don't.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-%E2%89%A53.11-blue?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="License">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey?style=flat-square" alt="Platform">
  <img src="https://img.shields.io/badge/serverless-runs%20locally-8B5CF6?style=flat-square" alt="Local">
</p>

<p align="center">
  Salvaging the collective memory of the internet.<br>
  Archive entire Baidu Tieba forums and read them offline.
</p>

---

## Video Tutorial

<p align="center">
  <a href="https://www.bilibili.com/video/BV1znkBzhEY8/"><img src="assets/video-tutorial-cover.jpg" alt="Video tutorial (in Chinese)" width="720"></a>
</p>

A 3-minute walkthrough, from download and login to reading your archive, in Chinese with Chinese subtitles: [watch on Bilibili](https://www.bilibili.com/video/BV1znkBzhEY8/)

---

## Download and Run

No Python, no commands (Windows only for now):

1. Download `TiebaTimeMachine-<version>-windows-x64.zip` from [Releases](https://github.com/nixliuxin/Tieba-Time-Machine/releases)
2. Unzip it anywhere and double-click `贴吧时光机.exe`
3. On first start, log in to your Baidu account, or paste your BDUSS as the page explains. The login stays on this computer
4. Click 新建 (New), type the forum name (without 吧), and click 开始归档 (Start)
5. When it finishes, click 查看 (View) in 我的存档 (My archives) to read it

Archives go to `Documents\贴吧时光机` by default; change it in settings. The whole folder can be moved or copied to another computer: point settings at the new place and the archives and unfinished jobs come back.

The window needs Microsoft Edge WebView2 (built into Windows 10/11 in most cases); without it the app opens in your default browser. The app is not code-signed, so Windows may show "Windows protected your PC" on first run: click "More info" → "Run anyway".

---

## Features

- **Full archive** — Bulk download by forum or user, with resume support and auto rate-limiting
- **Smart merge** — Consolidate scattered data into a unified SQLite database (with FTS5 full-text index)
- **Media packing** — Bundle images/videos into tar with random-access index, no extraction needed
- **Integrity check** — PAR2 parity protection for archive durability and corruption recovery
- **Local reader** — FastAPI + React reader, opens instantly in your browser
- **Zero server** — Runs entirely on your machine, never uploads data anywhere
- **Open source** — Fully auditable code, no telemetry or tracking

**Pipeline:** Scrape → merge into master.db → pack media → PAR2 verification → local reading

> After a successful merge, raw scraped files are deleted by default (`--keep-raw` to retain).  
> The archive is the single source of truth — incremental updates and schema migrations operate directly on it.

---

## For Developers: Command Line

Source checkout and command-line use, for changing the code or batch work.

```bash
git clone https://github.com/nixliuxin/Tieba-Time-Machine.git
cd Tieba-Time-Machine

# Python dependencies
pip install -e .

# Frontend (optional, for the reader only)
cd frontend && pnpm install && cd ..
```

**Requirements:** Python 3.11+ / Node.js 18+ (optional) / par2cmdline-turbo (optional)

### 1. Scrape a forum

Before the first scrape, put your own Baidu login credential (BDUSS) in `scraper/tieba_auth.json`. The scraper does not prompt for it and exits if the file is missing:

```json
{ "BDUSS": "your BDUSS" }
```

To find it: sign in to Baidu in a browser, press F12, and copy the value of `BDUSS` under Application → Cookies. The file is gitignored; do not share it.

```bash
tieba scrape 魔兽世界 -o ./data/魔兽世界
```

The forum name goes without the trailing 吧. Supports resume — interrupt anytime, continue next run.

### 2. Process archives

```bash
tieba pipeline -s ./data -o ./archives
```

Automatically: merge the database and pack media → generate PAR2. Raw scraped files are deleted after a successful merge; add `--keep-raw` to keep them. Without par2cmdline-turbo the last step tells you how to install it, or add `--skip-par2`.

### 3. Start the reader

Build the interface once (needs Node.js and pnpm); after that one terminal is enough:

```bash
cd frontend && pnpm install && pnpm build && cd ..
tieba serve ./archives
```

Then open http://localhost:8900 . When working on the frontend, run `cd frontend && pnpm dev` in a second terminal and open http://localhost:5173 .

### 4. Desktop app (optional)

```bash
pip install -e ".[gui]"
tieba gui
```

The same program as the download: login, archiving and reading in one window. The login is stored in `%APPDATA%\贴吧时光机`, not in the repo. To package the Windows app: `.venv\Scripts\python packaging\build_windows.py` (steps at the top of the script); output goes to `dist\windows\`.

To archive one user's threads instead of a forum: `tieba scrape-user <user ID, portrait or username> -o ./data/user`.

---

## Data Structure

Each archived forum produces a self-contained directory:

```
archives/Ba_<forum>_<YYMMDD>/
├── master.db          SQLite database (posts/users/FTS5 full-text index)
├── data.tar           Images, videos, voice clips, avatars (uncompressed, random-access via index)
├── data_index.json    Offset index for files inside tar
└── data.tar.par2      PAR2 parity files (plus data.tar.vol*.par2)
```

User archives are named `User_<user>_<YYMMDD>`.

---

## Acknowledgments

| Project | Author | Contribution |
|---------|--------|--------------|
| [Sorceresssis/TiebaScraper](https://github.com/Sorceresssis/TiebaScraper) | Sorceresssis | Original archive engine, per-thread scraping and content.db schema |
| [Sorceresssis/TiebaReader](https://github.com/Sorceresssis/TiebaReader) | Sorceresssis | Offline reader schema design and frontend concept |
| [TiebaMeow/TiebaScraper](https://github.com/TiebaMeow/TiebaScraper) | TiebaMeow | High-performance server-side scraping architecture |
| [aiotieba](https://github.com/Starry-OvO/aiotieba) | Starry-OvO | Async Tieba API core library |
| [atom63/cipher-boilerplate](https://github.com/atom63/cipher-boilerplate) | atom63 | Frontend UI framework and component system |

---

## Disclaimer

- This tool runs locally and **never uploads any data to external servers**
- "Baidu Tieba" is a registered trademark of Baidu, Inc. This project is not affiliated with Baidu
- User-generated content copyright belongs to the original authors
- For **personal, non-commercial use only**. Users assume all legal responsibility
- Provided "AS IS" without warranty of any kind

---

## License

MIT (c) 2026 Nix Liu Xin
