#!/usr/bin/env python3
"""munin board: proje panolari. Tamamen defterden turetilir, model cagrisi ve token yok."""

import argparse
import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (BOARD_KINDS, DONE_STATUSES, KIND_ALIASES, PRIOS, STATUSES, append_records,
                    board_state, load_ledger, log, slugify, validate_record, vault_arg, write_derived)

DONE_SHOW_DAYS = 30     # panoda bitenler: yalniz son 30 gunde kapananlar (sisme siniri)

PRIO_LABEL = {"p0": "🔴 p0 acil", "p1": "🟠 p1 bu hafta", "p2": "🟡 p2 normal", "p3": "⚪ p3 bir gün"}
STATUS_LABEL = {"todo": "Bekliyor", "doing": "Devam", "blocked": "Tıkalı",
                "done": "Bitti", "wontfix": "Yapılmayacak"}


def bar(done: int, total: int, width: int = 20) -> str:
    if total <= 0:
        return "—"
    filled = round(width * done / total)
    return "█" * filled + "░" * (width - filled) + f" %{round(100 * done / total)}"


def age_days(ts: str) -> int:
    try:
        d = datetime.date.fromisoformat(str(ts)[:10])
        return (datetime.date.today() - d).days
    except ValueError:
        return 0


def closed_at(records) -> dict:
    """id -> kapanis zamani (son done/wontfix/close kontrol kaydinin ts'i)."""
    out = {}
    for r in sorted(records, key=lambda x: str(x.get("ts", ""))):
        if r.get("kind") == "close" or (r.get("kind") == "state" and r.get("status") in DONE_STATUSES):
            for t in r.get("targets", []):
                out[t] = str(r.get("ts", ""))
    return out


def collect(records):
    """proje -> [(kayit, durum, oncelik)]. Son 30 gunden once bitenler panoya girmez."""
    states = board_state(records)
    closed = closed_at(records)
    forgotten = {t for r in records if r.get("kind") == "forget" for t in r.get("targets", [])}
    projects = {}
    for r in records:
        if r.get("kind") not in BOARD_KINDS or r.get("id") in forgotten:
            continue
        st, pr = states.get(r["id"], (r.get("status", "todo"), r.get("prio", "p2")))
        if st in DONE_STATUSES and age_days(closed.get(r["id"], r.get("ts", ""))) > DONE_SHOW_DAYS:
            continue
        projects.setdefault(r.get("project", "genel"), []).append((r, st, pr))
    return projects


def render_project(vault: Path, project: str, items) -> None:
    total = len(items)
    done = [i for i in items if i[1] in DONE_STATUSES]
    live = [i for i in items if i[1] not in DONE_STATUSES]
    bugs = [i for i in live if i[0]["kind"] == "bug"]

    lines = [f"**{total}** madde · **{len(live)}** açık · **{len(bugs)}** bug açık",
             "", f"`{bar(len(done), total)}`", ""]

    counts = {s: len([i for i in items if i[1] == s]) for s in STATUSES}
    lines += ["```mermaid", "pie showData title Durum dagilimi"]
    for s in STATUSES:
        if counts[s]:
            lines.append(f'    "{STATUS_LABEL[s]}" : {counts[s]}')
    lines += ["```", ""]

    matrix = ["| Öncelik | Bekliyor | Devam | Tıkalı | Bitti |", "| --- | --- | --- | --- | --- |"]
    for p in PRIOS:
        row = [len([i for i in items if i[2] == p and i[1] == s])
               for s in ("todo", "doing", "blocked")]
        row.append(len([i for i in items if i[2] == p and i[1] in DONE_STATUSES]))
        if any(row):
            matrix.append(f"| {PRIO_LABEL[p]} | " + " | ".join(str(x) for x in row) + " |")
    lines += matrix + [""]

    def table(title, rows, show_status=True):
        if not rows:
            return []
        out = [f"## {title}", "| Tür | İş | Öncelik | Durum | Yaş | id |",
               "| --- | --- | --- | --- | --- | --- |"]
        for r, st, pr in rows:
            tur = "🐞 bug" if r["kind"] == "bug" else "✅ görev"
            out.append(f"| {tur} | {r.get('text','')} | {PRIO_LABEL[pr]} | "
                       f"{STATUS_LABEL.get(st, st) if show_status else ''} | "
                       f"{age_days(r.get('ts',''))}g | `{r['id']}` |")
        return out + [""]

    order = {p: n for n, p in enumerate(PRIOS)}
    key = lambda i: (order.get(i[2], 9), -age_days(i[0].get("ts", "")))
    lines += table("Devam edenler", sorted([i for i in live if i[1] == "doing"], key=key))
    lines += table("Tıkalı", sorted([i for i in live if i[1] == "blocked"], key=key))
    lines += table("Acil (p0/p1)", sorted([i for i in live
                                           if i[1] == "todo" and i[2] in ("p0", "p1")], key=key))
    lines += table("Backlog (p2/p3)", sorted([i for i in live
                                              if i[1] == "todo" and i[2] in ("p2", "p3")], key=key))
    lines += table(f"Son {DONE_SHOW_DAYS} günde bitenler", sorted(done, key=lambda i: str(i[0].get("ts", "")),
                                          reverse=True)[:15])
    blk = blockers([r for r, _s, _p in items])
    if blk:
        lines += ["## Bağımlılıklar", "```mermaid", "flowchart LR"]
        for rid, deps in blk.items():
            src = next((r for r, _s, _p in items if r["id"] == rid), None)
            for d in deps:
                lines.append(f'    {d["id"][-8:]}["{d.get("text","")[:38]}"] --> '
                             f'{rid[-8:]}["{(src or {}).get("text","")[:38]}"]')
        lines += ["```", ""]
    lines += ["---", "Durum degistirmek icin: `pano <proje> <id> doing|blocked|done`",
              "Yeni madde: `pano ekle <proje> p1 gorev: ...` veya `... bug: ...`"]
    write_derived(Path(vault) / "memory/boards" / f"{project}.md", f"{project} panosu",
                  "\n".join(lines), {"type": "board", "project": project})


