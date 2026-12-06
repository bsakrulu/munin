#!/usr/bin/env python3
"""munin mdb: gorev/mesaj veritabani (SQLite) + kalici gunluk (journal). MODEL CAGRISI YOK.

Tasarim ("her sey tutulsun, en dusuk maliyetle, eksiksiz, dayanikli ama kirilgan degil"):
  - Her degisiklik once `data/journal/YYYY-MM.jsonl` dosyasina olay olarak eklenir, sonra
    `data/munin.db` (SQLite, WAL) uzerine uygulanir. DB bozulur ya da silinirse
    `tasks.py rebuild` gunlugu bastan oynatir. Claude Code eski transcript'leri silse bile
    (cleanupPeriodDays) mesajlar gunlukte kalir.
  - Mesaj = kullanicinin bir istegi ve o turda olanlar (son yanit, komutlar, dosyalar, linkler).
  - Gorev = bir ya da daha cok mesajin ozeti (istek, yapilan, kararlar, acik kalan, ref).
    Gorevi oturumdaki ajan yazar (`src=agent`); unutulani istege bagli saatlik is doldurur.
  - Tam metin arama: FTS5, Turkce karakter katlamali (unicode61 remove_diacritics 2).
"""

import datetime
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path


def _munin_home() -> Path:
    """MUNIN_HOME > ~/.munin (common.munin_home ile ayni kural)."""
    env = os.environ.get("MUNIN_HOME", "").strip()
    return Path(env).expanduser().resolve() if env else Path.home() / ".munin"

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  sid TEXT PRIMARY KEY, agent TEXT, project TEXT, cwd TEXT, transcript TEXT,
  first_ts TEXT, last_ts TEXT, internal INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS prompts(
  id TEXT PRIMARY KEY, sid TEXT, ts TEXT, project TEXT, text TEXT, trivial INTEGER DEFAULT 0,
  reply TEXT DEFAULT '', ts_end TEXT DEFAULT '', commands TEXT DEFAULT '[]',
  files TEXT DEFAULT '[]', refs TEXT DEFAULT '[]', task_id TEXT, fill_tries INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS prompts_sid ON prompts(sid, ts);
CREATE INDEX IF NOT EXISTS prompts_open ON prompts(task_id, trivial);
CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY, sid TEXT, project TEXT, ts_start TEXT, ts_end TEXT, istek TEXT,
  yapilan TEXT, kararlar TEXT DEFAULT '[]', acik TEXT DEFAULT '[]', refs TEXT DEFAULT '[]',
  src TEXT, created TEXT);
