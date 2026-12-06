---
name: toplanti-notu
description: İstendiğinde toplantı notu ya da yapılacaklar listesini Munin'e kaydeder. Kullanıcı "toplantı notu al", "bunu not et", "yapılacaklara ekle", "toplantıdan çıkanları kaydet" dediğinde kullan.
---

# Toplantı notu / yapılacaklar

Komut `munin` = `{{MUNIN}}` (PowerShell: başına `& `).

Yalnız kullanıcı isteyince çalışır. Önceden klasör açılmaz.

1. Konuyu sor ya da konuşmadan çıkar (kısa, ör. "butce-2027"). Klasör: `<vault>/notes/<konu>/`
   (vault yolu: `munin ayarlar goster`). Klasör yoksa ŞİMDİ oluştur.
2. Dosya: `notes/<konu>/YYYY-MM-DD-<kisa-baslik>.md`. İçerik: katılımcılar (verildiyse), kararlar,
   yapılacaklar (kim / ne / ne zaman), açık sorular. Kullanıcının söylemediğini ekleme.
3. Her yapılacak için panoya da ekle: `munin kaydet --kind gorev --add "..." --project <konu>`;
   her karar için `munin kaydet --kind karar --add "..." --project <konu>`.
4. Kullanıcının repo'suna yazma; yalnız vault.

## Doğrula
Dosya yolunu ve eklenen pano maddelerini kullanıcıya göster; düzeltme isterse dosyayı güncelle.
