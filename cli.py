"""Terminal mode: minimal, warm, amber-on-dark. File commands run locally (no model, no quota)."""
import difflib
import json
import os
import readline  # noqa: F401  (gives input() history + line editing)
import shutil
import subprocess
import tempfile
from datetime import datetime

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.theme import Theme

import context
import files
import nightabyss_core as core
import master
import memory
import personal
import personal_api
import speech
from speech import pick_tts, shape_for_speech

ACC, DIM, ICE, OK, BAD = "#ff9d43", "#ac7e5e", "#ffe8d2", "#6affc0", "#ff6684"
console = Console(theme=Theme({"acc": ACC, "dim": DIM, "ice": ICE, "ok": OK, "bad": BAD}))
HIST = core.DATA_DIR / "cli_history"
VOICE = {"on": False, "procs": []}
PENDING = []      # plan ids proposed during the current turn
_status = [None]  # the live "thinking" spinner, paused while we ask you something

HELP = [
    ("/ls [folder]", "list a folder (no model, instant)"),
    ("/find <name>", "find files by name"),
    ("/grep <text>", "search inside text files"),
    ("/show <path>", "preview a text file here"),
    ("/open <path>", "open a file with your desktop app"),
    ("/roots [add|remove <folder>]", "folders NightAbyssAgent may use (whole home: /roots add ~ confirm-home)"),
    ("/apply <id>  /discard <id>", "approve or drop a proposed file plan"),
    ("/undo", "undo the last applied plan"),
    ("/memory [all]", "list memories (id, category, status, cloud-eligible)"),
    ("/memory pause|resume", "stop/allow the assistant saving NEW memories"),
    ("/memory use on|off  /memory level minimal|standard", "use saved personalization in answers; how much is sent"),
    ("/remember <fact>  /correct <id> <text>  /confirm <id>", "add, supersede or confirm a memory"),
    ("/forget <id> [purge]", "delete a memory (purge also deletes matching chat history)"),
    ("/memory export|import <file>", "private backup / restore with preview"),
    ("/profile [show|edit|restore|import|path]", "private Markdown documents; import your master context"),
    ("/context  /audit [n]", "what personal context was sent; recent requests, tools, memory changes"),
    ("/history [n]", "show recent past messages"),
    ("/activity [n]", "what NightAbyssAgent did: tool calls, refusals, approvals"),
    ("/usage", "Gemini requests made today"),
    ("/export", "save this conversation as an Obsidian note"),
    ("/brief", "your day at a glance (local, free)"),
    ("/todo [add <text> [YYYY-MM-DD]]  /done <id>", "to-do list"),
    ("/settings  /set <key> <value>", "voice speed, voice, daily limit, persona"),
    ("/backup", "copy history + memory to a private backup file"),
    ("/wipe history|memory|all", "erase saved history and/or memory"),
    ("/writes on|off", "allow changes (default off)"),
    ("/voice on|off", "speak replies"),
    ("/persona nightabyss|plain", "change style (clears context)"),
    ("/clear  /model  /doctor", "reset context, show model, diagnostics"),
    ("/help  /exit", "this list, quit"),
]


# ---------- voice ----------
def stop_speaking():
    for p in VOICE["procs"]:
        if p.poll() is None:
            p.terminate()
    VOICE["procs"] = []


