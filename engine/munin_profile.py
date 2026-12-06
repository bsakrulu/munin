#!/usr/bin/env python3
"""munin profile: kullaniciyi zamanla tanima. MODEL CAGRISI YOK, deterministik.

  1. Tanisma: kucuk bir bosluk listesi; gunde en fazla 1 kisa soru (dogal bir arada sorulur).
     Kullanici "sorma" derse bir daha sorulmaz.
  2. Oneriler: yalniz KANITLI ihtiyac. Ayni is akisi 14 gunde >=3 kez (en az 2 oturumda) ya da
     haftalik desen 35 gunde >=3 farkli haftada. Gunde en fazla 1 oneri; reddedilen desen bir daha
     onerilmez. Oneri turleri: kisisel hook (onayli sablon kutuphanesinden) ya da kisisel skill.
  3. Kisisel skill'ler: onayli sablondan, dogrulayicidan gecerek ~/.claude/skills/<onek>-<ad>/.
     Kullanim izlenir; 60 gun kullanilmayan icin kaldirma onerilir.

Komutlar (munin_cli uzerinden):
  munin_profile.py soru [--goster]                bugunun sorusu (varsa)
  munin_profile.py cevap ANAHTAR "metin"          cevabi profile yaz
  munin_profile.py sorma                          bir daha tanisma sorusu sorma
  munin_profile.py oneriler                       bekleyen oneriyi hesapla/goster
  munin_profile.py oneri-cevap ID evet|hayir
  munin_profile.py skill yeni --ad A --aciklama "..." --tetik "..." [--tetik ...] --adim "..." [--adim ...]
                       --dogrula "..."
  munin_profile.py skill liste | skill sil AD | skill kullan AD
  munin_profile.py ogrenilenler                   son 7 gunde ne ogrenildi (3 satir)
"""

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (append_records, load_config, load_ledger, munin_home, redact, resolve,  # noqa: E402
                    slugify, user_name, vault_default)

GAPS = [
    ("calisma_saatleri", "Genelde hangi saatlerde çalışıyorsun? (hatırlatmaları ona göre ayarlarım)"),
    ("araclar", "Günlük işte en çok hangi araçları kullanıyorsun? (ör. Excel, Power BI, VS Code, Jira)"),
    ("ritim", "Düzenli rapor ya da toplantı ritmin var mı? (ör. pazartesi haftalık rapor)"),
    ("anlatim", "Açıklamaları nasıl seversin: kısa mı, adım adım mı, örnekli mi?"),
    ("sik_isler", "En sık tekrar ettiğin iş ne? (onu kolaylaştırmaya çalışırım)"),
]
WINDOW_DAYS = 14
MIN_REPEAT = 3
MIN_SESSIONS = 2
WEEKLY_WINDOW = 35
SKILL_UNUSED_DAYS = 60
SIM = 0.6
HOOK_PATTERNS = {
    # desen id -> (regex, sablon, oneri metni, haftalik mi)
    "haftalik-rapor": (re.compile(r"haftal[ıi]k rapor|bu hafta ne yapt[ıi]m|gecen hafta ne yapt", re.I),
                       "pazartesi-hatirlat",
                       "Her hafta rapor istiyorsun; pazartesi günleri otomatik hatırlatayım mı?", True),
    "pr-test": (re.compile(r"(pr|pull request).{0,40}(a[cç]|olu[sş]tur)|test.{0,30}(pr|pull request)", re.I),
                "pr-oncesi-test",
                "PR öncesi sık sık testleri soruyorsun; PR açmadan önce test hatırlatıcısı ekleyeyim mi?", False),
}


def _fold(s: str) -> str:
    return (s or "").translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).lower()


def _words(s: str) -> set:
    return {w[:6] for w in re.split(r"[^a-z0-9]+", _fold(s)) if len(w) >= 3}


def _cfg_path() -> Path:
    return munin_home() / "config.json"


def save_config(cfg: dict) -> None:
    p = _cfg_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _parse_day(ts: str):
    try:
        return datetime.date.fromisoformat(str(ts)[:10])
    except ValueError:
        return None


