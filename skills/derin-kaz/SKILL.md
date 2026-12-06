---
name: derin-kaz
description: Ham oturum dökümlerinde arar. Kullanıcı "o gün ne konuştuk", "derin kaz", "neden böyle yaptık" dediğinde kullan.
---

# Derin kaz

Önce ucuz liste, sonra daralt (çıktı gizlilik süzgecinden geçer):
```
{{MUNIN}} kaz --since 2026-01-01 --list
{{MUNIN}} kaz --grep "aranan ifade" --since 2026-01-01
{{MUNIN}} kaz --day 2026-01-15 --project <proje>
```
1. `hafiza-ara` cevap veriyorsa buraya inme.
2. Varsayılan bütçe 14000 karakter; önce `--grep` ile daralt.
3. Cevapta tarih + proje ver; dökümü olduğu gibi yapıştırma, özetle.
4. Önemli bir karar bulup deftere düşmemişse `munin kaydet --kind karar ...` ile ekle.
5. Bulamadıysan "o konuşma diskte yok" de.
