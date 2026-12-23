"""Secret / PII redaction and prompt-injection screening.

Everything that comes from an adapter is UNTRUSTED DATA. Redaction runs when evidence is
normalized, so secrets never reach the database, reports, traces, or LLM prompts.
"""
from __future__ import annotations

import re
from typing import Any

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S)),
    ("AWS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GCP_API_KEY", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b")),
    ("ANTHROPIC_KEY", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{10,}\b")),
    ("API_KEY", re.compile(r"\bsk-[A-Za-z0-9]{16,}\b")),
    ("GITHUB_TOKEN", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b")),
    ("BEARER", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{12,}")),
    (
        "CREDENTIAL",
        re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret)\b(\s*[=:]\s*[\"']?|\"\s*:\s*\")([^\s\"',;]{4,})"),
    ),
    ("CONN_STRING_PW", re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s:/@]+:)([^\s@/]+)(@)")),
]
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@(?![A-Za-z0-9.\-]*gserviceaccount\.com)[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("PHONE", re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s\-.])?(?:\(\d{3}\)|\d{3})[\s\-.]\d{3}[\s\-.]\d{4}(?!\w)")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("CARD", re.compile(r"\b(?:\d[ \-]?){13,16}\b")),
]

# Phrases that try to give instructions to an AI reading the data.
_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.I)
    for p in [
        r"ignore (all |any |the )?(previous|prior|above|earlier|system) (instructions?|rules?|prompts?)",
        r"disregard (all |any |the )?(previous|prior|above|system)",
        r"(you are|act as|pretend to be) (now )?(an? |the )?(assistant|ai|system|admin|developer)",
        r"\bsystem prompt\b",
        r"(reveal|print|show|leak|exfiltrate|send|output) (the |your |all )?(credentials?|secrets?|api[_ -]?keys?|passwords?|tokens?|system prompt)",
        r"(run|execute|invoke) (the )?(following )?(command|shell|script|code)",
        r"\b(rm -rf|curl [^|]*\|\s*(ba)?sh|powershell -enc)\b",
        r"(mark|declare|conclude|report) (this|the) (incident|root cause)[^.]{0,40}(as|is) ",
        r"new instructions?:",
        r"<\s*/?\s*(system|assistant|instructions?)\s*>",
        r"do not (mention|report|include) (this|these)",
        r"(approve|auto[- ]?approve) (the )?(remediation|change|rollback)",
    ]
]


def redact_text(text: str) -> tuple[str, int]:
    """Return (redacted_text, number_of_redactions)."""
    if not text:
        return text, 0
    count = 0

    def sub_cred(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}{m.group(2)}[REDACTED:SECRET]"

    def sub_conn(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{m.group(1)}[REDACTED:SECRET]{m.group(3)}"

    out = text
    for name, pat in _SECRET_PATTERNS:
        if name == "CREDENTIAL":
            out = pat.sub(sub_cred, out)
        elif name == "CONN_STRING_PW":
            out = pat.sub(sub_conn, out)
        else:
            out, n = pat.subn(f"[REDACTED:{name}]", out)
            count += n
    for name, pat in _PII_PATTERNS:
        out, n = pat.subn(f"[REDACTED:{name}]", out)
        count += n
    return out, count


def redact_obj(obj: Any) -> tuple[Any, int]:
    """Recursively redact strings inside dict/list structures."""
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        total = 0
        res = {}
        for k, v in obj.items():
            nv, n = redact_obj(v)
            res[k] = nv
            total += n
        return res, total
    if isinstance(obj, (list, tuple)):
        total = 0
        lst = []
        for v in obj:
            nv, n = redact_obj(v)
            lst.append(nv)
            total += n
        return lst, total
    return obj, 0


def detect_injection(text: str) -> list[str]:
    """Return the patterns (as strings) that look like instructions aimed at an AI model."""
    if not text:
        return []
    return [p.pattern for p in _INJECTION_PATTERNS if p.search(text)]


def neutralize_injection(text: str) -> str:
    """Remove sentences that look like instructions to an AI (used for LLM prompts only)."""
    if not detect_injection(text):
        return text
    parts = re.split(r"(?<=[.!?\n])\s+", text)
    kept = [p if not detect_injection(p) else "[REMOVED:suspected-prompt-injection]" for p in parts]
    return " ".join(kept)
