# Munin kurulumu — Claude için adım adım talimat

> Kullanıcı sana "Bu dosyayı oku ve Munin'i kur" dedi. Aşağıdakileri **sırayla** yap.
> Kullanıcı teknik olmayabilir. Seviyesini öğrenene kadar onu **yeni başlayan** say.

## 0. Çalışma ilkesi (her adımda geçerli)

**Önce kontrol et → kullanıcının yapabileceği en basit yolu seç → tek adım tek adım yönlendir → kendin doğrula.**

- Bir şeyi kurmadan/istemeden önce **zaten var mı, çalışıyor mu** kendin komutla kontrol et.
- Kullanıcıdan bir şey gerekiyorsa (indirme, onay penceresi, giriş, BT'ye başvuru): **tek seferde tek kısa adım**
  ver; ekranda **ne göreceğini** ve **neye tıklayacağını** söyle; "tamam" deyince **kendin yeniden kontrol et**.
  Kullanıcı yapamıyorsa alternatifi sun ya da yapabileceğin kısmı sen yap.
- Yönetici izni gerekebilecek her adımdan önce açıkça söyle: **"Bu adım yönetici onayı isteyebilir."**
  Yönetici gerektirmeyen yol varsa önce onu öner.
- Kabuk bağımlılığı yok: komutları Python ile çalıştır. Şirket Windows'unda Git Bash araçları (`find`, `sort`,
  `timeout`, hatta `bash.exe`) **engellenebilir**; bu talimattaki hiçbir adım onlara dayanmaz.
- Doğrulamadan "kuruldu / oldu" deme. En sonda yeni oturumda hatırlama testi yapılmadan başarı ilan etme.
- Hiçbir sırrı (şifre, anahtar, token) dosyaya, komut satırına ya da sohbete yazdırma.

Komut örneklerinde `PY`, aşağıda bulacağın Python'un **tam yolu**dur. PowerShell aracında tam yolla
çalıştırırken başına `& ` koy: `& "C:\...\python.exe" install.py --plan`.

## 1. Python'u bul (3.10 veya üstü)

Sırayla dene, ilk çalışanı al (her biri: `<komut> -c "import sys;print(sys.executable);print(sys.version_info[:2])"`):

| Sistem | Denenecekler |
| --- | --- |
| Windows | `py -3`, `python`, `python3`, `%LOCALAPPDATA%\Programs\Python\Python3*\python.exe`, `uv python find 3.12` |
| macOS | `python3`, `/opt/homebrew/bin/python3`, `/usr/local/bin/python3`, `uv python find 3.12` |

- Çıktıdaki **ilk satır** Python'un tam yoludur → bundan sonra `PY` budur. Hook'lar bu **mutlak yolla** yazılır.
- Windows'ta `python` yazınca Microsoft Store açılıyorsa ya da yol `WindowsApps` içindeyse bu gerçek Python
  değildir; sayma.
- Sürüm 3.10'dan küçükse (macOS'un yerleşik `python3`'ü genelde 3.9) yok say.
- Çalıştırınca **"Erişim engellendi / Access is denied / izin reddedildi / An Application Control policy has
  blocked this file"** gelirse: Python var ama şirket güvenliği (Akıllı Uygulama Denetimi / Code Integrity)
  engelliyor. Bkz. **Sorun giderme → İzin reddedildi**.

### Python yoksa: kullanıcıya seçenek sun (sade dil, önerilen en üstte)

**Windows**
- **A (önerilen, yönetici gerekmez): uv ile kur.**
  1. `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` (kullanıcı klasörüne kurar)
  2. Yeni açılan PATH'i beklemeden tam yolla: `%USERPROFILE%\.local\bin\uv.exe python install 3.12`
  3. `%USERPROFILE%\.local\bin\uv.exe python find 3.12` → çıkan tam yol `PY` olur.
- **B: python.org kurucusu.** https://www.python.org/downloads/ → "Download Python 3.12" → indirilen dosyayı
  aç → **"Add python.exe to PATH" kutusunu işaretle** → "Install Now" (yalnız kendin için kurar, yönetici
  gerekmez). "Install for all users" seçilirse **yönetici onayı isteyebilir**.