# --- 1. tanisma -------------------------------------------------------------------------------------
def next_question(cfg: dict, today: datetime.date):
    """(anahtar, soru) ya da None. Gunde bir, cevaplanmis/sorma denmis olani sorma."""
    prof = cfg.get("profile") or {}
    if prof.get("no_questions"):
        return None
    if cfg.get("last_question_day") == today.isoformat():
        return None
    facts = prof.get("facts") or {}
    asked = cfg.get("asked_questions") or {}
    for key, q in GAPS:
        if key in facts:
            continue
        last = _parse_day(asked.get(key, ""))
        if last and (today - last).days < 7:      # cevapsiz kaldiysa haftada birden sik sorma
            continue
        return key, q
    return None


def mark_question(cfg: dict, key: str, today: datetime.date) -> dict:
    cfg["last_question_day"] = today.isoformat()
    cfg.setdefault("asked_questions", {})[key] = today.isoformat()
    return cfg


def save_answer(vault: Path, key: str, text: str) -> None:
    cfg = load_config()
    clean, _ = redact(text.strip())
    cfg.setdefault("profile", {}).setdefault("facts", {})[key] = clean[:300]
    save_config(cfg)
    append_records(vault, [{"kind": "profile", "text": f"{key}: {clean}"[:600], "tags": ["profil", key],
                            "src": "manual", "conf": "high"}])


# --- 2. kanitli oneriler ---------------------------------------------------------------------------
def load_prompts(vault: Path, days: int = WEEKLY_WINDOW):
    """[(gun, sid, metin)] son N gun. DB yoksa bos."""
    try:
        import mdb
        if not mdb.db_path(vault).is_file():
            return []
        con = mdb.connect(vault)
        since = (datetime.datetime.now() - datetime.timedelta(days=days)).isoformat()
        rows = [(mdb.local_day(r["ts"]), r["sid"], r["text"] or "")
                for r in con.execute("SELECT ts, sid, text FROM prompts WHERE ts>=? AND trivial=0", (since,))]
        mdb.close_all()
        return rows
    except Exception:
        return []


def detect(prompts, today: datetime.date) -> list:
    """Kanitli desenler -> [{id, kind, template?, text, evidence}]. Esikler modul basinda."""
    out = []
    recent = [(d, s, t) for d, s, t in prompts
              if _parse_day(d) and (today - _parse_day(d)).days <= WINDOW_DAYS]
    for pid, (rx, template, text, weekly) in HOOK_PATTERNS.items():
        if weekly:
            hits = [(d, s) for d, s, t in prompts
                    if rx.search(t) and (today - _parse_day(d)).days <= WEEKLY_WINDOW]
            weeks = {_parse_day(d).isocalendar()[:2] for d, _s in hits}
            if len(weeks) >= MIN_REPEAT:
                out.append({"id": pid, "kind": "hook", "template": template, "text": text,
                            "evidence": f"{len(weeks)} farklı haftada {len(hits)} istek"})
        else:
            hits = [(d, s) for d, s, t in recent if rx.search(t)]
            if len(hits) >= MIN_REPEAT and len({s for _d, s in hits}) >= MIN_SESSIONS:
                out.append({"id": pid, "kind": "hook", "template": template, "text": text,
                            "evidence": f"{WINDOW_DAYS} günde {len(hits)} kez"})
    # tekrarlayan cok adimli is -> skill: benzer istekler (>=6 kelime) 14 gunde >=3, >=2 oturum
    items = [(d, s, t, _words(t)) for d, s, t in recent if len(_words(t)) >= 6]
    used = set()
    for i, (d, s, t, w) in enumerate(items):
        if i in used:
            continue
        group = [i] + [j for j in range(i + 1, len(items)) if j not in used
                       and len(w & items[j][3]) / max(1, len(w | items[j][3])) >= SIM]
        if len(group) >= MIN_REPEAT and len({items[j][1] for j in group}) >= MIN_SESSIONS:
            used.update(group)
            key = "-".join(sorted(w)[:4])
            out.append({"id": f"skill:{key}", "kind": "skill",
                        "text": "Bu işi sık tekrarlıyorsun; adımlarını bir skill yapayım mı? "
                                f"(ör. \"{t[:80]}\")",
                        "evidence": f"{WINDOW_DAYS} günde {len(group)} benzer istek",
                        "examples": [items[j][2][:200] for j in group[:3]]})
    return out


