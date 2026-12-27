"""Safety tests for NightAbyssAgent. Run:  python -m unittest discover -s tests -v   (or ./nightabyss.sh test)
Uses a throwaway HOME and folder; never touches your real data or the network."""
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401  (must come first: isolates HOME)

TMP = Path(os.environ["HOME"])  # the throwaway home
ROOT = TMP / "files"
os.environ["NIGHTABYSS_ROOTS"] = str(ROOT)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import nightabyss_core as core  # noqa: E402
import files  # noqa: E402
import web  # noqa: E402
from google import genai  # noqa: E402

_isolate.assert_isolated(core)
core.open_db()


def reset_files():
    import shutil
    shutil.rmtree(ROOT, ignore_errors=True)
    (ROOT / "docs").mkdir(parents=True)
    (ROOT / "docs" / "a.txt").write_text("alpha invoice")
    (ROOT / "b.pdf").write_text("x")
    (ROOT / ".hidden").mkdir()
    (ROOT / ".hidden" / "s.txt").write_text("secret")
    (ROOT / "my_password.txt").write_text("hunter2")
    core.STATE["writes"] = False
    files.PLANS.clear()


class PathSafety(unittest.TestCase):
    def setUp(self):
        reset_files()

    def test_blocks_escape_hidden_secrets_outside(self):
        for bad in ("../../etc/passwd", ".hidden/s.txt", "my_password.txt", "/etc/hosts", "docs/../../x"):
            with self.assertRaises(ValueError, msg=bad):
                files.safe(bad)

    def test_blocks_symlink_escape(self):
        outside = TMP / "outside.txt"
        outside.write_text("nope")
        (ROOT / "link.txt").symlink_to(outside)
        with self.assertRaises(ValueError):
            files.safe("link.txt")

    def test_allows_normal_files(self):
        self.assertEqual(files.safe("docs/a.txt"), (ROOT / "docs" / "a.txt").resolve())

    def test_listings_hide_secrets_and_hidden(self):
        out = files.list_folder.__wrapped__()
        self.assertNotIn("my_password", out)
        self.assertNotIn(".hidden", out)

    def test_read_blocks(self):
        self.assertTrue(files.read_file.__wrapped__("my_password.txt").startswith("Error"))


class PlansAndUndo(unittest.TestCase):
    def setUp(self):
        reset_files()

    def plan(self, ops):
        return files.propose_file_ops.__wrapped__(json.dumps(ops))

    def test_rejects_outside_unknown_overwrite_and_missing_parent(self):
        self.assertTrue(self.plan([{"op": "move", "src": "b.pdf", "dst": "/tmp/x.pdf"}]).startswith("Error"))
        self.assertTrue(self.plan([{"op": "rm", "src": "b.pdf"}]).startswith("Error"))
        self.assertTrue(self.plan([{"op": "move", "src": "b.pdf", "dst": "docs/a.txt"}]).startswith("Error"))
        self.assertTrue(self.plan([{"op": "move", "src": "b.pdf", "dst": "nodir/b.pdf"}]).startswith("Error"))
        self.assertTrue(self.plan([]).startswith("Error"))

    def test_apply_requires_writes_then_undo_restores(self):
        msg = self.plan([{"op": "mkdir", "dst": "Inv"}, {"op": "move", "src": "b.pdf", "dst": "Inv/b.pdf"}, {"op": "trash", "src": "docs/a.txt"}])
        self.assertIn("waiting", msg)
        pid = next(iter(files.PLANS))
        self.assertFalse(files.apply_plan(pid)["ok"])            # writes off
        self.assertTrue((ROOT / "b.pdf").exists())
        core.STATE["writes"] = True
        self.assertTrue(files.apply_plan(pid)["ok"])
        self.assertTrue((ROOT / "Inv" / "b.pdf").exists())
        self.assertFalse((ROOT / "docs" / "a.txt").exists())      # trashed, not deleted
        self.assertTrue(any((ROOT / ".nightabyss-trash").rglob("a.txt")))
        self.assertTrue(files.undo_last()["ok"])
        self.assertTrue((ROOT / "b.pdf").exists() and (ROOT / "docs" / "a.txt").exists())
        self.assertFalse((ROOT / "Inv").exists())

    def test_model_cannot_apply(self):
        self.assertNotIn("apply_plan", {f.__name__ for f in core.TOOLS})


class Gate(unittest.TestCase):
    def setUp(self):
        reset_files()

    def test_unknown_tool_denied(self):
        self.assertEqual(core.decide_tool("rm_rf")[0], "deny")

    def test_write_tool_refused_when_writes_off(self):
        self.assertTrue(files.create_file("x.md", "hi").startswith("Refused"))
        self.assertFalse((ROOT / "nightabyss-created" / "x.md").exists())

    def test_write_tool_needs_confirmation(self):
        core.STATE["writes"] = True
        core.set_hooks(confirm=lambda d: False)
        self.assertEqual(files.create_file("x.md", "hi"), "The user declined.")
        core.set_hooks(confirm=lambda d: True)
        self.assertTrue(files.create_file("x.md", "hi").startswith("Created"))
        core.set_hooks()

    def test_create_never_overwrites_and_rejects_bad_names(self):
        core.STATE["writes"] = True
        core.set_hooks(confirm=lambda d: True)
        files.create_file("n.md", "one")
        files.create_file("n.md", "two")
        self.assertEqual(len(list((ROOT / "nightabyss-created").glob("n*.md"))), 2)
        self.assertTrue(files.create_file("../evil.md", "x").startswith("Created"))   # path stripped to basename
        self.assertFalse((TMP / "evil.md").exists())
        self.assertTrue(files.create_file("my_password.md", "x").startswith("Refused"))
        core.set_hooks()


