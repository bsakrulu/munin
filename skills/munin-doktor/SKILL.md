---
name: munin-doktor
description: Sağlık kontrolü. Kullanıcı "munin doktor", "munin çalışıyor mu", "hakkımda ne biliyorsun" dediğinde kullan.
---

# Munin doktor

```
{{MUNIN}} doktor
```
Sonucu sade Türkçe tabloya çevir; yalnız ✗ olanlar için tek tek, kullanıcının yapabileceği düzeltmeyi
öner (önce kontrol et → en basit yol → adım adım → yeniden `doktor`). "izin reddedildi" görürsen
KURULUM.md "Sorun giderme" bölümüne göre anlat. Kullanıcıya sormadan onarma.

"Hakkımda ne biliyorsun" sorusunda: `{{MUNIN}} ayarlar goster`, `{{MUNIN}} ara profil <ad>`,
`{{MUNIN}} ogrenilenler`. Her kaydın kaynağı var; kaldırmak için `munin-unut`.
