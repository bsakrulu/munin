#!/usr/bin/env python3
"""munin report: deterministik dokumler. Model cagrisi yok, token harcamaz."""

import argparse
import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BOARD_KINDS, DONE_STATUSES, board_state, load_ledger, resolve, slugify, vault_arg

LABEL = {"decision": "Karar", "fact": "Olgu", "open": "Açık uç", "preference": "Tercih",
         "event": "Olay", "task": "Görev", "bug": "Bug", "lesson": "Ders", "profile": "Profil"}


def window(kind: str):
    today = datetime.date.today()
    if kind == "bugun":
        return today.isoformat(), today.isoformat()
    if kind == "dun":
        d = (today - datetime.timedelta(days=1)).isoformat()
        return d, d
    if kind == "hafta":
        return (today - datetime.timedelta(days=7)).isoformat(), today.isoformat()
    if kind == "ay":
        return (today - datetime.timedelta(days=30)).isoformat(), today.isoformat()
    return kind, kind          # dogrudan tarih verildi


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default="")
    ap.add_argument("--range", default="dun", help="bugun|dun|hafta|ay|YYYY-MM-DD")
    ap.add_argument("--project", default="")
    a = ap.parse_args()
    vault = vault_arg(a.vault)
    lo, hi = window(a.range)
    proj = slugify(a.project) if a.project else ""

    recs = load_ledger(vault)
    states = board_state(recs)
    forgotten = {t for r in recs if r.get("kind") == "forget" for t in r.get("targets", [])}
    inwin = [r for r in recs
             if r.get("kind") in LABEL and r.get("id") not in forgotten
             and lo <= str(r.get("ts", ""))[:10] <= hi
             and (not proj or r.get("project") == proj or proj in r.get("tags", []))]

    print(f"# Dönem: {lo} → {hi}" + (f" · proje: {proj}" if proj else ""))
    if not inwin:
        print("\nBu dönemde kayıt yok.")
    by_day = {}
    for r in inwin:
        by_day.setdefault(str(r.get("ts", ""))[:10], []).append(r)
    for day in sorted(by_day):
        print(f"\n## {day}")
        for r in sorted(by_day[day], key=lambda x: str(x.get("ts", ""))):
            extra = ""
            if r["kind"] in BOARD_KINDS:
                st, pr = states.get(r["id"], (r.get("status", "todo"), r.get("prio", "p2")))
                extra = f" ({r.get('project')}/{pr}/{st})"
            print(f"- {LABEL[r['kind']]}{extra}: {r.get('text','')}  `{r['id']}`")

    # Donemde kapanan isler: kontrol kayitlarindan
    closed = []
    for r in recs:
        if r.get("kind") not in ("state", "close"):
            continue
        if not (lo <= str(r.get("ts", ""))[:10] <= hi):
            continue
        if r.get("kind") == "close" or r.get("status") in DONE_STATUSES:
            for t in r.get("targets", []):
                src = next((x for x in recs if x.get("id") == t), None)
                if src and (not proj or src.get("project") == proj):
                    closed.append(src)
    if closed:
        print("\n## Bu dönemde kapananlar")
        for r in closed:
            print(f"- {r.get('text','')} `{r['id']}`")

    active, _, _, _ = resolve(recs)
    live = [r for r in active if r.get("kind") in BOARD_KINDS
            and (not proj or r.get("project") == proj)]
    if live:
        print(f"\n## Hâlâ açık ({len(live)})")
        for r in sorted(live, key=lambda x: states.get(x["id"], ("todo", "p2"))[1])[:15]:
            st, pr = states.get(r["id"], ("todo", "p2"))
            print(f"- [{pr}/{st}] {r.get('project')}: {r.get('text','')} `{r['id']}`")
    return 0


if __name__ == "__main__":
    sys.exit(main())