class Memory(unittest.TestCase):
    def test_secret_filter_dupes_and_forget(self):
        self.assertFalse(core.memory_add("my api key is AIzaSyD-abcdefghijklmnopqrstuvwxyz1234")[0])
        self.assertFalse(core.memory_add("my password is hunter2")[0])
        self.assertTrue(core.memory_add("Likes short answers")[0])
        self.assertFalse(core.memory_add("Likes short answers")[0])
        fid = core.memory_list()[-1][0]
        self.assertTrue(core.memory_forget(fid))

    def test_history_alternates(self):
        for r, t in [("user", "q1"), ("user", "q2"), ("assistant", "a2"), ("user", "dangling")]:
            core.log(r, t)
        hist = core.load_history()
        roles = [h.role for h in hist]
        self.assertEqual(roles[0], "user")
        self.assertEqual(roles[-1], "model")
        self.assertTrue(all(a != b for a, b in zip(roles, roles[1:])))


class TodosSettings(unittest.TestCase):
    def test_todos(self):
        self.assertIn("Added", core.add_todo.__wrapped__("Call Sam", "2026-12-31"))
        self.assertIn("Due date", core.add_todo.__wrapped__("Bad", "tomorrow"))
        tid = core.todos_open()[-1][0]
        self.assertIn("done", core.complete_todo.__wrapped__(tid))

    def test_settings_validation(self):
        self.assertFalse(core.settings_set("tts_speed", "9999")["ok"])
        self.assertFalse(core.settings_set("tts_voice", "en; rm -rf /")["ok"])
        self.assertFalse(core.settings_set("api_key", "x")["ok"])
        self.assertTrue(core.settings_set("tts_speed", "180")["ok"])
        self.assertTrue(core.settings_set("tts_voice", "en-gb")["ok"])


class Roots(unittest.TestCase):
    def test_roots_add_rules(self):
        reset_files()
        for bad in ("/", str(TMP), "/etc", "/usr/share", str(TMP / "nope")):
            self.assertFalse(files.roots_add(bad)["ok"], bad)
        (TMP / ".ssh").mkdir(exist_ok=True)
        self.assertFalse(files.roots_add(str(TMP / ".ssh"))["ok"])
        extra = TMP / "Docs2"
        extra.mkdir(exist_ok=True)
        (extra / "n.txt").write_text("hi")
        with self.assertRaises(ValueError):
            files.safe(str(extra / "n.txt"))
        self.assertTrue(files.roots_add(str(extra))["ok"])
        self.assertEqual(files.safe(str(extra / "n.txt")), (extra / "n.txt").resolve())
        self.assertTrue(files.roots_remove(str(extra))["ok"])
        with self.assertRaises(ValueError):
            files.safe(str(extra / "n.txt"))

    def test_whole_home_needs_explicit_confirmation_and_keeps_blocks(self):
        reset_files()
        (TMP / "Documents").mkdir(exist_ok=True)
        (TMP / "Documents" / "plan.txt").write_text("hello")
        (TMP / ".ssh").mkdir(exist_ok=True)
        (TMP / ".ssh" / "id_rsa").write_text("PRIVATE")
        self.assertFalse(files.roots_add(str(TMP))["ok"])
        self.assertFalse(files.roots_add("/")["ok"])
        self.assertTrue(files.roots_add(str(TMP), allow_home=True)["ok"])
        try:
            self.assertEqual(files.safe(str(TMP / "Documents" / "plan.txt")), (TMP / "Documents" / "plan.txt").resolve())
            for bad in (".ssh/id_rsa", ".config", "my_password.txt"):
                with self.assertRaises(ValueError, msg=bad):
                    files.safe(str(TMP / bad))
        finally:
            files.roots_remove(str(TMP))

    def test_web_cannot_change_roots(self):
        self.assertFalse(core.settings_set("roots", ["/etc"])["ok"])


class WebSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.brain = core.Brain(genai.Client(api_key="test-key"), "m")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        threading.Thread(target=web.serve, args=(cls.brain, cls.port), daemon=True).start()
        import time, re
        time.sleep(0.6)
        page = urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/").read().decode()
        cls.tok = re.search(r'TOKEN\s*=\s*"([^"]+)"', page).group(1)

    def post(self, path, body, token=None, origin="ok", host=None):
        h = {"Content-Type": "application/json", "X-NightAbyss-Token": self.tok if token is None else token}
        if origin == "ok":
            h["Origin"] = f"http://127.0.0.1:{self.port}"
        elif origin:
            h["Origin"] = origin
        if host:
            h["Host"] = host
        try:
            return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", json.dumps(body).encode(), h)).getcode()
        except urllib.error.HTTPError as e:
            return e.code

    def test_rejects_bad_origin_token_host(self):
        self.assertEqual(self.post("/api/command", {"cmd": "settings"}, origin=None), 403)
        self.assertEqual(self.post("/api/command", {"cmd": "settings"}, origin="http://evil.com"), 403)
        self.assertEqual(self.post("/api/command", {"cmd": "settings"}, token="bad"), 403)
        self.assertEqual(self.post("/api/command", {"cmd": "settings"}, host="evil.com"), 403)
        self.assertEqual(self.post("/api/command", {"cmd": "settings"}), 200)

    def test_preview_unknown_id_and_no_directory_traversal(self):
        for p in ("/preview/nope", "/../etc/passwd", "/web/index.html"):
            try:
                code = urllib.request.urlopen(f"http://127.0.0.1:{self.port}{p}").getcode()
            except urllib.error.HTTPError as e:
                code = e.code
            self.assertIn(code, (403, 404))


if __name__ == "__main__":
    unittest.main()
