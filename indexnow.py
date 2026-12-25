#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IndexNow 独立站手动推送工具（零第三方依赖，Python 3.8+）

用法：
  python indexnow.py ui                  # 启动本地网页操作界面（推荐）
  python indexnow.py init --site https://www.example.com
  python indexnow.py check-key           # 检查线上密钥文件是否可被 Bing 验证
  python indexnow.py preview             # 预览 sitemap 抓取与增量变更
  python indexnow.py push                # 推送新增/变更 URL
  python indexnow.py push --all          # 全量推送
  python indexnow.py push --url https://www.example.com/a --url https://www.example.com/b
  python indexnow.py push --file urls.txt --dry-run
"""

import argparse
import concurrent.futures
import gzip
import hashlib
import json
import os
import random
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
STATE_PATH = BASE_DIR / "state.json"
KEY_DIR = BASE_DIR / "key_files"
LOG_DIR = BASE_DIR / "logs"

DEFAULT_ENDPOINTS = {
    "global": "https://api.indexnow.org/indexnow",
    "bing": "https://www.bing.com/indexnow",
}
USER_AGENT = "Mozilla/5.0 (compatible; IndexNow-Manual-Pusher/1.0)"
KEY_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,128}$")
MAX_BATCH = 10000
DEFAULT_TIMEOUT = 25


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def now_iso():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _bi(lang, zh, en):
    return en if lang == "en" else zh


def log_line(message):
    LOG_DIR.mkdir(exist_ok=True)
    line = f"[{now_iso()}] {message}"
    with open(LOG_DIR / "push.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def normalize_site_url(site_url):
    site_url = (site_url or "").strip()
    if not site_url:
        raise ValueError("请填写网站域名，例如 https://www.example.com")
    if not site_url.startswith(("http://", "https://")):
        site_url = "https://" + site_url
    parsed = urllib.parse.urlparse(site_url)
    if not parsed.netloc:
        raise ValueError(f"无法识别的域名: {site_url}")
    scheme = parsed.scheme.lower()
    host = parsed.netloc.lower()
    return f"{scheme}://{host}"


def generate_key():
    return uuid.uuid4().hex


def validate_key(key):
    if not KEY_PATTERN.match(key or ""):
        raise ValueError("密钥必须为 8~128 位，只能包含大小写字母、数字和连字符(-)")
    return key


def build_ssl_context(verify=True):
    if not verify:
        return ssl._create_unverified_context()
    ctx = ssl.create_default_context()
    # 兼容 Windows 系统证书库（公司代理 / 本地代理 HTTPS 拦截的根证书通常装在 Windows 证书库里）
    if sys.platform.startswith("win") and hasattr(ssl, "enum_certificates"):
        for store in ("ROOT", "CA", "ADDRESSBOOK"):
            try:
                certs = ssl.enum_certificates(store)
            except Exception:
                continue
            for cert, enc, _trust in certs:
                try:
                    if enc == "x509_asn":
                        ctx.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(cert))
                    else:
                        ctx.load_verify_locations(cadata=cert.decode("ascii"))
                except Exception:
                    pass
    return ctx


_DEFAULT_SSL_CTX = build_ssl_context(True)
_UNVERIFIED_SSL_CTX = ssl._create_unverified_context()


def http_open(url, method="GET", payload=None, timeout=DEFAULT_TIMEOUT, headers=None, verify_ssl=True):
    hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    ctx = _DEFAULT_SSL_CTX if verify_ssl else _UNVERIFIED_SSL_CTX
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def load_json(path, default):
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def save_json(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def default_config():
    return {
        "site_url": "",
        "sitemap_url": "",
        "key": "",
        "key_location": "",
        "endpoint": DEFAULT_ENDPOINTS["global"],
        "batch_size": 1000,
        "request_interval": 1.0,
        "timeout": DEFAULT_TIMEOUT,
        "max_retries": 3,
        "verify_ssl": True,
        "sitemap_workers": 4,
        "key_grace_seconds": 12,
        "key_grace_retries": 2,
        "exclude_patterns": [],
    }


def load_config():
    cfg = default_config()
    cfg.update(load_json(CONFIG_PATH, {}))
    return cfg


def save_config(cfg):
    save_json(CONFIG_PATH, cfg)


def effective_key_location(cfg):
    if cfg.get("key_location"):
        return cfg["key_location"].strip()
    base = normalize_site_url(cfg["site_url"])
    return f"{base}/{cfg['key']}.txt"


def write_key_file(key):
    KEY_DIR.mkdir(exist_ok=True)
    # 严格 UTF-8 无 BOM，内容仅为密钥本身（无多余空格/换行）
    path = KEY_DIR / f"{key}.txt"
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(key)
    return path


# ---------------------------------------------------------------------------
# 密钥文件在线验证
# ---------------------------------------------------------------------------

def check_key_file(cfg, lang="zh"):
    key = cfg.get("key", "")
    try:
        validate_key(key)
    except ValueError as e:
        return {"ok": False, "message": str(e) if lang != "en" else "Invalid key format (8-128 letters, digits or hyphens).", "checks": []}

    expected_host = normalize_site_url(cfg["site_url"])
    key_url = effective_key_location(cfg)
    checks = []
    result = {
        "ok": False,
        "key_url": key_url,
        "expected_host": expected_host,
        "message": "",
        "checks": checks,
    }

    verify_ssl = bool(cfg.get("verify_ssl", True))
    fallback_unverified = False
    try:
        try:
            cm = http_open(key_url, timeout=int(cfg.get("timeout", DEFAULT_TIMEOUT)), verify_ssl=verify_ssl)
        except Exception as first_err:
            if verify_ssl and "CERTIFICATE_VERIFY_FAILED" in str(first_err):
                fallback_unverified = True
                cm = http_open(key_url, timeout=int(cfg.get("timeout", DEFAULT_TIMEOUT)), verify_ssl=False)
            else:
                raise
        with cm as resp:
            status = resp.status
            final_url = resp.geturl()
            content_type = resp.headers.get("Content-Type", "")
            raw = resp.read(65536)
        if fallback_unverified:
            checks.append(_bi(lang,
                "提示: 本机代理的 SSL 证书链不被标准库直接信任，本地检测已临时跳过证书链校验；搜索引擎服务器从公网直连你的网站，不受本机代理影响。",
                "Note: local proxy SSL chain is not trusted by Python's default CA store, so local cert verification was bypassed for this check. Search engines fetch your site from the public internet and are unaffected by your local proxy."))
        elif not verify_ssl:
            checks.append(_bi(lang,
                "提示: 已在设置中关闭 SSL 证书校验，本次仅跳过证书校验读取内容。",
                "Note: SSL certificate verification is disabled in settings; content was fetched without cert verification."))
    except urllib.error.HTTPError as e:
        checks.append(_bi(lang,
            f"HTTP 状态码: {e.code}（需要 200；404 通常表示文件尚未上传或路径不对）",
            f"HTTP status: {e.code} (expected 200; 404 usually means the file is not uploaded or path is wrong)"))
        result["message"] = _bi(lang,
            f"无法访问密钥文件（HTTP {e.code}）。请先把密钥文件上传到网站对应位置。",
            f"Key file is not accessible (HTTP {e.code}). Please upload the key file to the matching path on your site.")
        return result
    except Exception as e:
        checks.append(_bi(lang, f"请求异常: {e}", f"Request error: {e}"))
        result["message"] = _bi(lang, f"请求密钥文件失败: {e}", f"Failed to fetch key file: {e}")
        return result

    checks.append(_bi(lang, f"HTTP 状态码: {status}", f"HTTP status: {status}"))
    if status != 200:
        result["message"] = _bi(lang,
            f"密钥文件返回 HTTP {status}，需要返回 200。",
            f"Key file returned HTTP {status}; expected 200.")
        return result

    exp_host_only = urllib.parse.urlparse(expected_host).netloc.lower()
    final_host_only = urllib.parse.urlparse(final_url).netloc.lower()
    if final_host_only != exp_host_only:
        checks.append(_bi(lang,
            f"跳转后域名: {final_url}（跨域名跳转会验证失败）",
            f"Redirected to: {final_url} (cross-domain redirects fail verification)"))
        result["message"] = _bi(lang,
            "密钥 URL 跳转到了其他域名（或 www/非 www 不一致），Bing 会判定验证失败。",
            "Key URL redirects to a different host (or www vs non-www mismatch); Bing will fail verification.")
        return result
    if final_url.rstrip("/") != key_url.rstrip("/"):
        checks.append(_bi(lang,
            f"发生跳转 -> {final_url}（同域名跳转，继续检查内容）",
            f"Redirected -> {final_url} (same-host redirect; checking content)"))
    else:
        checks.append(_bi(lang, f"最终地址未跳转: {final_url}", f"No redirect, final URL: {final_url}"))

    if raw.startswith(b"\xef\xbb\xbf"):
        checks.append(_bi(lang,
            "警告: 文件包含 UTF-8 BOM，部分验证器可能判定内容不匹配，建议使用本工具下载的密钥文件",
            "Warning: file contains a UTF-8 BOM which may cause mismatch; use the .txt file downloaded from this tool"))
    else:
        checks.append(_bi(lang, "编码检查: 无 BOM", "Encoding check: no UTF-8 BOM"))

    if "text/html" in content_type.lower():
        checks.append(_bi(lang,
            f"警告: Content-Type 为 {content_type}（理想应为 text/plain）",
            f"Warning: Content-Type is {content_type} (ideally text/plain)"))

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        checks.append(_bi(lang, "文件不是有效的 UTF-8 文本", "File is not valid UTF-8 text"))
        result["message"] = _bi(lang,
            "密钥文件不是 UTF-8 文本（可能上传后被当成了网页或二进制文件）。",
            "Key file is not UTF-8 text (may have been stored as HTML/binary).")
        return result

    if text == key:
        checks.append(_bi(lang, "文件内容与密钥完全一致 ✔", "File content matches key exactly ✔"))
        result["ok"] = True
        result["message"] = _bi(lang,
            "密钥文件验证通过！可以开始推送 URL。",
            "Key file verified! You can start pushing URLs.")
    elif text.strip() == key:
        checks.append(_bi(lang,
            "文件内容去除首尾空白后与密钥一致（存在换行/空格，通常可用）",
            "Content matches after trimming whitespace (trailing newline/space present; usually fine)"))
        result["ok"] = True
        result["message"] = _bi(lang,
            "密钥文件基本可用（含首尾空白）。若后续提交返回 403，请换成纯密钥无换行版本。",
            "Key file is usable (contains leading/trailing whitespace). If pushes return 403, upload a clean no-newline version.")
    else:
        preview = text[:200].replace("\n", "\\n")
        checks.append(_bi(lang, f"文件实际内容预览: {preview!r}", f"Actual content preview: {preview!r}"))
        result["message"] = _bi(lang,
            "密钥文件内容不正确：文件里应当只包含密钥字符串本身（也不能是首页 HTML）。",
            "Incorrect key file content: file must contain only the key string itself (not homepage HTML).")
    return result


# ---------------------------------------------------------------------------
# Sitemap 抓取与解析
# ---------------------------------------------------------------------------

def local_name(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def fetch_url_bytes(url, timeout=DEFAULT_TIMEOUT, verify_ssl=True):
    with http_open(url, timeout=timeout, verify_ssl=verify_ssl) as resp:
        raw = resp.read()
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
        return raw


def parse_sitemap_xml(xml_bytes):
    """返回 (kind, entries)
    kind == 'index' 时 entries 为子 sitemap URL 列表；
    kind == 'urlset' 时 entries 为 [(url, lastmod), ...]。
    只取 <url> 直属的 <loc>，避免误抓 <image:loc>。
    """
    root = ET.fromstring(xml_bytes)
    kind = local_name(root.tag)
    if kind == "sitemapindex":
        locs = []
        for sm in root:
            if local_name(sm.tag) != "sitemap":
                continue
            for child in sm:
                if local_name(child.tag) == "loc" and child.text:
                    locs.append(child.text.strip())
        return "index", locs
    entries = []
    for node in root.iter():
        if local_name(node.tag) != "url":
            continue
        loc, lastmod = None, ""
        for child in node:
            cname = local_name(child.tag)
            if cname == "loc" and child.text:
                loc = child.text.strip()
            elif cname == "lastmod" and child.text:
                lastmod = child.text.strip()
        if loc:
            entries.append((loc, lastmod))
    return "urlset", entries


def _fetch_one_sitemap(sm_url, timeout, verify_ssl):
    """供线程池调用的单文件抓取函数，隔离异常不中断整体任务。"""
    try:
        raw = fetch_url_bytes(sm_url, timeout=timeout, verify_ssl=verify_ssl)
        kind, entries = parse_sitemap_xml(raw)
        return sm_url, kind, entries, None
    except Exception as e:
        code = getattr(e, "code", None)
        msg = f"HTTP {code}" if code else str(e)
        return sm_url, None, [], msg


def clean_page_url(parsed):
    return urllib.parse.urlunparse(parsed._replace(
        scheme=parsed.scheme.lower(), netloc=parsed.netloc.lower(), fragment=""
    ))


def collect_sitemap_urls(sitemap_url, cfg, max_sitemaps=300):
    """并发递归抓取 sitemap（支持 sitemap index 与 .gz），单个子文件失败跳过并记录错误。"""
    timeout = int(cfg.get("timeout", DEFAULT_TIMEOUT))
    verify_ssl = bool(cfg.get("verify_ssl", True))
    workers = max(1, min(int(cfg.get("sitemap_workers", 4)), 12))
    expected_netloc = urllib.parse.urlparse(normalize_site_url(cfg["site_url"])).netloc.lower()
    exclude_patterns = [re.compile(p) for p in cfg.get("exclude_patterns", []) if p]

    queue = [sitemap_url]
    queued_set = {sitemap_url}
    visited = set()
    url_map = {}
    sitemaps_read = 0
    sitemaps_failed = 0
    errors = []
    skipped_external = 0
    skipped_excluded = 0
    has_lastmod = False

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        while queue and len(visited) < max_sitemaps:
            wave = []
            while queue and len(visited) + len(wave) < max_sitemaps:
                u = queue.pop(0)
                if u not in visited:
                    wave.append(u)
                    visited.add(u)
            if not wave:
                break
            futures = [pool.submit(_fetch_one_sitemap, u, timeout, verify_ssl) for u in wave]
            for fut in futures:
                sm_url, kind, entries, err = fut.result()
                if err is not None:
                    sitemaps_failed += 1
                    if len(errors) < 20:
                        errors.append(f"{sm_url} ({err})")
                    continue
                sitemaps_read += 1
                if kind == "index":
                    for child in entries:
                        if child not in queued_set and child not in visited and len(queued_set) < max_sitemaps:
                            queued_set.add(child)
                            queue.append(child)
                    continue
                for loc, lastmod in entries:
                    parsed = urllib.parse.urlparse(loc)
                    if parsed.netloc.lower() != expected_netloc:
                        skipped_external += 1
                        continue
                    clean = clean_page_url(parsed)
                    if any(p.search(clean) for p in exclude_patterns):
                        skipped_excluded += 1
                        continue
                    url_map[clean] = lastmod
                    if lastmod:
                        has_lastmod = True

    meta = {
        "sitemaps_read": sitemaps_read,
        "sitemaps_failed": sitemaps_failed,
        "errors": errors,
        "skipped_external": skipped_external,
        "skipped_excluded": skipped_excluded,
        "has_lastmod": has_lastmod,
        "truncated": bool(queue),
    }
    return url_map, meta


# ---------------------------------------------------------------------------
# 增量状态与推送
# ---------------------------------------------------------------------------

def load_state():
    return load_json(STATE_PATH, {"urls": {}, "updated_at": None})


def save_state(state):
    save_json(STATE_PATH, state)


def lastmod_key(lm):
    """将 W3C / ISO8601 lastmod 归一化为可比较的时间戳键，避免纯格式差异造成假变更。"""
    s = (lm or "").strip()
    if not s:
        return None
    try:
        iso = (s[:-1] + "+00:00") if s.endswith(("Z", "z")) else s
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return ("ts", round(dt.timestamp()))
    except ValueError:
        return ("raw", s)


def lastmod_timestamp(lm):
    k = lastmod_key(lm)
    return float(k[1]) if (k and k[0] == "ts") else 0.0


def compute_diff(url_map, state):
    """返回 (新增列表, 变更列表)；变更列表按 lastmod 从新到旧排序，优先推最新修改的页面。"""
    known = state.get("urls", {})
    new_urls, changed_urls = [], []
    for u, lm in url_map.items():
        if u not in known:
            new_urls.append(u)
        elif lm and lastmod_key(lm) != lastmod_key(known.get(u) or ""):
            changed_urls.append(u)
    changed_urls.sort(key=lambda u: lastmod_timestamp(url_map.get(u)), reverse=True)
    return new_urls, changed_urls


def chunks(seq, size):
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def normalize_urls(raw_urls, cfg):
    expected = urllib.parse.urlparse(normalize_site_url(cfg["site_url"])).netloc.lower()
    valid, invalid = [], []
    seen = set()
    for item in raw_urls:
        u = (item or "").strip()
        if not u or u.startswith("#"):
            continue
        p = urllib.parse.urlparse(u)
        if p.scheme not in ("http", "https") or p.netloc.lower() != expected:
            invalid.append(u)
            continue
        clean = clean_page_url(p)
        if clean not in seen:
            seen.add(clean)
            valid.append(clean)
    return valid, invalid


def post_batch(endpoint, payload, timeout=DEFAULT_TIMEOUT, max_retries=3, verify_ssl=True):
    attempt = 0
    saw_429 = False
    while True:
        try:
            with http_open(endpoint, method="POST", payload=payload, timeout=timeout, verify_ssl=verify_ssl) as resp:
                body = resp.read(2048).decode("utf-8", errors="replace").strip()
                return {"status": resp.status, "ok": resp.status in (200, 202), "body": body, "saw_429": saw_429}
        except urllib.error.HTTPError as e:
            body = e.read(2048).decode("utf-8", errors="replace").strip()
            if e.code == 429:
                saw_429 = True
            retryable = e.code == 429 or 500 <= e.code < 600
            if retryable and attempt < max_retries:
                retry_after = e.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else (2 ** attempt + random.uniform(0.5, 1.5))
                except ValueError:
                    wait = 2 ** attempt + 1
                time.sleep(min(wait, 60))
                attempt += 1
                continue
            return {"status": e.code, "ok": False, "body": body, "saw_429": saw_429}
        except Exception as e:
            if attempt < max_retries:
                time.sleep(min(2 ** attempt + 1, 30))
                attempt += 1
                continue
            return {"status": 0, "ok": False, "body": f"网络异常: {e}", "saw_429": saw_429}


def describe_status(status, lang="zh"):
    zh_map = {
        200: "已接收（密钥已验证）",
        202: "已接收（搜索引擎稍后验证密钥，属正常首次提交响应）",
        400: "请求格式错误",
        403: "密钥验证未通过或当日提交配额已用尽（请确认密钥文件可访问，并检查 Bing 后台配额）",
        422: "URL 与 host 不一致或参数不合法",
        429: "触发频率限制（已自动重试仍失败，请降低推送频率）",
    }
    en_map = {
        200: "Accepted (key validated)",
        202: "Accepted (engine will verify key asynchronously; normal on first push)",
        400: "Bad request (malformed payload)",
        403: "Key verification failed or daily submission quota exhausted",
        422: "URL host mismatch or invalid parameter schema",
        429: "Rate limit exceeded (still failing after retries; reduce push frequency)",
    }
    if lang == "en":
        return en_map.get(status, "Network error or server failure")
    return zh_map.get(status, "网络错误或服务器异常")


def run_push(cfg, url_map=None, explicit_urls=None, mode="changed", dry_run=False, limit=0, progress_cb=None, should_stop=None, lang="zh"):
    """
    返回结构化推送结果。仅对返回 200/202 的批次更新本地 state。
    progress_cb 会收到 event='start' 初始化事件与 event='batch' 批次进度事件。
    should_stop() 返回 True 时在下一批前安全停止，已成功的批次照常写入 state。
    """
    state = load_state()
    meta = {}
    invalid_urls = []

    if explicit_urls is not None:
        target_urls, invalid_urls = normalize_urls(explicit_urls, cfg)
        url_map = url_map or {}
        push_map = {u: url_map.get(u, "") for u in target_urls}
        mode_label = _bi(lang, "指定 URL", "Manual URLs")
    else:
        if url_map is None:
            sitemap_url = cfg.get("sitemap_url") or (normalize_site_url(cfg["site_url"]).rstrip("/") + "/sitemap.xml")
            url_map, meta = collect_sitemap_urls(sitemap_url, cfg)
        new_urls, changed_urls = compute_diff(url_map, state)
        summary_diff = (len(new_urls), len(changed_urls))
        if mode == "all":
            push_map = dict(url_map)
            mode_label = _bi(lang, "全量", "Full Sitemap")
        else:
            push_map = {u: url_map[u] for u in (new_urls + changed_urls)}
            mode_label = _bi(lang, "增量(新增+变更)", "Incremental (new + changed)")

    ordered = list(push_map.keys())
    if limit and limit > 0:
        ordered = ordered[:limit]
    total = len(ordered)

    batch_size = max(1, min(int(cfg.get("batch_size", 1000)), MAX_BATCH))
    endpoint = cfg.get("endpoint") or DEFAULT_ENDPOINTS["global"]
    host = urllib.parse.urlparse(normalize_site_url(cfg["site_url"])).netloc.lower()
    key = cfg.get("key", "")
    validate_key(key)
    key_location = effective_key_location(cfg)
    timeout = int(cfg.get("timeout", DEFAULT_TIMEOUT))
    max_retries = int(cfg.get("max_retries", 3))

    summary = {
        "mode": mode_label,
        "dry_run": dry_run,
        "total": total,
        "sitemap_total": len(url_map or {}),
        "new_count": 0,
        "changed_count": 0,
        "invalid_urls": invalid_urls[:50],
        "invalid_count": len(invalid_urls),
        "succeeded_urls": 0,
        "failed_urls": 0,
        "batches": [],
        "stopped_early": False,
        "meta": meta,
    }

    if explicit_urls is None:
        summary["new_count"], summary["changed_count"] = summary_diff

    batches = list(chunks(ordered, batch_size))
    updated_urls = {}
    base_interval = max(0.0, float(cfg.get("request_interval", 1.0)))
    current_interval = base_interval
    max_interval_used = current_interval
    clean_streak = 0
    saw_rate_limit = False
    seen_accept = False
    verify_ssl = bool(cfg.get("verify_ssl", True))
    key_grace_retries = max(0, int(cfg.get("key_grace_retries", 2)))
    key_grace_seconds = max(0.0, float(cfg.get("key_grace_seconds", 12)))
    summary["rate_limited"] = False
    summary["max_interval_used"] = max_interval_used
    summary["cancelled"] = False
    summary["unprocessed_urls"] = 0

    if progress_cb:
        progress_cb({
            "event": "start", "total": total, "batches_total": len(batches),
            "batch_size": batch_size, "mode_label": mode_label,
        })

    cancelled = False
    for idx, batch in enumerate(batches, start=1):
        if not dry_run and should_stop and should_stop():
            cancelled = True
            summary["cancelled"] = True
            summary["unprocessed_urls"] = sum(len(b) for b in batches[idx - 1:])
            break
        payload = {
            "host": host,
            "key": key,
            "keyLocation": key_location,
            "urlList": batch,
        }
        if dry_run:
            info = {"batch": idx, "count": len(batch), "status": "DRY-RUN", "ok": True,
                    "message": _bi(lang, "预演模式，未实际发送", "Dry run — not sent"), "sample": batch[:3]}
        else:
            resp = post_batch(endpoint, payload, timeout=timeout, max_retries=max_retries, verify_ssl=verify_ssl)
            grace_used = 0
            # 首次提交 Bing 后台异步校验密钥期间，首批请求可能暂时返回 403，给予短暂宽限重试
            while resp["status"] == 403 and not seen_accept and grace_used < key_grace_retries:
                grace_used += 1
                if key_grace_seconds > 0:
                    time.sleep(key_grace_seconds)
                resp = post_batch(endpoint, payload, timeout=timeout, max_retries=max_retries, verify_ssl=verify_ssl)
            status = resp["status"]
            info = {
                "batch": idx,
                "count": len(batch),
                "status": status,
                "ok": resp["ok"],
                "message": describe_status(status, lang) if status else resp["body"],
            }
            if grace_used:
                info["message"] += _bi(lang,
                    f"（已自动等待并重试 {grace_used} 次）",
                    f" (auto-retried after grace period {grace_used}x)")
            if resp["body"] and not resp["ok"]:
                info["detail"] = resp["body"][:300]
            log_line(f"push batch={idx} count={len(batch)} status={status} ok={resp['ok']} host={host}")

            # 自适应限流控制：遇到 429 拉大间隔；连续顺利后缓慢回落到基准间隔
            if resp.get("saw_429") or status == 429:
                saw_rate_limit = True
                current_interval = min(max(current_interval * 2, 3.0), 60.0)
                clean_streak = 0
            elif resp["ok"]:
                clean_streak += 1
                if clean_streak >= 5 and current_interval > base_interval:
                    current_interval = max(base_interval, round(current_interval * 0.8, 2))
            max_interval_used = max(max_interval_used, current_interval)

        summary["batches"].append(info)
        if info["ok"]:
            summary["succeeded_urls"] += len(batch)
            if not dry_run:
                seen_accept = True
            for u in batch:
                updated_urls[u] = push_map.get(u, "")
        else:
            summary["failed_urls"] += len(batch)
            # 确定性配置/配额错误（400/403/422）在宽限重试后仍失败则及时止损，避免无效刷请求
            if not dry_run and info["status"] in (400, 403, 422):
                summary["stopped_early"] = True
                remaining = sum(len(b) for b in batches[idx:])
                summary["failed_urls"] += remaining
                break

        if progress_cb:
            ev = dict(info)
            ev.update({
                "event": "batch",
                "processed": summary["succeeded_urls"] + summary["failed_urls"],
                "succeeded_urls": summary["succeeded_urls"],
                "failed_urls": summary["failed_urls"],
                "batches_done": idx,
                "batches_total": len(batches),
            })
            progress_cb(ev)

        if not dry_run and idx < len(batches) and current_interval > 0:
            time.sleep(current_interval)

    summary["rate_limited"] = saw_rate_limit
    summary["max_interval_used"] = round(max_interval_used, 2)

    if not dry_run and updated_urls:
        known = state.get("urls", {})
        known.update(updated_urls)
        state["urls"] = known
        state["updated_at"] = now_iso()
        save_state(state)

    summary["finished_at"] = now_iso()
    summary["known_urls_after"] = len(state.get("urls", {}))
    return summary


# ---------------------------------------------------------------------------
# 后台异步推送任务（供前端实时进度条轮询）
# ---------------------------------------------------------------------------

_JOB_LOCK = threading.Lock()
_JOB_STOP = None
_PUSH_JOB = {}


def _job_snapshot():
    with _JOB_LOCK:
        snap = dict(_PUSH_JOB)
        snap["events"] = list(_PUSH_JOB.get("events", []))
        return snap


def start_push_job(body):
    global _JOB_STOP
    cfg = load_config()
    mode = body.get("mode", "changed")
    dry_run = bool(body.get("dry_run"))
    limit = max(0, int(body.get("limit") or 0))
    urls_text = body.get("urls", "")
    lang = body.get("lang", "zh")
    stop_event = threading.Event()

    with _JOB_LOCK:
        if _PUSH_JOB.get("running"):
            raise ValueError("已有推送任务正在运行中，请等待完成或先取消当前任务")
        _JOB_STOP = stop_event
        _PUSH_JOB.clear()
        _PUSH_JOB.update({
            "running": True,
            "phase": "preparing" if mode == "manual" else "fetching",
            "percent": 0.0, "total": 0, "processed": 0,
            "succeeded_urls": 0, "failed_urls": 0,
            "batches_done": 0, "batches_total": 0, "batch_size": 0,
            "elapsed": 0.0, "last_status": None,
            "last_message": _bi(lang, "正在整理 URL...", "Preparing URLs...") if mode == "manual" else _bi(lang, "正在抓取并解析 Sitemap...", "Fetching and parsing Sitemap..."),
            "events": [], "result": None, "error": None,
            "cancel_requested": False, "dry_run": dry_run,
        })

    t0 = time.time()

    def on_progress(ev):
        kind = ev.get("event")
        if kind == "start":
            with _JOB_LOCK:
                _PUSH_JOB.update(
                    phase="pushing", total=ev["total"], batches_total=ev["batches_total"],
                    batch_size=ev["batch_size"],
                    last_message=_bi(lang, f"共 {ev['total']} 个 URL，分 {ev['batches_total']} 批提交",
                                    f"{ev['total']} URLs across {ev['batches_total']} batches"),
                    elapsed=round(time.time() - t0, 1),
                )
        elif kind == "batch":
            with _JOB_LOCK:
                planned = _PUSH_JOB.get("total") or 0
                pct = min(100.0, (ev["processed"] / planned * 100.0) if planned else 0.0)
                msg = _bi(lang, f"第 {ev['batch']} 批（{ev['count']} 个）→ HTTP {ev['status']}",
                          f"Batch {ev['batch']} ({ev['count']} URLs) -> HTTP {ev['status']}")
                _PUSH_JOB["events"].append({"text": msg, "ok": ev["ok"], "status": ev["status"]})
                _PUSH_JOB["events"] = _PUSH_JOB["events"][-30:]
                _PUSH_JOB.update(
                    processed=ev["processed"], succeeded_urls=ev["succeeded_urls"],
                    failed_urls=ev["failed_urls"], batches_done=ev["batches_done"],
                    batches_total=ev["batches_total"], last_status=ev["status"],
                    last_message=ev["message"], percent=round(pct, 1),
                    elapsed=round(time.time() - t0, 1),
                )

    def worker():
        try:
            if mode == "manual":
                res = run_push(cfg, explicit_urls=urls_text.splitlines(), dry_run=dry_run, limit=limit,
                               progress_cb=on_progress, should_stop=stop_event.is_set, lang=lang)
            else:
                res = run_push(cfg, mode=mode, dry_run=dry_run, limit=limit,
                               progress_cb=on_progress, should_stop=stop_event.is_set, lang=lang)
            res["ok"] = True
            with _JOB_LOCK:
                _PUSH_JOB["result"] = res
                _PUSH_JOB["phase"] = "done"
                _PUSH_JOB["running"] = False
                total = _PUSH_JOB.get("total") or 0
                if res.get("cancelled"):
                    _PUSH_JOB["percent"] = round(min(100.0, (_PUSH_JOB["processed"] / total * 100.0) if total else 100.0), 1)
                else:
                    _PUSH_JOB["percent"] = 100.0
                _PUSH_JOB["succeeded_urls"] = res["succeeded_urls"]
                _PUSH_JOB["failed_urls"] = res["failed_urls"]
                _PUSH_JOB["last_message"] = _bi(lang, "任务已取消（已推送部分已记录）", "Cancelled (completed batches saved)") if res.get("cancelled") else _bi(lang, "推送完成", "Push complete")
                _PUSH_JOB["elapsed"] = round(time.time() - t0, 1)
        except Exception as e:
            with _JOB_LOCK:
                _PUSH_JOB["error"] = str(e)
                _PUSH_JOB["phase"] = "done"
                _PUSH_JOB["running"] = False
                _PUSH_JOB["last_message"] = f"任务出错：{e}"
                _PUSH_JOB["elapsed"] = round(time.time() - t0, 1)

    threading.Thread(target=worker, daemon=True).start()
    return True


def cancel_push_job():
    with _JOB_LOCK:
        if not _PUSH_JOB.get("running"):
            return False
        if _JOB_STOP is not None:
            _JOB_STOP.set()
        _PUSH_JOB["cancel_requested"] = True
        _PUSH_JOB["last_message"] = "正在等待当前批次完成后取消..."
        return True


# ---------------------------------------------------------------------------
# 本地网页界面
# ---------------------------------------------------------------------------

# 前端页面独立放在 ui.html 中，每次请求动态读取，修改样式后刷新浏览器即可生效
def load_web_html():
    return (BASE_DIR / "ui.html").read_text(encoding="utf-8")




def make_handler():
    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw) if raw else {}

        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/" or parsed.path == "/index.html":
                body = load_web_html().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif parsed.path == "/api/push/status":
                self._send_json(_job_snapshot())
            elif parsed.path == "/api/config":
                cfg = load_config()
                if not cfg.get("key"):
                    cfg["key"] = generate_key()
                    save_config(cfg)
                write_key_file(cfg["key"])
                st = load_state()
                self._send_json({
                    "config": cfg,
                    "known_urls": len(st.get("urls", {})),
                    "updated_at": st.get("updated_at"),
                })
            elif parsed.path == "/api/download-key":
                cfg = load_config()
                key = cfg.get("key") or generate_key()
                body = key.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{key}.txt"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self._send_json({"ok": False, "message": "Not Found"}, status=404)

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            try:
                body = self._read_body()
                cfg = load_config()
                if parsed.path == "/api/config":
                    lang = body.pop("lang", "zh")
                    merged = dict(cfg)
                    merged.update(body)
                    merged["site_url"] = normalize_site_url(merged["site_url"])
                    if not merged.get("sitemap_url"):
                        merged["sitemap_url"] = merged["site_url"].rstrip("/") + "/sitemap.xml"
                    validate_key(merged.get("key", ""))
                    merged["batch_size"] = max(1, min(int(merged.get("batch_size") or 1000), MAX_BATCH))
                    merged["request_interval"] = max(0.0, float(merged.get("request_interval") or 0))
                    save_config(merged)
                    write_key_file(merged["key"])
                    self._send_json({"ok": True, "message": _bi(lang,
                        "配置已保存，密钥文件已生成到 key_files 目录。",
                        "Configuration saved. Key file generated in the key_files directory.")})

                elif parsed.path == "/api/generate-key":
                    key = generate_key()
                    cfg["key"] = key
                    cfg["key_location"] = ""
                    save_config(cfg)
                    write_key_file(key)
                    self._send_json({"ok": True, "key": key})

                elif parsed.path == "/api/check-key":
                    self._send_json(check_key_file(cfg, lang=body.get("lang", "zh")))

                elif parsed.path == "/api/preview":
                    sm = cfg.get("sitemap_url") or (normalize_site_url(cfg["site_url"]).rstrip("/") + "/sitemap.xml")
                    url_map, meta = collect_sitemap_urls(sm, cfg)
                    nu, ch = compute_diff(url_map, load_state())
                    self._send_json({
                        "ok": True, "total": len(url_map), "new_count": len(nu),
                        "changed_count": len(ch), "meta": meta, "samples": list(url_map.keys())[:15],
                    })

                elif parsed.path == "/api/push/start":
                    try:
                        start_push_job(body)
                        self._send_json({"ok": True})
                    except ValueError as ve:
                        self._send_json({"ok": False, "message": str(ve)})

                elif parsed.path == "/api/push/cancel":
                    self._send_json({"ok": cancel_push_job()})

                elif parsed.path == "/api/push":
                    mode = body.get("mode", "changed")
                    dry_run = bool(body.get("dry_run"))
                    limit = max(0, int(body.get("limit") or 0))
                    lang = body.get("lang", "zh")
                    if mode == "manual":
                        raw_urls = body.get("urls", "").splitlines()
                        summary = run_push(cfg, explicit_urls=raw_urls, dry_run=dry_run, limit=limit, lang=lang)
                    else:
                        summary = run_push(cfg, mode=mode, dry_run=dry_run, limit=limit, lang=lang)
                    summary["ok"] = True
                    self._send_json(summary)

                else:
                    self._send_json({"ok": False, "message": "Not Found"}, status=404)
            except Exception as e:
                self._send_json({"ok": False, "message": str(e)}, status=200)

    return Handler


def start_ui(port=8765, open_browser=True):
    # 端口占用时自动向后寻找可用端口
    server = None
    for p in range(port, port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), make_handler())
            port = p
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError("未找到可用本地端口（8765~8784）")
    url = f"http://127.0.0.1:{port}"
    print(f"IndexNow 推送工具已启动: {url}")
    print("按 Ctrl+C 停止服务。")
    log_line(f"UI started at {url}")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(description="IndexNow 独立站手动推送工具")
    sub = p.add_subparsers(dest="cmd")

    p_init = sub.add_parser("init", help="初始化配置并生成密钥")
    p_init.add_argument("--site", required=True)
    p_init.add_argument("--sitemap", default="")
    p_init.add_argument("--key", default="")
    p_init.add_argument("--key-location", default="")
    p_init.add_argument("--bing-only", action="store_true", help="使用 Bing 专用端点")

    sub.add_parser("check-key", help="检测线上密钥文件")
    p_prev = sub.add_parser("preview", help="预览 Sitemap 与增量")
    _ = p_prev

    p_push = sub.add_parser("push", help="推送 URL")
    p_push.add_argument("--all", action="store_true", help="全量推送 sitemap 中的 URL")
    p_push.add_argument("--url", action="append", default=[], help="指定单个 URL（可重复）")
    p_push.add_argument("--file", help="包含 URL 列表的 txt 文件（每行一个）")
    p_push.add_argument("--dry-run", action="store_true")
    p_push.add_argument("--limit", type=int, default=0)

    p_ui = sub.add_parser("ui", help="启动本地网页界面")
    p_ui.add_argument("--port", type=int, default=8765)
    p_ui.add_argument("--no-browser", action="store_true")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd == "ui":
        start_ui(port=args.port, open_browser=not args.no_browser)
        return 0

    cfg = load_config()
    if args.cmd == "init":
        cfg["site_url"] = normalize_site_url(args.site)
        cfg["sitemap_url"] = args.sitemap or (cfg["site_url"].rstrip("/") + "/sitemap.xml")
        cfg["key"] = args.key or cfg.get("key") or generate_key()
        cfg["key_location"] = args.key_location or ""
        if args.bing_only:
            cfg["endpoint"] = DEFAULT_ENDPOINTS["bing"]
        validate_key(cfg["key"])
        save_config(cfg)
        path = write_key_file(cfg["key"])
        print(f"配置已保存: {CONFIG_PATH}")
        print(f"密钥文件已生成: {path}")
        print(f"请将 {path.name} 上传到 {normalize_site_url(cfg['site_url'])} 根目录后，运行 python indexnow.py check-key")
        return 0

    if args.cmd == "check-key":
        res = check_key_file(cfg)
        for line in res["checks"]:
            print(" -", line)
        print(res["message"])
        return 0 if res["ok"] else 1

    if args.cmd == "preview":
        sm = cfg.get("sitemap_url") or (normalize_site_url(cfg["site_url"]).rstrip("/") + "/sitemap.xml")
        url_map, meta = collect_sitemap_urls(sm, cfg)
        nu, ch = compute_diff(url_map, load_state())
        print(json.dumps({"total": len(url_map), "new": len(nu), "changed": len(ch), "meta": meta,
                          "sample": list(url_map.keys())[:10]}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "push":
        explicit = None
        if args.url or args.file:
            explicit = list(args.url)
            if args.file:
                with open(args.file, "r", encoding="utf-8") as f:
                    explicit.extend(line.strip() for line in f if line.strip())
        summary = run_push(cfg, explicit_urls=explicit, mode="all" if args.all else "changed",
                           dry_run=args.dry_run, limit=args.limit)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary["failed_urls"] == 0 else 1

    build_parser().print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
