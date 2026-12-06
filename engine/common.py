#!/usr/bin/env python3
"""munin common: redaksiyon, defter, ayarlar, kilitler. Sadece standart kutuphane.

Kod ~/.munin/engine altinda, veri vault icinde. Model cagrisi varsayilan KAPALI;
yalniz istege bagli saatlik is (MUNIN_ALLOW_LLM=1) `claude -p` ile kullanicinin kendi aboneligini
kullanir.
"""

import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

# Windows konsolu Turkce kod sayfasi (cp1254) kullanir; ✓, 🔴, emoji basarken cokuyor.
# Butun Munin ciktisi utf-8 olsun. Dosyalar zaten encoding="utf-8" ile yaziliyor.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# --- klasor adlari: tek dogruluk kaynagi ---------------------------------------------------
MEM = "memory"
COMPANION = "companion"
LEDGER = f"{MEM}/ledger.jsonl"
DAILY = f"{MEM}/daily"
KB = f"{MEM}/kb"
PEOPLE = f"{MEM}/people"
REVIEWS = f"{MEM}/reviews"
RETIRED = f"{MEM}/retired"

CONTENT_KINDS = ("decision", "fact", "open", "preference", "event", "task", "bug", "lesson", "profile")
# Turkce takma adlar (board.py --kind ders gibi)
KIND_ALIASES = {"ders": "lesson", "karar": "decision", "olgu": "fact", "acik": "open",
                "tercih": "preference", "olay": "event", "gorev": "task", "kural": "lesson",
                "profil": "profile"}
CONTROL_KINDS = ("supersede", "forget", "close", "state")
BOARD_KINDS = ("task", "bug")
CONF = ("high", "med", "low")
STATUSES = ("todo", "doing", "blocked", "done", "wontfix")
DONE_STATUSES = ("done", "wontfix")
PRIOS = ("p0", "p1", "p2", "p3")
MAX_TEXT = 600
DEFAULT_TOKEN_BUDGET = 60000


# --- durum ve gunluk ------------------------------------------------------------------------
# --- ayarlar (~/.munin/config.json) -----------------------------------------------------------
def munin_home() -> Path:
    """MUNIN_HOME (hook'lar --home ile verir) > ~/.munin. HOME ortamindan bagimsiz calisir."""
    env = os.environ.get("MUNIN_HOME", "").strip()
    return Path(env).expanduser().resolve() if env else Path.home() / ".munin"


