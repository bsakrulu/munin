---
name: gecmis-import
description: Eski sohbetleri aktarır (önizleme+onay). Kullanıcı "geçmişi içe aktar", "eski sohbetlerimi al" dediğinde kullan.
---

# Geçmiş içe aktarma

Her şey yerelde ve kullanıcının KENDİ Claude oturumunda yapılır (API anahtarı yok).
1. Önizleme (hiçbir şey yazmaz): `{{MUNIN}} gecmis --onizle --days 30` (ya da `--tum`).
   Proje başına oturum sayısı ve tahmini okuma tokenini tablo olarak göster.
2. Hangi kapsamı istediğini sor (A: son 30 gün, B: tümü, C: şimdilik hayır). Onaysız devam etme.
3. Onay gelince: `{{MUNIN}} gecmis --days 30` (ya da `--tum`). Oturumlar kuyruğa girer.
4. Kuyruğu bu oturumda birkaç oturumluk partiler halinde işle (`munin` skill'i, "Bekleyen oturum");
   kalanını sonraki oturumlar ya da (açıksa) saatlik iş işler. Kaç tane kaldığını söyle.
Not: ChatGPT/diğer dışa aktarımlar bu sürümde desteklenmez.
