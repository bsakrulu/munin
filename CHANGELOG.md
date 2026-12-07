# Değişiklik günlüğü

Bu dosyadaki biçim [Keep a Changelog](https://keepachangelog.com/tr-TR/1.1.0/) önerisine, sürüm numaraları
[Anlamsal Sürümleme](https://semver.org/lang/tr/) kurallarına uyar. En yeni sürüm en üstte durur; Munin
güncellenince bu bölümlerin ilk maddeleri oturum başında kısa özet olarak gösterilir.

## [Yayımlanmadı]

### Düzeltilenler
- Oturum kuyruğu 3'ten az soru içeren oturumları hiç almıyordu; tek mesajla başlayıp uzun inceleme
  yapılan oturumlar (alarm/olay analizi) kayda geçmiyordu. Artık az soru olsa da asistan en az 1500
  karakter yazdıysa oturum kuyruğa alınır (`backfill` ve oturum sonu aynı kuralı kullanır).

## [1.0.0] - 2026-12-06 — ilk sürüm

### Eklenenler
- Claude Code için kendi kendine çalışan ikinci beyin: kararları, dersleri ve yapılan işleri yerelde kaydeder,
  gerekince kaynağıyla hatırlar. Telemetri yok, API anahtarı yok.
- Python ile çalışan kurucu (`install.py --plan / --apply / --uninstall`): kabuk yok, önce plan gösterir,
  ayar dosyalarını yedekler, kullanıcının değiştirdiği dosyanın üstüne yazmaz (çatışmayı sorar).
- Exec biçiminde hook'lar (mutlak Python + mutlak betik); Git Bash engelinden etkilenmez.
- Rol paketleri: Fabric/Power BI, PR kontrolü, güvenli komut (DevOps), yönetici raporu, LLM bütçe.
- Profil, dersler ve kanıtlı öneriler: kısa tanışma soruları, ders kayıtları, yalnız kanıtlı tekrarlarda
  kişisel hook/skill önerisi; onaylı şablonlardan kişisel hook'lar ve kişisel skill'ler.
- Kendiliğinden bakım: dosyalar büyümez, eski bölümler tarihli arşive taşınır, dersler tekilleşir.
- ChatGPT ya da claude.ai'nin senin hakkında bildiklerini onayınla Munin'e aktarma (`hakkimda-aktar`).
- Vault kökünde `AGENTS.md`: Codex gibi diğer asistanlar da Munin'i salt okunur kullanabilir.
- Kendini güncelleme: her gün bir kez yalnız resmi GitHub Release'e bakar; aynı ana sürümdeki yenilikleri
  kendisi kurar, sağlık kontrolü yapar, sorun çıkarsa önceki kurulumu geri koyar ve sana söyler. Büyük
  sürümleri sorar. Komutlar: `munin surum`, `munin guncelle`, `munin geri-al`, `munin yenilikler`;
  kapatmak için "otomatik güncellemeyi kapat".
- Windows ve macOS desteği (Görev Zamanlayıcı / launchd ile isteğe bağlı saatlik iş).
