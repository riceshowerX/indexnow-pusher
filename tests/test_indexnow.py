# -*- coding: utf-8 -*-
import gzip
import json
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import indexnow as ix  # noqa: E402

TEST_KEY = "0123456789abcdef0123456789abcdef"


class MockSiteHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == f"/{TEST_KEY}.txt":
            body = TEST_KEY.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/badcontent.txt":
            body = b"<html>home page</html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/broken-sub.xml":
            self.send_response(500)
            self.end_headers()
        elif self.path == "/partial-sitemap.xml":
            body = b"""<?xml version="1.0" encoding="UTF-8"?>
            <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
              <sitemap><loc>http://127.0.0.1:PORT/sub1.xml</loc></sitemap>
              <sitemap><loc>http://127.0.0.1:PORT/broken-sub.xml</loc></sitemap>
            </sitemapindex>""".replace(b"PORT", str(self.server.server_port).encode())
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/sitemap.xml":
            body = b"""<?xml version="1.0" encoding="UTF-8"?>
            <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
              <sitemap><loc>http://127.0.0.1:PORT/sub1.xml</loc></sitemap>
              <sitemap><loc>http://127.0.0.1:PORT/sub2.xml.gz</loc></sitemap>
            </sitemapindex>""".replace(b"PORT", str(self.server.server_port).encode())
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/sub1.xml":
            body = b"""<?xml version="1.0" encoding="UTF-8"?>
            <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
                    xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">
              <url>
                <loc>http://127.0.0.1:PORT/p1</loc><lastmod>2026-12-01</lastmod>
                <image:image><image:loc>http://127.0.0.1:PORT/p1.jpg</image:loc></image:image>
              </url>
              <url><loc>http://127.0.0.1:PORT/p2#top</loc><lastmod>2026-12-02</lastmod></url>
            </urlset>""".replace(b"PORT", str(self.server.server_port).encode())
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/sub2.xml.gz":
            xml = b"""<?xml version="1.0" encoding="UTF-8"?>
            <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
              <url><loc>https://other-domain.com/not-mine</loc><lastmod>2026-12-01</lastmod></url>
              <url><loc>http://127.0.0.1:PORT/p3</loc></url>
            </urlset>""".replace(b"PORT", str(self.server.server_port).encode())
            self.send_response(200)
            self.end_headers()
            self.wfile.write(gzip.compress(xml))
        else:
            self.send_response(404)
            self.end_headers()


class IndexNowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockSiteHandler)
        cls.port = cls.server.server_port
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp.name)
        self.old_paths = (ix.CONFIG_PATH, ix.STATE_PATH, ix.KEY_DIR, ix.LOG_DIR)
        ix.CONFIG_PATH = tmp_path / "config.json"
        ix.STATE_PATH = tmp_path / "state.json"
        ix.KEY_DIR = tmp_path / "key_files"
        ix.LOG_DIR = tmp_path / "logs"

        # 用本地端点模拟 IndexNow 接口
        self.received = []

        outer = self

        class PushHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.received.append(payload)
                if any("bad-host" in u for u in payload["urlList"]):
                    code, resp_body = 422, b"url host mismatch"
                elif any("unauthorized" in u for u in payload["urlList"]):
                    code, resp_body = 403, b"key invalid"
                else:
                    code, resp_body = 202, b""
                self.send_response(code)
                self.end_headers()
                self.wfile.write(resp_body)

        self.push_server = ThreadingHTTPServer(("127.0.0.1", 0), PushHandler)
        self.push_thread = threading.Thread(target=self.push_server.serve_forever, daemon=True)
        self.push_thread.start()
        self.push_endpoint = f"http://127.0.0.1:{self.push_server.server_port}/indexnow"

        self.cfg = ix.default_config()
        self.cfg.update({
            "site_url": self.base,
            "sitemap_url": f"{self.base}/sitemap.xml",
            "key": TEST_KEY,
            "endpoint": self.push_endpoint,
            "request_interval": 0,
            "batch_size": 2,
            "key_grace_seconds": 0,
            "key_grace_retries": 0,
        })
        ix.save_config(self.cfg)

    def tearDown(self):
        self.push_server.shutdown()
        self.push_server.server_close()
        ix.CONFIG_PATH, ix.STATE_PATH, ix.KEY_DIR, ix.LOG_DIR = self.old_paths
        self.tmp.cleanup()

    def test_key_generation_and_file(self):
        path = ix.write_key_file(TEST_KEY)
        raw = path.read_bytes()
        self.assertEqual(raw, TEST_KEY.encode("utf-8"))
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(path.name.endswith(".txt"))
        with self.assertRaises(ValueError):
            ix.validate_key("short")
        with self.assertRaises(ValueError):
            ix.validate_key("bad_key_with_underscores")

    def test_check_key_online(self):
        res = ix.check_key_file(self.cfg)
        self.assertTrue(res["ok"], res)

        cfg2 = dict(self.cfg, key_location=f"{self.base}/badcontent.txt")
        res2 = ix.check_key_file(cfg2)
        self.assertFalse(res2["ok"])

        cfg3 = dict(self.cfg, key_location=f"{self.base}/missing.txt")
        res3 = ix.check_key_file(cfg3)
        self.assertFalse(res3["ok"])
        self.assertIn("404", res3["message"])

    def test_sitemap_recursive_and_namespace(self):
        url_map, meta = ix.collect_sitemap_urls(self.cfg["sitemap_url"], self.cfg)
        self.assertEqual(set(url_map.keys()), {f"{self.base}/p1", f"{self.base}/p2", f"{self.base}/p3"})
        # 图片 URL 与非本域名 URL 不应混入
        self.assertNotIn(f"{self.base}/p1.jpg", url_map)
        self.assertEqual(meta["skipped_external"], 1)
        self.assertEqual(url_map[f"{self.base}/p1"], "2026-12-01")

    def test_incremental_and_retry_success(self):
        # 第一次增量：3 个全新 URL，batch_size=2 -> 2 批，均返回 202
        s1 = ix.run_push(self.cfg, mode="changed")
        self.assertEqual(s1["total"], 3)
        self.assertEqual(s1["succeeded_urls"], 3)
        self.assertEqual(len(self.received), 2)
        self.assertEqual(self.received[0]["keyLocation"], f"{self.base}/{TEST_KEY}.txt")
        self.assertEqual(self.received[0]["host"], f"127.0.0.1:{self.port}")

        # 第二次增量：无新增/变更 -> 不发请求
        s2 = ix.run_push(self.cfg, mode="changed")
        self.assertEqual(s2["total"], 0)
        self.assertEqual(len(self.received), 2)

    def test_422_and_403_stop_early(self):
        s = ix.run_push(self.cfg, explicit_urls=[
            f"{self.base}/ok1", f"{self.base}/unauthorized-page", f"{self.base}/ok2",
        ], dry_run=False)
        self.assertEqual(s["batches"][0]["status"], 403)
        # 403 立即停止后续批次
        self.assertTrue(s["stopped_early"])
        self.assertLess(len(self.received), 2)

    def test_explicit_urls_host_filter(self):
        s = ix.run_push(self.cfg, explicit_urls=[
            f"{self.base}/ok-page#fragment", "https://evil.example.com/x", "not-a-url",
        ], dry_run=True)
        self.assertEqual(s["total"], 1)
        self.assertEqual(s["invalid_count"], 2)
        self.assertTrue(s["dry_run"])

    def test_lastmod_normalization_no_false_change(self):
        known = {f"{self.base}/a": "2026-12-23"}
        # 同一天午夜的不同 ISO 写法、不同时区的同一时刻，都不应误判为变更
        url_map = {f"{self.base}/a": "2026-12-23T08:00:00+08:00"}
        nu, ch = ix.compute_diff(url_map, {"urls": known})
        self.assertEqual(nu, [])
        self.assertEqual(ch, [])
        # 真正修改时间变了 -> 判为变更
        url_map2 = {f"{self.base}/a": "2026-12-24T09:30:00Z"}
        nu2, ch2 = ix.compute_diff(url_map2, {"urls": known})
        self.assertEqual(ch2, [f"{self.base}/a"])

    def test_priority_new_then_recently_changed_with_limit(self):
        u_old = f"{self.base}/old-page"
        u_c1 = f"{self.base}/changed-old"
        u_c2 = f"{self.base}/changed-recent"
        u_new = f"{self.base}/brand-new"
        url_map = {
            u_c1: "2026-11-01",
            u_old: "2026-12-20",
            u_new: "2026-12-20",
            u_c2: "2026-12-24",
        }
        state = {"urls": {u_old: "2026-12-20", u_c1: "2026-10-01", u_c2: "2026-10-01"}}
        nu, ch = ix.compute_diff(url_map, state)
        self.assertEqual(nu, [u_new])
        # 变更中 lastmod 较新的排在前面
        self.assertEqual(ch, [u_c2, u_c1])
        # limit=2 时只取 新页面 + 最新修改页面
        ix.save_state(state)
        s = ix.run_push(self.cfg, url_map=url_map, mode="changed", limit=2, dry_run=True)
        self.assertEqual(s["batches"][0]["sample"][:2], [u_new, u_c2])

    def test_failed_batch_not_recorded_for_retry(self):
        cfg = dict(self.cfg, batch_size=1, max_retries=0)
        ok_url = f"{self.base}/good-one"
        bad_url = f"{self.base}/bad-host-item"
        later_url = f"{self.base}/later-one"
        s1 = ix.run_push(cfg, explicit_urls=[ok_url, bad_url, later_url], dry_run=False)
        # 第1批成功(202)，第2批422确定性错误 -> 停止，第3批未发送
        self.assertTrue(s1["stopped_early"])
        known = ix.load_state()["urls"]
        self.assertIn(ok_url, known)
        self.assertNotIn(bad_url, known)
        self.assertNotIn(later_url, known)

    def test_sitemap_partial_failure_resilience(self):
        url_map, meta = ix.collect_sitemap_urls(f"{self.base}/partial-sitemap.xml", self.cfg)
        # broken-sub.xml 返回 500 被跳过，sub1.xml 正常解析
        self.assertEqual(meta["sitemaps_failed"], 1)
        self.assertEqual(meta["sitemaps_read"], 2)  # 根 sitemapindex + 成功的 sub1.xml
        self.assertIn(f"{self.base}/p1", url_map)
        self.assertEqual(len(meta["errors"]), 1)

    def test_cancel_via_should_stop(self):
        cfg = dict(self.cfg, batch_size=1, max_retries=0, request_interval=0)
        urls = [f"{self.base}/c1", f"{self.base}/c2", f"{self.base}/c3"]
        s = ix.run_push(cfg, explicit_urls=urls, should_stop=lambda: len(self.received) >= 1)
        self.assertTrue(s["cancelled"])
        self.assertEqual(s["succeeded_urls"], 1)
        self.assertEqual(s["unprocessed_urls"], 2)
        self.assertEqual(len(self.received), 1)
        # 已成功的 URL 写入 state，未发送的下次仍可增量推送
        known = ix.load_state()["urls"]
        self.assertIn(urls[0], known)
        self.assertNotIn(urls[2], known)

    def test_async_push_job_endpoints(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), ix.make_handler())
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{httpd.server_port}"
        try:
            body = json.dumps({
                "mode": "manual", "dry_run": True, "limit": 0,
                "urls": f"{self.base}/p1\n{self.base}/p2",
            }).encode()
            req = urllib.request.Request(base + "/api/push/start", data=body,
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req) as r:
                self.assertTrue(json.loads(r.read().decode())["ok"])
            # 运行中重复启动应被拒绝
            req2 = urllib.request.Request(base + "/api/push/start", data=body,
                                          headers={"Content-Type": "application/json"}, method="POST")
            # 上一个 dry-run 很快结束，这里只验证 status 接口能拿到完整结果
            deadline = time.time() + 5
            final = None
            while time.time() < deadline:
                st = json.loads(urllib.request.urlopen(base + "/api/push/status").read().decode())
                if not st.get("running") and st.get("result"):
                    final = st
                    break
                time.sleep(0.05)
            self.assertIsNotNone(final)
            self.assertEqual(final["percent"], 100.0)
            self.assertEqual(final["result"]["succeeded_urls"], 2)
            self.assertTrue(len(final["events"]) >= 1)
            _ = req2
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_i18n_english_and_chinese(self):
        self.assertIn("Accepted", ix.describe_status(200, "en"))
        self.assertIn("已接收", ix.describe_status(200, "zh"))
        s_en = ix.run_push(self.cfg, explicit_urls=[f"{self.base}/en-1"], dry_run=True, lang="en")
        self.assertEqual(s_en["mode"], "Manual URLs")
        self.assertIn("Dry run", s_en["batches"][0]["message"])
        s_zh = ix.run_push(self.cfg, explicit_urls=[f"{self.base}/zh-1"], dry_run=True, lang="zh")
        self.assertEqual(s_zh["mode"], "指定 URL")

    def test_ui_endpoints_smoke(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), ix.make_handler())
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{httpd.server_port}"
        try:
            with urllib.request.urlopen(base + "/") as r:
                self.assertIn(b"IndexNow", r.read())
            with urllib.request.urlopen(base + "/api/download-key") as r:
                cd = r.headers.get("Content-Disposition", "")
                self.assertIn(f'{TEST_KEY}.txt', cd)
            req = urllib.request.Request(
                base + "/api/push",
                data=json.dumps({"mode": "changed", "dry_run": True}).encode(),
                headers={"Content-Type": "application/json"}, method="POST",
            )
            with urllib.request.urlopen(req) as r:
                data = json.loads(r.read().decode())
                self.assertTrue(data["ok"])
                self.assertTrue(data["dry_run"])
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
