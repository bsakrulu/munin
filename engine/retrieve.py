#!/usr/bin/env python3
"""munin retrieve: defter ve notlar uzerinde yerel BM25 indeksi. Bagimlilik yok.

Indekste iki tur belge var:
- Defter kayitlari (memory/ledger.jsonl, resolve() sonrasi aktif olanlar): her kayit tek blok.
- Notlar (notes/**/*.md, notes/tasks haric) basliga duyarli bloklara bolunur (passages.py);
  memory/kb ve memory/people dosyalari eskisi gibi tek belge.
memory/daily, memory/topics, memory/boards indekslenmez: hepsi defterden render ediliyor,
sonuclar cift cikar (daily ustelik unutulan/gecersiz kayitlari da tasiyabilir).

Tazelik: her dosyanin sha256'si indekste durur; yalniz hash'i degisen dosya yeniden bloklanir,
diskten silinen dosya indeksten duser. Indeks gecici dosyaya yazilip os.replace ile degistirilir.
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import passages  # noqa: E402
from common import KB, LEDGER, PEOPLE, REVIEWS, load_ledger, log, resolve, state_dir  # noqa: E402

MAX_DOCS = 8000
STEM = 6
STOP = set("""ve veya ile için gibi ama fakat çünkü daha çok az bir bu şu o ben sen biz siz
onlar var yok olan olarak sonra önce göre kadar the and for with that this from""".split())

INDEX_VERSION = 3                     # 3: not tarihi on-bilgiden once okunur
REPLACE_TRIES = 5
NOTES = "notes"
NOTE_SKIP = ("notes/tasks",)          # gorevler mdb FTS ile aranir (search_tasks)
RULES = "rules"                       # kural dosyalari (rules/*.md): `munin ara kural <terim>`
# `munin ara <tur> <terim>` kisayollari -> aranacak turler
KIND_ALIASES = {"ders": ("lesson",), "karar": ("decision",), "tercih": ("preference",),
                "kural": ("lesson", "preference", "kural"), "bug": ("bug",), "gorev": ("task",),
                "acik": ("open",), "not": ("not",), "profil": ("profile",)}
ARCHIVE = "notes/memory-archive"
ARCHIVE_WEIGHT = 0.7                  # arsiv notlari siralamada geri dussun
WHOLE = ((KB, "makale"), (PEOPLE, "varlık"))
# Cekimserlik: cok kelimeli sorguda en az 2 sorgu terimi ayni blokta gecmeli (tek kelimede 1)
# ve skor bu esigin ustunde olmali. Esik YALNIZ cok kelimeli sorguda uygulanir: tek kelimelik
# sorguda cok yaygin terimin (or. proje adi) idf'i dusuk, skoru esigin altinda kalir ama eslesme
# gercektir; terim geciyorsa en iyi sonuclar doner. Kalibrasyon: gercek vault kopyasi.
SCORE_FLOOR = 2.0
LABEL_NOTE = 240
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_STALE = re.compile(r"^\|\s*BAYAT\s*\|\s*`defter ([^`\s]+)`")
_REPORT = re.compile(r"^verify-(.+)-(\d{4}-\d{2}-\d{2})\.md$")


def fold(s: str) -> str:
    return (s or "").translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).lower()


def tokens(text: str):
    out = []
    for w in re.split(r"[^a-z0-9]+", fold(text)):
        if len(w) < 3 or w in STOP:
            continue
        out.append(w[:STEM])
    return out


def _tf(text: str):
    tf = {}
    for t in tokens(text):
        tf[t] = tf.get(t, 0) + 1
    return tf


# --- kaynaklar -------------------------------------------------------------------------------
def note_files(vault: Path):
    """{goreli_yol: (Path, tur)} — tur: 'not' (bloklanir) veya makale/varlik (tek belge)."""
    vault = Path(vault)
    out = {}
    root = vault / NOTES
    if root.is_dir():
        for p in root.rglob("*.md"):
            rel = p.relative_to(vault).as_posix()
            if any(rel == s or rel.startswith(s + "/") for s in NOTE_SKIP):
                continue
            out[rel] = (p, "not")
    rroot = vault / RULES
    if rroot.is_dir():
        for p in rroot.rglob("*.md"):
            out[p.relative_to(vault).as_posix()] = (p, "kural")
    for folder, kind in WHOLE:
        for p in (vault / folder).glob("*.md"):
            out[p.relative_to(vault).as_posix()] = (p, kind)
    return out


def _note_day(rel: str, meta: dict) -> str:
    """Notun kendi tarihi once (on-bilgi), yol tarihi sonra: arsiv kopyalari
    notes/memory-archive/<p>/<arsiv-gunu>/ altinda durur, o gun notun tarihi degildir."""
    for key in ("date", "day", "modified", "updated", "created"):
        m = _DATE.match(str(meta.get(key, "")))
        if m:
            return m.group(0)
    m = _DATE.search(rel)
    return m.group(0) if m else ""


def _file_entry(rel: str, raw: bytes, kind: str, sha: str):
    text = raw.decode("utf-8", errors="replace")
    stem = Path(rel).stem
    if kind not in ("not", "kural"):
        folder = rel.rsplit("/", 1)[0]
        tf = _tf(text[:2500])
        return {"sha": sha, "kind": kind, "day": "", "flag": "",
                "blocks": [{"id": f"{folder}/{stem}", "heading": "", "label": f"[[{stem}]]",
                            "tf": tf, "dl": sum(tf.values()) or 1}]}
    meta, body = passages.frontmatter(text)
    if meta.get("description"):
        body = meta["description"] + "\n\n" + body
    title = " ".join(re.split(r"[_\-\s]+", stem))
    blocks = []
    for i, b in enumerate(passages.split_blocks(body)):
        tf = _tf(f"{title} {b['heading']} {b['text']}")
        blocks.append({"id": f"{rel}#{i}", "heading": b["heading"],
                       "label": " ".join(b["text"].split())[:LABEL_NOTE],
                       "tf": tf, "dl": sum(tf.values()) or 1})
    return {"sha": sha, "kind": kind, "day": _note_day(rel, meta),
            "flag": "arşiv" if rel.startswith(ARCHIVE + "/") else "", "blocks": blocks}


def _ledger_docs(vault: Path):
    docs = []
    active, _, _, _ = resolve(load_ledger(vault))
    for r in active[-MAX_DOCS:]:
        tf = _tf(r.get("text", "") + " " + " ".join(r.get("tags", [])))
        docs.append({"id": r.get("id", ""), "kind": r.get("kind", "fact"),
                     "day": str(r.get("ts", ""))[:10], "label": r.get("text", "")[:300],
                     "tf": tf, "dl": sum(tf.values()) or 1})
    return docs


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


# --- indeks ----------------------------------------------------------------------------------
def _index_path(vault: Path) -> Path:
    return state_dir(vault) / "index.json"


def _read_index(vault: Path):
    try:
        idx = json.loads(_index_path(vault).read_text(encoding="utf-8"))
        if isinstance(idx, dict) and idx.get("v") == INDEX_VERSION:
            return idx
    except (OSError, ValueError):
        pass
    return None


def _save(vault: Path, idx) -> None:
    """Atomik yazim: gecici dosya + os.replace. Yarida olurse eski indeks yerinde kalir."""
    p = _index_path(vault)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(idx, f, ensure_ascii=False, separators=(",", ":"))
        for attempt in range(REPLACE_TRIES):
            try:
                os.replace(tmp, p)
                break
            except PermissionError:  # Windows: baska surec index.json'u acik tutuyor
                if attempt == REPLACE_TRIES - 1:
                    raise
                time.sleep(0.1 * (attempt + 1))
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def refresh(vault: Path, force: bool = False):
    """Indeksi diskle esitle; yalniz hash'i degisen dosyalari yeniden blokla."""
    vault = Path(vault)
    old = None if force else _read_index(vault)
    changed = old is None
    old = old or {"v": INDEX_VERSION, "ledger": {"sha": "", "docs": []}, "files": {}}

    try:
        lraw = (vault / LEDGER).read_bytes()
    except OSError:
        lraw = b""
    lsha = _sha(lraw)
    ledger = old["ledger"]
    if ledger.get("sha") != lsha:
        ledger = {"sha": lsha, "docs": _ledger_docs(vault)}
        changed = True

    files = {}
    old_files = old.get("files", {})
    for rel, (p, kind) in sorted(note_files(vault).items()):
        try:
            raw = p.read_bytes()
        except OSError:
            continue
        sha = _sha(raw)
        prev = old_files.get(rel)
        if prev and prev.get("sha") == sha and prev.get("kind") == kind:
            files[rel] = prev
            continue
        files[rel] = _file_entry(rel, raw, kind, sha)
        changed = True
    if set(files) != set(old_files):
        changed = True

    idx = {"v": INDEX_VERSION, "ledger": ledger, "files": files}
    if changed:
        if force:
            _save(vault, idx)
        else:
            try:
                _save(vault, idx)
            except OSError as e:  # arama yine bellekteki indeksle calissin
                log(vault, "retrieve", f"indeks yazilamadi: {e!r}")
    return idx


