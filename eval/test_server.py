#!/usr/bin/env python3
"""本地代理 server.py 的接口与前端联调检查。

注意：这里用一个本地 mock 上游模拟 DeepSeek 的 OpenAI 兼容响应，只验证
“server.py 请求/解析/错误处理 + 前端模型模式展示”这条链路是否通畅，
不代表真实模型生成质量（本环境没有 DEEPSEEK_API_KEY）。
"""
import json
import os
import pathlib
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "小红书素人发帖助手.html").resolve().as_uri()
checks = []


def check(name, ok, detail=""):
    checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:160] if detail and not ok else ""))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class MockUpstream(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        uc = json.loads(body["messages"][1]["content"])
        schema = str(uc.get("输出JSON格式", ""))
        section = uc.get("重写部分")
        if '"topics"' in schema:
            topics = []
            for i in range(10):
                t = "search" if i < 4 else ("save" if i < 7 else "comment")
                topics.append({"type": t, "title": "模拟模型选题 %d" % (i + 1), "why": "模拟洞察：结合岗位与素材"})
            data = {"topics": topics, "insight": "模拟模型洞察：来自本地 mock 上游"}
        elif section == "titles":
            data = {"titles": ["模拟新标题 A", "模拟新标题 B", "模拟新标题 C"]}
        elif section == "opening":
            data = {"opening": ["模拟新开头一行", "模拟新开头二行", "模拟新开头三行"]}
        elif section == "body":
            data = {"body": "模拟新正文：只替换正文部分。"}
        else:
            data = {
                "titles": ["模拟标题 1", "模拟标题 2", "模拟标题 3"],
                "covers": ["模拟封面\nA", "模拟封面\nB", "模拟封面\nC"],
                "opening": ["模拟开头 1", "模拟开头 2", "模拟开头 3"],
                "body": "【面试背景】模拟正文：来自本地 mock 上游，用于验证前端模型模式是否展示服务返回内容。",
                "tags": ["#模拟标签", "#面试复盘", "#求职"],
            }
        out = {"choices": [{"message": {"content": "```json\n" + json.dumps(data, ensure_ascii=False) + "\n```"}}]}
        raw = json.dumps(out, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


def http_json(url, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def wait_port(port, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        try:
            s = socket.create_connection(("127.0.0.1", port), 0.5)
            s.close()
            return True
        except Exception:
            time.sleep(0.15)
    return False


def main():
    mock_port = free_port()
    api_port = free_port()
    nokey_port = free_port()
    mock = ThreadingHTTPServer(("127.0.0.1", mock_port), MockUpstream)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    env = os.environ.copy()
    env.update({"DEEPSEEK_API_KEY": "test-key", "DEEPSEEK_BASE_URL": "http://127.0.0.1:%d/v1/chat/completions" % mock_port, "PORT": str(api_port)})
    proc = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env2 = os.environ.copy()
    env2.pop("DEEPSEEK_API_KEY", None)
    env2["PORT"] = str(nokey_port)
    proc2 = subprocess.Popen([sys.executable, str(ROOT / "server.py")], env=env2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert wait_port(api_port) and wait_port(nokey_port), "server.py 启动失败"
        st, h = http_json("http://127.0.0.1:%d/api/health" % api_port)
        check("health(有Key) 返回 ok/hasKey/model", st == 200 and h.get("ok") and h.get("hasKey") is True and h.get("model") == "deepseek-chat", h)
        st, h2 = http_json("http://127.0.0.1:%d/api/health" % nokey_port)
        check("health(无Key) hasKey=false", st == 200 and h2.get("ok") and h2.get("hasKey") is False, h2)
        sample_input = {"job": "产品运营", "company": "京东 · 一面", "experience": "模拟经历", "material": "", "style": "sincere", "goal": "分享面试准备经验"}
        st, r = http_json("http://127.0.0.1:%d/api/generate" % nokey_port, "POST", {"task": "topics", "input": sample_input})
        check("无Key调用返回 503 NO_API_KEY", st == 503 and r.get("error") == "NO_API_KEY", (st, r))
        st, r = http_json("http://127.0.0.1:%d/api/generate" % api_port, "POST", {"task": "topics", "input": sample_input})
        check("有Key调用 topics 成功", st == 200 and r.get("ok") and len(r["data"].get("topics", [])) == 10 and r.get("latencyMs") is not None, (st, str(r)[:120]))
        st, r = http_json("http://127.0.0.1:%d/api/generate" % api_port, "POST", {"task": "pack", "input": sample_input, "topic": {"title": "x", "type": "search"}})
        check("有Key调用 pack 成功", st == 200 and r.get("ok") and len(r["data"].get("titles", [])) == 3 and r["data"].get("body"), (st, str(r)[:120]))
        st, r = http_json("http://127.0.0.1:%d/api/generate" % api_port, "POST", {"task": "bad", "input": sample_input})
        check("非法 task 返回 400", st == 400 and r.get("error") == "BAD_REQUEST", (st, r))

        # 前端模型模式成功链路
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path="/usr/local/bin/chromium", headless=True)
            pg = b.new_page(viewport={"width": 1440, "height": 1000})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(HTML)
            pg.wait_for_timeout(300)
            pg.evaluate("localStorage.clear()")
            pg.reload()
            pg.wait_for_timeout(300)
            pg.click("#modelPill")
            pg.wait_for_timeout(120)
            pg.click('[data-mode="api"]')
            pg.fill("#apiEndpoint", "http://127.0.0.1:%d" % api_port)
            pg.click("#saveModelBtn")
            pg.wait_for_timeout(150)
            pg.click('[data-preset="ops"]')
            pg.click("#checkBtn")
            pg.wait_for_timeout(700)
            check("前端模型模式展示模型选题", pg.locator("#topicsView").is_visible() and "模拟模型选题 1" in pg.locator("#topicsGrid").inner_text() and "模拟模型洞察" in pg.locator("#insightBar").inner_text())
            pg.click('[data-use-topic="t1"]')
            pg.wait_for_timeout(700)
            check("前端模型模式展示模型创作包", pg.locator("#editorView").is_visible() and "模拟标题 1" in pg.locator("#titleOptions").inner_text() and "模拟正文" in pg.input_value("#bodyArea"))
            pg.click("#rewriteBodyBtn")
            pg.wait_for_timeout(500)
            check("前端模型模式单段重写正文", pg.input_value("#bodyArea") == "模拟新正文：只替换正文部分。" and pg.input_value("#openingArea").startswith("模拟开头 1"))
            check("前端模型模式无 page error", not errs, errs)
            b.close()
    finally:
        proc.terminate(); proc2.terminate(); mock.shutdown()
    passed = sum(1 for c in checks if c["ok"])
    out = {"total": len(checks), "passed": passed, "failed": len(checks) - passed, "mode": "mock-upstream (not real DeepSeek)", "checks": checks}
    (ROOT / "eval" / "report_server.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n%d/%d passed" % (passed, len(checks)))
    sys.exit(0 if passed == len(checks) else 1)


if __name__ == "__main__":
    main()