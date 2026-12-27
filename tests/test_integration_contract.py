import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VoiceIntegrationContract(unittest.TestCase):
    def test_query_string_voice_url_is_routed(self):
        web = (ROOT / "web.py").read_text()
        self.assertIn('parts.path in ("/", "/text", "/voice", "/personal")', web)
        self.assertIn('parts.path == "/api/wake-state"', web)

    def test_authenticated_wake_and_presence_endpoints_exist(self):
        web = (ROOT / "web.py").read_text()
        self.assertIn('self.path == "/api/wake-signal"', web)
        self.assertIn('self.path == "/api/voice-state"', web)
        self.assertIn('hmac.compare_digest(self.headers.get("X-NightAbyss-Token", ""), self.server.token)', web)

    def test_voice_has_automatic_preview_and_wake_flow(self):
        voice = (ROOT / "web" / "voice.html").read_text()
        self.assertIn("function showSmartPreview(ev)", voice)
        self.assertIn('ev.type === "preview"', voice)
        self.assertIn("pollWakeSignal();setInterval(pollWakeSignal,650)", voice)
        self.assertIn('q.get("wake")==="1"', voice)
        self.assertIn("voiceHeartbeat();setInterval(voiceHeartbeat,4000)", voice)
        self.assertNotIn("face.jpg", voice)

    def test_file_tools_emit_structured_previews_and_core_sink_prefers_current_request(self):
        files = (ROOT / "files.py").read_text()
        core = (ROOT / "nightabyss_core.py").read_text()
        self.assertIn("def _emit_preview_event", files)
        self.assertIn('_emit_preview_event("directory"', files)
        self.assertIn('_emit_preview_event("search"', files)
        self.assertIn('fn = _event_sink', core)
        self.assertIn("set_event_sink(emit)", (ROOT / "web.py").read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
