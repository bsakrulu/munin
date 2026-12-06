#!/usr/bin/env python3
"""~/.claude/settings.json okuma/yazma: yedekli, atomik, exec-form hook ekleme/cikarma.

Kurucu (install.py) ve kisisel hook'lar (personal_hooks.py) ayni kodu kullanir.
Munin'in ekledigi hook'lar komut satirindaki betik yolundan taninir (MARKERS).
"""

import datetime
import json
import os
import shutil
from pathlib import Path


class SettingsError(Exception):
    pass


def claude_dir() -> Path:
    return Path.home() / ".claude"


def settings_path() -> Path:
    return claude_dir() / "settings.json"


def load(path: Path = None) -> dict:
    """Bozuk JSON'da ASLA ustune yazma: SettingsError."""
    path = path or settings_path()
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8-sig")
        d = json.loads(raw) if raw.strip() else {}
    except (OSError, ValueError) as e:
        raise SettingsError(f"{path} okunamadi ya da gecersiz JSON: {e}") from e
    if not isinstance(d, dict):
        raise SettingsError(f"{path} bir JSON nesnesi degil")
    return d


def backup(path: Path, backup_root: Path) -> Path:
    if not path.exists():
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = backup_root / stamp / path.name
    n = 1
    while dest.exists():
        dest = backup_root / f"{stamp}-{n}" / path.name
        n += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    return dest


def save(d: dict, path: Path = None) -> None:
    """Atomik yazma. Sembolik baglantiysa (dotfiles) HEDEF dosyaya yazar; baglanti korunur."""
    path = path or settings_path()
    if path.is_symlink():
        path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".munin.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def update(mutate, path: Path = None, backup_root: Path = None) -> dict:
    """Kaydetmeden HEMEN once taze oku, degistir, yaz. Arada baska aracin yazdigi ayar kaybolmaz.
    Bozuk JSON'da SettingsError (dosyaya dokunulmaz)."""
    path = path or settings_path()
    d = load(path)
    if backup_root is not None:
        backup(path.resolve() if path.is_symlink() else path, backup_root)
    mutate(d)
    save(d, path)
    return d


def entry(python: str, script: str, args: list, timeout: int) -> dict:
    """Exec form: kabuk yok. command = mutlak yorumlayici, args = mutlak betik + alt komut."""
    return {"type": "command", "command": python, "args": [script, *args], "timeout": timeout}


def _is_ours(h: dict, markers) -> bool:
    blob = (str(h.get("command", "")) + " " + " ".join(map(str, h.get("args") or []))).replace("\\", "/").lower()
    return any(m.replace("\\", "/").lower() in blob for m in markers)


def remove_hooks(d: dict, markers) -> int:
    """Isaretli (bizim) hook'lari cikar; bos kalan matcher/olaylari temizle. -> cikarilan sayi."""
    hooks = d.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    n = 0
    for ev in list(hooks):
        groups = hooks.get(ev) or []
        new_groups = []
        for g in groups:
            hs = g.get("hooks") or []
            keep = [h for h in hs if not _is_ours(h, markers)]
            n += len(hs) - len(keep)
            if keep:
                g = dict(g)
                g["hooks"] = keep
                new_groups.append(g)
            elif not hs:
                new_groups.append(g)
        if new_groups:
            hooks[ev] = new_groups
        else:
            del hooks[ev]
    if not hooks:
        d.pop("hooks", None)
    return n


def add_hook(d: dict, event: str, hook: dict, matcher: str = None) -> None:
    hooks = d.setdefault("hooks", {})
    group = {"hooks": [hook]}
    if matcher:
        group = {"matcher": matcher, "hooks": [hook]}
    hooks.setdefault(event, []).append(group)


def list_hooks(d: dict, markers):
    out = []
    for ev, groups in (d.get("hooks") or {}).items():
        for g in groups or []:
            for h in g.get("hooks") or []:
                if _is_ours(h, markers):
                    out.append((ev, g.get("matcher"), h))
    return out
