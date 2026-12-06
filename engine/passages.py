#!/usr/bin/env python3
"""munin passages: Markdown notunu basliga duyarli bloklara boler. Bagimlilik yok.

Fikir avenoxbeyin v3 passage retrieval'dan (MIT) uyarlandi; kod kopyalanmadi.
- Kod blogu (``` veya ~~~) disindaki ATX basliklar yeni bolum baslatir.
- Baslik yolu = en yakin iki baslik ("Ust > Alt").
- Bos satir paragraf ayirir; paragraflar ~target karaktere kadar ayni blokta toplanir.
- Uzun metin ~overlap karakter ortusen pencerelere bolunur; kesim once paragraf, sonra cumle,
  sonra bosluk sinirinda yapilir.
"""

import re

TARGET = 900
OVERLAP = 200

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_SENT_END = re.compile(r"[.!?…:;](?=\s)|\n")


def frontmatter(text: str):
    """YAML on-bilgisini ayir. Girintili alt anahtarlar da duz sozluge girer (basit okuma)."""
    text = (text or "").lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 4)
    if end < 0:
        return {}, text
    meta = {}
    for line in text[4:end].splitlines():
        m = re.match(r"^\s*([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if m and m.group(2).strip():
            meta.setdefault(m.group(1), m.group(2).strip().strip("\"'"))
    nl = text.find("\n", end + 4)
    return meta, (text[nl + 1:] if nl >= 0 else "")


def _sections(text: str):
    """[(baslik_yolu, [paragraf, ...]), ...] — kod blogu icindeki # baslik sayilmaz."""
    out, paras, cur, stack = [], [], [], []
    path, fence = "", None

    def flush_para():
        if cur:
            p = "\n".join(cur).strip("\n")
            if p.strip():
                paras.append(p)
            cur.clear()

    def flush_section():
        flush_para()
        if paras:
            out.append((path, list(paras)))
            paras.clear()

    for line in text.split("\n"):
        fm = _FENCE.match(line)
        if fence:
            cur.append(line)
            if fm and fm.group(1)[0] == fence[0] and len(fm.group(1)) >= len(fence) \
                    and not line.strip()[len(fm.group(1)):].strip():
                fence = None
            continue
        if fm:
            fence = fm.group(1)
            cur.append(line)
            continue
        hm = _HEADING.match(line)
        if hm:
            flush_section()
            level, title = len(hm.group(1)), hm.group(2).strip()
            stack = [h for h in stack if h[0] < level] + [(level, title)]
            path = " > ".join(t for _, t in stack[-2:])
            continue
        if not line.strip():
            flush_para()
            continue
        cur.append(line)
    flush_section()
    return out


def _cut(text: str, start: int, target: int) -> int:
    """text[start:] icin en iyi kesim noktasi (dislanan uc)."""
    end = start + target
    if end >= len(text):
        return len(text)
    lo = start + target // 2
    window = text[lo:end + 1]
    i = window.rfind("\n\n")
    if i >= 0:
        return lo + i
    last = None
    for m in _SENT_END.finditer(window):
        if lo + m.end() <= end:
            last = lo + m.end()
    if last:
        return last
    i = max(window.rfind(" "), window.rfind("\t"), window.rfind("\n"))
    if i > 0:
        return lo + i
    return end


def _windows(text: str, target: int, overlap: int):
    out, start, n = [], 0, len(text)
    while start < n:
        cut = _cut(text, start, target)
        piece = text[start:cut].strip()
        if piece:
            out.append(piece)
        if cut >= n:
            break
        nxt = max(cut - overlap, start + 1)
        # bir sonraki pencere kelime ortasinda baslamasin; mumkunse cumle basinda
        m = _SENT_END.search(text, nxt, cut)
        if m and m.end() < cut:
            nxt = m.end()
        else:
            ws = re.compile(r"\s").search(text, nxt, cut)
            nxt = ws.end() if ws else cut
        while nxt < n and text[nxt].isspace():
            nxt += 1
        start = nxt
    return out


def split_blocks(text: str, target: int = TARGET, overlap: int = OVERLAP):
    """[{heading, text}] — her blok en fazla `target` karakter."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    blocks = []
    for path, paras in _sections(text):
        body = "\n\n".join(paras)
        if len(body) <= target:
            blocks.append({"heading": path, "text": body.strip()})
            continue
        for w in _windows(body, target, overlap):
            blocks.append({"heading": path, "text": w})
    return blocks
