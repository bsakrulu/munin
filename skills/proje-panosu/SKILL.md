---
name: proje-panosu
description: Proje panosu. Kullanıcı "pano", "backlog", "bu bug'ı ekle", "şunu bitti yap" dediğinde kullan.
---

# Proje panosu

```
{{MUNIN}} pano                                        # bu projenin panosu
{{MUNIN}} kaydet --kind gorev --prio p1 --add "..."   # bug için --kind bug
{{MUNIN}} durum <id> doing                            # todo|doing|blocked|done|wontfix
{{MUNIN}} kaydet --prio-set <id> p0
```
Kurallar: hiçbir şeyi silme (geçersizse `wontfix`); öncelik uydurma (söylenmediyse p2); panoyu
özetlerken ilk beş maddeyi aktar; on maddelik toplu ekleme gelirse önce göster, onay al.
Pano yalnız açık işleri ve son 30 günde bitenleri gösterir.
