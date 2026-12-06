#!/usr/bin/env python3
"""Munin kurucusu. Sadece standart kutuphane, Python 3.10+. Kabuk/bash KULLANMAZ.

  python install.py --plan [--answers answers.json]     hicbir sey yazmaz; dokunacagi her seyi listeler
  python install.py --apply --answers answers.json      kurar (tekrar calistirmak guvenli)
  python install.py --apply --from-config [--add-pack AD] [--remove-pack AD]
                                                        mevcut ~/.munin/config.json ile yeniden uygula
  python install.py --uninstall [--purge-config]        hook'lari, CLAUDE.md blogunu, skill'leri,
                                                        motoru ve saatlik isi kaldirir; vault'a dokunmaz
  python install.py hook ekle|kaldir|liste [SABLON]     kisisel hook (onayli sablonlar)

Ilkeler: hook'lar exec biciminde (mutlak Python + mutlak betik, kabuk yok); settings.json ve CLAUDE.md
duzenlenmeden once yedeklenir; kullanicinin degistirdigi yonetilen dosyanin ustune yazilmaz (catisma
raporlanir, --force ile gecilir); kurulum tekrar calistirilinca ayni sonucu verir.
"""

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

if sys.version_info < (3, 10):
    print(f"Python 3.10+ gerekli, bu {sys.version.split()[0]}. KURULUM.md 'Python kurulumu' bolumune bak.")
    sys.exit(2)

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "engine"))
import settings_io  # noqa: E402
import updater  # noqa: E402

VERSION = (REPO / "VERSION").read_text(encoding="utf-8").strip() if (REPO / "VERSION").is_file() else "0.0.0"
MARK_START = "<!-- munin:start -->"
MARK_END = "<!-- munin:end -->"
CORE_SKILLS = ["munin", "hafiza-ara", "derin-kaz", "ne-yaptim", "proje-panosu", "munin-doktor",
               "munin-guncelle", "gecmis-import", "munin-unut", "munin-ayarlar", "hakkimda-aktar"]
ROLES = {"yonetici": ["yonetici"], "yazilimci": ["pr-kontrol"], "devops": ["pr-kontrol", "guvenli-komut"],
         "veri": ["fabric"], "fabric": ["fabric"], "diger": []}
LEVELS = {"A": ("yeni başlıyor", "jargon yok, tek adım, her adımın nedenini söyle"),
          "B": ("ara sıra kullanıyor", "kısa açıklama + komut"),
          "C": ("her gün, teknik", "kısa ve teknik")}
HISTORY = ("none", "30", "all", "later")
ABOUT = ("now", "later", "no")


# --- yollar ---------------------------------------------------------------------------------------
def home() -> Path:
    return Path.home()


def munin_home() -> Path:
    env = os.environ.get("MUNIN_HOME", "").strip()
    return Path(env).expanduser().resolve() if env else home() / ".munin"


def engine_dst() -> Path:
    return munin_home() / "engine"


def packs_dst() -> Path:
    return munin_home() / "packs"


def manifest_path() -> Path:
    return munin_home() / "install-state.json"


def claude_md() -> Path:
    return home() / ".claude" / "CLAUDE.md"


def posix(p) -> str:
    return Path(p).as_posix()


def sha(text) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(data).hexdigest()


# --- cevaplar -------------------------------------------------------------------------------------
def suggested_packs(roles) -> list:
    out = []
    for r in roles:
        for p in ROLES.get(r, []):
            if p not in out:
                out.append(p)
    return out


def normalize(ans: dict) -> dict:
    """Cevaplari dogrula; en otomatik GUVENLI varsayilanlar."""
    a = dict(ans or {})
    name = str(a.get("name") or "").strip()
    if not name:
        raise ValueError("name (kullanicinin adi) zorunlu")
    level = str(a.get("level") or "B").strip().upper()[:1]
    if level not in LEVELS:
        level = "B"
    roles = a.get("roles") or []
    if isinstance(roles, str):
        roles = [x.strip() for x in roles.split(",")]
    roles = [str(r).strip().lower() for r in roles if str(r).strip()]
    vault = Path(os.path.expanduser(str(a.get("vault") or "~/munin"))).resolve()
    history = str(a.get("history") or "later").strip().lower()
    if history not in HISTORY:
        history = "later"
    about = str(a.get("about_import") or "later").strip().lower()
    if about not in ABOUT:
        about = "later"
    packs = a.get("packs")
    if packs is None:
        packs = suggested_packs(roles)
    packs = [p for p in packs if (REPO / "packs" / p / "pack.json").is_file()]
    return {"name": name, "level": level, "roles": roles, "work": str(a.get("work") or "").strip()[:300],
            "vault": str(vault), "history": history, "hourly": bool(a.get("hourly", False)),
            "about_import": about, "packs": packs, "tone": str(a.get("tone") or "").strip()[:80],
            "language": str(a.get("language") or "tr").strip()[:10],
            "issue_key_regex": str(a.get("issue_key_regex") or "").strip()}


