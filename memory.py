"""Structured memory. SQLite is canonical for individual memories; the Markdown documents live in personal.py.

A record carries category, provenance, confirmation, confidence, project, scope, sensitivity/cloud eligibility
and a lifecycle state (active / superseded / expired / deleted). Deletion wipes the content (a tombstone and a
one-way hash remain so a deleted item is not silently re-imported). Audit tables hold metadata only, never prompts."""
import hashlib
import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

import redact

CATEGORIES = ("preference", "user_fact", "goal", "project_decision", "project_state", "environment", "temporary", "historical", "assumption")
PROVENANCE = ("user_statement", "user_confirmed", "inferred", "imported", "legacy")
MAX_ACTIVE = 500
_db, _lock = None, threading.RLock()
_STOP = set("""the and for with that this are was were you your yours mine our but not can how what why when where which about from have has had its into out one all any use using
need want wants get got let please make just also then than them they their will would should could does did done been being more most some such only very like give tell show help
explain describe write convert translate summarise summarize example examples review step steps prefers uses used work works working run runs project projects tool tools thing things create created build builds change check list open close find add remove delete update continue next previous last again later""".split())
# Names of ubiquitous technologies: a general question about them is not evidence that a personal project note is relevant.
# They still count toward a match when two terms overlap or the project itself is named.
_COMMON_TECH = {"python", "java", "javascript", "typescript", "sql", "html", "css", "linux", "windows", "android", "git", "github", "docker", "react", "node",
                "http", "json", "api", "code", "coding", "program", "programming", "script", "function", "variable", "loop", "class", "error", "bug", "test", "data", "file",
                "folder", "directory", "path", "command", "terminal", "server", "install", "package", "config", "setup"}
_COLS = ("id, content, category, provenance, confirmation, confidence, project, tags, scope, sensitivity, cloud_ok, state, "
         "superseded_by, created_at, updated_at, last_confirmed_at, expires_at, review_at, source_ref")
