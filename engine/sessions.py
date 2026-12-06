#!/usr/bin/env python3
"""munin sessions: Claude Code (ve varsa Codex) dokum okuyucusu. Model cagrisi yok."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import claude_conversation_entry, claude_queued_prompt, project_for_path  # noqa: E402

HOME = Path.home()
CLAUDE_SESSIONS = HOME / ".claude" / "projects"
CODEX_SESSIONS = HOME / ".codex" / "sessions"


# --- dokum okuyucular: iki CLI, iki format, tek arayuz ------------------------------------
def _texts_from(obj):
    if not isinstance(obj, dict):
        return []
    out = []
    queued = claude_queued_prompt(obj)
    if queued:                                     # Claude Code: tur ortasi mesaj
        return [("user", queued)]
    msg = obj.get("message")
    if isinstance(msg, dict) and claude_conversation_entry(obj):   # Claude Code
        role = msg.get("role")
        content = msg.get("content")
        text = content if isinstance(content, str) else "\n".join(
            c.get("text", "") for c in (content or []) if isinstance(c, dict))
        if role in ("user", "assistant") and (text or "").strip():
            out.append((role, text.strip()))
    pay = obj.get("payload")
    if isinstance(pay, dict):                      # Codex rollout
        ptype = pay.get("type", "")
        if ptype == "message":
            role = pay.get("role", "assistant")
            text = "\n".join(c.get("text", "") or c.get("input_text", "")
                             for c in (pay.get("content") or []) if isinstance(c, dict))
            if (text or "").strip():
                out.append(("user" if role == "user" else "assistant", text.strip()))
        elif ptype in ("user_message", "agent_message"):
            text = pay.get("message") or pay.get("text") or ""
            if text.strip():
                out.append(("user" if ptype == "user_message" else "assistant", text.strip()))
    if not out and obj.get("role") in ("user", "assistant"):
        c = obj.get("content")
        text = c if isinstance(c, str) else "\n".join(
            x.get("text", "") for x in (c or []) if isinstance(x, dict))
        if (text or "").strip():
            out.append((obj["role"], text.strip()))
    return out


def read_any(path: Path):
    turns, cwd = [], ""
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return turns, cwd
    with fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not cwd:
                for src in (obj, obj.get("payload") or {}):
                    if isinstance(src, dict) and isinstance(src.get("cwd"), str):
                        cwd = src["cwd"]
                        break
            for role, text in _texts_from(obj):
                if text.startswith("[Hafıza") or text.startswith("Caveat:"):
                    continue
                turns.append((role, text))
    return turns, cwd


def project_of(vault: Path, tag: str, path: Path, cwd: str) -> str:
    """Proje adi: vault'taki harita, yoksa calisma dizininin adi."""
    raw = cwd
    if not raw and tag == "claude":
        raw = "/" + path.parent.name.strip("-").replace("-", "/")
    name = project_for_path(vault, raw) if raw else ""
    if name:
        return name
    return "codex" if tag == "codex" else "genel"
