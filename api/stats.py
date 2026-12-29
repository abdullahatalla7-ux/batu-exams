import json
import os
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler

REDIS_URL = (os.environ.get("UPSTASH_REDIS_REST_URL") or "").strip().rstrip("/")
REDIS_TOKEN = (os.environ.get("UPSTASH_REDIS_REST_TOKEN") or "").strip()

ALLOWED_EVENTS = {
    "visit": "sanad:stats:total_views",
    "preview_pdf": "sanad:stats:previews",
    "download_pdf": "sanad:stats:downloads",
    "quiz_pdf": "sanad:stats:quizzes",
}


def egypt_today_key() -> str:
    # Egypt standard time offset (UTC+2)
    now_eg = datetime.now(timezone(timedelta(hours=2)))
    return f"sanad:stats:daily:{now_eg.strftime('%Y-%m-%d')}"


def redis_pipeline(commands):
    if not REDIS_URL or not REDIS_TOKEN:
        return None
    req = urllib.request.Request(
        f"{REDIS_URL}/pipeline",
        data=json.dumps(commands).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {REDIS_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _send_json(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _to_int(val):
    try:
        return int(val or 0)
    except Exception:
        return 0


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        if not REDIS_URL or not REDIS_TOKEN:
            _send_json(self, 200, {"ok": False, "message": "not_configured"})
            return
        try:
            today_key = egypt_today_key()
            res = redis_pipeline([
                ["GET", today_key],
                ["GET", "sanad:stats:total_views"],
                ["GET", "sanad:stats:previews"],
                ["GET", "sanad:stats:downloads"],
                ["GET", "sanad:stats:quizzes"],
                ["HGETALL", "sanad:stats:files"],
            ])
            raw_files = res[5].get("result") if res and len(res) > 5 else []
            top_files = {}
            if isinstance(raw_files, list):
                for i in range(0, len(raw_files) - 1, 2):
                    top_files[str(raw_files[i])] = _to_int(raw_files[i + 1])
            elif isinstance(raw_files, dict):
                top_files = {str(k): _to_int(v) for k, v in raw_files.items()}

            _send_json(self, 200, {
                "ok": True,
                "today_views": _to_int(res[0].get("result")),
                "total_views": _to_int(res[1].get("result")),
                "previews": _to_int(res[2].get("result")),
                "downloads": _to_int(res[3].get("result")),
                "quizzes": _to_int(res[4].get("result")),
                "top_files": top_files,
            })
        except Exception:
            _send_json(self, 500, {"ok": False, "message": "redis_error"})

    def do_POST(self):
        if not REDIS_URL or not REDIS_TOKEN:
            _send_json(self, 200, {"ok": False, "message": "not_configured"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, 4096)) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8") or "{}")
            event = str(data.get("event") or "").strip()
            file_name = str(data.get("file") or "").strip()[:140]
            if event not in ALLOWED_EVENTS:
                _send_json(self, 400, {"ok": False, "message": "invalid_event"})
                return

            cmds = [["INCR", ALLOWED_EVENTS[event]]]
            if event == "visit":
                today_key = egypt_today_key()
                cmds.append(["INCR", today_key])
                cmds.append(["EXPIRE", today_key, 60 * 60 * 24 * 90])
            elif file_name:
                cmds.append(["HINCRBY", "sanad:stats:files", file_name, 1])

            redis_pipeline(cmds)
            _send_json(self, 200, {"ok": True})
        except Exception:
            _send_json(self, 500, {"ok": False, "message": "redis_error"})
