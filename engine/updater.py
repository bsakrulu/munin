#!/usr/bin/env python3
"""munin updater: surum kontrolu ve kendini guncelleme. Yalniz standart kutuphane, kabuk yok.

Kaynak: GitHub Releases (etiket vX.Y.Z). Otomatik: yalniz releases/latest. Elle: releases/latest ->
tags -> main dalindaki VERSION. Arsivdeki VERSION etiketle ayni olmali.
Guncelleme: ZIP indir -> dogrula -> guvenli ac -> ~/.munin/kaynak'a yerlestir (oncekisi
~/.munin/kaynak-onceki) -> install.py --apply --from-config (mevcut cevaplar korunur).
Kurucu catisma bildirirse (cikis 3) hicbir sey zorlanmaz; kaynak eski haline doner.

Otomatik (maintain, gunde en fazla bir kez, arka planda): ayni ana surum (minor/patch) ise
kendiliginden kurar ve saglik kontrolu (doktor) yapar; olmazsa geri alir ve oturum basinda bir kez
soyler. Ana surum (major) asla otomatik kurulmaz; gunde bir kez sorulur.
Ayarlar: auto_check=false -> ag hic kullanilmaz; auto_update=false -> yalniz haber verilir.
Kaynak sabitleme: gozetimsiz (otomatik) guncelleme YALNIZ DEFAULT_REPO'dan ve yalniz HTTPS ile
api.github.com / github.com / codeload.github.com'dan; baska alana yonlendirme reddedilir. Config
`source_repo` yalniz elle `munin guncelle`de, acik uyariyla kullanilir.
Test: MUNIN_UPDATE_BASE=<taban url> (ornek file:///...) yalniz MUNIN_TEST=1 iken GitHub yerine kullanilir.
"""

import datetime
import http.client
import io
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

DEFAULT_REPO = "emirdegirmenci/munin"      # tek yer; config `source_repo` yalniz elle guncellemede
CODE_HOSTS = frozenset({"api.github.com", "github.com", "codeload.github.com"})   # kod/surum bilgisi
TEXT_HOSTS = CODE_HOSTS | {"raw.githubusercontent.com"}                         # yalniz okunacak metin
UA = "munin-updater"
ZIP_MAX = 20 * 1024 * 1024                  # indirilen ZIP (depo arsivi birkac MB)
CD_MAX = 4 * 1024 * 1024                    # merkezi dizin boyutu
UNZIP_MAX = 150 * 1024 * 1024               # acilmis toplam boyut
MAX_ENTRIES = 5000
DOWNLOAD_DEADLINE = 120                     # sn; tek indirmenin TOPLAM suresi (soket zaman asimindan bagimsiz)
INSTALL_TIMEOUT = 600                       # sn; kurucu / doktor alt sureci
LOCK_STALE = 60 * 60                        # sn; daha eski kilit sahipsiz sayilir (> indirme + kurulum + doktor)
NOTICE_MAX = 400
NET_ERRORS = (OSError, ValueError, http.client.HTTPException)   # URLError/timeout OSError'dur


# --- yollar / ayar --------------------------------------------------------------------------------
def munin_home() -> Path:
    env = os.environ.get("MUNIN_HOME", "").strip()
    return Path(env).expanduser().resolve() if env else Path.home() / ".munin"


def _load_json(p: Path) -> dict:
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def load_config() -> dict:
    return _load_json(munin_home() / "config.json")


def save_config(cfg: dict) -> None:
    p = munin_home() / "config.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def repo_slug(cfg: dict = None, manual: bool = False) -> str:
    """Gozetimsiz (manual=False): her zaman DEFAULT_REPO. Elle: config `source_repo` (gecerliyse)."""
    if not manual:
        return DEFAULT_REPO
    s = str((load_config() if cfg is None else cfg).get("source_repo") or DEFAULT_REPO).strip()
    return s if re.fullmatch(r"[\w.-]+/[\w.-]+", s) else DEFAULT_REPO


def repo_warning(cfg: dict = None) -> str:
    s = repo_slug(cfg, manual=True)
    return "" if s == DEFAULT_REPO else (f"UYARI: resmi depo ({DEFAULT_REPO}) yerine ayarlardaki '{s}' "
                                         "deposu kullanılıyor (source_repo). Bu depoya güvendiğinden emin ol.")


def installed_version(cfg: dict = None) -> str:
    cfg = load_config() if cfg is None else cfg
    return str(cfg.get("version") or _load_json(munin_home() / "install-state.json").get("version")
               or "0.0.0")


def source_dir() -> Path:
    """Kurulumun yapildigi kaynak klasor (manifest), yoksa ~/.munin/kaynak."""
    r = _load_json(munin_home() / "install-state.json").get("repo")
    return Path(r) if r else munin_home() / "kaynak"


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except OSError:
        return False


def _log(msg: str) -> None:
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} [guncelle] {msg}"
    try:
        munin_home().mkdir(parents=True, exist_ok=True)
        with open(munin_home() / "guncelleme.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


# --- semver --------------------------------------------------------------------------------------
_SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def parse(v):
    """'v1.2.3' -> karsilastirilabilir anahtar; gecersizse None. Ön sürüm (1.2.3-rc1) < 1.2.3."""
    m = _SEMVER.match(str(v or "").strip())
    if not m:
        return None
    core = tuple(int(x) for x in m.groups()[:3])
    pre = m.group(4)
    if not pre:
        return core + (1, ())
    ids = tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split("."))
    return core + (0, ids)


def plain(v) -> str:
    """'v1.2.3' -> '1.2.3'"""
    return str(v or "").strip().lstrip("vV")


def newer(a, b) -> bool:
    """a, b'den yeni mi? Gecersiz a -> False; gecersiz b (bilinmeyen kurulu surum) -> True."""
    pa, pb = parse(a), parse(b)
    if pa is None:
        return False
    return pb is None or pa > pb


