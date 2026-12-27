"""Local, free text-to-speech helpers shared by the CLI and the browser server."""
import os
import re
import shutil
import subprocess
import tempfile


CFG = {"speed": 165, "voice": ""}  # set from saved settings


def espeak_args():
    return ["-s", str(CFG["speed"])] + (["-v", CFG["voice"]] if CFG["voice"] else [])


def pick_tts(need_player=True):
    """piper if configured (CLI also needs aplay), else espeak-ng, else None."""
    if os.getenv("NIGHTABYSS_PIPER_MODEL") and shutil.which("piper") and (shutil.which("aplay") or not need_player):
        return "piper"
    return "espeak-ng" if shutil.which("espeak-ng") else None


def shape_for_speech(text):
    """Convert Markdown replies into natural speech without voicing formatting syntax.

    Rich formatting remains available to the UI; this helper is only for TTS.
    Large fenced code blocks are announced rather than read character by character.
    """
    text = str(text or "")

    # Don't read source code aloud. The code remains visible in the text UI.
    text = re.sub(
        r"(?ms)^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*$",
        " Code example is shown on screen. ",
        text,
    )

    # Convert Markdown tables into natural, comma-separated rows and omit divider rows.
    lines = text.splitlines()
    spoken_lines = []
    i = 0
    row_re = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
    divider_re = re.compile(r"^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*(?:\|[ \t]*:?-{3,}:?[ \t]*)+\|?[ \t]*$")
    while i < len(lines):
        if not row_re.match(lines[i]):
            spoken_lines.append(lines[i])
            i += 1
            continue
        rows = []
        while i < len(lines) and row_re.match(lines[i]):
            rows.append(lines[i])
            i += 1
        for row in rows:
            if divider_re.match(row):
                continue
            cells = [cell.strip() for cell in row.strip().strip("|").split("|") if cell.strip()]
            if cells:
                spoken_lines.append(", ".join(cells) + ".")
    text = "\n".join(spoken_lines)

    # Images and links: speak the useful label, not Markdown syntax or a URL.
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", lambda m: ("Image: " + m.group(1)) if m.group(1).strip() else "Image", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^\s*\[([^\]]+)\]:\s*\S+\s*$", r"\1", text, flags=re.M)

    # Remove source footers and raw URLs before cleaning repeated punctuation.
    text = re.sub(r"^\s*Sources?:.*$", "", text, flags=re.I | re.M)
    text = re.sub(r"https?://\S+|www\.\S+", "", text, flags=re.I)

    # Markdown structure: heading markers become headings in text, not spoken hashes.
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*>\s?", "", text, flags=re.M)
    text = re.sub(r"^\s*(?:[-*+]\s+|\d+[.)]\s+|\[\s?[xX ]\s?\]\s+)", "", text, flags=re.M)

    # Remove horizontal rules and table divider rows.
    text = re.sub(r"^[ \t]*(?:-{3,}|_{3,}|\*{3,}|/{3,})[ \t]*$", "", text, flags=re.M)
    text = re.sub(r"^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*(?:\|[ \t]*:?-{3,}:?[ \t]*)+\|?[ \t]*$", "", text, flags=re.M)

    # Inline formatting markers; preserve the words inside them.
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text, flags=re.S)
    text = re.sub(r"__(.*?)__", r"\1", text, flags=re.S)
    text = re.sub(r"~~(.*?)~~", r"\1", text, flags=re.S)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"\1", text)
    text = re.sub(r"(?<!\w)(?:#{1,6}|-{3,}|/{2,}|\*{2,}|_{2,}|~{2,})(?!\w)", " ", text)

    # Tables should be spoken as a sequence of values, not "vertical bar".
    text = text.replace("|", ", ")
    text = re.sub(r"[<>]+", " ", text)
    text = re.sub(r"\\\\([\\`*_{}\[\]()#+.!|>-])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1400]
def synth_wav(text):
    """Return WAV bytes for the browser to play, or None if no engine works."""
    engine, clean = pick_tts(need_player=False), shape_for_speech(text)
    if not engine or not clean:
        return None
    try:
        if engine == "piper":
            with tempfile.TemporaryDirectory() as d:
                out = os.path.join(d, "out.wav")
                subprocess.run(["piper", "--model", os.environ["NIGHTABYSS_PIPER_MODEL"], "--output_file", out],
                               input=clean.encode(), capture_output=True, timeout=30, check=True)
                with open(out, "rb") as f:
                    return f.read()
        r = subprocess.run(["espeak-ng", "--stdout", *espeak_args(), clean],
                           capture_output=True, timeout=30, check=True)
        return r.stdout or None
    except (subprocess.SubprocessError, OSError):
        return None
