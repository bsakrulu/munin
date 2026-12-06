---
name: haftalik-rapor
description: Yöneticiye gidecek kısa haftalık iş raporu (Munin kayıtlarından). Kullanıcı "haftalık rapor", "bu hafta ne yaptım", "yöneticime rapor", "geçen cumadan beri ne yaptım" dediğinde kullan.
---

# Haftalık iş raporu

Komut `munin` = `{{MUNIN}}` (PowerShell: başına `& `).

Rapor yöneticiye gider: kısa, abartısız, teknik ayrıntıya boğmadan. Model çağrısı yok, kaynaklar salt okunur.

## Kaynaklar
1. Dönem: varsayılan geçen cuma → bugün (kullanıcı başka söylerse onu kullan).
2. `munin gorevler --limit 200` ve `munin ne-yaptim hafta --tum` çıktısındaki istek/yapılan satırları.
3. GitHub kullanıyorsa PR durumu canlı: `gh pr list --author @me --state all --search "created:>=<cuma>"`
   (merge/açık ayrımı buradan, ezberden değil).
4. Kullanıcının bir rapor biçimi varsa (`munin ara tercih rapor`) ona birebir uy; yoksa aşağıdaki varsayılan.

## Rapora girmeyenler
Kişisel işler, araç/ortam ayarları, PR/commit numaraları, token/maliyet, satır/test sayıları, dosya yolları,
araştırma ara adımları.

## Varsayılan biçim
Başlıklar düz metin (proje ya da alan adı), maddeler işaretsiz tek satır cümle, geçmiş zaman, edilgen
("yapıldı", "hazırlandı"). Toplam ~10-15 satır. Bitmemiş işi "devam ediyor" / "sıradaki adım" diye yaz.

## Doğrula
Raporu metin olarak ver. Altına en fazla 2-3 satır not: kayıtla çelişen ya da doğrulanamayan iddia.
Kullanıcı biçimi düzeltirse: `munin kaydet --kind tercih --add "Haftalık rapor biçimi: ..."`.
