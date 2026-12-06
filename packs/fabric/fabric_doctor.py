#!/usr/bin/env python3
"""fabric_doctor: Fabric baglantisini adim adim kontrol eder. Sadece standart kutuphane.

Sira: Azure CLI var mi -> calisiyor mu -> giris yapilmis mi (az account show) ->
Fabric token alinabiliyor mu (az account get-access-token --resource https://api.fabric.microsoft.com).
Her adimda: ne bulundu + kullanicinin yapabilecegi bir sonraki adim (sade Turkce).
Token ve sir ASLA yazdirilmaz, dosyaya yazilmaz.

  fabric_doctor.py            tam kontrol
  fabric_doctor.py --json     Claude icin makine okunur sonuc
  fabric_doctor.py --hizli    yalniz az + giris (token denemesi yok)
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

FABRIC_RESOURCE = "https://api.fabric.microsoft.com"
WIN_PATHS = [r"C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\az.cmd",
             r"C:\Program Files (x86)\Microsoft SDKs\Azure\CLI2\wbin\az.cmd"]
POSIX_PATHS = ["/opt/homebrew/bin/az", "/usr/local/bin/az", str(Path.home() / ".local/bin/az")]


def _has_azure_cli_module() -> bool:
    """find_spec('azure.cli'), 'azure' paketi hic yoksa ModuleNotFoundError atar: yakala."""
    try:
        return importlib.util.find_spec("azure.cli") is not None
    except (ImportError, ValueError):
        return False


def find_az(which=None, exists=None, platform=None, has_module=None):
    """-> komut listesi (or. ['az'] ya da [python, '-m', 'azure.cli']) ya da None."""
    which = which or shutil.which
    exists = exists or os.path.isfile
    platform = platform or os.name
    p = which("az")
    if p:
        return [p]
    for c in (WIN_PATHS if platform == "nt" else POSIX_PATHS):
        if exists(c):
            return [c]
    has_module = has_module if has_module is not None else _has_azure_cli_module()
    if has_module:
        return [sys.executable, "-m", "azure.cli"]
    return None


def _wrap(cmd):
    """.cmd/.bat dosyalari Windows'ta dogrudan calismaz: cmd /c ile sar (kabuk=False kalir)."""
    if os.name == "nt" and str(cmd[0]).lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", *cmd]
    return cmd


def default_runner(cmd, timeout=60):
    try:
        r = subprocess.run(_wrap(cmd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode, r.stdout, r.stderr
    except PermissionError as e:
        return 126, "", f"izin reddedildi: {e}"
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def install_hint(platform=None) -> str:
    platform = platform or (sys.platform if os.name != "nt" else "nt")
    if platform == "nt":
        return ("Azure CLI yok. Seçenekler (kolaydan zora):\n"
                f"  A) Yönetici gerektirmez: \"{sys.executable}\" -m pip install --user azure-cli "
                "(birkaç dakika sürer; sonra bu kontrolü tekrar çalıştır)\n"
                "  B) Resmi kurulum: https://aka.ms/installazurecliwindows indir, çift tıkla "
                "(yönetici onayı isteyebilir)\n"
                "  C) İkisi de engelliyse BT'den / Şirket Portalı'ndan (Software Center) 'Azure CLI' iste.")
    return ("Azure CLI yok. Seçenekler:\n"
            "  A) Homebrew varsa: brew install azure-cli\n"
            f"  B) Yönetici gerektirmez: \"{sys.executable}\" -m pip install --user azure-cli\n"
            "  C) https://learn.microsoft.com/cli/azure/install-azure-cli-macos")


def run_checks(runner=default_runner, az=None, full=True) -> dict:
    """Saf akis: testler sahte runner ile tum dallari dener."""
    res = {"az": None, "version": None, "logged_in": False, "tenant": None, "subscription": None,
           "token": None, "next": "", "ok": False}
    az = az if az is not None else find_az()
    if not az:
        res["next"] = install_hint()
        return res
    res["az"] = " ".join(az)
    rc, out, err = runner(az + ["version", "-o", "json"])
    if rc != 0:
        res["next"] = ("Azure CLI bulundu ama çalışmadı"
                       + (" (izin reddedildi: şirket güvenliği engelliyor olabilir; BT'ye sor ya da "
                          "pip ile kurulan sürümü dene)" if rc == 126 else f": {(err or '').strip()[:160]}"))
        return res
    try:
        res["version"] = json.loads(out or "{}").get("azure-cli")
    except ValueError:
        res["version"] = "?"
    rc, out, err = runner(az + ["account", "show", "-o", "json"])
    if rc != 0:
        res["next"] = ("Azure'a giriş yapılmamış. Şunu çalıştır: az login  (tarayıcı açılır, şirket "
                       "hesabınla giriş yap). Tarayıcı açılmıyorsa: az login --use-device-code "
                       "(ekrandaki kodu https://microsoft.com/devicelogin adresine gir).")
        return res
    try:
        acct = json.loads(out or "{}")
    except ValueError:
        acct = {}
    res["logged_in"] = True
    res["tenant"] = acct.get("tenantId")
    res["subscription"] = acct.get("name")
    if not full:
        res["ok"] = True
        res["next"] = "Giriş var. Fabric token denemesi için --hizli olmadan çalıştır."
        return res
    rc, out, err = runner(az + ["account", "get-access-token", "--resource", FABRIC_RESOURCE, "-o", "json"])
    if rc != 0:
        low = (err or "").lower()
        if "aadsts" in low and ("consent" in low or "65001" in low):
            why = "kiracıda Fabric için onay verilmemiş; BT/Fabric yöneticisine sor"
        elif "mfa" in low or "50076" in low or "interaction" in low:
            why = "yeniden giriş gerekiyor: az login --scope https://api.fabric.microsoft.com/.default"
        else:
            why = (err or "").strip()[:160]
        res["next"] = f"Fabric token alınamadı: {why}"
        return res
    try:
        tok = json.loads(out or "{}")
    except ValueError:
        tok = {}
    if tok.get("accessToken"):
        res["token"] = {"expires": tok.get("expiresOn") or tok.get("expires_on"), "length": len(tok["accessToken"])}
        res["ok"] = True
        res["next"] = ("Fabric token alındı ✓. Çalışma alanı izni ayrıca Fabric içinde verilir; "
                       "boş liste dönerse yöneticiden çalışma alanına eklenmeyi iste.")
    else:
        res["next"] = "Token cevabı beklenmedik biçimde; az'ı güncelle: az upgrade"
    return res


def main() -> int:
    args = sys.argv[1:]
    res = run_checks(full="--hizli" not in args)
    if "--json" in args:
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res["ok"] else 1
    print(f"  Azure CLI : {res['az'] or 'yok'}" + (f" (sürüm {res['version']})" if res["version"] else ""))
    print(f"  Giriş     : {'var' if res['logged_in'] else 'yok'}"
          + (f" · kiracı {res['tenant']} · abonelik {res['subscription']}" if res["logged_in"] else ""))
    if res["token"]:
        print(f"  Fabric    : token alındı (bitiş {res['token']['expires']})")
    print(f"  Sonraki   : {res['next']}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
