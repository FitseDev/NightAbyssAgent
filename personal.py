"""Private personalization documents. Markdown files are canonical; this is the ONE service that reads and
writes them (CLI, browser and prompt builder all go through it).

Guarantees: private directory (0700) and files (0600); atomic saves; optimistic version tokens so a stale
editor can never silently overwrite a newer file; last-known-good copy and revision history; an unreadable or
invalid file is never replaced with an empty one (a clearly flagged fallback is used instead)."""
import difflib
import hashlib
import os
import re
import shutil
import threading
import time

import paths

NAMES = ("NIGHTABYSS_PERSONA.md", "USER_PROFILE.md", "TRUTH_AND_TRUST.md", "MEMORY_POLICY.md",
         "PROJECT_CONTEXT.md", "MASTER_CONTEXT.md")
OPTIONAL = {"MASTER_CONTEXT.md"}                        # created only by an explicit import, never from a template
REQUIRED = {"NIGHTABYSS_PERSONA.md", "TRUTH_AND_TRUST.md"}  # must not be empty
MAX_BYTES, KEEP_REVISIONS = 64 * 1024, 20
FALLBACK = {
    "NIGHTABYSS_PERSONA.md": "# NightAbyssAgent persona\n- Composed, practical and respectful. Concise for simple questions, thorough for complex ones.\n",
    "TRUTH_AND_TRUST.md": "# Truth\n- Never claim an action succeeded unless the tool result confirms it. Say what you do not know.\n",
}
_lock = threading.RLock()


def _dir():
    return paths.personal_dir()


def _check_name(name):
    if name not in NAMES:
        raise ValueError(f"unknown document '{name}'")
    return _dir() / name


def version_of(data):
    return hashlib.sha256(data).hexdigest()


def ensure():
    """Create the private directory and any missing (non-optional) document from its template. Never overwrites."""
    with _lock:
        for sub in ("", ".revisions", ".last_good"):
            d = _dir() / sub
            d.mkdir(parents=True, exist_ok=True)
            os.chmod(d, 0o700)
        target = _dir() / "MASTER_CONTEXT.md"
        if not target.exists():  # migrate the legacy imported-master filename without deleting it
            for old in sorted(_dir().glob("*_MASTER_CONTEXT.md")):
                if old.is_file():
                    target.write_bytes(old.read_bytes())
                    os.chmod(target, 0o600)
                    break
        legacy_persona, new_persona = _dir() / "JARVIS_PERSONA.md", _dir() / "NIGHTABYSS_PERSONA.md"
        if not new_persona.exists() and legacy_persona.is_file():
            try:
                new_persona.write_bytes(legacy_persona.read_bytes())
                os.chmod(new_persona, 0o600)
            except OSError:
                pass
        for name in NAMES:
            p = _dir() / name
            if name in OPTIONAL or p.exists():
                continue
            tpl = paths.TEMPLATE_DIR / name
            p.write_bytes(tpl.read_bytes() if tpl.exists() else FALLBACK.get(name, f"# {name}\n").encode())
            os.chmod(p, 0o600)


def _validate(name, data):
    if len(data) > MAX_BYTES:
        return False, f"oversized ({len(data) // 1024} KB; limit {MAX_BYTES // 1024} KB)", ""
    if b"\x00" in data:
        return False, "contains NUL bytes (not a text file)", ""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False, "not valid UTF-8", ""
    if name in REQUIRED and not text.strip():
        return False, "empty", ""
    return True, "", text


def read(name):
    """{ok, content, version, error?, fallback?, missing?}. On a bad file, returns a flagged fallback and leaves the file untouched."""
    p = _check_name(name)
    with _lock:
        ensure()
        if not p.exists():
            return {"ok": False, "missing": True, "content": "", "version": None, "error": "not created yet"}
        try:
            data = p.read_bytes()
        except OSError as e:
            return {"ok": False, "content": FALLBACK.get(name, ""), "fallback": True, "version": None, "error": f"unreadable: {e.strerror}"}
        ok, err, text = _validate(name, data)
        if ok:
            return {"ok": True, "content": text, "version": version_of(data)}
        lg = _dir() / ".last_good" / name
        if lg.exists():
            ok2, _, text2 = _validate(name, lg.read_bytes())
            if ok2:
                return {"ok": False, "fallback": "last_good", "content": text2, "version": version_of(data), "error": err}
        return {"ok": False, "fallback": "default", "content": FALLBACK.get(name, ""), "version": version_of(data), "error": err}