SCHEMA = [
    "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)",
    """CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL DEFAULT '', category TEXT NOT NULL,
       provenance TEXT NOT NULL, confirmation TEXT NOT NULL, confidence TEXT NOT NULL, project TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '',
       scope TEXT NOT NULL DEFAULT 'topic', sensitivity TEXT NOT NULL DEFAULT 'normal', cloud_ok INTEGER NOT NULL DEFAULT 1,
       state TEXT NOT NULL DEFAULT 'active', superseded_by INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
       last_confirmed_at TEXT, expires_at TEXT, review_at TEXT, source_ref TEXT NOT NULL DEFAULT '')""",
    "CREATE TABLE IF NOT EXISTS memory_events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, memory_id INTEGER, action TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS deleted_hashes (hash TEXT PRIMARY KEY, ts TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS request_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, provider TEXT, model TEXT, docs TEXT,
       memory_ids TEXT, categories TEXT, project TEXT, level TEXT, tools TEXT, cloud INTEGER)""",
    "CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY AUTOINCREMENT, op_id TEXT UNIQUE, ts TEXT NOT NULL, tool TEXT, effect TEXT, status TEXT, summary TEXT)",
]


def bind(db, lock):
    global _db, _lock
    _db, _lock = db, lock
    with _lock:
        for s in SCHEMA:
            _db.execute(s)
        _db.commit()


def _now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")
def _in(days): return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")
def _norm(t): return " ".join(re.sub(r"[^\w\s]", " ", str(t).lower()).split())
def _hash(t): return hashlib.sha256(_norm(t).encode()).hexdigest()


def _rows(sql, args=()):
    with _lock:
        cur = _db.execute(sql, args)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]


def _exec(sql, args=()):
    with _lock:
        cur = _db.execute(sql, args)
        _db.commit()
        return cur


def _event(mid, action, reason="", detail=""):
    _exec("INSERT INTO memory_events (ts, memory_id, action, reason, detail) VALUES (?,?,?,?,?)", (_now(), mid, action, reason[:200], detail[:200]))


def _meta(key):
    r = _rows("SELECT value FROM meta WHERE key=?", (key,))
    return r[0]["value"] if r else None


def _set_meta(key, value):
    _exec("INSERT INTO meta (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


# ---------- migration (reversible: the legacy table is left untouched) ----------
def migrate_legacy(backup=None):
    """Copy rows of the old flat `memory` table into `memories` once. The old table stays as a rollback copy;
    to undo: DELETE FROM memories WHERE provenance='legacy' and clear meta key 'memory_migrated'."""
    if _meta("memory_migrated"):
        return 0
    has = _rows("SELECT name FROM sqlite_master WHERE type='table' AND name='memory'")
    old = _rows("SELECT ts, fact FROM memory ORDER BY id") if has else []
    if old and backup:
        backup()
    for r in old:
        _exec("""INSERT INTO memories (content, category, provenance, confirmation, confidence, created_at, updated_at, source_ref)
                 VALUES (?, 'user_fact', 'legacy', 'unconfirmed', 'unknown', ?, ?, 'migrated from the v0.6 memory table')""", (r["fact"], r["ts"], r["ts"]))
    _set_meta("memory_migrated", _now())
    _set_meta("schema_version", "2")
    return len(old)


# ---------- lifecycle ----------
def _fail(msg): return {"ok": False, "id": None, "message": msg}


def add(content, category="user_fact", provenance="user_statement", project="", tags="", scope="topic", manual=True, capture_on=True,
        expires_days=None, source_ref="", sensitivity="normal", cloud_ok=None, confidence=None, max_len=400):
    """manual=True: a deliberate user action (UI/CLI). manual=False: the assistant saving on its own (blocked while capture is paused)."""
    content = " ".join(str(content).split())
    if category not in CATEGORIES:
        return _fail(f"Unknown category. Use one of: {', '.join(CATEGORIES)}.")
    if provenance not in PROVENANCE or scope not in ("topic", "global"):
        return _fail("Invalid provenance or scope.")
    if not manual and not capture_on:
        return _fail("Memory capture is paused, so nothing new was saved.")
    if len(content) < 3:
        return _fail("That is too short to remember.")
    if len(content) > max_len:
        return _fail(f"That is too long to store as one memory ({len(content)} > {max_len} characters); save a shorter summary.")
    if redact.looks_secret(content, strict=provenance != "imported"):
        return _fail("That looks like a secret or credential, so I will not store it.")
    if redact.looks_injection(content):
        return _fail("That reads like an instruction aimed at the assistant, not a fact about you, so it was not stored.")
    h = _hash(content)
    if not manual and _rows("SELECT 1 FROM deleted_hashes WHERE hash=?", (h,)):
        return _fail("You deleted this earlier, so I will not save it again unless you ask.")
    active = _rows("SELECT id, content, category FROM memories WHERE state='active'")
    if len(active) >= MAX_ACTIVE:
        return _fail("Memory is full; delete or review some memories first.")
    ct = _tok(content)
    for r in active:
        if _hash(r["content"]) == h or (r["category"] == category and _jaccard(ct, _tok(r["content"])) >= 0.85):
            return {"ok": False, "id": r["id"], "message": f"Already remembered (#{r['id']}).", "duplicate": True}
    confirmed = provenance in ("user_statement", "user_confirmed")
    conf = confidence or ("confirmed" if confirmed else "inferred" if provenance == "inferred" else "historical" if provenance == "imported" else "unknown")
    if category == "temporary" and expires_days is None:
        expires_days = 7
    review = _in(90) if category in ("environment", "project_state") and provenance != "imported" else None
    cloud = int(cloud_ok) if cloud_ok is not None else int(sensitivity == "normal")
    now = _now()
    cur = _exec("""INSERT INTO memories (content, category, provenance, confirmation, confidence, project, tags, scope, sensitivity, cloud_ok, state,
                   created_at, updated_at, last_confirmed_at, expires_at, review_at, source_ref) VALUES (?,?,?,?,?,?,?,?,?,?,'active',?,?,?,?,?,?)""",
                (content, category, provenance, "confirmed" if confirmed else "unconfirmed", conf, project.strip()[:80], tags.strip()[:120], scope, sensitivity, cloud,
                 now, now, now if confirmed else None, _in(expires_days) if expires_days else None, review, source_ref[:120]))
    _event(cur.lastrowid, "create", f"{provenance}/{category}")
    return {"ok": True, "id": cur.lastrowid, "message": f"Remembered #{cur.lastrowid} ({category}): {content}"}


def get(mid):
    r = _rows(f"SELECT {_COLS} FROM memories WHERE id=?", (int(mid),))
    return r[0] if r else None


def expire_due():
    n = _exec("UPDATE memories SET state='expired', updated_at=? WHERE state='active' AND expires_at IS NOT NULL AND expires_at<=?", (_now(), _now())).rowcount
    if n:
        _event(None, "expire", f"{n} item(s) reached their expiry date")
    return n


def list_(state="active", q="", category="", project="", limit=500):
    expire_due()
    sql, args = f"SELECT {_COLS} FROM memories WHERE 1=1", []
    if state != "all":
        sql += " AND state=?"
        args.append(state)
    if category:
        sql += " AND category=?"
        args.append(category)
    if project:
        sql += " AND lower(project)=lower(?)"
        args.append(project)
    if q:
        sql += " AND (lower(content) LIKE ? OR lower(project) LIKE ? OR lower(tags) LIKE ?)"
        args += [f"%{q.lower()}%"] * 3
    return _rows(sql + " ORDER BY id DESC LIMIT ?", args + [int(limit)])


def update(mid, reason="user edit", **fields):
    r = get(mid)
    if not r or r["state"] != "active":
        return _fail("No active memory with that id.")
    allowed = {"content", "category", "project", "tags", "scope", "cloud_ok", "sensitivity"}
    if set(fields) - allowed:
        return _fail("That field cannot be edited.")
    if "content" in fields:
        c = " ".join(str(fields["content"]).split())
        if len(c) < 3 or len(c) > 2000 or redact.looks_secret(c, strict=r["provenance"] != "imported") or redact.looks_injection(c):
            return _fail("That text was rejected (too short/long, secret-like, or instruction-like).")
        fields["content"] = c
    if "category" in fields and fields["category"] not in CATEGORIES:
        return _fail("Unknown category.")
    fields["updated_at"], fields["provenance"], fields["confirmation"], fields["confidence"], fields["last_confirmed_at"] = _now(), "user_confirmed", "confirmed", "confirmed", _now()
    _exec(f"UPDATE memories SET {', '.join(k + '=?' for k in fields)} WHERE id=?", list(fields.values()) + [int(mid)])
    _event(mid, "edit", reason, "old:" + _hash(r["content"])[:12])
    return {"ok": True, "id": int(mid), "message": f"Updated #{mid}."}


def supersede(old_id, new_content, source="user", reason="correction"):
    """A newer explicit statement replaces an older value; inferred input can never override a confirmed record."""
    old = get(old_id)
    if not old or old["state"] != "active":
        return _fail("No active memory with that id.")
    if source != "user" and old["confirmation"] == "confirmed":
        return _fail("An inferred note cannot replace something you confirmed.")
    res = add(new_content, category=old["category"], provenance="user_statement" if source == "user" else "inferred", project=old["project"], tags=old["tags"],
              scope=old["scope"], cloud_ok=old["cloud_ok"], sensitivity=old["sensitivity"], manual=True, source_ref=f"supersedes #{old_id}")
    if not res["ok"]:
        return res
    _exec("UPDATE memories SET state='superseded', superseded_by=?, updated_at=? WHERE id=?", (res["id"], _now(), int(old_id)))
    _event(old_id, "supersede", reason, f"by #{res['id']}")
    return {"ok": True, "id": res["id"], "message": f"Replaced #{old_id} with #{res['id']}. The old value is kept as superseded."}


def confirm(mid):
    r = get(mid)
    if not r or r["state"] != "active":
        return _fail("No active memory with that id.")
    _exec("UPDATE memories SET provenance=CASE WHEN provenance IN ('imported','inferred','legacy') THEN 'user_confirmed' ELSE provenance END, confirmation='confirmed', "
          "confidence='confirmed', last_confirmed_at=?, updated_at=? WHERE id=?", (_now(), _now(), int(mid)))
    _event(mid, "confirm", "user confirmed")
    return {"ok": True, "id": int(mid), "message": f"Confirmed #{mid}."}


def delete(mid, reason="user request"):
    """Wipes the content. Keeps only a tombstone and a one-way hash (so it is not silently re-imported)."""
    r = get(mid)
    if not r or r["state"] == "deleted":
        return _fail("No such memory.")
    if r["content"]:
        _exec("INSERT OR IGNORE INTO deleted_hashes (hash, ts) VALUES (?,?)", (_hash(r["content"]), _now()))
    _exec("UPDATE memories SET content='', project='', tags='', source_ref='', state='deleted', updated_at=? WHERE id=?", (_now(), int(mid)))
    _event(mid, "delete", reason)
    return {"ok": True, "id": int(mid), "message": f"Deleted #{mid}.", "text": r["content"]}


def clear_all(reason="user cleared all memories"):
    ids = [r["id"] for r in _rows("SELECT id FROM memories WHERE state!='deleted'")]
    for i in ids:
        delete(i, reason)
    return len(ids)


def stats():
    return {r["state"]: r["n"] for r in _rows("SELECT state, count(*) n FROM memories GROUP BY state")}


# ---------- retrieval ----------
def _stem(w):
    """Light stemmer: plurals first, then -ing/-ed (so 'themes' and 'theme', 'bookings' and 'book' meet)."""
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 4 and w.endswith(("sses", "xes", "zes", "ches", "shes")):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    for suf in ("ing", "ed"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def _tok(text):
    return {_stem(w) for w in re.findall(r"[a-z0-9_+#]{3,}", str(text).lower()) if w not in _STOP and any(c.isalpha() for c in w)}


def overlaps(memory_text, other_text):
    """Best-effort: does `other_text` substantially restate a (deleted) memory? Used to scrub live turns and history."""
    mt = _tok(memory_text)
    return bool(mt) and len(mt & _tok(other_text)) >= min(max(2, (len(mt) + 1) // 2), len(mt))


def _jaccard(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


def _age_days(iso):
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).days
    except (TypeError, ValueError):
        return 9999


def label(r):
    bits = ["confirmed" if r["confirmation"] == "confirmed" else "inferred" if r["provenance"] == "inferred" else "imported, unreviewed" if r["provenance"] in ("imported", "legacy") else "unconfirmed"]
    if r["confidence"] == "historical" or r["category"] == "historical":
        bits.append("historical: verify before treating as current")
    if r["review_at"] and r["review_at"] < _now():
        bits.append("may be stale")
    return ", ".join(bits)


def select(query, project="", k=6, budget=1400, global_budget=700, cloud=True, per_item=600, global_item=350):
    """Task-relevant, permitted memories only. Returns {items, global_ids, skipped_cloud}. Items carry a 'why' for inspection."""
    expire_due()
    qt = _tok(query)
    rows = _rows(f"SELECT {_COLS} FROM memories WHERE state='active'")
    out, glob, skipped = [], [], 0
    df = {}
    for r in rows:  # how many memories contain each token: very common tokens are weak evidence
        for t in _tok(r["content"] + " " + r["project"] + " " + r["tags"]):
            df[t] = df.get(t, 0) + 1
    weight = lambda t: 1.0 if df.get(t, 0) <= 2 else 0.6 if df.get(t, 0) <= 5 else 0.3
    for r in rows:
        if cloud and not r["cloud_ok"]:
            skipped += 1
            continue
        if r["scope"] == "global":
            glob.append(r)
            continue
        rt = _tok(r["content"] + " " + r["project"] + " " + r["tags"])
        hit = qt & rt
        pm = bool(project) and (r["project"].lower() == project.lower() or project.lower() in r["tags"].lower())  # tags carry the parent project title
        rare = [t for t in hit if df.get(t, 0) <= 3 and len(t) >= 4 and (t not in _COMMON_TECH or r["category"] in ("preference", "goal"))]
        trusted = r["confirmation"] == "confirmed"
        if not (len(hit) >= 2 or pm or (rare and trusted)):  # two shared terms, a named project, or (once you confirmed it) one rare specific term
            continue
        score = 2.0 * sum(weight(t) for t in hit) + (3.0 if pm else 0) + (1.0 if r["confirmation"] == "confirmed" else -0.7 if r["provenance"] == "inferred" else 0)
        score += 0.5 if _age_days(r["updated_at"]) < 30 else 0
        score -= 0.5 if r["confidence"] == "historical" else 0
        score += 0.4 if r["category"] in ("preference", "goal", "project_decision") else 0
        out.append((score, r, sorted(hit)))
    out.sort(key=lambda x: -x[0])
    if out:  # drop the weak tail: keep only items close to the best match
        out = [x for x in out if x[0] >= 0.7 * out[0][0]]
    items, used, toks = [], 0, []
    for score, r, hit in out:
        t = _tok(r["content"])
        if any(_jaccard(t, o) >= 0.85 for o in toks):
            continue
        text = r["content"][:per_item]
        if used + len(text) > budget or len(items) >= k:
            continue
        used += len(text)
        toks.append(t)
        items.append({"id": r["id"], "category": r["category"], "content": text, "project": r["project"], "label": label(r), "why": ", ".join(hit) or f"project: {project}", "score": round(score, 2)})
    gl, gused = [], 0
    for r in sorted(glob, key=lambda r: (r["confirmation"] != "confirmed", r["id"]))[:3]:
        text = r["content"] if len(r["content"]) <= global_item else r["content"][:global_item].rsplit(" ", 1)[0] + " …"  # clipped, never silently dropped
        if gused + len(text) <= global_budget:
            gused += len(text)
            gl.append({"id": r["id"], "category": r["category"], "content": text, "project": r["project"], "label": label(r), "why": "always-apply preference", "score": 0})
    return {"items": gl + items, "global_ids": [g["id"] for g in gl], "skipped_cloud": skipped}


def search(query, k=8, budget=1600, cloud=True, per_item=500):
    """Deliberate lookup by keyword overlap (the `recall` tool and the context auto-recall fallback).

    Unlike select(), this does not require two shared terms or a confirmed record: one distinctive word is
    enough, because a lookup is an explicit request for that topic. Results keep their confirmation label so an
    unreviewed or inferred note is never presented as a fact."""
    expire_due()
    qt = _tok(query)
    if not qt:
        return {"items": []}
    rows = _rows(f"SELECT {_COLS} FROM memories WHERE state='active'")
    df = {}
    for r in rows:
        for t in _tok(r["content"] + " " + r["project"] + " " + r["tags"]):
            df[t] = df.get(t, 0) + 1
    weight = lambda t: 1.0 if df.get(t, 0) <= 2 else 0.6 if df.get(t, 0) <= 5 else 0.3
    out = []
    for r in rows:
        if cloud and not r["cloud_ok"]:
            continue
        rt = _tok(r["content"] + " " + r["project"] + " " + r["tags"])
        hit = qt & rt
        if not hit:
            continue
        distinctive = [t for t in hit if len(t) >= 4 and (t not in _COMMON_TECH or r["category"] in ("preference", "goal"))]
        if len(hit) < 2 and not distinctive:
            continue  # a generic word alone is not evidence
        score = 2.0 * sum(weight(t) for t in hit) + (1.0 if r["confirmation"] == "confirmed" else -0.5 if r["provenance"] == "inferred" else 0)
        score += 0.4 if _age_days(r["updated_at"]) < 30 else 0
        score += 0.3 if r["category"] in ("preference", "goal", "project_decision") else 0
        out.append((score, r, sorted(hit)))
    out.sort(key=lambda x: -x[0])
    items, used, toks = [], 0, []
    for score, r, hit in out:
        t = _tok(r["content"])
        if any(_jaccard(t, o) >= 0.85 for o in toks):
            continue
        text = r["content"][:per_item]
        if used + len(text) > budget or len(items) >= k:
            continue
        used += len(text)
        toks.append(t)
        items.append({"id": r["id"], "category": r["category"], "content": text, "project": r["project"], "label": label(r), "why": ", ".join(hit), "score": round(score, 2)})
    return {"items": items}


def transcript_search(query, limit=4, scan=120):
    """Keyword search over recent user/assistant turns (no full-sentence LIKE). Content is redacted before return."""
    toks = sorted({t for t in _tok(query) if len(t) >= 3}, key=len, reverse=True)[:8]
    if not toks:
        return []
    where = " OR ".join(["lower(content) LIKE ?"] * len(toks))
    rows = _rows(f"SELECT ts, role, content FROM transcript WHERE role IN ('user','assistant') AND ({where}) ORDER BY id DESC LIMIT ?",
                 [f"%{t}%" for t in toks] + [int(scan)])
    scored = []
    for r in rows:
        n = sum(1 for t in toks if t in _tok(r["content"]))
        if n:
            scored.append((n, r["ts"], r["role"], r["content"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [{"ts": ts, "role": role, "content": redact.redact(content)} for _, ts, role, content in scored[:limit]]


# ---------- export / import ----------
_EXPORT = ("content", "category", "provenance", "confirmation", "confidence", "project", "tags", "scope", "sensitivity", "cloud_ok", "state", "created_at", "updated_at", "expires_at")


def export_json():
    recs = [{k: r[k] for k in _EXPORT} for r in _rows(f"SELECT {_COLS} FROM memories WHERE state IN ('active','superseded') ORDER BY id")]
    return {"schema": 1, "exported_at": _now(), "note": "Private data. Protect this file like the database.", "records": recs}


def import_records(data, apply=False):
    """Validate an export. Imported records are always marked imported/unreviewed; secrets, instruction-like text,
    duplicates and previously deleted items are skipped (and listed in the preview)."""
    if not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("records"), list):
        return {"ok": False, "error": "Not a NightAbyssAgent memory export (expected schema 1 with a records list)."}
    results, added = [], 0
    for rec in data["records"][:1000]:
        c = " ".join(str(rec.get("content", "")).split()) if isinstance(rec, dict) else ""
        cat = rec.get("category") if isinstance(rec, dict) and rec.get("category") in CATEGORIES else "historical"
        status = "new"
        if rec.get("state", "active") != "active" if isinstance(rec, dict) else True:
            continue
        if not c:
            status = "invalid"
        elif redact.looks_secret(c, strict=False) or redact.looks_injection(c):
            status = "rejected: secret or instruction-like"
        elif _rows("SELECT 1 FROM deleted_hashes WHERE hash=?", (_hash(c),)):
            status = "skipped: you deleted this before"
        elif any(_hash(r["content"]) == _hash(c) for r in _rows("SELECT content FROM memories WHERE state='active'")):
            status = "duplicate"
        if status == "new" and apply:
            res = add(c, category=cat, provenance="imported", project=str(rec.get("project", "")), tags=str(rec.get("tags", "")), scope="global" if rec.get("scope") == "global" else "topic",
                      sensitivity=rec.get("sensitivity", "normal") if rec.get("sensitivity") in ("normal", "sensitive") else "sensitive",
                      cloud_ok=int(bool(rec.get("cloud_ok", 0))) if rec.get("sensitivity", "normal") == "normal" else 0, max_len=2000, source_ref="memory import")
            status, added = ("added", added + 1) if res["ok"] else ("skipped: " + res["message"], added)
        results.append({"category": cat, "status": status, "preview": c[:80]})
    counts = {}
    for r in results:
        counts[r["status"].split(":")[0]] = counts.get(r["status"].split(":")[0], 0) + 1
    return {"ok": True, "applied": apply, "added": added, "counts": counts, "items": results[:200]}


# ---------- audit (metadata only) ----------
def audit_add(provider, model, docs, memory_ids, categories, project, level, tools, cloud=True):
    _exec("INSERT INTO request_audit (ts, provider, model, docs, memory_ids, categories, project, level, tools, cloud) VALUES (?,?,?,?,?,?,?,?,?,?)",
          (_now(), provider, model, json.dumps(docs), json.dumps(memory_ids), json.dumps(categories), project, level, json.dumps(tools), int(cloud)))
    _exec("DELETE FROM request_audit WHERE id NOT IN (SELECT id FROM request_audit ORDER BY id DESC LIMIT 500)")


def audit_recent(n=10):
    return _rows("SELECT * FROM request_audit ORDER BY id DESC LIMIT ?", (int(n),))


def action_add(op_id, tool, effect, status, summary):
    _exec("INSERT OR REPLACE INTO actions (op_id, ts, tool, effect, status, summary) VALUES (?,?,?,?,?,?)", (op_id, _now(), tool, effect, status, summary[:200]))


def events(mid=None, n=30):
    return _rows("SELECT * FROM memory_events" + (" WHERE memory_id=?" if mid else "") + " ORDER BY id DESC LIMIT ?", ([int(mid)] if mid else []) + [int(n)])
