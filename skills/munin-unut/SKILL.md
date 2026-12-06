---
name: munin-unut
description: Kayıt kaldırır. Kullanıcı "munin unut", "bunu hatırlama", "şu kaydı sil" dediğinde kullan.
---

# Munin unut

Silme asla tek adımda olmaz: göster → sor → uygula.
```
{{MUNIN}} unut --query "aranan"            # yalnız gösterir
{{MUNIN}} unut --query "aranan" --apply    # görünmez yap (geri alınabilir, varsayılan)
{{MUNIN}} unut --ids dec-... --purge       # defterden fiziksel sil (gizli bilgi yazıldıysa)
```
İki seviyeyi açıkla, kullanıcı seçsin. `notes/` altındaki kullanıcı notlarını bu araç silmez, sen de silme.
