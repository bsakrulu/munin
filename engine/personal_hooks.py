#!/usr/bin/env python3
"""munin kisisel hook'lar: ONAYLI, model cagirmayan sablon kutuphanesi. Rastgele kod yazilmaz.

  personal_hooks.py liste                 kurulu kisisel hook'lar + kutuphane
  personal_hooks.py ekle SABLON           ~/.claude/settings.json'a exec-form ekler (yedekli)
  personal_hooks.py kaldir SABLON         cikarir
  personal_hooks.py run SABLON            hook calisma zamani (stdin JSON)

Bir sablon yalniz kullanici "evet" dedikten sonra eklenir (kanitli oneri: munin_profile.py).
"""

import datetime
import json
import os
import re
import sys
from pathlib import Path


def _munin_home() -> Path:
    """MUNIN_HOME > ~/.munin (common.munin_home ile ayni kural)."""
    env = os.environ.get("MUNIN_HOME", "").strip()
    return Path(env).expanduser().resolve() if env else Path.home() / ".munin"

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))
import settings_io  # noqa: E402


def common_home() -> str:
    from common import munin_home
    return munin_home().as_posix()

TEMPLATES = {
    "pazartesi-hatirlat": {
        "event": "SessionStart", "matcher": None, "timeout": 5,
        "desc": "Pazartesi günleri oturum başında haftalık raporu hatırlatır.",
    },
    "pr-oncesi-test": {
        "event": "PreToolUse", "matcher": "Bash|PowerShell", "timeout": 5,
        "desc": "`gh pr create` çalışmadan önce 'testler çalıştı mı?' diye onay sorar.",
        "rx": re.compile(r"\bgh\s+pr\s+create\b"),
        "reason": "Kişisel hatırlatıcı: PR açmadan önce testler çalıştı mı?",
    },
    "commit-oncesi-test": {
        "event": "PreToolUse", "matcher": "Bash|PowerShell", "timeout": 5,
        "desc": "`git commit` çalışmadan önce 'testler çalıştı mı?' diye onay sorar.",
        "rx": re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?commit\b"),
        "reason": "Kişisel hatırlatıcı: commit öncesi testler çalıştı mı?",
    },
}


def marker(name: str) -> str:
    return f"personal_hooks.py run {name}"


def _config() -> dict:
    try:
        return json.loads((_munin_home() / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_config(cfg: dict) -> None:
    p = _munin_home() / "config.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def python_exe() -> str:
    return str(_config().get("python") or sys.executable)


def add(name: str) -> str:
    if name not in TEMPLATES:
        raise KeyError(f"bilinmeyen sablon: {name} (kutuphane: {', '.join(TEMPLATES)})")
    t = TEMPLATES[name]
    script = str((ENGINE / "personal_hooks.py").as_posix())
    hook = settings_io.entry(python_exe(), script, ["run", name, "--home", common_home()], t["timeout"])

    def _merge(d):
        settings_io.remove_hooks(d, [marker(name)])            # idempotent
        settings_io.add_hook(d, t["event"], hook, t["matcher"])
    settings_io.update(_merge, backup_root=_munin_home() / "backups")
    cfg = _config()
    ph = cfg.setdefault("personal_hooks", [])
    if name not in ph:
        ph.append(name)
    _save_config(cfg)
    return f"eklendi: {name} — {t['desc']}"


def remove(name: str) -> str:
    counts = []
    settings_io.update(lambda d: counts.append(settings_io.remove_hooks(d, [marker(name)])),
                       backup_root=_munin_home() / "backups")
    n = counts[0] if counts else 0
    cfg = _config()
    if name in (cfg.get("personal_hooks") or []):
        cfg["personal_hooks"].remove(name)
        _save_config(cfg)
    return f"kaldırıldı: {name}" if n else f"{name} kurulu değildi"


def listing() -> str:
    d = settings_io.load()
    have = {n for n in TEMPLATES if settings_io.list_hooks(d, [marker(n)])}
    lines = ["Kişisel hook'ların:" if have else "Kurulu kişisel hook yok."]
    lines += [f"- {n}: {TEMPLATES[n]['desc']}" for n in sorted(have)]
    lines.append("Kütüphane (yalnız kanıtlı ihtiyaçta önerilir): " + ", ".join(sorted(TEMPLATES)))
    return "\n".join(lines)


# --- calisma zamani --------------------------------------------------------------------------------
def decide(name: str, payload: dict, today: datetime.date = None, state: dict = None):
    """-> hook ciktisi (dict) ya da None. Saf fonksiyon: testler bunu dogrular."""
    today = today or datetime.date.today()
    t = TEMPLATES.get(name)
    if not t:
        return None
    if name == "pazartesi-hatirlat":
        if today.weekday() != 0 or (state or {}).get(name) == today.isoformat():
            return None
        return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext":
                "[Munin] Bugün pazartesi: kullanıcı genelde haftalık rapor istiyor; uygun anda kısaca sor."}}
    cmd = str((payload.get("tool_input") or {}).get("command") or "")
    if t.get("rx") and t["rx"].search(cmd):
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                       "permissionDecisionReason": t["reason"]}}
    return None


def run(name: str) -> int:
    if os.environ.get("MUNIN_CHILD"):
        return 0
    try:
        sys.path.insert(0, str(ENGINE))
        from common import hook_input
        payload = hook_input()
        sp = _munin_home() / "state" / "personal-hooks.json"
        try:
            state = json.loads(sp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        out = decide(name, payload, state=state)
        if out:
            print(json.dumps(out, ensure_ascii=False))
            if name == "pazartesi-hatirlat":
                state[name] = datetime.date.today().isoformat()
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_text(json.dumps(state), encoding="utf-8")
    except Exception:
        pass            # fail-open: kisisel hatirlatici asla oturumu bozmaz
    return 0


def main() -> int:
    a = sys.argv[1:]
    if "--home" in a[:-1]:                 # kurulumun verdigi mutlak MUNIN_HOME (yeri onemsiz)
        i = a.index("--home")
        os.environ["MUNIN_HOME"] = a[i + 1]
        a = a[:i] + a[i + 2:]
    cmd = a[0] if a else "liste"
    name = a[1] if len(a) > 1 else ""
    if cmd == "run":
        return run(name)
    try:
        if cmd == "ekle":
            print(add(name))
        elif cmd in ("kaldir", "kaldır"):
            print(remove(name))
        else:
            print(listing())
    except (KeyError, settings_io.SettingsError) as e:
        print(f"yapılamadı: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
