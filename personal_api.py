"""JSON API for the Personalization / Memory screen. Pure functions (no HTTP), so the browser and the tests share one path.
Every handler returns (status_code, payload). Authentication (host, origin, per-run token) is enforced by web.py before this runs."""
import json

import context
import nightabyss_core as core
import master
import memory
import personal


def _flags():
    return {"use": core.STATE["memory"], "capture": core.STATE["capture"], "level": core.STATE["level"], "levels": list(context.LEVELS)}


def _doc_summary():
    return {"docs": personal.status(), "dir": str(personal.paths.personal_dir()), "flags": _flags()}


def _mem_view(r):
    keep = ("id", "content", "category", "provenance", "confirmation", "confidence", "project", "tags", "scope", "sensitivity", "cloud_ok", "state",
            "superseded_by", "created_at", "updated_at", "last_confirmed_at", "expires_at", "review_at", "source_ref")
    d = {k: r[k] for k in keep}
    d["label"] = memory.label(r) if r["state"] == "active" else r["state"]
    return d


def export_all():
    docs = {n: personal.read(n).get("content", "") for n in personal.NAMES if not personal.read(n).get("missing")}
    return {"memories": memory.export_json(), "documents": docs, "note": "Private data. Protect this file like the database; it is not encrypted."}


def _import_documents(docs, apply):
    out = []
    for name, text in (docs or {}).items():
        if name not in personal.NAMES or not isinstance(text, str):
            out.append({"name": str(name)[:60], "status": "skipped: unknown document"})
            continue
        cur = personal.read(name)
        if cur.get("ok") and cur["content"] == text:
            out.append({"name": name, "status": "unchanged"})
            continue
        probe = personal._validate(name, text.encode())
        if not probe[0]:
            out.append({"name": name, "status": f"rejected: {probe[1]}"})
            continue
        if apply:
            r = personal.write(name, text, overwrite=True)  # the current version is kept as a revision first
            out.append({"name": name, "status": "replaced (previous version kept in revisions)" if r["ok"] else "failed: " + r.get("error", "")})
        else:
            out.append({"name": name, "status": "would replace", "old_chars": len(cur.get("content", "")), "new_chars": len(text)})
    return out


def handle(method, path, q, body, brain):
    body = body or {}
    try:
        if method == "GET":
            if path == "/api/personal/docs":
                return 200, _doc_summary()
            if path == "/api/personal/doc":
                return 200, personal.read(q.get("name", ""))
            if path == "/api/personal/revisions":
                return 200, {"revisions": personal.revisions(q.get("name", ""))}
            if path == "/api/memories":
                rows = memory.list_(q.get("state", "active"), q.get("q", ""), q.get("category", ""), q.get("project", ""))
                return 200, {"memories": [_mem_view(r) for r in rows], "stats": memory.stats(), "flags": _flags(), "categories": list(memory.CATEGORIES)}
            if path == "/api/context":
                return 200, {"last": context.last(), "audit": memory.audit_recent(5), "flags": _flags()}
            if path == "/api/audit":
                n = int(q.get("n", 20))
                return 200, {"requests": memory.audit_recent(n), "actions": memory._rows("SELECT ts, tool, effect, status, summary FROM actions ORDER BY id DESC LIMIT ?", (n,)),
                             "memory_events": memory.events(None, n)}
            return 404, {"error": "not found"}
        if path == "/api/personal/save":
            r = personal.write(str(body.get("name", "")), str(body.get("content", "")), body.get("base_version"), bool(body.get("overwrite")))
            return (200 if r.get("ok") else 409 if r.get("conflict") else 400), r
        if path == "/api/personal/restore":
            r = personal.restore(str(body.get("name", "")), str(body.get("revision", "")))
            return (200 if r.get("ok") else 400), r
        if path == "/api/memories":
            op, mid = body.get("op"), body.get("id")
            if op == "add":
                r = memory.add(str(body.get("content", "")), category=body.get("category", "user_fact"), project=str(body.get("project", "")), tags=str(body.get("tags", "")),
                               scope="global" if body.get("scope") == "global" else "topic", manual=True, capture_on=core.STATE["capture"],
                               sensitivity="sensitive" if body.get("cloud_ok") is False else "normal", cloud_ok=int(body.get("cloud_ok", True)))
            elif op == "edit":
                fields = {k: body[k] for k in ("content", "category", "project", "tags", "scope", "cloud_ok") if k in body}
                if "cloud_ok" in fields:
                    fields["cloud_ok"] = int(bool(fields["cloud_ok"]))
                r = memory.update(mid, **fields)
            elif op == "supersede":
                r = memory.supersede(mid, str(body.get("content", "")), source="user")
            elif op == "confirm":
                r = memory.confirm(mid)
            elif op == "delete":
                r = memory.delete(mid, "deleted in the UI")
                if r["ok"]:
                    core.scrub(r.get("text", ""), bool(body.get("purge_history")))
                r.pop("text", None)
            else:
                return 400, {"error": "unknown op"}
            return (200 if r["ok"] else 400), r
        if path == "/api/personal/flags":
            res = []
            for key, val in (("memory_capture", body.get("capture")), ("memory_use", body.get("use")), ("context_level", body.get("level"))):
                if val is not None:
                    res.append(core.settings_set(key, val))
            return 200, {"results": res, "flags": _flags()}
        if path == "/api/personal/export":
            return 200, export_all()
        if path == "/api/personal/import":
            data = body.get("data")
            apply = body.get("mode") == "apply"
            if not isinstance(data, dict):
                return 400, {"ok": False, "error": "Expected a NightAbyssAgent export object."}
            mem = memory.import_records(data.get("memories", {}), apply) if "memories" in data else None
            docs = _import_documents(data.get("documents"), apply) if "documents" in data else []
            return 200, {"ok": True, "applied": apply, "memories": mem, "documents": docs}
        if path == "/api/personal/master":
            text = str(body.get("text", ""))
            if len(text) > 400_000:
                return 400, {"ok": False, "error": "That file is larger than 400 KB."}
            if body.get("mode") == "apply":
                r = master.apply(text)
                for it in r.get("items", []):
                    it.pop("text", None)
                return 200, r
            items = master.plan(text)
            for it in items:
                it["preview"] = it.pop("text")[:140]
            return 200, {"ok": True, "applied": False, "counts": master.summarize(items), "items": items}
        return 404, {"error": "not found"}
    except ValueError as e:
        return 400, {"error": str(e)}