def build(vault: Path):
    """Sifirdan kur ve yaz (--rebuild). Yazim hatasi yukari cikar."""
    return refresh(vault, force=True)


def load_index(vault: Path):
    return refresh(vault)


def counts(idx):
    blocks = sum(len(f["blocks"]) for f in idx["files"].values())
    terms = set()
    for d in idx["ledger"]["docs"]:
        terms.update(d["tf"])
    for f in idx["files"].values():
        for b in f["blocks"]:
            terms.update(b["tf"])
    return {"ledger": len(idx["ledger"]["docs"]), "files": len(idx["files"]),
            "blocks": blocks, "terms": len(terms)}


# --- bayat isareti ---------------------------------------------------------------------------
def stale_ids(vault: Path):
    """Her projenin EN YENI verify raporunda BAYAT cikan defter kayitlari: {id: rapor_tarihi}."""
    newest = {}
    d = Path(vault) / REVIEWS
    if not d.is_dir():
        return {}
    for p in d.glob("verify-*.md"):
        m = _REPORT.match(p.name)
        if m and (m.group(1) not in newest or m.group(2) > newest[m.group(1)][0]):
            newest[m.group(1)] = (m.group(2), p)
    out = {}
    for day, p in newest.values():
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ln in lines:
            m = _STALE.match(ln)
            if m:
                out[m.group(1)] = max(day, out.get(m.group(1), ""))
    return out


