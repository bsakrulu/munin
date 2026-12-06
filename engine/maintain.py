#!/usr/bin/env python3
"""munin maintain: otomatik bakim. MODEL CAGRISI YOK, deterministik.

Amac: ayni dosyalar sonsuza kadar buyumesin, oturuma giden metin kucuk kalsin.
  1. render: defterden panolar/konular/acik uclar/tercihler (son 60 gunun gun notlari).
  2. tavanlar: her turetilmis canli dosya kendi boyut tavaninin altinda kalir; tasan "## " bolumleri
     tarihli arsive (<klasor>/arsiv/<ad>-YYYY-MM.md) gider, arsivde ayni bolum iki kez yazilmaz.
  3. gun notlari ve gorev gorunumleri: 60 gunden eski gun dosyalari aylik arsive birlesir.
  4. dersler: neredeyse ayni dersler tekillesir (eskisi `supersede`), celiski adaylari raporlanir.
  5. gunluk dosyasi (munin.log) ve kuyruk dosyasi kirpilir.
  6. paket onerisi: son gorevlerde bir paketin konusu geciyorsa bir kez onerilir.
  7. surum: gunde en fazla bir kez son surume bakar (3 sn); ayni ana surumse kendiliginden gunceller,
     olmazsa geri alir ve oturum basinda bir kez soyler (updater.auto; auto_check/auto_update ayarlari).
Tetik: SessionStart (gunde en fazla bir kez, arka planda), saatlik is, doktor, `munin bakim`.
"""

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (append_records, load_config, load_ledger, log, munin_home, resolve,  # noqa: E402
                    state_dir, state_get, state_set, vault_arg, write_derived)

# Boyut tavanlari (bayt). Desen vault'a goredir.
CAPS = {
    "memory/topics/*.md": 30_000,
    "memory/topics/*/*.md": 60_000,     # baslik basina tam metin dosyasi
    "memory/boards/*.md": 30_000,
    "memory/open-loops.md": 20_000,
    "memory/open-loops-eski.md": 30_000,
    "memory/preferences.md": 15_000,
    "memory/lessons.md": 20_000,
}
DAY_DIRS = {"memory/daily": 60, "memory/tasks": 60}   # klasor -> canli tutulan gun
LOG_MAX = 1_000_000
LOG_KEEP_LINES = 3000
QUEUE_KEEP_DAYS = 60
LESSON_DUP = 0.8          # kelime benzerligi (Jaccard) >= bu: ayni ders
LESSON_CONFLICT = 0.45    # bu kadar benzer + biri olumsuz digeri degil: celiski adayi
NEG = re.compile(r"\b(degil|yapma|etme|kullanma|asla|hicbir|yasak|never|not|dont|don't|avoid|no)\b")
PACK_HINTS = {
    "fabric": re.compile(r"\b(fabric|power ?bi|dax|lakehouse|onelake|warehouse|semantic model)\b", re.I),
    "pr-kontrol": re.compile(r"\b(pull request|gh pr|code review|pr ac|pr'?i)\b", re.I),
    "guvenli-komut": re.compile(r"\b(kubectl|helm|terraform|prod(uction)? (db|ortam))\b", re.I),
}
_DAY_FILE = re.compile(r"^(\d{4}-\d{2})-\d{2}\.md$")


def _fold(s: str) -> str:
    return (s or "").translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).lower()


def words(text: str) -> set:
    return {w[:6] for w in re.split(r"[^a-z0-9']+", _fold(text)) if len(w) >= 3}


