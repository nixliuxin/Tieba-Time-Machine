<p align="right">
  <strong>简体中文</strong> |
  <a href="README.en.md">English</a>
</p>

<p align="center">
  <img src="assets/logo.gif" alt="百度贴吧" width="200">
</p>

<h1 align="center">贴吧时光机</h1>
<p align="center"><code>Tieba-Time-Machine</code></p>

<p align="center">
  <strong>帖子会沉，记忆不会</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-%E2%89%A53.11-blue?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="License">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey?style=flat-square" alt="Platform">
  <img src="https://img.shields.io/badge/无服务器-本地运行-8B5CF6?style=flat-square" alt="Local">
</p>

<p align="center">
  打捞互联网的集体记忆。<br>
  百度贴吧全量归档与本地阅读工具。
</p>

---

## 视频教程

<p align="center">
  <a href="https://www.bilibili.com/video/BV1znkBzhEY8/"><img src="assets/video-tutorial-cover.jpg" alt="视频教程：百度贴吧备份到电脑" width="720"></a>
</p>

3 分钟的手把手教程，从下载、登录到阅读存档，每一步都有演示：[在 B 站观看](https://www.bilibili.com/video/BV1znkBzhEY8/)

---

## 下载即用

不用装 Python，也不用敲命令（目前只有 Windows 版）：

1. 到 [Releases](https://github.com/nixliuxin/Tieba-Time-Machine/releases) 下载 `TiebaTimeMachine-<版本>-windows-x64.zip`
2. 解压到任意文件夹，双击里面的 `贴吧时光机.exe`
3. 第一次打开时登录百度账号，也可以按页面上的说明手动粘贴 BDUSS。登录状态只保存在这台电脑上
4. 点「新建」，输入吧名（不带「吧」字），点「开始归档」
5. 下载完成后，在「我的存档」里点「查看」就能阅读

存档默认放在「文档\贴吧时光机」，可以在设置里换位置。整个文件夹可以移动或拷到别的电脑，在设置里重新选一下位置，存档和没下完的任务都会回来。

窗口需要 Microsoft Edge WebView2（Windows 10/11 一般自带），没有时会改用默认浏览器打开。程序没有数字签名，第一次运行时 Windows 可能提示「已保护你的电脑」，点「更多信息」→「仍要运行」。

---

## 功能特性

- **全量抓取** — 按吧/按用户批量下载，断点续传，自动限流
- **智能合并** — 分散数据整合为统一 SQLite 数据库（含 FTS5 全文索引）
- **媒体打包** — 图片/视频打包为 tar，支持随机访问，无需解包
- **数据校验** — PAR2 奇偶校验保护归档完整性，支持损坏修复
- **本地阅读** — FastAPI + React 阅读器，浏览器即开即用
- **零服务器** — 全程本地运行，不上传任何数据到外部服务器
- **开源透明** — 所有代码公开可审计，不含遥测或追踪

**处理流程：** 抓取 → 合并为 master.db → 打包媒体 → PAR2 校验 → 本地阅读

> 合并完成后，零散的原始抓取文件默认自动删除（`--keep-raw` 可保留）。  
> archive 是唯一的持久数据源，增量更新和 schema 迁移均直接操作 archive。

---

## 开发者：命令行使用

下面是源码和命令行的用法，适合想自己改代码或批量处理的人。

```bash
git clone https://github.com/nixliuxin/Tieba-Time-Machine.git
cd Tieba-Time-Machine

# Python 依赖
pip install -e .

# 前端（可选，仅阅读器需要）
cd frontend && pnpm install && cd ..
```

**环境要求：** Python 3.11+ / Node.js 18+（可选）/ par2cmdline-turbo（可选）

### 1. 抓取贴吧

第一次抓取前，先把你自己的百度登录凭证 BDUSS 写进 `scraper/tieba_auth.json`。程序不会提示输入，缺了这个文件会直接退出：

```json
{ "BDUSS": "你的 BDUSS" }
```

BDUSS 的取法：用浏览器登录百度，按 F12 打开开发者工具，在「应用（Application）」→「Cookie」里找到 `BDUSS`，复制它的值。这个文件已被 `.gitignore` 忽略，不要发给别人。

```bash
tieba scrape 魔兽世界 -o ./data/魔兽世界
```

吧名不带「吧」字。支持断点续传，随时中断，下次自动继续。

### 2. 一键整合

```bash
tieba pipeline -s ./data -o ./archives
```

自动执行：合并数据库并打包媒体 → 生成 PAR2。合并成功后原始抓取文件会被删除，想保留加 `--keep-raw`；没装 par2cmdline-turbo 时最后一步会提示安装，也可以加 `--skip-par2` 跳过。

### 3. 启动阅读器

先构建一次界面（需要 Node.js 和 pnpm），之后一个终端就够：

```bash
cd frontend && pnpm install && pnpm build && cd ..
tieba serve ./archives
```

然后用浏览器打开 http://localhost:8900 。改前端代码时可以另开一个终端运行 `cd frontend && pnpm dev`，打开 http://localhost:5173 。

### 4. 桌面版（可选）

```bash
pip install -e ".[gui]"
tieba gui
```

和下载版是同一个程序：一个窗口里完成登录、归档和阅读。登录信息存在 `%APPDATA%\贴吧时光机`，不在仓库里。打包 Windows 版：`.venv\Scripts\python packaging\build_windows.py`（步骤见脚本开头），输出在 `dist\windows\`。

---

## 命令参考

| 命令 | 说明 | 示例 |
|------|------|------|
| `tieba scrape` | 抓取整个贴吧 | `tieba scrape 魔兽世界 -o ./data/魔兽世界` |
| `tieba scrape-user` | 抓取某用户发过的全部帖子（用户 ID、portrait 或用户名都行） | `tieba scrape-user 12345 -o ./data/user` |
| `tieba merge` | 合并为 master.db 并打包媒体（`--keep-raw` 保留原始文件） | `tieba merge -s ./data -o ./archives` |
| `tieba pack` | 打包媒体为 tar | `tieba pack -s ./data -o ./archives` |
| `tieba par2` | 生成 PAR2 校验文件 | `tieba par2 -d ./archives/forum_name` |
| `tieba pipeline` | 一键全流程 | `tieba pipeline -s ./data -o ./archives` |
| `tieba serve` | 启动阅读器（构建过前端时同时提供页面） | `tieba serve ./archives --port 8900` |
| `tieba gui` | 打开桌面版窗口 | `tieba gui` |

所有命令支持 `--help` 查看详细参数。

---

## 数据结构

每个贴吧归档后产出独立目录：

```
archives/Ba_<吧名>_<YYMMDD>/
├── master.db          SQLite 数据库（帖子/用户/FTS5 全文索引）
├── data.tar           图片、视频、语音、头像打包（不压缩，支持随机访问）
├── data_index.json    tar 内文件偏移索引
└── data.tar.par2      PAR2 奇偶校验文件（另有 data.tar.vol*.par2）
```

- 每个贴吧完全独立，可单独拷贝、分发；按用户抓取的归档目录名是 `User_<用户>_<YYMMDD>`
- master.db 包含完整的帖子文本和用户信息
- data.tar 通过 index 支持按需读取，无需解包

---

## 项目结构

```
Tieba-Time-Machine/
├── tieba_time_machine/cli.py   统一 CLI 入口
├── scraper/                    抓取引擎
│   ├── backup_forum.py         批量吧备份
│   ├── backup_user.py          批量用户备份
│   └── src/                    核心模块
├── tools/                      离线 ETL
│   ├── merge_archive.py        合并 -> master.db
│   ├── pack_media.py           单独打包媒体 -> data.tar
│   └── par2_protect.py         校验 -> *.par2
├── server/                     FastAPI 阅读器后端
├── frontend/                   React 阅读器前端
├── tieba_time_machine/gui.py   桌面版（窗口、任务、设置）
├── packaging/                  Windows 打包脚本
└── docs/                       技术文档
```

---

## 致谢

本项目整合并改进了以下开源项目：

| 项目 | 作者 | 贡献 |
|------|------|------|
| [Sorceresssis/TiebaScraper](https://github.com/Sorceresssis/TiebaScraper) | Sorceresssis | 原始贴吧归档引擎，单帖抓取与 content.db 存储架构 |
| [Sorceresssis/TiebaReader](https://github.com/Sorceresssis/TiebaReader) | Sorceresssis | 离线阅读器 schema 设计与前端概念 |
| [TiebaMeow/TiebaScraper](https://github.com/TiebaMeow/TiebaScraper) | TiebaMeow | 高性能服务端抓取架构参考 |
| [aiotieba](https://github.com/Starry-OvO/aiotieba) | Starry-OvO | 贴吧异步 API 核心库 |
| [atom63/cipher-boilerplate](https://github.com/atom63/cipher-boilerplate) | atom63 | 前端 UI 框架与组件体系 |

---

## 声明

### 安全

- 本工具在本地运行，**不会将任何数据上传到外部服务器**
- BDUSS 凭证仅保存在本地 `tieba_auth.json` 中（桌面版在 `%APPDATA%\贴吧时光机`），不会被收集或传输
- 建议用户定期更换 BDUSS，使用完毕后删除本地凭证文件
- 本工具不包含任何遥测、分析或数据回传功能

### 隐私

- 归档的帖子内容可能包含用户个人信息（用户名、头像、发言内容等）
- 使用者有责任妥善保管归档数据，不得用于骚扰、人肉搜索或侵犯他人隐私
- 建议仅归档公开可见的内容，不要试图绕过平台的访问控制
- 如有当事人要求删除其个人信息，使用者应当配合处理

### 版权

- "百度贴吧" 名称和标志为百度公司的注册商标
- 本项目与百度公司无任何关联、背书或赞助关系
- 贴吧用户发布的内容，其版权归原作者所有
- 本工具仅提供技术手段，不对归档内容的版权状态做任何声明
- Logo 来源：[百度贴吧标志](https://zh.wikipedia.org/wiki/File:%E7%99%BE%E5%BA%A6%E8%B4%B4%E5%90%A7%E6%A0%87%E5%BF%97.gif)（维基百科，合理使用）

### 合规使用

- 本项目仅供**学习研究和个人非商业用途**
- 使用者应遵守所在地区法律法规及百度贴吧使用协议
- 禁止将本工具用于：商业数据采集、大规模数据贩卖、侵权传播、或其他违法活动
- 因使用本工具产生的一切法律责任由使用者自行承担
- 本工具按 "AS IS" 提供，作者不对因使用本工具造成的任何损失承担责任

### 速率限制

- 本工具内置自动限流机制，遵守百度贴吧的访问频率限制
- 请勿修改并发参数以绕过限流，这可能导致账号封禁或 IP 封锁
- 建议在非高峰时段进行大规模归档操作

---

## License

MIT (c) 2026 Nix Liu Xin

---

<p align="center">
  <sub>Made for preserving internet history.</sub>
</p>
