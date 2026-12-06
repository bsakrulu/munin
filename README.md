# Munin

Munin, Claude Code için yerel çalışan bir ikinci beyindir. Kararları, dersleri ve yapılan işleri kaydeder,
gerektiğinde kaynağıyla hatırlar ve kullanıcıyı zamanla tanır.

## Kurulum

Claude Code'da şunu yazın:

> https://github.com/emirdegirmenci/munin adresindeki KURULUM.md'yi oku ve Munin'i kur.

Kurulum birkaç kısa soru sorar, eksik bağımlılıkları adım adım tamamlatır ve bir hatırlama testiyle biter.

## Özellikler

- **Otomatik kayıt:** oturumlar ve istekler yerel bir günlüğe yazılır, ek komut gerekmez.
- **Kaynaklı hatırlama:** geçmiş kararlar, dersler ve işler tarih ve kayıt numarasıyla getirilir.
- **Ders defteri:** düzeltilen hatalar kurala dönüşür ve aynı alanda yeniden kontrol edilir.
- **Kişiselleştirme:** kullanıcının seviyesine ve rolüne göre konuşur. Tekrarlanan işler için hatırlatıcı
  ya da skill önerir.
- **Bakım:** büyüyen dosyalar kayıp olmadan arşivlenir.
- **Paketler:** Microsoft Fabric / Power BI, PR kontrolü, güvenli komut onayı, yönetici raporları.
- **Diğer asistanlar:** vault içindeki `AGENTS.md` sayesinde Codex gibi araçlar da Munin'i okuyabilir.

## Güncelleme

Munin her gün yeni sürüm olup olmadığına bakar. Aynı ana sürüm içindeki güncellemeler (ör. 1.0 → 1.1)
otomatik kurulur, kurulumdan sonra sağlık kontrolü yapılır ve sorun çıkarsa önceki sürüme dönülür. Ana sürüm
güncellemeleri onay ister. Elle güncellemek için "Munin'i güncelle" yazmanız yeterlidir. Değişiklikler:
[CHANGELOG.md](CHANGELOG.md).

## Gizlilik

Tüm veriler kullanıcının bilgisayarında kalır. Telemetri ve API anahtarı yoktur. İsteğe bağlı saatlik iş
kullanıcının kendi Claude aboneliğiyle çalışır ve varsayılan olarak kapalıdır.

## Gereksinimler

- Python 3.10 veya üstü
- Claude Code 2.1.139 veya üstü (CLI, VS Code / JetBrains eklentisi ya da masaüstü uygulaması)
- Windows veya macOS