def is_major(new, cur) -> bool:
    pn, pc = parse(new), parse(cur)
    return bool(pn and pc and pn[0] > pc[0])


# --- ag ------------------------------------------------------------------------------------------
def _test_mode() -> bool:
    return os.environ.get("MUNIN_TEST") == "1" and bool(os.environ.get("MUNIN_UPDATE_BASE", "").strip())


def _bases():
    if _test_mode():
        b = os.environ["MUNIN_UPDATE_BASE"].strip().rstrip("/")
        return b + "/api", b + "/web", b + "/raw"
    return "https://api.github.com", "https://github.com", "https://raw.githubusercontent.com"


def _validate_url(url: str, hosts) -> str:
    """Gercek modda yalniz https + izinli alan adi. -> alan adi. Test modunda file:// da olur."""
    u = urllib.parse.urlsplit(url)
    if _test_mode() and u.scheme == "file":
        return "file"
    host = (u.hostname or "").lower()
    if u.scheme != "https" or host not in hosts or u.username or u.password:
        raise ValueError(f"izin verilmeyen adres: {u.scheme}://{host}")
    return host


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Yonlendirme yalniz izinli HTTPS alan adlarina (github.com -> codeload.github.com gibi)."""

    def __init__(self, hosts):
        super().__init__()
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            _validate_url(newurl, self.hosts)
        except ValueError as e:
            raise urllib.error.HTTPError(newurl, code, f"yönlendirme reddedildi ({e})", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_opener(hosts):
    return urllib.request.build_opener(_SafeRedirect(hosts))


def _get(url: str, timeout: float, limit: int, api: bool = False, hosts=CODE_HOSTS) -> bytes:
    _validate_url(url, hosts)
    headers = {"User-Agent": UA}
    if api:
        headers["Accept"] = "application/vnd.github+json"
    req = urllib.request.Request(url, headers=headers)
    deadline = time.monotonic() + DOWNLOAD_DEADLINE
    buf = bytearray()
    with _build_opener(hosts).open(req, timeout=timeout) as r:
        final = r.geturl() if hasattr(r, "geturl") else url
        host = _validate_url(final, hosts)      # son adres de izinli olmali
        while True:
            chunk = r.read(64 * 1024)
            if not chunk:
                break
            buf += chunk
            if len(buf) > limit:
                raise ValueError(f"yanıt çok büyük (> {limit // (1024 * 1024) or 1} MB)")
            if time.monotonic() > deadline:
                raise TimeoutError(f"indirme {DOWNLOAD_DEADLINE} sn içinde bitmedi")
    data = bytes(buf)
    if not api:
        _log(f"indirildi: {host} ({len(data)} bayt) {urllib.parse.urlsplit(final).path[:120]}")
    return data


def check(timeout: float = 5, cfg: dict = None, manual: bool = False) -> dict:
    """Son surumu bul. Ag yoksa ok=False; hicbir sey yazmaz. manual=False: yalniz resmi depo."""
    cfg = load_config() if cfg is None else cfg
    cur = installed_version(cfg)
    repo = repo_slug(cfg, manual=manual)
    api, web, raw = _bases()
    info = {"ok": False, "current": cur, "repo": repo}
    errors = []
    try:
        d = json.loads(_get(f"{api}/repos/{repo}/releases/latest", timeout, 2_000_000, api=True))
        tag = str(d.get("tag_name") or "")
        if parse(tag) and not d.get("draft") and not d.get("prerelease"):
            info.update(ok=True, tag=tag, source="release", zipball_url=d.get("zipball_url", ""),
                        tarball_url=d.get("tarball_url", ""), body=str(d.get("body") or "")[:20000])
    except NET_ERRORS as e:
        errors.append(f"release: {e}")
    # Yedek yollar (etiket listesi, main'deki VERSION) YALNIZ elle guncellemede; otomatik guncelleme
    # yalniz yayinlanmis bir GitHub Release'ten olur.
    if not info["ok"] and manual:
        try:
            tags = json.loads(_get(f"{api}/repos/{repo}/tags", timeout, 2_000_000, api=True))
            good = [str(t.get("name")) for t in tags if isinstance(t, dict) and parse(t.get("name"))
                    and parse(t.get("name"))[3] == 1]
            if good:
                tag = max(good, key=parse)
                info.update(ok=True, tag=tag, source="tags")
        except NET_ERRORS as e:
            errors.append(f"tags: {e}")
    if not info["ok"] and manual:
        try:
            ver = _get(f"{raw}/{repo}/main/VERSION", timeout, 1000,
                       hosts=TEXT_HOSTS).decode("utf-8", "replace").strip()
            if parse(ver):
                info.update(ok=True, tag="v" + plain(ver), source="version")
        except NET_ERRORS as e:
            errors.append(f"version: {e}")
    if not info["ok"]:
        info["error"] = "; ".join(errors)[:400] or "sürüm bulunamadı"
        return info
    info["latest"] = plain(info["tag"])
    info["zip_url"] = (f"{web}/{repo}/archive/refs/heads/main.zip" if info["source"] == "version"
                       else f"{web}/{repo}/archive/refs/tags/{info['tag']}.zip")
    info["newer"] = newer(info["latest"], cur)
    info["major"] = is_major(info["latest"], cur)
    return info


def remote_changelog(info: dict, timeout: float = 5) -> str:
    _api, _web, raw = _bases()
    ref = "main" if info.get("source") == "version" else info.get("tag", "main")
    try:
        return _get(f"{raw}/{info.get('repo') or DEFAULT_REPO}/{ref}/CHANGELOG.md", timeout,
                    1_000_000, hosts=TEXT_HOSTS).decode("utf-8", "replace")
    except NET_ERRORS:
        return ""


# --- CHANGELOG -----------------------------------------------------------------------------------
_HEAD = re.compile(r"(?m)^## \[?v?(\d+\.\d+\.\d+[0-9A-Za-z.+-]*)\]?.*$")


def sections(text: str) -> list:
    """[(surum, bolum metni)] (yeniden eskiye, dosyadaki sirayla)."""
    heads = list(_HEAD.finditer(text or ""))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out.append((m.group(1), text[m.start():end].strip()))
    return out


def between(text: str, old, new) -> str:
    """old < surum <= new olan bolumler."""
    keep = [body for v, body in sections(text)
            if newer(v, old) and not newer(v, new)]
    return "\n\n".join(keep)


def section(text: str, version) -> str:
    for v, body in sections(text):
        if plain(v) == plain(version):
            return body
    return ""


def bullets(text: str, n: int = 3) -> list:
    out = []
    for ln in (text or "").splitlines():
        if ln.startswith("- "):
            out.append(ln[2:].strip())
            if len(out) >= n:
                break
    return out


# --- kilit ---------------------------------------------------------------------------------------
def lock_path() -> Path:
    return munin_home() / "kurulum.lock"


def lock_owner() -> str:
    """Gecerli (bayat olmayan) kilidin jetonu; yoksa ''."""
    p = lock_path()
    try:
        if time.time() - p.stat().st_mtime > LOCK_STALE:
            return ""
        return p.read_text(encoding="utf-8").strip() or "?"
    except OSError:
        return ""


def _break_stale(p: Path) -> None:
    """Bayat kilidi atomik olarak kenara al; kenara alinan taze cikarsa (yaris) geri koymaya calis."""
    try:
        before = p.read_text(encoding="utf-8")
        if time.time() - p.stat().st_mtime <= LOCK_STALE:
            return
        aside = p.with_name(f"{p.name}.bayat-{os.getpid()}-{time.time_ns()}")
        os.rename(p, aside)
        if aside.read_text(encoding="utf-8") != before:
            try:
                os.rename(aside, p)        # baskasinin taze kilidiydi: hedef bossa geri koy
            except OSError:
                pass
        else:
            aside.unlink()
    except OSError:
        pass


def acquire_lock() -> str:
    """Kilidi ATOMIK al (O_EXCL) -> jeton; alinamazsa ''. Kontrol-sonra-al yok."""
    p = lock_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}-{time.time_ns()}"
    for _ in range(2):
        try:
            fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            _break_stale(p)
            continue
        except OSError:
            return ""
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(token)
        return token
    return ""


def release_lock(token: str) -> None:
    if not token:
        return
    p = lock_path()
    try:
        if p.read_text(encoding="utf-8").strip() == token:
            p.unlink()
    except OSError:
        pass


# --- guvenli acma --------------------------------------------------------------------------------
class UnsafeArchive(Exception):
    pass


EOCD_SIG = b"PK\x05\x06"
ZIP64_LOCATOR_SIG = b"PK\x06\x07"


def check_eocd(data: bytes) -> int:
    """ZipFile her seyi ayristirmadan ONCE: EOCD kaydindan girdi sayisi ve merkezi dizin boyutu.
    ZIP64, eksik/bozuk EOCD, fazla girdi ya da dev dizin reddedilir. -> girdi sayisi."""
    tail_start = max(0, len(data) - (22 + 65535))
    i = data.rfind(EOCD_SIG, tail_start)
    if i < 0 or len(data) - i < 22:
        raise UnsafeArchive("ZIP sonu kaydı (EOCD) bulunamadı")
    _sig, disk, cd_disk, n_disk, n_total, cd_size, cd_off, _clen = struct.unpack("<4s4H2LH", data[i:i + 22])
    zip64 = i >= 20 and data[i - 20:i - 16] == ZIP64_LOCATOR_SIG     # ZIP64 bulucu EOCD'den hemen once
    if zip64 or 0xFFFF in (disk, cd_disk, n_disk, n_total) or 0xFFFFFFFF in (cd_size, cd_off):
        raise UnsafeArchive("ZIP64 arşivi desteklenmiyor")
    if disk or cd_disk or n_disk != n_total:
        raise UnsafeArchive("çok parçalı ZIP desteklenmiyor")
    if n_total > MAX_ENTRIES:
        raise UnsafeArchive(f"çok fazla dosya ({n_total})")
    if cd_size > CD_MAX or cd_off + cd_size > i:
        raise UnsafeArchive("merkezi dizin boyutu geçersiz")
    return n_total


def safe_extract(data: bytes, dest: Path) -> Path:
    """ZIP'i dest'e ac; mutlak yol, '..', surucu harfi, sembolik bag ve boyut asimini reddet.
    -> install.py iceren kok klasor."""
    dest = Path(dest)
    check_eocd(data)
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise UnsafeArchive(f"bozuk ZIP: {e}")
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise UnsafeArchive(f"çok fazla dosya ({len(infos)})")
    total = 0
    plan = []
    for zi in infos:
        name = zi.filename.replace("\\", "/")
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in parts:
            raise UnsafeArchive(f"güvensiz yol: {zi.filename}")
        mode = (zi.external_attr >> 16) & 0xFFFF
        if stat.S_ISLNK(mode):
            raise UnsafeArchive(f"sembolik bağ: {zi.filename}")
        total += zi.file_size
        if total > UNZIP_MAX:
            raise UnsafeArchive("açılmış boyut sınırı aşıldı")
        if parts:
            plan.append((zi, parts))
    dest.mkdir(parents=True, exist_ok=True)
    root_res = dest.resolve()
    for zi, parts in plan:
        target = dest.joinpath(*parts)
        if root_res not in target.resolve().parents and target.resolve() != root_res:
            raise UnsafeArchive(f"güvensiz yol: {zi.filename}")
        if zi.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(zi) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out)
    if (dest / "install.py").is_file():
        return dest
    cands = [d for d in dest.iterdir() if d.is_dir() and (d / "install.py").is_file()]
    if len(cands) != 1:
        raise UnsafeArchive("ZIP içinde install.py olan tek bir kök klasör bulunamadı")
    return cands[0]


# --- kurucu / doktor -----------------------------------------------------------------------------
def _env(token: str) -> dict:
    env = dict(os.environ)
    env["MUNIN_LOCK_TOKEN"] = token or ""
    # MUNIN_HOME'u burada UYDURMA: kurucu onu resolve() eder; kisa (8.3) ya da sembolik bagli ev yolunda
    # manifest anahtarlari degisir ve her dosya "catisma" sayilir. Yalniz zaten verilmisse aynen gecer.
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_installer(src: Path, token: str):
    """-> (cikis kodu, cikti). Mevcut config.json cevaplariyla yeniden uygular."""
    try:
        r = subprocess.run([sys.executable, str(Path(src) / "install.py"), "--apply", "--from-config"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=INSTALL_TIMEOUT, env=_env(token), cwd=str(munin_home()))
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"kurucu çalıştırılamadı: {e}"


def run_doctor(token: str = "", hooks: bool = True):
    """Saglik kontrolu; hooks=True: kurulu her hook ornek girdiyle calistirilir."""
    cli = munin_home() / "engine" / "munin_cli.py"
    try:
        r = subprocess.run([sys.executable, str(cli), "doktor", "--hizli", *(["--hooklar"] if hooks else [])], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300, env=_env(token),
                           cwd=str(munin_home()))
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"doktor çalıştırılamadı: {e}"


def _conflict_lines(output: str) -> list:
    return [ln.strip()[2:] for ln in output.splitlines() if ln.strip().startswith("- ")][:10]


def explain_install_failure(rc: int, output: str) -> str:
    if rc == 3:
        lines = _conflict_lines(output)
        if "başka bir Munin" in output:
            return ("Bu bilgisayarda başka bir Munin kurulumu görünüyor; üstüne yazmadım. "
                    "Hangisini kullanmak istediğini birlikte netleştirelim.")
        return ("Yeni sürümü kurmadım, çünkü senin değiştirdiğin Munin dosyaları var (üstüne yazmamak için "
                "durdum):\n" + "\n".join(f"  - {x}" for x in lines)
                + "\nNe yapalım: değişikliğini geri alıp tekrar deneyebiliriz ya da dosyayı yedekleyip "
                  "üstüne yazabiliriz (yalnız sen istersen). Şu an hiçbir şey değişmedi.")
    if rc == 4:
        return "Claude Code sürümün eski; önce Claude Code'u güncelle (`claude update`), sonra tekrar dene."
    if rc == 5:
        return "Başka bir Munin kurulumu/güncellemesi sürüyor; biraz sonra tekrar dene."
    if rc == 6:
        return ("Munin'in motor klasörü o an kullanımdaydı, değiştiremedim; hiçbir şey değişmedi. Biraz sonra "
                "(gerekirse Claude oturumlarını kapatıp) tekrar dene.")
    if rc == 2:
        return "Claude ayar dosyası (settings.json) okunamadı; önce onu düzeltelim. Hiçbir şey değişmedi."
    tail = " ".join(output.strip().splitlines()[-2:])[:200]
    return f"Kurucu hata verdi (çıkış {rc}): {tail}"


# --- kaynak yerlestirme --------------------------------------------------------------------------
def _rmtree(p: Path) -> None:
    def _onerr(func, path, _exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError:
            pass
    if Path(p).exists():
        shutil.rmtree(p, onerror=_onerr)


_IGNORE = shutil.ignore_patterns(".git", "__pycache__", "*.pyc")


RENAME_TRIES = 5
RENAME_DELAY = 0.4                          # sn; Windows'ta acik dosya/antivirus kilidi icin artan bekleme
_replace = os.replace                       # testler hatayi buradan taklit eder


def _rename_retry(src: Path, dst: Path) -> None:
    """Klasoru tek adimda yeniden adlandir; kilitliyse birkac kez dene, olmazsa son hatayi firlat.
    Basarisiz deneme kaynaga dokunmaz (os.replace atomiktir)."""
    last = None
    for i in range(RENAME_TRIES):
        try:
            _replace(src, dst)
            return
        except OSError as e:
            last = e
            time.sleep(RENAME_DELAY * (i + 1))
    raise last


class _Swap:
    """Yeni kaynagi ~/.munin/kaynak'a koyar; basarida eskisini kaynak-onceki yapar, hatada geri koyar.

    Etkin kaynak HICBIR hatada silinmez: once tam kopyasi (.kaynak-geri) alinir, sonra yalniz yeniden
    adlandirilir. return_new_to: hata olursa yeni kaynak silinmez, bu klasore geri tasinir (geri al)."""

    def __init__(self, new_root: Path, return_new_to: Path = None):
        mh = munin_home()
        self.cur, self.prev = mh / "kaynak", mh / "kaynak-onceki"
        self.backup, self.copy = mh / ".kaynak-geri", mh / ".kaynak-onceki-yeni"
        self.aside, self.failed = mh / ".kaynak-eski", mh / ".kaynak-hatali"
        self.new_root = Path(new_root)
        self.return_new_to = return_new_to
        self.old_src = source_dir()
        self.placed = self.moved_old = False

    def place(self) -> None:
        for d in (self.backup, self.copy, self.aside, self.failed):
            _rmtree(d)
        self.old_is_cur = _same(self.old_src, self.cur)
        if not self.old_is_cur and (self.old_src / "install.py").is_file():
            shutil.copytree(self.old_src, self.copy, ignore=_IGNORE)
        if self.cur.exists():
            shutil.copytree(self.cur, self.backup, ignore=shutil.ignore_patterns("__pycache__"))
            _rename_retry(self.cur, self.aside)          # olmazsa: kaynak yerinde, hicbir sey degismedi
            self.moved_old = True
        try:
            _rename_retry(self.new_root, self.cur)
        except OSError:
            if self.moved_old:
                _rename_retry(self.aside, self.cur)
                self.moved_old = False
            raise
        self.placed = True

    def commit(self) -> None:
        keep = self.aside if self.old_is_cur else self.copy
        if (keep / "install.py").is_file():
            try:
                _rmtree(self.prev)
                _rename_retry(keep, self.prev)
            except OSError:
                pass                                       # onceki kopya tutulamadi: etkin kurulum saglam
        for d in (self.aside, self.copy, self.backup):
            _rmtree(d)
        self.placed = False

    def restore(self) -> bool:
        """Etkin kaynagi eski haline getir. -> basarili mi."""
        ok = True
        if self.placed:
            back = self.return_new_to or self.failed
            try:
                _rename_retry(self.cur, back)
            except OSError:
                ok = False
            if ok and self.moved_old:
                try:
                    _rename_retry(self.aside, self.cur)
                except OSError:
                    ok = False
            if self.moved_old and not (self.cur / "install.py").is_file() and (self.backup / "install.py").is_file():
                try:
                    _rmtree(self.cur)                      # yalniz yarim kalmis kopya olabilir
                    shutil.copytree(self.backup, self.cur)
                    ok = True
                except OSError:
                    ok = False
            if self.return_new_to is None:
                _rmtree(self.failed)
            self.placed = False
        _rmtree(self.copy)
        if ok:
            _rmtree(self.aside)
            _rmtree(self.backup)
        return ok


# --- canli kurulum yedegi (B2) -------------------------------------------------------------------
def _skills_root() -> Path:
    return Path.home() / ".claude" / "skills"


def _owned_skill_dirs(manifest: dict) -> set:
    root = _skills_root()
    out = set()
    for path in (manifest.get("files") or {}):
        t = Path(path)
        try:
            out.add(t.relative_to(root).parts[0])
        except (ValueError, IndexError):
            continue
    return out


def _hook_markers() -> list:
    mh = munin_home()
    return [(mh / "engine" / "hooks.py").as_posix(), (mh / "packs").as_posix() + "/"]


def _our_hooks(d: dict) -> list:
    import settings_io
    out = []
    for ev, groups in (d.get("hooks") or {}).items():
        for g in groups or []:
            for h in g.get("hooks") or []:
                if settings_io._is_ours(h, _hook_markers()):
                    out.append([ev, g.get("matcher"), h])
    return out


def _read_bytes(p: Path):
    try:
        return Path(p).read_bytes()
    except OSError:
        return None


def _write_bytes(p: Path, data) -> None:
    p = Path(p)
    if data is None:
        p.unlink(missing_ok=True)
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".munin.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, p)


def _snapshot() -> dict:
    """Kurucu calismadan ONCE canli kurulumun yedegi: motor, paketler, sahip olunan skill'ler,
    config.json, install-state.json, CLAUDE.md ve settings.json'daki Munin hook'lari."""
    import settings_io
    mh = munin_home()
    snap_dir = mh / ".guncelleme-yedek"
    _rmtree(snap_dir)
    snap_dir.mkdir(parents=True)
    manifest = _load_json(mh / "install-state.json")
    for name in ("engine", "packs"):
        if (mh / name).is_dir():
            shutil.copytree(mh / name, snap_dir / name, ignore=shutil.ignore_patterns("__pycache__"))
    skills = sorted(_owned_skill_dirs(manifest))
    for name in skills:
        if (_skills_root() / name).is_dir():
            shutil.copytree(_skills_root() / name, snap_dir / "skills" / name)
    try:
        hooks = _our_hooks(settings_io.load())
    except settings_io.SettingsError:
        hooks = None
    return {"dir": snap_dir, "skills": skills, "hooks": hooks,
            "version": installed_version(),
            "files": {"config": _read_bytes(mh / "config.json"),
                      "manifest": _read_bytes(mh / "install-state.json"),
                      "claude_md": _read_bytes(Path.home() / ".claude" / "CLAUDE.md")}}


def _restore_dir(snap: Path, live: Path) -> None:
    """live'i snap'in kopyasiyla degistir (yeniden adlandirarak); snap yoksa live kaldirilir."""
    stage, bad = live.with_name(f".{live.name}-geri"), live.with_name(f".{live.name}-hatali")
    _rmtree(stage)
    _rmtree(bad)
    if snap.is_dir():
        shutil.copytree(snap, stage)
    if live.exists():
        _rename_retry(live, bad)
    if snap.is_dir():
        _rename_retry(stage, live)
    _rmtree(bad)


def _restore_snapshot(snap: dict, failed_version: str = "") -> list:
    """Yedegi geri koy. -> geri konamayan parcalar (bos liste = tamamen geri dondu)."""
    import settings_io
    mh = munin_home()
    problems = []
    for name in ("engine", "packs"):
        try:
            _restore_dir(snap["dir"] / name, mh / name)
        except OSError as e:
            problems.append(f"{name}: {e}")
    new_manifest = _load_json(mh / "install-state.json")
    for name in sorted(set(snap["skills"]) | _owned_skill_dirs(new_manifest)):
        try:
            _restore_dir(snap["dir"] / "skills" / name, _skills_root() / name)
        except OSError as e:
            problems.append(f"skill {name}: {e}")
    files = snap["files"]
    try:
        _write_bytes(mh / "install-state.json", files["manifest"])
        cm = Path.home() / ".claude" / "CLAUDE.md"
        if _read_bytes(cm) != files["claude_md"]:
            _write_bytes(cm, files["claude_md"])
        cfg = json.loads(files["config"].decode("utf-8-sig")) if files["config"] else {}
        cfg["version"] = snap["version"]
        if failed_version:
            cfg["failed_version"] = failed_version
        save_config(cfg)
    except (OSError, ValueError) as e:
        problems.append(f"ayar dosyaları: {e}")
    if snap["hooks"] is not None:
        def _put(d):
            settings_io.remove_hooks(d, _hook_markers())
            for ev, matcher, h in snap["hooks"]:
                settings_io.add_hook(d, ev, h, matcher)
        try:
            settings_io.update(_put, backup_root=mh / "backups")
        except settings_io.SettingsError as e:
            problems.append(f"settings.json: {e}")
    if not problems:
        _rmtree(snap["dir"])
    return problems


def _drop_snapshot(snap: dict) -> None:
    _rmtree(snap["dir"])


# --- guncelle / geri al --------------------------------------------------------------------------
def _res(status: str, message: str, **kw) -> dict:
    ok = status in ("guncel", "guncellendi", "geri-alindi")
    return {"ok": ok, "status": status, "message": message, **kw}


def update(auto: bool = False, run_doctor_after: bool = True, info: dict = None,
           timeout: float = 60, token: str = "") -> dict:
    """Son surumu kur. Sonuc sozlugu; hicbir zaman --force kullanmaz. token: cagiran kilidi tutuyorsa.
    Kurucu ya da doktor basarisizsa canli kurulum (motor, skill, hook, ayar) yedekten geri konur."""
    own = "" if token else acquire_lock()
    if not (token or own):
        return _res("kilit", "Başka bir Munin kurulumu ya da güncellemesi sürüyor; biraz sonra tekrar dene.")
    try:
        r = _update_locked(token or own, auto, run_doctor_after, info, timeout)
    finally:
        release_lock(own)
    _log(f"{'otomatik' if auto else 'elle'} {r.get('from', '?')} -> {r.get('to', '?')}: {r['status']} "
         f"{r['message'][:160]!r}")
    return r


def _update_locked(token, auto, run_doctor_after, info, timeout) -> dict:
    cfg = load_config()
    if not cfg:
        return _res("hata", "Munin kurulu görünmüyor (~/.munin/config.json yok). Önce KURULUM.md ile kur.")
    cur = installed_version(cfg)
    info = info or check(timeout=min(timeout, 10), cfg=cfg, manual=not auto)
    warn = "" if auto else repo_warning(cfg)
    if warn and info.get("repo") != DEFAULT_REPO:
        print(warn)
    if not info.get("ok"):
        return _res("ag", "Son sürüm bilgisine ulaşılamadı (internet ya da GitHub erişimi yok). "
                          "Hiçbir şey değişmedi.", detail=info.get("error", ""), **{"from": cur})
    new = info["latest"]
    if not newer(new, cur):
        return _res("guncel", f"Munin zaten güncel ({cur}).", **{"from": cur, "to": cur})
    base = {"from": cur, "to": new}
    try:
        data = _get(info["zip_url"], timeout, ZIP_MAX)
    except NET_ERRORS as e:
        return _res("ag", f"Yeni sürüm ({new}) indirilemedi ({str(e)[:120]}). Hiçbir şey değişmedi.", **base)
    if not zipfile.is_zipfile(io.BytesIO(data)):
        return _res("hata", "İndirilen dosya geçerli bir ZIP değil; hiçbir şey değişmedi.", **base)
    work = munin_home() / ".guncelleme-tmp"
    _rmtree(work)
    try:
        try:
            root = safe_extract(data, work)
        except (UnsafeArchive, OSError) as e:
            return _res("hata", f"İndirilen ZIP güvenli değil ya da açılamadı ({e}); hiçbir şey değişmedi.",
                        **base)
        got = (root / "VERSION").read_text(encoding="utf-8").strip() if (root / "VERSION").is_file() else ""
        if not parse(got):
            return _res("hata", "İndirilen sürümde geçerli VERSION yok; hiçbir şey değişmedi.", **base)
        if plain(got) != plain(new):
            return _res("hata", f"İndirilen arşivdeki sürüm ({plain(got)}) etiketle uyuşmuyor ({new}); "
                                "hiçbir şey değişmedi.", **base)
        if not newer(got, cur) or (auto and is_major(got, cur)):
            return _res("hata", f"İndirilen sürüm ({plain(got)}) otomatik kurulamaz (ana sürüm ya da eski); "
                                "hiçbir şey değişmedi.", **base)
        base["to"] = new = plain(got)
        notes = between((root / "CHANGELOG.md").read_text(encoding="utf-8", errors="replace")
                        if (root / "CHANGELOG.md").is_file() else "", cur, new)
        snap = _snapshot()
        swap = _Swap(root)
        try:
            swap.place()
        except OSError as e:
            swap.restore()
            _drop_snapshot(snap)
            return _res("hata", f"Kaynak klasörü değiştirilemedi ({e}); etkin kurulum değişmedi.", **base)

        def _fail(status, message, **extra):
            problems = _restore_snapshot(snap, failed_version=new)
            src_ok = swap.restore()
            if problems or not src_ok:
                message += (" DİKKAT: eski kurulum tam geri konamadı (" + "; ".join(problems or ["kaynak"])[:200]
                            + "); 'munin doktor' ile birlikte bakalım.")
            return _res(status, message, **extra, **base)

        rc, out = run_installer(swap.cur, token)
        if rc != 0:
            return _fail("catisma" if rc == 3 else "hata", explain_install_failure(rc, out), output=out[-2000:])
        if run_doctor_after:
            drc, dout = run_doctor(token, hooks=True)
            if drc != 0:
                why = next((ln.strip() for ln in dout.splitlines() if ln.strip().startswith("✗")), "")
                return _fail("dogrulama", f"Yeni sürüm ({new}) sağlık kontrolünden geçemedi"
                                          f"{' (' + why[:120] + ')' if why else ''}; önceki sürüme geri dönüldü.",
                             doctor=dout[-2000:])
        swap.commit()
        _drop_snapshot(snap)
        cfg = load_config()
        cfg["previous_version"] = cur
        cfg.setdefault("source_repo", info.get("repo") or DEFAULT_REPO)
        cfg.pop("auto_skip_version", None)
        cfg.pop("failed_version", None)
        save_config(cfg)
        return _res("guncellendi", f"Munin {cur} → {new} güncellendi. Yeni bir Claude oturumu açınca "
                                   "geçerli olur.", notes=notes, **base)
    finally:
        _rmtree(work)


def rollback() -> dict:
    token = acquire_lock()
    if not token:
        return _res("kilit", "Başka bir Munin kurulumu ya da güncellemesi sürüyor; biraz sonra tekrar dene.")
    try:
        cur = installed_version()
        r = _rollback_locked(token)
        if r["ok"]:
            cfg = load_config()
            cfg["auto_skip_version"] = cur      # otomatik guncelleme ayni surumu hemen geri kurmasin
            save_config(cfg)
    finally:
        release_lock(token)
    _log(f"geri-al: {r['status']} {r['message'][:160]!r}")
    return r


def _rollback_locked(token: str) -> dict:
    mh = munin_home()
    prev, stage = mh / "kaynak-onceki", mh / ".kaynak-geri-al"
    if not (prev / "install.py").is_file():
        return _res("hata", "Geri dönülecek önceki sürüm yok (~/.munin/kaynak-onceki bulunamadı).")
    before = installed_version()
    _rmtree(stage)
    try:
        _rename_retry(prev, stage)
    except OSError as e:
        return _res("hata", f"Önceki sürüm klasörü taşınamadı ({e}); hiçbir şey değişmedi.")
    swap = _Swap(stage, return_new_to=prev)
    try:
        swap.place()
    except OSError as e:
        try:
            _rename_retry(stage, prev)
        except OSError:
            pass
        return _res("hata", f"Kaynak klasörleri değiştirilemedi ({e}); hiçbir şey değişmedi.")
    snap = _snapshot()
    rc, out = run_installer(swap.cur, token)
    if rc != 0:
        problems = _restore_snapshot(snap)
        src_ok = swap.restore()
        msg = "Önceki sürüm kurulamadı: " + explain_install_failure(rc, out)
        msg += (" Şu anki sürüm yerinde bırakıldı." if not problems and src_ok else
                " DİKKAT: şu anki kurulum tam geri konamadı (" + "; ".join(problems or ["kaynak"])[:200] + ").")
        return _res("hata", msg, output=out[-2000:])
    _drop_snapshot(snap)
    swap.commit()                           # geri alinan surum kaynak-onceki'de kalir (tekrar ileri alinabilir)
    after = installed_version()
    return _res("geri-alindi", f"Munin {before} → {after} geri alındı. Yeni bir Claude oturumu açınca "
                               "geçerli olur.", **{"from": before, "to": after})


# --- bildirimler (SessionStart) ve otomatik kontrol ---------------------------------------------
def _state():
    from common import state_get, state_set   # gec ice aktar: install.py bu modulu hafif kullanir
    return state_get, state_set


def get_notice(vault: Path) -> dict:
    state_get, _ = _state()
    try:
        d = json.loads(state_get(vault, "update_notice") or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def set_notice(vault: Path, notice: dict) -> None:
    _, state_set = _state()
    state_set(vault, "update_notice", json.dumps(notice, ensure_ascii=False) if notice else "")


def _days_since(day) -> int:
    try:
        return (datetime.date.today() - datetime.date.fromisoformat(str(day)[:10])).days
    except (TypeError, ValueError):
        return 10 ** 6


def _fit(head: str, items: list, tail: str, limit: int = NOTICE_MAX) -> str:
    items = list(items)
    while True:
        text = head + ("; ".join(items) if items else "") + tail
        if len(text) <= limit or not items:
            return text[:limit]
        if len(items) > 1:
            items.pop()
        else:
            room = limit - len(head) - len(tail) - 1
            items = [items[0][:max(room, 10)] + "…"]
            text = head + items[0] + tail
            return text[:limit]


def session_hint(vault: Path, today: str = None) -> str:
    """SessionStart icin en fazla bir kisa cumle (bos olabilir). Gosterilen bildirim isaretlenir."""
    state_get, state_set = _state()
    n = get_notice(vault)
    if not n:
        return ""
    today = today or datetime.date.today().isoformat()
    kind, ver = n.get("kind"), str(n.get("version") or "")
    if kind == "done":
        set_notice(vault, {})
        return " Kullanıcıya bir kez söyle: " + _fit(f"Munin {ver} sürümüne güncellendi. Yenilikler: ",
                                                     n.get("bullets") or ["iyileştirmeler"],
                                                     ". Ayrıntı: munin yenilikler")
    if kind == "failed":
        set_notice(vault, {})
        reason = str(n.get("reason") or "bilinmeyen neden")[:160]
        return (f" Munin {ver} sürümüne güncellenemedi ({reason}); uygun anda kullanıcıya sor: "
                "'munin güncelle' ile birlikte bakalım mı?")
    if kind in ("major", "available"):
        if not newer(ver, installed_version()):
            set_notice(vault, {})
            return ""
        last = state_get(vault, "update_notice_day")
        if kind == "major":
            if last == today:
                return ""
            state_set(vault, "update_notice_day", today)
            return " Uygun anda kullanıcıya sor: " + _fit(f"Munin'in büyük yeni sürümü var ({ver}): yenilikler: ",
                                                          n.get("bullets") or ["bkz. munin surum"],
                                                          "; güncelleyeyim mi? (evet: munin guncelle)")
        try:
            gap = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(last[:10])).days
        except ValueError:
            gap = 10 ** 6
        if gap < 7:
            return ""
        state_set(vault, "update_notice_day", today)
        return f" Munin'in yeni sürümü var ({ver}); uygun anda 'Munin'i güncelleyeyim mi?' diye sor."
    return ""


def auto(vault: Path, today: str = None, check_fn=None, update_fn=None) -> dict:
    """Gunluk pasif kontrol + izinliyse otomatik guncelleme (maintain cagirir; hook beklemez)."""
    state_get, state_set = _state()
    cfg = load_config()
    if "source_repo" not in cfg:            # kurucu yazmamis (test/eksik kurulum): aga cikma
        return {"status": "kurulum-yok"}
    if cfg.get("auto_check", True) is False:
        return {"status": "kapali"}
    today = today or datetime.date.today().isoformat()
    if state_get(vault, "update_check_day") == today:
        return {"status": "bugun-bakildi"}
    token = acquire_lock()           # atomik; kontrol + guncelleme boyunca tutulur
    if not token:
        return {"status": "kilit"}
    try:
        return _auto_locked(vault, today, cfg, token, check_fn, update_fn)
    finally:
        release_lock(token)


def _auto_locked(vault, today, cfg, token, check_fn, update_fn) -> dict:
    state_get, state_set = _state()
    state_set(vault, "update_check_day", today)
    info = (check_fn or check)(timeout=3, cfg=cfg)
    if not info.get("ok"):
        return {"status": "ag", "error": info.get("error", "")}
    latest = info["latest"]
    state_set(vault, "update_latest", latest)
    if not info.get("newer"):
        if get_notice(vault).get("kind") in ("major", "available"):
            set_notice(vault, {})
        return {"status": "guncel", "latest": latest}
    if info.get("major"):
        # Otomatik yolda yalniz release metni (api.github.com); raw.githubusercontent'a gidilmez
        cl = info.get("changelog") or info.get("body") or ""
        set_notice(vault, {"kind": "major", "version": latest,
                           "bullets": bullets(section(cl, latest) or cl, 3)})
        return {"status": "major", "latest": latest}
    if cfg.get("auto_update", True) is False:
        set_notice(vault, {"kind": "available", "version": latest})
        return {"status": "haber", "latest": latest}
    if latest in (str(cfg.get("auto_skip_version") or ""), str(cfg.get("failed_version") or ""),
                  state_get(vault, "update_failed_version")):
        return {"status": "atlandi", "latest": latest}
    res = (update_fn or update)(auto=True, info=info, token=token)
    if res.get("ok") and res.get("status") == "guncellendi":
        set_notice(vault, {"kind": "done", "version": res.get("to", latest), "from": res.get("from", ""),
                           "bullets": bullets(res.get("notes", ""), 3)})
    elif not res.get("ok") and res.get("status") not in ("ag", "kilit"):   # ag/kilit: yarin tekrar
        state_set(vault, "update_failed_version", latest)
        reason = res.get("message", "").splitlines()[0] if res.get("message") else res.get("status")
        set_notice(vault, {"kind": "failed", "version": latest, "reason": reason[:160]})
    return {"status": res.get("status"), "latest": latest}


# --- CLI yardimcilari (munin_cli cagirir) --------------------------------------------------------
def cmd_surum() -> int:
    cfg = load_config()
    cur = installed_version(cfg)
    print(f"Kurulu sürüm: {cur}")
    if cfg.get("auto_check", True) is False:
        print("Otomatik kontrol kapalı (auto_check=false); yine de şimdi bakıyorum.")
    if repo_warning(cfg):
        print(repo_warning(cfg))
    info = check(timeout=5, cfg=cfg, manual=True)
    if not info.get("ok"):
        print("Son sürüm bilgisine ulaşılamadı (internet ya da GitHub erişimi yok).")
        return 1
    print(f"Son sürüm:    {info['latest']} ({info['repo']}, {info['source']})")
    if not info["newer"]:
        print("Munin güncel.")
        return 0
    if info["major"]:
        print("Bu BÜYÜK bir sürüm (ana sürüm değişti): otomatik kurulmaz, onayınla kurulur.")
    notes = between(remote_changelog(info), cur, info["latest"])
    if notes:
        print("\nYenilikler:\n" + notes)
    print("\nGüncellemek için: munin guncelle")
    return 0


def cmd_yenilikler(all_: bool = False) -> int:
    f = source_dir() / "CHANGELOG.md"
    if not f.is_file():
        print("Sürüm notları (CHANGELOG.md) bulunamadı.")
        return 1
    text = f.read_text(encoding="utf-8", errors="replace")
    cfg = load_config()
    cur, prev = installed_version(cfg), cfg.get("previous_version")
    if all_:
        print(text)
        return 0
    body = between(text, prev, cur) if prev else section(text, cur)
    print(body or section(text, cur) or text[:3000])
    return 0


def print_result(r: dict) -> None:
    print(r["message"])
    if r.get("status") == "guncellendi" and r.get("notes"):
        print("\nYenilikler:\n" + r["notes"])
    if r.get("status") == "dogrulama":
        print("Ayrıntı için: munin doktor")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    cmd = sys.argv[1] if len(sys.argv) > 1 else "surum"
    if cmd == "surum":
        sys.exit(cmd_surum())
    if cmd == "guncelle":
        r = update()
        print_result(r)
        sys.exit(0 if r["ok"] else 1)
    if cmd == "geri-al":
        r = rollback()
        print_result(r)
        sys.exit(0 if r["ok"] else 1)
    if cmd == "yenilikler":
        sys.exit(cmd_yenilikler("--tum" in sys.argv))
    print("updater.py surum | guncelle | geri-al | yenilikler [--tum]")
    sys.exit(1)