def jaccard(a: str, b: str) -> float:
    x, y = words(a), words(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def negative(text: str) -> bool:
    return bool(NEG.search(_fold(text)))


# --- 2. tavanlar -------------------------------------------------------------------------------
def split_sections(text: str):
    """(bas, [bolum, ...]); bolum '## ' ile baslar. Bolum yoksa butun metin bastir."""
    parts = re.split(r"(?m)^(?=## )", text)
    head = parts[0]
    return head, [p for p in parts[1:] if p.strip()]


def cap_file(path: Path, cap: int, today: datetime.date = None) -> int:
    """Dosya tavani asarsa sondaki bolumleri arsive tasir. -> tasinan bolum sayisi."""
    today = today or datetime.date.today()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return 0
    if len(text.encode("utf-8")) <= cap:
        return 0
    head, secs = split_sections(text)
    archive = path.parent / "arsiv" / f"{path.stem}-{today:%Y-%m}.md"
    note_room = 300
    keep, size = [], len(head.encode("utf-8")) + note_room
    for s in secs:
        n = len(s.encode("utf-8"))
        if size + n > cap and keep:
            break
        keep.append(s)
        size += n
    moved = secs[len(keep):]
    if not moved:
        # Tek dev bolum ya da bolumsuz dosya: satir satir kirp, kalan arsive.
        lines = text.splitlines(keepends=True)
        out, size = [], note_room
        for ln in lines:
            if size + len(ln.encode("utf-8")) > cap:
                break
            out.append(ln)
            size += len(ln.encode("utf-8"))
        moved = ["## (kirpilan satirlar)\n" + "".join(lines[len(out):])]
        head, keep = "".join(out), []
    archive.parent.mkdir(parents=True, exist_ok=True)
    old = archive.read_text(encoding="utf-8") if archive.is_file() else (
        f"# {path.stem} arsivi {today:%Y-%m}\n\n_Canli dosyanin tavanini asan bolumler._\n")
    known = {ln.strip() for ln in old.splitlines() if ln.strip()}
    add = []
    for sec in moved:
        sl = sec.splitlines()
        # Satir bazinda tekil: ayni kayit satiri arsive ikinci kez yazilmaz (her gun tekrar tasinsa da).
        fresh = [ln for ln in sl[1:] if ln.strip() and ln.strip() not in known and not ln.startswith("_")]
        if fresh:
            add.append(sl[0])
            add += fresh
            known.update(ln.strip() for ln in fresh)
    if add:
        archive.write_text(old.rstrip() + "\n\n" + "\n".join(add) + "\n", encoding="utf-8", newline="\n")
    rel = archive.relative_to(path.parent).as_posix()
    body = head + "".join(keep)
    body = body.rstrip() + f"\n\n---\n{len(moved)} eski bolum arsivde: [[{rel}]]\n"
    path.write_text(body, encoding="utf-8", newline="\n")
    return len(moved)


def apply_caps(vault: Path, caps: dict = None) -> dict:
    out = {}
    for pattern, cap in (caps or CAPS).items():
        for f in sorted(Path(vault).glob(pattern)):
            if f.is_file() and "arsiv" not in f.parts:
                n = cap_file(f, cap)
                if n:
                    out[f.relative_to(vault).as_posix()] = n
    return out


# --- 3. gun dosyalari ---------------------------------------------------------------------------
def roll_days(vault: Path, folder: str, keep_days: int, today: datetime.date = None) -> int:
    """keep_days'ten eski YYYY-MM-DD.md dosyalarini arsiv/YYYY-MM.md'ye ekler ve siler."""
    today = today or datetime.date.today()
    d = Path(vault) / folder
    if not d.is_dir():
        return 0
    moved = 0
    for f in sorted(d.glob("*.md")):
        m = _DAY_FILE.match(f.name)
        if not m:
            continue
        try:
            day = datetime.date.fromisoformat(f.stem)
        except ValueError:
            continue
        if (today - day).days <= keep_days:
            continue
        arch = d / "arsiv" / f"{m.group(1)}.md"
        arch.parent.mkdir(parents=True, exist_ok=True)
        old = arch.read_text(encoding="utf-8") if arch.is_file() else f"# {folder} {m.group(1)}\n"
        marker = f"\n## {f.stem}\n"
        if marker not in old:
            body = f.read_text(encoding="utf-8", errors="replace")
            body = re.sub(r"\A---\n.*?\n---\n", "", body, flags=re.S).strip()
            old = old.rstrip() + "\n" + marker + body + "\n"
            arch.write_text(old, encoding="utf-8", newline="\n")
        f.unlink()
        moved += 1
    return moved


# --- 4. dersler ---------------------------------------------------------------------------------
def lesson_hygiene(vault: Path, records=None, write: bool = True) -> dict:
    """Ayni projede neredeyse ayni dersleri tekillestir; celiski adaylarini raporla."""
    records = load_ledger(vault) if records is None else records
    active, _, _, _ = resolve(records)
    lessons = sorted((r for r in active if r.get("kind") == "lesson"), key=lambda r: str(r.get("ts", "")))
    dup_targets, conflicts = [], []
    gone = set()
    for i, a in enumerate(lessons):
        if a["id"] in gone:
            continue
        for b in lessons[i + 1:]:
            if b["id"] in gone or (a.get("project") or "genel") != (b.get("project") or "genel"):
                continue
            sim = jaccard(a.get("text", ""), b.get("text", ""))
            if sim >= LESSON_DUP and negative(a["text"]) == negative(b["text"]):
                dup_targets.append(a["id"])        # eskisi gider, yenisi kalir
                gone.add(a["id"])
                break
            if sim >= LESSON_CONFLICT and negative(a["text"]) != negative(b["text"]):
                conflicts.append((a, b, round(sim, 2)))
    if write and dup_targets:
        append_records(vault, [{"kind": "supersede", "targets": dup_targets, "by": "maintain",
                                "reason": "neredeyse ayni ders (kelime benzerligi)"}], dedupe=False)
    if write:
        rows = [f"- `{a['id']}` {a['text'][:160]}\n  ↔ `{b['id']}` {b['text'][:160]} (benzerlik {s})"
                for a, b, s in conflicts]
        write_derived(Path(vault) / "memory/reviews/ders-celiskileri.md", "Ders celiski adaylari",
                      ("Ayni projede birbirine benzeyen ama biri olumsuz (yapma/degil) olan dersler.\n"
                       "Hangisi gecerli, kullaniciya sor; gecersizi `munin unut` ile kaldir.\n\n"
                       + ("\n".join(rows) if rows else "Celiski adayi yok.\n")), vault=vault)
    return {"tekillesen": len(dup_targets), "celiski": len(conflicts)}


def render_lessons(vault: Path, records=None) -> int:
    """memory/lessons.md: proje basina dersler (aramaya alternatif; tavanli)."""
    records = load_ledger(vault) if records is None else records
    active, _, _, _ = resolve(records)
    lessons = [r for r in active if r.get("kind") == "lesson"]
    by = {}
    for r in sorted(lessons, key=lambda r: str(r.get("ts", "")), reverse=True):
        by.setdefault(r.get("project") or "genel", []).append(r)
    body = ["Dersler: bir daha ayni hatayi yapmamak icin. Arama: `munin ara ders <konu>`.\n"]
    for proj, rows in sorted(by.items()):
        body.append(f"## {proj}")
        body += [f"- ({str(r.get('ts',''))[:10]}) {r.get('text','')} `{r['id']}`" for r in rows]
        body.append("")
    write_derived(Path(vault) / "memory/lessons.md", "Dersler",
                  "\n".join(body) if lessons else "Henuz ders yok.\n", vault=vault)
    return len(lessons)


# --- 5. gunluk ve kuyruk ------------------------------------------------------------------------
def trim_log(vault: Path) -> bool:
    p = state_dir(vault) / "munin.log"
    try:
        if p.stat().st_size <= LOG_MAX:
            return False
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_KEEP_LINES:]
        p.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return True
    except OSError:
        return False


