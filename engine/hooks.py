#!/usr/bin/env python3
"""munin hooks: Claude Code hook girisleri (exec form; kabuk yok). MODEL CAGRISI YOK.

  hooks.py session-start   tek kisa satir: kim, proje, acik is / ders / bekleyen oturum sayisi.
                           Gunde bir kez bakimi arka planda baslatir (surum kontrolu orada; hook beklemez).
  hooks.py prompt          UserPromptSubmit: yalniz yakalama (gorev gunlugu). Cikti yok.
  hooks.py session-end     SessionEnd: biten oturumu gelen kutusuna tek satir. Cikti yok.

Ilke (cekme, itme degil): hook'lar yakalar ve en fazla bir satir ekler. Kurallar, dersler,
kararlar oturumda `munin ara ...` ile istenince okunur. Hata asla oturumu bozmaz (cikis 0).
"""

import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):      # Windows'ta hook ciktisi utf-8 olsun ("g�rev" bulgusu)
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

if len(sys.argv) > 2 and sys.argv[1] == "--home":   # kurulum mutlak MUNIN_HOME'u verir
    os.environ["MUNIN_HOME"] = sys.argv[2]
    del sys.argv[1:3]

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))

LINE_CAP = 900          # SessionStart satiri: kisa tut (her oturuma giren metin)


def _counts(vault: Path, project: str) -> dict:
    from common import BOARD_KINDS, DONE_STATUSES, board_state, load_ledger, resolve
    recs = load_ledger(vault)
    active, _, _, _ = resolve(recs)
    states = board_state(recs)
    mine = [r for r in active if r.get("project") == project]
    open_items = [r for r in mine if r.get("kind") in BOARD_KINDS
                  and states.get(r["id"], ("todo", "p2"))[0] not in DONE_STATUSES]
    lessons = [r for r in active if r.get("kind") == "lesson"
               and (r.get("project") in (project, "genel") or not r.get("project"))]
    return {"open": len(open_items), "lessons": len(lessons),
            "p0": len([r for r in open_items if states.get(r["id"], ("todo", "p2"))[1] == "p0"])}


def _spawn_maintain(vault: Path) -> None:
    """Bakimi arka planda baslat; hook beklemez."""
    from common import state_set
    state_set(vault, "maintain_day", datetime.date.today().isoformat())
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
          "cwd": str(Path.home()), "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                               | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    else:
        kw["start_new_session"] = True
    env = dict(os.environ)
    env["MUNIN_CHILD"] = "1"
    subprocess.Popen([sys.executable, str(ENGINE / "maintain.py"), "--vault", str(vault)], env=env, **kw)


def _days_since(day) -> int:
    try:
        return (datetime.date.today() - datetime.date.fromisoformat(str(day)[:10])).days
    except (TypeError, ValueError):
        return 10 ** 6


def session_start(d: dict) -> str:
    from common import load_config, project_for_path, state_get, state_set, user_name, vault_default
    import munin_queue
    vault = vault_default()
    if not vault.is_dir():
        return ""
    project = project_for_path(vault, d.get("cwd") or os.getcwd(), "genel")
    c = _counts(vault, project)
    _mine, pending = munin_queue.pending_count(vault, project)
    parts = [f"{c['open']} açık iş" + (f" ({c['p0']} acil)" if c["p0"] else ""),
             f"{c['lessons']} ders", f"{pending} bekleyen oturum"]
    try:
        import tasks
        rem = tasks.start_info(vault, d)["reminders"]
        if rem:
            parts.append(f"{rem} hatırlatma")
    except Exception:
        pass
    line = f"[Munin] {user_name()} · proje={project} · " + ", ".join(parts) + "."
    cfg = load_config()
    today = datetime.date.today().isoformat()
    # En fazla BIR ek oge (gunde bir kez): kanitli oneri / tanisma sorusu > paket onerisi > gecmis.
    extra = ""
    try:                      # surum bildirimi (guncellendi / guncellenemedi / yeni surum) once gelir
        import updater
        extra = updater.session_hint(vault)
    except Exception:
        extra = ""
    try:
        import munin_profile
        extra = extra or munin_profile.session_hint(vault)
    except Exception:
        pass
    sug = cfg.get("pending_suggestion")
    if not extra and sug and state_get(vault, "suggest_shown") != today:
        state_set(vault, "suggest_shown", today)
        extra = (f" Öneri: '{sug}' paketi işine yarayabilir; uygun anda bir kez sor "
                 f"(evet: munin paket oner {sug}; hayır: munin paket reddet {sug}).")
    imported = set(cfg.get("history_projects") or [])
    if not extra and cfg.get("history") == "later" and project not in imported \
            and state_get(vault, "history_hint") != today:
        state_set(vault, "history_hint", today)
        extra = " Bu projenin geçmiş sohbetleri taranmadı; uygun anda 'geçmişi içe aktarayım mı?' diye sor."
    if not extra and cfg.get("about_import") in ("later", "now") and _days_since(state_get(vault, "about_hint")) >= 7:
        state_set(vault, "about_hint", today)       # haftada en fazla bir kez
        extra = (" Uygun anda bir kez sor: 'ChatGPT ya da claude.ai'nin senin hakkında bildiklerini Munin'e "
                 "aktaralım mı?' (evet: hakkimda-aktar skill'i; istemezse: munin hakkimda hayir).")
    line += extra + " Ayrıntı: munin ara ders|karar <konu>."
    try:
        import maintain
        if maintain.due(vault):
            _spawn_maintain(vault)
    except Exception:
        pass
    return line[:LINE_CAP]


def prompt(d: dict) -> None:
    from common import vault_default
    import tasks
    vault = vault_default()
    if vault.is_dir():
        tasks.capture_prompt(vault, d)


def session_end(d: dict) -> None:
    from common import vault_default
    import munin_queue
    vault = vault_default()
    if vault.is_dir():
        munin_queue.record_end(vault, d)
        # Son istek transcript'e UserPromptSubmit'ten SONRA yazilir: tek mesajlik oturumlar ve her
        # oturumun son istegi yalniz burada yakalanir (canli claude -p testi, 2026-12-05).
        # Artimli ve sinirli (capture_prompt kurallari); hata oturumu bozmaz.
        try:
            import tasks
            tasks.capture_prompt(vault, d)
        except Exception:
            pass


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if os.environ.get("MUNIN_CHILD"):
        return 0
    t0 = time.time()
    try:
        from common import hook_input
        d = hook_input()
        if cmd == "session-start":
            text = session_start(d)
            if text:
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                         "additionalContext": text}},
                                 ensure_ascii=False))
        elif cmd == "prompt":
            prompt(d)
        elif cmd == "session-end":
            session_end(d)
    except Exception as e:  # hook asla oturumu bozmasin
        try:
            from common import log, vault_default
            log(vault_default(), "hook", f"{cmd} hata: {e!r} ({round(time.time() - t0, 2)}s)")
        except Exception:
            pass
    finally:
        try:
            import mdb
            mdb.close_all()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