def load_config() -> dict:
    try:
        d = json.loads((munin_home() / "config.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def user_name() -> str:
    return str(load_config().get("name") or "kullanici").strip() or "kullanici"


def vault_default() -> Path:
    """Vault yolu: config.json 'vault' > ~/.munin/vault isaretcisi > ~/munin. Her zaman mutlak."""
    v = str(load_config().get("vault") or "").strip()
    if not v:
        ptr = munin_home() / "vault"
        try:
            if ptr.is_file():
                v = ptr.read_text(encoding="utf-8").strip().splitlines()[0].strip()
        except (OSError, IndexError):
            v = ""
    return Path(v or (Path.home() / "munin")).expanduser().resolve()


def vault_arg(value: str) -> Path:
    """--vault argumani: bos ise varsayilan; goreli yol da mutlaga cevrilir (goreli yol kapilari bozmustu)."""
    return Path(value).expanduser().resolve() if value else vault_default()


def _parse_iso(value):
    try:
        d = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.astimezone()


def history_cutoff(cfg: dict = None):
    """Bu andan ONCE baslayan konusmalar kullanicinin gecmis izni olmadan alinmaz. None = sinir yok.

    history: all -> sinir yok; "30" (gun sayisi) -> kurulumdan 30 gun once; later/none/never -> kurulum ani.
    install_ts yoksa (eski kurulum) sinir uygulanamaz -> None."""
    cfg = load_config() if cfg is None else cfg
    hist = str(cfg.get("history") or "later").strip().lower()
    if hist == "all":
        return None
    inst = _parse_iso(cfg.get("install_ts"))
    if inst is None:
        return None
    if hist.isdigit():
        return inst - datetime.timedelta(days=int(hist))
    return inst


def first_timestamp(path, limit: int = 65536):
    """Transcript'in ilk zaman damgasi (ilk 64 KB'ta). Bulunamazsa None. Ucuz: SessionEnd'de kullanilir."""
    try:
        with open(path, "rb") as f:
            head = f.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in head.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("timestamp"):
            return _parse_iso(ev["timestamp"])
    return None


def before_cutoff(when, cutoff) -> bool:
    if cutoff is None or when is None:
        return False
    if isinstance(when, str):
        when = _parse_iso(when)
        if when is None:
            return False
    return when < cutoff


# Bunlardan biri doluysa `claude -p` aboneligi DEGIL ucretli API'yi/bulut saglayiciyi kullanir.
PAID_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
            "CLAUDE_CODE_USE_FOUNDRY", "AWS_BEARER_TOKEN_BEDROCK")
# `claude -p` icin en dar calisma: arac yok, MCP yok, yalniz kullanici ayarlari, ozellestirme (hook,
# CLAUDE.md, skill, eklenti) kapali. Bayrak adlari `claude --help` (2.1.337) ile dogrulandi.
CLAUDE_P_FLAGS = ["--tools", "", "--strict-mcp-config", "--setting-sources", "user", "--safe-mode"]


def paid_env_present() -> list:
    return [k for k in PAID_ENV if os.environ.get(k, "").strip()]


def llm_allowed() -> bool:
    """Model cagrisi yalniz saatlik is izin verdiyse (ortam degiskeni) yapilir."""
    return os.environ.get("MUNIN_ALLOW_LLM") == "1"


def state_dir(vault: Path) -> Path:
    p = Path(vault) / "data" / "state"
    p.mkdir(parents=True, exist_ok=True)
    return p


def log(vault: Path, tag: str, msg: str) -> None:
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} [{tag}] {msg}"
    try:
        with open(state_dir(vault) / "munin.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    print(line, file=sys.stderr)


def state_get(vault: Path, key: str, default: str = "") -> str:
    p = state_dir(vault) / key
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return default


def state_set(vault: Path, key: str, value: str) -> None:
    try:
        (state_dir(vault) / key).write_text(str(value), encoding="utf-8")
    except OSError:
        pass


# --- REDAKSIYON ----------------------------------------------------------------------------
# Bu sistemin okudugu her sey kullanicinin terminaline yapistirdigi her seydir. Anahtarlar,
# sifreler, kimlik numaralari. Hicbiri modele gitmez, hicbiri diske yazilmaz.

_PATTERNS = [
    # END satiri kesilmis (TEXT_CAP, condense) bloklar da yakalanir: govde base64 satirlari ve
    # JSON'da kacisli "\n" dizileri (2026-12-01: yarim bloklar journal'a sizmisti).
    ("private-key", re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
        r"(?:[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----|(?:[A-Za-z0-9+/=\r\n]|\\n)*)")),
    ("openai-key", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{16,}")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}")),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{4,}")),
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}")),
    ("db-url-creds", re.compile(
        r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s:/@]+:[^\s@]{3,}@")),
    ("assignment", re.compile(
        # Onek'li env adlari da (POSTGRES_PASSWORD, APP_TOKEN): `\b` "_" ile harf arasinda
        # sinir saymadigi icin eski desen bunlari kaciriyordu (2026-12-01).
        r"(?i)(?<![A-Za-z0-9])((?:[A-Za-z0-9]+[_-])*(?:pass(?:word|wd)?|[şs]ifre|secret|token|"
        r"api[_-]?key|client[_-]?secret|access[_-]?key|auth))\b\s*[:=]\s*[\"']?([^\s\"',;]{6,})")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")),
    ("long-hex", re.compile(r"\b[A-Fa-f0-9]{64,}\b")),
    ("long-b64", re.compile(r"\b(?=[A-Za-z0-9+/]*[A-Z])(?=[A-Za-z0-9+/]*[0-9])"
                            r"[A-Za-z0-9+/]{40,}={0,2}\b")),
]
# Kart: ya 4x4 gruplu ya kesintisiz 13-19 hane. "20260826-075935" gibi tarih/id
# dizilerini yakalamasin diye ara desen yok; Luhn ikinci suzgec.
_CARD = re.compile(r"\b(?:\d{4}(?:[ -]\d{4}){3}|\d{13,19})\b")
_TCKN = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")
MASK = "[GİZLENDİ:{}]"


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = ord(ch) - 48
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _tckn_valid(s: str) -> bool:
    d = [ord(c) - 48 for c in s]
    if d[10] != sum(d[:10]) % 10:
        return False
    return d[9] == ((sum(d[0:9:2]) * 7) - sum(d[1:8:2])) % 10


def redact(text: str):
    """(temiz_metin, {desen: sayi}) dondurur. Asla istisna atmaz."""
    if not text:
        return text or "", {}
    hits = {}
    out = text
    for name, rx in _PATTERNS:
        def _sub(m, name=name):
            hits[name] = hits.get(name, 0) + 1
            if name == "assignment":
                return f"{m.group(1)}={MASK.format(name)}"
            return MASK.format(name)
        out = rx.sub(_sub, out)

    def _card(m):
        raw = re.sub(r"[ -]", "", m.group(0))
        if 13 <= len(raw) <= 19 and _luhn(raw):
            hits["card"] = hits.get("card", 0) + 1
            return MASK.format("card")
        return m.group(0)
    out = _CARD.sub(_card, out)

    def _tc(m):
        if _tckn_valid(m.group(0)):
            hits["tckn"] = hits.get("tckn", 0) + 1
            return MASK.format("tckn")
        return m.group(0)
    out = _TCKN.sub(_tc, out)
    return out, hits


# Kayitlarda sadece serbest metin alanlari redakte edilir. id, ts, hash gibi yapisal
# alanlara dokunmak kaydi bozar (ve tarih iceren id'ler kart sanilir).
REDACT_FIELDS = ("text", "reason")


def redact_record(rec: dict):
    out, hits = dict(rec), {}
    for f in REDACT_FIELDS:
        if isinstance(out.get(f), str):
            out[f], h = redact(out[f])
            for k, v in h.items():
                hits[k] = hits.get(k, 0) + v
    return out, hits


def redact_deep(obj):
    """Sozluk/liste icindeki butun metinleri temizler. Toplam sayiyi da verir."""
    total = {}

    def walk(o):
        if isinstance(o, str):
            clean, hits = redact(o)
            for k, v in hits.items():
                total[k] = total.get(k, 0) + v
            return clean
        if isinstance(o, list):
            return [walk(x) for x in o]
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        return o
    return walk(obj), total


# --- model cagrisi (varsayilan KAPALI) -------------------------------------------------------
def settings_env(vault: Path = None) -> dict:
    """Ince ayarlar: ~/.munin/config.json -> "env" sozlugu."""
    env = load_config().get("env") or {}
    return env if isinstance(env, dict) else {}


def runner_bin(vault: Path = None, which: str = "claude") -> str:
    """claude CLI yolu. API anahtari yok: kullanicinin kendi abonelik oturumu."""
    cand = str(settings_env(vault).get("MUNIN_CLAUDE_BIN", "") or load_config().get("claude_bin", ""))
    if cand and os.path.isfile(cand):
        return cand
    from shutil import which as _which
    return _which("claude") or ""


# pythonw / Gorev Zamanlayici altinda her saat konsol penceresi acilmasin.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run_tree(cmd, stdin_data: str, timeout: int, env: dict):
    """subprocess.run gibi; zaman asiminda tum surec agacini oldurur (Windows: taskkill /T)."""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace", cwd=str(Path.home()),
                         env=env, creationflags=NO_WINDOW)
    try:
        out, err = p.communicate(stdin_data, timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True,
                           creationflags=NO_WINDOW)
        else:
            p.kill()
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def _win_wrap(cmd):
    """Windows'ta .cmd/.bat dogrudan CreateProcess ile calismaz; cmd /c ile sar."""
    if os.name == "nt" and str(cmd[0]).lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", *cmd]
    return cmd