CREATE INDEX IF NOT EXISTS tasks_day ON tasks(ts_end);
CREATE TABLE IF NOT EXISTS files(
  path TEXT PRIMARY KEY, offset INTEGER DEFAULT 0, sid TEXT, agent TEXT, cur_prompt TEXT,
  head TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS reminders(
  id TEXT PRIMARY KEY, ts TEXT, project TEXT, text TEXT, source TEXT, ref TEXT,
  status TEXT DEFAULT 'open', updated TEXT);
CREATE TABLE IF NOT EXISTS external(
  source TEXT, key TEXT, title TEXT, status TEXT, url TEXT, updated TEXT, project TEXT,
  PRIMARY KEY(source, key));
CREATE TABLE IF NOT EXISTS hook_state(sid TEXT PRIMARY KEY, reminded TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
  kind, ref UNINDEXED, day UNINDEXED, project, body,
  tokenize='unicode61 remove_diacritics 2');
"""

TRIVIAL = re.compile(
    r"^\s*(evet|hay[ıi]r|tamam|ok(ey)?|devam( et)?|olur|peki|yes|no|go|hadi|sa[gğ]ol|"
    r"te[sş]ekk[uü]rler|eyvallah|aynen|onay(l[ıi]yorum)?|1|2|3)\s*[.!?]*\s*$", re.I)
PR_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/(?:pull|issues)/\d+")


def _issue_key_rx():
    """Istege bagli is takip anahtari deseni (or. Jira: "\\b(?:ABC|XYZ)-\\d+\\b").
    ~/.munin/config.json -> "issue_key_regex". Yoksa yalniz GitHub linkleri toplanir."""
    try:
        cfg = json.loads((_munin_home() / "config.json").read_text(encoding="utf-8"))
        rx = str(cfg.get("issue_key_regex") or "").strip()
        return re.compile(rx) if rx else None
    except (OSError, ValueError, re.error, AttributeError):
        return None


ISSUE_KEY = _issue_key_rx()


# --- yardimcilar ---------------------------------------------------------------------------
def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def parse_ts(s: str):
    """ISO (Z ya da ofsetli) -> aware datetime; bozuksa None."""
    if not s:
        return None
    try:
        d = datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.astimezone()


def local_day(ts: str) -> str:
    d = parse_ts(ts)
    return d.astimezone().strftime("%Y-%m-%d") if d else str(ts)[:10]


def local_hm(ts: str) -> str:
    d = parse_ts(ts)
    return d.astimezone().strftime("%H:%M") if d else ""


def is_trivial(text: str) -> bool:
    t = (text or "").strip()
    return not t or (len(t) <= 25 and bool(TRIVIAL.match(t)))


def stable_id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def extract_refs(text: str):
    t = text or ""
    keys = set(ISSUE_KEY.findall(t)) if ISSUE_KEY else set()
    return sorted(set(PR_URL.findall(t)) | keys)


def jl(v) -> str:
    return json.dumps(v if v is not None else [], ensure_ascii=False)


def jload(s, default=None):
    try:
        v = json.loads(s) if s else default
    except (TypeError, ValueError):
        return default if default is not None else []
    return v if v is not None else (default if default is not None else [])


# --- yollar --------------------------------------------------------------------------------
def data_dir(vault: Path) -> Path:
    d = Path(vault) / "data"
    (d / "journal").mkdir(parents=True, exist_ok=True)
    return d


def db_path(vault: Path) -> Path:
    return data_dir(vault) / "munin.db"


def journal_path(vault: Path, ts: str = "") -> Path:
    month = (ts or now_iso())[:7]
    return data_dir(vault) / "journal" / f"{month}.jsonl"


# --- baglanti ------------------------------------------------------------------------------
_OPEN = []


def connect(vault: Path, timeout: float = 10) -> sqlite3.Connection:
    """Kural: yazma islemi kisa tutulur. Ag/model cagrisi sirasinda acik islem birakilmaz
    (hook'lar ayni DB'yi kullanir; uzun kilit = takilan hook)."""
    con = sqlite3.connect(str(db_path(vault)), timeout=timeout)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass
    con.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(files)")}
    if "head" not in cols:   # 2026-11-10 gecisi: ayni boyutta yeniden yazim tespiti
        con.execute("ALTER TABLE files ADD COLUMN head TEXT DEFAULT ''")
    con.execute("INSERT OR IGNORE INTO meta(k, v) VALUES('schema', ?)", (str(SCHEMA_VERSION),))
    con.commit()
    _OPEN.append(con)
    return con


def close_all() -> None:
    while _OPEN:
        try:
            _OPEN.pop().close()
        except sqlite3.Error:
            pass


def meta_get(con, k: str, default: str = "") -> str:
    r = con.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default


def meta_set(con, k: str, v: str) -> None:
    con.execute("INSERT INTO meta(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (k, v))


# --- gunluk + uygulama (event sourcing) ---------------------------------------------------
def journal_append(vault: Path, ev: dict) -> None:
    ev.setdefault("at", now_iso())
    line = json.dumps(ev, ensure_ascii=False) + "\n"
    path = journal_path(vault, ev["at"])
    # Onceki yazim yarida kaldiysa (son satir \n'siz) yeni olay ona yapismasin.
    try:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                line = "\n" + line
    except OSError:
        pass
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)


def emit(vault: Path, con, ev: dict, commit: bool = True) -> None:
    """Olayi once gunluge yaz, sonra DB'ye uygula. Gunluk yazilamazsa DB'ye de yazma.
    commit=False yalniz toplu yazmada (sync_file) kullanilir; cagiran hemen commit eder."""
    ev = dict(ev)
    ev.setdefault("at", now_iso())   # gunluk ve canli DB ayni zaman damgasini gorsun
    journal_append(vault, ev)
    apply(con, ev)
    if commit:
        con.commit()


def _fts_put(con, kind: str, ref: str, day: str, project: str, body: str) -> None:
    con.execute("DELETE FROM fts WHERE ref=?", (ref,))
    if body.strip():
        con.execute("INSERT INTO fts(kind, ref, day, project, body) VALUES(?,?,?,?,?)",
                    (kind, ref, day, project or "", body))


def apply(con, ev: dict) -> None:
    t = ev.get("t")
    if t == "session":
        con.execute(
            "INSERT INTO sessions(sid, agent, project, cwd, transcript, first_ts, last_ts, internal)"
            " VALUES(:sid,:agent,:project,:cwd,:transcript,:first_ts,:last_ts,:internal)"
            " ON CONFLICT(sid) DO UPDATE SET agent=excluded.agent, project=excluded.project,"
            " cwd=excluded.cwd, transcript=excluded.transcript,"
            " first_ts=COALESCE(NULLIF(sessions.first_ts,''), excluded.first_ts),"
            " last_ts=MAX(COALESCE(sessions.last_ts,''), excluded.last_ts),"
            " internal=MAX(sessions.internal, excluded.internal)",
            {"sid": ev["sid"], "agent": ev.get("agent", ""), "project": ev.get("project", ""),
             "cwd": ev.get("cwd", ""), "transcript": ev.get("transcript", ""),
             "first_ts": ev.get("first_ts", ""), "last_ts": ev.get("last_ts", ""),
             "internal": int(bool(ev.get("internal")))})
    elif t == "prompt":
        con.execute(
            "INSERT INTO prompts(id, sid, ts, project, text, trivial, reply, ts_end, commands, files, refs)"
            " VALUES(:id,:sid,:ts,:project,:text,:trivial,:reply,:ts_end,:commands,:files,:refs)"
            " ON CONFLICT(id) DO UPDATE SET reply=excluded.reply, ts_end=excluded.ts_end,"
            " commands=excluded.commands, files=excluded.files, refs=excluded.refs,"
            " project=excluded.project",
            {"id": ev["id"], "sid": ev["sid"], "ts": ev.get("ts", ""), "project": ev.get("project", ""),
             "text": ev.get("text", ""), "trivial": int(is_trivial(ev.get("text", ""))),
             "reply": ev.get("reply", ""), "ts_end": ev.get("ts_end", ""),
             "commands": jl(ev.get("commands")), "files": jl(ev.get("files")),
             "refs": jl(ev.get("refs"))})
        body = ev.get("text", "") + "\n" + (ev.get("reply", "") or "")[:2000]
        _fts_put(con, "mesaj", ev["id"], local_day(ev.get("ts", "")), ev.get("project", ""), body)
    elif t == "task":
        con.execute(
            "INSERT OR REPLACE INTO tasks(id, sid, project, ts_start, ts_end, istek, yapilan,"
            " kararlar, acik, refs, src, created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (ev["id"], ev.get("sid", ""), ev.get("project", ""), ev.get("ts_start", ""),
             ev.get("ts_end", ""), ev.get("istek", ""), ev.get("yapilan", ""),
             jl(ev.get("kararlar")), jl(ev.get("acik")), jl(ev.get("refs")),
             ev.get("src", "agent"), ev.get("at", now_iso())))
        body = "\n".join([ev.get("istek", ""), ev.get("yapilan", ""),
                          *ev.get("kararlar", []), *ev.get("acik", []), *ev.get("refs", [])])
        _fts_put(con, "gorev", ev["id"], local_day(ev.get("ts_end", "")), ev.get("project", ""), body)
        # Gorev ve kapsadigi mesajlar TEK olayda: arada cokme olursa yarim kayit kalmaz.
        con.executemany("UPDATE prompts SET task_id=? WHERE id=? AND task_id IS NULL",
                        [(ev["id"], i) for i in ev.get("prompt_ids") or []])
    elif t == "cover":
        # Yalniz acik mesaji kapatir: ajanin yazdigi gorevi baska bir kayit ezemez.
        ids = ev.get("prompt_ids") or []
        con.executemany("UPDATE prompts SET task_id=? WHERE id=? AND task_id IS NULL",
                        [(ev.get("task_id", "skip"), i) for i in ids])
    elif t == "reopen":
        con.executemany("UPDATE prompts SET task_id=NULL, fill_tries=0 WHERE id=? AND task_id='skip:fill'",
                        [(i,) for i in ev.get("prompt_ids") or []])
    elif t == "fill_try":
        con.executemany("UPDATE prompts SET fill_tries=fill_tries+1 WHERE id=?",
                        [(i,) for i in ev.get("prompt_ids") or []])
    elif t == "reminder":
        con.execute(
            "INSERT INTO reminders(id, ts, project, text, source, ref, status, updated)"
            " VALUES(?,?,?,?,?,?,'open',?) ON CONFLICT(id) DO UPDATE SET text=excluded.text,"
            " updated=excluded.updated",
            (ev["id"], ev.get("at", ""), ev.get("project", ""), ev.get("text", ""),
             ev.get("source", ""), ev.get("ref", ""), ev.get("at", "")))
        _fts_put(con, "hatirlatma", ev["id"], local_day(ev.get("at", "")), ev.get("project", ""),
                 ev.get("text", ""))
    elif t == "reminder_status":
        con.execute("UPDATE reminders SET status=?, updated=? WHERE id=?",
                    (ev.get("status", "done"), ev.get("at", ""), ev["id"]))
    elif t == "external":
        con.execute(
            "INSERT INTO external(source, key, title, status, url, updated, project)"
            " VALUES(?,?,?,?,?,?,?) ON CONFLICT(source, key) DO UPDATE SET title=excluded.title,"
            " status=excluded.status, url=excluded.url, updated=excluded.updated,"
            " project=excluded.project",
            (ev["source"], ev["key"], ev.get("title", ""), ev.get("status", ""), ev.get("url", ""),
             ev.get("updated", ""), ev.get("project", "")))
    elif t == "meta":
        meta_set(con, ev["k"], ev.get("v", ""))


def rebuild(vault: Path) -> dict:
    """DB'yi gunlukten bastan kur. Dosya ofsetleri sifirlanir (sonraki sync idempotent).
    Eski DB `munin.db.old` olarak kalir. Baska surec DB'yi tutuyorsa (hook) hata verir: tekrar dene."""
    close_all()
    p = db_path(vault)
    for suffix in ("", "-wal", "-shm"):
        q = Path(str(p) + suffix)
        if q.exists():
            q.replace(Path(str(q) + ".old"))
    con = connect(vault)
    stats = {"olay": 0, "bozuk": 0}
    for jf in sorted((data_dir(vault) / "journal").glob("*.jsonl")):
        with open(jf, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                    apply(con, ev)
                    stats["olay"] += 1
                except (ValueError, KeyError, sqlite3.Error):
                    stats["bozuk"] += 1
    con.commit()
    con.close()
    return stats


def search(con, query: str, k: int = 10, project: str = ""):
    words = re.findall(r"\w+", query or "", flags=re.U)
    if not words:
        return []
    q = " ".join(f'"{w}"*' for w in words)
    sql = ("SELECT kind, ref, day, project, snippet(fts, 4, '[', ']', ' … ', 18) AS snip"
           " FROM fts WHERE fts MATCH ?")
    args = [q]
    if project:
        sql += " AND project=?"
        args.append(project)
    sql += " ORDER BY rank LIMIT ?"
    args.append(k)
    try:
        return [dict(r) for r in con.execute(sql, args)]
    except sqlite3.OperationalError:
        return []