def effective(name):
    """Text safe to use in a prompt (fallback if the file is invalid) plus a warning if one was needed."""
    r = read(name)
    return r.get("content", ""), (f"{name}: {r['error']}" if r.get("error") and not r.get("missing") else None), r.get("version")


def status():
    out = []
    for n in NAMES:
        r = read(n)
        p = _dir() / n
        out.append({"name": n, "exists": p.exists(), "size": p.stat().st_size if p.exists() else 0,
                    "version": (r.get("version") or "")[:12] or None, "valid": bool(r.get("ok")) or bool(r.get("missing")),
                    "error": r.get("error"), "fallback": r.get("fallback")})
    return out


def _diff(theirs, mine):
    return "".join(list(difflib.unified_diff(theirs.splitlines(True), mine.splitlines(True), "on disk (newer)", "your edit", n=2))[:200])


def _snapshot(name, data):
    d = _dir() / ".revisions" / name
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    dest = d / (time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + f"-{int(time.time() * 1e6) % 1000000:06d}.md")
    dest.write_bytes(data)
    os.chmod(dest, 0o600)
    for old in sorted(d.iterdir())[:-KEEP_REVISIONS]:
        old.unlink()


def write(name, content, base_version=None, overwrite=False):
    """Save atomically. If the file changed since `base_version` was read, nothing is written and a conflict
    (with a diff) is returned unless overwrite=True was chosen explicitly."""
    p = _check_name(name)
    data = content.encode("utf-8")
    with _lock:
        ensure()
        ok, err, _ = _validate(name, data)
        if not ok:
            return {"ok": False, "error": f"Not saved: {err}. Your previous version is untouched."}
        cur = p.read_bytes() if p.exists() else None
        if cur is not None:
            if version_of(cur) == version_of(data):
                return {"ok": True, "version": version_of(data), "unchanged": True}
            if not overwrite and base_version != version_of(cur):
                theirs = cur.decode("utf-8", "replace")
                return {"ok": False, "conflict": True, "current_version": version_of(cur), "theirs": theirs, "diff": _diff(theirs, content),
                        "error": "The file changed since you opened it (edited elsewhere). Choose: reload theirs, or overwrite with your version."}
            _snapshot(name, cur)
        tmp = p.with_name(p.name + ".tmp")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
        lg = _dir() / ".last_good"
        shutil.copyfile(p, lg / name)
        os.chmod(lg / name, 0o600)
        return {"ok": True, "version": version_of(data)}


def revisions(name):
    _check_name(name)
    d = _dir() / ".revisions" / name
    return [r.name for r in sorted(d.iterdir(), reverse=True)] if d.exists() else []


def restore(name, revision):
    """Restore an older revision as the new current version (the current one is kept as a revision first)."""
    _check_name(name)
    src = _dir() / ".revisions" / name / os.path.basename(revision)
    if not src.is_file():
        return {"ok": False, "error": "No such revision."}
    return write(name, src.read_bytes().decode("utf-8", "replace"), overwrite=True)


# ---- section helpers used by the prompt builder ----
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def strip_comments(text):
    return _COMMENT.sub("", text)


def sections(text):
    """[(heading, body)] split on '## ' lines. Text before the first heading has heading ''."""
    out, head, buf = [], "", []
    for line in strip_comments(text).splitlines():
        if line.startswith("## "):
            out.append((head, "\n".join(buf).strip()))
            head, buf = line[3:].strip(), []
        else:
            buf.append(line)
    out.append((head, "\n".join(buf).strip()))
    return [(h, b) for h, b in out if b or h]
