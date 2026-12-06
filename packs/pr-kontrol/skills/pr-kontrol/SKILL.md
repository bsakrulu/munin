---
name: pr-kontrol
description: PR açmadan, push'tan önce ve "PR hazır mı / merge edeyim mi" sorusunda kontrol listesi. Kullanıcı "PR hazır mı", "PR açalım", "push edeyim mi", "merge edeyim mi" dediğinde kullan.
---

# PR kontrolü

Komut `munin` = `{{MUNIN}}` (PowerShell: başına `& `).

Aşağıdakilerin HEPSİ yapılmadan "hazır" deme. Eksik olanı açıkça söyle.

1. **Anlamı değişenin okuyucuları.** Bir alanın, bayrağın, durumun, dönüş değerinin ya da
   fonksiyonun anlamı değiştiyse onu okuyan HER yeri ara (diff dışındaki satırlar dahil):
   docstring'ler, ajan/araç açıklamaları, YAML, arayüz metinleri, rapor sütunları da okuyucudur.
2. **Denetim kaydı soruyu cevaplıyor mu?** Her yazma yolunda: "Yarın biri bunu kim, ne zaman,
   hangi değerle yaptı diye sorarsa kayıt cevap verir mi?" Sadece sayı tutmak yetmez.
3. **Yetki.** Eklenen/değişen her uç ve araç için: girişsiz istek 401, sıradan kullanıcı 403
   testi var mı; kontrol istekteki kaynağı ve listedeki her id'yi kontrol ediyor mu; karar
   veremeyince reddediyor mu (fail-closed).
4. **Son düzeltmeden sonra metinleri yeniden oku.** CHANGELOG, PR açıklaması, docstring'ler son
   koda göre satır satır.
5. **Bütün yorumları oku.** `gh api repos/<sahip>/<repo>/pulls/<no>/comments` (satır yorumları) +
   `gh pr view <no> --json comments,reviews`. Boş gövdeli "COMMENTED" review = satır yorumu var.
   Yorumlara cevabı önce kullanıcıya göster; GitHub'a onaysız yazma.
6. **Tek bağımsız göz.** Diff'i ve bu listeyi ver, kendi anlatımını verme; "ne kırılır, bunu kim
   okur" diye sor. Engelleyici bulgu yoksa biter.

## Doğrula
PR açıklamasının Test bölümüne her madde için ne bakıldı, ne bulundu yaz. Kalıcı bir ders çıktıysa:
`munin ders "ne kaçtı" "bundan sonra kural"`.