# --- arama -----------------------------------------------------------------------------------
def search(vault: Path, query: str, k: int = 5, ledger_only: bool = False, kinds=None):
    """[{id, kind, day, label, score, heading, flag, source[, stale_report]}].

    id: defter kaydi icin kayit id'si; not blogu icin '<yol>#<n>'; kb/people icin eski bicim.
    kind: defter turu, 'not', 'makale' veya 'varlık'. flag: '', 'arşiv' veya 'bayat'.
    Kaynak basina en iyi blok doner. Esik altinda bos liste (cekimserlik).
    ledger_only: yalniz defter kayitlari (forget.py gibi kayit id'si bekleyen okuyucular icin).
    kinds: yalniz bu turler (or. ("lesson",)); None = hepsi.
    """
    q = set(tokens(query))
    if not q:
        return []
    need = 2 if len(q) >= 2 else 1
    idx = load_index(vault)
    docs = []  # (blok, kaynak, kind, day, flag)
    for d in idx["ledger"]["docs"]:
        docs.append((d, LEDGER, d["kind"], d["day"], ""))
    for rel, f in ([] if ledger_only else idx["files"].items()):
        for b in f["blocks"]:
            docs.append((b, rel, f["kind"], f["day"], f["flag"]))
    if kinds:
        docs = [d for d in docs if d[2] in kinds]
    if not docs:
        return []
    N = len(docs)
    avgdl = sum(d[0]["dl"] for d in docs) / N or 1.0
    df = {t: 0 for t in q}
    for d in docs:
        tf = d[0]["tf"]
        for t in q:
            if t in tf:
                df[t] += 1
    idf = {t: math.log(1 + (N - n + 0.5) / (n + 0.5)) for t, n in df.items() if n}
    if len(idf) < need:
        return []
    k1, b = 1.4, 0.72
    best = {}
    for blk, src, kind, day, flag in docs:
        tf = blk["tf"]
        s, matched = 0.0, 0
        for t, w in idf.items():
            c = tf.get(t)
            if c:
                matched += 1
                s += w * (c * (k1 + 1)) / (c + k1 * (1 - b + b * (blk["dl"] / avgdl)))
        if matched < need:
            continue
        if flag == "arşiv":
            s *= ARCHIVE_WEIGHT
        if need > 1 and s < SCORE_FLOOR:
            continue
        key = blk["id"] if src == LEDGER else src
        if key not in best or s > best[key][0]:
            best[key] = (s, blk, src, kind, day, flag)
    ranked, seen = [], set()
    for item in sorted(best.values(), key=lambda x: -x[0]):
        sig = (item[1].get("heading", ""), item[1]["label"])
        if sig in seen:  # ayni not iki klasore kopyalanmis: bir kez goster
            continue
        seen.add(sig)
        ranked.append(item)
        if len(ranked) >= k:
            break
    stale = stale_ids(vault) if ranked else {}
    out = []
    for s, blk, src, kind, day, flag in ranked:
        h = {"id": blk["id"], "kind": kind, "day": day, "label": blk["label"],
             "score": round(s, 3), "heading": blk.get("heading", ""), "flag": flag,
             "source": src}
        if src == LEDGER and blk["id"] in stale:
            h["flag"] = "bayat"
            h["stale_report"] = stale[blk["id"]]
        out.append(h)
    return out