def unused_skills(cfg: dict, today: datetime.date) -> list:
    out = []
    for name, meta in (cfg.get("personal_skills") or {}).items():
        last = _parse_day(meta.get("last_used") or meta.get("created") or "")
        if last and (today - last).days > SKILL_UNUSED_DAYS:
            out.append({"id": f"skill-sil:{name}", "kind": "skill-remove", "name": name,
                        "text": f"'{name}' skill'ini {SKILL_UNUSED_DAYS}+ gündür kullanmadın; kaldırayım mı?",
                        "evidence": f"son kullanım {last}"})
    return out


def pick_proposal(cfg: dict, candidates: list, today: datetime.date):
    """Gunde en fazla bir oneri; cevaplanmis (evet/hayir) desen tekrar gelmez."""
    if cfg.get("last_proposal_day") == today.isoformat():
        return None
    done = cfg.get("proposals") or {}
    for c in candidates:
        if c["id"] in done:
            continue
        return c
    return None


def refresh_proposal(vault: Path, today: datetime.date = None, prompts=None) -> dict:
    """Bakim cagirir: bekleyen oneri yoksa kanitli bir aday secip config'e yazar."""
    today = today or datetime.date.today()
    cfg = load_config()
    if cfg.get("pending_proposal"):
        return cfg["pending_proposal"]
    prompts = load_prompts(vault) if prompts is None else prompts
    c = pick_proposal(cfg, detect(prompts, today) + unused_skills(cfg, today), today)
    if c:
        cfg["pending_proposal"] = c
        save_config(cfg)
    return c or {}


def session_hint(vault: Path, today: datetime.date = None) -> str:
    """SessionStart satirina eklenecek EN FAZLA bir oge: oneri > soru. Gosterilince isaretlenir."""
    today = today or datetime.date.today()
    cfg = load_config()
    p = cfg.get("pending_proposal")
    if p and cfg.get("last_proposal_day") != today.isoformat():
        cfg["last_proposal_day"] = today.isoformat()
        save_config(cfg)
        return (f" Uygun bir arada (iş ortasında değil) öner: \"{p['text']}\" [{p['evidence']}] "
                f"Cevabı: munin oneri-cevap {p['id']} evet|hayir.")
    q = next_question(cfg, today)
    if q:
        save_config(mark_question(cfg, q[0], today))
        return (f" Uygun bir arada 1 kısa tanışma sorusu sor: \"{q[1]}\" Cevabı: munin cevap {q[0]} "
                f"\"...\"; 'sorma' derse: munin sorma.")
    return ""


def answer_proposal(pid: str, yes: bool) -> dict:
    cfg = load_config()
    p = cfg.get("pending_proposal") or {}
    cfg.setdefault("proposals", {})[pid] = "evet" if yes else "hayir"
    if p.get("id") == pid:
        cfg.pop("pending_proposal", None)
    save_config(cfg)
    return p if p.get("id") == pid else {"id": pid}


# --- 3. kisisel skill'ler --------------------------------------------------------------------------
TEMPLATE = (Path(__file__).resolve().parent / "templates" / "kisisel-skill.md")
_PATHS = re.compile(r"([A-Za-z]:[\\/]+Users[\\/]+\w+|/Users/\w+|/home/\w+)", re.I)


def skill_prefix(cfg: dict = None) -> str:
    cfg = load_config() if cfg is None else cfg
    first = (cfg.get("name") or user_name()).split()[0] if (cfg.get("name") or user_name()).split() else "ben"
    return slugify(first)[:12] or "ben"


