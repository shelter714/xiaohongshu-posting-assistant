#!/usr/bin/env python3
"""本地模型代理服务（v0.2）。

- API Key 只从服务端环境变量 DEEPSEEK_API_KEY 读取，不下发给前端。
- 默认调用 DeepSeek 的 OpenAI 兼容 chat/completions 接口，可用环境变量覆盖地址与模型名：
  DEEPSEEK_BASE_URL（默认 https://api.deepseek.com/v1/chat/completions）
  DEEPSEEK_MODEL（默认 deepseek-chat）
- 仅用 Python 标准库，启动：DEEPSEEK_API_KEY=... python3 server.py
"""
import json
import os
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8787"))
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1/chat/completions")

SYSTEM_PROMPT = (
    "你是“发帖搭子”，帮大学生把校园经历整理成小红书笔记，场景包括求职/实习、考研/保研、竞赛/科研/项目、社团/学生工作、其他校园经历。"
    "必须严格遵守：只使用用户提供的事实（场景、岗位/方向/项目/组织、公司/学校/角色、本次经历、真实素材），"
    "不得编造用户没有提供的公司、学校、数字、面试/考核问题、奖项、结果或经历；素材不足时不要补造事实，可在 why/正文里提示用户补充。"
    "语言自然、像真人笔记，避免“不是……而是……”等模板腔。"
    "只输出合法 JSON，不要输出 Markdown 代码块或额外解释。"
)

SCHEMAS = {
    "topics": '{"topics":[{"type":"search|save|comment","title":"...","why":"..."}],"insight":"..."}。要求：恰好 10 条，4 条 search、3 条 save、3 条 comment；why 要说明与用户素材或岗位的联系。',
    "pack": '{"titles":["...","...","..."],"covers":["...","...","..."],"opening":["...","...","..."],"body":"...","tags":["#..."]}。要求：titles 恰好 3 个；covers 恰好 3 个，每个最多两行；opening 恰好 3 行；body 用【】分节：求职场景用【面试背景】【我的真实素材】【高频问题与回答思路】【复盘与避坑】【互动】，其他场景用【经历背景】【我的真实素材】【关键细节与我的做法】【复盘与避坑】【互动】；tags 5-8 个。',
    "rewrite": {
        "titles": '{"titles":["...","...","..."]}。要求：只重写 3 个标题，保持与用户素材一致，不编造。',
        "opening": '{"opening":["...","...","..."]}。要求：只重写开头 3 行，不要改正文，不编造。',
        "body": '{"body":"..."}。要求：只重写正文，保留开头，不编造用户未提供的事实。'
    }
}


class ModelOutputError(Exception):
    pass


def _call_model(messages):
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.7,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        BASE_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + api_key},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read().decode("utf-8")
    obj = json.loads(raw)
    content = obj["choices"][0]["message"]["content"]
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        cleaned = cleaned.strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end < 0:
        raise ModelOutputError("模型返回内容不是 JSON 对象")
    try:
        return json.loads(cleaned[start : end + 1])
    except Exception as e:
        raise ModelOutputError("模型返回的 JSON 无法解析：%s" % str(e)[:120])


def build_messages(body):
    task = body.get("task")
    if task == "topics":
        schema = SCHEMAS["topics"]
    elif task == "pack":
        schema = SCHEMAS["pack"]
    elif task == "rewrite":
        section = body.get("section")
        if section not in SCHEMAS["rewrite"]:
            raise ValueError("section 必须是 titles / opening / body")
        schema = SCHEMAS["rewrite"][section]
    else:
        raise ValueError("task 必须是 topics / pack / rewrite")
    user_content = {
        "输入": body.get("input"),
        "已选切入点": body.get("topic"),
        "表达偏好": body.get("style"),
        "创作目标": body.get("goal"),
        "当前内容": body.get("current"),
        "重写部分": body.get("section") if task == "rewrite" else None,
        "输出JSON格式": schema,
    }
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(user_content, ensure_ascii=False)},
    ]


class Handler(BaseHTTPRequestHandler):
    server_version = "PostingAssistantLocal/0.2"

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, status, obj):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._cors()
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path.split("?")[0] == "/api/health":
            self._json(200, {
                "ok": True,
                "hasKey": bool(os.environ.get("DEEPSEEK_API_KEY", "").strip()),
                "model": MODEL,
            })
            return
        self._json(404, {"ok": False, "error": "NOT_FOUND"})

    def do_POST(self):
        if self.path.split("?")[0] != "/api/generate":
            self._json(404, {"ok": False, "error": "NOT_FOUND"})
            return
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length > 200_000:
            self._json(413, {"ok": False, "error": "TOO_LARGE"})
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            self._json(400, {"ok": False, "error": "BAD_JSON"})
            return
        if not os.environ.get("DEEPSEEK_API_KEY", "").strip():
            self._json(503, {"ok": False, "error": "NO_API_KEY", "message": "服务端未配置 DEEPSEEK_API_KEY"})
            return
        started = time.time()
        try:
            data = _call_model(build_messages(body))
            self._json(200, {"ok": True, "data": data, "latencyMs": int((time.time() - started) * 1000), "model": MODEL})
        except ModelOutputError as e:
            self._json(502, {"ok": False, "error": "BAD_MODEL_OUTPUT", "message": str(e)})
        except ValueError as e:
            self._json(400, {"ok": False, "error": "BAD_REQUEST", "message": str(e)})
        except urllib.error.HTTPError as e:
            try:
                detail = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                detail = ""
            self._json(502, {"ok": False, "error": "UPSTREAM_HTTP", "message": "上游模型返回 HTTP %s %s" % (e.code, detail)})
        except Exception as e:
            self._json(502, {"ok": False, "error": "UPSTREAM_ERROR", "message": "调用模型失败：%s" % str(e)[:200]})

    def log_message(self, fmt, *args):
        print("[server] " + fmt % args)


if __name__ == "__main__":
    assert HOST in ("127.0.0.1", "localhost", "0.0.0.0")
    print(f"Local model proxy listening on http://{HOST}:{PORT} (model={MODEL}, key={'configured' if os.environ.get('DEEPSEEK_API_KEY') else 'missing'})")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()