def speak(text):
    engine = pick_tts()
    clean = shape_for_speech(text)
    if not (VOICE["on"] and engine and clean):
        return
    stop_speaking()
    if engine == "piper":
        piper = subprocess.Popen(["piper", "--model", os.environ["NIGHTABYSS_PIPER_MODEL"], "--output-raw"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        play = subprocess.Popen(["aplay", "-q", "-r", os.getenv("NIGHTABYSS_PIPER_RATE", "22050"), "-f", "S16_LE", "-t", "raw", "-"],
                                stdin=piper.stdout, stderr=subprocess.DEVNULL)
        piper.stdin.write(clean.encode())
        piper.stdin.close()
        VOICE["procs"] = [piper, play]
    else:
        VOICE["procs"] = [subprocess.Popen(["espeak-ng", *speech.espeak_args(), clean], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]


# ---------- hooks ----------
def on_notify(line):
    console.print(f"[dim]  · {line}[/]")
    speak(line)


def on_confirm(desc):
    st = _status[0]
    if st:
        st.stop()
    console.print(Panel(desc, title="[acc]approve?[/]", border_style=ACC, box=box.ROUNDED, padding=(0, 1)))
    ok = input("  Allow? [y/N] ").strip().lower() == "y"
    if st:
        st.start()
    return ok


def on_emit(ev):
    if ev["type"] == "plan":
        t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {ACC}", pad_edge=False)
        t.add_column("action")
        t.add_column("change", overflow="fold")
        for line in ev["ops"]:
            act, _, rest = line.partition(" ")
            t.add_row(act, rest.strip())
        console.print(Panel(t, title=f"[acc]plan {ev['id']}[/] [dim]needs your approval[/]", border_style=ACC, box=box.ROUNDED))
        PENDING.append(ev["id"])
    elif ev["type"] == "preview":
        console.print(f"[dim]  ▣ preview: {ev['name']} ({ev['kind']}) - use /open or the browser mode to view[/]")


# ---------- views ----------
def banner(brain):
    hour = datetime.now().hour
    greet = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
    name = os.getenv("NIGHTABYSS_USER", "").strip()
    st = Table.grid(padding=(0, 2))
    st.add_row("[dim]model[/]", f"[ice]{brain.model}[/]", "[dim]persona[/]", f"[ice]{core.STATE['persona']}[/]")
    mem = (f"{len(core.memory_list())} memories · context {core.STATE['level']} · capture {'on' if core.STATE['capture'] else 'paused'}") if core.STATE["memory"] else "personalization off"
    u = core.usage_info()
    st.add_row("[dim]requests today[/]", f"[ice]{u['today']}{' / ' + str(u['limit']) if u['limit'] else ''}[/]", "", "")
    st.add_row("[dim]memory[/]", f"[ice]{mem}[/]", "", "")
    st.add_row("[dim]folders[/]", f"[ice]{', '.join(str(r) for r in files.roots())}[/]", "[dim]writes[/]", "[bad]ON[/]" if core.STATE["writes"] else "[ok]off[/]")
    body = Table.grid()
    body.add_row(f"[bold {ACC}]◉[/]  [ice]{greet}{', ' + name if name else ''}. All systems ready.[/]")
    body.add_row("")
    body.add_row(st)
    body.add_row("")
    body.add_row("[dim]Ask in plain words, or /help for commands. Ctrl+D to leave.[/]")
    console.print()
    console.print(Panel(body, title=f"[bold {ACC}]NightAbyssAgent[/]", subtitle=f"[dim]v{core.VERSION}[/]",
                        border_style="#ff7a1f", box=box.ROUNDED, padding=(1, 2)))


def lines_table(text, cols):
    """Turn 'a | b | c' tool output into a table; fall back to plain lines."""
    rows = [l.split(" | ") for l in text.splitlines() if l.strip()]
    if not rows or any(len(r) != len(cols) for r in rows):
        console.print(f"[ice]{text}[/]")
        return
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {ACC}", pad_edge=False)
    for c in cols:
        t.add_column(c, overflow="fold")
    for r in rows:
        t.add_row(*r)
    console.print(t)


def direct(fn, *a):
    """Run a file tool locally (bypasses the model), returning its text."""
    return getattr(fn, "__wrapped__", fn)(*a)


def _mem_table(rows):
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {ACC}", pad_edge=False)
    for c in ("id", "category", "status", "cloud", "memory"):
        t.add_column(c, overflow="fold")
    for r in rows:
        status = r["label"] if r["state"] == "active" else r["state"]
        t.add_row(str(r["id"]), r["category"], status if r["state"] != "deleted" else "deleted", "yes" if r["cloud_ok"] else "[bad]no[/]", (r["content"] or "(wiped)")[:90].replace("[", "\\["))
    console.print(t)


def _profile(arg):
    sub, _, rest = arg.partition(" ")
    rest = rest.strip()
    if sub in ("", "list"):
        for d in personal.status():
            flag = "[ok]ok[/]" if d["valid"] else f"[bad]{d['error']}[/]"
            console.print(f"[acc]{d['name']:26}[/] {d['size']:>6} B  v:{d['version'] or '-':12} {flag}" + (f" [dim](using {d['fallback']} fallback)[/]" if d["fallback"] else ""))
        console.print(f"[dim]Private folder: {personal.paths.personal_dir()}  (owner-only, outside Git and outside file-tool roots)[/]")
    elif sub == "path":
        console.print(str(personal.paths.personal_dir()))
    elif sub == "show" and rest in personal.NAMES:
        r = personal.read(rest)
        console.print(Panel(r.get("content", "") or "(empty)", title=f"[acc]{rest}[/] [dim]v:{(r.get('version') or '-')[:12]}[/]", border_style=DIM, box=box.ROUNDED))
        if r.get("error"):
            console.print(f"[bad]{r['error']}[/]")
    elif sub == "edit" and rest in personal.NAMES:
        r = personal.read(rest)
        base = r.get("version")
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write(r.get("content", ""))
            tmp = f.name
        os.chmod(tmp, 0o600)
        try:
            subprocess.run([os.environ.get("EDITOR", "nano"), tmp])
            new = open(tmp).read()
        finally:
            os.unlink(tmp)
        res = personal.write(rest, new, base)
        if res.get("conflict"):
            console.print("[bad]The file changed while you were editing.[/] Differences (disk vs yours):")
            console.print(res["diff"] or "(none)")
            if input("  Overwrite the newer file with your version? (the newer one is kept as a revision) [y/N] ").strip().lower() == "y":
                res = personal.write(rest, new, overwrite=True)
        console.print(f"[{'ok' if res.get('ok') else 'bad'}]{'Saved.' if res.get('ok') else res.get('error', 'Not saved.')}[/]")
    elif sub == "restore" and rest.split(" ")[0] in personal.NAMES:
        name, _, rev = rest.partition(" ")
        revs = personal.revisions(name)
        if not rev.strip():
            console.print("\n".join(revs) or "[dim]No revisions yet.[/]")
        else:
            res = personal.restore(name, rev.strip())
            console.print(f"[{'ok' if res.get('ok') else 'bad'}]{'Restored (current version kept as a revision).' if res.get('ok') else res.get('error')}[/]")
    elif sub == "import" and rest:
        p = os.path.expanduser(rest)
        if not os.path.isfile(p) or os.path.getsize(p) > 400_000:
            console.print("[bad]Give the path of a text/markdown file under 400 KB.[/]")
            return
        text = open(p, errors="replace").read()
        items = master.plan(text)
        counts = master.summarize(items)
        t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {ACC}", pad_edge=False)
        for c in ("section", "category", "cloud", "status"):
            t.add_column(c, overflow="fold")
        for it in items:
            t.add_row(it["title"][:60], it["category"] + (" (global)" if it["scope"] == "global" else ""), "yes" if it["cloud_ok"] else "[bad]no[/]", it["status"][:44])
        console.print(t)
        console.print(f"[dim]{counts}. Imported items are stored as 'imported, unreviewed' and 'historical' until you confirm them. Sensitive-looking sections are not cloud-eligible. Nothing is stored yet.[/]")
        if counts.get("new") and input(f"  Store the file privately and import {counts['new']} item(s)? Type 'yes': ").strip().lower() == "yes":
            r = master.apply(text)
            console.print(f"[{'ok' if r['ok'] else 'bad'}]{'Imported ' + str(r['added']) + ' memories; source saved as ' + master.SOURCE_DOC if r['ok'] else r.get('error')}[/]")
        else:
            console.print("[dim]Nothing imported.[/]")
    else:
        console.print("[dim]/profile [list] | show <doc> | edit <doc> | restore <doc> [revision] | import <file> | path[/]")


def _context():
    t = context.last()
    if not t:
        console.print("[dim]No request yet this session.[/]")
        return
    console.print(f"[acc]level[/] {t['level']}  [acc]personalized[/] {t['personalized']}  [acc]project[/] {t['project'] or '-'}  [acc]continuity[/] {t['continuity']}  [acc]sent to cloud model[/] yes (selected context only)")
    for d in t["docs"]:
        console.print(f"[dim]document[/] {d['name']} v:{d['version']} sections: {d['sections'] if d['sections'] != 'all' else 'full'}")
    for i in t["items"]:
        console.print(f"[dim]memory #{i['id']}[/] {i['category']} ({i['label']}) matched: {i['why']}")
    if not t["items"]:
        console.print("[dim]No personal memories were selected for the last request.[/]")
    if t.get("withheld_cloud"):
        console.print(f"[dim]{t['withheld_cloud']} memory item(s) are not cloud-eligible and were never considered.[/]")
    for w in t["warnings"]:
        console.print(f"[bad]{w}[/]")


def _audit(n):
    for r in memory.audit_recent(n):
        console.print(f"[dim]{r['ts'][5:16]}[/] {r['model']} docs={len(json.loads(r['docs']))} memories={json.loads(r['memory_ids'])} tools={json.loads(r['tools'])} level={r['level']}")
    for e in memory.events(None, n):
        console.print(f"[dim]{e['ts'][5:16]} memory {e['memory_id'] or '-'} {e['action']}[/] {e['reason']}")


def handle_command(text, brain):
    cmd, _, arg = text.partition(" ")
    cmd, arg = cmd.lower(), arg.strip()
    if cmd == "/help":
        t = Table(box=box.SIMPLE, show_header=False, pad_edge=False)
        for a, b in HELP:
            t.add_row(f"[acc]{a}[/]", f"[dim]{b}[/]")
        console.print(t)
    elif cmd == "/model":
        console.print(f"[ice]{brain.model}[/]")
    elif cmd == "/clear":
        brain.reset()
        console.print("[dim]Context cleared.[/]")
    elif cmd == "/roots" and arg.split(" ", 1)[0] in ("add", "remove") and " " in arg:
        sub, _, folder = arg.partition(" ")
        folder, confirm = folder.strip(), folder.strip().endswith(" confirm-home")
        folder = folder[:-len(" confirm-home")].strip() if confirm else folder
        r = files.roots_add(folder, allow_home=confirm) if sub == "add" else files.roots_remove(folder)
        console.print(f"[{'ok' if r['ok'] else 'bad'}]{r['message']}[/]")
    elif cmd == "/roots":
        for r in files.roots():
            console.print(f"[ice]{r}[/] [dim]{'' if r.exists() else '(does not exist yet)'}[/]")
        console.print("[dim]Add one:  /roots add ~/Documents   (specific folders only)[/]")
    elif cmd == "/ls":
        out = direct(files.list_folder, arg)
        if out.startswith("Error"):
            console.print(f"[bad]{out}[/]")
        else:
            t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {ACC}", pad_edge=False)
            t.add_column("name")
            for l in out.splitlines():
                t.add_row(f"[acc]{l}[/]" if l.endswith("/") else l)
            console.print(t)
    elif cmd == "/find" and arg:
        out = direct(files.find_files, arg)
        lines_table(out, ["path", "size", "modified"]) if "|" in out else console.print(f"[dim]{out}[/]")
    elif cmd == "/grep" and arg:
        console.print(f"[ice]{direct(files.search_in_files, arg)}[/]")
    elif cmd == "/show" and arg:
        try:
            p = files.safe(arg)
            body = p.read_text(errors="ignore")[:3000] if p.suffix.lower() in files.TEXT_EXT else "(not a text file; use /open)"
            console.print(Panel(body, title=f"[acc]{p.name}[/]", border_style=DIM, box=box.ROUNDED))
        except (ValueError, OSError) as e:
            console.print(f"[bad]{e}[/]")
    elif cmd == "/open" and arg:
        try:
            subprocess.Popen(["xdg-open", str(files.safe(arg))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (ValueError, OSError) as e:
            console.print(f"[bad]{e}[/]")
    elif cmd in ("/apply", "/discard") and arg:
        r = (files.apply_plan if cmd == "/apply" else files.discard_plan)(arg)
        console.print(f"[{'ok' if r['ok'] else 'bad'}]{r['message']}[/]")
    elif cmd == "/undo":
        r = files.undo_last()
        console.print(f"[{'ok' if r['ok'] else 'bad'}]{r['message']}[/]")
    elif cmd == "/writes" and arg in ("on", "off"):
        brain.set_writes(arg == "on")
        console.print(f"[{'bad' if arg == 'on' else 'ok'}]Writes {arg.upper()}.[/]" + ("[dim] Every change still asks first.[/]" if arg == "on" else ""))
    elif cmd == "/persona" and arg in (*core.PERSONAS, "jarvis"):
        arg = "nightabyss" if arg == "jarvis" else arg
        brain.set_persona(arg)
        console.print(f"[dim]Persona {arg}. Context cleared.[/]")
    elif cmd == "/voice" and arg in ("on", "off"):
        if arg == "on" and not pick_tts():
            console.print("[bad]No speech engine. Install: sudo pacman -S espeak-ng[/]")
        else:
            VOICE["on"] = arg == "on"
            stop_speaking() if arg == "off" else None
            console.print(f"[dim]Voice {arg} ({pick_tts()}).[/]")
    elif cmd == "/doctor":
        for l in brain.doctor_lines(pick_tts()):
            console.print(("[ok]" if "[ ok" in l or "[ok" in l else "[bad]" if "FAIL" in l else "[dim]") + l.replace("[", "\\[") + "[/]")
    elif cmd == "/memory" and arg in ("pause", "resume"):
        console.print(f"[ok]{core.settings_set('memory_capture', 'off' if arg == 'pause' else 'on')['message']}[/] [dim]New memories are {'NOT ' if arg == 'pause' else ''}saved automatically; existing ones still apply.[/]")
    elif cmd == "/memory" and arg.startswith("use "):
        console.print(f"[ok]{core.settings_set('memory_use', arg[4:].strip())['message']}[/] [dim]Off = no personalization or memories are sent; nothing is deleted.[/]")
    elif cmd == "/memory" and arg.startswith("level "):
        r = core.settings_set("context_level", arg[6:].strip())
        console.print(f"[{'ok' if r['ok'] else 'bad'}]{r['message']}[/]")
    elif cmd == "/memory" and arg.startswith("export "):
        out = os.path.expanduser(arg[7:].strip())
        if os.path.exists(out):
            console.print("[bad]That file already exists; choose a new name (nothing is overwritten).[/]")
        else:
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(personal_api.export_all(), f, indent=1)
            console.print(f"[ok]Saved {out} (owner-only). It contains your private data and is not encrypted.[/]")
    elif cmd == "/memory" and arg.startswith("import "):
        src = os.path.expanduser(arg[7:].strip())
        try:
            data = json.load(open(src))
        except (OSError, ValueError):
            console.print("[bad]Could not read that file as JSON.[/]")
            return None
        _, prev = personal_api.handle("POST", "/api/personal/import", {}, {"mode": "preview", "data": data}, None)
        console.print(f"[dim]Preview: memories {prev.get('memories', {}).get('counts') if prev.get('memories') else '-'}; documents {[(d['name'], d['status']) for d in prev.get('documents', [])]}[/]")
        if input("  Apply this import? Replaced documents are kept as revisions. Type 'yes': ").strip().lower() == "yes":
            _, done = personal_api.handle("POST", "/api/personal/import", {}, {"mode": "apply", "data": data}, None)
            console.print(f"[ok]Imported: {done.get('memories', {}) and done['memories'].get('added')} memories.[/]")
    elif cmd == "/memory":
        rows = memory.list_("all" if arg == "all" else "active")
        for r in rows:
            r["label"] = memory.label(r) if r["state"] == "active" else r["state"]
        _mem_table(rows) if rows else console.print("[dim]Nothing remembered yet. Tell NightAbyssAgent about yourself, or use /remember <fact>.[/]")
    elif cmd == "/remember" and arg:
        ok, msg = core.memory_add(arg)
        console.print(f"[{'ok' if ok else 'bad'}]{msg}[/]")
    elif cmd == "/correct" and arg.split(" ", 1)[0].isdigit() and " " in arg:
        mid, _, new = arg.partition(" ")
        r = memory.supersede(int(mid), new.strip())
        console.print(f"[{'ok' if r['ok'] else 'bad'}]{r['message']}[/]")
    elif cmd == "/confirm" and arg.isdigit():
        console.print(f"[ok]{memory.confirm(int(arg))['message']}[/]")
    elif cmd == "/forget" and arg.split(" ")[0].isdigit():
        mid, _, flag = arg.partition(" ")
        ok = core.memory_forget(int(mid), purge_history=flag.strip() == "purge")
        console.print("[ok]Deleted (content wiped)." + (" Matching chat history was also removed." if flag.strip() == "purge" else " Past chat history may still mention it; add 'purge' to remove that too.") + "[/]" if ok else "[bad]No such memory.[/]")
    elif cmd == "/profile":
        _profile(arg)
    elif cmd == "/context":
        _context()
    elif cmd == "/audit":
        _audit(int(arg) if arg.isdigit() else 8)
    elif cmd == "/history":
        for m in core.history_recent(int(arg) if arg.isdigit() else 10):
            who = "[acc]you[/]" if m["role"] == "user" else "[ok]nightabyss[/]"
            console.print(f"[dim]{m['ts'][:16]}[/] {who} {m['content'][:200].replace('[', chr(92) + '[')}")
    elif cmd == "/wipe" and arg in ("history", "memory", "all"):
        if input(f"  Permanently erase {arg}? Type 'yes' to confirm: ").strip().lower() == "yes":
            core.wipe(arg)
            console.print(f"[ok]Erased {arg}.[/]")
        else:
            console.print("[dim]Cancelled.[/]")
    elif cmd == "/activity":
        rows = core.activity_recent(int(arg) if arg.isdigit() else 15)
        console.print("\n".join(f"[dim]{r.replace('[', chr(92) + '[')}[/]" for r in rows) or "[dim]Nothing yet.[/]")
    elif cmd == "/usage":
        u = core.usage_info()
        console.print(f"[ice]{u['today']}[/] [dim]requests today (estimate)" + (f" of your {u['limit']} limit" if u["limit"] else "; set NIGHTABYSS_DAILY_LIMIT in .env to see a percentage") + "[/]")
    elif cmd == "/export":
        r = files.export_conversation()
        console.print(f"[{'ok' if r['ok'] else 'bad'}]{r['message']}[/]")
    elif cmd == "/brief":
        console.print(Panel(direct(files.daily_brief), title="[acc]brief[/]", border_style=DIM, box=box.ROUNDED))
    elif cmd == "/todo":
        if arg.startswith("add "):
            parts = arg[4:].rsplit(" ", 1)
            due = parts[1] if len(parts) == 2 and len(parts[1]) == 10 and parts[1][4] == "-" else ""
            console.print(f"[ice]{core.add_todo.__wrapped__(parts[0] if due else arg[4:], due)}[/]")
        else:
            console.print(f"[ice]{core.list_todos.__wrapped__()}[/]")
    elif cmd == "/done" and arg.isdigit():
        console.print(f"[ice]{core.complete_todo.__wrapped__(int(arg))}[/]")
    elif cmd == "/settings":
        for k, v in core.settings_get().items():
            console.print(f"[acc]{k:12}[/] [ice]{v}[/] [dim]{core.SETTING_RULES[k][1]}[/]")
    elif cmd == "/set" and len(arg.split(None, 1)) >= 1:
        k, _, v = arg.partition(" ")
        r = core.settings_set(k, v.strip())
        console.print(f"[{'ok' if r['ok'] else 'bad'}]{r['message']}[/]")
    elif cmd == "/backup":
        console.print(f"[ok]Backup saved: {core.backup_db()}[/]")
    elif cmd == "/exit":
        return "exit"
    else:
        console.print("[dim]Unknown command or missing argument. /help lists them.[/]")
    return None


def offer_plans():
    """Plans can only be approved by you, here or in the browser."""
    while PENDING:
        pid = PENDING.pop(0)
        if not core.STATE["writes"]:
            console.print(f"[dim]  Plan {pid} is waiting. Turn on /writes on, then /apply {pid} (or /discard {pid}).[/]")
            continue
        if input(f"  Apply plan {pid} now? [y/N] ").strip().lower() == "y":
            r = files.apply_plan(pid)
            console.print(f"[{'ok' if r['ok'] else 'bad'}]{r['message']}[/]")
        else:
            console.print(f"[dim]  Kept pending. /apply {pid} or /discard {pid} later.[/]")


def _complete(text, state):
    """Tab completion: slash commands first, then file names inside your folders."""
    buf = readline.get_line_buffer().lstrip()
    if " " not in buf:
        opts = [c for c in COMMANDS if c.startswith(text)]
    elif buf.split()[0] in ("/ls", "/show", "/open"):
        d, _, pre = text.rpartition("/")
        base = (files.roots()[0] / d) if d else files.roots()[0]
        try:
            opts = [f"{d + '/' if d else ''}{n.name}{'/' if n.is_dir() else ''}" for n in sorted(base.iterdir())
                    if n.name.startswith(pre) and not n.name.startswith(".")]
        except OSError:
            opts = []
    else:
        opts = []
    return opts[state] if state < len(opts) else None


COMMANDS = ["/help", "/model", "/clear", "/roots", "/ls", "/find", "/grep", "/show", "/open", "/apply", "/discard", "/undo",
            "/writes", "/voice", "/persona", "/memory", "/remember", "/correct", "/confirm", "/profile", "/context", "/audit", "/forget", "/history", "/wipe", "/activity", "/usage",
            "/export", "/brief", "/todo", "/done", "/settings", "/set", "/backup", "/doctor", "/exit"]


def prompt():
    return input("\n\x01\x1b[38;2;255;157;67m\x02❯\x01\x1b[0m\x02 ").strip()


def run_cli(brain):
    try:
        HIST.parent.mkdir(parents=True, exist_ok=True)
        readline.read_history_file(HIST)
    except (OSError, ValueError):
        pass
    readline.set_completer(_complete)
    readline.set_completer_delims(" \t\n")
    readline.parse_and_bind("tab: complete")
    core.set_hooks(notify=on_notify, confirm=on_confirm, emit=on_emit)
    core.log("system", f"cli session start, model={brain.model}")
    banner(brain)
    while True:
        try:
            text = prompt()
        except (EOFError, KeyboardInterrupt):
            console.print()
            break
        stop_speaking()
        if not text:
            continue
        if text.startswith("/"):
            if handle_command(text, brain) == "exit":
                break
            continue
        try:
            with console.status(f"[acc]thinking…[/]", spinner="dots") as st:
                _status[0] = st
                reply = brain.ask(text)
            _status[0] = None
        except KeyboardInterrupt:
            _status[0] = None
            console.print("[dim]interrupted[/]")
            continue
        except Exception as e:
            _status[0] = None
            console.print(f"[bad]{core.describe_error(e)}[/]")
            continue
        console.print(Panel(reply, title=f"[acc]nightabyss[/]", title_align="left", border_style=DIM, box=box.ROUNDED, padding=(0, 1)))
        speak(reply)
        offer_plans()
    try:
        readline.write_history_file(HIST)
    except OSError:
        pass
    stop_speaking()
    core.log("system", "cli session end")
    console.print(f"[dim]Goodbye.[/]")