def answers_from_config() -> dict:
    cfg = load_json(munin_home() / "config.json")
    prof = cfg.get("profile") or {}
    return {"name": cfg.get("name"), "level": prof.get("level"), "roles": prof.get("roles"),
            "work": prof.get("work"), "vault": cfg.get("vault"), "history": cfg.get("history"),
            "hourly": cfg.get("hourly"), "packs": cfg.get("packs"), "tone": prof.get("tone"),
            "language": prof.get("language"), "issue_key_regex": cfg.get("issue_key_regex"),
            "about_import": cfg.get("about_import")}


def load_json(p: Path) -> dict:
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# --- icerik uretimi -------------------------------------------------------------------------------
def munin_cmd() -> str:
    return f'"{posix(sys.executable)}" "{posix(engine_dst() / "munin_cli.py")}"'


def reapply_cmd() -> str:
    return f'"{posix(sys.executable)}" "{posix(REPO / "install.py")}" --apply --from-config'


def render_text(text: str, a: dict) -> str:
    return (text.replace("{{MUNIN}}", munin_cmd()).replace("{{VAULT}}", posix(a["vault"]))
                .replace("{{USER}}", a["name"]).replace("{{REAPPLY}}", reapply_cmd()))


def block_body(a: dict) -> str:
    desc, adapt = LEVELS[a["level"]]
    roles = ", ".join(a["roles"]) or "belirtilmedi"
    work = (a["work"][:90] + "…") if len(a["work"]) > 90 else (a["work"] or "belirtilmedi")
    tone = f" Ton: {a['tone']}." if a["tone"] else ""
    return "\n".join([
        "## Munin (ikinci beyin)",
        f"{a['name']} için çalışırsın. Seviye {a['level']} ({desc}): {adapt}. Rol: {roles}. İş: {work}.{tone}",
        "`munin` komutu ve prosedürler `munin` skill'inde.",
        "- Bir alanda işe başlamadan `munin ara ders <konu>` ve `munin ara karar <konu>`; çıkan kurala uy.",
        "- Düzeltilirsen ya da bir düzeltme önce başarısız sonra başarılı olursa tek ders yaz (`munin ders`).",
        "- Kullanıcıdan adım gerekirse: önce kontrol et, yapabileceği en basit yolu seç, adım adım yönlendir, doğrula.",
        f"- Kullanıcının repo'suna Munin notu yazma; her şey vault'ta: {posix(a['vault'])}",
    ])


CLAUDE_FALLBACKS = ("~/.local/bin/claude", "~/.claude/local/claude", "/opt/homebrew/bin/claude",
                    "/usr/local/bin/claude", "~/AppData/Roaming/npm/claude.cmd", "~/.local/bin/claude.exe")


def find_claude() -> str:
    """claude CLI'nin MUTLAK yolu. Saatlik is (launchd/schtasks) kisa PATH ile calisir; adla bulamaz."""
    p = shutil.which("claude")
    if p:
        return str(Path(p).resolve())
    for c in CLAUDE_FALLBACKS:
        q = Path(os.path.expanduser(c))
        if q.is_file():
            return str(q)
    return ""


