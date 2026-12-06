#!/usr/bin/env python3
"""munin: tek komut. Kullanici bunu bilmek zorunda degil; Claude skill'lerden cagirir.

Proje adi bulunulan klasorden gelir. Vault ~/.munin/config.json'dan.
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))
from common import (load_config, munin_home, project_for_path, slugify, user_name,  # noqa: E402
                    vault_default)

HELP = """munin <komut>   (bulunduğun klasörün adı proje sayılır)
  ara [ders|karar|kural|tercih|bug|gorev|acik|not|profil] <terim>   arşivde ara
  ders "ne yanlış gitti" "uyulacak kural" [--tags t] [--project p]    ders kaydet
  kaydet --kind karar|bug|gorev|acik|olgu|tercih|profil --add "tek cümle" [--prio p1] [--tags t]
  durum ID todo|doing|blocked|done|wontfix                          pano maddesi durumu
  gorev-kaydet --istek "..." --yapilan "..." [--karar ..] [--acik ..]  bu oturumdaki işi kaydet
  pano | ozet | konular | ne-yaptim [bugun|dun|hafta|ay|YYYY-MM-DD]   oku
  gorevler | hatirlat | kaz ... | unut ...
  kuyruk list|show SID [--part N]|done SID --records N|skip SID     bekleyen oturumlar
  gecmis --onizle [--days 30] | gecmis --days 30 | gecmis --tum      geçmiş sohbetleri kuyruğa al
  surum | guncelle [--sadece-kayit] | geri-al | yenilikler [--tum]    sürüm, kendini güncelleme
  bakim | doktor | ayarlar [goster|degistir anahtar=deger] | paket oner|reddet AD | proje
  soru | cevap ANAHTAR "metin" | sorma | oneriler | oneri-cevap ID evet|hayir | ogrenilenler
  hooklarim | hook ekle|kaldir SABLON | skilllerim | skill yeni|sil|kullan ..."""


def vault() -> Path:
    v = vault_default()
    if not v.is_dir():
        print(f"munin: vault yok: {v} (kurulum tamam mı? `munin doktor`)")
        sys.exit(1)
    return v


def run(script: str, *args) -> int:
    return subprocess.call([sys.executable, str(ENGINE / script), *map(str, args)])


def _project() -> str:
    return project_for_path(vault_default(), os.getcwd()) or "genel"


def _opt(rest, name, default=""):
    if name in rest:
        i = rest.index(name)
        val = rest[i + 1] if i + 1 < len(rest) else default
        del rest[i:i + 2]
        return val
    return default


# --- ayarlar ---------------------------------------------------------------------------------------
EDITABLE = {"name", "level", "roles", "work", "tone", "language", "hourly", "history", "issue_key_regex",
            "auto_update", "auto_check"}
BOOLS = {"hourly", "auto_update", "auto_check"}
TRUE = ("1", "evet", "acik", "açık", "true", "on")
LEVELS = {"A": "yeni başlıyor", "B": "ara sıra kullanıyor", "C": "her gün, teknik"}


def config_path() -> Path:
    return munin_home() / "config.json"


def save_config(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def cmd_ayarlar(rest) -> int:
    cfg = load_config()
    sub = rest[0] if rest else "goster"
    if sub in ("goster", "göster"):
        prof = cfg.get("profile") or {}
        print(f"Ad: {cfg.get('name', '-')}")
        print(f"Seviye: {prof.get('level', '-')} ({LEVELS.get(prof.get('level', ''), '-')})")
        print(f"Rol: {', '.join(prof.get('roles') or []) or '-'} · İş: {prof.get('work') or '-'}")
        print(f"Ton: {prof.get('tone') or 'varsayılan'} · Dil: {prof.get('language') or 'tr'}")
        print(f"Vault: {cfg.get('vault', '-')}")
        print(f"Paketler: {', '.join(cfg.get('packs') or []) or 'yok'}"
              f" · reddedilen: {', '.join(cfg.get('declined_packs') or []) or 'yok'}")
        print(f"Saatlik iş: {'açık' if cfg.get('hourly') else 'kapalı'} · Geçmiş: {cfg.get('history', '-')}")
        print(f"Sürüm: {cfg.get('version', '-')} · otomatik kontrol: "
              f"{'kapalı' if cfg.get('auto_check', True) is False else 'açık'} · otomatik güncelleme: "
              f"{'kapalı' if cfg.get('auto_update', True) is False else 'açık'}")
        return 0
    if sub in ("degistir", "değiştir"):
        changed = []
        for kv in rest[1:]:
            if "=" not in kv:
                continue
            k, v = kv.split("=", 1)
            k = k.strip()
            if k not in EDITABLE:
                print(f"değiştirilemez: {k} (izinli: {', '.join(sorted(EDITABLE))})")
                continue
            if k in ("level", "roles", "work", "tone", "language"):
                prof = cfg.setdefault("profile", {})
                prof[k] = [x.strip() for x in v.split(",") if x.strip()] if k == "roles" else v.strip()
                if k == "level" and prof[k].upper() in LEVELS:
                    prof[k] = prof[k].upper()
            elif k in BOOLS:
                cfg[k] = v.strip().lower() in TRUE
            else:
                cfg[k] = v.strip()
            changed.append(k)
        if changed:
            save_config(cfg)
            print("güncellendi: " + ", ".join(changed))
            if "hourly" in changed:
                print("Saatlik işi açmak/kapatmak için: munin_cli.py saatlik kur|kaldir")
            if set(changed) & {"name", "level", "roles", "work", "tone"}:
                print("CLAUDE.md'deki kısa profil satırını yenilemek için kurucuyu tekrar çalıştır: "
                      "install.py --apply --from-config")
        return 0
    print("munin ayarlar [goster | degistir anahtar=deger ...]")
    return 1


def cmd_paket(rest) -> int:
    cfg = load_config()
    sub, name = (rest + ["", ""])[:2]
    if sub in ("oner", "öner") and name:
        cfg.setdefault("suggested_packs", [])
        if name not in cfg["suggested_packs"]:
            cfg["suggested_packs"].append(name)
        cfg.pop("pending_suggestion", None)
        save_config(cfg)
        print(f"'{name}' önerildi olarak işaretlendi. Kurmak için: install.py --apply --from-config "
              f"--add-pack {name}")
        return 0
    if sub == "reddet" and name:
        cfg.setdefault("declined_packs", [])
        if name not in cfg["declined_packs"]:
            cfg["declined_packs"].append(name)
        if cfg.get("pending_suggestion") == name:
            cfg.pop("pending_suggestion")
        save_config(cfg)
        print(f"'{name}' bir daha önerilmeyecek.")
        return 0
    print("munin paket oner|reddet AD")
    return 1


# --- doktor ----------------------------------------------------------------------------------------
def _row(ok, name, detail, fix=""):
    mark = {True: "✓", False: "✗", None: "!"}[ok]
    print(f"{mark} {name:<22} {detail}" + (f"\n    → {fix}" if fix and ok is not True else ""))
    return ok


def _hooks_from_settings():
    p = Path.home() / ".claude" / "settings.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    out = []
    for ev, arr in (d.get("hooks") or {}).items():
        for m in arr or []:
            for h in m.get("hooks") or []:
                blob = json.dumps(h)
                if "munin" in blob.lower() and str(munin_home().as_posix()).lower() in blob.replace(
                        "\\\\", "/").lower():
                    out.append((ev, h))
    return out


SAMPLE = {"SessionStart": {"hook_event_name": "SessionStart", "session_id": "doktor-test",
                           "source": "startup"},
          "UserPromptSubmit": {"hook_event_name": "UserPromptSubmit", "session_id": "doktor-test",
                               "prompt": "test"},
          "SessionEnd": {"hook_event_name": "SessionEnd", "session_id": "doktor-test", "reason": "other"},
          "PreToolUse": {"hook_event_name": "PreToolUse", "session_id": "doktor-test",
                         "tool_name": "Bash", "tool_input": {"command": "echo test"}}}


def check_interpreter(exe: str):
    """(ok, detay). EPERM / izin reddi = Smart App Control / Code Integrity engeli."""
    try:
        r = subprocess.run([exe, "-c", "import sys;print(sys.version_info[:2])"], capture_output=True,
                           text=True, timeout=20)
    except PermissionError as e:
        return False, f"izin reddedildi ({e}). Windows Akıllı Uygulama Denetimi / şirket güvenliği bu " \
                      f"Python'u engelliyor olabilir."
    except OSError as e:
        return False, f"çalıştırılamadı: {e}"
    except subprocess.TimeoutExpired:
        return False, "20 sn'de cevap vermedi"
    if r.returncode != 0:
        return False, (r.stderr or "").strip()[:200]
    return True, r.stdout.strip()


def cmd_doktor(rest) -> int:
    quick = "--hizli" in rest
    run_hooks = not quick or "--hooklar" in rest     # --hizli --hooklar: guncelleme sonrasi dogrulama
    cfg = load_config()
    bad = 0
    print("Munin doktor")
    v = sys.version_info
    bad += not _row(v >= (3, 10), "python", f"{sys.executable} {v.major}.{v.minor}",
                    "Python 3.10+ gerekli; KURULUM.md 'Python kurulumu' bölümü")
    ok, det = check_interpreter(sys.executable)
    bad += not _row(ok, "python çalışıyor mu", det,
                    "Engel varsa: KURULUM.md 'İzin reddedildi' bölümü (farklı Python yolu ya da BT'den izin)")
    bad += not _row(bool(cfg), "ayar dosyası", str(config_path()) if cfg else "yok",
                    "Kurulumu çalıştır: install.py --apply --answers answers.json")
    if cfg:
        _row(True, "sürüm", f"{cfg.get('version', '-')} · otomatik güncelleme "
             f"{'kapalı' if cfg.get('auto_update', True) is False or cfg.get('auto_check', True) is False else 'açık'}")
    vlt = vault_default()
    vok = vlt.is_dir() and vlt.is_absolute()
    bad += not _row(vok, "vault", str(vlt), "Vault klasörü yok; kurulumu tekrar çalıştır")
    errs = []
    for f in sorted(ENGINE.glob("*.py")):
        try:   # bellekte derle: dosya yazmaz (macOS/Linux'ta cfile=/dev/null hata veriyordu)
            compile(f.read_text(encoding="utf-8"), str(f), "exec")
        except (SyntaxError, ValueError, OSError) as e:
            errs.append(f"{f.name}: {e}")
    bad += not _row(not errs, "motor dosyaları", f"{len(list(ENGINE.glob('*.py')))} dosya derlendi"
                    if not errs else "; ".join(errs)[:200], "install.py --apply ile motoru yenile")
    r = subprocess.run([sys.executable, str(ENGINE / "common.py")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    bad += not _row(r.returncode == 0, "gizlilik süzgeci", (r.stdout or r.stderr).strip()[-80:])
    hooks = _hooks_from_settings()
    if hooks is None:
        bad += not _row(False, "hook'lar", "~/.claude/settings.json okunamadı", "install.py --apply")
    else:
        events = sorted({ev for ev, _h in hooks})
        need = {"SessionStart", "UserPromptSubmit", "SessionEnd"}
        bad += not _row(need <= set(events), "hook'lar", ", ".join(events) or "yok",
                        "install.py --apply ile hook'ları yeniden yaz")
        shell_form = [h for _ev, h in hooks if "args" not in h]
        if shell_form:
            bad += not _row(False, "hook biçimi", f"{len(shell_form)} hook kabuk biçiminde",
                            "install.py --apply (exec biçimi; Git Bash'e bağımlı değil)")
        if run_hooks:
            for ev, h in hooks:
                cmd = [h.get("command", "")] + list(h.get("args") or [])
                missing = [c for c in cmd[:2] if c and not Path(c).exists()]
                if missing:
                    bad += not _row(False, f"hook {ev}", f"yol yok: {missing[0]}", "install.py --apply")
                    continue
                env = dict(os.environ)
                env.pop("MUNIN_CHILD", None)
                t0 = time.time()
                try:
                    p = subprocess.run(cmd, input=json.dumps(SAMPLE.get(ev, {"hook_event_name": ev})),
                                       capture_output=True, text=True, encoding="utf-8", timeout=15, env=env)
                    dt = time.time() - t0
                    ok = p.returncode == 0 and dt < 3
                    bad += not _row(ok, f"hook {ev}", f"çıkış {p.returncode}, {dt:.2f} sn",
                                    "Yavaş/hatali; data/state/munin.log'a bak")
                except PermissionError:
                    bad += not _row(False, f"hook {ev}", "izin reddedildi (Python engelli olabilir)",
                                    "KURULUM.md 'İzin reddedildi' bölümü")
                except subprocess.TimeoutExpired:
                    bad += not _row(False, f"hook {ev}", "15 sn zaman aşımı", "munin.log'a bak")
    cm = Path.home() / ".claude" / "CLAUDE.md"
    has_block = cm.is_file() and "<!-- munin:start -->" in cm.read_text(encoding="utf-8", errors="replace")
    bad += not _row(has_block, "CLAUDE.md bloğu", "var" if has_block else "yok", "install.py --apply")
    if vok:
        try:
            from common import load_ledger, resolve
            recs = load_ledger(vlt)
            active, _, _, _ = resolve(recs)
            import munin_queue
            _m, pend = munin_queue.pending_count(vlt)
            lessons = len([x for x in active if x.get("kind") == "lesson"])
            _row(True, "defter", f"{len(recs)} satır, {len(active)} aktif, {lessons} ders, {pend} bekleyen oturum")
            import maintain
            if not quick:
                res = maintain.run(vlt, update_check=False)
                conf = res["dersler"]["celiski"]
                _row(True if not conf else None, "bakım", f"yapıldı; {res['dersler']['tekillesen']} ders "
                     f"tekilleşti, {conf} çelişki adayı", "memory/reviews/ders-celiskileri.md dosyasına bak")
        except Exception as e:  # doktor patlamasin
            bad += not _row(False, "defter", f"okunamadı: {e!r}"[:200])
    claude = shutil.which("claude")
    _row(True if claude else None, "claude komutu", claude or "PATH'te yok",
         "Yalnız saatlik iş için gerekli; Claude Code masaüstü kullanıyorsan sorun değil")
    if cfg.get("hourly"):
        from common import paid_env_present
        paid = paid_env_present()
        bad += not _row(not paid, "saatlik iş kimliği", "yalnız abonelik" if not paid else
                        f"{', '.join(paid)} tanımlı: saatlik iş model çağırmayacak",
                        "Bu değişkenleri kaldır ya da saatlik işi kapat (ücretli API kullanılmasın)")
        import scheduler
        st = scheduler.status()
        bad += not _row(st.startswith("kurulu"), "saatlik iş", st, "munin_cli.py saatlik kur")
    if "fabric" in (cfg.get("packs") or []):
        fd = munin_home() / "packs" / "fabric" / "fabric_doctor.py"
        if fd.is_file() and not quick:
            print("— fabric bağlantı kontrolü:")
            subprocess.call([sys.executable, str(fd), "--hizli"])
    if vok:
        try:
            import munin_profile
            print("Bu hafta öğrenilenler:")
            for ln in munin_profile.learned_this_week(vlt):
                print(f"  {ln}")
        except Exception as e:
            print(f"  (okunamadı: {e!r})")
    print("Sonuç: " + ("sorun yok ✓" if not bad else f"{bad} sorun var ✗"))
    return 1 if bad else 0


# --- ana -------------------------------------------------------------------------------------------
def main() -> int:
    argv = sys.argv[1:]
    cmd = slugify(argv[0]) if argv else "yardim"
    rest = argv[1:]
    if cmd in ("doktor", "doctor"):
        return cmd_doktor(rest)
    if cmd == "ayarlar":
        return cmd_ayarlar(rest)
    if cmd == "paket":
        return cmd_paket(rest)
    if cmd == "saatlik":
        return run("scheduler.py", *(rest or ["durum"]))
    if cmd == "fabric":
        fd = munin_home() / "packs" / "fabric" / "fabric_doctor.py"
        if not fd.is_file():
            print("fabric paketi kurulu değil (munin ayarlar: paket oner fabric)")
            return 1
        return subprocess.call([sys.executable, str(fd), *rest])
    if cmd in ("hook", "hooklarim"):
        return run("personal_hooks.py", *(rest or ["liste"]))
    if cmd in ("skill", "skilllerim"):
        return run("munin_profile.py", "skill", *(rest or ["liste"]))
    if cmd == "hakkimda":                       # hakkimda tamam|hayir|sonra -> config.about_import
        val = {"tamam": "done", "hayir": "no", "sonra": "later"}.get((rest or [""])[0])
        if not val:
            print("munin hakkimda tamam|hayir|sonra")
            return 1
        from common import load_config, munin_home
        cfg = load_config()
        cfg["about_import"] = val
        p = munin_home() / "config.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"hakkımda aktarımı: {val}")
        return 0
    if cmd in ("surum", "versiyon", "version"):
        import updater
        return updater.cmd_surum()
    if cmd in ("yenilikler", "neler-yeni"):
        import updater
        return updater.cmd_yenilikler("--tum" in rest)
    if cmd in ("geri-al", "geri"):
        import updater
        r = updater.rollback()
        updater.print_result(r)
        return 0 if r["ok"] else 1
    if cmd == "guncelle" and "--sadece-kayit" not in rest:
        import updater
        r = updater.update(auto=False)       # once kod (son surum), sonra kayit tazeleme
        updater.print_result(r)
        print("— kayıtlar tazeleniyor…")
        # Motor yeni surumle degismis olabilir: kayit tazelemeyi yeni munin_cli ayri surecte yapsin
        rc = subprocess.call([sys.executable, str(ENGINE / "munin_cli.py"), "guncelle", "--sadece-kayit"])
        return rc or (0 if r["ok"] or r["status"] == "ag" else 1)
    if cmd in ("cevap", "sorma", "oneriler", "oneri-cevap", "ogrenilenler", "soru"):
        return run("munin_profile.py", cmd, *rest)
    V = str(vault())
    proj = _project()
    if cmd == "ara":
        kinds = ("ders", "karar", "kural", "tercih", "bug", "gorev", "acik", "not", "profil")
        kind = ""
        if rest and slugify(rest[0]) in kinds:
            kind, rest = slugify(rest[0]), rest[1:]
        args = ["--vault", V, "--query", " ".join(rest), "--k", "10"]
        return run("retrieve.py", *args, *(["--kind", kind] if kind else []))
    if cmd == "ders":
        tags = _opt(rest, "--tags")
        project = _opt(rest, "--project", proj)
        if len(rest) < 2:
            print('munin ders "ne yanlış gitti" "uyulacak kural" [--tags t]')
            return 1
        text = f"{rest[0].strip().rstrip('.')}. Kural: {rest[1].strip()}"
        return run("board.py", "--vault", V, "--kind", "lesson", "--project", project,
                   "--tags", tags, "--add", text)
    if cmd == "kaydet":
        if "--project" not in rest:
            rest += ["--project", proj]
        return run("board.py", "--vault", V, *rest)
    if cmd == "durum":
        if len(rest) < 2:
            print("munin durum ID todo|doing|blocked|done|wontfix")
            return 1
        return run("board.py", "--vault", V, "--set", rest[0], rest[1])
    if cmd in ("gorev-kaydet", "gorev-yaz"):
        return run("tasks.py", "--vault", V, "add", *rest)
    if cmd == "gorevler":
        return run("tasks.py", "--vault", V, "list", *rest)
    if cmd == "hatirlat":
        return run("tasks.py", "--vault", V, "reminders", *rest)
    if cmd == "pano":
        f = Path(V) / "memory/boards" / f"{(rest[0] if rest else proj)}.md"
        print(f.read_text(encoding="utf-8") if f.is_file() else f"{proj}: henüz pano yok")
        return 0
    if cmd == "ozet":
        return run("munin_queue.py", "--vault", V, "ozet", "--project", rest[0] if rest else proj)
    if cmd == "konular":
        f = Path(V) / "memory/topics" / f"{(rest[0] if rest else proj)}.md"
        print("\n".join(f.read_text(encoding="utf-8").splitlines()[:80]) if f.is_file()
              else f"{proj}: henüz konu yok")
        return 0
    if cmd in ("ne-yaptim", "neyaptim"):
        rng = rest[0] if rest and not rest[0].startswith("-") else "hafta"
        tum = "--tum" in rest
        return run("report.py", "--vault", V, "--range", rng, *([] if tum else ["--project", proj]))
    if cmd == "kaz":
        return run("dig.py", "--vault", V, *rest)
    if cmd == "unut":
        return run("forget.py", "--vault", V, *rest)
    if cmd == "kuyruk":
        return run("munin_queue.py", "--vault", V, *(rest or ["list"]))
    if cmd == "gecmis":
        args = ["--vault", V, "backfill"]
        days = _opt(rest, "--days")
        if days:
            args += ["--days", days]
        if "--onizle" in rest:
            args.append("--dry-run")
        rc = run("munin_queue.py", *args)
        if "--onizle" not in rest and rc == 0:
            cfg = load_config()
            cfg["history"] = "all" if "--tum" in rest else (f"{days}" if days else cfg.get("history", ""))
            try:
                q = json.loads((Path(V) / "data/state/queue.json").read_text(encoding="utf-8"))
                cfg["history_projects"] = sorted({x.get("project") for x in q.values() if x.get("project")})
            except (OSError, ValueError):
                pass
            save_config(cfg)
        return rc
    if cmd == "guncelle":                     # --sadece-kayit: oturumlari aktar + bakim (model yok)
        rc = run("tasks.py", "--vault", V, "guncelle", "--no-model")
        return rc or run("maintain.py", "--vault", V, "--no-update-check")
    if cmd == "bakim":
        return run("maintain.py", "--vault", V, *rest)
    if cmd == "proje":
        print(proj)
        return 0
    print(HELP)
    return 0


if __name__ == "__main__":
    sys.exit(main())
