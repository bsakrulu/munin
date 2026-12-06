---
name: munin-ayarlar
description: Ayar, profil, paket, kişisel hook/skill. Kullanıcı "munin ayarlarım", "seviyemi değiştir", "bunu skill yap" dediğinde kullan.
---

# Munin ayarları

```
{{MUNIN}} ayarlar goster
{{MUNIN}} ayarlar degistir level=B roles=yazilimci,devops work="..." tone="kısa"
{{MUNIN}} paket oner fabric   |   {{MUNIN}} paket reddet fabric
{{MUNIN}} hooklarim   |   {{MUNIN}} hook ekle pazartesi-hatirlat   |   {{MUNIN}} hook kaldir pazartesi-hatirlat
{{MUNIN}} skilllerim  |   {{MUNIN}} skill sil <ad>
{{MUNIN}} saatlik durum | kur | kaldir
{{MUNIN}} ayarlar degistir auto_update=false   # "otomatik güncellemeyi kapat" (yalnız haber verir)
{{MUNIN}} ayarlar degistir auto_check=false    # sürüm kontrolü için internete hiç çıkma
```
- Kullanıcının sade cümlesini anahtara çevir ("bana daha kısa anlat" → `tone="kısa"`); değişikliği
  göstermeden yazma.
- Paket eklemek / profil satırını CLAUDE.md'de yenilemek için kurucu: `{{REAPPLY}}` (paket için sonuna
  `--add-pack <ad>`). Çalıştırmadan önce ne değişeceğini söyle.
- Kişisel hook yalnız onaylı şablon kütüphanesinden eklenir; rastgele hook yazma.
- Kişisel skill: `{{MUNIN}} skill yeni --ad <kısa-ad> --aciklama "ne yapar" --tetik "kullanıcının cümlesi"
  --adim "..." --adim "..." --dogrula "nasıl doğrulanır"` yalnız TASLAK üretir → metni göster → kullanıcı
  açıkça onaylarsa `{{MUNIN}} skill onayla <kısa-ad> --kod <çıktıdaki kod>`.
