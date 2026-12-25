# indexnow-pusher

[![Tests](https://github.com/riceshowerX/indexnow-pusher/actions/workflows/tests.yml/badge.svg)](https://github.com/riceshowerX/indexnow-pusher/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.8%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-0%20(stdlib)-brightgreen)
![License](https://img.shields.io/badge/license-MIT-blue)

Push URLs to **Bing** and **IndexNow** from any website — **even if your CMS, SaaS site builder, or custom backend has no built-in IndexNow support**.

**English** | **[简体中文](#-中文说明)**

Built with pure Python standard library (zero `pip install` required). Includes a modern local Web dashboard with real-time push progress, a smart incremental diff engine, key verification checks, and resilient batch submission.

---

## ✨ Features

- **Zero dependencies** — pure Python 3.8+ standard library (`urllib`, `xml.etree`, `http.server`, `concurrent.futures`).
- **Modern local Web UI** — dashboard metrics, step-by-step cards, **real-time progress bar** (URL counts, batch progress, elapsed time, live batch feed), **cancel mid-run**, and automatic resume of progress display after browser refresh. Binds to `127.0.0.1` only (never exposed to your LAN).
- **Smart incremental sync (`state.json`)**
  - Normalizes `<lastmod>` to UTC timestamps so format/timezone formatting changes (`2026-12-23` vs `2026-12-23T00:00:00Z`) never trigger false-positive site-wide re-pushes.
  - **Priority queue**: brand-new pages first, then recently modified pages sorted by newest `lastmod`. When setting a `--limit` or per-run cap, the most valuable URLs go first.
  - **Strict delivery accounting**: only batches receiving `HTTP 200` or `202` are recorded as pushed. Failed, rate-limited, or unprocessed URLs are automatically retried on the next run.
- **Resilient Sitemap parser** — supports nested `<sitemapindex>`, `.xml.gz`, namespace-safe extraction (ignores `<image:loc>`), concurrent child sitemap fetching, domain filtering, and regex excludes. A single broken sub-sitemap is skipped with a warning instead of aborting the whole job.
- **Online key ownership self-check** — checks HTTP status, cross-domain redirects, UTF-8 BOM, HTML fallback pages (common on SPA hosting), and exact key content before you waste submissions. Compatible with Windows system certificate stores (corporate proxies).
- **Adaptive rate limiting & retries**
  - Exponential backoff honoring `Retry-After` on `429` and `5xx`.
  - Dynamically widens inter-batch delays on rate limits and gradually decays back when requests succeed.
  - Grace-period retries on early `403` responses while search engines finish async verification after an initial `202`.
- **Flexible inputs** — Sitemap, explicit CLI `--url` flags, URL list files (`--file`), or pasting URLs in the Web UI (handy for notifying Bing about deleted URLs).

## 📋 How IndexNow works without CMS support

IndexNow doesn't care *what software your website runs*. It only requires two things:

1. **A public key file on your domain**: `https://yourdomain.com/<key>.txt` containing only `<key>` (UTF-8, no BOM). This proves host ownership. It **must** be hosted on the **same host** as the URLs you submit (root is best; a subpath also works with `keyLocation`).
2. **HTTP POST requests to IndexNow**: your machine (or GitHub Actions) sends the URL list with `"host"`, `"key"`, `"keyLocation"` and `"urlList"`.

This tool handles step 2 (and generates/downloads the exact `.txt` file for step 1). The only hard requirement is being able to place one static `.txt` file on your website's domain.

---

## 🚀 Quick Start

### Option A: Local Web UI (easiest)

1. **Install Python 3.8+** (on Windows, make sure `Add python.exe to PATH` is checked).
2. Run:

   ```bash
   python indexnow.py ui
   ```
   Or double-click `start-ui.bat` on Windows. It opens `http://127.0.0.1:8765` automatically (ports auto-increment up to `8784` if busy).
3. In **Step 1**, enter your **Site URL** (exact scheme + host, e.g. `https://www.example.com` — `www` vs non-`www` must match!) and **Sitemap URL**.
4. Click **Generate key** (if needed) → **Save config** → **Download key file (.txt)**.
5. **Upload `<key>.txt` to your website's root directory** so `https://www.example.com/<key>.txt` opens in a browser and shows *only* the key. (If your builder only allows a subfolder, upload it there and fill the full URL into **Key file URL (`keyLocation`)**.)
6. In **Step 2**, click **Check online key file** until it passes, and **Preview Sitemap** to inspect counts.
7. In **Step 3**, click **Push new / changed URLs** and watch the real-time progress bar.

> First-time submissions may return **HTTP 202** ("received, key verification pending") — this is normal. Once verified, subsequent submissions return **HTTP 200**.

### Option B: Command Line

```bash
# 1. Initialize config and generate key + key file in key_files/
python indexnow.py init --site https://www.example.com --sitemap https://www.example.com/sitemap.xml
# Add --bing-only to use https://www.bing.com/indexnow instead of the shared endpoint

# 2. After uploading key_files/<key>.txt to your web root, verify it:
python indexnow.py check-key

# 3. Preview sitemap and incremental diff (sends nothing to search engines)
python indexnow.py preview

# 4. Push new & changed URLs
python indexnow.py push

# Common variants:
python indexnow.py push --dry-run                  # dry run (no network push to Bing)
python indexnow.py push --all --limit 500          # full sitemap, capped at 500 URLs
python indexnow.py push --url https://www.example.com/a --url https://www.example.com/b
python indexnow.py push --file urls.txt            # one URL per line
```

### Scheduled automatic runs

- **Windows Task Scheduler**: run `taskschd.msc` → *Create Basic Task* → Daily trigger → *Start a program* → select `run-incremental.bat` (it runs `indexnow.py push` in the script directory).
- **macOS / Linux cron**:
  ```cron
  17 3 * * * cd /path/to/indexnow-pusher && /usr/bin/python3 indexnow.py push >> logs/cron.log 2>&1
  ```
- **GitHub Actions**: see [`examples/github-actions.yml`](examples/github-actions.yml) for a scheduled workflow that persists incremental state with `actions/cache`.

## ⚙️ Configuration reference

Config is saved in `config.json` (git-ignored). Copy `config.example.json` to get started manually.

| Field | Default | Description |
|---|---|---|
| `site_url` | `""` | Base site URL, e.g. `https://www.example.com` (scheme + host must match live URLs). |
| `sitemap_url` | `<site_url>/sitemap.xml` | Sitemap URL (auto-recurses into nested sitemaps). |
| `key` | `""` | 8–128 chars: `a-z`, `A-Z`, `0-9`, `-`. |
| `key_location` | `<site_url>/<key>.txt` | Explicit public URL of your key file; overrides the default root location and is sent as `keyLocation`. |
| `endpoint` | `https://api.indexnow.org/indexnow` | Use `https://www.bing.com/indexnow` to push only to Bing. |
| `batch_size` | `1000` | URLs per POST batch (clamped to `1..10000`). |
| `request_interval` | `1.0` | Base seconds between batches (adaptively adjusted if `429` occurs). |
| `timeout` | `25` | HTTP request timeout in seconds. |
| `max_retries` | `3` | Retries per batch on `429` / `5xx` / network errors. |
| `verify_ssl` | `true` | Verify HTTPS certs. Windows system root CAs are loaded automatically for proxy setups. |
| `sitemap_workers` | `4` | Concurrent threads for fetching child sitemaps (`1..12`). |
| `key_grace_seconds` | `12` | Seconds to wait before retrying an early `403` (key verification pending). |
| `key_grace_retries` | `2` | Number of grace retries for early `403` before stopping. |
| `exclude_patterns` | `[]` | Regex strings; matching URLs are excluded from sitemap pushes. |

## 🔒 Privacy & Safety

- **Binds only to `127.0.0.1`**: nobody on your Wi-Fi or LAN can access your local UI.
- **Your runtime files are git-ignored**: `config.json`, `state.json`, `key_files/`, and `logs/` stay local.
- **Note on the IndexNow key**: the key file is publicly readable by design (Bing fetches it to verify you). Keep it unique to IndexNow and never reuse passwords or API tokens as your IndexNow key.
- **Respect Bing quotas**: IndexNow submissions are free, but Bing enforces daily per-site quotas. Prefer incremental pushes over repeated full-site pushes of unchanged pages.

## 🧪 Running tests

All tests run against local mock HTTP servers on `127.0.0.1` — no traffic is sent to real websites or search engines.

```bash
python -m unittest discover -s tests -v
```

## ❓ FAQ

**Why did I get HTTP 403?**
Either the key file isn't reachable at the exact host (`www` vs non-`www` mismatch, cross-domain redirect, HTML returned instead of plain text), content differs from `key`, or Bing's daily submission quota is exhausted. Run `check-key` first.

**Why does incremental push report 0 right after a full push?**
That's expected. `state.json` already recorded the URLs and their `lastmod` values; it will only push again once new URLs appear or `lastmod` changes. Use `--url` or `push --all` for manual exceptions.

**Can I host `<key>.txt` on an external CDN / GitHub Pages?**
No. Official IndexNow protocol requires the key file on the **same host** as the submitted URLs.

---

## 🇨🇳 中文说明

### 这是什么？
专门为「**建站系统后台不支持 IndexNow**」的独立站准备的本地推送工具。不需要建站平台内置功能，也不改网站一行代码：你在本机运行它，它自动抓 Sitemap、识别新增和修改过的 URL，再按 IndexNow 官方协议直接通知 Bing（或全局 IndexNow 节点）。

### 为什么能用？
IndexNow 官方协议只看两点：
1. 你的网站域名下能公开访问一个 `<密钥>.txt` 文件（文件里只有密钥字符串，用于向 Bing 证明域名归属）；
2. 有客户端向 IndexNow 接口发送 POST 请求提交 URL。

建站后台不支持 IndexNow 只影响第 2 点，而第 2 点完全可以由你自己的电脑或服务器完成。唯一硬性前提是：**你必须能把一个 `.txt` 文件放到你的域名下**（根目录最好；子目录也行，工具会自动附带 `keyLocation` 参数）。密钥文件**不能放在其他域名的图床或 CDN 上**。

### 界面与功能
- **网页可视化界面**：`python indexnow.py ui`（或双击 `start-ui.bat`）自动打开浏览器，按「① 站点与密钥配置 → ② 环境与收录检查 → ③ 提交 URL」三步操作即可。
- **实时进度条**：推送时实时显示百分比、已处理/成功/失败数、当前批次、耗时与批次日志；支持中途「取消推送」（已推成功的部分正常记账），刷新页面自动恢复进度显示。
- **智能增量去重**：只有返回 `200` / `202` 的批次才会写入 `state.json` 已推送记录；`lastmod` 会归一化成时间戳比较，避免格式差异导致全站误重推；限量推送时优先推新页面和最近修改的页面。
- **稳定的批量提交**：遇到 `429` 限流自动退避并拉大批次间隔；新站首次验证期短暂 `403` 自动宽限重试；单个子 sitemap 失败不影响其余页面推送。
- **密钥文件自检**：一键检测线上密钥文件是否返回 200、是否被跳转、是否是 HTML 假页面、内容是否与密钥一致。

### 3 分钟上手（Windows）
1. 安装 Python 3.8+（安装时勾选 *Add Python to PATH*），无需 `pip install` 任何第三方库。
2. 双击 `start-ui.bat`（或运行 `python indexnow.py ui`）。
3. 填写网站地址（例如 `https://www.example.com`，主站带不带 `www` 要和线上完全一致）和 Sitemap 地址，保存配置。
4. 点「下载密钥文件 (.txt)」，上传到网站**根目录**，确认浏览器打开 `https://你的域名/<密钥>.txt` 只显示那串密钥。
5. 点「检测线上密钥文件」确认变绿，再点「抓取并预览 Sitemap」。
6. 点「推送新增/变更 URL」。首次提交返回 `202` 是正常现象（表示 Bing 已收到、稍后验证密钥），验证通过后通常为 `200`。
7. 以后想每天自动跑：按 `Win+R` 输入 `taskschd.msc` 打开任务计划程序，新建每天执行的触发器，程序选择 `run-incremental.bat` 即可（自动增量推送，不重复刷旧页面）。

### 常见问题
- **返回 403**：先检查密钥文件是不是放对了主机（`www` 和裸域名不一致最常见）、文件内容是不是纯密钥（没有被 fallback 成网页）。也可能是当日 Bing 配额已用完。
- **刚全量推完点增量显示 0 个**：正常！增量模式只推新增或 `lastmod` 有变化的页面。修改旧页而 Sitemap 又没更新 `lastmod` 时，可手动粘贴 URL 推送。
- **Sitemap 里没有 `lastmod`**：老页面内容变更无法靠 Sitemap 自动识别，建议用「手动指定 URL」推送修改过的页面。

## License

[MIT](LICENSE) © riceshowerX
