---
name: hafiza-ara
description: Munin arşivinde arar. Kullanıcı "ne demiştik", "hafıza ara", "X hakkında ne biliyorsun" dediğinde kullan.
---

# Hafıza ara

```
{{MUNIN}} ara <terim>              # hepsi
{{MUNIN}} ara karar <terim>        # yalnız kararlar (ders | kural | tercih | bug | gorev | acik | not | profil)
```
PowerShell'de başına `& ` koy.

1. Sonucu kaynağıyla ver: tarih + kayıt id'si (`dec-...`). Kaynak göstermek bu sistemin varlık sebebi.
2. `not` sonucu çıkarsa dosyayı oku; parçaya güvenip cevap verme.
3. `[arşiv]` eski olabilir; `[bayat]` ise doğrulamadan güvenme.
4. "eşleşme yok" derse daha az / başka kelimeyle (Türkçe ve İngilizce) tekrar dene. Yine yoksa
   "arşivde bununla ilgili kayıt yok" de; uydurma. Gerekirse `derin-kaz`.