def config_for(a: dict, old: dict) -> dict:
    cfg = dict(old)
    prof = dict(cfg.get("profile") or {})
    prof.update({"level": a["level"], "roles": a["roles"], "work": a["work"], "tone": a["tone"],
                 "language": a["language"]})
    cfg.update({"version": VERSION, "name": a["name"], "vault": a["vault"], "profile": prof,
                "history": a["history"], "hourly": a["hourly"], "packs": a["packs"],
                "about_import": (old.get("about_import") if old.get("about_import") == "done"
                                 else a["about_import"]),
                "python": sys.executable, "source_dir": posix(REPO)})
    cfg.setdefault("source_repo", updater.DEFAULT_REPO)   # guncelleme kaynagi (GitHub sahip/depo)
    cfg.setdefault("auto_check", True)                    # gunde bir kez son surume bak
    cfg.setdefault("auto_update", True)                   # ayni ana surumdeyse kendiliginden kur
    cb = find_claude()
    if cb:
        cfg["claude_bin"] = cb
    if a["issue_key_regex"]:
        cfg["issue_key_regex"] = a["issue_key_regex"]
    # Gecmis izni siniri: ilk kurulum ani; yeniden uygulamada degismez.
    cfg.setdefault("install_ts", datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
    return cfg


def hook_specs(a: dict) -> list:
    """(olay, matcher, entry) listesi."""
    py = sys.executable
    hooks_py = posix(engine_dst() / "hooks.py")
    mh = ["--home", posix(munin_home())]      # hook HOME ortamina guvenmesin (Git Bash HOME'u farkli)
    out = [("SessionStart", None, settings_io.entry(py, hooks_py, [*mh, "session-start"], 10)),
           ("UserPromptSubmit", None, settings_io.entry(py, hooks_py, [*mh, "prompt"], 10)),
           ("SessionEnd", None, settings_io.entry(py, hooks_py, [*mh, "session-end"], 15))]
    for p in a["packs"]:
        meta = load_json(REPO / "packs" / p / "pack.json")
        for h in meta.get("hooks") or []:
            script = posix(packs_dst() / p / h["script"])
            out.append((h["event"], h.get("matcher"), settings_io.entry(py, script, h.get("args") or [],
                                                                         int(h.get("timeout", 5)))))
    return out


def our_markers() -> list:
    """Kurucunun sahip oldugu hook'lar (kisisel hook'lar haric)."""
    return [posix(engine_dst() / "hooks.py"), posix(packs_dst()) + "/"]


# --- dosya plani ----------------------------------------------------------------------------------
def agents_md(a: dict) -> str:
    """Vault kokundeki ortak talimat: Codex ve diger asistanlar da Munin'i okuyabilsin (yalniz okuma)."""
    m = munin_cmd()
    return f"""# AGENTS.md: Munin vault (herhangi bir yapay zekâ asistanı için)

Bu klasör {a["name"]} adlı kullanıcının ikinci beynidir (Munin). Claude Code dışındaki asistanlar
(Codex vb.) da buradan bağlam okuyabilir. Kullanıcı hakkında bir şey sormadan ya da bir işe başlamadan önce
buraya bak.

## Nereye bakılır
- `memory/topics/<proje>.md`: projenin konu başlıkları; başlığın tamamı `memory/topics/<proje>/<başlık>.md`
- `memory/boards/<proje>.md`: açık işler ve buglar
- `memory/lessons.md`: dersler (aynı hatayı tekrarlamamak için kurallar)
- `memory/preferences.md`: kullanıcının kalıcı tercihleri
- `memory/open-loops.md`: kapanmamış işler
- `rules/`: kurulu paketlerin kuralları

## Arama (tercih edilen yol, salt okunur)
- `{m} ara <terim>`: tüm kayıtlarda arama
- `{m} ara ders <konu>` / `{m} ara karar <konu>`: dersler / kararlar
- `{m} pano`: bu projenin açık işleri

## Kurallar
- **Salt okunur.** `memory/` ve `data/` makine tarafından üretilir; elle düzenleme. Kalıcı bir şey
  kaydetmek gerekiyorsa kullanıcıya sor, sonra `{m} kaydet ...` kullan.
- Bulduğun kaydı kaynağıyla (kayıt id'si ve tarih) aktar; bulamazsan uydurma, bulamadığını söyle.
- Gizlilik: buradaki bilgiler yalnız bu kullanıcının işi için; dışarıya (web, başka servis) gönderme.
- Kullanıcının seviyesi: {a["level"]} (A: yeni başlıyor, B: ara sıra, C: teknik). Anlatımını buna göre ayarla.
"""


def file_items(a: dict) -> list:
    """[(hedef Path, icerik bytes, etiket)]"""
    items = []
    for f in sorted((REPO / "engine").rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix in (".py", ".md"):
            items.append((engine_dst() / f.relative_to(REPO / "engine"), f.read_bytes(), "motor"))
    skills_root = home() / ".claude" / "skills"
    for name in CORE_SKILLS:
        src = REPO / "skills" / name / "SKILL.md"
        items.append((skills_root / name / "SKILL.md", render_text(src.read_text(encoding="utf-8"), a).encode("utf-8"),
                      "skill"))
    for p in a["packs"]:
        pdir = REPO / "packs" / p
        meta = load_json(pdir / "pack.json")
        for sk in meta.get("skills") or []:
            sdir = pdir / sk
            for f in sorted(sdir.rglob("*")):
                if not f.is_file() or "__pycache__" in f.parts:
                    continue
                data = f.read_bytes()
                if f.suffix == ".md":
                    data = render_text(data.decode("utf-8"), a).encode("utf-8")
                items.append((skills_root / sdir.name / f.relative_to(sdir), data, f"paket:{p}"))
        for rel in (meta.get("files") or []) + [h["script"] for h in meta.get("hooks") or []]:
            items.append((packs_dst() / p / rel, (pdir / rel).read_bytes(), f"paket:{p}"))
        for rel in meta.get("rules") or []:
            name = f"{p}-{Path(rel).stem}.md" if Path(rel).stem.lower() != p else f"{p}.md"
            items.append((Path(a["vault"]) / "rules" / name, (pdir / rel).read_bytes(), f"kural:{p}"))
    v = Path(a["vault"])
    items.append((v / ".gitignore", b"data/\n*.db\n*.tmp\n", "vault"))
    items.append((v / "AGENTS.md", agents_md(a).encode("utf-8"), "vault"))
    items.append((v / "MUNIN.md", (
        "# Munin vault\n\nBu klasörü Munin (ikinci beyin) yazar. `memory/` makinenindir, elle düzenleme bir sonraki\n"
        "bakımda kaybolur. `data/` görev günlüğü ve veritabanıdır (git'e girmez). `notes/<konu>/` yalnız sen\n"
        "isteyince oluşur. Ayarlar: ~/.munin/config.json. Sağlık: \"munin doktor\".\n").encode("utf-8"), "vault"))
    return items


def classify(target: Path, data: bytes, manifest: dict) -> str:
    """yeni | ayni | guncelle | catisma"""
    if not target.exists():
        return "yeni"
    try:
        cur = target.read_bytes()
    except OSError:
        return "catisma"
    if cur == data:
        return "ayni"
    rec = (manifest.get("files") or {}).get(posix(target))
    if rec and rec == sha(cur):
        return "guncelle"
    return "catisma"


def block_state(a: dict, manifest: dict):
    """(durum, mevcut_metin) — durum: yeni | ayni | guncelle | catisma"""
    p = claude_md()
    text = p.read_text(encoding="utf-8") if p.is_file() else ""
    body = block_body(a)
    if MARK_START not in text:
        return "yeni", text
    cur = text.split(MARK_START, 1)[1].split(MARK_END, 1)[0].strip("\n")
    if cur == body:
        return "ayni", text
    if manifest.get("block_sha") == sha(cur):
        return "guncelle", text
    return "catisma", text


# --- plan / uygula --------------------------------------------------------------------------------
def plan(a: dict) -> dict:
    manifest = load_json(manifest_path())
    rows = []
    for target, data, label in file_items(a):
        rows.append((classify(target, data, manifest), label, posix(target)))
    bstate, _ = block_state(a, manifest)
    try:
        settings_io.load()
        sstate = "guncelle"
    except settings_io.SettingsError as e:
        sstate = f"HATA: {e}"
    return {"files": rows, "block": bstate, "settings": sstate, "hooks": hook_specs(a)}


def print_plan(a: dict, p: dict) -> None:
    print(f"Munin {VERSION} — PLAN (hiçbir şey yazılmadı)")
    print(f"Python (hook'larda mutlak yol): {sys.executable}")
    if os.environ.get("MUNIN_CLAUDE_VERSION") is None:
        st, ver = claude_version_status()
        need = ".".join(map(str, MIN_CLAUDE))
        print(f"Claude Code: {'.'.join(map(str, ver)) if ver else 'sürüm okunamadı'} "
              f"({'yeterli' if st == 'ok' else 'GÜNCELLE: en az ' + need if st == 'eski' else 'en az ' + need + ' gerekli'})")
    print(f"Vault: {a['vault']}  ·  paketler: {', '.join(a['packs']) or 'yok'}  ·  saatlik iş: "
          f"{'açık' if a['hourly'] else 'kapalı'}")
    counts = {}
    for st, label, path in p["files"]:
        counts[st] = counts.get(st, 0) + 1
        print(f"  [{st:<8}] {label:<14} {path}")
    print(f"  [{p['block']:<8}] CLAUDE.md      {posix(claude_md())} (yönetilen blok, <40 satır)")
    print(f"  [{'guncelle' if not p['settings'].startswith('HATA') else 'HATA':<8}] settings.json  "
          f"{posix(settings_io.settings_path())}")
    for ev, m, h in p["hooks"]:
        print(f"      hook {ev}{'/' + m if m else ''}: {h['command']} {' '.join(h['args'])} (timeout {h['timeout']})")
    print(f"  yedekler -> {posix(munin_home() / 'backups')}/<zaman>/")
    print(f"  ayarlar  -> {posix(munin_home() / 'config.json')}")
    if a["hourly"]:
        print("  saatlik iş -> " + ("Windows Görev Zamanlayıcı" if os.name == "nt" else "macOS launchd"))
    print("Özet: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if p["settings"].startswith("HATA"):
        print(f"DİKKAT: {p['settings']}")


def save_manifest(manifest: dict) -> None:
    """Manifest'i dogrudan (atomik) yaz; her dosyadan sonra cagrilir."""
    p = manifest_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".munin.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def preflight(a: dict, manifest: dict, force: bool = False):
    """Yazmadan once: -> (plan [(hedef, veri, etiket, durum)], catismalar, atlanan skill klasorleri).

    Skill klasoru duzeyi: ayni adli klasor var ve Munin'e ait degilse (manifest'te izi yok, icerigi de
    birebir bizimki degil) butun skill atlanir; klasore tek dosya bile eklenmez."""
    skills_root = home() / ".claude" / "skills"
    items = file_items(a)
    owned = {Path(x) for x in (manifest.get("files") or {})}
    by_dir = {}
    for t, d, l in items:
        if skills_root in t.parents:
            by_dir.setdefault(skills_root / t.relative_to(skills_root).parts[0], []).append((t, d))
    conflicts, skipped = [], set()
    for sd, its in by_dir.items():
        if not sd.exists() or any(sd == o or sd in o.parents for o in owned):
            continue
        ours = {t: d for t, d in its}
        existing = [f for f in sd.rglob("*") if f.is_file()]
        if existing and all(f in ours and f.read_bytes() == ours[f] for f in existing):
            continue                     # birebir ayni: benimse
        if not force:
            skipped.add(sd)
        conflicts.append(f"skill: {posix(sd)} (aynı adlı skill sende var ve Munin'e ait değil; "
                         "bütün klasör atlanır)")
    plan_items = []
    for t, d, l in items:
        if any(sd in t.parents for sd in skipped):
            continue
        st = classify(t, d, manifest)
        if st == "catisma" and not any(sd in t.parents for sd in by_dir if sd in skipped or force):
            conflicts.append(f"{l}: {posix(t)} (sen değiştirmişsin ya da Munin'e ait değil)")
        plan_items.append((t, d, l, st))
    return plan_items, conflicts, skipped


def write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".munin.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)


MIN_CLAUDE = (2, 1, 139)     # exec-form hook (command + args) bu surumle geldi


def parse_version(text: str):
    import re
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _run_version(cmd):
    """(rc, stdout, stderr). Kabuk yok; .cmd sarmalayicisi Windows'ta cmd /c ile."""
    if os.name == "nt" and str(cmd[0]).lower().endswith((".cmd", ".bat")):
        cmd = ["cmd", "/c", *cmd]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def claude_version_status(run=_run_version, windows: bool = None):
    """-> ("ok" | "eski" | "bilinmiyor", surum ya da None)."""
    windows = (os.name == "nt") if windows is None else windows
    cands = [["claude", "--version"]]
    if windows:
        cands.append(["claude.exe", "--version"])
        found = shutil.which("claude")
        if found:
            cands.append([found, "--version"])
    for cmd in cands:
        rc, out, err = run(cmd)
        ver = parse_version(out) if rc == 0 else None
        if ver:
            return ("ok" if ver >= MIN_CLAUDE else "eski"), ver
    return "bilinmiyor", None


def check_claude() -> int:
    """0 = devam; 4 = dur (eski surum). MUNIN_CLAUDE_VERSION yalniz testler icindir."""
    fake = os.environ.get("MUNIN_CLAUDE_VERSION")
    if fake is not None:
        ver = parse_version(fake)
        st = "bilinmiyor" if ver is None else ("ok" if ver >= MIN_CLAUDE else "eski")
    else:
        st, ver = claude_version_status()
    need = ".".join(map(str, MIN_CLAUDE))
    if st == "eski":
        print(f"DURDU: Claude Code sürümün {'.'.join(map(str, ver))}; Munin en az {need} ister (yeni hook "
              "biçimi). Güncelle: terminalde `claude update` çalıştır (masaüstü/VS Code uygulamasında "
              "uygulamayı güncelle), sonra kurulumu tekrar başlat. Hiçbir şey yazılmadı.")
        return 4
    if st == "bilinmiyor":
        print(f"UYARI: Claude Code sürümü doğrulanamadı (`claude --version` çalışmadı). Munin en az {need} "
              "ister; masaüstü uygulaması ya da eklenti güncelse sorun yok. Kurulum devam ediyor; doktor ve "
              "yeni oturum testi hook'ların çalıştığını gösterecek.")
    return 0


def foreign_munin() -> str:
    """Bu paketle kurulmamis baska bir Munin (~/.munin/vault isaretcisi, manifest yok) varsa yolu."""
    ptr = munin_home() / "vault"
    if ptr.is_file() and not manifest_path().is_file():
        try:
            return ptr.read_text(encoding="utf-8").strip().splitlines()[0]
        except (OSError, IndexError):
            return str(ptr)
    return ""


def apply(a: dict, force: bool = False, skip_conflicts: bool = False) -> int:
    """Kurulum/guncelleme kilidi altinda uygula. Guncelleyici kendi jetonunu MUNIN_LOCK_TOKEN ile verir."""
    mine = os.environ.get("MUNIN_LOCK_TOKEN", "")
    token = ""
    if not (mine and updater.lock_owner() == mine):     # guncelleyici kilidi bizim icin tutuyor mu?
        token = updater.acquire_lock()                  # atomik (O_EXCL); alinamazsa dur
        if not token:
            print("DURDU: başka bir Munin kurulumu ya da güncellemesi sürüyor (~/.munin/kurulum.lock). "
                  "Biraz sonra tekrar dene. Hiçbir şey yazılmadı.")
            return 5
    try:
        return _apply(a, force, skip_conflicts)
    finally:
        updater.release_lock(token)


def _apply(a: dict, force: bool = False, skip_conflicts: bool = False) -> int:
    rc = check_claude()
    if rc:
        return rc
    other = foreign_munin()
    if other and not force:
        print(f"DURDU: bu bilgisayarda başka bir Munin kurulu görünüyor ({other}). Üstüne kurmak onun "
              "hook'larıyla çakışır. Ayrı denemek için MUNIN_HOME'u başka bir klasöre ver; bilerek "
              "kuracaksan --force. Hiçbir şey yazılmadı.")
        return 3
    manifest = load_json(manifest_path())
    try:
        settings = settings_io.load()
    except settings_io.SettingsError as e:
        print(f"DURDU: {e}\nsettings.json'u düzelt (ya da yedeğinden geri al) ve tekrar çalıştır. Hiçbir şey yazılmadı.")
        return 2
    backups = munin_home() / "backups"
    # 1) Yazmadan ONCE butun catismalar
    plan_items, conflicts, skipped = preflight(a, manifest, force)
    bstate, text = block_state(a, manifest)
    if bstate == "catisma" and not force:
        conflicts.append(f"CLAUDE.md: {posix(claude_md())} içindeki Munin bloğunu sen değiştirmişsin")
    if conflicts and not (force or skip_conflicts):
        print("DURDU — ÇATIŞMA (hiçbir şey yazılmadı). Her biri için ne yapılacağını kullanıcıya sor:")
        for c in conflicts:
            print(f"  - {c}")
        print("Seçenekler: değişikliği geri al ve tekrar çalıştır | --skip-conflicts (çatışanları atla, "
              "gerisini kur) | --force (eskisini ~/.munin/backups altına yedekleyip üstüne yaz).")
        return 3
    # 2) Motor: once, TEK klasor degisimiyle (acik oturumlar yarim/karisik surum gormesin). Olmazsa
    #    hicbir sey yazilmadan durulur.
    files = dict(manifest.get("files") or {})
    eng_items = [x for x in plan_items if engine_dst() in x[0].parents]
    plan_items = [x for x in plan_items if engine_dst() not in x[0].parents]
    rc, written = swap_engine(eng_items, files, manifest, force, backups)
    if rc:
        return rc
    # 3) Geri kalan dosyalar; manifest her dosyadan sonra (yarida kalan kosu kendi dosyalarini yabanci sanmasin)
    for target, data, label, st in plan_items:
        if st == "catisma" and not force:
            continue
        if st == "catisma" and force:
            settings_io.backup(target, backups)
        if st != "ayni":
            write_bytes(target, data)
            written += 1
        files[posix(target)] = sha(data)
        manifest["files"] = files
        save_manifest(manifest)
    # Artik planda olmayan (paket cikarildi / surumde silindi) ve degistirilmemis eski dosyalar
    current = {posix(t) for t, _d, _l in file_items(a)}
    skills_root = home() / ".claude" / "skills"
    for path, digest in list(files.items()):
        t = Path(path)
        if path in current or not (skills_root in t.parents or engine_dst() in t.parents
                                   or packs_dst() in t.parents):
            continue
        if t.is_file() and sha(t.read_bytes()) == digest:
            t.unlink()
            d = t.parent
            while d not in (skills_root, engine_dst(), packs_dst()) and d.is_dir() and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
        files.pop(path, None)
    old_cfg = load_json(munin_home() / "config.json")
    write_bytes(munin_home() / "config.json",
                json.dumps(config_for(a, old_cfg), ensure_ascii=False, indent=2).encode("utf-8"))
    write_bytes(munin_home() / "vault", (a["vault"] + "\n").encode("utf-8"))
    (Path(a["vault"]) / "memory").mkdir(parents=True, exist_ok=True)
    # settings.json: kaydetmeden hemen once TAZE oku, yedekle, bizim hook'lari sil + yeniden ekle.
    specs = hook_specs(a)

    def _merge(d):
        settings_io.remove_hooks(d, our_markers())
        for ev, m, h in specs:
            settings_io.add_hook(d, ev, h, m)
    try:
        settings_io.update(_merge, backup_root=backups)
    except settings_io.SettingsError as e:
        print(f"DURDU: {e}\nsettings.json kurulum sirasinda bozuldu; hook'lar yazilmadi.")
        return 2
    # CLAUDE.md blogu (catisma yukarida bulundu; atlanacaksa dokunma)
    bstate, text = block_state(a, manifest)
    body = block_body(a)
    if bstate == "catisma" and not force:
        pass
    elif bstate != "ayni":
        settings_io.backup(claude_md(), backups)
        block = f"{MARK_START}\n{body}\n{MARK_END}"
        if MARK_START in text:
            pre, rest = text.split(MARK_START, 1)
            post = rest.split(MARK_END, 1)[1] if MARK_END in rest else ""
            new = pre + block + post
        else:
            new = (text.rstrip() + "\n\n" if text.strip() else "") + block + "\n"
        write_bytes(claude_md(), new.encode("utf-8"))
    if bstate != "catisma" or force:
        manifest["block_sha"] = sha(body)
    manifest.update({"version": VERSION, "files": files, "packs": a["packs"],
                     "python": sys.executable, "repo": posix(REPO),
                     "applied": datetime.datetime.now().isoformat(timespec="seconds")})
    save_manifest(manifest)
    sched = "atlandı"
    if not os.environ.get("MUNIN_NO_SCHEDULER"):
        script = engine_dst() / "scheduler.py"
        if a["hourly"]:
            rc = subprocess.call([sys.executable, str(script), "kur"])
            sched = "kuruldu" if rc == 0 else f"kurulamadı ({rc})"
        elif manifest.get("hourly_installed"):
            subprocess.call([sys.executable, str(script), "kaldir"])
            sched = "kaldırıldı"
        manifest["hourly_installed"] = bool(a["hourly"]) and sched == "kuruldu"
        save_manifest(manifest)
    print(f"Munin {VERSION} kuruldu: {written} dosya yazıldı, hook'lar exec biçiminde, "
          f"saatlik iş: {sched}.")
    if conflicts and not force:
        print("ATLANAN ÇATIŞMALAR (üstüne yazılmadı; incele, gerekirse --force):")
        for c in conflicts:
            print(f"  - {c}")
    print("Sonraki adım: doktor -> " + munin_cmd() + " doktor ; sonra YENİ bir oturumda 'munin, ben kimim?'")
    return 3 if conflicts and not force else 0


def swap_engine(eng_items, files: dict, manifest: dict, force: bool, backups: Path):
    """Motor dosyalarini ~/.munin/.engine-yeni hazirlik klasorune yaz, sonra engine/ klasorunu tek
    yeniden adlandirmayla degistir (kilitliyse birkac deneme). Modul modul ustune yazma yok.
    -> (cikis kodu, yazilan dosya sayisi); 6 = motor klasoru degistirilemedi, hicbir sey yazilmadi."""
    dst = engine_dst()
    stage, old = munin_home() / ".engine-yeni", munin_home() / ".engine-eski"
    current = {posix(t) for t, _d, _l, _s in eng_items}
    stale = [p for p, digest in files.items() if dst in Path(p).parents and p not in current
             and Path(p).is_file() and sha(Path(p).read_bytes()) == digest]
    changes = [x for x in eng_items if x[3] not in ("ayni",) and not (x[3] == "catisma" and not force)]
    if not changes and not stale:
        for t, d, _l, st in eng_items:
            if st == "ayni":
                files[posix(t)] = sha(d)
        return 0, 0
    for d in (stage, old):
        shutil.rmtree(d, ignore_errors=True)
    if dst.is_dir():
        shutil.copytree(dst, stage, ignore=shutil.ignore_patterns("__pycache__"))
    else:
        stage.mkdir(parents=True)
    written = 0
    try:
        for t, d, _l, st in eng_items:
            if st == "catisma" and not force:
                continue
            if st == "catisma" and force:
                settings_io.backup(t, backups)
            if st != "ayni":
                write_bytes(stage / t.relative_to(dst), d)
                written += 1
        for p in stale:
            (stage / Path(p).relative_to(dst)).unlink(missing_ok=True)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)      # yarim hazirlik: canli motora dokunulmadi
        raise
    try:
        if dst.exists():
            updater._rename_retry(dst, old)
        try:
            updater._rename_retry(stage, dst)
        except OSError:
            if old.exists():
                updater._rename_retry(old, dst)
            raise
    except OSError as e:
        shutil.rmtree(stage, ignore_errors=True)
        print(f"DURDU: motor klasörü değiştirilemedi ({e}); açık bir Munin işlemi kullanıyor olabilir. Hiçbir "
              "şey yazılmadı; biraz sonra tekrar dene.")
        return 6, 0
    shutil.rmtree(old, ignore_errors=True)
    for t, d, _l, st in eng_items:
        if not (st == "catisma" and not force):
            files[posix(t)] = sha(d)
    for p in stale:
        files.pop(p, None)
    manifest["files"] = files
    save_manifest(manifest)
    return 0, written


def _prune_empty(d: Path, stops) -> None:
    """Bos klasorleri yukari dogru sil; durak klasorlerde (ev, skills, .munin) dur."""
    while d not in stops and d.is_dir() and not any(d.iterdir()):
        d.rmdir()
        d = d.parent


def uninstall(purge_config: bool = False, force: bool = False) -> int:
    manifest = load_json(manifest_path())
    backups = munin_home() / "backups"
    notes = []
    try:
        s = settings_io.load()
    except settings_io.SettingsError as e:
        # Hook'lar kaldirilamazsa motoru silmek hook'lari yetim birakir: hicbir seye dokunma.
        print(f"DURDU: {e}\nsettings.json duzeltilmeden kaldirma yapilmaz (hook'lar silinmis motoru "
              "cagirirdi). Hicbir sey degistirilmedi.")
        return 2
    if not os.environ.get("MUNIN_NO_SCHEDULER") and (engine_dst() / "scheduler.py").is_file():
        subprocess.call([sys.executable, str(engine_dst() / "scheduler.py"), "kaldir"])
    removed_hooks = []
    try:
        settings_io.update(lambda d: removed_hooks.append(
            settings_io.remove_hooks(d, our_markers() + ["personal_hooks.py run "])), backup_root=backups)
    except settings_io.SettingsError as e:
        print(f"DURDU: {e}\nHicbir dosya silinmedi.")
        return 2
    notes.append(f"{removed_hooks[0] if removed_hooks else 0} hook kaldırıldı")
    p = claude_md()
    if p.is_file():
        text = p.read_text(encoding="utf-8")
        if MARK_START in text:
            pre, rest = text.split(MARK_START, 1)
            cur, post = (rest.split(MARK_END, 1) + [""])[:2]
            if manifest.get("block_sha") == sha(cur.strip("\n")) or force:
                settings_io.backup(p, backups)
                new = (pre.rstrip() + "\n" + post.lstrip("\n")).strip()
                p.write_text(new + "\n" if new else "", encoding="utf-8")
                notes.append("CLAUDE.md bloğu kaldırıldı")
            else:
                notes.append("CLAUDE.md bloğu değiştirilmiş; bırakıldı (--force ile kaldırılır)")
    removed, kept = 0, {}
    stops = {home(), home() / ".claude" / "skills", munin_home()}
    for path, digest in (manifest.get("files") or {}).items():
        t = Path(path)
        if not t.is_file():
            continue
        if t.name in ("MUNIN.md", ".gitignore") or "rules" in t.parts:
            continue   # vault icerigi: dokunma
        if sha(t.read_bytes()) == digest or force:
            t.unlink()
            removed += 1
            _prune_empty(t.parent, stops)
        else:
            kept[path] = digest
            notes.append(f"değiştirilmiş, bırakıldı: {path}")
    # Yalniz Python'un urettigi onbellek silinir; izlenmeyen baska dosya varsa raporlanir, silinmez.
    for root in (engine_dst(), packs_dst()):
        if not root.is_dir():
            continue
        for cache in sorted(root.rglob("__pycache__"), reverse=True):
            shutil.rmtree(cache, ignore_errors=True)
        for f in sorted(root.rglob("*")):
            if f.is_file():
                notes.append(f"Munin'e ait olmayan dosya, bırakıldı: {posix(f)}")
        for d in sorted((x for x in root.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)):
            _prune_empty(d, stops)
        _prune_empty(root, stops)
    if kept:
        manifest["files"] = kept
        save_manifest(manifest)
    else:
        manifest_path().unlink(missing_ok=True)
    if purge_config:
        (munin_home() / "config.json").unlink(missing_ok=True)
        (munin_home() / "vault").unlink(missing_ok=True)
    print(f"Munin kaldırıldı: {removed} dosya silindi; " + "; ".join(notes))
    print("Vault (kayıtların) yerinde duruyor; istersen klasörü kendin silebilirsin. Yedekler: "
          + posix(backups))
    return 0


def hook_cmd(args) -> int:
    script = engine_dst() / "personal_hooks.py"
    if not script.is_file():
        script = REPO / "engine" / "personal_hooks.py"
    return subprocess.call([sys.executable, str(script), *args])


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "hook":
        return hook_cmd(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--plan", action="store_true")
    g.add_argument("--apply", action="store_true")
    g.add_argument("--uninstall", action="store_true")
    ap.add_argument("--answers", default="")
    ap.add_argument("--from-config", action="store_true")
    ap.add_argument("--add-pack", action="append", default=[])
    ap.add_argument("--remove-pack", action="append", default=[])
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--skip-conflicts", action="store_true", help="catisanlari atla, gerisini kur")
    ap.add_argument("--purge-config", action="store_true")
    a = ap.parse_args(argv)
    if a.uninstall:
        return uninstall(a.purge_config, a.force)
    if a.answers:
        raw = load_json(Path(a.answers))
        if not raw:
            print(f"cevap dosyası okunamadı: {a.answers}")
            return 2
    elif a.from_config or a.plan:
        raw = answers_from_config() if (munin_home() / "config.json").is_file() else {"name": "Örnek"}
    else:
        print("--answers answers.json ya da --from-config gerekli")
        return 2
    try:
        ans = normalize(raw)
    except ValueError as e:
        print(f"cevaplar geçersiz: {e}")
        return 2
    for p in a.add_pack:
        if p not in ans["packs"] and (REPO / "packs" / p / "pack.json").is_file():
            ans["packs"].append(p)
    ans["packs"] = [p for p in ans["packs"] if p not in a.remove_pack]
    if a.plan:
        print_plan(ans, plan(ans))
        return 0
    return apply(ans, a.force, a.skip_conflicts)


if __name__ == "__main__":
    sys.exit(main())