def run_model(vault: Path, instruction: str, content: str,
              model: str = "haiku", timeout: int = 240, extra_args=None, **_ignored):
    """Tek model cagri noktasi: `claude -p`. Girdi HER ZAMAN redaksiyondan gecer.

    Varsayilan KAPALI: MUNIN_ALLOW_LLM=1 yoksa hic cagirmaz, None doner. Bu degiskeni yalniz
    istege bagli saatlik is (scheduler.py run) koyar. Cocuk surec MUNIN_CHILD=1 tasir; hook'lar
    bu oturumlari kayda almaz.
    """
    if not llm_allowed():
        log(vault, "model", "model cagrisi kapali (saatlik is disinda LLM yok)")
        return None
    paid = paid_env_present()
    if paid:
        log(vault, "model", f"REDDEDILDI: {', '.join(paid)} tanimli; saatlik is yalniz Claude aboneligiyle "
                            "calisir (API anahtari/bulut saglayici ile ucret cikmasin)")
        return None
    model = str(settings_env(vault).get("MUNIN_MODEL", "") or model)
    clean, hits = redact(content)
    if hits:
        log(vault, "redact", f"model girdisinde gizlenen: {hits}")
    binary = runner_bin(vault)
    if not binary:
        log(vault, "model", "claude CLI bulunamadi")
        return None
    env = dict(os.environ)
    env["MUNIN_CHILD"] = "1"
    cmd = [binary, "-p", instruction, "--model", model, *CLAUDE_P_FLAGS, *(extra_args or [])]
    try:
        r = _run_tree(_win_wrap(cmd), clean, timeout, env)
    except subprocess.TimeoutExpired:
        log(vault, "claude", f"zaman asimi {timeout}s")
        return None
    except OSError as e:
        log(vault, "claude", f"calistirilamadi: {e}")
        return None
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.strip()
    log(vault, "claude", f"rc={r.returncode} {(r.stderr or '').strip()[:200]}")
    return None


