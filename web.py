"""Browser mode: a tiny local web server (standard library only).

Security, following lessons from the reference project:
  * binds to 127.0.0.1 only
  * Host header must be localhost/127.0.0.1 (blocks DNS rebinding)
  * every POST needs a matching Origin AND a random per-run token
    (a web page can open requests to localhost; Origin + token stop other sites)
  * writes stay OFF by default; each write is confirmed in the page
"""
import hmac
import json
from urllib.parse import parse_qsl, urlsplit
import secrets
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from google.genai import types

import files
import nightabyss_core as core
import personal_api
import speech

INDEX_PATH = core.BASE_DIR / "web" / "index.html"
MAX_BODY = 600 * 1024  # personalization imports/exports can be large; still bounded
MAX_AUDIO = 6 * 1024 * 1024


def state_dict(brain):
    return {
        "version": core.VERSION, "model": brain.model,
        "persona": core.STATE["persona"], "personas": list(core.PERSONAS),
        "writes": core.STATE["writes"], "usage": core.usage_info(), "settings": core.settings_get(), "memory": {"on": core.STATE["memory"], "capture": core.STATE["capture"], "facts": len(core.memory_list()), "resumed": brain.resumed, "level": core.STATE["level"]}, "tts": speech.pick_tts(need_player=False), "roots": [str(r) for r in files.roots()],
        "tools": [{"name": n, "effect": e} for n, e in core.REGISTRY.items()],
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "NightAbyss/" + core.VERSION

    def log_message(self, *a):  # quiet
        pass

    # ---- checks ----
    def _hosts(self):
        p = self.server.port
        return {f"127.0.0.1:{p}", f"localhost:{p}"}

    def _host_ok(self):
        return self.headers.get("Host", "") in self._hosts()

    def _post_ok(self):
        origins = {f"http://{h}" for h in self._hosts()}
        token = self.headers.get("X-NightAbyss-Token", "")
        return (self._host_ok() and self.headers.get("Origin") in origins
                and hmac.compare_digest(token, self.server.token))

    # ---- helpers ----
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                         "connect-src 'self'; media-src blob:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return None
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return None

    # ---- routes ----
    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "bad host"})
        parts = urlsplit(self.path)
        if parts.path == "/api/gmail/email":
            if not hmac.compare_digest(self.headers.get("X-NightAbyss-Token", ""), self.server.token):
                return self._send(403, {"error": "bad token"})
            message_id = dict(parse_qsl(parts.query)).get("id", "")
            if not message_id or len(message_id) > 200:
                return self._send(400, {"error": "invalid message id"})
            try:
                from integrations.gmail.service import create_service
                service = create_service()
                detail = service.get_email(message_id)
                return self._send(200, {"mode": service.mode, "email": detail.to_dict()})
            except Exception as e:
                # Keep API errors bounded; never return credentials or raw provider responses.
                message = str(e)[:300] or "Could not open this email."
                return self._send(502, {"error": message})

        if parts.path == "/api/wake-state":
            if not hmac.compare_digest(self.headers.get("X-NightAbyss-Token", ""), self.server.token):
                return self._send(403, {"error": "bad token"})
            now = time.monotonic()
            with self.server.wake_lock:
                page_alive = now - self.server.voice_last_seen < 20.0
                active = page_alive and bool(self.server.voice_active)
                wake_count = self.server.wake_count
            return self._send(200, {"wake_count": wake_count, "page_alive": page_alive, "active": active})
        if parts.path.startswith("/api/personal/") or parts.path in ("/api/memories", "/api/context", "/api/audit"):
            if not hmac.compare_digest(self.headers.get("X-NightAbyss-Token", ""), self.server.token):
                return self._send(403, {"error": "bad token"})
            code, payload = personal_api.handle("GET", parts.path, dict(parse_qsl(parts.query)), None, self.server.brain)
            return self._send(code, payload)
        if parts.path in ("/", "/text", "/voice", "/personal"):
            page = INDEX_PATH if parts.path == "/text" else INDEX_PATH.with_name("personal.html" if parts.path == "/personal" else "voice.html")
            html = page.read_text().replace("__TOKEN__", self.server.token)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if parts.path.startswith("/preview/"):
            got = files.preview_bytes(parts.path[9:])
            return self._send(200, got[0], got[1]) if got else self._send(404, {"error": "gone"})
        if parts.path == "/api/history":
            if not hmac.compare_digest(self.headers.get("X-NightAbyss-Token", ""), self.server.token):
                return self._send(403, {"error": "bad token"})
            return self._send(200, core.history_recent(30) if core.STATE["memory"] else [])
        if parts.path == "/api/state":
            if not hmac.compare_digest(self.headers.get("X-NightAbyss-Token", ""), self.server.token):
                return self._send(403, {"error": "bad token"})
            return self._send(200, state_dict(self.server.brain))
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._post_ok():
            return self._send(403, {"error": "forbidden"})
        if self.path == "/api/stt":
            return self._stt()
        body = self._body()
        if body is None:
            return self._send(400, {"error": "bad request"})
        if self.path == "/api/wake-signal":
            with self.server.wake_lock:
                self.server.wake_count += 1
                count = self.server.wake_count
            return self._send(200, {"ok": True, "wake_count": count})
        if self.path == "/api/voice-state":
            active = body.get("active")
            if not isinstance(active, bool):
                return self._send(400, {"error": "active must be boolean"})
            with self.server.wake_lock:
                self.server.voice_active = active
                self.server.voice_last_seen = time.monotonic()
            return self._send(200, {"ok": True})
        if self.path.startswith("/api/personal/") or self.path == "/api/memories":
            code, payload = personal_api.handle("POST", self.path, {}, body, self.server.brain)
            return self._send(code, payload)
        route = {"/api/chat": self._chat, "/api/confirm": self._confirm,
                 "/api/command": self._command, "/api/tts": self._tts, "/api/plan": self._plan, "/api/undo": self._undo, "/api/export": self._export}.get(self.path)
        if not route:
            return self._send(404, {"error": "not found"})
        route(body)

    def _chat(self, body):
        brain, srv = self.server.brain, self.server
        text = str(body.get("text", "")).strip()[:4000]
        if not text:
            return self._send(400, {"error": "empty"})
        if not brain.lock.acquire(blocking=False):
            return self._send(409, {"error": "NightAbyssAgent is busy with another request."})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        # NIGHTABYSS_VOICE_PREVIEW_STREAM_LOCK_V1
        emit_lock = threading.Lock()

        def emit(ev):
            try:
                payload = (json.dumps(ev, ensure_ascii=False) + "\n").encode()
                # Tool callbacks can emit from different threads; keep NDJSON frames intact.
                with emit_lock:
                    self.wfile.write(payload)
                    self.wfile.flush()
            except (OSError, ValueError):
                pass  # client went away or closed the response

        def confirm(desc):
            cid = uuid.uuid4().hex
            entry = {"event": threading.Event(), "allow": False}
            srv.pending[cid] = entry
            emit({"type": "confirm", "id": cid, "text": desc})
            entry["event"].wait(120)  # no answer = deny
            srv.pending.pop(cid, None)
            return entry["allow"]

        core.set_event_sink(emit)
        core.set_hooks(notify=lambda m: emit({"type": "notify", "text": m}), confirm=confirm, emit=emit)
        try:
            emit({"type": "reply", "text": brain.ask(text)})
        except Exception as e:
            emit({"type": "error", "text": core.describe_error(e)})
        finally:
            core.set_hooks(None, None)
            core.set_event_sink(None)
            brain.lock.release()

    def _tts(self, body):
        wav = speech.synth_wav(str(body.get("text", "")))
        if not wav:
            return self._send(503, {"error": "no local speech engine (sudo pacman -S espeak-ng)"})
        self._send(200, wav, "audio/wav")

    def _stt(self):
        """Transcribe a short WAV recorded in the browser (for browsers without
        SpeechRecognition, e.g. Firefox). Audio is sent to Gemini (free tier)."""
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= MAX_AUDIO:
            return self._send(413, {"error": "audio too large or empty"})
        data = self.rfile.read(n)
        try:
            resp = self.server.brain.client.models.generate_content(
                model=self.server.brain.model,
                contents=[types.Part.from_bytes(data=data, mime_type="audio/wav"),
                          "Transcribe this audio exactly. Output only the spoken words, "
                          "nothing else. If there is no speech, output nothing."])
            core.count_request()
            self._send(200, {"text": (resp.text or "").strip()})
        except Exception as e:
            self._send(502, {"error": core.describe_error(e)})

    def _plan(self, body):
        pid = str(body.get("id", ""))
        self._send(200, files.apply_plan(pid) if body.get("action") == "apply" else files.discard_plan(pid))

    def _export(self, body):
        self._send(200, files.export_conversation())

    def _undo(self, body):
        self._send(200, files.undo_last())

    def _confirm(self, body):
        entry = self.server.pending.get(str(body.get("id", "")))
        if not entry:
            return self._send(404, {"error": "no such request"})
        entry["allow"] = body.get("allow") is True
        entry["event"].set()
        self._send(200, {"ok": True})

    def _command(self, body):
        brain = self.server.brain
        cmd, val = body.get("cmd"), body.get("value")
        if cmd == "writes":
            brain.set_writes(val is True)
        elif cmd in ("persona", "clear"):
            if not brain.lock.acquire(blocking=False):
                return self._send(409, {"error": "busy"})
            try:
                if cmd == "persona" and val in core.PERSONAS:
                    brain.set_persona(val)
                elif cmd == "clear":
                    brain.reset()
            finally:
                brain.lock.release()
        elif cmd == "brief":
            return self._send(200, {"lines": files.daily_brief.__wrapped__().splitlines()})
        elif cmd == "settings":
            return self._send(200, core.settings_get())
        elif cmd == "set":
            return self._send(200, core.settings_set(str(body.get("key", "")), val))
        elif cmd == "backup":
            return self._send(200, {"message": f"Backup saved: {core.backup_db()}"})
        elif cmd == "activity":
            return self._send(200, {"lines": core.activity_recent(25)})
        elif cmd == "memory":
            return self._send(200, {"facts": [{"id": i, "fact": f} for i, _, f in core.memory_list()]})
        elif cmd == "forget":
            core.memory_forget(int(val or 0))
        elif cmd == "memory_toggle":
            core.settings_set("memory_use", "on" if val is True else "off")
        elif cmd == "doctor":
            return self._send(200, {"lines": brain.doctor_lines()})
        else:
            return self._send(400, {"error": "unknown command"})
        self._send(200, state_dict(brain))


def serve(brain, port=8765, open_browser=False):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.brain, srv.port, srv.pending = brain, port, {}
    srv.token = secrets.token_urlsafe(24)
    # Runtime-only wake state; bound to the current local server process.
    srv.wake_lock = threading.Lock()
    srv.wake_count = 0
    srv.voice_active = False
    srv.voice_last_seen = 0.0
    url = f"http://127.0.0.1:{port}"
    core.log("system", f"web session start, model={brain.model}")
    print(f"NightAbyssAgent browser mode: {url}   (Ctrl+C to stop)")
    print("Use real Chrome or Edge for voice. Writes are OFF.")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        srv.server_close()
        core.log("system", "web session end")
