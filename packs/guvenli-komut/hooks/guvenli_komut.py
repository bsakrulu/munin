#!/usr/bin/env python3
"""guvenli-komut: yikici komutlardan once onay ister (PreToolUse, exec form). MODEL YOK.

Saf regex; hizli. Girdi bozuksa ya da beklenmeyen hata olursa SESSIZCE izin verir (fail-open):
bu bir emniyet kemeri, kilit degil. Karar: permissionDecision "ask" + Turkce sebep.

Ek desenler: ~/.munin/config.json -> "guvenli_komut_ek": ["regex", ...]
"""

import json
import os
import re
import sys
import threading
from pathlib import Path

READ_TIMEOUT = 3.0     # sn: stdin hic kapanmasa da bu surede karar ver (izin akisina karis/karisma)

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

PROD = r"(?:prod|prd|production|canli)"
RULES = [
    (re.compile(r"\bkubectl\b[^\n|;&]*\bdelete\b", re.I), "kubectl delete: kaynak silinecek"),
    (re.compile(rf"\bkubectl\b[^\n|;&]*\b(?:apply|replace|scale|rollout\s+restart|patch)\b[^\n|;&]*{PROD}", re.I),
     "kubectl ile prod ortamina degisiklik"),
    (re.compile(rf"\bkubectl\b[^\n|;&]*(?:--context|--namespace|-n)[=\s]+\S*{PROD}\S*[^\n|;&]*\b(?:apply|replace|scale|patch)\b", re.I),
     "kubectl ile prod ortamina degisiklik"),
    (re.compile(r"\bhelm\s+(?:uninstall|delete|rollback)\b", re.I), "helm uninstall/rollback"),
    (re.compile(r"\bterraform\s+(?:apply|destroy)\b", re.I), "terraform apply/destroy: altyapi degisecek"),
    (re.compile(r"\b(?:drop\s+(?:table|database|schema|view)|truncate\s+table)\b", re.I), "SQL DROP/TRUNCATE"),
    (re.compile(r"\bdelete\s+from\s+\w+(?![^\n;]*\bwhere\b)", re.I), "WHERE'siz DELETE"),
    (re.compile(r"\bgit\s+push\b[^\n|;&]*(?:\s--force(?:-with-lease)?\b|\s-f\b|\s\+\S+)", re.I), "git push --force"),
    (re.compile(r"\bgit\s+push\b[^\n|;&]*\s(?:origin\s+)?(?:HEAD:)?(?:main|master)\b", re.I),
     "main/master dalina dogrudan push"),
    (re.compile(r"\baz\b[^\n|;&]*\s(?:delete|purge)\b", re.I), "az ... delete: Azure kaynagi silinecek"),
    (re.compile(r"\bgit\s+reset\s+--hard\b|\bgit\s+clean\s+-[a-z]*f", re.I), "git reset --hard / clean -f"),
    (re.compile(r"\brm\s+-[a-z]*r[a-z]*f?\s+(?:/|~|\$HOME|\*)(?:\s|$)|\bRemove-Item\b[^\n]*-Recurse[^\n]*(?:[A-Z]:\\\s*$|~)", re.I),
     "kok/ev klasorunu toplu silme"),
]


def extra_rules():
    try:
        cfg = json.loads((Path.home() / ".munin" / "config.json").read_text(encoding="utf-8"))
        return [(re.compile(x, re.I), "kisisel kural") for x in cfg.get("guvenli_komut_ek") or []]
    except (OSError, ValueError, re.error, TypeError):
        return []


def check(command: str, rules=None):
    """-> sebep (str) ya da None."""
    for rx, why in (rules if rules is not None else RULES + extra_rules()):
        if rx.search(command or ""):
            return why
    return None


# Hedef dal yazilmamis push: `git push`, `git push origin`, `git push -u origin` (bayraklar + en cok uzak ad).
BARE_PUSH = re.compile(r"(?:^|[;&|]\s*)git\s+push(?:\s+-(?:u|v|q|-set-upstream|-verbose|-quiet))*"
                       r"(?:\s+[A-Za-z0-9_.-]+)?\s*(?:$|[;&|])", re.I | re.M)


def current_branch(cwd: str):
    """Mevcut dal adi; git yoksa, repo degilse, detached HEAD'de ya da 1 sn'de cevap yoksa None."""
    import subprocess
    try:
        r = subprocess.run(["git", "symbolic-ref", "--short", "-q", "HEAD"], cwd=cwd, capture_output=True,
                           text=True, timeout=1, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    name = (r.stdout or "").strip()
    return name if r.returncode == 0 and name else None


def decide(payload: dict):
    """PreToolUse payload -> hook ciktisi (dict) ya da None (izin akisina karisma)."""
    if not isinstance(payload, dict):
        return None
    if payload.get("tool_name") not in ("Bash", "PowerShell"):
        return None
    cmd = (payload.get("tool_input") or {}).get("command")
    if not isinstance(cmd, str):
        return None
    why = check(cmd)
    if not why and BARE_PUSH.search(cmd):
        # Hedef dal komutta yok: mevcut dali oku (1 sn sinir). Okunamazsa karisma (fail-open).
        branch = current_branch(payload.get("cwd") or os.getcwd())
        if branch in ("main", "master"):
            why = f"duz `git push` mevcut dal {branch} uzerinde: dogrudan {branch}'e push"
    if not why:
        return None
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "ask",
        "permissionDecisionReason": f"guvenli-komut: {why}. Emin misin? (yanlis alarmsa onayla)"}}


def read_payload(timeout: float = READ_TIMEOUT) -> dict:
    """Motorun hook_input deseni: tam bir JSON nesnesi gelince EOF'u bekleme; ek olarak zaman siniri.
    Okuma ayri is parcaciginda; sure dolarsa {} (fail-open)."""
    box = {"obj": {}}

    def reader():
        buf = b""
        while True:
            try:
                chunk = os.read(0, 65536)
            except OSError:
                return
            if not chunk:
                break
            buf += chunk
            try:
                text = buf.decode("utf-8")
                obj, end = json.JSONDecoder().raw_decode(text.lstrip())
            except ValueError:
                continue
            if isinstance(obj, dict):
                box["obj"] = obj
                return
        try:
            obj = json.loads(buf.decode("utf-8", errors="replace") or "{}")
            box["obj"] = obj if isinstance(obj, dict) else {}
        except ValueError:
            pass
    t = threading.Thread(target=reader, daemon=True)
    t.start()
    t.join(timeout)
    return box["obj"]


def main() -> int:
    try:
        out = decide(read_payload())
        if out:
            print(json.dumps(out, ensure_ascii=False))
    except Exception:
        pass   # fail-open
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    rc = main()
    os._exit(rc)       # okuyucu is parcacigi stdin'de takiliysa bekleme