run_claude = run_model


def extract_json(text: str):
    """Model cevabindaki ilk dengeli JSON degerini cikarir. Regex ile parse etmez."""
    if not text:
        return None
    text = re.sub(r"^\s*```(?:json)?|```\s*$", "", text.strip(), flags=re.MULTILINE)
    pairs = {"{": "}", "[": "]"}
    for start, opener in enumerate(text):
        closer = pairs.get(opener)
        if not closer:
            continue
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
                continue
            if c == '"':
                in_str = True
            elif c == opener:
                depth += 1
            elif c == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except ValueError:
                        break
    return None


# --- kilitler ------------------------------------------------------------------------------
def acquire_lock(vault: Path, name: str, stale_after: int = 1800) -> bool:
    lock = state_dir(vault) / f"{name}.lock"
    if lock.exists():
        try:
            if time.time() - lock.stat().st_mtime < stale_after:
                return False
        except OSError:
            pass
        lock.unlink(missing_ok=True)
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return True


def release_lock(vault: Path, name: str) -> None:
    (state_dir(vault) / f"{name}.lock").unlink(missing_ok=True)


# --- DEFTER --------------------------------------------------------------------------------
def slugify(s: str) -> str:
    s = (s or "").translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).lower()
    return (re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "kayit")[:60]


def norm_text(s: str) -> str:
    """Tekrar ayiklama icin normal bicim. slugify() 60 karakterde kestigi icin KULLANILMAZ:
    ilk 60 karakteri ayni iki farkli kayit tekrar sanilip ikincisi kayboluyordu."""
    s = (s or "").translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def text_hash(kind: str, text: str) -> str:
    return hashlib.sha1(f"{kind}|{norm_text(text)}".encode("utf-8")).hexdigest()[:12]


def new_id(kind: str) -> str:
    return f"{kind[:3]}-{datetime.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"


# Bu kaynaklardan gelen icerik kaydi proje tasimak ZORUNDA (eski import/flush kayitlari etkilenmez).
STRICT_SOURCES = ("manual", "queue", "verify")

_NOISE = [
    ("hata dokumu", re.compile(r"Traceback \(most recent call last\)|^\s*File \"[^\"]+\", line \d+", re.M)),
    ("istisna satiri", re.compile(r"^\s*\w+(Error|Exception): ", re.M)),
    ("model hata notu", re.compile(r"Model semasi bozuk dondu", re.I)),
    ("komut/log dokumu", re.compile(r"(^|\s)(\$ |PS [A-Z]:\\|>>> )")),
]


def looks_like_noise(text: str) -> str:
    """Deftere girmemesi gereken metinler: hata dokumu, log, ham model cevabi."""
    for name, pat in _NOISE:
        if pat.search(text):
            return name
    if text.count("/") + text.count("\\") > 12 and len(text) < 300:
        return "dosya yolu yigini"
    return ""


