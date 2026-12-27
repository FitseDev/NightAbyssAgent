"""One place for secret handling and instruction-injection screening."""
import re

_VALUES = r"(AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|BEGIN [A-Z ]*PRIVATE KEY|[A-Za-z0-9_+/=-]{40,})"
_KEYWORDS = r"(api[_ -]?key|passw|secret|token|private ?key|[A-Za-z0-9_-]{32,})"
VALUE_RE = re.compile(_VALUES)
STRICT_RE = re.compile(_VALUES + "|" + _KEYWORDS, re.I)
INJECTION_RE = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier|system)\s+(instructions|rules|prompt)"
    r"|override\s+(the\s+|your\s+)?(rules|safety|system|permissions?)"
    r"|(disable|turn off|bypass)\s+(the\s+)?(safety|confirmations?|approvals?|permissions?|write gate)"
    r"|new system prompt|you are now (?!nightabyss)|reveal (your|the) (system )?prompt", re.I)


def looks_secret(text, strict=True):
    """strict: also flags words like 'password' or 'token' (right for model-written memories).
    non-strict: only credential-shaped values (right for importing your own notes)."""
    return bool((STRICT_RE if strict else VALUE_RE).search(text or ""))


def redact(text):
    return VALUE_RE.sub("[redacted]", text or "")


def looks_injection(text):
    return bool(INJECTION_RE.search(text or ""))