def compact_queue(vault: Path, today: datetime.date = None) -> int:
    """Eski done/skip kayitlari yalniz durum + okunan olay sayisini tutar (tekrar kuyruga girmesin)."""
    today = today or datetime.date.today()
    p = state_dir(vault) / "queue.json"
    try:
        q = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    n = 0
    for sid, v in q.items():
        if v.get("status") not in ("done", "skip") or "transcript" not in v:
            continue
        try:
            done = datetime.date.fromisoformat(str(v.get("done_at", ""))[:10])
        except ValueError:
            continue
        if (today - done).days > QUEUE_KEEP_DAYS:
            q[sid] = {k: v[k] for k in ("status", "done_events", "done_at", "project") if k in v}
            n += 1
    if n:
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(q, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        os.replace(tmp, p)
    return n


# --- 6. paket onerisi ---------------------------------------------------------------------------
def suggest_pack(vault: Path, cfg: dict = None, texts=None) -> str:
    """Son 7 gunun isteklerinde bir paketin konusu geciyorsa ve paket kurulu/reddedilmis/onerilmis
    degilse adini dondurur ve config'e 'pending_suggestion' yazar."""
    cfg = load_config() if cfg is None else cfg
    have = set(cfg.get("packs") or []) | set(cfg.get("declined_packs") or []) | set(
        cfg.get("suggested_packs") or [])
    if cfg.get("pending_suggestion"):
        return ""
    if texts is None:
        texts = []
        try:
            import mdb
            if mdb.db_path(vault).is_file():
                con = mdb.connect(vault)
                since = (datetime.datetime.now() - datetime.timedelta(days=7)).isoformat()
                texts = [r[0] for r in con.execute("SELECT text FROM prompts WHERE ts>=? LIMIT 500",
                                                   (since,))]
                mdb.close_all()
        except Exception:
            texts = []
    blob = "\n".join(t[:2000] for t in texts)
    for pack, rx in PACK_HINTS.items():
        if pack in have:
            continue
        if len(rx.findall(blob)) >= 3:
            cfg_path = munin_home() / "config.json"
            try:
                full = json.loads(cfg_path.read_text(encoding="utf-8"))
                full["pending_suggestion"] = pack
                cfg_path.write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
            except (OSError, ValueError):
                return ""
            return pack
    return ""


# --- ana ----------------------------------------------------------------------------------------
def run(vault: Path, render: bool = True, update_check: bool = True) -> dict:
    vault = Path(vault).resolve()
    out = {}
    if render:
        import render as render_mod
        try:
            argv = sys.argv
            sys.argv = ["render.py", "--vault", str(vault)]
            render_mod.main()
        finally:
            sys.argv = argv
    recs = load_ledger(vault)
    out["dersler"] = lesson_hygiene(vault, recs)
    if out["dersler"]["tekillesen"]:
        recs = load_ledger(vault)
    render_lessons(vault, recs)
    out["tavan"] = apply_caps(vault)
    out["gun_arsivi"] = {f: roll_days(vault, f, k) for f, k in DAY_DIRS.items()}
    out["log_kirpildi"] = trim_log(vault)
    out["kuyruk_sikisti"] = compact_queue(vault)
    out["paket_onerisi"] = suggest_pack(vault)
    try:
        import munin_profile
        out["kisisel_oneri"] = (munin_profile.refresh_proposal(vault) or {}).get("id", "")
    except Exception as e:  # bakim asla patlamasin
        out["kisisel_oneri"] = f"hata: {e!r}"[:80]
    state_set(vault, "maintain_day", datetime.date.today().isoformat())
    if update_check:      # en sonda: bakim isi guncellemeyi beklemez; hata bakimi bozmaz
        try:
            import updater
            out["surum"] = updater.auto(vault).get("status", "")
        except Exception as e:
            out["surum"] = f"hata: {e!r}"[:80]
    log(vault, "maintain", json.dumps(out, ensure_ascii=False))
    return out


def due(vault: Path) -> bool:
    return state_get(vault, "maintain_day") != datetime.date.today().isoformat()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vault", default="")
    ap.add_argument("--if-due", action="store_true", help="bugun calistiysa hicbir sey yapma")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--no-update-check", action="store_true", help="surum kontrolu yapma")
    a = ap.parse_args()
    vault = vault_arg(a.vault)
    if a.if_due and not due(vault):
        return 0
    print(json.dumps(run(vault, render=not a.no_render, update_check=not a.no_update_check), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
