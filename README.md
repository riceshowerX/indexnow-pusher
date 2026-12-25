<a id="top"></a>

<p align="center">
  <img src="docs/assets/banner.svg" alt="indexnow-pusher — Zero-dependency IndexNow & Bing URL submission tool" width="100%">
</p>

<p align="center">
  <a href="https://github.com/riceshowerX/indexnow-pusher/actions/workflows/tests.yml"><img src="https://github.com/riceshowerX/indexnow-pusher/actions/workflows/tests.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/dependencies-zero%20(stdlib)-brightgreen" alt="Zero Dependencies">
  <img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey" alt="Platform">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT License"></a>
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/PRs-welcome-success" alt="PRs Welcome"></a>
</p>

<p align="center">
  Push URLs to <strong>Bing</strong> and <strong>IndexNow</strong> from any website — <strong>even when your CMS or site builder has no IndexNow support</strong>.<br>
  Pure Python standard library, modern local Web dashboard, smart incremental diff, and real-time push progress.
</p>

<p align="center">
  <strong>English</strong> · <a href="#zh-cn">简体中文</a>
</p>

<p align="center">
  <a href="#overview">Overview</a> ·
  <a href="#how-it-works">How It Works</a> ·
  <a href="#features">Features</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#command-line-interface">CLI</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#scheduling-and-automation">Automation</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="#zh-cn">中文说明</a>
</p>

---

## Table of Contents

