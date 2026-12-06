#!/usr/bin/env python3
"""munin dig: HAM kaynaga in. Oturum dokumleri, gun notlari, makaleler.

Cikti HER ZAMAN redaksiyondan gecer: ham dokumlerde yapistirilmis anahtar bulunur.
"""

import argparse
import datetime
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DAILY, condense_turn, est_tokens, log, redact, slugify, vault_arg
import sessions as daily_mod  # noqa: E402

DEFAULT_MAX = 14000


vault_global = None            # main() doldurur


def sources(day_from: str, day_to: str, project: str):
    """(proje, tarih, yol) ucluleri. Iki CLI'nin butun dokumleri, tarih penceresiyle."""
    out = []
    for tag, root in (("claude", daily_mod.CLAUDE_SESSIONS), ("codex", daily_mod.CODEX_SESSIONS)):
        if not root.is_dir():
            continue
        for path in root.rglob("*.jsonl"):
            try:
                mt = datetime.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
            except OSError:
                continue
            if not (day_from <= mt <= day_to):
                continue
            turns, cwd = daily_mod.read_any(path)
            if not turns:
                continue
            proj = daily_mod.project_of(vault_global, tag, path, cwd)
            if project and proj != project:
                continue
            out.append((proj, mt, path, turns))
    return sorted(out, key=lambda x: (x[1], x[0]))


def emit(text: str, budget: list) -> bool:
    """Butce dolduysa False doner. Kesme sessiz olmaz, kac karakter atlandigi yazilir."""
    if budget[0] <= 0:
        return False
    clean, hits = redact(text)
    if len(clean) > budget[0]:
        clean = clean[: budget[0]] + f"\n… (bütçe doldu, kalanı atlandı)"
        budget[0] = 0
    else:
        budget[0] -= len(clean)
    print(clean)
    return budget[0] > 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vault", default="")
    ap.add_argument("--grep", default="", help="ham dokumlerde ara (buyuk/kucuk harf duyarsiz)")
    ap.add_argument("--day", default="", help="tek gun: YYYY-MM-DD")
    ap.add_argument("--since", default="", help="YYYY-MM-DD")
    ap.add_argument("--until", default="", help="YYYY-MM-DD")
    ap.add_argument("--project", default="")
    ap.add_argument("--list", action="store_true", help="sadece oturumlari listele")
    ap.add_argument("--full", action="store_true", help="turlari kirpmadan yaz (pahali)")
    ap.add_argument("--context", type=int, default=2, help="--grep eslesmesi cevresindeki tur")
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX)
    ap.add_argument("--notes", action="store_true", help="vault gun notlarini ve makaleleri de tara")
    a = ap.parse_args()
    vault = vault_arg(a.vault)

    today = datetime.date.today().isoformat()
    lo = a.day or a.since or (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    hi = a.day or a.until or today
    global vault_global
    vault_global = vault
    proj = slugify(a.project) if a.project else ""
    rx = re.compile(re.escape(a.grep), re.I) if a.grep else None
    budget = [a.max_chars]

    found = sources(lo, hi, proj)
    print(f"== HAM KAYNAK · {lo} → {hi}" + (f" · {proj}" if proj else "")
          + f" · {len(found)} oturum ==")

    if a.list or not found:
        for p, d, path, turns in found:
            chars = sum(len(t) for _r, t in turns)
            print(f"{d}  {p:<16} {len(turns):>4} tur  {chars:>7} karakter"
                  f"  ~{est_tokens('x' * chars):>6} token  {path.name}")
        if not found:
            print("Bu pencerede döküm yok. Tarihi genişlet veya --project kaldır.")
        return 0

    for p, d, path, turns in found:
        if rx:
            idxs = [i for i, (_r, t) in enumerate(turns) if rx.search(t)]
            if not idxs:
                continue
            wanted = sorted({j for i in idxs
                             for j in range(max(0, i - a.context),
                                            min(len(turns), i + a.context + 1))})
        else:
            wanted = list(range(len(turns)))
        if not emit(f"\n### {d} · {p} · {path.name}", budget):
            break
        for i in wanted:
            role, text = turns[i]
            body = text if a.full else condense_turn(text, cap=900)
            if not emit(f"[{role}] {body}", budget):
                break
        if budget[0] <= 0:
            break

    if a.notes and budget[0] > 0:
        for folder in (vault / DAILY, vault / "notes"):
            for f in sorted(folder.glob("*.md")):
                if a.day and a.day not in f.stem:
                    continue
                raw = f.read_text(encoding="utf-8", errors="replace")
                if rx and not rx.search(raw):
                    continue
                if not emit(f"\n### NOT · {f.relative_to(vault)}\n{raw[:3000]}", budget):
                    break

    used = a.max_chars - budget[0]
    print(f"\n== {used} karakter (~{est_tokens('x' * used)} token) okundu ==")
    log(vault, "dig", f"{lo}→{hi} {proj or 'tüm projeler'} grep={a.grep!r} ~{used} karakter")
    return 0


if __name__ == "__main__":
    sys.exit(main())
