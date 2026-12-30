import json
import os
import re
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler

GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

MAX_INPUT_CHARS = 9000

MODE_PROMPTS = {
    "summarize": (
        "أنت مساعد مذاكرة جامعي ذكي. لخّص النص التالي في نقاط واضحة ومرتبة بالعربي "
        "(ولو النص إنجليزي، احتفظ بالمصطلحات المهمة بالإنجليزي مع شرح بسيط). "
        "ركّز على الأفكار الرئيسية والتعريفات والمقارنات المهمة للامتحان."
    ),
    "important": (
        "أنت مساعد مذاكرة ليلة الامتحان. استخرج من النص التالي أهم النقط اللي غالباً تيجي في الامتحان "
        "(تعريفات، علّل/ليه، مقارنات، أرقام أو قواعد أساسية) في قائمة مختصرة وواضحة."
    ),
    "quiz": (
        "أنت مدرّب امتحانات جامعي. من النص التالي اعمل 5 أسئلة تدريبية متنوعة "
        "(اختيار من متعدد وصح/خطأ) مع الإجابة الصحيحة وشرح من سطر واحد في الآخر."
    ),
    "quiz_json": (
        "أنت مدرّب امتحانات جامعي. من النص أو اسم المادة التالي اعمل بالظبط 5 أسئلة اختيار من متعدد (4 اختيارات لكل سؤال). "
        "أرجع JSON array فقط بدون أي كلام قبله أو بعده وبدون markdown fences، بهذا الشكل بالظبط:\n"
        '[{"question":"نص السؤال؟","options":["أ","ب","ج","د"],"answer_index":0,"explanation":"شرح مختصر من سطر واحد"}]'
    ),
    "flashcards_json": (
        "أنت مدرّب حفظ سريع ليلة الامتحان. من النص أو اسم المادة التالي اعمل بالظبط 8 فلاش كاردز مركّزة (سؤال/مصطلح على الوجه، وإجابة/تعريف قصير ومباشر على الظهر). "
        "أرجع JSON array فقط بدون أي كلام قبله أو بعده وبدون markdown fences، بهذا الشكل بالظبط:\n"
        '[{"front":"المصطلح أو السؤال","back":"الإجابة المختصرة والواضحة"}]'
    ),
    "mnemonic": (
        "أنت خبير بصمجة ذكية وربط ذهني للطلاب المصريين. حوّل النص التالي لطريقة حفظ سريعة وممتعة "
        "(اختصارات حروف، تشبيه من الحياة اليومية، جملة سهلة تتحفظ، أو قصة قصيرة). اكتب بالعامية المصرية الواضحة."
    ),
    "explain_simple": (
        "اشرح النص أو المفهوم التالي ببساطة شديدة كأنك بتشرحه لصاحبك قبل الامتحان بنص ساعة، "
        "واستخدم مثال واحد واقعي من الحياة اليومية لتثبيت الفكرة."
    ),
    "ask": (
        "أنت مساعد مذاكرة جامعي ودود ومختصر. جاوب على سؤال الطالب بوضوح وبأسلوب سهل يفهمه بسرعة."
    ),
}


def _http_post_json(url, payload, headers=None, timeout=22):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": "BATU-Exams-Web/2.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ask_groq(system_prompt, user_text, max_tokens=1600):
    if not GROQ_KEY:
        return None
    url = "https://api.groq.com/openai/v1/chat/completions"
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0.4,
        "max_tokens": max_tokens,
    }
    res = _http_post_json(url, payload, headers={"Authorization": f"Bearer {GROQ_KEY}"})
    return (res.get("choices") or [{}])[0].get("message", {}).get("content")


def ask_gemini(system_prompt, user_text, max_tokens=1600):
    if not GEMINI_KEY:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_KEY}"
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"parts": [{"text": user_text}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": max_tokens},
    }
    res = _http_post_json(url, payload)
    cands = res.get("candidates") or []
    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
    return "".join(p.get("text", "") for p in parts).strip() or None


def _extract_json_array(raw_text):
    if not raw_text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE | re.MULTILINE)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            return parsed
    except Exception:
        pass
    m = re.search(r"\[\s*\{[\s\S]*\}\s*\]", cleaned)
    if m:
        try:
            parsed = json.loads(m.group(0))
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    return None


def generate_answer(mode, text):
    sys_prompt = MODE_PROMPTS.get(mode, MODE_PROMPTS["ask"])
    errors = []
    max_tok = 2000 if mode in ("quiz_json", "flashcards_json") else 1400

    if GROQ_KEY:
        try:
            out = ask_groq(sys_prompt, text, max_tokens=max_tok)
            if out:
                return out, "Groq"
        except Exception as e:
            errors.append(f"Groq: {e}")

    if GEMINI_KEY:
        try:
            out = ask_gemini(sys_prompt, text, max_tokens=max_tok)
            if out:
                return out, "Gemini"
        except Exception as e:
            errors.append(f"Gemini: {e}")

    if not GROQ_KEY and not GEMINI_KEY:
        raise RuntimeError("NO_KEYS_CONFIGURED")
    raise RuntimeError("; ".join(errors) or "ALL_PROVIDERS_FAILED")


class handler(BaseHTTPRequestHandler):
    def _send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send_json(200, {"ok": True})

    def do_GET(self):
        self._send_json(200, {
            "ok": True,
            "service": "Sanad AI Studio v4 (3TA)",
            "groq_ready": bool(GROQ_KEY),
            "gemini_ready": bool(GEMINI_KEY),
            "modes": list(MODE_PROMPTS.keys()),
        })

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8") or "{}")
            text = str(data.get("text") or "").strip()
            mode = str(data.get("mode") or "ask").strip()

            if not text:
                self._send_json(400, {"ok": False, "error": "اكتب سؤال أو الصق نص المحاضرة الأول."})
                return

            if len(text) > MAX_INPUT_CHARS:
                text = text[:MAX_INPUT_CHARS]

            answer, provider = generate_answer(mode, text)
            resp = {"ok": True, "answer": answer, "provider": provider}
            if mode in ("quiz_json", "flashcards_json"):
                parsed = _extract_json_array(answer)
                if parsed is not None:
                    resp["items"] = parsed
            self._send_json(200, resp)
        except RuntimeError as e:
            if str(e) == "NO_KEYS_CONFIGURED":
                self._send_json(503, {
                    "ok": False,
                    "error": "لسه ما ضفتش GROQ_API_KEY أو GEMINI_API_KEY في Vercel Environment Variables.",
                })
            else:
                self._send_json(502, {"ok": False, "error": "حصل ضغط مؤقت على محرك الذكاء الاصطناعي، جرّب تاني بعد ثواني."})
        except Exception:
            import traceback
            traceback.print_exc()
            self._send_json(500, {"ok": False, "error": "حصل خطأ غير متوقع، حاول تاني."})