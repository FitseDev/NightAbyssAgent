"""Retrieval quality baseline on a small, synthetic, labeled fixture set (not real user data).
Reports Precision@K, Recall@K and unrelated-context leakage; fails if quality drops below the recorded floor.
Run `python tests/test_retrieval_eval.py` to print the numbers."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import nightabyss_core as core  # noqa: E402
import memory  # noqa: E402

_isolate.assert_isolated(core)
ORIG = core.DATA_DIR
K = 4
# (key, category, project, text)
CORPUS = [
    ("py_style", "preference", "", "Prefers Python examples with type hints and short docstrings"),
    ("linux_cmds", "preference", "", "Wants Linux terminal commands explained step by step with expected output"),
    ("teach", "preference", "", "Learns best from small analogies before formal definitions"),
    ("critic", "preference", "", "Wants direct criticism of design flaws with evidence and a fix"),
    ("rental_db", "project_decision", "Rental Booking App", "Booking status transitions must decrement vehicle stock exactly once"),
    ("rental_dep", "project_state", "Rental Booking App", "Rental Booking App backend is deployed on Render with a PostgreSQL database"),
    ("rental_ui", "project_decision", "Rental Booking App", "Rental Booking App uses a mobile-first booking calendar component"),
    ("dl_tool", "project_state", "Podcast Fetcher", "Podcast Fetcher desktop tool wraps yt-dlp with a Tkinter progress window"),
    ("dl_bug", "project_state", "Podcast Fetcher", "Podcast Fetcher fails on playlists containing private videos"),
    ("chess", "project_state", "Chess Engine", "Chess Engine uses a seeded shuffle and a hand evaluator tested with fixed decks"),
    ("lab_vpn", "environment", "Security Lab", "Security lab traffic goes through a WireGuard tunnel from the Kali virtual machine"),
    ("lab_tools", "environment", "Security Lab", "Security lab uses Wireshark and Burp Suite for web traffic analysis"),
    ("arch", "environment", "", "Workstation runs Arch Linux with Hyprland, kitty and zsh"),
    ("gpu", "environment", "", "Laptop has an integrated GPU only, so local models must stay small"),
    ("course_asm", "project_state", "Assembly Course", "Assembly course covers x86 registers, stack frames and the call stack"),
    ("course_db", "project_state", "Database Course", "Database course project needs an ER diagram and normalized tables to third normal form"),
    ("goal_sec", "goal", "", "Long-term goal is a junior penetration testing role"),
    ("goal_nightabyss", "goal", "", "Wants a private NightAbyssAgent assistant with voice and local file control"),
    ("nightabyss_mem", "project_decision", "NightAbyssAgent", "NightAbyssAgent memory must be editable, deletable, and never sent to the cloud when sensitive"),
    ("nightabyss_ui", "project_decision", "NightAbyssAgent", "NightAbyssAgent interface uses an amber on dark theme with voice and text modes"),
    ("resume", "user_fact", "", "Resume lists internship experience in web development and security"),
    ("hardware", "environment", "", "Uses a 144 Hz laptop display and a USB microphone for voice input"),
    ("git", "preference", "", "Commits in small steps with descriptive messages and avoids force pushes"),
    ("net", "environment", "Security Lab", "Network lab uses VLANs and an OpenVPN gateway to isolate the target range"),
]
# (query, set of relevant keys); empty set = nothing personal should be retrieved
QUERIES = [
    ("Show me a python example for parsing csv", {"py_style"}),
    ("explain these linux commands to me", {"linux_cmds"}),
    ("explain recursion to me", {"teach"}),
    ("review my design and tell me what is wrong with it", {"critic"}),
    ("how should the rental booking app handle vehicle stock", {"rental_db", "rental_ui"}),
    ("where is the rental booking app deployed", {"rental_dep"}),
    ("the podcast fetcher crashes on a playlist", {"dl_bug", "dl_tool"}),
    ("how does my chess engine shuffle cards", {"chess"}),
    ("why does the security lab traffic use the tunnel", {"lab_vpn", "net"}),
    ("which tools do I use for web traffic analysis in the lab", {"lab_tools"}),
    ("what is my terminal setup on arch", {"arch"}),
    ("can I run a big local model on my laptop gpu", {"gpu"}),
    ("help me revise stack frames for the assembly course", {"course_asm"}),
    ("what must the database course project include", {"course_db"}),
    ("what should I learn next for my career goal in penetration testing", {"goal_sec"}),
    ("what should NightAbyssAgent memory do with sensitive items", {"nightabyss_mem"}),
    ("what colour theme does the NightAbyssAgent interface use", {"nightabyss_ui"}),
    ("how do I write good commit messages", {"git"}),
    # unrelated: nothing personal should be selected
    ("What is the capital of Australia?", set()),
    ("Convert 72 degrees Fahrenheit to Celsius", set()),
    ("Write a limerick about a cat", set()),
    ("How many seconds are in a day?", set()),
    ("Who wrote Pride and Prejudice?", set()),
    ("Explain what photosynthesis does", set()),
    ("Translate good morning into Spanish", set()),
    ("What is the square root of 144?", set()),
]


def run():
    core.rebind(Path(tempfile.mkdtemp(prefix="nightabyss-eval-")) / "data")
    ids = {}
    for key, cat, proj, text in CORPUS:
        ids[key] = memory.add(text, category=cat, project=proj)["id"]
    rev = {v: k for k, v in ids.items()}
    p_hits = p_total = r_hits = r_total = leaked = unrelated = 0
    misses = []
    for q, rel in QUERIES:
        got = [rev[i["id"]] for i in memory.select(q, k=K, budget=2000)["items"]]
        if rel:
            p_hits += len(set(got) & rel)
            p_total += len(got)
            r_hits += len(set(got) & rel)
            r_total += len(rel)
            if rel - set(got):
                misses.append((q, sorted(rel - set(got))))
        else:
            unrelated += 1
            leaked += bool(got)
            if got:
                misses.append((q, "LEAKED " + ",".join(got)))
    core.rebind(ORIG)
    return {"precision": p_hits / max(1, p_total), "recall": r_hits / max(1, r_total), "leak_rate": leaked / max(1, unrelated),
            "queries": len(QUERIES), "memories": len(CORPUS), "k": K, "misses": misses}


class RetrievalEval(unittest.TestCase):
    def test_quality_floor(self):
        m = run()
        print(f"\n[retrieval eval] P@{K}={m['precision']:.2f} R@{K}={m['recall']:.2f} unrelated-leakage={m['leak_rate']:.2f} "
              f"({m['queries']} queries, {m['memories']} memories)")
        for q, why in m["misses"]:
            print("   miss:", q, why)
        self.assertEqual(m["leak_rate"], 0.0)       # general questions must not pull in personal memories
        self.assertGreaterEqual(m["precision"], 0.75)  # measured 0.82 on this fixture set
        self.assertGreaterEqual(m["recall"], 0.80)     # measured 0.86; the misses are semantic (no shared words)


if __name__ == "__main__":
    unittest.main()