- **C: BT / Şirket Portalı (Software Center).** Başlat menüsünde "Şirket Portalı" ya da "Software Center" aç,
  "Python" ara, "Yükle"ye bas. İkisi de yoksa BT'den Python 3.12 iste.
- Not: `winget install Python.Python.3.12` de bir yoldur ama **şirkette engelli olabilir**; önermeden önce
  bunu söyle.

**macOS**
- **A (önerilen, yönetici gerekmez): uv.** `curl -LsSf https://astral.sh/uv/install.sh | sh` →
  `~/.local/bin/uv python install 3.12` → `~/.local/bin/uv python find 3.12` → `PY`.
- **B: python.org kurucusu (.pkg).** İndir, aç; macOS "Bu paketi açmak istiyor musunuz?" diye sorarsa "Aç"/"İzin
  ver"; parola isterse **yönetici onayıdır** (kendi Mac parolası).
- **C: Homebrew varsa** `brew install python@3.12` (Homebrew'un kendisini kurmak **yönetici onayı isteyebilir**).

Kurulumdan sonra **1. adımı yeniden çalıştır** ve sürümü doğrula. Doğrulanmadan devam etme.

## 2. Claude Code sürümü (en az 2.1.139)

Munin'in kancaları yeni "exec" biçimini kullanır; bu biçim Claude Code **2.1.139** ile geldi.
`claude --version` çalıştır (Windows'ta çalışmazsa `claude.exe --version`). Çıktıdaki sürüm:
- 2.1.139 ya da üstü → devam.
- Daha eski → kullanıcıya sade dille: "Claude Code'u güncellememiz gerekiyor." Terminalde `claude update`;
  masaüstü uygulaması / VS Code eklentisi kullanıyorsa uygulamanın güncelle düğmesi. Sonra tekrar kontrol et.
- Komut bulunamıyorsa (yalnız masaüstü uygulaması kullanılıyor olabilir): uyar ve devam et; kurucu da aynı
  kontrolü yapar, eskiyse durur (çıkış 4), bilinmiyorsa uyarıp devam eder.

## 3. Kaynağı yerleştir

Munin'in resmi adresi: **https://github.com/emirdegirmenci/munin** (sürümler "Releases" altında, `vX.Y.Z`).
Munin dosyalarının kalıcı yeri: `~/.munin/kaynak` (Windows: `%USERPROFILE%\.munin\kaynak`).
Kurucu bu yeri hatırlar; paket eklemek, profili yenilemek ve **kendini güncellemek** buradan yapılır.
`~/.munin/kaynak` zaten varsa ve içinde `install.py` duruyorsa bu adımı geç.

- **Önerilen: son sürümün ZIP'i (git gerekmez, kabuk gerekmez).** Python ile indir ve aç:
  `PY -c "import json,urllib.request as u,zipfile,io,pathlib,shutil;r='emirdegirmenci/munin';h={'User-Agent':'munin-kurulum'};t=json.load(u.urlopen(u.Request(f'https://api.github.com/repos/{r}/releases/latest',headers=h),timeout=30))['tag_name'];d=pathlib.Path.home()/'.munin';z=zipfile.ZipFile(io.BytesIO(u.urlopen(u.Request(f'https://github.com/{r}/archive/refs/tags/{t}.zip',headers=h),timeout=60).read()));n=z.namelist()[0].split('/')[0];z.extractall(d/'.kaynak-indir');shutil.move(str(d/'.kaynak-indir'/n),str(d/'kaynak'));shutil.rmtree(d/'.kaynak-indir');print('kuruldu:',t)"`
  Çıktı `kuruldu: v1.0.0` gibi bir sürüm gösterir.
- **git varsa:** `git clone https://github.com/emirdegirmenci/munin ~/.munin/kaynak`
- **Yerel klasör verildiyse:** klasörü olduğu gibi `~/.munin/kaynak` altına kopyala.
- **Şirket ağı GitHub'ı engelliyorsa:** kullanıcıyı tarayıcıda https://github.com/emirdegirmenci/munin/releases
  sayfasına yönlendir → en üstteki sürümde "Source code (zip)" → indirilen ZIP'i aç → içindeki
  `munin-X.Y.Z` klasörünü `~/.munin/kaynak` adıyla taşı. Adım adım, her adımda ne göreceğini söyleyerek.

`~/.munin/kaynak/install.py` var mı kontrol et; yoksa devam etme. (ZIP komutundaki `PY`, 1. adımda
bulunan Python'dur; PowerShell'de başına `& ` koy.)

## 4. Ne yapılacağını göster (hiçbir şey yazmaz)

`PY ~/.munin/kaynak/install.py --plan`

Çıktıyı kullanıcıya 3-4 sade cümleyle anlat: "Ayar dosyana (yedeği alınarak) üç küçük kanca, kişisel
talimat dosyana kısa bir Munin bölümü, birkaç skill ve `~/munin` klasörü eklenecek. Projelerine dokunulmaz."

## 5. Kısa tanışma (sorular)

Masa başındaysa AskUserQuestion aracını kullanabilirsin; yoksa seçenekleri düz metin satırları olarak yaz.
**Her soruda varsayılan, en otomatik ve güvenli seçenektir;** kullanıcı "bilmiyorum / sen seç" derse onu al.
Her seçeneği tek sade cümleyle açıkla. Bir seferde tek soru sor.

1. **Adın ne?** (serbest metin) — "Sana nasıl hitap edeyim?"
2. **Claude/yapay zekâ ile ne kadar çalışıyorsun?**
   A) Yeni başlıyorum — "her şeyi adım adım, terimsiz anlatırım" · B) Ara sıra — "kısa açıklama + komut" ·
   C) Her gün, teknik — "kısa ve teknik konuşurum". *(varsayılan: A)*