def validate_skill(text: str) -> list:
    """Hata listesi (bos = gecerli)."""
    errs = []
    m = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", text, re.S)
    if not m:
        return ["frontmatter yok (--- ... --- ile baslamali)"]
    fm, body = m.group(1), m.group(2)
    name = re.search(r"(?m)^name:\s*([a-z0-9][a-z0-9-]{1,63})\s*$", fm)
    desc = re.search(r"(?m)^description:\s*(.+)$", fm)
    if not name:
        errs.append("name eksik ya da gecersiz (kucuk harf, rakam, tire)")
    if not desc:
        errs.append("description eksik")
    elif not re.search(r"[\"“].+?[\"”]", desc.group(1)) or "dediğinde" not in desc.group(1):
        errs.append("description tetik cumlesi icermeli: Kullanıcı \"...\" dediğinde kullan.")
    elif len(desc.group(1)) > 300:
        errs.append("description 300 karakteri gecmemeli (her oturuma yuklenir)")
    if not re.search(r"(?mi)^#+\s*(doğrula|dogrula)", body):
        errs.append("'## Doğrula' adimi eksik")
    if redact(text)[1]:
        errs.append("gizli bilgi benzeri metin var (anahtar/sifre/kart)")
    if _PATHS.search(text):
        errs.append("kisisel dosya yolu var (C:\\Users\\..., /Users/..., /home/...)")
    if re.search(r"```(?:python|bash|sh|powershell|ps1)", text, re.I) and "betik-onayli" not in fm:
        errs.append("varsayilan skill betik icermez (yalniz duz adimlar)")
    return errs


def render_skill(name: str, description_what: str, triggers: list, steps: list, verify: str) -> str:
    tpl = TEMPLATE.read_text(encoding="utf-8")
    trig = ", ".join(f"\"{t.strip()}\"" for t in triggers if t.strip())
    return (tpl.replace("{{NAME}}", name)
               .replace("{{DESCRIPTION}}", f"{description_what.strip().rstrip('.')}. Kullanıcı {trig} dediğinde kullan.")
               .replace("{{TITLE}}", description_what.strip().rstrip("."))
               .replace("{{STEPS}}", "\n".join(f"{i}. {s.strip()}" for i, s in enumerate(steps, 1)))
               .replace("{{VERIFY}}", verify.strip())
               .replace("{{SHORT}}", name.split("-", 1)[-1]))


def skills_dir() -> Path:
    return Path.home() / ".claude" / "skills"


_SHELLISH = re.compile(
    r"(?im)^\s*(?:\d+\.\s*)?(?:\$ |PS>|> )|\brm\s+-[a-z]*[rf]|\bcurl\b[^\n|]*\|\s*(?:sh|bash|iex)\b|"
    r"\b(?:iwr|irm|Invoke-WebRequest|Invoke-Expression|Remove-Item|Set-ExecutionPolicy)\b|"
    r"\bgit\s+push\b[^\n]*--force|\bdel\s+/[sq]|\bformat\s+[a-z]:|\bsudo\b|\bchmod\s+777\b")


def skill_warnings(text: str) -> list:
    """Duz metin adimlarda kabuk komutu gibi gorunen satirlar: kullaniciya gosterilecek UYARILAR."""
    body = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    return [f"komut gibi görünen satır (çalıştırılmadan önce kullanıcıya sorulmalı): {ln.strip()[:120]}"
            for ln in body.splitlines() if _SHELLISH.search(ln)]


def drafts_dir() -> Path:
    return munin_home() / "skill-taslaklari"


