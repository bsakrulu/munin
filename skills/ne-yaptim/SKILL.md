---
name: ne-yaptim
description: Dönem dökümü. Kullanıcı "dün ne yaptım", "bu hafta ne oldu", "bu ay ne karar aldım" dediğinde kullan.
---

# Ne yaptım

```
{{MUNIN}} ne-yaptim dun            # bugun | dun | hafta | ay | YYYY-MM-DD ; bu proje
{{MUNIN}} ne-yaptim hafta --tum    # bütün projeler
{{MUNIN}} gorevler --limit 30      # görev kayıtları
```
Model çağırma; çıktıyı kısa Türkçe cevaba çevir: tek cümle özet, en fazla beş madde (id'li),
"hâlâ açık" p0/p1 varsa bir cümle. Kayıt yoksa "o gün deftere bir şey düşmemiş" de.