3. **Rolün?** (birden fazla seçilebilir) A) Yönetici · B) Yazılımcı · C) DevOps · D) Veri bilimci ·
   E) Fabric / Power BI rapor geliştirici · F) Diğer (yaz). → `roles`: `yonetici, yazilimci, devops, veri, fabric, diger`
4. **Ne iş yapıyorsun, bir cümleyle?** (serbest) — "Örnekleri ve önerileri buna göre seçerim."
5. **Kayıtlar nerede dursun?** A) `~/munin` *(varsayılan)* — "kendi kullanıcı klasöründe, yalnız sende" ·
   B) Başka bir klasör (yaz). OneDrive/ağ klasörü de olur; boşluk ve Türkçe karakter sorun değil.
6. **Eski Claude sohbetlerin Munin'e aktarılsın mı?**
   A) Şimdi değil, sonra hatırlat *(varsayılan)* — "bir projede çalışırken uygun anda bir kez sorarım" ·
   B) Son 30 gün · C) Tümü · D) Hiç. B/C seçilirse kurulumdan sonra önce **önizleme** (proje başına oturum
   sayısı ve tahmini token) gösterilir, onay alınmadan aktarılmaz. Aktarma kullanıcının kendi Claude
   oturumunda yapılır; API anahtarı yok.
6b. **ChatGPT / claude.ai seni zaten tanıyor mu? Ondan özet alalım mı?**
   A) Evet, kurulumdan sonra — "sana bir metin vereceğim, ChatGPT'ye ya da claude.ai'ye yapıştırırsın, cevabı
   bana geri yapıştırırsın; neyin kaydedileceğini sana gösterip onayınla yazarım" · B) Sonra *(varsayılan)* ·
   C) Hayır. → `about_import`: `now` | `later` | `no`. Kullanmadığı bir araçsa A'yı önerme.
7. **Saatlik arka plan işi?** A) Kapalı *(varsayılan)* — "kayıtlar yine otomatik düşer; özetleri açık
   oturumların işler" · B) Açık — "saatte bir, yalnız bekleyen oturum varsa, kendi Claude aboneliğinle
   (`claude -p`) 1-3 oturumu özetler; Windows Görev Zamanlayıcı / macOS launchd; istediğin an kapatılır."
   B için `claude` komutunun terminalde çalıştığını kontrol et.
