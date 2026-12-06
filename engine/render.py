#!/usr/bin/env python3
"""munin render: defterden gunluk notlar, acik uc listesi ve indeksleri uretir."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (BOARD_KINDS, CONTENT_KINDS, DAILY, by_day, load_ledger, log, resolve, vault_arg,
                    write_derived)

# Sisme siniri: turetilmis dosyalar defter buyudukce sismesin.
# Canli dosya kisa kalir; her basligin tam metni memory/topics/<proje>/<baslik>.md icinde; sifir token.
TOPIC_RECENT_DAYS = 90      # bu kadar gundur hareketsiz baslik arsive
TOPIC_MAX_HEADS = 25        # canli dosyada en fazla baslik
TOPIC_ROWS = 4              # baslik basina canli satir

TEXT_CAP = 220              # satir metni kirpma
OPEN_RECENT_DAYS = 60       # bundan eski acik uclar ayri dosyada
DAILY_KEEP_DAYS = 60        # gun notu: yalniz son 60 gun yeniden cizilir; eskisi maintain.py ile aylik arsivde


def clip(text, n: int = TEXT_CAP) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def age_days(ts) -> int:
    import datetime as _dt
    try:
        return (_dt.date.today() - _dt.date.fromisoformat(str(ts)[:10])).days
    except ValueError:
        return 0

LABELS = [("lesson", "Dersler"), ("profile", "Profil gozlemleri"), ("decision", "Kararlar"), ("task", "Acilan gorevler"), ("bug", "Acilan buglar"),
          ("open", "Acik uclar"), ("fact", "Olgular"), ("preference", "Tercihler"),
          ("event", "Olaylar")]


def bullet(rec: dict) -> str:
    when = str(rec.get("ts", ""))[11:16]
    tags = " ".join(f"[[{t}]]" for t in rec.get("tags", []))
    conf = "" if rec.get("conf") == "high" else f" ({rec.get('conf')})"
    where = ""
    if rec.get("kind") in BOARD_KINDS:
        where = f" [[{rec.get('project','genel')}]]/{rec.get('prio','p2')}"
        tags = ""
    return f"- `{when}`{conf}{where} {rec.get('text','')} {tags} ^{rec.get('id','')}".rstrip()


def render_day(vault: Path, day: str, recs) -> None:
    body = []
    for kind, label in LABELS:
        rows = [bullet(r) for r in recs if r.get("kind") == kind]
        if rows:
            body.append(f"## {label}\n" + "\n".join(rows))
    sources = sorted({r.get("src", "session") for r in recs})
    body.append(f"---\nKaynak: {', '.join(sources)} · {len(recs)} kayit")
    write_derived(Path(vault) / DAILY / f"{day}.md", day, "\n\n".join(body))


def render_open_loops(vault: Path, active) -> int:
    allopen = sorted((r for r in active if r.get("kind") == "open"),
                     key=lambda r: str(r.get("ts", "")))
    opens = [r for r in allopen if age_days(r.get("ts", "")) <= OPEN_RECENT_DAYS]
    old = [r for r in allopen if age_days(r.get("ts", "")) > OPEN_RECENT_DAYS]
    if old:
        old_body = (f"Kapanmamis ama {OPEN_RECENT_DAYS} gunden eski acik uclar. Biri bittiyse kapat, "
                    "is degilse `munin unut`.\n\n" + "\n".join(
                        f"- {clip(r.get('text', ''))} `{r.get('id', '')}` ({str(r.get('ts', ''))[:10]})"
                        for r in old) + "\n")
    else:
        old_body = "Eski acik uc yok.\n"
    write_derived(Path(vault) / "memory/open-loops-eski.md", "Eski acik uclar", old_body)
    if not opens:
        body = "Acik uc yok. Nadir ve guzel bir durum.\n"
    else:
        rows = []
        for r in opens:
            day = str(r.get("ts", ""))[:10]
            age = ""
            try:
                import datetime as _dt
                d = _dt.date.fromisoformat(day)
                n = (_dt.date.today() - d).days
                age = f" · {n} gundur acik" if n > 1 else ""
            except ValueError:
                pass
            tags = " ".join(f"[[{t}]]" for t in r.get("tags", []))
            rows.append(f"- {clip(r.get('text',''))} — [[{DAILY}/{day}|{day}]]{age} {tags}".rstrip())
        body = ("Bunlar kapanmamis isler. Kapandiginda munin deftere `close` kaydi yazar,\n"
                "bu liste kendiliginden kuculur.\n\n" + "\n".join(rows) + "\n")
    if old:
        body += f"\n{len(old)} eski acik uc ({OPEN_RECENT_DAYS}+ gun): [[memory/open-loops-eski]]\n"
    write_derived(Path(vault) / "memory/open-loops.md", "Acik uclar", body)
    return len(opens)


def render_preferences(vault: Path, active) -> int:
    """Tercihler her mesajda degil, her oturumda gecerlidir."""
    prefs = [r for r in active if r.get("kind") == "preference"]
    prefs.sort(key=lambda r: str(r.get("ts", "")))
    if not prefs:
        body = "Henuz kayitli tercih yok.\n"
    else:
        body = ("Kullanicinin kendi agziyla soyledigi kalici tercihler. Yanlis olani kaldirmak icin\n"
                "`munin unut`.\n\n" + "\n".join(
                    f"- {r.get('text','')} `{r.get('id','')}` ({str(r.get('ts',''))[:10]})"
                    for r in prefs) + "\n")
    write_derived(Path(vault) / "memory/preferences.md", "Tercihler", body)
    return len(prefs)


def render_topics(vault: Path, records) -> int:
    """Proje basina BASLIK BASLIK konu indeksi: "bu projede bu konuda ne demisiz"."""
    active, _, _, _ = resolve(records)
    # Proje alani artik her kayit turunde olabilir (2026-11-04); sadece pano turleri degil.
    projects = sorted({r.get("project") for r in records if r.get("project")})
    labels = dict(LABELS)
    written = 0
    for project in projects or ["genel"]:
        mine = [r for r in active
                if r.get("project") == project or project in (r.get("tags") or [])]
        if not mine:
            continue
        topics = {}
        for r in mine:
            keys = [t for t in (r.get("tags") or []) if t != project] or ["basliksiz"]
            for k in keys:
                topics.setdefault(k, []).append(r)
        order = sorted(topics.items(),
                       key=lambda kv: max(str(r.get("ts", "")) for r in kv[1]), reverse=True)
        live, arch = [], []
        for i, kv in enumerate(order):
            last = max(str(r.get("ts", "")) for r in kv[1])
            fresh = i < TOPIC_MAX_HEADS and age_days(last) <= TOPIC_RECENT_DAYS
            (live if fresh else arch).append(kv)
        if not live and arch:            # tamamen eski proje: en yeni 5 baslik canli kalsin
            live, arch = arch[:5], arch[5:]

        def section(topic, rows, n):
            last = max(str(r.get("ts", ""))[:10] for r in rows)
            out = [f"## {topic}\n_{len(rows)} kayit · son: {last}_\n"]
            for r in sorted(rows, key=lambda x: str(x.get("ts", "")), reverse=True)[:n]:
                out.append(f"- {labels.get(r['kind'], r['kind'])} "
                           f"({str(r.get('ts',''))[:10]}): {clip(r.get('text',''))} `{r['id']}`")
            out.append("")
            return out

        body = [f"Konu basliklari (son {TOPIC_RECENT_DAYS} gun, en fazla {TOPIC_MAX_HEADS} baslik, "
                f"baslik basina {TOPIC_ROWS} kayit, metin kirpik). Basligin tam metni: "
                f"memory/topics/{project}/<baslik>.md\n"]
        for topic, rows in live:
            body += section(topic, rows, TOPIC_ROWS)
        # Kayip yok: her basligin TAM metni kendi dosyasinda (memory/topics/<proje>/<baslik>.md).
        tdir = Path(vault) / "memory/topics" / project
        if tdir.is_dir():   # unutulan/kapanan basliklarin eski dosyasi kalmasin (gizlilik)
            for old in tdir.glob("*.md"):
                if old.stem not in topics:
                    old.unlink()
        for topic, rows in order:
            full = [f"{project} / {topic}: bu basliktaki butun aktif kayitlar, tam metin, yeniden eskiye.\n"]
            for r in sorted(rows, key=lambda x: str(x.get("ts", "")), reverse=True):
                full.append(f"- {labels.get(r['kind'], r['kind'])} ({str(r.get('ts',''))[:10]}): "
                            f"{r.get('text','')} `{r['id']}`")
            write_derived(tdir / f"{topic}.md", f"{project} / {topic}", "\n".join(full) + "\n",
                          {"type": "topic", "project": project}, vault=vault)
        if arch:
            names = ", ".join(f"[[memory/topics/{project}/{t}|{t}]]" for t, _ in arch[:40])
            body.append(f"---\n{len(arch)} eski baslik (tam metin kendi dosyasinda): {names}"
                        + (" …" if len(arch) > 40 else ""))
        write_derived(Path(vault) / "memory/topics" / f"{project}.md",
                      f"{project} konulari", "\n".join(body),
                      {"type": "topics", "project": project})
        written += 1
    idx = ["| Proje | Konu basliklari |", "| --- | --- |"]
    for project in projects:
        f = Path(vault) / "memory/topics" / f"{project}.md"
        heads = []
        if f.is_file():
            heads = [l[3:].strip() for l in f.read_text(encoding="utf-8").splitlines()
                     if l.startswith("## ")][:12]
        idx.append(f"| [[{project}]] | " + (", ".join(heads) or "—") + " |")
    write_derived(Path(vault) / "memory/topics/index.md", "Konular",
                  "\n".join(idx) if projects else "Henuz konu indeksi yok.\n")
    return written


def render_boards(vault: Path, records) -> int:
    """Proje panolarini cizer. Model cagrisi YOK: tamamen defterden, sifir token."""
    import board
    return board.render_all(vault, records)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default="")
    ap.add_argument("--days", nargs="*", help="sadece bu gunleri render et")
    ap.add_argument("--all-days", action="store_true", help="eski gunleri de ciz (arsivlenmis olsa da)")
    a = ap.parse_args()
    vault = vault_arg(a.vault)
    recs = load_ledger(vault)
    active, sup, forg, closed = resolve(recs)
    groups = by_day([r for r in recs
                     if r.get("kind") in CONTENT_KINDS and r.get("id") not in forg])
    wanted = a.days if a.days else sorted(d for d in groups
                                          if a.all_days or age_days(d) <= DAILY_KEEP_DAYS)
    for day in wanted:
        if day in groups:
            render_day(vault, day, groups[day])
    n_open = render_open_loops(vault, active)
    n_pref = render_preferences(vault, active)
    n_board = render_boards(vault, recs)
    n_topic = render_topics(vault, recs)
    log(vault, "render", f"{len(wanted)} gun, {n_open} acik uc, {n_pref} tercih, "
                         f"{n_board} pano, {n_topic} konu indeksi, "
                         f"{len(sup)} gecersiz, {len(forg)} unutulmus")
    return 0


if __name__ == "__main__":
    sys.exit(main())
