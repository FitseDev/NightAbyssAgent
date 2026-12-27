"""Local file tools for NightAbyssAgent.

Safety model:
  * the model can only touch folders listed in NIGHTABYSS_ROOTS (default ~/NightAbyssFiles)
  * hidden items and secret-looking files are blocked; no shell, no overwrite, no permanent delete
  * changes are PLANNED by the model but APPLIED only by a human (button / CLI command)
  * "delete" moves to <root>/.nightabyss-trash; every applied batch is journaled and undoable
  * show_file previews a file on screen WITHOUT sending its contents to the model
"""
import json
import os
import subprocess
import secrets
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

import nightabyss_core as core
from nightabyss_core import STATE, DATA_DIR, log, tool

JOURNAL = DATA_DIR / "undo.json"
SECRET_HINTS = (".pem", ".key", ".p12", ".kdbx", "id_rsa", "id_ed25519", "secret", "password", "token", "credential")
SKIP_DIRS = {"node_modules", "__pycache__", ".git", ".venv"}
TEXT_EXT = {".txt", ".md", ".markdown", ".json", ".csv", ".py", ".log", ".yml", ".yaml", ".toml", ".ini", ".conf", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".html", ".css", ".sh", ".bash", ".rst", ".org", ".xml", ".diff", ".sql", ".rs", ".go", ".java", ".c", ".h", ".cpp"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp"}
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif", ".bmp": "image/bmp", ".pdf": "application/pdf"}
PLANS, PREVIEWS = {}, {}
_lock = threading.Lock()


def roots():
    raw = os.getenv("NIGHTABYSS_ROOTS", "")
    rs = [Path(p).expanduser().resolve() for p in raw.split(":") if p.strip()]
    rs += [Path(p).resolve() for p in core.SETTINGS.get("roots", []) if Path(p).resolve() not in rs]
    rs = rs or [Path.home().resolve() / "NightAbyssFiles"]
    vault = os.getenv("NIGHTABYSS_VAULT", "").strip()  # an Obsidian vault is simply another allowed folder
    if vault and Path(vault).expanduser().resolve() not in rs:
        rs.append(Path(vault).expanduser().resolve())
    return rs


BLOCKED_ROOTS = ("/etc", "/usr", "/var", "/boot", "/sys", "/proc", "/dev", "/bin", "/sbin", "/lib", "/root", "/opt", "/srv")


def roots_add(path, allow_home=False):
    """Human action (terminal only): approve one more folder for NightAbyssAgent."""
    p = Path(str(path)).expanduser().resolve()
    if not p.is_dir():
        return {"ok": False, "message": f"{p} is not a folder."}
    dd = core.DATA_DIR.resolve()
    if p == dd or dd in p.parents:  # a root may CONTAIN the data folder (e.g. your home); safe() still blocks it by path
        return {"ok": False, "message": "That folder contains NightAbyssAgent's private data, so it can never be an allowed folder."}
    if p == Path("/") or any(p == Path(b) or Path(b) in p.parents for b in BLOCKED_ROOTS):
        return {"ok": False, "message": "That is the filesystem root or a system folder, which is never allowed. Pick a folder in your home."}
    if p == Path.home().resolve() and not allow_home:
        return {"ok": False, "message": "That is your whole home folder. If you really want that, type: /roots add ~ confirm-home   (hidden folders like ~/.ssh and secret-looking files stay blocked; changes still need /writes on and your approval)."}
    if any(part.startswith(".") for part in p.relative_to(Path.home().resolve()).parts) if Path.home().resolve() in p.parents else False:
        return {"ok": False, "message": "Hidden folders (like ~/.ssh or ~/.config) are never allowed."}
    if p in roots():
        return {"ok": False, "message": "Already allowed."}
    core.save_setting("roots", core.SETTINGS.get("roots", []) + [str(p)])
    log("system", f"root added: {p}")
    return {"ok": True, "message": f"Added {p}. NightAbyssAgent can now search, show and (with your approval) reorganize files there."}


def roots_remove(path):
    p = str(Path(str(path)).expanduser().resolve())
    saved = core.SETTINGS.get("roots", [])
    if p not in saved:
        return {"ok": False, "message": "Not in your saved folders (folders set in .env must be removed there)."}
    core.save_setting("roots", [x for x in saved if x != p])
    log("system", f"root removed: {p}")
    return {"ok": True, "message": f"Removed {p}."}


def out_dir():
    d = roots()[0] / "nightabyss-created"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _root_of(p):
    return next((r for r in roots() if p == r or r in p.parents), None)


def safe(path, must_exist=True):
    """Resolve a path and refuse anything outside the roots, hidden, or secret-looking."""
    p = Path(str(path)).expanduser()
    if not p.is_absolute():
        p = roots()[0] / p
    p = p.resolve()
    if p == core.DATA_DIR.resolve() or core.DATA_DIR.resolve() in p.parents:
        raise ValueError("NightAbyssAgent's private data folder is never available to file tools")
    root = _root_of(p)
    if root is None:
        raise ValueError(f"'{path}' is outside your allowed folders ({', '.join(str(r) for r in roots())}). "
                         "The user can approve another folder in the terminal with: /roots add <folder>")
    if any(part.startswith(".") for part in p.relative_to(root).parts):
        raise ValueError("hidden items are blocked")
    if any(h in p.name.lower() for h in SECRET_HINTS):
        raise ValueError("that looks like a secrets file; blocked")
    if must_exist and not p.exists():
        raise ValueError(f"'{path}' does not exist")
    return p


WALK = {"timed_out": False}


def _walk(base, seconds=8):
    """Walk a folder, skipping hidden items; stops after a time limit so huge folders can't hang a search."""
    end = time.time() + seconds
    for dp, dns, fns in os.walk(base):
        if time.time() > end:
            WALK["timed_out"] = True
            return
        dns[:] = [d for d in dns if not d.startswith(".") and d not in SKIP_DIRS]
        for fn in fns:
            if not fn.startswith(".") and not any(h in fn.lower() for h in SECRET_HINTS):
                yield Path(dp) / fn


def _scope(folder):
    return [safe(folder)] if folder else [r for r in roots() if r.exists()]


def _fmt(p):
    st = p.stat()
    return f"{p} | {st.st_size / 1024:.0f} KB | {datetime.fromtimestamp(st.st_mtime):%Y-%m-%d}"


# NIGHTABYSS_PREVIEW_AUTO_POPUP_V1

def _preview_entry(p, entry_type=None, line=None, snippet=None):
    """Small structured metadata for the local Voice preview; never reads file contents."""
    try:
        st = p.stat()
        is_dir = p.is_dir()
        item = {
            "type": entry_type or ("directory" if is_dir else "file"),
            "name": p.name,
            "path": str(p),
            "size": "Folder" if is_dir else f"{st.st_size / 1024:.0f} KB",
            "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        }
    except OSError:
        item = {"type": entry_type or "file", "name": p.name, "path": str(p)}
    if line is not None:
        item["line"] = str(line)
    if snippet:
        item["snippet"] = str(snippet)[:180]
    return item


def _emit_preview_event(kind, name, text=None, items=None, note=None):
    """Send a bounded, content-aware preview event to Voice mode when a web session is active."""
    event = {"type": "preview", "kind": str(kind), "name": str(name)[:240]}
    if text is not None:
        event["text"] = str(text)[:100_000]
    if items is not None:
        event["items"] = list(items)[:500]
    if note:
        event["note"] = str(note)[:500]
    try:
        core.emit(event)
    except Exception:
        # A disconnected browser must never make a read-only file tool fail.
        pass


def _preview_match_items(lines):
    """Turn 'path:line: snippet' search results into safe display metadata."""
    items = []
    for row in lines[:15]:
        parts = row.rsplit(":", 2)
        if len(parts) == 3 and parts[1].strip().isdigit():
            path, lineno, snippet = parts
            try:
                p = Path(path)
                items.append(_preview_entry(p, "match", lineno.strip(), snippet.strip()))
            except (TypeError, ValueError):
                items.append({"type": "match", "name": path, "line": lineno, "snippet": snippet[:180]})
        else:
            items.append({"type": "match", "name": row[:120], "snippet": row[:180]})
    return items


# ---------- read tools ----------
@tool("read")
def list_folder(folder: str = "") -> str:
    """List names/types/sizes in an allowed folder and show the result in Voice mode's smart preview popup."""
    try:
        base = safe(folder) if folder else roots()[0]
        if not base.is_dir():
            return "Not a folder."
        rows = sorted(
            (p for p in base.iterdir()
             if not p.name.startswith(".") and not any(h in p.name.lower() for h in SECRET_HINTS)),
            key=lambda p: (not p.is_dir(), p.name.lower()),
        )
        shown = rows[:100]
        out = [f"{p.name}/" if p.is_dir() else f"{p.name} ({p.stat().st_size / 1024:.0f} KB)" for p in shown]
        result = "\n".join(out) + (f"\n... {len(rows) - 100} more" if len(rows) > 100 else "") if out else "(empty)"
        items = [_preview_entry(p) for p in shown]
        note = f"Showing 100 of {len(rows)} entries." if len(rows) > 100 else None
        _emit_preview_event("directory", f"Files in {base.name or str(base)}", text=result, items=items, note=note)
        return result
    except (ValueError, OSError) as e:
        return f"Error: {e}"

@tool("read")
def find_files(query: str, folder: str = "") -> str:
    """Find files by name in allowed folders. Opens structured search results in the Voice smart preview popup."""
    try:
        q, hits = query.lower(), []
        WALK["timed_out"] = False
        for base in _scope(folder):
            hits += [p for p in _walk(base) if q in p.name.lower()]
        hits.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        note = "Stopped after 8 seconds; narrow the search with a folder." if WALK["timed_out"] else None
        if hits:
            result = "\n".join(_fmt(p) for p in hits[:40])
            if len(hits) > 40:
                result += f"\n... {len(hits) - 40} more"
            if note:
                result += f"\n({note})"
            items = [_preview_entry(p) for p in hits[:40]]
            _emit_preview_event("search", f"File search: {query}", text=result, items=items, note=note)
            return result
        result = "No matches." + (f" ({note})" if note else "")
        _emit_preview_event("search", f"File search: {query}", text=result, items=[], note=note)
        return result
    except (ValueError, OSError) as e:
        return f"Error: {e}"

def pdf_text(p):
    """Text of a PDF via poppler's pdftotext (first 30 pages). Empty if unavailable."""
    if not shutil.which("pdftotext"):
        return ""
    try:
        return subprocess.run(["pdftotext", "-l", "30", str(p), "-"], capture_output=True, timeout=15).stdout.decode(errors="ignore")
    except (subprocess.SubprocessError, OSError):
        return ""


@tool("read")
def search_in_files(text: str, folder: str = "") -> str:
    """Search allowed text files/PDFs for a phrase. Shows matching files, line numbers, and snippets in the Voice preview popup."""
    try:
        q, out, pdfs = text.lower(), [], 0
        WALK["timed_out"] = False
        stop = False
        for base in _scope(folder):
            for p in _walk(base):
                ext = p.suffix.lower()
                if ext == ".pdf":
                    if pdfs >= 40 or p.stat().st_size > 8_000_000:
                        continue
                    pdfs += 1
                    body = pdf_text(p)
                elif ext in TEXT_EXT and p.stat().st_size <= 1_000_000:
                    try:
                        body = p.read_text(errors="ignore")
                    except OSError:
                        continue
                else:
                    continue
                for n, line in enumerate(body.splitlines(), 1):
                    if q in line.lower():
                        out.append(f"{p}:{n}: {line.strip()[:160]}")
                        if len(out) >= 15:
                            stop = True
                            break
                if stop:
                    break
            if stop:
                break
        timed_note = "Stopped after 8 seconds; narrow the search with a folder." if WALK["timed_out"] else None
        result = "\n".join(out) if out else "No matches."
        if timed_note:
            result += f"\n({timed_note})"
        _emit_preview_event("matches", f"Text matches: {text}", text=result,
                            items=_preview_match_items(out), note=timed_note)
        return result
    except (ValueError, OSError) as e:
        return f"Error: {e}"

@tool("read")
def read_file(path: str) -> str:
    """Read the first 20000 characters of a text file inside the allowed folders. The contents are sent to the cloud model, so prefer show_file when the user only wants to see a file."""
    try:
        p = safe(path)
        if p.suffix.lower() == ".pdf":
            return pdf_text(p)[:20000] or "Could not read that PDF (needs poppler: sudo pacman -S poppler)."
        if p.suffix.lower() not in TEXT_EXT:
            return "Only text files and PDFs can be read. Use show_file to display other files."
        return p.read_text(errors="ignore")[:20000]
    except (ValueError, OSError) as e:
        return f"Error: {e}"


def register_preview(p):
    kind = "image" if p.suffix.lower() in IMG_EXT else "pdf" if p.suffix.lower() == ".pdf" else "text" if p.suffix.lower() in TEXT_EXT else None
    if not kind:
        raise ValueError("can only preview images, PDFs and text files")
    if p.stat().st_size > 15 * 2**20:
        raise ValueError("file is larger than 15 MB")
    pid = secrets.token_urlsafe(16)
    with _lock:
        if len(PREVIEWS) > 200:
            PREVIEWS.pop(next(iter(PREVIEWS)))
        PREVIEWS[pid] = p
    core.emit({"type": "preview", "id": pid, "name": p.name, "kind": kind, "url": f"/preview/{pid}"})


@tool("read")
def show_file(path: str) -> str:
    """Display an image, PDF or text file on the user's screen in the preview box. Does NOT send the file's contents to the model."""
    try:
        register_preview(safe(path))
        return "Shown on screen."
    except (ValueError, OSError) as e:
        return f"Error: {e}"


def preview_bytes(pid):
    p = PREVIEWS.get(pid)
    if not p or not p.exists():
        return None
    return p.read_bytes(), MIME.get(p.suffix.lower(), "text/plain; charset=utf-8")


# ---------- create (write tool: needs Writes ON + confirmation) ----------
@tool("write")
def create_file(name: str, content: str) -> str:
    """Create a new text file (.md .txt .csv .json .py ...) with the given content in the user's output folder. Never overwrites. Shows a preview afterwards."""
    base = os.path.basename(name.strip()) or "note.md"
    if Path(base).suffix.lower() not in TEXT_EXT or base.startswith(".") or any(h in base.lower() for h in SECRET_HINTS):
        return "Refused: unsupported or unsafe file name."
    dst, i = out_dir() / base, 1
    while dst.exists():
        dst = out_dir() / f"{Path(base).stem}-{i}{Path(base).suffix}"
        i += 1
    dst.write_text(content[:200_000])
    if not dst.is_file() or dst.stat().st_size != len(content[:200_000].encode()):
        return f"Error: the write could not be verified for {dst}."
    register_preview(dst)
    return f"Created {dst} (verified: file exists, {dst.stat().st_size} bytes)"


# ---------- plan -> human approval -> apply -> undo ----------
@tool("read")  # creates no change by itself: only a human can apply a plan
def propose_file_ops(operations_json: str) -> str:
    """Propose file changes for the user to approve; you CANNOT apply them. operations_json is a JSON list like
    [{"op":"mkdir","dst":"Invoices"},{"op":"move","src":"a.pdf","dst":"Invoices/a.pdf"},{"op":"trash","src":"old.txt"}].
    Ops: mkdir, move (also renames; destination must not exist), trash (moves to a recoverable trash). Max 200."""
    try:
        raw = json.loads(operations_json)
        if not isinstance(raw, list) or not raw or len(raw) > 200:
            return "Error: give a JSON list of 1-200 operations."
        ops, made = [], set()
        for o in raw:
            op = o.get("op")
            if op == "mkdir":
                d = safe(o["dst"], must_exist=False)
                if d.exists():
                    return f"Error: {d} already exists."
                made.add(d)
                ops.append(("mkdir", None, d))
            elif op in ("move", "trash"):
                s = safe(o["src"])
                if op == "trash":
                    root = _root_of(s)
                    d = root / ".nightabyss-trash" / time.strftime("%Y%m%d-%H%M%S") / s.relative_to(root)
                else:
                    d = safe(o["dst"], must_exist=False)
                    if d.exists():
                        return f"Error: destination {d} already exists (no overwriting)."
                    if d.parent not in made and not d.parent.exists():
                        return f"Error: folder {d.parent} does not exist; add a mkdir first."
                ops.append((op, s, d))
            else:
                return f"Error: unknown op '{op}'."
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return f"Error: {e}"
    pid = secrets.token_hex(3)
    PLANS[pid] = ops
    lines = [f"{op.upper():5} {s or ''}{' -> ' if s else ''}{d}" for op, s, d in ops]
    core.emit({"type": "plan", "id": pid, "ops": lines})
    log("tool", f"plan {pid}: {len(ops)} ops proposed")
    return f"Plan {pid} ({len(ops)} changes) is waiting for the user's approval. You cannot approve it; tell the user to review and apply it."


def _journal():
    try:
        return json.loads(JOURNAL.read_text())
    except (OSError, ValueError):
        return []


def apply_plan(pid):
    """Human action. Requires Writes ON. Returns {ok, message}."""
    ops = PLANS.get(pid)
    if not ops:
        return {"ok": False, "message": f"No plan '{pid}'."}
    if not STATE["writes"]:
        return {"ok": False, "message": "Writes are off. Turn Allow writes on, then apply."}
    done, mk = [], []
    try:
        for op, s, d in ops:
            if op == "mkdir":
                d.mkdir(parents=True)
                mk.append(str(d))
            else:
                if d.exists():
                    raise FileExistsError(str(d))
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(s), str(d))
                done.append([str(s), str(d)])
        msg = f"Applied plan {pid}: {len(ops)} changes. Undo is available."
        ok = True
    except OSError as e:
        msg, ok = f"Stopped after {len(done)} changes: {e}", False
    if done or mk:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        JOURNAL.write_text(json.dumps(_journal()[-49:] + [{"plan": pid, "ts": time.time(), "moves": done, "mkdirs": mk}]))
        try:
            os.chmod(JOURNAL, 0o600)
        except OSError:
            pass
    PLANS.pop(pid, None)
    log("tool", f"APPLIED {pid}: {msg}")
    return {"ok": ok, "message": msg}


def discard_plan(pid):
    PLANS.pop(pid, None)
    return {"ok": True, "message": f"Discarded plan {pid}."}


def undo_last():
    """Human action: reverse the most recent applied batch."""
    j = _journal()
    if not j:
        return {"ok": False, "message": "Nothing to undo."}
    e, back = j.pop(), 0
    for s, d in reversed(e["moves"]):
        if Path(d).exists() and not Path(s).exists():
            Path(s).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(d, s)
            back += 1
    for d in reversed(e["mkdirs"]):
        try:
            Path(d).rmdir()
        except OSError:
            pass
    JOURNAL.write_text(json.dumps(j))
    log("tool", f"UNDO plan {e['plan']}: {back} moves reversed")
    return {"ok": True, "message": f"Undid plan {e['plan']}: {back} items restored."}


def export_conversation(limit=300):
    """Human action: save the recent conversation and remembered facts as an Obsidian-ready note."""
    msgs = core.history_recent(limit)
    if not msgs:
        return {"ok": False, "message": "No conversation to export yet."}
    vault = os.getenv("NIGHTABYSS_VAULT", "").strip()
    d = Path(vault).expanduser() / "NightAbyssAgent" / "Conversations" if vault else out_dir()
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H%M")
    path, i = d / f"NightAbyssAgent conversation {stamp}.md", 1
    while path.exists():
        path, i = d / f"NightAbyssAgent conversation {stamp}-{i}.md", i + 1
    lines = ["---", "tags: [nightabyss, conversation]", f"date: {datetime.now():%Y-%m-%d}", "---", "", f"# NightAbyssAgent conversation {stamp}", ""]
    facts = core.memory_list()
    if facts:
        lines += ["## What NightAbyssAgent remembers", *[f"- {f}" for _, _, f in facts], ""]
    day = None
    for m in msgs:
        if m["ts"][:10] != day:
            day = m["ts"][:10]
            lines += [f"## {day}", ""]
        lines += [f"**{'You' if m['role'] == 'user' else 'NightAbyssAgent'}** ({m['ts'][11:16]} UTC): {m['content']}", ""]
    path.write_text("\n".join(lines))
    log("system", f"exported conversation to {path}")
    return {"ok": True, "message": f"Saved {path}", "path": str(path)}


@tool("read")
def daily_brief() -> str:
    """Create a local snapshot of the user's day and show it as a formatted report in the Voice preview popup."""
    now = datetime.now()
    today, out = f"{now:%Y-%m-%d}", [f"{now:%A %d %B %Y, %H:%M}", ""]
    todos = core.todos_open()
    if todos:
        out.append(f"## {len(todos)} open to-dos")
        for i, t, d in todos[:8]:
            out.append(f"- #{i} {t}" + (" (OVERDUE)" if d and d < today else " (today)" if d == today else f" (due {d})" if d else ""))
    else:
        out.append("## Open to-dos\n- No open to-dos.")
    cutoff, recent, seen = time.time() - 7 * 86400, [], 0
    for base in (r for r in roots() if r.exists()):
        for p in _walk(base):
            seen += 1
            if seen > 20000:
                break
            try:
                if p.stat().st_mtime >= cutoff:
                    recent.append((p.stat().st_mtime, p))
            except OSError:
                pass
    recent.sort(reverse=True)
    out.append(f"## Files changed in the last 7 days ({len(recent)})")
    out += [f"- {p.name}" for _, p in recent[:5]] or ["- No recent file changes."]
    if PLANS:
        out.append(f"\n## Pending approvals\n- {len(PLANS)} file plan(s) waiting for your approval.")
    u = core.usage_info()
    out.append(f"\n## Usage\n- Requests today: {u['today']}" + (f" of {u['limit']}" if u["limit"] else ""))
    result = "\n".join(out)
    _emit_preview_event("report", "NightAbyssAgent Daily Brief.md", text=result)
    return result

# register with the shared tool list; replace the old home-only listing tool
for _f in (list_folder, find_files, search_in_files, read_file, show_file, create_file, propose_file_ops, daily_brief):
    core.TOOLS.append(_f)
if core.list_directory in core.TOOLS:
    core.TOOLS.remove(core.list_directory)
    core.REGISTRY.pop("list_directory", None)
