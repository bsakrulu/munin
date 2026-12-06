# llm-butce (isteğe bağlı, varsayılan KURULMAZ)

LLM uygulaması geliştirenler için fikir: ücretli model çağrısı yapan komutlardan önce tahmini maliyeti
yazan bir bütçe defteri (PreToolUse hook + `~/.munin/llm-butce.jsonl`). Bu sürümde yalnız
tarif olarak durur; kurulumda yalnız kullanıcı "LLM uygulaması geliştiriyorum" derse önerilir.

Önerilen kural (CLAUDE.md'ye kullanıcı onayıyla eklenebilir):
- Ücretli model/embedding çağrısı yapan bir koşudan önce güncel fiyat sayfasına bak, çağrı sayısı x
  token x birim fiyat ile tahmin yaz, belli bir tutarın üstündeyse kullanıcıya sor.
- Koşu bitince gerçekleşen çağrı/token/maliyeti raporla.

Kod yok; ihtiyaç kanıtlanırsa `personal_hooks.py` şablon kütüphanesine eklenir.