def validate_record(rec):
    """Gecerliyse temizlenmis kaydi, degilse (None, sebep) dondurur."""
    if not isinstance(rec, dict):
        return None, "sozluk degil"
    kind = str(rec.get("kind", "")).strip().lower()
    kind = KIND_ALIASES.get(kind, kind)
    if kind not in CONTENT_KINDS + CONTROL_KINDS:
        return None, f"bilinmeyen kind: {kind!r}"
    out = {
        "id": str(rec.get("id") or new_id(kind)),
        "ts": str(rec.get("ts") or datetime.datetime.now().astimezone().isoformat(timespec="seconds")),
        "kind": kind,
        "src": str(rec.get("src") or "session")[:40],
    }
    if kind in CONTENT_KINDS:
        text = re.sub(r"\s+", " ", str(rec.get("text", ""))).strip()
        if len(text) < 8:
            return None, "metin cok kisa"
        noise = looks_like_noise(text)
        if noise:
            return None, f"gurultu: {noise}"
        out["text"] = text[:MAX_TEXT]
        tags = rec.get("tags") or []
        if isinstance(tags, str):
            tags = [tags]
        out["tags"] = [slugify(t) for t in tags if str(t).strip()][:6]
        # Kalite kapisi (2026-11-04): oturumdan/kuyruktan gelen kayit projesiz olamaz
        # (tercih haric: tercih kisiye aittir). Proje alani her turde saklanir.
        if rec.get("project"):
            out["project"] = slugify(rec["project"])
        if (kind not in BOARD_KINDS and kind not in ("preference", "profile") and not out.get("project")
                and out["src"].split(":")[0] in STRICT_SOURCES):
            return None, "projesiz kayit (--project ver; genel ise 'genel')"
        conf = str(rec.get("conf", "med")).lower()
        out["conf"] = conf if conf in CONF else "med"
        out["session"] = str(rec.get("session", ""))[:64]
        if kind in BOARD_KINDS:
            # Gorev ve bug her zaman bir projeye aittir; proje yoksa ilk etiket, o da yoksa genel.
            out["project"] = slugify(rec.get("project") or (out["tags"][0] if out["tags"] else "genel"))
            prio = str(rec.get("prio", "p2")).lower().replace("P", "p")
            out["prio"] = prio if prio in PRIOS else "p2"
            st = str(rec.get("status", "todo")).lower()
            out["status"] = st if st in STATUSES else "todo"
            deps = rec.get("deps") or []
            if isinstance(deps, str):
                deps = [deps]
            out["deps"] = [str(d).strip() for d in deps if str(d).strip()][:5]
            out["hash"] = text_hash(kind + out["project"], out["text"])
        else:
            out["hash"] = text_hash(kind, out["text"])
    else:
        targets = rec.get("targets") or []
        if isinstance(targets, str):
            targets = [targets]
        targets = [str(t).strip() for t in targets if str(t).strip()][:50]
        if not targets:
            return None, "hedefsiz kontrol kaydi"
        out["targets"] = targets
        out["reason"] = re.sub(r"\s+", " ", str(rec.get("reason", ""))).strip()[:300]
        out["by"] = str(rec.get("by", "compile"))[:20]
        if kind == "state":
            st = str(rec.get("status", "")).lower()
            if st not in STATUSES:
                return None, f"gecersiz durum: {st!r}"
            out["status"] = st
            prio = str(rec.get("prio", "")).lower()
            if prio in PRIOS:
                out["prio"] = prio
    return out, ""


