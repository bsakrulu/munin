---
name: hakkimda-aktar
description: ChatGPT ya da claude.ai'nin kullanıcı hakkında bildiklerini Munin'e aktarır (onaylı). Kullanıcı "ChatGPT'den hafızamı al", "claude.ai'deki bilgilerimi aktar", "hakkımda bildiklerini Munin'e ekle", "beni tanıt" dediğinde ya da kurulumda bu seçildiğinde kullan.
---

# Hakkımda bilgisini aktar (ChatGPT / claude.ai)

Amaç: yeni kullanıcıyı ilk gün tanımak. Hiçbir şey onaysız yazılmaz. API yok; kullanıcı kopyala-yapıştır yapar.

1. Hangi aracı kullandığını sor: A) ChatGPT · B) claude.ai · C) ikisi. Kullanmadığı araç için uğraşma.
2. Aşağıdaki metni kod bloğu içinde ver ve "bunu ChatGPT'ye / claude.ai'ye yapıştır, cevabın tamamını bana
   geri yapıştır" de (seviye A kullanıcıya kopyalamayı tek tek anlat):

   ```
   Benim hakkımda bildiğin ve hafızanda tuttuğun her şeyi madde madde özetle. Başlıklar:
   1) İşim ve rolüm 2) Kullandığım araçlar ve teknolojiler 3) Üzerinde çalıştığım projeler
   4) Çalışma tercihlerim (nasıl açıklama isterim, ton, format) 5) Sık yaptığım işler ve tekrarlayan
   görevler 6) Öğrenmek istediğim konular. Her madde tek cümle olsun. Emin olmadığını "(tahmin)" diye
   işaretle. Şifre, kimlik numarası, sağlık bilgisi ve başka kişilerin özel bilgilerini YAZMA.
   ```
3. Gelen metinden kayıt adayları çıkar. Tür seçimi: iş/rol/seviye/öğrenme → `profile`; çalışma tercihi →
   `preference`; proje ve araç bilgisi → `fact` (proje adını `--project` olarak ver). Atla: "(tahmin)" olanlar
   (kullanıcı onaylarsa al), başka kişilerin özel bilgileri, sır/şifre/kimlik, eskimiş görünenler.
4. Adayları numaralı liste olarak göster (tür + tek cümle). Sor: "Hepsini kaydedeyim mi? Çıkarmak ya da
   düzeltmek istediklerinin numarasını yaz." Onay gelmeden yazma.
5. Onaylananları tek tek yaz:
   `{{MUNIN}} kaydet --kind profile --tags hakkimda --src import:chatgpt --add "..."`
   (claude.ai için `--src import:claude-ai`; tercih için `--kind preference`; proje bilgisi için
   `--kind fact --project <proje>`). Gizlilik süzgeci otomatik çalışır.
6. Bitince `{{MUNIN}} hakkimda tamam` (kullanıcı istemezse `hakkimda hayir`, sonraya bırakırsa `hakkimda sonra`).
   Kısa özet ver: kaç kayıt yazıldı, hangileri atlandı. Profilde seviye/rol farklı görünüyorsa SORMADAN
   değiştirme: "Seviyeni/rolünü X olarak güncelleyeyim mi?" diye sor; evet derse `munin-ayarlar` skill'i.