def blockers(records):
    """id -> hala acik olan bagimliliklarin listesi. Oneri motorunun temeli."""
    states = board_state(records)
    by_id = {r["id"]: r for r in records if r.get("kind") in BOARD_KINDS}
    out = {}
    for rid, rec in by_id.items():
        open_deps = []
        for dep in rec.get("deps", []):
            d = by_id.get(dep)
            if d and states.get(dep, ("todo", "p2"))[0] not in DONE_STATUSES:
                open_deps.append(d)
        if open_deps:
            out[rid] = open_deps
    return out


def render_all(vault: Path, records=None) -> int:
    records = load_ledger(vault) if records is None else records
    projects = collect(records)
    for project, items in projects.items():
        render_project(vault, project, items)
    rows = ["| Proje | Açık | Bug | p0 | p1 | İlerleme |", "| --- | --- | --- | --- | --- | --- |"]
    for project, items in sorted(projects.items(),
                                 key=lambda kv: -len([i for i in kv[1]
                                                      if i[1] not in DONE_STATUSES])):
        live = [i for i in items if i[1] not in DONE_STATUSES]
        done = [i for i in items if i[1] in DONE_STATUSES]
        rows.append(f"| [[{project}]] | {len(live)} | "
                    f"{len([i for i in live if i[0]['kind'] == 'bug'])} | "
                    f"{len([i for i in live if i[2] == 'p0'])} | "
                    f"{len([i for i in live if i[2] == 'p1'])} | "
                    f"`{bar(len(done), len(items), 12)}` |")
    write_derived(Path(vault) / "memory/boards/index.md", "Projeler",
                  ("\n".join(rows) if projects else "Henuz pano yok.\n"), {"type": "board-index"})
    return len(projects)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default="")
    ap.add_argument("--add", nargs="?", help="metin; --project ve --prio ile birlikte")
    ap.add_argument("--bug", action="store_true", help="--add bir bug olsun (--kind bug kisayolu)")
    ap.add_argument("--kind", default="task",
                    help="task|bug|decision|fact|open|event|preference|lesson "
                         "(Turkce: gorev|karar|olgu|acik|olay|tercih|ders)")
    ap.add_argument("--tags", default="", help="virgulle ayrilmis konu etiketleri")
    ap.add_argument("--project", default="")
    ap.add_argument("--prio", default="p2")
    ap.add_argument("--src", default="", help="kaynak etiketi (or. queue); bos = manual")
    ap.add_argument("--session", default="", help="kaydin geldigi oturum id'si")
    ap.add_argument("--date", default="", help="YYYY-MM-DD: gecmis oturumdan cikarilan kaydin gunu")
    ap.add_argument("--no-render", action="store_true", help="toplu eklemede pano cizimini atla")
    ap.add_argument("--set", nargs=2, metavar=("ID", "DURUM"), help="durum degistir")
    ap.add_argument("--prio-set", nargs=2, metavar=("ID", "ONCELIK"))
    a = ap.parse_args()
    vault = vault_arg(a.vault)

    if a.add:
        kind = "bug" if a.bug else KIND_ALIASES.get(a.kind.strip().lower(), a.kind.strip().lower())
        rec = {"kind": kind, "text": a.add, "conf": "high", "src": "manual",
               "tags": [t.strip() for t in a.tags.split(",") if t.strip()]}
        if kind in BOARD_KINDS:
            rec.update({"project": a.project or "genel", "prio": a.prio})
        elif a.project:
            rec["project"] = a.project
            rec["tags"] = [a.project] + rec["tags"]
        if a.src:
            rec["src"] = a.src
        if a.session:
            rec["session"] = a.session
        if a.date:
            rec["ts"] = f"{a.date}T12:00:00"
        ok, why = validate_record(rec)
        w = append_records(vault, [rec]) if ok else []
        print(f"eklendi: {w[0]['id']} [{kind}]" if w
              else f"eklenmedi: {why or 'aynisi zaten var'}")
    if a.set:
        rid, st = a.set
        w = append_records(vault, [{"kind": "state", "targets": [rid], "status": st.lower(),
                                    "by": "user"}], dedupe=False)
        print(f"{rid} -> {st}" if w else f"durum yazilamadi: {st}")
    if a.prio_set:
        rid, pr = a.prio_set
        w = append_records(vault, [{"kind": "state", "targets": [rid], "status": "todo",
                                    "prio": pr.lower(), "by": "user"}], dedupe=False)
        print(f"{rid} onceligi -> {pr}" if w else "yazilamadi")

    if a.no_render:
        return 0
    n = render_all(vault)
    log(vault, "board", f"{n} proje panosu cizildi")
    print(f"{n} proje panosu guncel: memory/boards/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