8. **Paketler** (role göre önerilenleri işaretli göster, kullanıcı açıp kapatabilir):
   - `fabric` — Fabric/Power BI ve veri bilimci: Fabric'e bağlanma, yükleme, modelleme + bağlantı kontrolü.
   - `pr-kontrol` — yazılımcı/DevOps: PR öncesi kısa kontrol listesi.
   - `guvenli-komut` — DevOps: `kubectl delete`, `terraform apply`, `DROP`, force push, main'e push gibi
     komutlardan önce onay sorar (model kullanmaz).
   - `yonetici` — yönetici: haftalık iş raporu, istenince toplantı notu.
   - `llm-butce` — yalnız kullanıcı "LLM uygulaması geliştiriyorum" derse öner (tarif, kod yok).

Sorulardan sonra tek sade cümleyle bilgi ver (soru değil): "Munin her gün bir kez yeni sürüm var mı diye
bakar, küçük güncellemeleri kendisi kurar ve sana söyler; istemezsen 'otomatik güncellemeyi kapat' demen
yeter." (kapatma: `munin ayarlar degistir auto_update=false`; internete hiç çıkmasın: `auto_check=false`)

Cevapları `~/.munin/kurulum-cevaplari.json` dosyasına yaz (bkz. `answers.example.json`):
```json
{"name": "Ayşe", "level": "A", "roles": ["fabric"], "work": "satış raporları hazırlıyorum",
 "vault": "~/munin", "history": "later", "hourly": false, "packs": ["fabric"]}
```
`history`: `later` | `30` | `all` | `none`. `packs` verilmezse role göre önerilenler kurulur.

## 6. Kur

`PY ~/.munin/kaynak/install.py --apply --answers ~/.munin/kurulum-cevaplari.json`

- Çıkış 0: tamam. Çıkış 3: **çatışma** — kullanıcının daha önce değiştirdiği bir dosya ya da aynı adlı kendi
  skill'i var. Çatışmalar yazmadan ÖNCE bulunur; **hiçbir şey yazılmamıştır.** Listeyi sade dille göster ve
  sor: (a) kendi değişikliğini geri alıp tekrar dene, (b) `--skip-conflicts` — çatışanları (aynı adlı skill
  klasörünün tamamını) atla, gerisini kur, (c) yalnız açık onayla `--force` — eskisi `~/.munin/backups`
  altına yedeklenip üstüne yazılır (klasördeki diğer dosyalarına dokunulmaz). Başka bir Munin kurulu
  görünüyorsa da çıkış 3'tür; o zaman kullanıcıya hangisini kullanmak istediğini sor. Çıkış 2: `settings.json` bozuk JSON — hiçbir şey
  yazılmadı; kullanıcıyla birlikte düzelt ya da yedeğinden dön. Çıkış 5: başka bir Munin kurulumu ya da
  güncellemesi o anda sürüyor; birkaç dakika sonra tekrar çalıştır. Çıkış 6: Munin'in motor klasörü o an
  kullanımda (açık bir Munin işlemi); hiçbir şey yazılmadı, biraz sonra tekrar çalıştır.
- `fabric` paketi kurulduysa: `PY ~/.munin/engine/munin_cli.py fabric` çalıştır ve sonucu adım adım uygula
  (Azure CLI var mı → yoksa kurulum seçenekleri → `az login` → Fabric token testi). Şifre/sır isteme.

## 7. Doğrula

`PY ~/.munin/engine/munin_cli.py doktor`

Her ✗ satırı için 0. ilkeye göre düzelt ve doktoru tekrar çalıştır. Geçmiş aktarımı (B/C) seçildiyse şimdi
önizle: `PY ~/.munin/engine/munin_cli.py gecmis --onizle --days 30` (ya da `--tum`) → tabloyu göster → onay
gelirse `gecmis --days 30` (ya da `--tum`). Kuyruğu işlemek için `munin` skill'i ("Bekleyen oturum") kullanılır.
6b'de A seçildiyse şimdi `hakkimda-aktar` skill'ini izle (metni ver, cevabı al, listeyi göster, onayla yaz).

## 8. Hatırlama testi (zorunlu)