def _code(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def skill_new(name: str, what: str, triggers: list, steps: list, verify: str, dry: bool = True):
    """Yalniz TASLAK yazar ve onay kodunu dondurur: (taslak yolu, hatalar, metin, kod).
    Skill ancak kullanici metni gordukten sonra skill_approve(ad, kod) ile kurulur."""
    cfg = load_config()
    full = f"{skill_prefix(cfg)}-{slugify(name)}"[:64]
    text = render_skill(full, what, triggers, steps, verify)
    errs = validate_skill(text)
    if errs:
        return None, errs, text, ""
    target = skills_dir() / full / "SKILL.md"
    if target.exists() and full not in (cfg.get("personal_skills") or {}):
        return None, [f"{target.parent} zaten var ve Munin'e ait degil; baska ad sec"], text, ""
    draft = drafts_dir() / f"{full}.md"
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft.write_text(text, encoding="utf-8", newline="\n")
    return draft, [], text, _code(text)


def skill_approve(name: str, code: str):
    """Kullanicinin gordugu taslagi kur. Kod, taslak icerigiyle eslesmezse (degismis ya da yanlis) RED."""
    cfg = load_config()
    full = name if (drafts_dir() / f"{name}.md").is_file() else f"{skill_prefix(cfg)}-{slugify(name)}"[:64]
    draft = drafts_dir() / f"{full}.md"
    if not draft.is_file():
        return False, "taslak yok: once `munin skill yeni ...` ile gosterilecek taslagi uret"
    text = draft.read_text(encoding="utf-8")
    if not code or _code(text) != code.strip():
        return False, "onay kodu taslakla eslesmiyor (taslak degismis ya da kod yanlis); taslagi yeniden goster"
    errs = validate_skill(text)
    if errs:
        return False, "taslak gecersiz: " + "; ".join(errs)
    target = skills_dir() / full / "SKILL.md"
    if target.exists() and full not in (cfg.get("personal_skills") or {}):
        return False, f"{target.parent} zaten var ve Munin'e ait degil"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    cfg.setdefault("personal_skills", {})[full] = {"created": datetime.date.today().isoformat(),
                                                   "last_used": "", "approved_code": code.strip()}
    save_config(cfg)
    draft.unlink()
    return True, f"kuruldu: {target}"


def skill_remove(name: str) -> bool:
    cfg = load_config()
    ps = cfg.get("personal_skills") or {}
    full = name if name in ps else f"{skill_prefix(cfg)}-{slugify(name)}"
    if full not in ps:
        return False
    d = skills_dir() / full
    f = d / "SKILL.md"
    if f.is_file():
        f.unlink()
    try:
        d.rmdir()
    except OSError:
        pass
    ps.pop(full)
    save_config(cfg)
    return True


def skill_used(name: str) -> None:
    cfg = load_config()
    ps = cfg.get("personal_skills") or {}
    for k in (name, f"{skill_prefix(cfg)}-{slugify(name)}"):
        if k in ps:
            ps[k]["last_used"] = datetime.date.today().isoformat()
            save_config(cfg)
            return


# --- haftalik ozet ---------------------------------------------------------------------------------
def learned_this_week(vault: Path, today: datetime.date = None) -> list:
    """Doktor icin 3 satir: son 7 gunde dersler, kararlar, profil/tercih."""
    today = today or datetime.date.today()
    active, _, _, _ = resolve(load_ledger(vault))
    week = [r for r in active if _parse_day(r.get("ts", "")) and (today - _parse_day(r["ts"])).days <= 7]

    def pick(kinds):
        rows = [r for r in week if r.get("kind") in kinds]
        return len(rows), (rows[-1]["text"][:90] if rows else "")
    cfg = load_config()
    out = []
    for label, kinds in (("Ders", ("lesson",)), ("Karar", ("decision",)), ("Profil/tercih", ("profile", "preference"))):
        n, last = pick(kinds)
        out.append(f"{label}: {n} yeni" + (f" (son: {last})" if last else ""))
    hooks = len(cfg.get("personal_hooks") or [])
    skills = len(cfg.get("personal_skills") or {})
    out[-1] += f" · kişisel hook {hooks}, kişisel skill {skills}"
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("soru")
    p = sub.add_parser("cevap"); p.add_argument("key"); p.add_argument("text")
    sub.add_parser("sorma")
    sub.add_parser("oneriler")
    p = sub.add_parser("oneri-cevap"); p.add_argument("id"); p.add_argument("cevap")
    sub.add_parser("ogrenilenler")
    p = sub.add_parser("skill"); p.add_argument("islem", choices=["yeni", "onayla", "liste", "sil", "kullan", "dogrula"])
    p.add_argument("ad", nargs="?", default="")
    p.add_argument("--ad", dest="ad2", default=""); p.add_argument("--aciklama", default="")
    p.add_argument("--tetik", action="append", default=[]); p.add_argument("--adim", action="append", default=[])
    p.add_argument("--dogrula", default=""); p.add_argument("--dosya", default="")
    p.add_argument("--deneme", action="store_true", help="(eski bayrak; yeni her zaman yalniz taslaktir)")
    p.add_argument("--kod", default="", help="onay kodu: kullanici taslagi gorup 'evet' dedikten sonra")
    a = ap.parse_args()
    vault = vault_default()
    today = datetime.date.today()
    if a.cmd == "soru":
        q = next_question(load_config(), today)
        print(q[1] if q else "bugün soru yok")
    elif a.cmd == "cevap":
        save_answer(vault, a.key, a.text)
        print("profil güncellendi")
    elif a.cmd == "sorma":
        cfg = load_config()
        cfg.setdefault("profile", {})["no_questions"] = True
        save_config(cfg)
        print("tanışma soruları kapatıldı")
    elif a.cmd == "oneriler":
        p = refresh_proposal(vault, today)
        print(json.dumps(p, ensure_ascii=False, indent=1) if p else "kanıtlı öneri yok")
    elif a.cmd == "oneri-cevap":
        yes = a.cevap.lower() in ("evet", "e", "yes", "olur", "tamam")
        p = answer_proposal(a.id, yes)
        if yes and p.get("kind") == "hook":
            print(f"kur: munin hook ekle {p['template']}")
        elif yes and p.get("kind") == "skill":
            print("Skill taslağını oturumdaki adımlardan çıkar: munin skill yeni --ad ... --aciklama ... "
                  "--tetik ... --adim ... --dogrula ...; çıkan metni kullanıcıya göster; onaylarsa yazdırılan "
                  "`munin skill onayla ... --kod ...` komutunu çalıştır.")
            for ex in p.get("examples", []):
                print(f"  örnek istek: {ex}")
        elif yes and p.get("kind") == "skill-remove":
            print("kaldırıldı" if skill_remove(p["name"]) else "bulunamadı")
        else:
            print("tamam, bu desen bir daha önerilmeyecek")
    elif a.cmd == "ogrenilenler":
        print("\n".join(learned_this_week(vault, today)))
    elif a.cmd == "skill":
        name = a.ad or a.ad2
        if a.islem == "liste":
            ps = load_config().get("personal_skills") or {}
            for k, m in ps.items():
                print(f"- {k} (oluşturma {m.get('created')}, son kullanım {m.get('last_used') or '-'})")
            if not ps:
                print("kişisel skill yok")
        elif a.islem == "sil":
            print("silindi" if skill_remove(name) else "bulunamadı (yalnız Munin'in oluşturduğu skill'ler)")
        elif a.islem == "kullan":
            skill_used(name)
        elif a.islem == "onayla":
            ok, msg = skill_approve(name, a.kod)
            print(msg)
            return 0 if ok else 1
        elif a.islem == "dogrula":
            errs = validate_skill(Path(a.dosya).read_text(encoding="utf-8"))
            print("geçerli ✓" if not errs else "\n".join(errs))
            return 1 if errs else 0
        else:
            draft, errs, text, code = skill_new(name, a.aciklama, a.tetik, a.adim, a.dogrula)
            print(text)
            if errs:
                print("REDDEDİLDİ:\n- " + "\n- ".join(errs))
                return 1
            for w in skill_warnings(text):
                print(f"UYARI: {w}")
            print(f"\nTASLAK (kurulmadı): {draft}\nKullanıcıya YUKARIDAKİ METNİ göster. Açıkça onaylarsa: "
                  f"munin skill onayla {name} --kod {code}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