def load_ledger(vault: Path):
    p = Path(vault) / LEDGER
    recs, broken = [], 0
    if not p.is_file():
        return recs
    with open(p, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(json.loads(line))
            except ValueError:
                broken += 1
    if broken:
        log(vault, "ledger", f"{broken} bozuk satir atlandi (dosya bozulmadi)")
    return recs


def append_records(vault: Path, records, dedupe: bool = True):
    """Dogrula, redakte et, tekrari ayikla, satir satir ekle. Var olan hicbir satira dokunmaz."""
    vault = Path(vault)
    existing = load_ledger(vault) if dedupe else []
    known = {r.get("hash") for r in existing if r.get("hash")}
    p = guard_path(vault, vault / LEDGER)
    p.parent.mkdir(parents=True, exist_ok=True)
    written, skipped, bad = [], 0, 0
    lines = []
    for raw in records or []:
        rec, why = validate_record(raw)
        if not rec:
            bad += 1
            log(vault, "ledger", f"kayit reddedildi: {why}")
            continue
        rec, hits = redact_record(rec)
        if hits:
            log(vault, "redact", f"defter kaydinda gizlenen: {hits}")
        if rec["kind"] in CONTENT_KINDS:
            if rec.get("hash") in known:
                skipped += 1
                continue
            known.add(rec.get("hash"))
        lines.append(json.dumps(rec, ensure_ascii=False))
        written.append(rec)
    if lines:
        with open(p, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
            f.flush()
            os.fsync(f.fileno())
    log(vault, "ledger", f"+{len(written)} kayit, {skipped} tekrar, {bad} gecersiz")
    return written


def board_state(records):
    """Gorev/bug id'si -> (durum, oncelik). Son yazilan kontrol kaydi kazanir."""
    state = {}
    for r in records:
        if r.get("kind") in BOARD_KINDS:
            state[r["id"]] = (r.get("status", "todo"), r.get("prio", "p2"))
    for r in sorted(records, key=lambda x: str(x.get("ts", ""))):
        k = r.get("kind")
        if k == "close":
            for t in r.get("targets", []):
                if t in state:
                    state[t] = ("done", state[t][1])
        elif k == "state":
            for t in r.get("targets", []):
                if t in state:
                    state[t] = (r.get("status", state[t][0]), r.get("prio") or state[t][1])
    return state


def resolve(records):
    """Defterden simdiki durumu hesapla: (aktif, gecersizler, unutulanlar, kapananlar)."""
    superseded, forgotten, closed = set(), set(), set()
    for r in records:
        k = r.get("kind")
        if k == "supersede":
            superseded.update(r.get("targets", []))
        elif k == "forget":
            forgotten.update(r.get("targets", []))
        elif k == "close":
            closed.update(r.get("targets", []))
    for rid, (st, _prio) in board_state(records).items():
        if st in DONE_STATUSES:
            closed.add(rid)
    active = [r for r in records
              if r.get("kind") in CONTENT_KINDS
              and r.get("id") not in superseded
              and r.get("id") not in forgotten
              and r.get("id") not in closed]
    return active, superseded, forgotten, closed


def by_day(records):
    out = {}
    for r in records:
        day = str(r.get("ts", ""))[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            out.setdefault(day, []).append(r)
    return out


# --- TOKEN EKONOMISI ------------------------------------------------------------------------
def est_tokens(text: str) -> int:
    """Kaba tahmin. Turkce Ingilizce'den daha cok token yer, bu yuzden 3 karakter/token."""
    return max(1, len(text or "") // 3)


_FENCE = re.compile(r"```[\s\S]*?```")


def condense_turn(text: str, cap: int = 1200, code_lines: int = 8) -> str:
    def _fence(m):
        lines = m.group(0).splitlines()
        if len(lines) <= code_lines + 2:
            return m.group(0)
        head = "\n".join(lines[:code_lines])
        return f"{head}\n… ({len(lines) - code_lines} satir kirpildi)\n```"
    text = _FENCE.sub(_fence, text or "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > cap:
        text = text[: int(cap * 0.75)] + "\n… (kirpildi) …\n" + text[-int(cap * 0.25):]
    return text


def condense(turns, max_chars: int = 18000):
    """(rol, metin) listesini modele verilebilir en kucuk hale indirir. Sondan korur."""
    out, seen = [], set()
    for role, text in turns:
        t = condense_turn(text)
        if len(t) < 12:
            continue
        key = norm_text(t)[:120]
        if key in seen:
            continue
        seen.add(key)
        out.append(f"[{role}] {t}")
    blob = "\n\n".join(out)
    if len(blob) > max_chars:
        blob = "… (oturumun basi kirpildi) …\n\n" + blob[-max_chars:]
    return blob


def token_budget(vault: Path) -> int:
    try:
        return int(settings_env(vault).get("MUNIN_DAILY_TOKEN_BUDGET", DEFAULT_TOKEN_BUDGET))
    except (TypeError, ValueError):
        return DEFAULT_TOKEN_BUDGET


# --- YAZMA KILIDI --------------------------------------------------------------------------
# Munin kullanicinin repo'larina HICBIR SEY yazmaz. Bu bir niyet degil, bir kontrol:
# defter ve turetilmis dosya yazan her fonksiyon buradan gecer.

class OutsideVault(Exception):
    pass


def guard_path(vault: Path, target: Path) -> Path:
    """Hedef vault'un icinde degilse yazmayi reddet."""
    v = Path(vault).expanduser().resolve()
    t = Path(target).expanduser().resolve()
    try:
        t.relative_to(v)
    except ValueError:
        raise OutsideVault(f"vault disina yazma reddedildi: {t} (vault: {v})")
    return t


# --- PROJE HARITASI ------------------------------------------------------------------------
def project_map(vault: Path) -> dict:
    out = {}
    f = Path(vault) / "project-map.tsv"
    if not f.is_file():
        return out
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip().startswith("#") or "\t" not in line:
            continue
        path, name = line.split("\t", 1)
        path, name = path.strip(), slugify(name)
        if path and name:
            out[str(Path(path).expanduser())] = name
    return out


def project_for_path(vault: Path, cwd: str, fallback: str = "") -> str:
    """Sira: project-map.tsv (en uzun eslesen yol) > git kok klasorunun adi > fallback ("genel")."""
    cwd = str(Path(cwd).expanduser()) if cwd else ""
    best, best_len = "", -1
    for path, name in project_map(vault).items():
        norm_path = path.replace("\\", "/").rstrip("/")
        norm_cwd = cwd.replace("\\", "/")
        if norm_cwd.lower() == norm_path.lower() or norm_cwd.lower().startswith(norm_path.lower() + "/"):
            if len(path) > best_len:
                best, best_len = name, len(path)
    if best:
        return best
    root = git_root(cwd) if cwd else None
    if root is not None:
        return slugify(root.name)
    return fallback or "genel"


def git_root(cwd: str):
    """cwd'den yukari .git arar (alt surec yok; OneDrive/ag yolu, bosluk, Turkce karakter guvenli).
    Ev klasorunun kendisi repo ise (dotfiles) proje sayilmaz."""
    try:
        p = Path(cwd).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    home = Path.home().resolve()
    for d in (p, *p.parents):
        if d == home or d == d.parent:
            return None
        try:
            if (d / ".git").exists():
                return d
        except OSError:
            return None
    return None


def read_frontmatter(path: Path) -> dict:
    out = {}
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    if not lines or lines[0].strip() != "---":
        return out
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def write_derived(path: Path, title: str, body: str, meta: dict = None,
                  vault: Path = None) -> None:
    """memory/ altindaki her dosya turetilmistir ve bunu ustunde yazar."""
    path = Path(path)
    if vault is not None:
        path = guard_path(vault, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.datetime.now():%Y-%m-%d %H:%M}"
    fields = {"title": title, "type": "derived", "rendered": stamp}
    fields.update(meta or {})
    fm = "\n".join(f"{k}: {str(v).replace(chr(10), ' ')}" for k, v in fields.items())
    path.write_text(
        f"---\n{fm}\n---\n\n"
        f"> Bu dosya `memory/ledger.jsonl` defterinden turetildi. Elle duzenleme sonraki\n"
        f"> render'da kaybolur; kalici bir sey yazmak istersen `notes/` kullan.\n\n"
        + body.rstrip() + "\n", encoding="utf-8")


if __name__ == "__main__":
    # Kendi kendini sinar: redaksiyon ve dogrulama. Kurulumda bir kez calistir.
    t = ("token: ghp_ABCDEFGHIJKLMNOPQRST1234 ve sk-abcdefghijklmnopqrstuvwx "
         "kart 4111 1111 1111 1111 db postgres://u:parola@h/db şifre=hunter22")
    clean, hits = redact(t)
    assert "ghp_" not in clean and "sk-abc" not in clean, clean
    assert "4111" not in clean and "parola@" not in clean and "hunter22" not in clean, clean
    assert set(hits) >= {"github-token", "openai-key", "card", "db-url-creds", "assignment"}, hits
    ok, why = validate_record({"kind": "decision", "text": "Postgres 16'ya geciyoruz",
                               "tags": ["Veritabani"], "conf": "high"})
    assert ok and ok["tags"] == ["veritabani"] and ok["hash"], (ok, why)
    assert validate_record({"kind": "fact", "text": "kisa"})[0] is None
    assert validate_record({"kind": "supersede", "targets": []})[0] is None
    r2, h2 = redact_record({"id": "eve-20260826-075935-ff98", "kind": "event",
                            "text": "kart 4111111111111111"})
    assert r2["id"] == "eve-20260826-075935-ff98", r2   # yapisal alan bozulmamali
    assert "4111" not in r2["text"] and h2.get("card") == 1, (r2, h2)
    t1, _ = validate_record({"kind": "task", "text": "SSO login akisini yaz",
                             "project": "Ornek Proje", "prio": "P1"})
    assert t1["project"] == "ornek-proje" and t1["prio"] == "p1" and t1["status"] == "todo", t1
    assert t1["deps"] == []
    st, _ = validate_record({"kind": "state", "targets": [t1["id"]], "status": "doing"})
    assert st and st["status"] == "doing"
    assert validate_record({"kind": "state", "targets": ["x"], "status": "uydurma"})[0] is None
    assert board_state([t1, st])[t1["id"]] == ("doing", "p1")
    assert "kirpildi" in condense([("user", "```\n" + "satir\n" * 40 + "```")])
    assert extract_json('gurultu [{"kind":"fact","text":"x"}] son') == [{"kind": "fact", "text": "x"}]
    assert extract_json('{"a":[1,2]}') == {"a": [1, 2]}
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        v = Path(d) / "vault"
        (v / "memory").mkdir(parents=True)
        guard_path(v, v / "memory/x.md")               # icerde: sorun yok
        for bad in (Path(d) / "repo/NOTLAR.md", v / "../kacak.md", Path.home() / "x.md"):
            try:
                guard_path(v, bad)
                raise AssertionError(f"vault disi yazma engellenmedi: {bad}")
            except OutsideVault:
                pass
    print("common.py selftest ✓", hits)


# --- hook girdisi (queue.py ve tasks.py ortak) ---------------------------------------------
def hook_input():
    """Hook JSON'unu oku; tam bir hook payload'i gelince EOF'u bekleme (2026-11-09).

    Claude Code bazen JSON'u yazip stdin'i kapatmiyor; sys.stdin.read() o zaman hook timeout'una
    kadar bekliyordu (SessionStart'ta 10 cagrinin 3'u 15 sn'de iptal). Zaman siniri yok: yavas
    gelen payload beklenir (SessionEnd kaydi kaybolmasin). Bozuk girdi eskisi gibi {}.
    """
    buf = b""
    while True:
        try:
            chunk = os.read(0, 65536)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        try:
            text = buf.decode("utf-8")
            start = len(text) - len(text.lstrip(" \t\r\n"))
            obj, end = json.JSONDecoder().raw_decode(text, start)
        except ValueError:  # UnicodeDecodeError dahil: devamini bekle
            continue
        if isinstance(obj, dict) and "hook_event_name" in obj and not text[end:].strip():
            return obj
    try:
        d = json.loads(buf.decode("utf-8", errors="replace") or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


# --- Claude Code transcript satir turleri (2026-11-10) --------------------------------------
# Transcript'te konusma disi satirlar da var: `api-request-blob` mesajin zaman damgasiz kopyasidir
# (role=user/assistant tasir, okunursa CIFT kayit olur). Kullanicinin ajan calisirken yazdigi mesajlar
# ise `attachment` + `queued_command` olarak gelir (okunmazsa KAYIP olur).
def claude_conversation_entry(ev: dict) -> bool:
    """Konusma satiri mi? type yoksa (eski format) evet; varsa yalniz user/assistant."""
    t = ev.get("type")
    return t is None or t in ("user", "assistant")


def claude_queued_prompt(ev: dict) -> str:
    """Kullanicinin tur ortasinda yazdigi mesaj -> metin; degilse ''.

    Olculen bicimler (2026-11-10, son 120 transcript): prompt str ya da [{type:text}] listesi;
    origin.kind 'human' ya da hic yok. Haric: commandMode != prompt (task-notification),
    origin 'peer' / 'task-notification' (alt ajan raporu, arka plan bildirimi)."""
    if ev.get("type") != "attachment":
        return ""
    a = ev.get("attachment") or {}
    if a.get("type") != "queued_command":
        return ""
    if a.get("commandMode", "prompt") != "prompt":
        return ""
    kind = (a.get("origin") or {}).get("kind")
    if kind not in (None, "human"):
        return ""
    p = a.get("prompt")
    if isinstance(p, list):
        p = "\n".join(x.get("text", "") for x in p if isinstance(x, dict) and x.get("type") == "text")
    p = p.strip() if isinstance(p, str) else ""
    if p.startswith(("<task-notification", "<agent-message")):
        return ""
    return p