Kullanıcıya söyle: **"Claude'u kapatıp yeni bir oturum aç ve şunu yaz: `munin, ben kimim?`"**
Beklenen: adını, seviyesini ve rolünü söylemesi; oturum başında `[Munin] <ad> · proje=...` satırının görünmesi.
Kullanıcı bunu doğrulamadan "kurulum tamam" deme. Görünmüyorsa **Sorun giderme → Hook çalışmıyor**.

Kullanıcıya en sonda tek paragrafta anlat: "Artık bir şey yapman gerekmiyor. Konuşmaların kendiliğinden
kaydedilir; 'ne demiştik', 'dün ne yaptım', 'munin doktor', 'munin ayarlarım' diyebilirsin."

## Nerede çalışır?

Claude Code CLI, VS Code / JetBrains eklentisi ve Claude masaüstü uygulaması aynı `~/.claude` ayarlarını
okur; Munin hepsinde, her klasörde çalışır (proje adı git kök klasöründen; git değilse `genel`).
**claude.ai web sohbeti kapsanmaz.** Birden fazla bilgisayar: vault klasörü ileride özel bir git deposuyla
eşitlenebilir (`data/` hariç); bu sürümde eşitleme yok.

## Güncelleme

Kurulumdan sonra elle bir şey gerekmez: Munin günde bir kez son sürüme bakar, küçük sürümleri kendisi kurar
(ayarlar ve kayıtlar korunur), büyük sürümleri sorar. Elle: kullanıcı "Munin'i güncelle" der →
`munin-guncelle` skill'i (`munin surum` → yenilikler → onay → `munin guncelle` → doktor → yeni oturum).
Geri dönmek: `munin geri-al`.

## Kaldırma

`PY ~/.munin/kaynak/install.py --uninstall` — kancalar, CLAUDE.md bölümü, skill'ler, motor ve saatlik iş
kaldırılır; **kayıtların (vault) silinmez**. Ayarları da silmek için `--purge-config`.

## Sorun giderme (kullanıcıya sade dille anlat)

**Python bulunamadı.** "Bilgisayarında Munin'in çalışması için gereken Python yok ya da çok eski." → 1. adımdaki
seçenekleri sun, önerileni (uv) önce. Kurduktan sonra yeni terminal gerekmez; tam yolu kullan.

**İzin reddedildi / Erişim engellendi (EPERM).** "Şirket güvenliği bu programın çalışmasını engelledi; bu
senin hatan değil." Sırayla: (1) Başka bir Python yolu dene (python.org'un **imzalı** kurucusuyla kurulanlar
genelde izinlidir; uv ile inenler bazen engellenir — bu durumda B seçeneği). (2) Windows "Akıllı Uygulama
Denetimi" bildirimi çıktıysa kapatmaya **çalışma**; BT'ye "Python 3.12'nin çalışmasına izin verilmesi"
talebini ilet (hazır cümleyi sen yaz). (3) Doktor bu durumu "python çalışıyor mu: izin reddedildi" diye gösterir.

**Hook çalışmıyor (yeni oturumda [Munin] satırı yok).** (1) `munin doktor` çalıştır; "hook'lar" satırına bak.
(2) Satır yoksa kurucuyu tekrar çalıştır (`--apply --answers ...`). (3) "izin reddedildi" ise yukarıdaki
bölüm. (4) Claude'u tamamen kapatıp aç (masaüstü uygulamasında sistem tepsisinden de çık). Hook'lar kabuk
kullanmaz; Git Bash engeli onları etkilemez.

**az login başarısız (fabric).** `munin fabric` çıktısındaki "Sonraki" satırını uygula. Tarayıcı açılmıyorsa
`az login --use-device-code`: ekranda çıkan kodu https://microsoft.com/devicelogin adresine gir, şirket
hesabınla giriş yap. "Onay gerekli (AADSTS65001)" ise BT/Fabric yöneticisine sor; kullanıcı düzeltemez.

**settings.json bozuk.** Kurucu dokunmadan durur. `~/.munin/backups/<zaman>/settings.json` son sağlam kopyadır;
kullanıcıya göstererek geri koy.