def search_tasks(vault: Path, query: str, k: int):
    """Gorev/mesaj veritabaninda tam metin arama (tasks.py). DB yoksa ya da bozuksa bos."""
    try:
        import mdb
        if not mdb.db_path(vault).is_file():
            return []
        con = mdb.connect(vault)
        try:
            return mdb.search(con, query, k)
        finally:
            mdb.close_all()
    except Exception as e:  # arama asla patlamasin; defter sonucu yine gelir
        log(vault, "retrieve", f"gorev arama hata: {e!r}")
        return []


def tag(h) -> str:
    if h.get("flag") == "bayat":
        return f"[bayat, rapor {h.get('stale_report', '?')}] "
    return f"[{h['flag']}] " if h.get("flag") else ""


def line(h) -> str:
    """CLI satiri: skor tur tarih [etiket] baslik yolu — metin (not ise yol)."""
    if h["kind"] in ("not", "kural"):
        head = f"{h['heading']} — " if h.get("heading") else ""
        body = f"{head}{h['label'][:160]}  ({h['source']})"
    else:
        body = h["label"]
    return f"{h['score']:>6}  {h['kind']:8} {h['day'] or '-':10} {tag(h)}{body}"


def hook_line(h) -> str:
    meta = ", ".join(x for x in (h["kind"], h["day"], h.get("flag", "")) if x)
    if h["kind"] == "not":
        head = f"{h['heading']} — " if h.get("heading") else ""
        return f"- ({meta}) {head}{h['label'][:160]} ({h['source']})"
    return f"- ({meta}) {h['label']}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", required=True)
    ap.add_argument("--query", default="")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--hook", action="store_true", help="kancaya uygun kisa cikti")
    ap.add_argument("--kind", default="", help="ders|karar|kural|tercih|bug|gorev|acik|not")
    a = ap.parse_args()
    vault = Path(a.vault).expanduser().resolve()
    if a.rebuild:
        try:
            c = counts(build(vault))
        except OSError as e:  # or. Windows'ta index.json baska surecte acik
            log(vault, "retrieve", f"--rebuild indeks yazilamadi: {e!r}")
            print(f"indeks yazilamadi: {e} (eski indeks yerinde; biraz sonra tekrar dene)")
            return 1
        print(f"indeks: {c['ledger'] + c['blocks']} belge ({c['ledger']} defter, "
              f"{c['blocks']} not bloğu / {c['files']} dosya), {c['terms']} terim")
        return 0
    if not a.query.strip():
        return 0
    kinds = KIND_ALIASES.get(a.kind.strip().lower()) if a.kind else None
    if a.kind and not kinds:
        kinds = (a.kind.strip().lower(),)
    hits = search(vault, a.query, a.k, kinds=kinds)
    if kinds:
        if not hits:
            print(f"eşleşme yok ({a.kind}: bu konuda kayıt yok; başka kelimeyle dene)")
        for h in hits:
            print(line(h) + (f"  `{h['id']}`" if h["source"] == LEDGER else ""))
        return 0
    if a.hook:
        if hits:
            print("[Hafıza: bu mesajla ilgili kayıtlar]\n" + "\n".join(hook_line(h) for h in hits))
        return 0
    task_hits = search_tasks(vault, a.query, a.k)
    if task_hits:
        print("# Görevler / mesajlar (data/munin.db)")
        for h in task_hits:
            print(f"  {h['kind']:10} {h['day']:10} {h['project'] or '-':12} {h['snip']}  ({h['ref']})")
        print("# Defter ve notlar")
    if not hits:
        print("eşleşme yok (defter ve notlarda yeterli terim eşleşmesi yok)")
        return 0
    for h in hits:
        print(line(h))
    return 0


if __name__ == "__main__":
    sys.exit(main())