- [Overview](#overview)
- [How It Works](#how-it-works)
- [Screenshots](#screenshots)
- [Features](#features)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Command Line Interface](#command-line-interface)
- [Configuration](#configuration)
- [Scheduling and Automation](#scheduling-and-automation)
- [Incremental Algorithm and Reliability](#incremental-algorithm-and-reliability)
- [Privacy and Security](#privacy-and-security)
- [Development and Testing](#development-and-testing)
- [FAQ](#faq)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [简体中文](#zh-cn)

---

## Overview

**indexnow-pusher** lets any website notify Bing (and other IndexNow-participating search engines) instantly when pages are published, updated, or removed — without needing a CMS plugin, SaaS app, or built-in IndexNow integration.

It works for **SaaS site builders, custom PHP sites, WordPress, Shopify/custom storefronts, static sites, and Next.js/Nuxt sites**, as long as you can place **one static `.txt` key file** on your own domain.

Why teams use it:
- **No plugin or platform dependency** — runs locally on your PC, on a server via cron, or inside GitHub Actions.
- **SEO-safe incremental pushes** — only sends genuinely new or modified URLs, protecting your daily Bing submission quota.
- **Zero installation friction** — requires only Python 3.8+ with **zero `pip` packages**.

---

## How It Works

IndexNow does not care *how your website is built*. The official protocol only checks two things:

1. **Ownership key file on your domain**: a UTF-8 plain-text file named `<key>.txt` containing only `<key>`, publicly accessible on the **same host** as your submitted URLs (for example `https://www.example.com/<key>.txt`). Subdirectories also work via `keyLocation`.
2. **A submission client sending HTTP POST requests** to an IndexNow endpoint with `host`, `key`, `keyLocation`, and `urlList`.

This tool handles both preparing the exact key file and automating step 2 safely:

```mermaid
flowchart LR
    A["Sitemap / Manual URLs"] --> B["Concurrent Sitemap Fetch<br/>Host filter & excludes"]
    B --> C["Incremental Diff Engine<br/>Normalized lastmod + priority queue"]
    C --> D["Batch Queue<br/>Up to 10,000 URLs per POST"]
    D --> E{"IndexNow Response"}
    E -->|"200 / 202"| F["Record in state.json<br/>Skipped in next incremental run"]
    E -->|"429 / 5xx"| G["Backoff & adaptive interval"]
    G --> D
    E -->|"400 / 403 / 422"| H["Stop early & report<br/>Not marked as pushed"]
    K["&lt;key&gt;.txt hosted on your domain"] -. "Bing verifies ownership" .-> E
```

### HTTP Response Reference

| Status | Meaning | How indexnow-pusher handles it |
|---|---|---|
| **200** | Submitted successfully; key validated. | Marks the batch as pushed in `state.json`. |
| **202** | Received; search engine is verifying the key asynchronously. | Treated as accepted (normal for first-time submissions); marked as pushed. |
| **400** | Malformed request. | Stops remaining batches to prevent wasted requests; batch **not** marked pushed. |
| **403** | Key not verified / unreachable, or daily Bing quota exhausted. | On first runs, applies a short grace retry; if still failing, stops early and leaves batch unrecorded for retry. |
| **422** | URLs do not match `host`, or invalid schema. | Stops early; batch **not** marked pushed. Check `www` vs non-`www` consistency. |
| **429** | Rate limit exceeded. | Retries with backoff (honors `Retry-After`), dynamically increases batch interval, retries failed URLs next run. |

---

## Screenshots

<p>
  <img src="docs/assets/screenshot.png" alt="indexnow-pusher Web Dashboard — English UI" width="49%">
  <img src="docs/assets/screenshot_zh.png" alt="indexnow-pusher Web Dashboard — 中文界面" width="49%">
</p>

> *The dashboard includes a built-in **中文 / English** switcher in the top-right corner. Your language choice is saved locally (`localStorage`) and defaults to your browser language on first visit.*

---

## Features

| Area | Highlights |
|---|---|
| **Local Web Dashboard** | **Built-in 中文 / English language switch** (instant toggle, preference saved locally, auto-detects browser language), step-by-step cards, live metrics, **real-time progress bar** (percent, URLs done/ok/failed, current batch, elapsed time, live batch feed), **cancel mid-run**, automatic resume of progress display after browser refresh, and protection against duplicate concurrent runs. |
| **Smart Incremental Sync** | Tracks `URL → lastmod` in `state.json`. Normalizes W3C/ISO-8601 dates to UTC timestamps to avoid false changes from formatting differences. Prioritizes **new URLs first, then most-recently modified URLs** when limits are set. |
| **Strict Delivery Accounting** | Only batches returning `200` or `202` are saved to `state.json`. Partial failures, cancellations, or network outages never cause missed retries. |
| **Resilient Sitemap Parser** | Recursive `<sitemapindex>` traversal, `.xml.gz` support, namespace-aware extraction (ignores `<image:loc>`), concurrent fetching (`sitemap_workers`), exact-host filtering, fragment stripping, and regex `exclude_patterns`. Broken sub-sitemaps are skipped with warnings. |
| **Key Ownership Self-Check** | Verifies live `<key>.txt` status code, cross-domain redirects, UTF-8 BOM, HTML fallback pages (common with SPA routing), and exact key content. Compatible with Windows system certificate stores for corporate proxies. |
| **Adaptive Rate Limiting** | Per-batch exponential backoff on `429`/`5xx` plus adaptive inter-batch interval scaling (slows down on `429`, gently decays back after consecutive successes). |
| **Flexible Inputs** | Sitemap-based incremental or full push, `--limit` caps, multiple `--url` arguments, `--file` lists, or pasting URLs into the UI (ideal for submitting removed/redirected URLs). |

---

## Installation

### Prerequisites
- **Python 3.8 or newer** (pure standard library — nothing to install via `pip`).
  - Windows users: during Python setup, check **Add python.exe to PATH**.

### Get the code

**Option 1 — Git clone**
```bash
git clone https://github.com/riceshowerX/indexnow-pusher.git
cd indexnow-pusher
```

**Option 2 — Download ZIP**
1. Open https://github.com/riceshowerX/indexnow-pusher
2. Click **Code → Download ZIP**, extract it, and open a terminal in the extracted folder.

### Windows convenience scripts

| Script | Action |
|---|---|
| `start-ui.bat` | Double-click to launch the local Web dashboard in your browser. |
| `run-incremental.bat` | Runs a single incremental push (designed for Windows Task Scheduler). |

---

## Quick Start

The fastest way to get started is the local Web UI:

1. **Launch the UI**
   ```bash
   python indexnow.py ui
   ```
   Or double-click `start-ui.bat` on Windows. Your browser opens automatically at `http://127.0.0.1:8765` (if busy, it automatically tries ports up to `8784`).

2. **Fill in site details (Card 1)**
   - **Site URL**: e.g. `https://www.example.com`. **Important:** `www.example.com` and `example.com` are treated as different hosts by IndexNow — enter the exact canonical host of your site.
   - **Sitemap URL**: e.g. `https://www.example.com/sitemap.xml`.
   - Click **生成随机密钥 / Generate key** (or keep an existing key) → click **保存配置 / Save config**.

3. **Download and upload your key file**
   - Click **下载密钥文件 (.txt)** to download `<key>.txt` (UTF-8 without BOM, containing only the key).
   - Upload it to your website's **root directory** so this URL works:
     ```
     https://www.example.com/<key>.txt
     ```
   - If your hosting platform only allows uploads into a subfolder, upload it there and paste the **full public URL** into **Key file URL (`key_location`)** in Card 1, then save.

4. **Verify the key (Card 2)**
   - Click **检测线上密钥文件 / Check online key file** until the green success banner appears.
   - Click **抓取并预览 Sitemap / Preview Sitemap** to confirm URL counts and inspect how many URLs are new or changed.

5. **Push (Card 3)**
   - Click **推送新增 / 变更 URL (Push new / changed)** and watch the real-time progress bar.
   - For first-time sites, you can set **单次最多提交条数 / Max URLs per run** to `100`–`500` to stay well within daily quotas.

> **Tip:** After a full push succeeds, running an incremental push immediately afterwards typically reports **0 URLs** — that is the deduplication engine working as intended. New or modified pages will appear as your Sitemap's `<lastmod>` changes.

---

## Command Line Interface

All commands are run from the project root:

| Subcommand | Purpose | Key options |
|---|---|---|
| `python indexnow.py ui` | Start the local Web dashboard | `--port` (default `8765`), `--no-browser` |
| `python indexnow.py init` | Initialize `config.json` and generate key + `.txt` file | `--site` (required), `--sitemap`, `--key`, `--key-location`, `--bing-only` |
| `python indexnow.py check-key` | Check that the live key file is publicly valid | Exit code `0` on pass, `1` on failure |
| `python indexnow.py preview` | Fetch Sitemap and print JSON incremental summary | Sends nothing to search engines |
| `python indexnow.py push` | Submit URLs to IndexNow | `--all`, `--limit N`, `--url URL` (repeatable), `--file PATH`, `--dry-run` |

### Examples

```bash
# Initialize with Bing-specific endpoint and a fixed key
python indexnow.py init --site https://www.example.com \
  --sitemap https://www.example.com/sitemap.xml \
  --key "my-custom-indexnow-key-2026" --bing-only

# Verify key file before pushing
python indexnow.py check-key

# Dry-run: fetch sitemap and compute diff without sending anything
python indexnow.py push --dry-run

# Incremental push (default)
python indexnow.py push

# Full sitemap push capped at 500 URLs (prioritizes sitemap order in --all mode)
python indexnow.py push --all --limit 500

# Push specific URLs (great for deleted pages or pages missing lastmod changes)
python indexnow.py push \
  --url "https://www.example.com/products/new-item" \
  --url "https://www.example.com/discontinued-page"

# Push URLs from a text file (one URL per line)
python indexnow.py push --file urls.txt
```

Endpoints you can choose:
- **Shared IndexNow endpoint** (default): `https://api.indexnow.org/indexnow` — automatically shared with all participating IndexNow search engines.
- **Bing-only endpoint**: `https://www.bing.com/indexnow` — sends only to Bing (`init --bing-only` or `endpoint` in config).

---

## Configuration

Settings are stored in `config.json` (automatically created on save; excluded from git). For manual setup, copy `config.example.json` to `config.json` and edit it.

| Field | Type | Default | Description |
|---|---|---|---|
| `site_url` | string | `""` | Canonical site base URL (scheme + host), e.g. `https://www.example.com`. Must match the submitted URLs' host. |
| `sitemap_url` | string | `<site_url>/sitemap.xml` | Entry Sitemap URL. Nested sitemap indexes and `.xml.gz` are supported. |
| `key` | string | `""` | IndexNow key: **8–128 characters**, letters, digits, or hyphens (`-`). |
| `key_location` | string | `<site_url>/<key>.txt` | Optional explicit public URL of the key file. Sent as `keyLocation` in POST payloads. |
| `endpoint` | string | `https://api.indexnow.org/indexnow` | Target IndexNow API endpoint URL. |
| `batch_size` | integer | `1000` | URLs per POST request (clamped to `1–10000`). |
| `request_interval` | number | `1.0` | Base seconds to wait between batches (adaptively adjusted on rate limits). |
| `timeout` | integer | `25` | HTTP timeout in seconds. |
| `max_retries` | integer | `3` | Retry attempts per batch on `429`, `5xx`, or network errors. |
| `verify_ssl` | boolean | `true` | Verify HTTPS certificates. Windows system root stores are loaded automatically. |
| `sitemap_workers` | integer | `4` | Concurrent threads for fetching child sitemaps (`1–12`). |
| `key_grace_seconds` | number | `12` | Seconds to wait before retrying an early `403` (while async key verification completes). |
| `key_grace_retries` | integer | `2` | Max grace retries for early `403` before stopping. |
| `exclude_patterns` | array | `[]` | List of regex strings. Matching URLs are excluded from Sitemap pushes. |

---

## Scheduling and Automation

### 1. Windows Task Scheduler (daily incremental push)
1. Press `Win + R`, type `taskschd.msc`, and press Enter.
2. Click **Create Basic Task** → name it `IndexNow Daily Push` → trigger **Daily** (e.g. 10:17 AM).
3. Action: **Start a program** → browse to **`run-incremental.bat`**.
4. Finish. Each run only submits URLs that are new or have a changed `<lastmod>` since the previous successful run.

### 2. Linux / macOS cron
```cron
# Runs every day at 03:17 local time; logs appended to logs/cron.log
17 3 * * * cd /opt/indexnow-pusher && /usr/bin/python3 indexnow.py push >> logs/cron.log 2>&1
```

### 3. GitHub Actions (scheduled cloud runs)
A ready-to-use template is provided in [`examples/github-actions.yml`](examples/github-actions.yml). It runs daily on GitHub's cloud and persists `state.json` between runs using `actions/cache` so incremental diffs remain accurate.

Setup steps:
1. Copy the contents of `examples/github-actions.yml` into `.github/workflows/indexnow.yml` in **your website's repository**.
2. In your repo, open **Settings → Secrets and variables → Actions**:
   - Under **Variables**, add `SITE_URL` (e.g. `https://www.example.com`) and optionally `SITEMAP_URL`.
   - Under **Secrets**, add `INDEXNOW_KEY` (must match your uploaded `<key>.txt` file).
3. Commit and push. You can also trigger it manually from the **Actions → IndexNow Incremental Push → Run workflow** button.

---

## Incremental Algorithm and Reliability

| Mechanism | How it works |
|---|---|
| **Timestamp-based `lastmod` comparison** | Converts ISO/W3C timestamps (including `Z` and timezone offsets) into UTC epoch values. `2026-12-23` and `2026-12-23T08:00:00+08:00` represent the same moment and never cause a false "changed" diff. |
| **Priority queue** | Incremental mode builds its batch queue as **[new URLs] + [changed URLs sorted by `lastmod` descending]**. With a per-run `--limit`, fresh pages and newest edits get your quota first. |
| **Concurrent, fault-isolated Sitemap fetch** | Fetches sitemaps in bounded parallel waves. A single sub-sitemap returning 404/500 or timing out is recorded in `meta.sitemaps_failed` and `meta.errors` (surfaced in the UI), without blocking healthy sitemaps. |
| **Adaptive rate control** | When any `429` is encountered (even if a subsequent retry succeeds), the inter-batch delay doubles (up to 60s, minimum floor 3s). After 5 consecutive clean batches, the delay decays by 20% back toward `request_interval`. |
| **Key verification grace period** | During a brand-new domain's first submissions, Bing may return `202` then briefly `403` while fetching the key file. Early `403` responses are retried after `key_grace_seconds` (up to `key_grace_retries` times) before halting. |
| **Conservative state commits** | `state.json` is updated **only** with URLs in batches that returned `200` or `202`, and written atomically via a temp-file rename. Cancelled or failed runs never lose track of unsent URLs. |

---

## Privacy and Security

- **Local-only Web server** — binds strictly to `127.0.0.1` (loopback). Devices on your office/home network cannot open your dashboard or read your key.
- **Secrets and state excluded from git** — `.gitignore` prevents `config.json`, `state.json`, `key_files/`, `logs/`, `.env`, and `urls.txt` from being committed. Never bypass these ignore rules with `git add -f`.
- **Understanding IndexNow keys** — an IndexNow key is a domain-ownership verification token that **must be publicly downloadable** by search engines. It is *not* a login password, but you should still keep it dedicated to IndexNow and never reuse passwords or API tokens.
- **Quota etiquette** — IndexNow is free and unlimited in protocol size (10,000 URLs per POST), but **Bing enforces per-site daily submission quotas**. Use incremental mode for automation instead of hammering full-site pushes daily.

---

## Development and Testing

Run the test suite from the repository root:

```bash
python -m unittest discover -s tests -v
```

- **14 unit and integration tests** cover: key generation/validation, UTF-8 key file checks, online key verification (200, wrong content, 404), recursive Sitemap parsing (index, namespaces, image-tag exclusion, `.xml.gz`), partial sub-sitemap failures, `lastmod` timestamp normalization, priority ordering with limits, strict failed-batch non-recording, mid-run cancellation, asynchronous progress-job endpoints, English/Chinese i18n backend responses, and Web UI smoke tests.
- All HTTP tests run against **local mock servers on `127.0.0.1`** — no test ever contacts real websites or search engines.
- Continuous Integration runs automatically on every push and pull request across **Ubuntu and Windows × Python 3.10 / 3.13** via [GitHub Actions](.github/workflows/tests.yml).

---

## FAQ

<details>
<summary><strong>Why do I get HTTP 403 even though I uploaded the key file?</strong></summary>

Common causes:
1. **Host mismatch**: your site redirects `www.example.com` ↔ `example.com`, and your `site_url` doesn't match the canonical host in the key file URL. Check with `python indexnow.py check-key` (it detects cross-host redirects).
2. **HTML returned instead of text**: some SPA hosting setups rewrite unknown paths to `index.html`, returning HTTP 200 with HTML content. `check-key` detects this and shows a content preview.
3. **BOM or extra text**: the file contains extra text or a UTF-8 BOM. Use the `.txt` downloaded directly from this tool.
4. **Daily Bing quota exhausted**: Bing also uses 403 for quota limits on some endpoints. Wait until the next day and try a small `--limit` batch.
</details>

<details>
<summary><strong>Why did incremental push report 0 URLs right after my full push?</strong></summary>

That is expected and correct. After a successful full push, all Sitemap URLs and their `<lastmod>` values are stored in `state.json`. Until new URLs appear or `<lastmod>` changes, nothing needs to be resent. Use `push --url ...` for manual exceptions.
</details>

<details>
<summary><strong>My Sitemap has no lastmod tags. Can incremental mode detect edited pages?</strong></summary>

Sitemap-only tools cannot detect content edits without `<lastmod>`. Use `push --url ...` or the **Manual URLs** box in the Web UI when you edit an old page. If your CMS regenerates `<lastmod>` for *every* URL on each visit, review that behavior — it defeats incremental diffing.
</details>

<details>
<summary><strong>Can I host my key .txt file on GitHub Pages, a CDN, or a different domain?</strong></summary>

**No.** Per the [official IndexNow protocol](https://www.indexnow.org/documentation), the key file must be hosted within the **same host** as the URLs being submitted. It can be in a subfolder (`keyLocation`), but not on another domain.
</details>

<details>
<summary><strong>Will the Web UI still show progress if I accidentally refresh the browser?</strong></summary>

Yes. Pushes run in a background worker on the server. When you reload the page, the UI checks `/api/push/status` and automatically re-attaches the live progress bar to the running job.
</details>

---

## Roadmap

Planned improvements (contributions welcome!):

- [ ] **Optional content-hash mode** for sites whose Sitemaps lack `<lastmod>` (rate-limited, opt-in page sampling).
- [ ] **Single-file executable builds** (Windows `.exe` / macOS binary via CI release artifacts) for users without Python.
- [ ] **Docker image** for server-side cron deployments.

---

## Contributing

Contributions, bug reports, and feature ideas are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, coding guidelines (pure stdlib, loopback-only UI, privacy rules), and test instructions.

---

## License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for details.

Copyright © 2026 [riceshowerX](https://github.com/riceshowerX).

*This project uses the open [IndexNow](https://www.indexnow.org/) protocol. IndexNow and Bing are trademarks of their respective owners; this project is community-built and independent.*

---
---

<a id="zh-cn"></a>

# 简体中文说明

<p align="center"><a href="#top">↑ 返回顶部（返回英文版）</a></p>

## 这是什么？

**indexnow-pusher** 是一个**零第三方依赖**的 IndexNow 手动推送工具，专门解决「**建站系统后台不支持 IndexNow**」的问题。不用装建站插件、不用改网站代码：在你自己的电脑（或服务器 / GitHub Actions）运行它，它会自动抓取 Sitemap、只挑出新增和修改过的 URL，按官方协议直接通知 Bing 等搜索引擎。

支持 Windows、macOS 和 Linux，只要有 Python 3.8+ 就能跑，**不需要 `pip install` 任何包**。

## 原理与限制

IndexNow 官方协议不管你的网站用什么程序搭建，只看两件事：
1. **域名下有公开的密钥文件 `<key>.txt`**：内容仅为密钥字符串，放在与提交 URL **同一个主机域名**下（`www.example.com` 和 `example.com` 是不同主机）。
   - 放根目录最省事；如果建站后台只能传到子目录，也可以在工具里填写完整的「密钥文件 URL」，提交时会自动带上 `keyLocation` 参数。
2. **客户端向 IndexNow 发送 POST 请求提交 URL**：这一步由本工具替你完成。

> 硬性限制：密钥文件**不能放在其他域名**的图床、对象存储或 CDN 上，必须在你的网站域名下能直接访问。

## 功能亮点

- **现代化本地网页界面**：内置**「中文 / English」一键切换**（右上角即时切换，自动记忆语言偏好，首次打开跟随浏览器语言），三步卡片式操作、统计卡片、**实时进度条**（百分比、成功/失败数、当前批次、耗时、批次滚动日志）、**中途取消推送**、刷新浏览器后自动恢复进度条、防止重复启动任务。服务只绑定 `127.0.0.1`，局域网内其他人无法访问。
- **智能增量去重**：`lastmod` 自动归一化为时间戳再比较（格式或时区写法变化不会造成假变更）；限量推送时**先推全新页面，再按修改时间从新到旧推变更页面**。
- **严格记账与自动补推**：只有返回 `200` / `202` 的批次才写入 `state.json`；失败、限流、未发送或被取消的 URL 下次运行自动补推，绝不漏推。
- **健壮的 Sitemap 解析**：支持嵌套 `sitemapindex`、`.xml.gz` 压缩、多线程并发抓取，自动排除图片地址与非本域名 URL；个别子 sitemap 挂了只告警跳过，不影响其他页面。
- **密钥文件在线自检**：自动检查 HTTP 状态、是否跨域名跳转、是否带 BOM、是否被建站系统 fallback 成 HTML 首页，以及文件内容是否纯密钥。
- **自适应限流**：遇到 `429` 自动翻倍拉大请求间隔，顺利后再逐步回落；新站首次 `202` 后的短暂 `403` 自动宽限重试。

## 快速上手（网页界面，推荐）

1. 安装 **Python 3.8+**（Windows 安装时务必勾选 **Add python.exe to PATH**）。
2. 在本项目目录运行 `python indexnow.py ui`，或者直接**双击 `start-ui.bat`**。浏览器会自动打开 `http://127.0.0.1:8765`（端口占用时自动换到 8766~8784）。
3. 在「① 站点与密钥配置」填写：
   - **网站地址**：例如 `https://www.example.com`（主站带 `www` 就填带 `www` 的，必须与线上主域一致）。
   - **Sitemap 地址**：例如 `https://www.example.com/sitemap.xml`。
   - 点击「生成随机密钥」（或保留已有密钥）→「保存配置」。
4. 点击「**下载密钥文件 (.txt)**」，将下载的 `<key>.txt` 上传到你网站的**根目录**。确保浏览器直接打开 `https://你的域名/<key>.txt` 能显示且只显示那串密钥。
5. 点击「**检测线上密钥文件**」，看到绿色通过提示后，再点「**抓取并预览 Sitemap**」检查 URL 数量。
6. 点击「**推送新增 / 变更 URL**」，观察实时进度条直到完成。
   - 首次返回 `200` 或 `202` 都算成功（`202` 表示搜索引擎已接收、稍后验证密钥）。
   - 如果站点很大，可在「单次最多提交条数」先填 `100`~`500` 试投，观察 Bing 配额情况后再放量。

> 刚全量推完 10,000 个 URL 后，立刻点增量推送显示 **0 个**是正常的：说明工具已经在 `state.json` 里记住了它们，不会傻傻地重复发送。

## 命令行用法

| 命令 | 作用 | 常用参数 |
|---|---|---|
| `python indexnow.py ui` | 启动网页操作界面 | `--port`（默认 8765）、`--no-browser` |
| `python indexnow.py init --site URL` | 初始化配置并生成密钥与 txt 文件 | `--sitemap`、`--key`、`--key-location`、`--bing-only` |
| `python indexnow.py check-key` | 在线检查密钥文件是否有效 | 通过退出码为 0，失败为 1 |
| `python indexnow.py preview` | 抓取 Sitemap 并预览增量统计 | 不向搜索引擎发请求 |
| `python indexnow.py push` | 正式推送 URL | `--all`、`--limit N`、`--url`（可重复）、`--file`、`--dry-run` |

示例：
```bash
python indexnow.py init --site https://www.example.com --bing-only
python indexnow.py check-key
python indexnow.py push --dry-run          # 预演，不实际发送
python indexnow.py push                    # 增量推送
python indexnow.py push --all --limit 500  # 全量但最多推 500 个
python indexnow.py push --file urls.txt     # 从 txt 文件读取 URL（每行一个）
```

## 定时自动推送

- **Windows（任务计划程序）**：按 `Win + R` 输入 `taskschd.msc` 回车 →「创建基本任务」→ 触发器选「每天」→ 操作选「启动程序」→ 选择本项目里的 **`run-incremental.bat`**。之后每天自动只推新增/更新页面。
- **Linux / macOS（cron）**：执行 `crontab -e`，添加：
  ```cron
  17 3 * * * cd /你的路径/indexnow-pusher && /usr/bin/python3 indexnow.py push >> logs/cron.log 2>&1
  ```
- **GitHub Actions 云端定时跑**：参考 [`examples/github-actions.yml`](examples/github-actions.yml)，把 `SITE_URL`、`INDEXNOW_KEY` 配到你仓库的 Variables 和 Secrets 里即可，并通过 `actions/cache` 自动跨天保留 `state.json` 增量状态。

## 常见问题（折叠查看）

<details>
<summary><strong>返回 403 但密钥文件明明已经上传了？</strong></summary>

最常见的原因是 `www` 与不带 `www` 混用、密钥 URL 发生了跨域名跳转、或者建站系统把未知路径 fallback 成了首页 HTML（返回 200 但内容是网页）。点一次「检测线上密钥文件」会直接指出具体原因。此外 Bing 当日提交配额耗尽时部分接口也会返回 403，可第二天再小批量试。
</details>

<details>
<summary><strong>Sitemap 里没有 lastmod 字段怎么办？</strong></summary>

没有 `lastmod` 时，工具无法知道老页面内容被改过。修改旧页面后，请在网页下方的「手动指定 URL」文本框里粘贴该页面地址单独推送。
</details>

<details>
<summary><strong>推送中途点了「取消推送」，之前推的会丢吗？</strong></summary>

不会。当前这一批跑完后任务会安全停止，**已经返回 200/202 的批次照常记入 `state.json`**；没来得及发的 URL 下次增量推送会自动补上，不会重复推已成功的部分。
</details>

---

<p align="center"><a href="#top">↑ 返回顶部</a></p>
