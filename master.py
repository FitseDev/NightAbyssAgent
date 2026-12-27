"""Import a user-supplied master context document as REVIEWABLE, historical, unconfirmed memories.

The full text is stored privately (MASTER_CONTEXT.md) as a source document and is never sent wholesale.
Each section becomes one memory (provenance 'imported'); sensitive-looking sections are not cloud-eligible by default;
policy/meta sections, secrets and instruction-override text are skipped. Always preview before applying."""
import re

import memory
import personal
import redact

SOURCE_DOC = "MASTER_CONTEXT.md"
SKIP = re.compile(r"how to use this context|source and status|project-status labels|open questions|standard technical workflow|overall working principle|final instruction", re.I)
PREF = re.compile(r"behave|personality|communication|teaching|coding and debugging|terminal and system|constructive|continuity|prompt preferences|ui principles|research|documentation standards|professional content|technical reports", re.I)
PRODUCT = re.compile(r"product principles|agreed product|memory design|memory categories|interface exploration|implementation status|main risks|security rules|preferred memory", re.I)
PROFILE = re.compile(r"identity|recurring interests|user profile|visual preferences|preferred aesthetic", re.I)
ENV = re.compile(r"environment|workstation|virtual machines|sddm|hyprland|ghidra|java version|terminal setup|resource context|local ai|open webui|kali|openvpn|burp|genymotion|packet tracer|git and github", re.I)
SENS_TITLE = re.compile(r"résumé|resume|identity|education|employment|phone|health|vpn|ctf|hardening|credential", re.I)
SENS_TEXT = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|wireguard|private key|passwordless|sysmon|wazuh|iphone", re.I)
GLOBAL_TITLE = re.compile(r"^(personality|communication)$", re.I)


def _clean_title(t):
    return re.sub(r"^\d+\.\s*", "", t.strip().strip("*"))


def parse(text):
    """-> [{h2, h3, text}] splitting on '##' / '###' headings; front matter and rules removed."""
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    out, h2, h3, buf = [], "", "", []

    def flush():
        body = "\n".join(buf).strip()
        body = re.sub(r"^\s*---+\s*$", "", body, flags=re.M)
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        if body and h2:
            out.append({"h2": h2, "h3": h3, "text": body})

    for line in text.splitlines():
        if line.startswith("## "):
            flush()
            h2, h3, buf = _clean_title(line[3:]), "", []
        elif line.startswith("### "):
            flush()
            h3, buf = _clean_title(line[4:]), []
        else:
            buf.append(line)
    flush()
    return out


def _split(body, limit=1100):
    """Split on paragraphs, then lines, then sentences/characters, so every part fits the memory size limit."""
    if len(body) <= limit + 100:
        return [body]
    pieces = []
    for para in re.split(r"\n\s*\n", body):
        for line in (para.split("\n") if len(para) > limit else [para]):
            while len(line) > limit:
                cut = max(line.rfind(". ", 0, limit), line.rfind(" ", 0, limit))
                cut = cut + 1 if cut > limit // 2 else limit
                pieces.append(line[:cut].strip())
                line = line[cut:].strip()
            pieces.append(line)
    parts, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) + 1 > limit:
            parts.append(cur.strip())
            cur = ""
        cur += piece + "\n"
    if cur.strip():
        parts.append(cur.strip())
    return [p for p in parts if p]


def _classify(h2, h3):
    t = f"{h2} {h3}"
    if GLOBAL_TITLE.match(h3):
        return "preference", "global"
    if PREF.search(t):
        return "preference", "topic"
    if PRODUCT.search(t):
        return "project_decision", "topic"
    if re.search(r"long-term goals", t, re.I):
        return "goal", "topic"
    if re.search(r"résumé|resume|professional", t, re.I) or PROFILE.search(t):
        return "user_fact", "topic"
    if ENV.search(t):
        return "environment", "topic"
    return "project_state", "topic"


def _project(h2, h3, cat):
    if cat in ("preference", "user_fact", "goal"):
        return ""
    label = h3 or h2
    label = re.sub(r"^(main web project|project)\s*:\s*", "", label, flags=re.I)
    return label[:80]


def plan(text):
    """Dry run: what would be imported, with per-item status. Nothing is stored."""
    items = []
    for i, sec in enumerate(parse(text), 1):
        t = f"{sec['h2']} / {sec['h3']}" if sec["h3"] else sec["h2"]
        cat, scope = _classify(sec["h2"], sec["h3"])
        sens = bool(SENS_TITLE.search(t) or SENS_TEXT.search(sec["text"]))
        for n, part in enumerate(_split(sec["text"]), 1):
            title = t + (f" (part {n})" if n > 1 else "")
            rec = {"title": title, "category": cat, "scope": scope, "project": _project(sec["h2"], sec["h3"], cat), "tags": f"{sec['h2']} {sec['h3']}".strip()[:120],
                   "sensitive": sens, "cloud_ok": 0 if sens else 1, "chars": len(part), "text": part, "status": "new"}
            if SKIP.search(t):
                rec["status"] = "skipped: policy or meta section (not a personal fact)"
            elif len(part) < 40:
                rec["status"] = "skipped: too short"
            elif redact.looks_secret(part, strict=False):
                rec["status"] = "skipped: contains a credential-shaped value"
            elif redact.looks_injection(part):
                rec["status"] = "skipped: contains instruction-override text"
            elif memory._rows("SELECT 1 FROM deleted_hashes WHERE hash=?", (memory._hash(part),)):
                rec["status"] = "skipped: you deleted this before"
            elif any(memory._hash(r["content"]) == memory._hash(part) for r in memory._rows("SELECT content FROM memories WHERE state='active'")):
                rec["status"] = "skipped: already imported"
            items.append(rec)
    return items


def summarize(items):
    counts = {}
    for r in items:
        k = r["status"].split(":")[0]
        counts[k] = counts.get(k, 0) + 1
    return counts


def apply(text):
    """Store the source document privately and add the new chunks as imported, unreviewed memories."""
    items = plan(text)
    saved = personal.write(SOURCE_DOC, text, overwrite=True)
    if not saved.get("ok"):
        return {"ok": False, "error": saved.get("error", "could not store the source document")}
    added = 0
    for r in items:
        if r["status"] != "new":
            continue
        res = memory.add(r["text"], category=r["category"], provenance="imported", project=r["project"], tags=r["tags"], scope=r["scope"],
                         sensitivity="sensitive" if r["sensitive"] else "normal", cloud_ok=r["cloud_ok"], source_ref=f"master context: {r['title']}"[:120],
                         confidence="unknown" if r["category"] in ("preference", "goal") else "historical", max_len=1500)
        r["status"] = "added" if res["ok"] else "skipped: " + res["message"]
        added += res["ok"]
    return {"ok": True, "added": added, "counts": summarize(items), "items": items}
