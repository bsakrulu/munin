#!/usr/bin/env python3
"""munin forget: kayitlari gorunmez yapar (tombstone) veya defterden fiziksel olarak siler."""

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (LEDGER, RETIRED, append_records, load_ledger, log, resolve, vault_arg,
                    write_derived)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import retrieve  # noqa: E402


def matches(vault: Path, query: str, ids, k: int):
    recs = {r.get("id"): r for r in load_ledger(vault)}
    if ids:
        return [recs[i] for i in ids if i in recs]
    hits = retrieve.search(vault, query, k, ledger_only=True) if query else []
    return [recs[h["id"]] for h in hits if h["id"] in recs]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default="")
    ap.add_argument("--query", default="")
    ap.add_argument("--ids", nargs="*", default=[])
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--apply", action="store_true", help="tombstone yaz (geri alinabilir)")
    ap.add_argument("--purge", action="store_true", help="defterden fiziksel olarak sil")
    a = ap.parse_args()
    vault = vault_arg(a.vault)

    targets = matches(vault, a.query, a.ids, a.k)
    if not targets:
        print("Eslesen kayit yok.")
        return 0
    print(f"== {len(targets)} kayit eslesti ==")
    for r in targets:
        print(f"{r['id']}  {str(r.get('ts',''))[:10]}  [{r.get('kind')}]  {r.get('text','')[:90]}")
    if not (a.apply or a.purge):
        print("\nYAZILMADI. Gorunmez yapmak icin --apply, fiziksel silmek icin --purge.")
        return 0

    ids = [r["id"] for r in targets]
    if a.purge:
        p = Path(vault) / LEDGER
        kept, removed = [], 0
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                kept.append(line)
                continue
            if rec.get("id") in ids:
                removed += 1
                continue
            kept.append(line)
        tmp = p.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(kept) + "\n", encoding="utf-8")
        os.replace(tmp, p)
        # Metinsiz bir iz: kac kayit silindi, ne zaman. Icerigi yazmiyoruz, silmek istendi.
        append_records(vault, [{"kind": "forget", "targets": [f"purged:{len(ids)}"],
                                "by": "user", "reason": f"{removed} kayit defterden silindi"}],
                       dedupe=False)
        log(vault, "forget", f"PURGE: {removed} satir defterden cikarildi")
        print(f"\n{removed} kayit defterden fiziksel olarak silindi.")
        print("UYARI: git gecmisinde eski commit'lerde durabilir. Tamamen gitmesi gerekiyorsa\n"
              "  git log --oneline -- memory/ledger.jsonl\n"
              "ile bak; gecmisi yeniden yazmak gerekiyorsa bunu kullanici kendi yapmali.")
    else:
        append_records(vault, [{"kind": "forget", "targets": ids, "by": "user",
                                "reason": a.query or "kullanici istegi"}], dedupe=False)
        write_derived(Path(vault) / RETIRED / f"{datetime.date.today():%Y-%m-%d}.md",
                      "Unutulanlar",
                      "Bu kayitlar gorunumlerden ve getirimden cikarildi. Defterde satir olarak\n"
                      "durmaya devam ediyorlar; tamamen silmek icin `--purge`.\n\n"
                      + "\n".join(f"- `{i}`" for i in ids))
        log(vault, "forget", f"{len(ids)} kayit tombstone")
        print(f"\n{len(ids)} kayit gorunmez yapildi. Tamamen silmek istersen --purge.")

    py = sys.executable or "python3"
    env = dict(os.environ); env["MUNIN_CHILD"] = "1"
    import subprocess
    subprocess.run([py, str(Path(__file__).resolve().parent / "render.py"), "--vault", str(vault)],
                   cwd=str(Path.home()), env=env, check=False)
    subprocess.run([py, str(Path(__file__).resolve().parent / "retrieve.py"),
                    "--vault", str(vault), "--rebuild"],
                   cwd=str(Path.home()), env=env, check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
