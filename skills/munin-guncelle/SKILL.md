---
name: munin-guncelle
description: Munin'in kendisini son sürüme günceller ya da kayıtları elle tazeler. Kullanıcı "Munin'i güncelle", "munin güncelle", "son sürüm", "yeni sürüm var mı", "Munin'i geri al", "kayıtlarımı güncelle", "bunu kaydet", "bu konuda ne demiştik" dediğinde kullan.
---

# Munin güncelle

İki ayrı iş var; kullanıcının cümlesine göre seç:
- **Munin'in kendisi** ("Munin'i güncelle", "munin güncelle", "son sürüm", "yeni sürüm var mı") → aşağıdaki
  "Sürüm güncelleme".
- **Yalnız kayıtlar** ("kayıtlarımı güncelle", "oturumları aktar") → `{{MUNIN}} guncelle --sadece-kayit`
  (oturumları görev günlüğüne aktarır + bakım; model yok, internet yok).

## Sürüm güncelleme

1. `{{MUNIN}} surum` → kurulu ve son sürümü göster. Güncelse bunu söyle, bitir.
2. Yenilikleri 2-4 sade maddeyle özetle (çıktıdaki "Yenilikler" bölümü). Büyük sürümse ("BÜYÜK bir sürüm")
   bunu açıkça söyle.
3. Sor: "Güncelleyeyim mi? Ayarların ve kayıtların korunur." Onay gelmeden kurma.
4. `{{MUNIN}} guncelle` → önce Munin'i son sürüme kurar (mevcut cevaplarınla), sonra kayıtları tazeler.
5. `{{MUNIN}} doktor --hizli` → ✗ varsa sade dille anlat; düzelmezse geri alma yolunu öner.
6. Kullanıcıya: "Yeni sürüm, Claude'da **yeni bir oturum** açınca devreye girer."

Çıktıya göre sade dille:
- **"senin değiştirdiğin Munin dosyaları var"** (çatışma): hiçbir şey değişmedi. Listeyi göster, iki yol sun:
  (a) kendi değişikliğini geri alıp tekrar dene, (b) yalnız açık onayla kurucuyu `--force` ile çalıştırmak
  (eskisi `~/.munin/backups` altına yedeklenir). Kendiliğinden zorlama.
- **"ulaşılamadı / indirilemedi"**: internet ya da şirket ağı GitHub'ı engelliyor olabilir; hiçbir şey
  değişmedi. Sonra tekrar denemeyi öner.
- **"başka bir güncelleme sürüyor"**: birkaç dakika sonra tekrar dene.
- **"sağlık kontrolünden geçemedi"**: Munin kendiliğinden önceki sürüme döndü; `{{MUNIN}} doktor` çıktısını
  birlikte incele.

Geri alma: `{{MUNIN}} geri-al` (önceki sürümü yeniden kurar; otomatik güncelleme o sürümü tekrar denemez).
Yenilikleri sonradan görmek: `{{MUNIN}} yenilikler` (tümü: `--tum`).

Otomatik güncelleme: Munin her gün bir kez arka planda bakar; aynı ana sürümse kendiliğinden kurar ve sonraki
oturumda bir kez "güncellendi" der. Kullanıcı "otomatik güncellemeyi kapat" derse
`{{MUNIN}} ayarlar degistir auto_update=false` (yalnız haber verir); internete hiç çıkmasın derse
`auto_check=false`.

## Elle kayıt ve konular

```
{{MUNIN}} guncelle --sadece-kayit   # oturumları görev günlüğüne aktar + bakım (model yok)
{{MUNIN}} konular                   # bu projenin konu başlıkları; tam metin: memory/topics/<proje>/<baslik>.md
```
"Bunu kaydet" denirse neyin kaydedileceğini ayır: karar/ders/iş → `munin` skill'indeki komutlar;
uzun plan/analiz → kullanıcı onayıyla `notes/<konu>/` altında not (repo'ya değil).
